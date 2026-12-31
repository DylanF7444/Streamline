"""One-time bounded legacy reconciliation without exporting the native archive.

The legacy file itself still has its original 64/96 MiB validation ceiling. Only
identities mentioned in one bounded legacy page are looked up in native storage;
there is no 50,000-row native export or absence inference for retained history.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import func, select

from personal_hub.storage.database import HubBase, HubHistorySyncRow, HubSyncV2LegacyDeletionRow
from personal_hub.sync.contracts import SyncRecord, SyncSnapshot, SyncTombstone
from personal_hub.sync.crypto import SYNC_BUNDLE_MAX_BYTES, decrypt_snapshot
from personal_hub.sync.history import HISTORY_COLLECTIONS, SOURCED, HistoryPayload
from personal_hub.sync.history import SPECS as HISTORY_SPECS
from personal_hub.sync.service import SYNC_ENDPOINT_DIRECTORY, SyncError, merge_snapshots
from personal_hub.sync.v2.capture import SPECS
from personal_hub.sync.v2.contracts import (
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    WriterRegistration,
)
from personal_hub.sync.v2.discovery import list_registrations, registration_id
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.projection import project, utc
from personal_hub.sync.v2.runtime import allowed_now, selected_collections
from personal_hub.sync.v2.transport import SharedFolderObjectTransport, SyncPaused


def existing_incremental_profile(hub, passphrase, *, allowed):
    if not allowed_now(hub, allowed):
        raise SyncPaused("Synchronization is paused.")
    root = hub.sync_service.endpoint() / ".personal-hub-sync-v2"
    registry = SharedFolderObjectTransport(root / "registry", allowed=allowed, anchor=root)
    codec, profiles = ObjectCodec(passphrase), set()
    for identifier in list_registrations(registry.root, allowed=allowed):
        registration = WriterRegistration.model_validate_json(
            codec.decode(
                registry.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES),
                plaintext_limit=MAX_COMMIT_BYTES,
                bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
            )
        )
        if registration_id(registration) != identifier:
            raise SyncError("The incremental writer catalog is invalid.")
        profiles.add(registration.profile_id)
    current = hub.settings_repository.get("sync.profile_id")
    if len(profiles) > 1 or current and profiles and current not in profiles:
        raise SyncError(
            "The selected folder contains a different or ambiguous incremental profile."
        )
    if not current and profiles:
        hub.settings_repository.set("sync.profile_id", profiles.pop())


def needs_paged_migration(hub):
    selected, total = selected_collections(hub), 0
    with hub.database.session() as session:
        for spec in SPECS:
            if spec.collection not in selected:
                continue
            table = HubBase.metadata.tables[spec.table]
            count = session.scalar(select(func.count()).select_from(table))
            total += count
            if total > 40_000 or count > (
                5_000 if spec.collection in {"calendar_imports", "calendar_events"} else 10_000
            ):
                return True
    return False


def _current(hub, session, profile, item, own_records, now):
    collection, identifier = item.collection, item.record_id
    spec = next(spec for spec in SPECS if spec.collection == collection)
    table = HubBase.metadata.tables[spec.table]
    metadata = (
        session.get(HubHistorySyncRow, (collection, identifier))
        if collection in HISTORY_COLLECTIONS
        else None
    )
    previous_delete = session.get(HubSyncV2LegacyDeletionRow, (profile, collection, identifier))
    keys = None
    if collection in HISTORY_COLLECTIONS:
        record = item if isinstance(item, SyncRecord) else own_records.get((collection, identifier))
        if record:
            wrapper = HistoryPayload.model_validate(record.payload)
            model, id_column = HISTORY_SPECS[collection][1], HISTORY_SPECS[collection][3]
            native = model.model_validate_json(json.dumps(wrapper.data))
            keys = ([wrapper.source_id] if collection in SOURCED else []) + [
                str(getattr(native, id_column))
            ]
        elif metadata:
            keys = json.loads(metadata.key_json)
        if not keys:
            return None
        statement = select(table).where(
            *(table.c[name] == key for name, key in zip(spec.keys, keys, strict=True))
        )
    else:
        statement = select(table).where(table.c[spec.keys[-1]] == identifier)
    row = session.execute(statement.limit(1)).mappings().first()
    if metadata and metadata.deleted:
        return SyncTombstone(
            collection=collection, record_id=identifier, deleted_at=utc(metadata.updated_at)
        )
    if row:
        value = {name: row[name] for name in spec.columns}
        key = keys or [row[name] for name in spec.keys]
        stamp = utc(metadata.updated_at).isoformat() if metadata else now.isoformat()
        image = SimpleNamespace(
            collection=collection,
            table_name=spec.table,
            row_json=json.dumps(value, default=lambda value: value.isoformat()),
            key_json=json.dumps(key),
            action="insert",
            changed_at=stamp,
        )
        projected = project(session, image, hub.sync_service.device_id(), bootstrap=True)
        if projected["kind"] == "delete":
            return SyncTombstone(
                collection=collection, record_id=identifier, deleted_at=projected["updated_at"]
            )
        return SyncRecord(
            collection=collection,
            record_id=identifier,
            updated_at=projected["updated_at"],
            payload=projected["payload"],
        )
    if previous_delete:
        return SyncTombstone(
            collection=collection, record_id=identifier, deleted_at=utc(previous_delete.deleted_at)
        )
    if collection not in HISTORY_COLLECTIONS and (collection, identifier) in own_records:
        return SyncTombstone(collection=collection, record_id=identifier, deleted_at=now)
    return None


def reconcile(hub, passphrase, *, allowed):
    if not allowed_now(hub, allowed):
        raise SyncPaused("Synchronization is paused.")
    now = datetime.now(UTC)
    hub.database.backup(
        hub.settings.backups_dir / ("before-paged-sync-migration-" + uuid4().hex + ".sqlite.gz")
    )
    endpoint = hub.sync_service.endpoint()
    directory = endpoint / SYNC_ENDPOINT_DIRECTORY
    if directory.is_symlink() or directory.is_junction():
        raise SyncError("The legacy sync directory is invalid.")
    paths = []
    if directory.exists():
        for path in directory.iterdir():
            if re.fullmatch(r"device-[a-f0-9]{32}\.sync", path.name):
                if path.is_symlink() or path.is_junction() or not path.is_file():
                    raise SyncError("The legacy directory contains an invalid device file.")
                paths.append(path)
                if len(paths) > 64:
                    raise SyncError("The legacy migration exceeds the supported device count.")

    def read(path):
        if not allowed_now(hub, allowed):
            raise SyncPaused("Synchronization is paused.")
        with path.open("rb") as source:
            encoded = source.read(SYNC_BUNDLE_MAX_BYTES + 1)
        snapshot = decrypt_snapshot(encoded, passphrase)
        if snapshot.device_id != path.name[7:-5]:
            raise SyncError("The legacy file has a different device identity.")
        return snapshot

    own_path = next(
        (path for path in paths if path.name == f"device-{hub.sync_service.device_id()}.sync"), None
    )
    own = read(own_path) if own_path else None
    profile = hub.settings_repository.get("sync.profile_id") or (own.profile_id if own else None)
    if not profile:
        for path in paths:
            candidate = read(path).profile_id
            if candidate:
                profile = candidate
                break
    profile = profile or uuid4().hex
    own_records = (
        {(record.collection, record.record_id): record for record in own.records} if own else {}
    )
    selected = selected_collections(hub)
    order = {
        "metric_definitions": 0,
        "metric_sources": 1,
        "places": 2,
        "task_lists": 3,
        "calendar_imports": 4,
        "tasks": 5,
        "calendar_events": 6,
    }
    for path in sorted(paths):
        snapshot = own if path == own_path else read(path)
        if snapshot.profile_id not in {None, profile}:
            raise SyncError("The legacy files belong to different sync profiles.")
        records = sorted(
            (record for record in snapshot.records if record.collection in selected),
            key=lambda record: (
                order.get(record.collection, 7),
                record.collection,
                record.record_id,
            ),
        )
        entries = [
            *records,
            *(tombstone for tombstone in snapshot.tombstones if tombstone.collection in selected),
        ]
        for offset in range(0, len(entries), 256):
            page = entries[offset : offset + 256]
            if not allowed_now(hub, allowed) or selected_collections(hub) != selected:
                raise SyncPaused("Synchronization permissions changed.")
            with hub.database.atomic_session(suppress_sync_capture=True) as session:
                current = [
                    value
                    for item in page
                    if (value := _current(hub, session, profile, item, own_records, now))
                    is not None
                ]
                incoming = SyncSnapshot(
                    profile_id=profile,
                    device_id=snapshot.device_id,
                    generated_at=snapshot.generated_at,
                    records=tuple(item for item in page if isinstance(item, SyncRecord)),
                    tombstones=tuple(item for item in page if isinstance(item, SyncTombstone)),
                )
                local = SyncSnapshot(
                    profile_id=profile,
                    device_id=hub.sync_service.device_id(),
                    generated_at=now,
                    records=tuple(item for item in current if isinstance(item, SyncRecord)),
                    tombstones=tuple(item for item in current if isinstance(item, SyncTombstone)),
                )
                merged, _ = merge_snapshots(
                    (incoming, local),
                    profile_id=profile,
                    device_id=hub.sync_service.device_id(),
                    generated_at=now,
                )
                hub._apply_sync_snapshot(merged, current=local, incremental=True)
                for tombstone in merged.tombstones:
                    key = (profile, tombstone.collection, tombstone.record_id)
                    deletion = session.get(HubSyncV2LegacyDeletionRow, key)
                    if deletion is None:
                        deletion = HubSyncV2LegacyDeletionRow(
                            profile_id=profile,
                            collection=tombstone.collection,
                            record_id=tombstone.record_id,
                        )
                        session.add(deletion)
                    deletion.deleted_at = tombstone.deleted_at.replace(tzinfo=None)
                for record in merged.records:
                    deletion = session.get(
                        HubSyncV2LegacyDeletionRow, (profile, record.collection, record.record_id)
                    )
                    if deletion:
                        session.delete(deletion)
    from personal_hub.sync.v2.native import NativeApply

    NativeApply(hub).after_commit()
    with hub.database.atomic_session():
        hub.settings_repository.set("sync.profile_id", profile)
        hub.settings_repository.set(
            "sync.v2.legacy_staged",
            {
                "profile": profile,
                "device": hub.sync_service.device_id(),
                "endpoint": str(endpoint),
                "at": now.isoformat(),
            },
        )
