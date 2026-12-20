"""Bounded, source-attributed review of simultaneous PC usage intervals."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import HubBrowserTimeRow, HubScreenTimeRow
from personal_hub.storage.usage_ownership import usage_ownership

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
    can_load_more = False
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
        can_load_more |= len(values) < min(total, MAX_TIMELINE_RECORDS)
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
    daily_totals = tuple(
        (source, zone, millis / 1000, count)
        for source, zone, millis, count in (
            hub.phone_usage_repository.daily_totals(day) if kind is None else ()
        )
    )
    intervals.sort(
        key=lambda record: (record.start, record.device_id, record.kind, record.session_id)
    )
    return DeviceTimeline(
        lower, upper, tuple(sorted(devices)), tuple(intervals), partial, can_load_more, daily_totals
    )
