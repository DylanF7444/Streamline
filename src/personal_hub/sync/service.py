"""Shared-folder sync transport and deterministic merge logic."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final
from uuid import uuid4

from personal_hub.logging.contracts import ActivityEntry
from personal_hub.metrics.contracts import Measurement
from personal_hub.phone_usage import PhoneUsage
from personal_hub.storage.repositories import SettingsRepository
from personal_hub.sync.contracts import (
    SYNC_SNAPSHOT_FORMAT,
    DeviceSnapshotStatus,
    SyncRecord,
    SyncResult,
    SyncRole,
    SyncSnapshot,
    SyncStatus,
    SyncTombstone,
)
from personal_hub.sync.crypto import (
    PROVIDER_RELAY_BUNDLE_MAX_BYTES,
    SYNC_BUNDLE_MAX_BYTES,
    SyncBundleError,
    SyncPassphraseError,
    decrypt_provider_relay,
    decrypt_snapshot,
    encrypt_provider_relay,
    encrypt_snapshot,
    validate_sync_passphrase,
)
from personal_hub.sync.history import (
    HISTORY_COLLECTIONS,
    HistoryPayload,
    identity,
    normalize_legacy_phone_identities,
)
from personal_hub.sync.relay_contracts import (
    RELAY_CATEGORIES,
    ProviderRelaySnapshot,
    RelayCategory,
)

SYNC_ENDPOINT_DIRECTORY: Final[str] = ".personal-hub-sync"
_DEVICE_FILE_RE: Final[re.Pattern[str]] = re.compile(r"device-([a-f0-9]{32})\.sync\Z")
_DEVICE_ID_RE: Final[re.Pattern[str]] = re.compile(r"[a-f0-9]{32}\Z")
_SYNC_ENABLED_KEY: Final[str] = "sync.enabled"
_SYNC_ENDPOINT_KEY: Final[str] = "sync.endpoint"
_SYNC_DEVICE_ID_KEY: Final[str] = "sync.device_id"
_SYNC_PROFILE_ID_KEY: Final[str] = "sync.profile_id"
_SYNC_LAST_SYNC_KEY: Final[str] = "sync.last_sync_at"
_SYNC_LAST_ERROR_KEY: Final[str] = "sync.last_error"
_SYNC_RECORD_COUNT_KEY: Final[str] = "sync.record_count"
_SYNC_REMOTE_DEVICE_COUNT_KEY: Final[str] = "sync.remote_device_count"
_SYNC_DEVICE_SNAPSHOTS_KEY: Final[str] = "sync.device_snapshots"
_RELAY_ROLE_KEY: Final[str] = "sync.provider_relay_role"
_RELAY_CATEGORIES_KEY: Final[str] = "sync.provider_relay_categories"
_RELAY_LAST_SYNC_KEY: Final[str] = "sync.provider_relay_last_sync_at"
_RELAY_ITEM_COUNT_KEY: Final[str] = "sync.provider_relay_item_count"
_RELAY_DEVICE_ID_KEY: Final[str] = "sync.provider_relay_device_id"
_RELAY_ACTION_KEY: Final[str] = "sync.provider_relay_action"
_RELAY_FILE_NAME: Final[str] = "provider.relay"
_SAFE_ERROR: Final[str] = "Sync could not be completed safely."
_RELAY_FILE_RE: Final[re.Pattern[str]] = re.compile(r"collector-([a-f0-9]{32})\.relay\Z")


class SyncError(RuntimeError):
    """Base class for user-safe synchronization failures."""


class SyncConfigurationError(SyncError, ValueError):
    """Raised when the shared-folder configuration is unusable."""


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("sync timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _canonical_payload(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _profile_ids(snapshots: Iterable[SyncSnapshot]) -> set[str]:
    return {snapshot.profile_id for snapshot in snapshots if snapshot.profile_id is not None}


def _phone_decorations(snapshots):
    """App metadata has its own clock; it must not depend on one daily row winning."""
    decorations = {}
    for snapshot in snapshots:
        for record in snapshot.records:
            if record.collection != "phone_usage" or not any(
                record.payload.get(field) is not None for field in ("icon_rgba", "app_label")
            ):
                continue
            wrapper = HistoryPayload.model_validate(record.payload)
            value = PhoneUsage.model_validate(wrapper.data)
            if (
                not wrapper.source_id
                or wrapper.origin != wrapper.source_id
                or identity("phone_usage", (wrapper.source_id, str(value.record_id)))
                != record.record_id
            ):
                raise ValueError("shared phone decoration identity mismatch")
            fields = decorations.setdefault((wrapper.source_id, value.app), {})
            for field in ("icon_rgba", "app_label"):
                supplied = getattr(wrapper, field)
                if supplied is None:
                    continue
                candidate = (record.updated_at, supplied, snapshot.device_id)
                if field not in fields or candidate > fields[field]:
                    fields[field] = candidate
    return decorations


def _retain_phone_decorations(records, decorations):
    # Match native source/record ordering so unchanged export/merge cycles stay stable.
    if not decorations:
        return
    phone_records = []
    for item in records.items():
        if item[0][0] != "phone_usage":
            continue
        if not isinstance(item[1][0].payload.get("data"), dict):
            raise ValueError("shared phone usage requires record data")
        phone_records.append(item)
    decorated = set()
    for key, (record, source) in sorted(
        phone_records,
        key=lambda item: (
            str(item[1][0].payload.get("source_id", "")),
            str(item[1][0].payload.get("data", {}).get("record_id", "")),
            item[0],
        ),
    ):
        app = record.payload["data"].get("app")
        app_key = (record.payload.get("source_id"), app)
        fields = decorations.get(app_key, {})
        if not fields:
            continue
        payload = {k: v for k, v in record.payload.items() if k not in {"icon_rgba", "app_label"}}
        clock = record.updated_at
        if app_key not in decorated:
            decorated.add(app_key)
            for field, (stamp, value, _) in fields.items():
                payload[field] = value
                clock = max(clock, stamp)
        records[key] = (record.model_copy(update={"payload": payload, "updated_at": clock}), source)


def merge_snapshots(
    snapshots: Iterable[SyncSnapshot],
    *,
    profile_id: str,
    device_id: str,
    generated_at: datetime | None = None,
) -> tuple[SyncSnapshot, int]:
    """Merge records with UTC last-write-wins and deterministic tie breaking.

    A tombstone wins at an equal timestamp.  When two different payloads have
    the same timestamp, the canonical JSON representation is the deterministic
    tie breaker and the result reports one conflict.
    """

    selected = tuple(snapshots)
    if not selected:
        raise ValueError("at least one sync snapshot is required")
    profiles = _profile_ids(selected)
    if profiles.difference({profile_id}):
        raise SyncError("The selected sync folder belongs to another Personal Hub profile.")
    phone_decorations = _phone_decorations(selected)

    records: dict[tuple[str, str], tuple[SyncRecord, str]] = {}
    tombstones: dict[tuple[str, str], tuple[SyncTombstone, str]] = {}
    corrections: dict[str, ActivityEntry] = {}
    conflicts = 0
    for snapshot in selected:
        source = snapshot.device_id
        for record in snapshot.records:
            if record.collection == "activity":
                entry = ActivityEntry.model_validate_json(json.dumps(record.payload))
                if str(entry.entry_id) != record.record_id or entry.updated_at != record.updated_at:
                    raise ValueError("sync Activity identity or timestamp is invalid")
                if entry.undone_at is not None:
                    previous_correction = corrections.get(record.record_id)
                    if (
                        previous_correction is None
                        or entry.updated_at > previous_correction.updated_at
                    ):
                        corrections[record.record_id] = entry
            key = (record.collection, record.record_id)
            previous = records.get(key)
            if previous is None:
                records[key] = (record, source)
                continue
            old_record, old_source = previous
            if record.collection in {"measurements", "phone_usage"}:
                old_restore = old_record.payload.get("restored_at") or ""
                new_restore = record.payload.get("restored_at") or ""
                if new_restore != old_restore:
                    if new_restore > old_restore:
                        records[key] = (record, source)
                    continue
                old_revision = old_record.payload["data"]["revision"]
                revision = record.payload["data"]["revision"]
                if (
                    revision == old_revision
                    and record.payload["data"] != old_record.payload["data"]
                ):
                    # Phone and PC serializers may spell the same UTC instant
                    # with Z or +00:00. Compare validated values before rejecting.
                    model = Measurement if record.collection == "measurements" else PhoneUsage
                    if model.model_validate(record.payload["data"]) != model.model_validate(
                        old_record.payload["data"]
                    ):
                        raise ValueError("shared history revision conflict")
                if revision != old_revision:
                    if revision > old_revision:
                        records[key] = (record, source)
                    continue
            if old_record.updated_at == record.updated_at and old_record.payload != record.payload:
                conflicts += 1
            if (
                record.updated_at,
                _canonical_payload(record.payload),
                source,
            ) > (
                old_record.updated_at,
                _canonical_payload(old_record.payload),
                old_source,
            ):
                records[key] = (record, source)
        for tombstone in snapshot.tombstones:
            key = (tombstone.collection, tombstone.record_id)
            previous_tombstone = tombstones.get(key)
            if previous_tombstone is None or (
                tombstone.deleted_at,
                source,
            ) > (
                previous_tombstone[0].deleted_at,
                previous_tombstone[1],
            ):
                tombstones[key] = (tombstone, source)

    for key, (tombstone, _) in tuple(tombstones.items()):
        record = records.get(key)
        explicitly_restored = False
        if record is not None and key[0] in HISTORY_COLLECTIONS:
            restored_at = record[0].payload.get("restored_at")
            if restored_at:
                restored = datetime.fromisoformat(restored_at)
                explicitly_restored = _utc(restored) > tombstone.deleted_at
        if record is not None and (
            (key[0] in HISTORY_COLLECTIONS and not explicitly_restored)
            or record[0].updated_at <= tombstone.deleted_at
        ):
            del records[key]
        elif record is not None:
            del tombstones[key]

    # Only surviving usage rows receive metadata. Deleted usage/sources never return.
    _retain_phone_decorations(records, phone_decorations)
    timestamp = _utc(generated_at or datetime.now(UTC))
    for identifier, correction in corrections.items():
        selected_record = records.get(("activity", identifier))
        if selected_record:
            record, source = selected_record
            entry = ActivityEntry.model_validate_json(json.dumps(record.payload))
            revised = ActivityEntry.model_validate(
                {
                    **entry.model_dump(),
                    "undone_at": correction.undone_at,
                    "updated_at": max(entry.updated_at, correction.updated_at),
                }
            )
            records[("activity", identifier)] = (
                SyncRecord(
                    collection="activity",
                    record_id=identifier,
                    updated_at=revised.updated_at,
                    payload=revised.model_dump(mode="json"),
                ),
                source,
            )
    # Two offline devices can complete the same occurrence independently. Keep
    # one active fact and retain the other as corrected history, before publish.
    active_completions: dict[tuple[object, object], ActivityEntry] = {}
    entries = []
    for (collection, _identifier), (record, source) in records.items():
        if collection == "activity":
            entry = ActivityEntry.model_validate_json(json.dumps(record.payload))
            if str(entry.entry_id) != record.record_id or entry.updated_at != record.updated_at:
                raise ValueError("sync Activity identity or timestamp is invalid")
            if entry.kind == "task_completion" and entry.undone_at is None:
                entries.append((entry, source))
    for entry, source in sorted(
        entries, key=lambda item: (item[0].occurred_at, str(item[0].entry_id)), reverse=True
    ):
        key = (entry.task_id, entry.occurrence_key)
        task_record = records.get(("tasks", str(entry.task_id)))
        reopened_at = None
        if (
            task_record
            and task_record[0].payload.get("state") == "open"
            and task_record[0].updated_at >= entry.updated_at
        ):
            reopened_at = task_record[0].updated_at
        if key in active_completions or reopened_at is not None:
            conflicts += int(key in active_completions)
            correction = max(
                entry.updated_at + timedelta(microseconds=1),
                reopened_at or active_completions[key].updated_at,
            )
            revised = ActivityEntry.model_validate(
                {**entry.model_dump(), "undone_at": correction, "updated_at": correction}
            )
            records[("activity", str(entry.entry_id))] = (
                SyncRecord(
                    collection="activity",
                    record_id=str(entry.entry_id),
                    updated_at=revised.updated_at,
                    payload=revised.model_dump(mode="json"),
                ),
                source,
            )
        else:
            active_completions[key] = entry
    merged = SyncSnapshot(
        format=SYNC_SNAPSHOT_FORMAT,
        profile_id=profile_id,
        device_id=device_id,
        generated_at=timestamp,
        records=tuple(
            record
            for record, _source in sorted(
                records.values(),
                key=lambda item: (item[0].collection, item[0].record_id),
            )
        ),
        tombstones=tuple(
            tombstone
            for tombstone, _source in sorted(
                tombstones.values(),
                key=lambda item: (item[0].collection, item[0].record_id),
            )
        ),
    )
    return merged, conflicts


class FileSyncEngine:
    """Read and publish encrypted per-device shards in a shared directory."""

    def __init__(self, endpoint: Path | str, *, device_id: str) -> None:
        self.endpoint = self._normalize_endpoint(endpoint)
        if not _DEVICE_ID_RE.fullmatch(device_id):
            raise SyncConfigurationError("Personal Hub sync device identity is invalid.")
        self.device_id = device_id
        self.allowed = lambda: True
        self.excluded_devices = frozenset()

    @staticmethod
    def _normalize_endpoint(endpoint: Path | str) -> Path:
        if not isinstance(endpoint, (Path, str)):
            raise SyncConfigurationError("Sync folder is invalid.")
        try:
            raw = Path(endpoint).expanduser()
            if raw.exists() and (raw.is_symlink() or not raw.is_dir()):
                raise SyncConfigurationError("Sync folder must be a directory.")
            selected = raw.resolve(strict=False)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            raise SyncConfigurationError("Sync folder is invalid.") from error
        if selected.exists() and (not selected.is_dir() or selected.is_symlink()):
            raise SyncConfigurationError("Sync folder must be a directory.")
        return selected

    @property
    def shard_path(self) -> Path:
        return self.endpoint / SYNC_ENDPOINT_DIRECTORY / f"device-{self.device_id}.sync"

    def _directory(self, *, create: bool) -> Path:
        if not self.endpoint.exists():
            if not create:
                return self.endpoint / SYNC_ENDPOINT_DIRECTORY
            try:
                self.endpoint.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise SyncConfigurationError("Sync folder could not be opened.") from error
        if not self.endpoint.is_dir() or self.endpoint.is_symlink():
            raise SyncConfigurationError("Sync folder must be a directory.")
        directory = self.endpoint / SYNC_ENDPOINT_DIRECTORY
        if directory.exists() and (not directory.is_dir() or directory.is_symlink()):
            raise SyncConfigurationError("Sync folder metadata is invalid.")
        if create:
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise SyncConfigurationError("Sync folder could not be opened.") from error
        return directory

    def _read_shards(
        self, passphrase: str | None
    ) -> tuple[SyncSnapshot | None, tuple[SyncSnapshot, ...]]:
        directory = self._directory(create=False)
        if not directory.exists():
            return None, ()
        own: SyncSnapshot | None = None
        other: list[SyncSnapshot] = []
        try:
            candidates = sorted(directory.iterdir(), key=lambda path: path.name)
        except OSError as error:
            raise SyncConfigurationError("Sync folder could not be read.") from error
        for path in candidates:
            if not self.allowed():
                raise SyncError("Synchronization is paused.")
            match = _DEVICE_FILE_RE.fullmatch(path.name)
            if match is None:
                continue
            if match.group(1) in self.excluded_devices and match.group(1) != self.device_id:
                continue
            if path.is_symlink() or not path.is_file():
                raise SyncBundleError("Sync folder contains an invalid device shard.")
            try:
                with path.open("rb") as stream:
                    bundle = stream.read(SYNC_BUNDLE_MAX_BYTES + 1)
            except OSError as error:
                raise SyncConfigurationError("A sync device shard could not be read.") from error
            if len(bundle) > SYNC_BUNDLE_MAX_BYTES:
                raise SyncBundleError("A sync device shard is too large.")
            snapshot = decrypt_snapshot(bundle, passphrase)
            if snapshot.device_id != match.group(1):
                raise SyncBundleError("A sync device shard identity is invalid.")
            if snapshot.device_id == self.device_id:
                own = snapshot
            else:
                other.append(snapshot)
                if len(other) > 1_000:
                    raise SyncBundleError("Sync folder contains too many device shards.")
        return own, tuple(other)

    def _publish(
        self, snapshot: SyncSnapshot, passphrase: str | None, *, allowed=lambda: True
    ) -> None:
        if not allowed():
            raise SyncError("Synchronization is paused.")
        directory = self._directory(create=True)
        bundle = encrypt_snapshot(snapshot, passphrase)
        if len(bundle) > SYNC_BUNDLE_MAX_BYTES:
            raise SyncBundleError("Encrypted sync device shard is too large.")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".device-{self.device_id}.",
            suffix=".tmp",
            dir=directory,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(bundle)
                stream.flush()
                os.fsync(stream.fileno())
            if not allowed():
                raise SyncError("Synchronization is paused.")
            os.replace(temporary, self.shard_path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise

    def synchronize(
        self,
        local_snapshot: SyncSnapshot,
        passphrase: str | None,
        *,
        apply: Callable[[SyncSnapshot], None] | None = None,
        now: datetime | None = None,
        excluded_collections: frozenset[str] = frozenset(),
        excluded_devices: frozenset[str] = frozenset(),
        allowed=lambda: True,
    ) -> SyncResult:
        """Merge all visible shards, apply the result, then publish this device."""

        if local_snapshot.device_id != self.device_id:
            raise SyncConfigurationError("Local sync snapshot has the wrong device identity.")
        validate_sync_passphrase(passphrase)
        timestamp = _utc(now or datetime.now(UTC))
        self.allowed = allowed
        self.excluded_devices = excluded_devices
        if not allowed():
            raise SyncError("Synchronization is paused.")
        previous, other = self._read_shards(passphrase)

        def filtered(snapshot: SyncSnapshot) -> SyncSnapshot:
            selected = snapshot.model_copy(
                update={
                    "records": tuple(
                        r for r in snapshot.records if r.collection not in excluded_collections
                    ),
                    "tombstones": tuple(
                        t for t in snapshot.tombstones if t.collection not in excluded_collections
                    ),
                }
            )
            return normalize_legacy_phone_identities(selected)

        # Excluded private collections are neither received, republished, nor
        # treated as local deletions when this device opts out.
        previous = filtered(previous) if previous else None
        other = tuple(filtered(snapshot) for snapshot in other)
        local_snapshot = filtered(local_snapshot)
        profiles = _profile_ids((*other, *(() if previous is None else (previous,))))
        if local_snapshot.profile_id is not None:
            profiles.add(local_snapshot.profile_id)
        if len(profiles) > 1:
            raise SyncError("The selected sync folder contains multiple Hub profiles.")
        profile_id = next(iter(profiles), uuid4().hex)

        # A newly paired device has freshly persisted default preferences.  Do
        # not let those defaults outrank the established profile's preferences
        # merely because this database was created later in wall-clock time.
        # Local tasks and definitions still participate in the first merge.
        local_records = local_snapshot.records
        if local_snapshot.profile_id is None and profiles:
            local_records = tuple(
                record for record in local_records if record.collection != "settings"
            )

        current_keys = {(record.collection, record.record_id) for record in local_records}
        tombstones = list(local_snapshot.tombstones)
        if previous is not None:
            for record in previous.records:
                key = (record.collection, record.record_id)
                if key not in current_keys and not any(
                    item.collection == record.collection and item.record_id == record.record_id
                    for item in tombstones
                ):
                    tombstones.append(
                        SyncTombstone(
                            collection=record.collection,
                            record_id=record.record_id,
                            deleted_at=max(timestamp, record.updated_at),
                        )
                    )
            tombstones.extend(previous.tombstones)
        candidate = local_snapshot.model_copy(
            update={
                "profile_id": profile_id,
                "device_id": self.device_id,
                "generated_at": timestamp,
                "records": local_records,
                "tombstones": tuple(
                    {(item.collection, item.record_id): item for item in tombstones}.values()
                ),
            }
        )
        merged, conflicts = merge_snapshots(
            (candidate, *other),
            profile_id=profile_id,
            device_id=self.device_id,
            generated_at=timestamp,
        )
        if not allowed():
            raise SyncError("Synchronization is paused.")
        if apply is not None:
            applied = apply(merged)
            if isinstance(applied, SyncSnapshot):
                merged = applied
        self._publish(merged, passphrase, allowed=allowed)
        return SyncResult(
            profile_id=profile_id,
            completed_at=timestamp,
            remote_device_count=len(other),
            device_snapshots=tuple(
                DeviceSnapshotStatus(
                    device_id=snapshot.device_id, generated_at=snapshot.generated_at
                )
                for snapshot in sorted((merged, *other), key=lambda snapshot: snapshot.device_id)
            ),
            record_count=len(merged.records),
            tombstone_count=len(merged.tombstones),
            conflict_count=conflicts,
        )


class SyncService:
    """Persist local sync configuration and invoke the file transport."""

    def __init__(self, settings_repository: SettingsRepository) -> None:
        self.settings_repository = settings_repository

    def _device_id(self) -> str:
        value = self.settings_repository.get(_SYNC_DEVICE_ID_KEY)
        if isinstance(value, str) and _DEVICE_ID_RE.fullmatch(value):
            return value
        generated = uuid4().hex
        self.settings_repository.set(_SYNC_DEVICE_ID_KEY, generated)
        return generated

    def device_id(self) -> str:
        """Return the stable local device identity used for the shard filename."""

        return self._device_id()

    def endpoint(self) -> Path | None:
        value = self.settings_repository.get(_SYNC_ENDPOINT_KEY)
        if not isinstance(value, str) or not value.strip():
            return None
        return FileSyncEngine._normalize_endpoint(value)

    def configure(self, endpoint: Path | str, *, enabled: bool = True) -> SyncStatus:
        normalized = FileSyncEngine._normalize_endpoint(endpoint)
        try:
            normalized.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise SyncConfigurationError("Sync folder could not be created.") from error
        previous_endpoint = self.settings_repository.get(_SYNC_ENDPOINT_KEY)
        if previous_endpoint != os.fspath(normalized):
            self.settings_repository.delete(_SYNC_DEVICE_SNAPSHOTS_KEY)
            if previous_endpoint is not None:
                # A role selection authorizes handover only in its selected
                # folder, not a different profile chosen before the next sync.
                self.settings_repository.delete(_RELAY_ACTION_KEY)
        self.settings_repository.set(_SYNC_ENDPOINT_KEY, os.fspath(normalized))
        self.settings_repository.set(_SYNC_ENABLED_KEY, bool(enabled))
        self.settings_repository.delete(_SYNC_LAST_ERROR_KEY)
        return self.status()

    def disable(self) -> SyncStatus:
        self.settings_repository.set(_SYNC_ENABLED_KEY, False)
        return self.status()

    def passphrase_required(self) -> bool:
        return self.settings_repository.get("sync.passphrase_required", True) is not False

    def set_passphrase_required(self, required: bool) -> SyncStatus:
        if type(required) is not bool:
            raise SyncConfigurationError("Sync passphrase setting is invalid.")
        self.settings_repository.set("sync.passphrase_required", required)
        self.settings_repository.delete(_SYNC_LAST_ERROR_KEY)
        return self.status()

    def provider_relay_role(self) -> SyncRole:
        value = self.settings_repository.get(_RELAY_ROLE_KEY, "local")
        if isinstance(value, str) and value in {"local", "collector", "consumer"}:
            return value
        return "local"

    def set_provider_relay_role(self, role: SyncRole) -> SyncStatus:
        if role not in {"local", "collector", "consumer"}:
            raise SyncConfigurationError("Provider relay device role is invalid.")
        previous = self.provider_relay_role()
        if role == previous:
            return self.status(inspect_folder=False)
        # Defer folder access to the sync worker, where pause/lock and protection
        # checks apply. Persist intent so an offline change survives a restart.
        if role == "collector":
            self.settings_repository.set(_RELAY_ACTION_KEY, "claim")
            if self.settings_repository.get("sync.v2.enabled", False) is True:
                self.settings_repository.set(
                    "sync.v2.relay.intent_base",
                    self.settings_repository.get("sync.v2.relay.observed_tips", []),
                )
        elif previous == "collector":
            self.settings_repository.set(_RELAY_ACTION_KEY, "release")
        self.settings_repository.set(_RELAY_ROLE_KEY, role)
        for key in (_RELAY_DEVICE_ID_KEY, _RELAY_LAST_SYNC_KEY, _RELAY_ITEM_COUNT_KEY):
            self.settings_repository.delete(key)
        self.settings_repository.delete(_SYNC_LAST_ERROR_KEY)
        return self.status(inspect_folder=False)

    def reconcile_provider_relay(
        self, profile_id: str, passphrase: str | None, *, allowed=lambda: True
    ) -> SyncRole:
        """Release our old publication or follow an explicitly selected successor."""
        self._check_relay_allowed(allowed)
        if self.settings_repository.get("sync.v2.enabled", False) is True:
            from personal_hub.sync.v2.relay import ProviderRelay

            return ProviderRelay(self, passphrase, profile_id, allowed=allowed).reconcile()
        role = self.provider_relay_role()
        action = self.settings_repository.get(_RELAY_ACTION_KEY)
        if role == "local" and action != "release":
            return role
        endpoint = self.endpoint()
        if endpoint is None:
            raise SyncConfigurationError("Configure a shared sync folder before transferring.")
        directory = self._provider_relay_directory(endpoint, create=False)
        if action == "release":
            for path in (
                directory / _RELAY_FILE_NAME,
                directory / f"collector-{self._device_id()}.relay",
            ):
                self._check_relay_allowed(allowed)
                if not path.exists() and not path.is_symlink():
                    continue
                snapshot = self._read_provider_relay_path(path, passphrase, profile_id)
                if snapshot.collector_device_id == self._device_id():
                    self._retire_provider_relay(path, snapshot, passphrase, allowed=allowed)
            self._check_relay_allowed(allowed)
            self.settings_repository.delete(_RELAY_ACTION_KEY)
        elif role == "collector" and action != "claim":
            snapshot = self.read_provider_relay(passphrase, profile_id=profile_id, allowed=allowed)
            if snapshot is not None and snapshot.collector_device_id != self._device_id():
                self._check_relay_allowed(allowed)
                self.set_provider_relay_role("consumer")
                return self.reconcile_provider_relay(profile_id, passphrase, allowed=allowed)
        return self.provider_relay_role()

    def resolve_provider_relay_here(self):
        """Explicit local intent based on every competing generation already seen."""
        if self.settings_repository.get("sync.v2.enabled", False) is not True:
            raise SyncConfigurationError("Upgrade this profile before generation handover.")
        tips = self.settings_repository.get("sync.v2.relay.observed_tips", [])
        if not isinstance(tips, list) or not tips:
            raise SyncConfigurationError("Sync first to inspect provider collector generations.")
        self.settings_repository.set("sync.v2.relay.intent_base", tips)
        self.settings_repository.set(_RELAY_ACTION_KEY, "claim")
        self.settings_repository.set(_RELAY_ROLE_KEY, "collector")
        return self.status(inspect_folder=False)

    def provider_relay_categories(self) -> tuple[RelayCategory, ...]:
        value = self.settings_repository.get(_RELAY_CATEGORIES_KEY)
        if not isinstance(value, list):
            return RELAY_CATEGORIES
        selected = {item for item in value if isinstance(item, str) and item in RELAY_CATEGORIES}
        return tuple(item for item in RELAY_CATEGORIES if item in selected)

    def set_provider_relay_categories(self, categories: Iterable[str]) -> SyncStatus:
        selected = tuple(dict.fromkeys(categories))
        if any(item not in RELAY_CATEGORIES for item in selected):
            raise SyncConfigurationError("Provider relay content selection is invalid.")
        normalized = [item for item in RELAY_CATEGORIES if item in selected]
        self.settings_repository.set(_RELAY_CATEGORIES_KEY, normalized)
        return self.status()

    def publish_provider_relay(
        self,
        snapshot: ProviderRelaySnapshot,
        passphrase: str | None,
        *,
        allowed=lambda: True,
    ) -> ProviderRelaySnapshot:
        self._check_relay_allowed(allowed)
        endpoint = self.endpoint()
        enabled = self.settings_repository.get(_SYNC_ENABLED_KEY, False) is True
        if not enabled or endpoint is None:
            raise SyncConfigurationError("Configure a shared sync folder before publishing.")
        device_id = self._device_id()
        if snapshot.collector_device_id != device_id:
            raise SyncConfigurationError(
                "Provider relay snapshot has the wrong collector identity."
            )
        if self.settings_repository.get("sync.v2.enabled", False) is True:
            from personal_hub.sync.v2.relay import ProviderRelay

            return ProviderRelay(self, passphrase, snapshot.profile_id, allowed=allowed).publish(
                snapshot
            )
        self._check_relay_allowed(allowed)
        directory = self._provider_relay_directory(endpoint, create=True)
        path = directory / _RELAY_FILE_NAME
        previous = (
            self._read_provider_relay_path(path, passphrase, snapshot.profile_id)
            if path.exists() or path.is_symlink()
            else None
        )
        legacy = []
        for candidate in self._provider_relay_candidates(directory):
            self._check_relay_allowed(allowed)
            legacy.append(
                (
                    candidate,
                    self._read_provider_relay_path(candidate, passphrase, snapshot.profile_id),
                )
            )
        claim = self.settings_repository.get(_RELAY_ACTION_KEY) == "claim"
        owners = {item.collector_device_id for _, item in legacy}
        if previous is not None:
            owners = {previous.collector_device_id}
        if owners - {device_id} and not claim:
            raise SyncConfigurationError(
                "Another device is the provider collector. Sync again to follow it."
            )
        bundle = encrypt_provider_relay(snapshot, passphrase)
        if len(bundle) > PROVIDER_RELAY_BUNDLE_MAX_BYTES:
            raise SyncBundleError("Encrypted provider relay snapshot is too large.")
        self._check_relay_allowed(allowed)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".collector-{device_id}.",
            suffix=".tmp",
            dir=directory,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(bundle)
                stream.flush()
                os.fsync(stream.fileno())
            self._check_relay_allowed(allowed)
            current = (
                self._read_provider_relay_path(path, passphrase, snapshot.profile_id)
                if path.exists() or path.is_symlink()
                else None
            )
            if current != previous:
                raise SyncConfigurationError(
                    "The provider collector changed during sync. Retry sync."
                )
            os.replace(temporary, path)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        # The claim has succeeded even if legacy cleanup is interrupted. Keeping
        # it pending would let this device reclaim a later successor's slot.
        self.settings_repository.delete(_RELAY_ACTION_KEY)
        # Publish first: an interrupted migration still leaves a complete active
        # snapshot. Readers prefer that stable slot over legacy per-device files.
        for candidate, old in legacy:
            self._retire_provider_relay(candidate, old, passphrase, allowed=allowed)
        self._check_relay_allowed(allowed)
        return snapshot

    def read_provider_relay(
        self, passphrase: str | None, *, profile_id: str | None = None, allowed=lambda: True
    ) -> ProviderRelaySnapshot | None:
        self._check_relay_allowed(allowed)
        endpoint = self.endpoint()
        enabled = self.settings_repository.get(_SYNC_ENABLED_KEY, False) is True
        if not enabled or endpoint is None:
            raise SyncConfigurationError("Configure a shared sync folder before receiving.")
        if self.settings_repository.get("sync.v2.enabled", False) is True:
            from personal_hub.sync.v2.relay import ProviderRelay

            profile = profile_id or self.settings_repository.get(_SYNC_PROFILE_ID_KEY)
            return ProviderRelay(self, passphrase, profile, allowed=allowed).read()
        directory = self._provider_relay_directory(endpoint, create=False)
        path = directory / _RELAY_FILE_NAME
        if path.exists() or path.is_symlink():
            snapshot = self._read_provider_relay_path(path, passphrase, profile_id)
            self._check_relay_allowed(allowed)
            return snapshot
        candidates = self._provider_relay_candidates(directory)
        if not candidates:
            return None
        if len(candidates) != 1:
            raise SyncConfigurationError("The shared folder has more than one provider collector.")
        snapshot = self._read_provider_relay_path(candidates[0], passphrase, profile_id)
        self._check_relay_allowed(allowed)
        return snapshot

    @staticmethod
    def _check_relay_allowed(allowed) -> None:
        if not allowed():
            raise SyncError("Synchronization is paused.")

    @staticmethod
    def _read_provider_relay_path(
        path: Path, passphrase: str | None, profile_id: str | None
    ) -> ProviderRelaySnapshot:
        if path.is_symlink() or not path.is_file():
            raise SyncBundleError("Provider relay folder contains an invalid collector shard.")
        try:
            with path.open("rb") as stream:
                bundle = stream.read(PROVIDER_RELAY_BUNDLE_MAX_BYTES + 1)
        except OSError as error:
            raise SyncConfigurationError("Provider relay shard could not be read.") from error
        if len(bundle) > PROVIDER_RELAY_BUNDLE_MAX_BYTES:
            raise SyncBundleError("Provider relay shard is too large.")
        snapshot = decrypt_provider_relay(bundle, passphrase)
        match = _RELAY_FILE_RE.fullmatch(path.name)
        if path.name != _RELAY_FILE_NAME and (
            match is None or snapshot.collector_device_id != match.group(1)
        ):
            raise SyncBundleError("Provider relay shard identity is invalid.")
        if profile_id is not None and snapshot.profile_id != profile_id:
            raise SyncBundleError("The provider relay belongs to another Personal Hub profile.")
        return snapshot

    def _retire_provider_relay(
        self, path: Path, snapshot: ProviderRelaySnapshot, passphrase: str | None, *, allowed
    ) -> None:
        self._check_relay_allowed(allowed)
        if self._read_provider_relay_path(path, passphrase, snapshot.profile_id) != snapshot:
            raise SyncConfigurationError("The provider collector changed during sync. Retry sync.")
        retired = path.parent / f"collector-{snapshot.collector_device_id}.retired"
        if retired.is_symlink() or (retired.exists() and not retired.is_file()):
            raise SyncBundleError("Provider relay archive path is invalid.")
        self._check_relay_allowed(allowed)
        os.replace(path, retired)

    @staticmethod
    def _provider_relay_directory(endpoint: Path, *, create: bool) -> Path:
        engine = FileSyncEngine(endpoint, device_id="0" * 32)
        return engine._directory(create=create)

    @staticmethod
    def _provider_relay_candidates(directory: Path) -> list[Path]:
        if not directory.exists():
            return []
        try:
            candidates = []
            for path in directory.iterdir():
                if _RELAY_FILE_RE.fullmatch(path.name) is not None:
                    candidates.append(path)
                    if len(candidates) > 1_000:
                        raise SyncBundleError("Provider relay folder contains too many collectors.")
            return sorted(candidates)
        except OSError as error:
            raise SyncConfigurationError("Provider relay folder could not be listed.") from error

    def record_provider_relay_sync(
        self,
        *,
        at: datetime,
        item_count: int,
        collector_device_id: str | None = None,
    ) -> None:
        timestamp = _utc(at)
        if not 0 <= item_count <= 50_000:
            raise SyncConfigurationError("Provider relay item count is invalid.")
        if collector_device_id is not None and not _DEVICE_ID_RE.fullmatch(collector_device_id):
            raise SyncConfigurationError("Provider relay device identity is invalid.")
        self.settings_repository.set(_RELAY_LAST_SYNC_KEY, timestamp.isoformat())
        self.settings_repository.set(_RELAY_ITEM_COUNT_KEY, item_count)
        if collector_device_id is None:
            self.settings_repository.delete(_RELAY_DEVICE_ID_KEY)
        else:
            self.settings_repository.set(_RELAY_DEVICE_ID_KEY, collector_device_id)
        self.settings_repository.delete(_SYNC_LAST_ERROR_KEY)

    def record_provider_relay_error(self, message: str = _SAFE_ERROR) -> None:
        self.settings_repository.set(_SYNC_LAST_ERROR_KEY, " ".join(message.split())[:240])

    def record_error(self, message: str = _SAFE_ERROR) -> None:
        self.settings_repository.set(_SYNC_LAST_ERROR_KEY, " ".join(message.split())[:240])

    def _device_snapshots(self) -> tuple[DeviceSnapshotStatus, ...]:
        try:
            value = self.settings_repository.get(_SYNC_DEVICE_SNAPSHOTS_KEY, [])
            if not isinstance(value, list) or len(value) > 8:
                return ()
            if any(not isinstance(group, dict) or len(group) > 128 for group in value):
                return ()
            snapshots = tuple(
                DeviceSnapshotStatus(device_id=device, generated_at=datetime.fromisoformat(stamp))
                for group in value
                for device, stamp in group.items()
            )
        except (TypeError, ValueError):
            return ()
        if len(snapshots) > 1_001 or len({item.device_id for item in snapshots}) != len(snapshots):
            return ()
        return snapshots

    def status(self, *, inspect_folder: bool = True) -> SyncStatus:
        configuration_error = False
        try:
            if inspect_folder:
                endpoint = self.endpoint()
            else:
                # Display saved configuration/last-run results without probing
                # a possibly disconnected SMB or cloud folder on the UI thread.
                # Configuration and all actual exchanges still validate paths.
                value = self.settings_repository.get(_SYNC_ENDPOINT_KEY)
                endpoint = Path(value) if isinstance(value, str) and value.strip() else None
        except SyncConfigurationError:
            # Settings are user-editable database values.  A moved folder or
            # a path that has become a file must not make the Settings page
            # itself fail to render.
            endpoint = None
            configuration_error = True
        enabled = self.settings_repository.get(_SYNC_ENABLED_KEY, False) is True
        last_sync_value = self.settings_repository.get(_SYNC_LAST_SYNC_KEY)
        last_sync: datetime | None = None
        if isinstance(last_sync_value, str):
            try:
                last_sync = _utc(datetime.fromisoformat(last_sync_value))
            except ValueError:
                last_sync = None
        last_error = self.settings_repository.get(_SYNC_LAST_ERROR_KEY)
        if not isinstance(last_error, str):
            last_error = None
        profile = self.settings_repository.get(_SYNC_PROFILE_ID_KEY)
        profile_paired = isinstance(profile, str) and bool(profile)
        record_count = self.settings_repository.get(_SYNC_RECORD_COUNT_KEY, 0)
        remote_device_count = self.settings_repository.get(_SYNC_REMOTE_DEVICE_COUNT_KEY, 0)
        if type(record_count) is not int or not 0 <= record_count <= 50_000:
            record_count = 0
        if type(remote_device_count) is not int or not 0 <= remote_device_count <= 1_000:
            remote_device_count = 0
        relay_role = self.provider_relay_role()
        relay_categories = self.provider_relay_categories()
        relay_last_value = self.settings_repository.get(_RELAY_LAST_SYNC_KEY)
        relay_last_sync: datetime | None = None
        if isinstance(relay_last_value, str):
            try:
                relay_last_sync = _utc(datetime.fromisoformat(relay_last_value))
            except ValueError:
                relay_last_sync = None
        relay_item_count = self.settings_repository.get(_RELAY_ITEM_COUNT_KEY, 0)
        if type(relay_item_count) is not int or not 0 <= relay_item_count <= 50_000:
            relay_item_count = 0
        relay_device_id = self.settings_repository.get(_RELAY_DEVICE_ID_KEY)
        if not isinstance(relay_device_id, str) or not _DEVICE_ID_RE.fullmatch(relay_device_id):
            relay_device_id = None
        state = "not_configured"
        if enabled and (endpoint is not None or configuration_error):
            state = "error" if last_error or configuration_error else "ready"
        elif not enabled and endpoint is not None:
            state = "disabled"
        return SyncStatus(
            state=state,
            enabled=enabled,
            passphrase_required=self.passphrase_required(),
            endpoint=None if endpoint is None else os.fspath(endpoint),
            device_id=self._device_id(),
            profile_paired=profile_paired,
            last_sync_at=last_sync,
            last_error=last_error,
            remote_device_count=remote_device_count,
            device_snapshots=self._device_snapshots(),
            record_count=record_count,
            relay_role=relay_role,
            relay_categories=tuple(relay_categories),
            relay_last_sync_at=relay_last_sync,
            relay_item_count=relay_item_count,
            relay_device_id=relay_device_id,
        )

    def synchronize(
        self,
        local_snapshot: SyncSnapshot,
        passphrase: str | None,
        *,
        apply: Callable[[SyncSnapshot], None] | None = None,
        now: datetime | None = None,
        allowed=lambda: True,
    ) -> SyncResult:
        if not allowed():
            raise SyncError("Synchronization is paused.")
        endpoint = self.endpoint()
        enabled = self.settings_repository.get(_SYNC_ENABLED_KEY, False) is True
        if not enabled or endpoint is None:
            raise SyncConfigurationError("Configure a shared sync folder before syncing.")
        engine = FileSyncEngine(endpoint, device_id=self._device_id())
        try:
            excluded = (
                frozenset()
                if self.settings_repository.get("logging.sync_reflections", False) is True
                else frozenset({"reflections"})
            )
            selected = set()
            from personal_hub.sync.history import CATEGORIES

            for category, collections in CATEGORIES.items():
                if self.settings_repository.get("sync.history." + category, False) is True:
                    selected.update(collections)
            if selected.intersection({"measurements", "locations", "phone_usage"}):
                selected.update({"metric_definitions", "metric_sources"})
            excluded = excluded | (HISTORY_COLLECTIONS - selected)
            from personal_hub.devices import removed_peers

            result = engine.synchronize(
                local_snapshot,
                passphrase,
                apply=apply,
                now=now,
                excluded_collections=excluded,
                excluded_devices=removed_peers(self.settings_repository),
                allowed=allowed,
            )
        except (SyncError, SyncBundleError, SyncPassphraseError) as error:
            self.record_error(str(error))
            raise
        self.settings_repository.set(_SYNC_PROFILE_ID_KEY, result.profile_id)
        self.settings_repository.set(_SYNC_LAST_SYNC_KEY, result.completed_at.isoformat())
        self.settings_repository.set(_SYNC_RECORD_COUNT_KEY, result.record_count)
        self.settings_repository.set(_SYNC_REMOTE_DEVICE_COUNT_KEY, result.remote_device_count)
        self.settings_repository.set(
            _SYNC_DEVICE_SNAPSHOTS_KEY,
            # Compact ISO UTC times and groups fit the settings repository's
            # 128-item containers and 64 KiB value limit even at 1,001 devices.
            [
                {
                    snapshot.device_id: snapshot.generated_at.isoformat()
                    .replace("-", "")
                    .replace(":", "")
                    .replace("+0000", "Z")
                    for snapshot in result.device_snapshots[offset : offset + 128]
                }
                for offset in range(0, len(result.device_snapshots), 128)
            ],
        )
        self.settings_repository.delete(_SYNC_LAST_ERROR_KEY)
        return result


__all__ = [
    "FileSyncEngine",
    "SYNC_ENDPOINT_DIRECTORY",
    "SyncConfigurationError",
    "SyncError",
    "SyncService",
    "merge_snapshots",
]
