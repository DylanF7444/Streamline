"""Bounded, source-attributed review of simultaneous PC usage intervals."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, true

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import HubBrowserTimeRow, HubPhoneUsageRow, HubScreenTimeRow
from personal_hub.storage.usage_ownership import usage_ownership

# Phone Home and system screens sit between almost every pair of apps. They stay in daily
# totals but are left out of session lists. Android has no fixed name for a Home app, so
# this lists the common ones; the phone itself asks Android.
PHONE_HOME_SCREENS = (
    "android",
    "com.android.intentresolver",
    "com.android.launcher",
    "com.android.launcher3",
    "com.android.permissioncontroller",
    "com.android.systemui",
    "com.google.android.apps.nexuslauncher",
    "com.google.android.permissioncontroller",
    "com.microsoft.launcher",
    "com.miui.home",
    "com.oneplus.launcher",
    "com.oppo.launcher",
    "com.sec.android.app.launcher",
    "com.teslacoilsw.launcher",
)
MAX_TIMELINE_RECORDS = 10_000  # Per kind, across all devices, even at the largest page.


@dataclass(frozen=True)
class DeviceTimelineInterval:
    device_id: str
    kind: str
    identity: str
    browser: str | None
    start: datetime
    end: datetime
    session_id: str

    @property
    def key(self):
        return self.device_id, self.kind, self.session_id


@dataclass(frozen=True)
class DeviceTimeline:
    lower: datetime
    upper: datetime
    devices: tuple[str, ...]
    intervals: tuple[DeviceTimelineInterval, ...]
    partial: bool
    can_load_more: bool
    # Existing phone totals retain their source's own date/timezone semantics.
    daily_totals: tuple[tuple[str, str, float, int], ...]


def device_timeline(hub, day, timezone, *, limit=200, device_id=None, start_day=None, kind=None):
    """No inferred positions for daily-only sources and no cross-device deduplication."""
    if not 1 <= limit <= MAX_TIMELINE_RECORDS:
        raise ValueError("Invalid timeline page bounds")
    lower, upper = bounds(start_day or day, day, timezone)
    local = hub.sync_service.device_id()
    devices = {local}
    intervals = []
    partial = False
    pending_kinds = set()
    for collection, record_kind, model, contract in (
        ("app_usage", "Apps", HubScreenTimeRow, ScreenTimeSession),
        ("site_usage", "Websites", HubBrowserTimeRow, BrowserTimeSession),
    ):
        if kind is not None and kind != record_kind:
            continue
        ownership = usage_ownership(collection)
        origin = func.coalesce(ownership.c.origin, local)
        base = (
            select(model.payload_json, origin.label("origin"), model.start, model.session_id)
            .outerjoin(ownership, ownership.c.session_id == model.session_id)
            .where(
                func.coalesce(ownership.c.deleted, False).is_(False),
                model.end > lower.replace(tzinfo=None),
                model.start < upper.replace(tzinfo=None),
            )
        )
        with hub.database.session() as session:
            sources = base.subquery()
            counts = dict(
                session.execute(
                    select(sources.c.origin, func.count()).group_by(sources.c.origin)
                ).all()
            )
            devices.update(counts)
            if device_id is not None:
                base = base.where(origin == device_id)
            rows = base.add_columns(
                func.row_number()
                .over(partition_by=origin, order_by=(model.start, model.session_id))
                .label("position")
            ).subquery()
            # Rank-first ordering gives every source a fair first page; one busy
            # device cannot consume the global cap before another is represented.
            values = session.execute(
                select(rows.c.payload_json, rows.c.origin)
                .where(rows.c.position <= limit)
                .order_by(rows.c.position, rows.c.origin)
                .limit(MAX_TIMELINE_RECORDS)
            ).all()
        total = sum(counts.values()) if device_id is None else counts.get(device_id, 0)
        partial |= len(values) < total
        if len(values) < min(total, MAX_TIMELINE_RECORDS):
            pending_kinds.add(record_kind)
        for payload, source in values:
            record = contract.model_validate_json(payload)
            intervals.append(
                DeviceTimelineInterval(
                    source,
                    record_kind,
                    record.domain if record_kind == "Websites" else record.app,
                    record.browser if record_kind == "Websites" else None,
                    max(record.start, lower),
                    min(record.end, upper),
                    str(record.session_id),
                )
            )
    if kind in (None, "Apps"):
        # Expand bounded validated arrays in SQLite: no unbounded Python payload scan.
        spans = func.json_each(HubPhoneUsageRow.payload, "$.intervals").table_valued("value")
        start = func.json_extract(spans.c.value, "$.start")
        end = func.json_extract(spans.c.value, "$.end")
        base = (
            select(
                HubPhoneUsageRow.source_id.label("origin"),
                HubPhoneUsageRow.record_id,
                func.json_extract(HubPhoneUsageRow.payload, "$.app").label("app"),
                start.label("start"),
                end.label("end"),
            )
            .join(spans, true())
            .where(
                HubPhoneUsageRow.suppressed.is_(False),
                HubPhoneUsageRow.day >= str((start_day or day) - timedelta(days=1)),
                HubPhoneUsageRow.day <= str(day + timedelta(days=1)),
                func.json_extract(HubPhoneUsageRow.payload, "$.app").not_in(PHONE_HOME_SCREENS),
                func.julianday(end) > func.julianday(lower.isoformat()),
                func.julianday(start) < func.julianday(upper.isoformat()),
            )
        ).subquery()
        with hub.database.session() as session:
            counts = dict(
                session.execute(select(base.c.origin, func.count()).group_by(base.c.origin)).all()
            )
            devices.update(counts)
            rows = select(
                base,
                func.row_number()
                .over(partition_by=base.c.origin, order_by=(base.c.start, base.c.record_id))
                .label("position"),
            )
            if device_id is not None:
                rows = rows.where(base.c.origin == device_id)
            ranked = rows.subquery()
            values = session.execute(
                select(ranked)
                .where(ranked.c.position <= limit)
                .order_by(ranked.c.position, ranked.c.origin)
                .limit(MAX_TIMELINE_RECORDS)
            ).all()
        total = sum(counts.values()) if device_id is None else counts.get(device_id, 0)
        partial |= len(values) < total
        if len(values) < min(total, MAX_TIMELINE_RECORDS):
            pending_kinds.add("Apps")
        for row in values:
            start_at = datetime.fromisoformat(row.start).astimezone(UTC)
            end_at = datetime.fromisoformat(row.end).astimezone(UTC)
            intervals.append(
                DeviceTimelineInterval(
                    row.origin,
                    "Apps",
                    row.app,
                    None,
                    max(start_at, lower),
                    min(end_at, upper),
                    f"{row.record_id}/{row.start}",
                )
            )
    # Fair source ordering also applies to the shared PC + phone Apps budget.
    kept = []
    for record_kind in ("Apps", "Websites"):
        by_source = {}
        for record in sorted(intervals, key=lambda r: (r.start, r.session_id)):
            if record.kind == record_kind:
                by_source.setdefault(record.device_id, []).append(record)
        fair = sorted(
            (index, source, record)
            for source, records in by_source.items()
            for index, record in enumerate(records)
        )
        partial |= len(fair) > MAX_TIMELINE_RECORDS
        kept.extend(record for _, _, record in fair[:MAX_TIMELINE_RECORDS])
        if len(fair) >= MAX_TIMELINE_RECORDS:
            pending_kinds.discard(record_kind)
    can_load_more = bool(pending_kinds)
    intervals = kept
    daily_totals = tuple(
        (source, zone, millis / 1000, count)
        for source, zone, millis, count in (
            hub.phone_usage_repository.daily_totals(day, unpositioned_only=True)
            if kind is None
            else ()
        )
    )
    intervals.sort(
        key=lambda record: (record.start, record.device_id, record.kind, record.session_id)
    )
    return DeviceTimeline(
        lower, upper, tuple(sorted(devices)), tuple(intervals), partial, can_load_more, daily_totals
    )
