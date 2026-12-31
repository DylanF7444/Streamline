"""Exact phone app intervals; daily totals are never positioned by inference."""

from datetime import UTC, date, datetime

from sqlalchemy import func, select, true

from personal_hub.logging.replay import ReplayItem, StatDefinition, utc
from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import HubPhoneUsageRow


class PhoneUsageStatProvider:
    def __init__(self, hub, day, timezone, source):
        self.hub, self.source = hub, source
        self.lower, self.upper = bounds(day, day, timezone)
        self.day = day
        self.definition = StatDefinition(
            f"phone_usage:{source.source_id}",
            "Phone app time",
            "seconds",
            "phone_usage",
            source.name,
            source.source_id,
            "Recorded phone intervals; daily remainder has no timing",
            "interval_overlap",
            "Existing separately approved phone history",
            "Recorded" if self.count() else "No records",
        )

    def query(self):
        spans = func.json_each(HubPhoneUsageRow.payload, "$.intervals").table_valued("value")
        start = func.json_extract(spans.c.value, "$.start")
        end = func.json_extract(spans.c.value, "$.end")
        return (
            select(
                HubPhoneUsageRow.record_id,
                func.json_extract(HubPhoneUsageRow.payload, "$.app").label("app"),
                start.label("start"),
                end.label("end"),
            )
            .join(spans, true())
            .where(
                HubPhoneUsageRow.source_id == self.source.source_id,
                HubPhoneUsageRow.suppressed.is_(False),
                HubPhoneUsageRow.day >= str(date.fromordinal(max(1, self.day.toordinal() - 2))),
                HubPhoneUsageRow.day
                <= str(date.fromordinal(min(date.max.toordinal(), self.day.toordinal() + 2))),
                func.julianday(end) > func.julianday(self.lower.isoformat()),
                func.julianday(start) < func.julianday(self.upper.isoformat()),
            )
        )

    def count(self):
        with self.hub.database.session() as session:
            return session.scalar(select(func.count()).select_from(self.query().subquery())) or 0

    def through(self, cursor):
        cursor = min(self.upper, max(self.lower, utc(cursor)))
        if self.definition.coverage != "Recorded":
            return None
        rows = self.query().subquery()
        seconds = (
            func.min(func.julianday(rows.c.end), func.julianday(cursor.isoformat()))
            - func.max(func.julianday(rows.c.start), func.julianday(self.lower.isoformat()))
        ) * 86400
        with self.hub.database.session() as session:
            value = session.scalar(
                select(func.sum(seconds)).where(
                    func.julianday(rows.c.start) < func.julianday(cursor.isoformat())
                )
            )
        return max(0, round(value or 0))

    def items(self, limit):
        rows = self.query().subquery()
        with self.hub.database.session() as session:
            values = session.execute(
                select(rows).order_by(func.julianday(rows.c.start), rows.c.record_id).limit(limit)
            ).all()
        return tuple(
            ReplayItem(
                f"phone_usage:{self.source.source_id}:{r.record_id}:{r.start}",
                "phone_usage",
                "phone_usage",
                self.source.name,
                self.source.source_id,
                r.app,
                max(self.lower, datetime.fromisoformat(r.start).astimezone(UTC)),
                min(self.upper, datetime.fromisoformat(r.end).astimezone(UTC)),
                "Observed interval",
                "Screen time",
                r.record_id,
                "Recorded phone app interval; daily total may include additional unpositioned time.",
            )
            for r in values
        )
