"""Opt-in replication of collected history without copying collection authority.

Raw records remain in the native repositories, so ordinary review, backup and deletion
continue to work. The metadata table stores only opaque identities, ownership, hashes
and change clocks. History deletion is permanent for that record identity across peers.
"""

import base64
import hashlib
import json
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from sqlalchemy import delete, func, select, tuple_, update

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.browser_time.favicons import FaviconStore, decode_favicon
from personal_hub.location_history.contracts import LocationSample
from personal_hub.metrics.contracts import Contract, Measurement, MetricDefinition, MetricSource
from personal_hub.phone_app_icons import validate_app_label
from personal_hub.phone_usage import PhoneUsage
from personal_hub.places.contracts import MAX_PLACES, MAX_VISITS, Place, Visit
from personal_hub.playback.contracts import MAX_PLAYBACK_RECORDS, PlaybackInterval
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.screen_time.events import UsageEventHour, erase_device
from personal_hub.storage.database import (
    HubBrowserTimeRow,
    HubHistorySyncRow,
    HubLocationPermissionRow,
    HubLocationSampleRow,
    HubMeasurementRow,
    HubMetricDefinitionRow,
    HubMetricSourceRow,
    HubPhoneUsageRow,
    HubPlaceRow,
    HubPlaybackRow,
    HubScreenTimeRow,
    HubSettingRow,
    HubUsageEventRow,
    HubVisitRow,
)
from personal_hub.sync.contracts import SyncRecord, SyncTombstone

CATEGORIES = {
    "usage": ("app_usage", "site_usage", "phone_usage", "usage_events"),
    "metrics": ("measurements",),
    "travel": ("locations",),
    "places": ("places", "visits"),
    "playback": ("media_usage",),
}
HISTORY_COLLECTIONS = frozenset(
    {"metric_definitions", "metric_sources"} | {c for group in CATEGORIES.values() for c in group}
)


class HistorySource(Contract):
    source_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    name: str = Field(min_length=1, max_length=120)
    metric_ids: tuple[str, ...] = Field(min_length=1, max_length=64)
    reporting_timezone: str | None = Field(default=None, max_length=100)


class HistoryPayload(Contract):
    origin: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    source_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    data: dict
    restored_at: datetime | None = None
    icon_rgba: str | None = Field(default=None, min_length=5464, max_length=5464, strict=True)
    app_label: str | None = Field(default=None, min_length=1, max_length=160, strict=True)

    @field_validator("app_label")
    @classmethod
    def valid_app_label(cls, value):
        return validate_app_label(value) if value is not None else None

    @field_validator("icon_rgba")
    @classmethod
    def valid_icon(cls, value):
        if value is not None:
            decode_favicon(value)
        return value


SPECS = {
    "metric_definitions": (HubMetricDefinitionRow, MetricDefinition, "payload", "metric_id"),
    "metric_sources": (HubMetricSourceRow, HistorySource, "payload", "source_id"),
    "measurements": (HubMeasurementRow, Measurement, "payload", "record_id"),
    "locations": (HubLocationSampleRow, LocationSample, "payload", "record_id"),
    "app_usage": (HubScreenTimeRow, ScreenTimeSession, "payload_json", "session_id"),
    "site_usage": (HubBrowserTimeRow, BrowserTimeSession, "payload_json", "session_id"),
    "media_usage": (HubPlaybackRow, PlaybackInterval, "payload_json", "session_id"),
    "phone_usage": (HubPhoneUsageRow, PhoneUsage, "payload", "record_id"),
    "usage_events": (HubUsageEventRow, UsageEventHour, "payload_json", "record_id"),
    "places": (HubPlaceRow, Place, "payload_json", "place_id"),
    "visits": (HubVisitRow, Visit, "payload_json", "visit_id"),
}
SOURCED = frozenset({"measurements", "locations", "phone_usage"})
# Their payload names the device that observed them, which must also be the origin.
DEVICE_OWNED = frozenset({"media_usage", "usage_events"})


