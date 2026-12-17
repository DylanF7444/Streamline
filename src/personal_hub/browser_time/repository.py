"""Hub-owned screen-time persistence and timezone-aware interval summaries."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.storage.database import HubBrowserTimeRow, HubDatabase
from personal_hub.storage.usage_ownership import local_usage_query


def bounds(start: date, end: date, timezone: str):
    if end < start:
        raise ValueError("End must follow start")
    zone = ZoneInfo(timezone)
    return (
        datetime.combine(start, time.min, zone).astimezone(UTC),
        datetime.combine(end + timedelta(days=1), time.min, zone).astimezone(UTC),
    )


class BrowserTimeRepository:
    def __init__(self, database: HubDatabase):
        self.database = database

    def save(self, record: BrowserTimeSession):
        record = BrowserTimeSession.model_validate(record.model_dump())
        with self.database.session() as session:
            from personal_hub.sync.history import track_local_usage

            if track_local_usage(session, "site_usage", record.session_id).deleted:
                return False
            row = session.get(HubBrowserTimeRow, str(record.session_id))
            if row is None:
                row = HubBrowserTimeRow(session_id=str(record.session_id))
                session.add(row)
            row.domain = record.domain
            row.browser = record.browser
            row.start = record.start.astimezone(UTC).replace(tzinfo=None)
            row.end = record.end.astimezone(UTC).replace(tzinfo=None)
            row.payload_json = record.model_dump_json()
        return True

    def records(
        self, start=None, end=None, timezone="UTC", *, limit=200, offset=0, local_device_id=None
    ):
        if not 1 <= limit <= 10000 or offset < 0:
            raise ValueError("Invalid query bounds")
        statement = local_usage_query(
            select(HubBrowserTimeRow), HubBrowserTimeRow, "site_usage", local_device_id
        )
        if start is not None and end is not None:
            lower, upper = bounds(start, end, timezone)
            statement = statement.where(
                HubBrowserTimeRow.end > lower.replace(tzinfo=None),
                HubBrowserTimeRow.start < upper.replace(tzinfo=None),
            )
        with self.database.session() as session:
            rows = session.scalars(
                statement.order_by(HubBrowserTimeRow.start, HubBrowserTimeRow.session_id)
                .offset(offset)
                .limit(limit)
            ).all()
            return tuple(BrowserTimeSession.model_validate_json(row.payload_json) for row in rows)

    def summary(self, start: date, end: date, timezone: str, *, local_device_id=None):
        lower, upper = bounds(start, end, timezone)
        # SQLite julianday arithmetic clips sessions before summing, including midnight/DST.
        seconds = (
            func.julianday(func.min(HubBrowserTimeRow.end, upper.replace(tzinfo=None)))
            - func.julianday(func.max(HubBrowserTimeRow.start, lower.replace(tzinfo=None)))
        ) * 86400
        with self.database.session() as session:
            rows = session.execute(
                local_usage_query(
                    select(HubBrowserTimeRow.domain, func.sum(seconds)),
                    HubBrowserTimeRow,
                    "site_usage",
                    local_device_id,
                )
                .where(
                    HubBrowserTimeRow.end > lower.replace(tzinfo=None),
                    HubBrowserTimeRow.start < upper.replace(tzinfo=None),
                )
                .group_by(HubBrowserTimeRow.domain)
            ).all()
        return {app: max(0, round(total)) for app, total in rows}

    def delete_range(self, start: date, end: date, timezone: str, *, preview=False):
        lower, upper = bounds(start, end, timezone)
        # Delete whole overlapping records, with an explicit preview before applying.
        predicate = (
            HubBrowserTimeRow.end > lower.replace(tzinfo=None),
            HubBrowserTimeRow.start < upper.replace(tzinfo=None),
        )
        with self.database.session() as session:
            count = session.scalar(
                select(func.count()).select_from(HubBrowserTimeRow).where(*predicate)
            )
            if not preview:
                session.execute(delete(HubBrowserTimeRow).where(*predicate))
            return count

    def all(self):
        offset = 0
        while records := self.records(limit=1000, offset=offset):
            yield from records
            offset += len(records)
