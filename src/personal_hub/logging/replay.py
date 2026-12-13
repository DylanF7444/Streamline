"""Read-only local-day replay. Native repositories remain the only retained history.

Detail pages are bounded independently of cursor aggregates. Providers declare their
temporal/privacy contract and implement the same cursor interface for future metrics.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal, Protocol

from sqlalchemy import String, func, literal, select

from personal_hub.location_history.routes import route_features
from personal_hub.logging.contracts import LogFilter
from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import (
    HubBrowserTimeRow,
    HubHistorySyncRow,
    HubScreenTimeRow,
)

CoverageState = Literal[
    "Recorded",
    "No records",
    "Not tracked",
    "Paused",
    "Incomplete",
    "Not shared to this PC",
    "Unavailable",
    "Disconnected",
]


def utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("replay requires timezone-aware instants")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class ReplayItem:
    item_id: str
    kind: str
    source_id: str
    source_label: str
    device_id: str | None
    label: str
    start: datetime
    end: datetime | None
    precision: Literal["Event time", "Observed interval", "Source bucket", "Scheduled"]
    destination: str
    record_id: str
    detail: str = ""


@dataclass(frozen=True)
class DayValue:
    source_id: str
    source_label: str
    device_id: str | None
    label: str
    value: float
    unit: str
    reporting_date: date
    timezone: str
    destination: str


@dataclass(frozen=True)
class Coverage:
    source_id: str
    label: str
    device_id: str | None
    state: CoverageState
    detail: str


@dataclass(frozen=True)
class StatDefinition:
    stat_id: str
    label: str
    unit: str
    source_id: str
    source_label: str
    device_id: str | None
    granularity: str
    aggregation: Literal["interval_overlap", "elapsed_buckets", "daily_only"]
    permission: str
    coverage: CoverageState
    privacy: str = "Local review; clear on masking/lock; native retention and deletion"


class StatProvider(Protocol):
    definition: StatDefinition

    def through(self, cursor: datetime) -> float | None: ...

    def items(self, limit: int) -> tuple[ReplayItem, ...]: ...

    def count(self) -> int: ...


class UsageStatProvider:
    """SQLite clips all intervals, including those beyond the displayed detail page."""

    def __init__(self, hub, day, timezone, *, sites, device_id, state="Recorded"):
        self.hub, self.sites = hub, sites
        self.lower, self.upper = bounds(day, day, timezone)
        self.model = HubBrowserTimeRow if sites else HubScreenTimeRow
        self.collection = "site_usage" if sites else "app_usage"
        self.device_id = device_id
        self.definition = StatDefinition(
            f"{self.collection}:{device_id}",
            "Website time" if sites else "App time",
            "seconds",
            self.collection,
            "Browser extension" if sites else "Windows foreground",
            device_id,
            "Recorded intervals",
            "interval_overlap",
            "Existing local/shared history",
            state,
        )

    def query(self):
        model = self.model
        # Extract native IDs once. Joining directly against json_extract makes
        # SQLite scan every history row for every usage interval (quadratic).
        # Materialization lets SQLite build an automatic index on session_id.
        ownership = (
            select(
                func.json_extract(HubHistorySyncRow.key_json, "$[0]")
                .cast(String)
                .label("session_id"),
                HubHistorySyncRow.origin,
            )
            .where(
                HubHistorySyncRow.collection == self.collection,
                HubHistorySyncRow.deleted.is_(False),
            )
            .cte("usage_ownership")
            .prefix_with("MATERIALIZED")
        )
        origin = func.coalesce(ownership.c.origin, literal(self.hub.sync_service.device_id()))
        return (
            select(model, origin.label("origin"))
            .outerjoin(ownership, ownership.c.session_id == model.session_id)
            .where(
                model.end > self.lower.replace(tzinfo=None),
                model.start < self.upper.replace(tzinfo=None),
                origin == self.device_id,
            )
        )

    def count(self):
        with self.hub.database.session() as session:
            return session.scalar(select(func.count()).select_from(self.query().subquery()))

    def through(self, cursor):
        cursor = min(self.upper, max(self.lower, utc(cursor)))
        if self.definition.coverage != "Recorded":
            return None
        if cursor == self.lower:
            return 0
        rows = self.query().subquery()
        seconds = (
            func.julianday(func.min(rows.c.end, cursor.replace(tzinfo=None)))
            - func.julianday(func.max(rows.c.start, self.lower.replace(tzinfo=None)))
        ) * 86400
        with self.hub.database.session() as session:
            total = session.scalar(
                select(func.sum(seconds)).where(rows.c.start < cursor.replace(tzinfo=None))
            )
        return max(0, round(total or 0))

    def items(self, limit):
        with self.hub.database.session() as session:
            rows = session.execute(
                self.query().order_by(self.model.start, self.model.session_id).limit(limit)
            )
            return tuple(
                ReplayItem(
                    f"{self.collection}:{row.session_id}",
                    self.collection,
                    self.collection,
                    self.definition.source_label,
                    origin,
                    row.domain if self.sites else row.app,
                    max(self.lower, row.start.replace(tzinfo=UTC)),
                    min(self.upper, row.end.replace(tzinfo=UTC)),
                    "Observed interval",
                    "Screen time",
                    row.session_id,
                )
                for row, origin in rows
            )


@dataclass(frozen=True)
class BucketStatProvider:
    definition: StatDefinition
    records: tuple[ReplayItem, ...]
    buckets: tuple[tuple[datetime, int], ...]

    def through(self, cursor):
        cursor = utc(cursor)
        return sum(count for end, count in self.buckets if end <= cursor) if self.buckets else None

    def items(self, limit):
        return self.records[:limit]

    def count(self):
        return len(self.records)


@dataclass(frozen=True)
class DailyStatProvider:
    definition: StatDefinition

    def through(self, cursor):
        utc(cursor)
        return None

    def items(self, limit):
        return ()

    def count(self):
        return 0


@dataclass(frozen=True)
class ReplayRoute:
    source_id: str
    source_label: str
    records: tuple
    total: int


@dataclass(frozen=True)
class DayReplay:
    day: date
    timezone: str
    lower: datetime
    upper: datetime
    items: tuple[ReplayItem, ...]
    total_items: int
    day_values: tuple[DayValue, ...]
    coverage: tuple[Coverage, ...]
    providers: tuple[StatProvider, ...]
    routes: tuple[ReplayRoute, ...]

    def stats_through(self, cursor):
        cursor = min(self.upper, max(self.lower, utc(cursor)))
        return tuple((p.definition, p.through(cursor)) for p in self.providers)

    def routes_through(self, cursor):
        cursor = min(self.upper, max(self.lower, utc(cursor)))
        features, latest = [], None
        for route in self.routes:
            revealed = route.records[
                : bisect_right(route.records, cursor, key=lambda r: r.recorded_at)
            ]
            shaped, _ = route_features(revealed, self.timezone)
            for feature in shaped["features"]:
                feature["properties"]["source"] = route.source_id
            features.extend(shaped["features"])
            if revealed:
                point = revealed[-1]
                key = (point.recorded_at, route.source_id, str(point.record_id))
                if latest is None or key > latest[0]:
                    latest = (key, point, route.source_label)
        return {"type": "FeatureCollection", "features": features}, latest


def build_day_replay(hub, day: date, *, visible_sources=None, limit=200, extra_providers=()):
    if not 1 <= limit <= 10_000:
        raise ValueError("replay detail limit must be 1–10000")
    timezone = hub.settings.default_timezone
    lower, upper = bounds(day, day, timezone)
    selected = None if visible_sources is None else frozenset(visible_sources)

    def enabled(source):
        return selected is None or source in selected

    items, coverage, values, providers, routes = [], [], [], [], []
    total = 0
    local_device = hub.sync_service.device_id()

    for sites in (False, True):
        collection = "site_usage" if sites else "app_usage"
        if not enabled(collection):
            continue
        model = HubBrowserTimeRow if sites else HubScreenTimeRow
        with hub.database.session() as session:
            origins = set(
                session.scalars(
                    select(HubHistorySyncRow.origin)
                    .join(
                        model,
                        func.json_extract(HubHistorySyncRow.key_json, "$[0]") == model.session_id,
                    )
                    .where(
                        HubHistorySyncRow.collection == collection,
                        HubHistorySyncRow.deleted.is_(False),
                        model.end > lower.replace(tzinfo=None),
                        model.start < upper.replace(tzinfo=None),
                    )
                )
            )
        origins.add(local_device)
        settings_key = "browser_time.settings" if sites else "screen_time.settings"
        settings = hub.settings_repository.get(settings_key, {})
        runtime = hub.browser_time_runtime if sites else hub.screen_time_runtime
        state = (
            "Paused"
            if runtime and not getattr(runtime, "running", False)
            else (
                "Not tracked"
                if isinstance(settings, dict) and settings.get("start_on_open") is False
                else "No records"
            )
        )
        for origin in sorted(origins):
            provider = UsageStatProvider(hub, day, timezone, sites=sites, device_id=origin)
            count = provider.count()
            current = "Recorded" if count else state
            provider.definition = StatDefinition(
                **(provider.definition.__dict__ | {"coverage": current})
            )
            providers.append(provider)
            coverage.append(
                Coverage(
                    collection,
                    provider.definition.source_label,
                    origin,
                    current,
                    "Recorded intervals only; gaps are unobserved. Current collection state does not describe past coverage.",
                )
            )
            items.extend(provider.items(limit))
            total += count
        if hub.settings_repository.get("sync.history.usage", False) is not True:
            coverage.append(
                Coverage(
                    collection,
                    "Other PCs' usage",
                    None,
                    "Not shared to this PC",
                    "History sharing is off here. Previously imported records remain reviewable.",
                )
            )

    if enabled("activity"):
        options = LogFilter(start=day, end=day, timezone=timezone, limit=limit)
        facts = hub.activity_repository.summary(options)
        count = facts["task_completion"] + facts["manual"]
        total += count
        for entry in hub.activity_repository.list(options, chronological=True):
            detail = (
                f"Logged duration: {entry.duration_minutes} minutes ({entry.duration_source}); no interval bounds"
                if entry.duration_minutes
                else ""
            )
            items.append(
                ReplayItem(
                    str(entry.entry_id),
                    "activity",
                    "activity",
                    entry.source_label,
                    entry.origin_device_id,
                    entry.description,
                    entry.occurred_at,
                    None,
                    "Event time",
                    "Activity",
                    str(entry.entry_id),
                    detail,
                )
            )
        coverage.append(
            Coverage(
                "activity",
                "Activity",
                None,
                "Recorded" if count else "No records",
                "Saved completion snapshots and user-entered progress; undone completions excluded.",
            )
        )

    sources = {source.source_id: source for source in hub.metrics_repository.sources()}
    if enabled("steps"):
        per_source = {}
        # UTC/display and reporting days can differ. Keep daily values on their reporting date.
        first = date.fromordinal(max(1, day.toordinal() - 2))
        last = date.fromordinal(min(date.max.toordinal(), day.toordinal() + 2))
        offset = 0
        while page := hub.metrics_repository.records(
            "steps", start=first, end=last, limit=1000, offset=offset
        ):
            for source_id, record in page:
                source = sources.get(source_id)
                if source is None:
                    continue
                records, buckets = per_source.setdefault(source_id, ([], []))
                if record.reporting_date == day:
                    values.append(
                        DayValue(
                            "steps",
                            source.name,
                            source_id,
                            "Steps · daily total",
                            record.value,
                            "count",
                            day,
                            record.timezone,
                            "Metrics",
                        )
                    )
                for bucket in record.step_buckets:
                    if lower < bucket.end <= upper:
                        buckets.append((bucket.end, bucket.count))
                        records.append(
                            ReplayItem(
                                f"{source_id}:{record.record_id}:{bucket.start.isoformat()}:{bucket.end.isoformat()}",
                                "steps",
                                "steps",
                                source.name,
                                source_id,
                                f"{bucket.count} steps",
                                max(lower, bucket.start),
                                bucket.end,
                                "Source bucket",
                                "Metrics",
                                record.record_id,
                                f"{(bucket.end - bucket.start).total_seconds():g}s bucket · reporting {record.reporting_date} · {record.timezone}",
                            )
                        )
            offset += len(page)
        for source_id, source in sources.items():
            if "steps" not in source.metric_ids:
                continue
            records, buckets = per_source.get(source_id, ([], []))
            records.sort(key=lambda item: (item.start, item.item_id))
            state = "Recorded" if buckets else "No records"
            daily = [
                value
                for value in values
                if value.source_id == "steps" and value.device_id == source_id
            ]
            if daily and (not buckets or sum(b[1] for b in buckets) != daily[0].value):
                state = "Incomplete"
            if source.revoked:
                state = "Disconnected"
            providers.append(
                BucketStatProvider(
                    StatDefinition(
                        f"steps:{source_id}",
                        "Timestamped steps",
                        "count",
                        "steps",
                        source.name,
                        source_id,
                        "Source interval buckets",
                        "elapsed_buckets",
                        "Existing metrics history",
                        state,
                    ),
                    tuple(records),
                    tuple(buckets),
                )
            )
            items.extend(records[:limit])
            total += len(records)
            coverage.append(
                Coverage(
                    "steps",
                    source.name,
                    source_id,
                    state,
                    "Only elapsed source buckets accumulate. Daily totals are not distributed across the day; sources are never added together.",
                )
            )
        if not sources:
            coverage.append(
                Coverage("steps", "Steps", None, "Not tracked", "No registered step source.")
            )

    if enabled("phone_usage"):
        phone_records = hub.phone_usage_repository.records(day, day, limit=10_000)
        for source_id, record in phone_records:
            if source_id in sources:
                values.append(
                    DayValue(
                        "phone_usage",
                        sources[source_id].name,
                        source_id,
                        record.app,
                        record.duration_millis / 1000,
                        "seconds",
                        record.day,
                        record.timezone,
                        "Screen time",
                    )
                )
        phone_totals = hub.phone_usage_repository.daily_totals(day)
        for source_id, zone, millis, count in phone_totals:
            if source_id in sources:
                coverage.append(
                    Coverage(
                        "phone_usage",
                        sources[source_id].name,
                        source_id,
                        "Incomplete"
                        if sum(row[3] for row in phone_totals) > 10_000
                        else "Recorded",
                        f"Complete daily app total: {millis / 1000:g} seconds · {count} app records · reporting {day} ({zone}). Up to 10,000 per-app details shown.",
                    )
                )
        coverage.append(
            Coverage(
                "phone_usage",
                "Phone app use",
                None,
                "Recorded" if phone_records else "No records",
                "Daily source-date totals only; no exact-time phone playback. Receipt and device sharing retain separate opt-ins.",
            )
        )
        for source_id, source in sources.items():
            if not any(
                value.source_id == "phone_usage" and value.device_id == source_id
                for value in values
            ):
                coverage.append(
                    Coverage(
                        "phone_usage",
                        source.name,
                        source_id,
                        "Disconnected"
                        if source.revoked
                        else "No records"
                        if hub.phone_usage_repository.permission(source_id)
                        else "Not shared to this PC",
                        "Phone usage receipt requires separate approval; previously imported daily totals remain reviewable.",
                    )
                )

    if enabled("travel"):
        for source_id, source in sources.items():
            count = hub.location_repository.count(source_id, lower, upper)
            permission, _ = hub.location_repository.permission(source_id)
            state = (
                "Incomplete"
                if count > 20_000
                else "Recorded"
                if count
                else "No records"
                if permission
                else "Not tracked"
            )
            if source.revoked:
                state = "Disconnected"
            records = hub.location_repository.records(source_id, lower, upper)
            if count:
                routes.append(ReplayRoute(source_id, source.name, records, count))
                total += count
                for record in records[:limit]:
                    items.append(
                        ReplayItem(
                            f"travel:{source_id}:{record.record_id}",
                            "travel",
                            "travel",
                            source.name,
                            source_id,
                            "Recorded route sample",
                            record.recorded_at,
                            None,
                            "Event time",
                            "Metrics",
                            str(record.record_id),
                            f"±{record.accuracy_m:g} m · session {str(record.session_id)[:12]} · {record.timezone}",
                        )
                    )
            coverage.append(
                Coverage(
                    "travel",
                    source.name,
                    source_id,
                    state,
                    f"{count} samples; first 20,000 per source available to playback. No travel mode or addresses inferred.",
                )
            )
        if not sources:
            coverage.append(
                Coverage("travel", "Travel", None, "Not tracked", "No registered travel source.")
            )

    if enabled("calendar"):
        scheduled = hub.calendar_today_items(day=day, timezone=timezone, limit=1000)
        for entry in scheduled:
            start = max(lower, utc(entry.starts_at))
            items.append(
                ReplayItem(
                    entry.item_id,
                    "calendar",
                    "calendar",
                    entry.source.display_name or "Calendar",
                    entry.origin_device_id,
                    entry.title,
                    start,
                    min(upper, utc(entry.ends_at)) if entry.ends_at else None,
                    "Scheduled",
                    "Calendar",
                    entry.item_id,
                    "Scheduled only; attendance is not observed.",
                )
            )
        total += len(scheduled)
        coverage.append(
            Coverage(
                "calendar",
                "Calendar",
                None,
                "Incomplete"
                if len(scheduled) == 1000
                else "Recorded"
                if scheduled
                else "No records",
                "Optional cached schedule; no refresh requested. Up to 1000 scheduled items; source snapshots may be partial or unavailable.",
            )
        )
        states = {
            "paused": "Paused",
            "offline": "Unavailable",
            "error": "Unavailable",
            "disconnected": "Disconnected",
            "permission_required": "Unavailable",
            "stale": "Incomplete",
        }
        for result in hub.calendar_results():
            coverage.append(
                Coverage(
                    "calendar",
                    result.source_id,
                    None,
                    states.get(result.state, "Recorded" if result.snapshot else "No records"),
                    f"Cached schedule only · source state: {result.state}. No provider refresh is requested.",
                )
            )
    coverage.append(
        Coverage("sleep", "Sleep", None, "Not tracked", "Sleep and music collection are deferred.")
    )
    for category, key in (("steps", "metrics"), ("travel", "travel")):
        if (
            enabled(category)
            and hub.settings_repository.get(f"sync.history.{key}", False) is not True
        ):
            coverage.append(
                Coverage(
                    category,
                    "Other PCs' " + key,
                    None,
                    "Not shared to this PC",
                    "Folder history sharing is off here; this does not change phone receipt or retained history.",
                )
            )
    for value in values:
        providers.append(
            DailyStatProvider(
                StatDefinition(
                    f"daily:{value.source_id}:{value.device_id}:{value.label}:{value.reporting_date}:{value.timezone}",
                    value.label,
                    value.unit,
                    value.source_id,
                    value.source_label,
                    value.device_id,
                    "Daily source-date total",
                    "daily_only",
                    "Existing imported history",
                    "Recorded",
                )
            )
        )
    for provider in extra_providers:
        if enabled(provider.definition.source_id):
            providers.append(provider)
            definition = provider.definition
            coverage.append(
                Coverage(
                    definition.source_id,
                    definition.source_label,
                    definition.device_id,
                    definition.coverage,
                    f"{definition.granularity} · {definition.permission} · {definition.privacy}",
                )
            )
            items.extend(provider.items(limit))
            total += provider.count()
    items.sort(key=lambda item: (item.start, item.source_id, item.device_id or "", item.item_id))
    return DayReplay(
        day,
        timezone,
        lower,
        upper,
        tuple(items[:limit]),
        total,
        tuple(values),
        tuple(coverage),
        tuple(providers),
        tuple(routes),
    )