def identity(collection, key):
    return hashlib.sha256(
        json.dumps([collection, *key], separators=(",", ":")).encode()
    ).hexdigest()


def normalize_legacy_phone_identities(snapshot):
    """Repair verified Android 0.8.4 slash-escaped step hashes before merging.

    Android's platform JSONArray escapes '/', unlike its JVM test implementation.
    Only accept the exact legacy hash of the validated record's native identity;
    arbitrary hashes still fail the ordinary history validation.
    """
    records = []
    for record in snapshot.records:
        if record.collection == "measurements":
            wrapper = HistoryPayload.model_validate(record.payload)
            value = Measurement.model_validate_json(json.dumps(wrapper.data))
            key = [wrapper.source_id, value.record_id]
            canonical = identity(record.collection, key)
            encoded = json.dumps([record.collection, *key], separators=(",", ":"))
            legacy = hashlib.sha256(encoded.replace("/", "\\/").encode()).hexdigest()
            if record.record_id != canonical and record.record_id == legacy:
                record = record.model_copy(update={"record_id": canonical})
        records.append(record)
    # Revalidate duplicates after normalization rather than bypassing snapshot bounds.
    return type(snapshot).model_validate(
        snapshot.model_copy(update={"records": tuple(records)}).model_dump()
    )


def suppressed(session, collection, *key):
    row = session.get(HubHistorySyncRow, (collection, identity(collection, key)))
    return bool(row and row.deleted)


def restore_identity(session, collection, *key):
    row = session.get(HubHistorySyncRow, (collection, identity(collection, key)))
    if row:
        row.restored_at = max(
            datetime.now(UTC).replace(tzinfo=None), row.updated_at + timedelta(microseconds=1)
        )
        row.updated_at = row.restored_at
        row.deleted, row.digest, row.key_json = False, "", json.dumps(key)


def track_local_usage(session, collection, record_id):
    """Record original PC identity even before sharing is enabled or a backup is made."""
    device = session.get(HubSettingRow, "sync.device_id")
    if device is None:
        device = HubSettingRow(key="sync.device_id", value_json=json.dumps(uuid4().hex))
        session.add(device)
    key = [str(record_id)]
    meta = session.get(HubHistorySyncRow, (collection, identity(collection, key)))
    if meta is None:
        meta = HubHistorySyncRow(
            collection=collection,
            record_id=identity(collection, key),
            origin=json.loads(device.value_json),
            key_json=json.dumps(key),
            digest="",
            updated_at=datetime.now(UTC).replace(tzinfo=None),
            deleted=False,
        )
        session.add(meta)
    return meta


