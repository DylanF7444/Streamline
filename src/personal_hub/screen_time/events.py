"""Exact unlock and app-switch times, grouped into one record per device and UTC hour.

Hourly records keep long histories far below the shared-record limits while each
event retains its own millisecond. No window titles, content or paths are stored.
"""

import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, Field, field_validator, model_validator
from sqlalchemy import func, select

from personal_hub.metrics.contracts import Contract
from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import HubHistorySyncRow, HubUsageEventRow

HOUR_MS = 3_600_000
# Every timezone offset is a multiple of fifteen minutes, so quarter-hour groups
# can be placed in any reporting timezone without reading individual events.
QUARTER_MS = 900_000
# Bounds one record below the 256 KiB sync operation limit with the longest names.
MAX_HOURLY_EVENTS = 600
COLLECTION = "usage_events"
# Taking a screenshot interrupts an app rather than leaving it.
CAPTURE_TOOLS = frozenset({"screenclippinghost.exe", "snippingtool.exe"})


def _without_captures(switches):
    """Hide capture tools saved by earlier versions, and the return to the same app."""
    kept, last, captured = [], None, False
    for at, app in switches:
        if app in CAPTURE_TOOLS:
            captured = True
            continue
        if not (captured and app == last):
            kept.append((at, app))
        last, captured = app, False
    return kept


