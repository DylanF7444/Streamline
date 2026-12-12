"""Saved local sums with explicit source contributions; no new collection or transfer."""

from datetime import date
from uuid import uuid4

from pydantic import Field, field_validator
from sqlalchemy import and_, func, literal, select

from personal_hub.metrics.contracts import Contract
from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import HubHistorySyncRow, HubPhoneUsageRow, HubScreenTimeRow

SETTINGS_KEY = "metrics.combined"
# The virtual usage metric cannot collide with user-defined metric IDs.
SCREEN_TIME = "@screen_time"


class CombinedMetric(Contract):
    combined_id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[a-f0-9]{32}$")
    name: str = Field(min_length=1, max_length=120)
    metric_id: str = Field(pattern=r"^(?:@screen_time|[a-z][a-z0-9_.-]{0,63})$")
    # None follows all current/future sources. Explicit keys retain a chosen subset.
    devices: tuple[str, ...] | None = Field(default=None, min_length=1, max_length=256)
    daily_card: bool = False

    @field_validator("name")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Enter a metric name")
        return value.strip()

    @field_validator("devices")
    @classmethod
    def distinct_devices(cls, value):
        if value is not None and (
            len(set(value)) != len(value)
            or any(len(key) > 160 or not key.startswith(("pc:", "source:")) for key in value)
        ):
            raise ValueError("Choose distinct device/source identities")
        return value


class Contribution(Contract):
    device: str
    name: str
    value: float | None
    count: int
    timezones: tuple[str, ...] = ()


class CombinedSummary(Contract):
    unit: str
    contributions: tuple[Contribution, ...]

    @property
    def value(self):
        values = [row.value for row in self.contributions if row.value is not None]
        return sum(values) if values else None


