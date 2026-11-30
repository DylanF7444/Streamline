"""Transactional location permissions, bounded history and deletion replay protection."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.storage.database import HubLocationPermissionRow, HubLocationSampleRow


def naive(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("location ranges require explicit timezones")
    return value.astimezone(UTC).replace(tzinfo=None)


class LocationRepository:
    MAX_IDENTITIES = 500_000

    def __init__(self, database, metrics, *, clock=lambda: datetime.now(UTC)):
        self.database, self.metrics, self.clock = database, metrics, clock
        self.lock = metrics.lock

    def permission(self, source_id):
        if not source_id:
            return False, 90
        with self.database.session() as session:
            row = session.get(HubLocationPermissionRow, source_id)
            return (row.enabled, row.retention_days) if row else (False, 90)

    def configure(self, source_id, *, enabled, retention_days=90):
        if not isinstance(enabled, bool) or not 1 <= retention_days <= 365:
            raise ValueError("choose explicit location permission and 1–365 retention days")
        with self.lock, self.database.session() as session:
            source = self.metrics.source(source_id)
            if source is None or source.revoked or source.history_only:
                raise ValueError("register an active device first")
            row = session.get(HubLocationPermissionRow, source_id)
            if row is None:
                row = HubLocationPermissionRow(source_id=source_id)
                session.add(row)
            row.enabled, row.retention_days = enabled, retention_days
        self.cleanup()

    def ingest(self, batch: LocationBatch, *, allowed=lambda: True):
        batch = LocationBatch.model_validate(batch.model_dump())
        self.cleanup()
        accepted = unchanged = suppressed = 0
        with self.lock, self.database.session() as session:
            source = self.metrics.source(batch.source_id)
            permission = session.get(HubLocationPermissionRow, batch.source_id)
            if (
                source is None
                or source.revoked
                or source.history_only
                or not permission
                or not permission.enabled
            ):
                raise PermissionError("device is not approved for location history")
            now = self.clock()
            count = session.scalar(select(func.count()).select_from(HubLocationSampleRow))
            for record in batch.records:
                if not allowed():
                    raise ValueError("location ingestion is paused")
                if record.recorded_at > now + timedelta(minutes=5):
                    raise ValueError("phone clock is ahead of Hub")
                key = (batch.source_id, str(record.record_id))
                from personal_hub.sync.history import suppressed as shared_suppressed

                if shared_suppressed(session, "locations", *key):
                    suppressed += 1
                    continue
                row = session.get(HubLocationSampleRow, key)
                if (row and row.suppressed) or (
                    permission.discard_before
                    and naive(record.recorded_at) < permission.discard_before
                ):
                    suppressed += 1
                    continue
                if row:
                    if LocationSample.model_validate_json(row.payload) != record:
                        raise ValueError("conflicting location record identity")
                    unchanged += 1
                    continue
                if count >= self.MAX_IDENTITIES:
                    raise ValueError("location storage limit reached")
                session.add(
                    HubLocationSampleRow(
                        source_id=batch.source_id,
                        record_id=str(record.record_id),
                        recorded_at=naive(record.recorded_at),
                        payload=record.model_dump_json(),
                        suppressed=False,
                    )
                )
                session.flush()
                count += 1
                accepted += 1
            if not allowed():
                raise ValueError("location ingestion is paused")
        return {"accepted": accepted, "unchanged": unchanged, "suppressed": suppressed}

    def records(self, source_id, start=None, end=None, *, limit=20_000, offset=0):
        if not 1 <= limit <= 20_000 or offset < 0:
            raise ValueError("invalid location page bounds")
        query = (
            self._range(source_id, start, end)
            .order_by(HubLocationSampleRow.recorded_at, HubLocationSampleRow.record_id)
            .limit(limit)
            .offset(offset)
        )
        with self.database.session() as session:
            return tuple(
                LocationSample.model_validate_json(row.payload) for row in session.scalars(query)
            )

    @staticmethod
    def _range(source_id, start, end):
        query = select(HubLocationSampleRow).where(
            HubLocationSampleRow.source_id == source_id,
            HubLocationSampleRow.suppressed.is_(False),
        )
        if start is not None:
            query = query.where(HubLocationSampleRow.recorded_at >= naive(start))
        if end is not None:
            query = query.where(HubLocationSampleRow.recorded_at < naive(end))
        return query

    def count(self, source_id, start=None, end=None):
        with self.database.session() as session:
            return session.scalar(
                select(func.count()).select_from(self._range(source_id, start, end).subquery())
            )

    def delete(self, source_id, start, end, *, apply=False):
        with self.lock, self.database.session() as session:
            rows = session.scalars(self._range(source_id, start, end))
            count = 0
            for row in rows:
                count += 1
                if apply:
                    row.payload, row.recorded_at, row.suppressed = None, None, True
            return count

    def cleanup(self, *, now=None):
        removed = 0
        with self.lock, self.database.session() as session:
            for permission in session.scalars(select(HubLocationPermissionRow)):
                cutoff = naive((now or self.clock()) - timedelta(days=permission.retention_days))
                permission.discard_before = max(permission.discard_before or cutoff, cutoff)
                rows = session.scalars(
                    self._range(
                        permission.source_id, None, permission.discard_before.replace(tzinfo=UTC)
                    )
                )
                for row in rows:
                    row.payload, row.recorded_at, row.suppressed = None, None, True
                    removed += 1
        return removed