class AppSwitch(Contract):
    """``at`` is milliseconds after the record's hour; ``app`` is the app switched to."""

    at: int = Field(strict=True, ge=0, lt=HOUR_MS)
    app: str = Field(min_length=1, max_length=255)

    @field_validator("app")
    @classmethod
    def identifier_only(cls, value):
        if any(c in "\\/" or ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Store an app identifier, never a path")
        return value


class UsageEventHour(Contract):
    record_id: UUID = Field(default_factory=uuid4)
    device_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    platform: Literal["windows", "android"]
    hour: AwareDatetime
    unlocks: tuple[int, ...] = Field(default=(), max_length=MAX_HOURLY_EVENTS)
    switches: tuple[AppSwitch, ...] = Field(default=(), max_length=MAX_HOURLY_EVENTS)
    # Events are only ever appended, so their count orders versions of one hour.
    revision: int = Field(strict=True, ge=1, le=2 * MAX_HOURLY_EVENTS)

    @field_validator("unlocks", mode="before")
    @classmethod
    def whole_milliseconds(cls, values):
        if any(type(value) is not int or not 0 <= value < HOUR_MS for value in values):
            raise ValueError("Unlock times must be milliseconds within their hour")
        return values

    @model_validator(mode="after")
    def consistent_hour(self):
        hour = self.hour.astimezone(UTC)
        if (hour.minute, hour.second, hour.microsecond) != (0, 0, 0):
            raise ValueError("Usage events must be grouped by whole UTC hours")
        if not 2000 <= hour.year <= 2100:
            raise ValueError("Usage event hour is out of range")
        times = [switch.at for switch in self.switches]
        if list(self.unlocks) != sorted(self.unlocks) or times != sorted(times):
            raise ValueError("Usage events must be in time order")
        if self.revision != len(self.unlocks) + len(self.switches):
            raise ValueError("Usage event revision must equal its event count")
        return self

    @property
    def hour_ms(self):
        return epoch_ms(self.hour)


@dataclass(frozen=True)
class ObservedSwitch:
    at: datetime
    app: str


@dataclass(frozen=True)
class UsageEvent:
    device_id: str
    kind: str  # "unlock" or "switch"
    at: datetime
    app: str | None


@dataclass(frozen=True)
class UsageEventSummary:
    """Complete totals for the selected dates; ``hours`` are local hours of the day."""

    devices: dict[str, tuple[int, int]]
    apps: dict[str, int]
    app_devices: dict[str, tuple[str, ...]]
    unlock_hours: tuple[int, ...]
    switch_hours: tuple[int, ...]

    @property
    def unlocks(self):
        return sum(unlocks for unlocks, _ in self.devices.values())

    @property
    def switches(self):
        return sum(switches for _, switches in self.devices.values())


def epoch_ms(value):
    return (value - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(milliseconds=1)


def from_epoch_ms(value):
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=value)


class UsageEventRepository:
    def __init__(self, database):
        self.database = database

    def record_switches(self, device_id, switches):
        """Append this PC's switches; hours already deleted start as new records."""
        from personal_hub.sync.history import track_local_usage

        hours = {}
        for switch in switches:
            hour, at = divmod(epoch_ms(switch.at), HOUR_MS)
            hours.setdefault(hour * HOUR_MS, []).append(AppSwitch(at=at, app=switch.app))
        with self.database.session() as session:
            for hour_ms, added in hours.items():
                row = session.scalar(
                    select(HubUsageEventRow)
                    .where(
                        HubUsageEventRow.device_id == device_id,
                        HubUsageEventRow.hour_ms == hour_ms,
                    )
                    .limit(1)
                )
                old = UsageEventHour.model_validate_json(row.payload_json) if row else None
                saved = old.switches if old else ()
                # A full hour stays as it is: its revision, the event count, cannot grow.
                added = added[: MAX_HOURLY_EVENTS - len(saved)]
                merged = sorted((*saved, *added), key=lambda s: s.at)
                unlocks = old.unlocks if old else ()
                record = UsageEventHour(
                    record_id=old.record_id if old else uuid4(),
                    device_id=device_id,
                    platform="windows",
                    hour=from_epoch_ms(hour_ms),
                    unlocks=unlocks,
                    switches=tuple(merged),
                    revision=len(unlocks) + len(merged),
                )
                if record == old:
                    continue
                if row is None:
                    row = HubUsageEventRow(record_id=str(record.record_id))
                    session.add(row)
                row.device_id, row.hour_ms = device_id, hour_ms
                row.payload_json = record.model_dump_json()
                track_local_usage(session, COLLECTION, record.record_id)

    @staticmethod
    def _hours(session, lower, upper, device_id, *, newest=False):
        """Stream validated hourly records overlapping the range as plain JSON.

        One pass over compact records is several times faster than expanding every
        event in SQL, which matters because reviews can span years.
        """
        order = HubUsageEventRow.hour_ms.desc() if newest else HubUsageEventRow.hour_ms
        query = (
            select(
                HubUsageEventRow.device_id, HubUsageEventRow.hour_ms, HubUsageEventRow.payload_json
            )
            .where(HubUsageEventRow.hour_ms > lower - HOUR_MS, HubUsageEventRow.hour_ms < upper)
            .order_by(order)
        )
        if device_id:
            query = query.where(HubUsageEventRow.device_id == device_id)
        for source, hour, payload in session.execute(query.execution_options(yield_per=500)):
            record = json.loads(payload)
            unlocks = record["unlocks"]
            switches = _without_captures([(item["at"], item["app"]) for item in record["switches"]])
            if hour < lower or hour + HOUR_MS > upper:
                unlocks = [at for at in unlocks if lower <= hour + at < upper]
                switches = [item for item in switches if lower <= hour + item[0] < upper]
            yield source, hour, unlocks, switches

    def summary(self, start, end, timezone, *, device_id=None):
        zone = ZoneInfo(timezone)
        lower, upper = (epoch_ms(value) for value in bounds(start, end, timezone))
        devices, apps, app_devices = {}, Counter(), {}
        unlock_hours, switch_hours = [0] * 24, [0] * 24
        with self.database.session() as session:
            for source, hour, unlocks, switches in self._hours(session, lower, upper, device_id):
                if not unlocks and not switches:
                    continue
                totals = devices.setdefault(source, [0, 0])
                totals[0] += len(unlocks)
                totals[1] += len(switches)
                names = Counter(app for _, app in switches)
                apps.update(names)
                for app in names:
                    app_devices.setdefault(app, set()).add(source)
                for hours, times in (
                    (unlock_hours, unlocks),
                    (switch_hours, [at for at, _ in switches]),
                ):
                    for quarter, count in Counter(at // QUARTER_MS for at in times).items():
                        local = from_epoch_ms(hour + quarter * QUARTER_MS).astimezone(zone)
                        hours[local.hour] += count
        return UsageEventSummary(
            {source: tuple(totals) for source, totals in sorted(devices.items())},
            dict(apps),
            {app: tuple(sorted(sources)) for app, sources in app_devices.items()},
            tuple(unlock_hours),
            tuple(switch_hours),
        )

    def events(self, start, end, timezone, *, device_id=None, kind=None, limit=200):
        """Newest events first, reading only as many hours as the page needs."""
        if not 1 <= limit <= 10_000:
            raise ValueError("Invalid usage event page")
        lower, upper = (epoch_ms(value) for value in bounds(start, end, timezone))
        found, last_hour = [], None
        with self.database.session() as session:
            for source, hour, unlocks, switches in self._hours(
                session, lower, upper, device_id, newest=True
            ):
                # Devices share an hour, so finish it before deciding the page is full.
                if hour != last_hour and len(found) >= limit:
                    break
                last_hour = hour
                if kind != "switch":
                    found += [(hour + at, "unlock", source, None) for at in unlocks]
                if kind != "unlock":
                    found += [(hour + at, "switch", source, app) for at, app in switches]
        found.sort(key=lambda event: event[:3], reverse=True)
        return tuple(
            UsageEvent(source, name, from_epoch_ms(at), app)
            for at, name, source, app in found[:limit]
        )

    def devices(self):
        with self.database.session() as session:
            return tuple(
                session.scalars(
                    select(HubUsageEventRow.device_id)
                    .distinct()
                    .order_by(HubUsageEventRow.device_id)
                )
            )

    def all(self):
        with self.database.session() as session:
            return tuple(
                UsageEventHour.model_validate_json(payload)
                for payload in session.scalars(
                    select(HubUsageEventRow.payload_json).order_by(
                        HubUsageEventRow.hour_ms, HubUsageEventRow.record_id
                    )
                )
            )

    def delete_range(self, start, end, timezone, *, platform, device_id=None, preview=False):
        """Delete whole hourly records overlapping the local dates."""
        lower, upper = (epoch_ms(value) for value in bounds(start, end, timezone))
        query = select(HubUsageEventRow).where(
            HubUsageEventRow.hour_ms > lower - HOUR_MS,
            HubUsageEventRow.hour_ms < upper,
            func.json_extract(HubUsageEventRow.payload_json, "$.platform") == platform,
        )
        if device_id:
            query = query.where(HubUsageEventRow.device_id == device_id)
        with self.database.session() as session:
            rows = session.scalars(query).all()
            if not preview:
                erase_rows(session, rows)
            return len(rows)


def erase_rows(session, rows):
    """Remove records and retain content-free deletion markers for shared peers."""
    from personal_hub.sync.history import identity

    now = datetime.now(UTC).replace(tzinfo=None)
    for row in rows:
        meta = session.get(HubHistorySyncRow, (COLLECTION, identity(COLLECTION, [row.record_id])))
        if meta:
            meta.deleted = True
            meta.updated_at = max(now, meta.updated_at + timedelta(microseconds=1))
        session.delete(row)


def erase_device(session, device_id):
    rows = session.scalars(
        select(HubUsageEventRow).where(HubUsageEventRow.device_id == device_id)
    ).all()
    erase_rows(session, rows)
    return len(rows)