class CombinedMetrics:
    def __init__(self, hub):
        self.hub = hub

    def definitions(self):
        return {
            SCREEN_TIME: ("Screen time (PC and phone apps)", "seconds"),
            **{
                d.metric_id: (d.name, d.unit)
                for d in self.hub.metrics_repository.definitions()
                if d.aggregation in {"sum", "duration"} and d.metric_id != SCREEN_TIME
            },
        }

    def saved(self):
        return tuple(
            CombinedMetric.model_validate(value)
            for value in self.hub.settings_repository.get(SETTINGS_KEY, [])
        )

    def save(self, metric):
        metric = CombinedMetric.model_validate(metric)
        if metric.metric_id not in self.definitions():
            raise ValueError("Only additive metrics can be combined")
        saved = {item.combined_id: item for item in self.saved()}
        if metric.combined_id not in saved and len(saved) >= 64:
            raise ValueError("At most 64 combined metrics can be saved")
        saved[metric.combined_id] = metric
        self.hub.settings_repository.set(
            SETTINGS_KEY, [item.model_dump(mode="json") for item in saved.values()]
        )

    def remove(self, combined_id):
        self.hub.settings_repository.set(
            SETTINGS_KEY,
            [m.model_dump(mode="json") for m in self.saved() if m.combined_id != combined_id],
        )

    def devices(self, metric_id):
        sources = self.hub.metrics_repository.sources()
        if metric_id != SCREEN_TIME:
            return {"source:" + s.source_id: s.name for s in sources if metric_id in s.metric_ids}
        local = self.hub.sync_service.device_id()
        result = {"pc:" + local: "This PC"}
        with self.hub.database.session() as session:
            for origin in session.scalars(
                select(HubHistorySyncRow.origin)
                .where(
                    HubHistorySyncRow.collection == "app_usage",
                    HubHistorySyncRow.deleted.is_(False),
                )
                .distinct()
            ):
                result.setdefault("pc:" + origin, "Other PC")
            phones = session.scalars(
                select(HubPhoneUsageRow.source_id)
                .where(HubPhoneUsageRow.suppressed.is_(False))
                .distinct()
            ).all()
        names = {s.source_id: s.name for s in sources}
        for source in phones:
            result["source:" + source] = names.get(source, "Phone/source")
        return result

    def summary(self, metric: CombinedMetric, start: date, end: date):
        if end < start or (end - start).days > 365:
            raise ValueError("Choose a range of up to 366 days")
        definitions = self.definitions()
        if metric.metric_id not in definitions:
            raise ValueError("Only additive metrics can be combined")
        names = self.devices(metric.metric_id)
        selected = set(metric.devices) if metric.devices is not None else set(names)
        totals, counts, zones = {}, {}, {}

        def add(key, value, count, timezone=None):
            if key in selected:
                totals[key] = totals.get(key, 0) + value
                counts[key] = counts.get(key, 0) + count
                if timezone:
                    zones.setdefault(key, set()).add(timezone)

        if metric.metric_id == SCREEN_TIME:
            lower, upper = bounds(start, end, self.hub.settings.default_timezone)
            model = HubScreenTimeRow
            origin = func.coalesce(
                HubHistorySyncRow.origin, literal(self.hub.sync_service.device_id())
            )
            seconds = (
                func.julianday(func.min(model.end, upper.replace(tzinfo=None)))
                - func.julianday(func.max(model.start, lower.replace(tzinfo=None)))
            ) * 86400
            with self.hub.database.session() as session:
                rows = session.execute(
                    select(origin, func.sum(seconds), func.count())
                    .select_from(model)
                    .outerjoin(
                        HubHistorySyncRow,
                        and_(
                            HubHistorySyncRow.collection == "app_usage",
                            func.json_extract(HubHistorySyncRow.key_json, "$[0]")
                            == model.session_id,
                        ),
                    )
                    .where(
                        model.end > lower.replace(tzinfo=None),
                        model.start < upper.replace(tzinfo=None),
                        # Never relabel a deleted peer record as local history.
                        func.coalesce(HubHistorySyncRow.deleted, False).is_(False),
                    )
                    .group_by(origin)
                ).all()
                phone_zone = func.json_extract(HubPhoneUsageRow.payload, "$.timezone")
                phone_duration = func.json_extract(HubPhoneUsageRow.payload, "$.duration_millis")
                phone_rows = session.execute(
                    select(
                        HubPhoneUsageRow.source_id,
                        phone_zone,
                        func.sum(phone_duration),
                        func.count(),
                    )
                    .where(
                        HubPhoneUsageRow.suppressed.is_(False),
                        HubPhoneUsageRow.day >= str(start),
                        HubPhoneUsageRow.day <= str(end),
                    )
                    .group_by(HubPhoneUsageRow.source_id, phone_zone)
                ).all()
            for device, value, count in rows:
                add(
                    "pc:" + device,
                    max(0, round(value, 3)),
                    count,
                    self.hub.settings.default_timezone,
                )
            for source, timezone, millis, count in phone_rows:
                add("source:" + source, millis / 1000, count, timezone)
        else:
            offset = 0
            while page := self.hub.metrics_repository.records(
                metric.metric_id, start=start, end=end, limit=1000, offset=offset
            ):
                for source, record in page:
                    value = (
                        (record.end - record.start).total_seconds()
                        if record.value is None
                        else record.value
                    )
                    add("source:" + source, value, 1, record.timezone)
                offset += len(page)
        return CombinedSummary(
            unit=definitions[metric.metric_id][1],
            contributions=tuple(
                Contribution(
                    device=key,
                    name=names.get(key, "Unavailable source"),
                    value=totals.get(key),
                    count=counts.get(key, 0),
                    timezones=tuple(sorted(zones.get(key, ()))),
                )
                for key in sorted(selected)
            ),
        )


def display_value(value, unit):
    if value is None:
        return "No data"
    if unit == "seconds":
        seconds = round(value)
        return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m {seconds % 60:02d}s"
    return f"{value:g} {unit}"