def digest(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _native_rows(session, parsed):
    """Fetch bounded batches and retain ORM rows for all validation lookups."""
    keys = {}
    for record, _, _, key in parsed:
        keys.setdefault(record.collection, set()).add(tuple(key))
    result = {}
    for collection, identifiers in keys.items():
        row_type, _, _, id_column = SPECS[collection]
        columns = [getattr(row_type, id_column)]
        if collection in SOURCED:
            columns.insert(0, row_type.source_id)
        identifiers = list(identifiers)
        for offset in range(0, len(identifiers), 400):
            rows = session.scalars(
                select(row_type).where(tuple_(*columns).in_(identifiers[offset : offset + 400]))
            )
            for row in rows:
                key = tuple(getattr(row, column.key) for column in columns)
                result[(collection, key)] = row
    return result


class HistorySync:
    def __init__(self, controller):
        self.hub = controller

    def selected(self):
        selected = set()
        for category, collections in CATEGORIES.items():
            if self.hub.settings_repository.get("sync.history." + category, False) is True:
                selected.update(collections)
        if selected.intersection({"measurements", "locations", "phone_usage"}):
            selected.update({"metric_definitions", "metric_sources"})
        return frozenset(selected)

    def configure(self, category, enabled):
        if category not in CATEGORIES or type(enabled) is not bool:
            raise ValueError("choose a history category and explicit permission")
        self.hub.settings_repository.set("sync.history." + category, enabled)

    def export(self, now):
        selected, records, tombstones = self.selected(), [], []
        decorated = set()
        site_icons = FaviconStore(self.hub.settings.data_dir)
        device = self.hub.sync_service.device_id()
        with self.hub.metrics_repository.lock, self.hub.database.session() as session:
            metadata = {
                (r.collection, r.record_id): r
                for r in session.scalars(
                    select(HubHistorySyncRow).where(HubHistorySyncRow.collection.in_(selected))
                )
            }
            seen = set()
            for collection in sorted(selected):
                row_type, model, payload_column, id_column = SPECS[collection]
                # Never silently publish a partial snapshot: absence means deletion.
                rows = list(
                    session.scalars(
                        select(row_type).order_by(*row_type.__table__.primary_key).limit(50_001)
                    )
                )
                if len(rows) > 50_000:
                    raise ValueError("Shared history exceeds the 50,000-record sync limit")
                for native in rows:
                    key = ([native.source_id] if collection in SOURCED else []) + [
                        str(getattr(native, id_column))
                    ]
                    identifier = identity(collection, key)
                    seen.add((collection, identifier))
                    meta = metadata.get((collection, identifier))
                    deleted = getattr(native, "suppressed", False) or (
                        collection == "metric_sources" and native.deleted
                    )
                    if meta is None:
                        meta = HubHistorySyncRow(
                            collection=collection,
                            record_id=identifier,
                            origin=device,
                            key_json=json.dumps(key),
                            digest="",
                            updated_at=now.replace(tzinfo=None),
                            deleted=False,
                        )
                        session.add(meta)
                        metadata[(collection, identifier)] = meta
                    if deleted or meta.deleted:
                        if not meta.deleted:
                            meta.updated_at = max(
                                now.replace(tzinfo=None),
                                meta.updated_at + timedelta(microseconds=1),
                            )
                        meta.deleted = True
                        self._erase(session, meta)
                        continue
                    value = json.loads(getattr(native, payload_column))
                    if collection == "metric_sources":
                        value = {
                            k: value.get(k)
                            for k in ("source_id", "name", "metric_ids", "reporting_timezone")
                        }
                        declared = json.loads(meta.declared_json or "[]")
                        if not declared:
                            declared = value["metric_ids"]
                            meta.declared_json = json.dumps(declared)
                        value["metric_ids"] = declared
                    value = model.model_validate_json(json.dumps(value)).model_dump(mode="json")
                    origin = key[0] if collection in SOURCED else meta.origin
                    if collection == "metric_sources":
                        origin = native.source_id
                    elif collection == "metric_definitions":
                        origin = "shared"
                    payload = {
                        "origin": origin,
                        "source_id": key[0] if collection in SOURCED else None,
                        "data": value,
                        "restored_at": meta.restored_at.replace(tzinfo=UTC).isoformat()
                        if meta.restored_at
                        else None,
                    }
                    if collection == "phone_usage":
                        icons = self.hub.phone_usage_repository.icons
                        icon_key = icons.key(origin, value["app"])
                        if icon_key not in decorated:
                            decorated.add(icon_key)
                            pixels = icons.read(icon_key)
                            if pixels is not None:
                                payload["icon_rgba"] = base64.b64encode(pixels).decode("ascii")
                            if label := icons.read_label(icon_key):
                                payload["app_label"] = label
                    elif collection == "site_usage":
                        icon_key = (collection, value["domain"])
                        if icon_key not in decorated:
                            decorated.add(icon_key)
                            pixels = site_icons.read(value["domain"])
                            if pixels is not None:
                                payload["icon_rgba"] = base64.b64encode(pixels).decode("ascii")
                    fingerprint = digest(payload)
                    if meta.digest != fingerprint:
                        meta.updated_at = max(
                            now.replace(tzinfo=None), meta.updated_at + timedelta(microseconds=1)
                        )
                        meta.digest = fingerprint
                    meta.origin = origin
                    records.append(
                        SyncRecord(
                            collection=collection,
                            record_id=identifier,
                            updated_at=meta.updated_at.replace(tzinfo=UTC),
                            payload=payload,
                        )
                    )
            for key, meta in metadata.items():
                if (
                    key not in seen
                    and not meta.deleted
                    and not (meta.restored_at and not meta.digest)
                ):
                    meta.deleted = True
                    meta.updated_at = max(
                        now.replace(tzinfo=None), meta.updated_at + timedelta(microseconds=1)
                    )
                if meta.deleted:
                    tombstones.append(
                        SyncTombstone(
                            collection=meta.collection,
                            record_id=meta.record_id,
                            deleted_at=meta.updated_at.replace(tzinfo=UTC),
                        )
                    )
            if len(records) + len(tombstones) > 50_000:
                raise ValueError("Shared history exceeds the 50,000-record sync limit")
        return records, tombstones

    def validate(self, snapshot):
        parsed = []
        selected = self.selected()
        for record in snapshot.records:
            if record.collection not in HISTORY_COLLECTIONS:
                continue
            if record.collection not in selected:
                raise ValueError("history category was not approved on this device")
            wrapper = HistoryPayload.model_validate(record.payload)
            if wrapper.app_label is not None and record.collection != "phone_usage":
                raise ValueError("App labels require phone app history")
            if wrapper.icon_rgba is not None and record.collection not in {
                "phone_usage",
                "site_usage",
            }:
                raise ValueError("Usage icons require phone app or website history")
            if wrapper.restored_at and wrapper.restored_at.utcoffset() is None:
                raise ValueError("shared restoration requires a timezone")
            _, model, _, id_column = SPECS[record.collection]
            value = model.model_validate_json(json.dumps(wrapper.data))
            if record.collection in DEVICE_OWNED and (
                wrapper.source_id is not None or wrapper.origin != value.device_id
            ):
                raise ValueError("Shared history must retain its original device identity")
            key = ([wrapper.source_id] if record.collection in SOURCED else []) + [
                str(getattr(value, id_column))
            ]
            if (record.collection in SOURCED and not wrapper.source_id) or identity(
                record.collection, key
            ) != record.record_id:
                raise ValueError("shared history identity mismatch")
            if record.collection in SOURCED and wrapper.origin != wrapper.source_id:
                raise ValueError("shared history source mismatch")
            parsed.append((record, wrapper, value, key))
        definitions = {d.metric_id: d for d in self.hub.metrics_repository.definitions()}
        for record, _, value, _ in parsed:
            if record.collection == "metric_definitions":
                if value.metric_id in definitions and value != definitions[value.metric_id]:
                    raise ValueError("shared metric definition conflicts with this device")
                definitions[value.metric_id] = value
        for record, _, value, _ in parsed:
            if record.collection == "metric_sources" and set(value.metric_ids).difference(
                definitions
            ):
                raise ValueError("shared source requires matching metric definitions")
            if record.collection == "metric_sources" and value.reporting_timezone:
                ZoneInfo(value.reporting_timezone)
            if record.collection == "measurements":
                definition = definitions.get(value.metric_id)
                if definition is None or value.unit != definition.unit:
                    raise ValueError("shared measurement requires a matching metric definition")
                if (
                    (definition.kind == "point" and (value.value is None or value.end is not None))
                    or (
                        definition.kind == "interval" and (value.value is None or value.end is None)
                    )
                    or (
                        definition.kind == "session"
                        and (value.value is not None or value.end is None)
                    )
                ):
                    raise ValueError("shared measurement does not match its definition")
        with self.hub.database.session() as session:
            native_rows = _native_rows(session, parsed)
            source_ids = {wrapper.source_id for _, wrapper, _, _ in parsed if wrapper.source_id}
            existing_sources = set()
            source_ids = list(source_ids)
            for offset in range(0, len(source_ids), 400):
                existing_sources.update(
                    session.scalars(
                        select(HubMetricSourceRow.source_id).where(
                            HubMetricSourceRow.source_id.in_(source_ids[offset : offset + 400])
                        )
                    )
                )
            usage_metadata = {}
            usage_ids = [
                (record.collection, record.record_id)
                for record, _, _, _ in parsed
                if record.collection in {"app_usage", "site_usage"}
            ]
            for offset in range(0, len(usage_ids), 400):
                usage_metadata.update(
                    ((row.collection, row.record_id), row)
                    for row in session.scalars(
                        select(HubHistorySyncRow).where(
                            tuple_(HubHistorySyncRow.collection, HubHistorySyncRow.record_id).in_(
                                usage_ids[offset : offset + 400]
                            )
                        )
                    )
                )
            incoming_sources = {
                value.source_id
                for record, _, value, _ in parsed
                if record.collection == "metric_sources"
            }
            for record, wrapper, value, key in parsed:
                collection = record.collection
                native = native_rows.get((collection, tuple(key)))
                if collection == "media_usage" and native:
                    old = PlaybackInterval.model_validate_json(native.payload_json)
                    if old.model_dump(exclude={"end"}) != value.model_dump(exclude={"end"}):
                        raise ValueError("Shared playback interval identity changed")
                if collection == "usage_events" and native:
                    old = UsageEventHour.model_validate_json(native.payload_json)
                    if (old.device_id, old.platform, old.hour) != (
                        value.device_id,
                        value.platform,
                        value.hour,
                    ):
                        raise ValueError("Shared usage events cannot change identity")
                    if value.revision == old.revision and value != old:
                        raise ValueError("Shared usage event revision conflict")
                if (
                    collection in SOURCED
                    and wrapper.source_id not in incoming_sources
                    and wrapper.source_id not in existing_sources
                ):
                    raise ValueError("shared history requires source metadata")
                if native and not getattr(native, "suppressed", False):
                    if collection in {"measurements", "phone_usage"}:
                        old = SPECS[collection][1].model_validate_json(native.payload)
                        if value.revision == old.revision and value != old:
                            raise ValueError("shared history revision conflict")
                        if collection == "measurements" and value.metric_id != old.metric_id:
                            raise ValueError("shared measurement cannot change metric")
                        if collection == "phone_usage" and (
                            value.day,
                            value.timezone,
                            value.app,
                        ) != (old.day, old.timezone, old.app):
                            raise ValueError("shared phone usage cannot change identity")
                    elif (
                        collection == "locations"
                        and LocationSample.model_validate_json(native.payload) != value
                    ):
                        raise ValueError("shared location cannot change identity")
                if collection in {"app_usage", "site_usage"}:
                    metadata = usage_metadata.get((collection, record.record_id))
                    if metadata and not metadata.deleted and metadata.origin != wrapper.origin:
                        raise ValueError("shared PC usage cannot change its original device")
            for collection, maximum in (("places", MAX_PLACES), ("visits", MAX_VISITS)):
                ids = {key[0] for record, _, _, key in parsed if record.collection == collection}
                model = SPECS[collection][0]
                column = getattr(model, SPECS[collection][3])
                existing = set(session.scalars(select(column)))
                if len(existing | ids) > maximum:
                    raise ValueError("shared places or visits exceed storage limits")
        return parsed

    def apply(self, snapshot, parsed):
        # Keep deletion serialized through the post-commit derived-cache writes.
        with self.hub.metrics_repository.lock, self.hub.database.operation_lock:
            self._apply(snapshot, parsed)

    def _apply(self, snapshot, parsed):
        selected = self.selected()
        icons_to_save = {}
        labels_to_save = {}
        sites_to_save = {}
        with self.hub.metrics_repository.lock, self.hub.database.session() as session:
            for tombstone in snapshot.tombstones:
                if tombstone.collection not in selected:
                    continue
                meta = session.get(HubHistorySyncRow, (tombstone.collection, tombstone.record_id))
                if (
                    meta
                    and meta.restored_at
                    and meta.restored_at > tombstone.deleted_at.replace(tzinfo=None)
                ):
                    continue
                if meta is None:
                    meta = HubHistorySyncRow(
                        collection=tombstone.collection,
                        record_id=tombstone.record_id,
                        key_json="[]",
                        origin="shared",
                        digest="",
                        deleted=True,
                        updated_at=tombstone.deleted_at.replace(tzinfo=None),
                    )
                    session.add(meta)
                meta.deleted = True
                meta.updated_at = max(meta.updated_at, tombstone.deleted_at.replace(tzinfo=None))
                self._erase(session, meta)
            # Dependencies precede readings and visits, regardless of wire order.
            order = {"metric_definitions": 0, "metric_sources": 1, "places": 2}
            for record, wrapper, value, key in sorted(
                parsed, key=lambda r: order.get(r[0].collection, 3)
            ):
                collection = record.collection
                meta = session.get(HubHistorySyncRow, (collection, record.record_id))
                restored = (
                    wrapper.restored_at
                    and wrapper.restored_at.utcoffset() is not None
                    and (
                        meta is None
                        or wrapper.restored_at.astimezone(UTC).replace(tzinfo=None)
                        > meta.updated_at
                    )
                )
                if meta and meta.deleted and not restored:
                    continue
                row_type, _, payload_column, _ = SPECS[collection]
                native = session.get(row_type, tuple(key) if len(key) > 1 else key[0])
                if not restored and (
                    getattr(native, "suppressed", False)
                    or (collection == "metric_sources" and native and native.deleted)
                ):
                    continue
                if collection == "metric_definitions":
                    if native is None:
                        native = row_type(metric_id=value.metric_id)
                elif collection == "metric_sources":
                    if native is not None and native.deleted and restored:
                        native.deleted = False
                        native.payload = MetricSource(
                            **value.model_dump(), history_only=True
                        ).model_dump_json()
                    if native is None:
                        native = row_type(source_id=value.source_id)
                        value = MetricSource(**value.model_dump(), history_only=True)
                    else:
                        # Local collection grants, revocation and keys never come from peers.
                        current_source = MetricSource.model_validate_json(native.payload)
                        value = current_source.model_copy(
                            update={
                                "name": value.name,
                                "metric_ids": value.metric_ids
                                if current_source.history_only
                                else current_source.metric_ids,
                                "reporting_timezone": value.reporting_timezone
                                or current_source.reporting_timezone,
                            }
                        )
                elif collection in SOURCED:
                    source = session.get(HubMetricSourceRow, wrapper.source_id)
                    if source is None:
                        raise ValueError("shared history requires source metadata")
                    if source.deleted:
                        continue
                    if (
                        collection in {"measurements", "phone_usage"}
                        and native
                        and native.payload
                        and not native.suppressed
                    ):
                        old = SPECS[collection][1].model_validate_json(native.payload)
                        if value.revision < old.revision:
                            continue
                        if value.revision == old.revision and value != old:
                            raise ValueError("shared history revision conflict")
                    if native is None:
                        native = row_type(source_id=key[0], record_id=key[1])
                    native.suppressed = False
                    if collection == "measurements":
                        native.metric_id = value.metric_id
                        native.day = str(
                            value.reporting_date
                            or value.start.astimezone(ZoneInfo(value.timezone)).date()
                        )
                        definition = session.get(HubMetricDefinitionRow, value.metric_id)
                        if definition.primary_source is None:
                            definition.primary_source = wrapper.source_id
                    elif collection == "locations":
                        if (
                            native.payload
                            and LocationSample.model_validate_json(native.payload) != value
                        ):
                            raise ValueError("shared location identity conflict")
                        native.recorded_at = value.recorded_at.replace(tzinfo=None)
                    else:
                        native.day = str(value.day)
                elif collection in {"app_usage", "site_usage", "media_usage"}:
                    if (
                        collection == "media_usage"
                        and native
                        and PlaybackInterval.model_validate_json(native.payload_json).end
                        > value.end
                    ):
                        continue
                    if native is None:
                        native = row_type(session_id=key[0])
                    native.start, native.end = (
                        value.start.astimezone(UTC).replace(tzinfo=None),
                        value.end.astimezone(UTC).replace(tzinfo=None),
                    )
                    if collection == "media_usage":
                        native.app, native.device_id = value.app, value.device_id
                    elif collection == "app_usage":
                        native.app = value.app
                    else:
                        native.domain, native.browser = value.domain, value.browser
                elif collection == "usage_events":
                    # A removed phone's late records must not restore its history.
                    source = session.get(HubMetricSourceRow, value.device_id)
                    if source is not None and source.deleted:
                        continue
                    if native is None:
                        native = row_type(record_id=key[0])
                    elif (
                        UsageEventHour.model_validate_json(native.payload_json).revision
                        > value.revision
                    ):
                        continue
                    native.device_id, native.hour_ms = value.device_id, value.hour_ms
                elif collection == "places":
                    if native is None:
                        native = row_type(place_id=key[0])
                    elif value.origin_device_id is None:
                        existing = Place.model_validate_json(native.payload_json)
                        if existing.origin_device_id is not None:
                            value = value.model_copy(
                                update={"origin_device_id": existing.origin_device_id}
                            )
                    native.name = value.name
                elif collection == "visits":
                    if session.get(HubPlaceRow, str(value.place_id)) is None:
                        # A place deletion cascades to visits, including offline additions.
                        continue
                    if native is None:
                        native = row_type(visit_id=key[0])
                    elif value.origin_device_id is None:
                        existing = Visit.model_validate_json(native.payload_json)
                        if existing.origin_device_id is not None:
                            value = value.model_copy(
                                update={"origin_device_id": existing.origin_device_id}
                            )
                    native.place_id, native.visited_on = str(value.place_id), str(value.visited_on)
                setattr(native, payload_column, value.model_dump_json())
                session.add(native)
                if collection == "phone_usage" and wrapper.icon_rgba is not None:
                    icons_to_save[(wrapper.source_id, value.app)] = wrapper.icon_rgba
                elif collection == "site_usage" and wrapper.icon_rgba is not None:
                    sites_to_save[value.domain] = wrapper.icon_rgba
                if collection == "phone_usage" and wrapper.app_label is not None:
                    labels_to_save[(wrapper.source_id, value.app)] = wrapper.app_label
                if meta is None:
                    meta = HubHistorySyncRow(collection=collection, record_id=record.record_id)
                meta.origin, meta.key_json, meta.digest = (
                    wrapper.origin,
                    json.dumps(key),
                    digest(record.payload),
                )
                meta.updated_at, meta.deleted = record.updated_at.replace(tzinfo=None), False
                meta.restored_at = (
                    wrapper.restored_at.astimezone(UTC).replace(tzinfo=None)
                    if wrapper.restored_at
                    else None
                )
                if collection == "metric_sources":
                    meta.declared_json = json.dumps(wrapper.data["metric_ids"])
                session.add(meta)
                session.flush()
            for row_type, maximum in ((HubPlaceRow, MAX_PLACES), (HubVisitRow, MAX_VISITS)):
                if session.scalar(select(func.count()).select_from(row_type)) > maximum:
                    raise ValueError("shared places or visits exceed storage limits")
            if (
                session.scalar(select(func.count()).select_from(HubPlaybackRow)) or 0
            ) > MAX_PLAYBACK_RECORDS:
                raise ValueError("Shared playback exceeds its storage limit")
        # Decoration is derived data; failed writes must never interrupt usage receipt.
        icons = self.hub.phone_usage_repository.icons
        for (source, app), label in labels_to_save.items():
            with suppress(OSError):
                key = icons.key(source, app)
                if icons.read_label(key) != label:
                    icons.save_label(key, label)
        for (source, app), pixels in icons_to_save.items():
            with suppress(OSError):
                key = icons.key(source, app)
                if icons.read(key) != decode_favicon(pixels):
                    icons.save(key, pixels)
        site_icons = FaviconStore(self.hub.settings.data_dir)
        for domain, pixels in sites_to_save.items():
            with suppress(OSError):
                if site_icons.read(domain) != decode_favicon(pixels):
                    site_icons.save(domain, pixels)

    def _erase(self, session, meta):
        key = json.loads(meta.key_json)
        if not key:
            return
        row_type = SPECS[meta.collection][0]
        row = session.get(row_type, tuple(key) if len(key) > 1 else key[0])
        if row is None or meta.collection == "metric_definitions":
            return
        if (meta.collection == "phone_usage" and not row.suppressed) or (
            meta.collection == "metric_sources" and not row.deleted
        ):
            with suppress(OSError):
                self.hub.phone_usage_repository.icons.clear_source(row.source_id)
        elif meta.collection == "site_usage":
            with suppress(OSError):
                FaviconStore(self.hub.settings.data_dir).path(row.domain).unlink(missing_ok=True)
        if meta.collection in SOURCED:
            row.suppressed = True
            row.payload = "{}" if meta.collection == "measurements" else None
            if meta.collection == "measurements":
                row.metric_id, row.day = "", ""
            elif meta.collection == "locations":
                row.recorded_at = None
            elif meta.collection == "phone_usage":
                row.day = ""
        elif meta.collection == "metric_sources":
            from personal_hub.metrics.repository import _invalidate_cloud_pairing

            _invalidate_cloud_pairing(session, row.source_id)
            source = MetricSource.model_validate_json(row.payload)
            row.deleted = True
            row.payload = source.model_copy(
                update={"name": "Deleted device", "revoked": True}
            ).model_dump_json()
            erase_device(session, row.source_id)
            for model, values in (
                (
                    HubMeasurementRow,
                    {"suppressed": True, "payload": "{}", "day": "", "metric_id": ""},
                ),
                (HubLocationSampleRow, {"suppressed": True, "payload": None, "recorded_at": None}),
                (HubPhoneUsageRow, {"suppressed": True, "payload": None, "day": ""}),
            ):
                session.execute(
                    update(model).where(model.source_id == row.source_id).values(**values)
                )
            session.execute(
                delete(HubLocationPermissionRow).where(
                    HubLocationPermissionRow.source_id == row.source_id
                )
            )
            session.execute(
                update(HubMetricDefinitionRow)
                .where(HubMetricDefinitionRow.primary_source == row.source_id)
                .values(primary_source=None)
            )
        else:
            session.delete(row)

    def usage_summary(self, start, end, timezone):
        from personal_hub.screen_time.repository import bounds

        lower, upper = bounds(start, end, timezone)
        with self.hub.database.session() as session:
            origins = {
                (row.collection, json.loads(row.key_json)[0]): row.origin
                for row in session.scalars(
                    select(HubHistorySyncRow).where(
                        HubHistorySyncRow.collection.in_({"app_usage", "site_usage"}),
                        HubHistorySyncRow.deleted.is_(False),
                    )
                )
                if json.loads(row.key_json)
            }
        result = {}
        device = self.hub.sync_service.device_id()
        for collection, repository, field in (
            ("app_usage", self.hub.screen_time_repository, "app"),
            ("site_usage", self.hub.browser_time_repository, "domain"),
        ):
            offset = 0
            while page := repository.records(start, end, timezone, limit=1000, offset=offset):
                for record in page:
                    origin = origins.get((collection, str(record.session_id)), device)
                    key = (origin, collection, getattr(record, field))
                    result[key] = (
                        result.get(key, 0)
                        + (min(record.end, upper) - max(record.start, lower)).total_seconds()
                    )
                offset += len(page)
        for source, record in self.hub.phone_usage_repository.records(start, end):
            key = (source, "phone_usage", record.app)
            result[key] = result.get(key, 0) + record.duration_millis / 1000
        return result
