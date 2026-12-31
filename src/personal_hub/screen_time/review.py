"""Read-only device summaries of available PC intervals and phone daily totals."""

from dataclasses import dataclass

from sqlalchemy import func, select

from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import (
    HubBrowserTimeRow,
    HubPhoneUsageRow,
    HubScreenTimeRow,
    HubUsageEventRow,
)
from personal_hub.storage.usage_ownership import usage_ownership


@dataclass(frozen=True)
class DeviceUsageTotal:
    device_id: str
    identity: str
    seconds: int
    timezone: str
    daily_only: bool = False


def pc_usage_query(hub, website=False):
    """Apply original ownership and suppression, with an explicit legacy fallback."""
    model = HubBrowserTimeRow if website else HubScreenTimeRow
    ownership = usage_ownership("site_usage" if website else "app_usage")
    origin = func.coalesce(ownership.c.origin, hub.sync_service.device_id())
    query = (
        select(model, origin.label("origin"))
        .outerjoin(ownership, ownership.c.session_id == model.session_id)
        .where(func.coalesce(ownership.c.deleted, False).is_(False))
    )
    return model, origin, query


def usage_devices(hub):
    """Keep source choices stable even when a selected day has no history."""
    devices = {hub.sync_service.device_id()}
    with hub.database.session() as session:
        for website in (False, True):
            _, origin, query = pc_usage_query(hub, website)
            devices.update(session.scalars(query.with_only_columns(origin).distinct()))
        devices.update(
            session.scalars(
                select(HubPhoneUsageRow.source_id)
                .where(HubPhoneUsageRow.suppressed.is_(False))
                .distinct()
            )
        )
        devices.update(session.scalars(select(HubUsageEventRow.device_id).distinct()))
    return tuple(sorted(devices))


def device_usage_summary(hub, start, end, timezone, *, website=False, device_id=None):
    """Complete additive totals; phone dates retain their reporting timezone."""
    lower, upper = bounds(start, end, timezone)
    model, origin, query = pc_usage_query(hub, website)
    identity = model.domain if website else model.app
    seconds = (
        func.julianday(func.min(model.end, upper.replace(tzinfo=None)))
        - func.julianday(func.max(model.start, lower.replace(tzinfo=None)))
    ) * 86400
    query = query.with_only_columns(origin, identity, func.sum(seconds)).where(
        model.end > lower.replace(tzinfo=None), model.start < upper.replace(tzinfo=None)
    )
    if device_id is not None:
        query = query.where(origin == device_id)
    with hub.database.session() as session:
        totals = [
            DeviceUsageTotal(source, name, max(0, round(total)), timezone)
            for source, name, total in session.execute(query.group_by(origin, identity))
        ]
        if not website:
            phone = HubPhoneUsageRow
            app = func.json_extract(phone.payload, "$.app")
            zone = func.json_extract(phone.payload, "$.timezone")
            millis = func.json_extract(phone.payload, "$.duration_millis")
            query = select(phone.source_id, app, zone, func.sum(millis)).where(
                phone.suppressed.is_(False), phone.day >= str(start), phone.day <= str(end)
            )
            if device_id is not None:
                query = query.where(phone.source_id == device_id)
            totals.extend(
                DeviceUsageTotal(source, name, round(total / 1000), source_zone, True)
                for source, name, source_zone, total in session.execute(
                    query.group_by(phone.source_id, app, zone)
                )
            )
    return tuple(
        sorted(totals, key=lambda total: (total.device_id, total.identity, total.timezone))
    )
