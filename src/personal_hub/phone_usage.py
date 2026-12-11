"""Separately approved Android daily app totals; never inferred from Windows time."""

import hashlib
from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator
from sqlalchemy import func, select

from personal_hub.metrics.contracts import Contract
from personal_hub.storage.database import HubPhoneUsageRow


class PhoneUsage(Contract):
    record_id: UUID
    day: date
    timezone: str = Field(max_length=100)
    app: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.]{0,254}$")
    duration_millis: int = Field(strict=True, ge=0, le=90_000_000)
    revision: int = Field(strict=True, ge=1, le=9_007_199_254_740_991)

    @model_validator(mode="after")
    def valid_zone(self):
        ZoneInfo(self.timezone)
        return self


class PhoneUsageBatch(Contract):
    format: str = Field(
        default="personal-hub-phone-usage-v1", pattern="^personal-hub-phone-usage-v1$"
    )
    source_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    records: tuple[PhoneUsage, ...] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def distinct(self):
        if len({r.record_id for r in self.records}) != len(self.records):
            raise ValueError("duplicate phone usage identity")
        return self


def permission_key(source_id):
    return "phone_usage.permission." + hashlib.sha256(source_id.encode()).hexdigest()[:40]


def received_key(source_id):
    return "phone_usage.last_received." + hashlib.sha256(source_id.encode()).hexdigest()[:40]


class PhoneUsageRepository:
    def __init__(self, database, metrics, settings):
        self.database, self.metrics, self.settings = database, metrics, settings

    def permission(self, source_id):
        return self.settings.get(permission_key(source_id), False) is True

    def last_received_at(self, source_id):
        value = self.settings.get(received_key(source_id))
        if not isinstance(value, str):
            return None
        try:
            timestamp = datetime.fromisoformat(value)
        except ValueError:
            return None
        return timestamp.astimezone(UTC) if timestamp.tzinfo is not None else None

    def configure(self, source_id, enabled):
        source = self.metrics.source(source_id)
        if type(enabled) is not bool or source is None or source.revoked or source.history_only:
            raise ValueError("approve an active source on this PC first")
        self.settings.set(permission_key(source_id), enabled)

    def ingest(self, batch, *, allowed=lambda: True):
        batch = PhoneUsageBatch.model_validate(batch)
        accepted = unchanged = suppressed = 0
        with self.metrics.lock, self.database.session() as session:
            source = self.metrics.source(batch.source_id)
            if (
                not allowed()
                or source is None
                or source.revoked
                or source.history_only
                or not self.permission(batch.source_id)
            ):
                raise PermissionError("phone screen-time receipt is not approved")
            for record in batch.records:
                from personal_hub.sync.history import suppressed as shared_suppressed

                if shared_suppressed(
                    session, "phone_usage", batch.source_id, str(record.record_id)
                ):
                    suppressed += 1
                    continue
                row = session.get(HubPhoneUsageRow, (batch.source_id, str(record.record_id)))
                if row and row.suppressed:
                    suppressed += 1
                    continue
                if row:
                    old = PhoneUsage.model_validate_json(row.payload)
                    if (old.day, old.app, old.timezone) != (
                        record.day,
                        record.app,
                        record.timezone,
                    ):
                        raise ValueError("phone usage identity cannot change")
                    if record.revision < old.revision:
                        unchanged += 1
                        continue
                    if record.revision == old.revision:
                        if record != old:
                            raise ValueError("conflicting phone usage revision")
                        unchanged += 1
                        continue
                else:
                    row = HubPhoneUsageRow(
                        source_id=batch.source_id, record_id=str(record.record_id)
                    )
                    session.add(row)
                row.day, row.payload, row.suppressed = (
                    str(record.day),
                    record.model_dump_json(),
                    False,
                )
                accepted += 1
            if not allowed() or not self.permission(batch.source_id):
                raise PermissionError("phone screen-time receipt paused")
        self.settings.set(received_key(batch.source_id), datetime.now(UTC).isoformat())
        return {"accepted": accepted, "unchanged": unchanged, "suppressed": suppressed}

    def records(self, start, end, *, limit=None, offset=0):
        if (limit is not None and not 1 <= limit <= 10_000) or offset < 0:
            raise ValueError("invalid phone usage page bounds")
        query = (
            select(HubPhoneUsageRow)
            .where(
                HubPhoneUsageRow.suppressed.is_(False),
                HubPhoneUsageRow.day >= str(start),
                HubPhoneUsageRow.day <= str(end),
            )
            .order_by(HubPhoneUsageRow.day, HubPhoneUsageRow.source_id, HubPhoneUsageRow.record_id)
        )
        if limit is not None:
            query = query.limit(limit)
        query = query.offset(offset)
        with self.database.session() as session:
            return tuple(
                (row.source_id, PhoneUsage.model_validate_json(row.payload))
                for row in session.scalars(query)
            )

    def daily_totals(self, day):
        """Complete source/timezone totals, independent of per-app detail pagination."""
        zone = func.json_extract(HubPhoneUsageRow.payload, "$.timezone")
        duration = func.json_extract(HubPhoneUsageRow.payload, "$.duration_millis")
        with self.database.session() as session:
            return tuple(
                session.execute(
                    select(HubPhoneUsageRow.source_id, zone, func.sum(duration), func.count())
                    .where(HubPhoneUsageRow.suppressed.is_(False), HubPhoneUsageRow.day == str(day))
                    .group_by(HubPhoneUsageRow.source_id, zone)
                    .order_by(HubPhoneUsageRow.source_id, zone)
                )
            )

    def delete(self, start, end, *, source_id=None, apply=False):
        with self.metrics.lock, self.database.session() as session:
            query = select(HubPhoneUsageRow).where(
                HubPhoneUsageRow.suppressed.is_(False),
                HubPhoneUsageRow.day >= str(start),
                HubPhoneUsageRow.day <= str(end),
            )
            if source_id:
                query = query.where(HubPhoneUsageRow.source_id == source_id)
            rows = list(session.scalars(query))
            if apply:
                for row in rows:
                    row.payload, row.suppressed, row.day = None, True, ""
            return len(rows)
