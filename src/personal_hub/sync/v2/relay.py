"""Immutable provider generations with explicit, causally based collector handover.

Concurrent offline promotions remain competing tips. No filesystem lock, mtime or
lexical winner elects a collector. Consumers retain their last validated snapshot
until the user explicitly selects a successor based on all observed tips.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from datetime import datetime, timedelta
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator
from sqlalchemy import select

from personal_hub.storage.database import HubSyncV2ReplicaObjectRow
from personal_hub.sync.crypto import (
    PROVIDER_RELAY_BUNDLE_MAX_BYTES,
    decrypt_provider_relay,
    encrypt_provider_relay,
)
from personal_hub.sync.service import SyncConfigurationError
from personal_hub.sync.v2.contracts import (
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    OpaqueId,
    ProfileId,
    WireContract,
    canonical_json,
)
from personal_hub.sync.v2.discovery import list_registrations
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.recovery import ObjectReference
from personal_hub.sync.v2.replica import retain
from personal_hub.sync.v2.transport import ObjectMissing, SharedFolderObjectTransport, SyncPaused


class RelayGeneration(WireContract):
    format: Literal["personal-hub-relay-generation-v2"] = "personal-hub-relay-generation-v2"
    generation_id: OpaqueId
    profile_id: ProfileId
    device_id: OpaqueId
    incarnation_id: OpaqueId
    parents: tuple[OpaqueId, ...] = Field(default=(), max_length=64)
    role: Literal["collector", "released"] = "collector"

    @model_validator(mode="after")
    def distinct(self):
        if self.generation_id in self.parents or len(set(self.parents)) != len(self.parents):
            raise ValueError("Invalid provider generation ancestry.")
        return self


class RelayPublication(WireContract):
    format: Literal["personal-hub-relay-publication-v2"] = "personal-hub-relay-publication-v2"
    snapshot_id: OpaqueId
    profile_id: ProfileId
    generation_id: OpaqueId
    device_id: OpaqueId
    incarnation_id: OpaqueId
    previous_snapshot_id: OpaqueId | None = None
    sequence: int = Field(ge=1, le=2**53 - 1)
    chunks: tuple[ObjectReference, ...] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def bounded(self):
        if (self.sequence == 1) != (self.previous_snapshot_id is None):
            raise ValueError("Invalid provider publication prefix.")
        if sum(item.byte_count for item in self.chunks) > PROVIDER_RELAY_BUNDLE_MAX_BYTES or len(
            {item.object_id for item in self.chunks}
        ) != len(self.chunks):
            raise ValueError("Provider snapshot exceeds its chunk budget.")
        if any(item.byte_count > 1024 * 1024 for item in self.chunks):
            raise ValueError("Provider snapshot chunk is too large.")
        return self


def _next(profile, generation, previous):
    return hashlib.sha256(f"{profile}/{generation}/{previous or 'first'}".encode()).hexdigest()[:32]


class ProviderRelay:
    def __init__(self, service, passphrase, profile, *, allowed):
        self.service, self.settings = service, service.settings_repository
        self.database = self.settings.database
        self.profile, self.passphrase, self.codec, self.allowed = (
            profile,
            passphrase,
            ObjectCodec(passphrase),
            allowed,
        )
        self.root = service.endpoint() / ".personal-hub-sync-v2"
        self.device, self.incarnation = (
            service.device_id(),
            self.settings.get("sync.v2.incarnation"),
        )
        from personal_hub.sync.v2.engine import _Budget

        self.budget = _Budget(
            allowed, byte_limit=64 * 1024 * 1024, seconds=30, clock=time.monotonic
        )
        if not isinstance(self.incarnation, str):
            raise SyncConfigurationError("Upgrade this writer before provider relay handover.")

    def check(self):
        self.budget.check()
        if not self.allowed():
            raise SyncPaused("Synchronization is paused.")

    def adapter(self, path):
        from personal_hub.sync.v2.engine import _Metered

        return _Metered(
            SharedFolderObjectTransport(self.root / path, allowed=self.allowed, anchor=self.root),
            self.budget,
        )

    def encode(self, value):
        self.check()
        return self.codec.encode(
            canonical_json(value),
            plaintext_limit=MAX_COMMIT_BYTES,
            bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
        )

    def decode(self, value, model):
        self.check()
        return model.model_validate_json(
            self.codec.decode(
                value, plaintext_limit=MAX_COMMIT_BYTES, bundle_limit=MAX_COMMIT_BUNDLE_BYTES
            )
        )

    def generations(self):
        self.check()
        adapter = self.adapter("relay-generations")
        values = {}
        for identifier in list_registrations(
            self.root / "relay-generations", allowed=self.allowed, limit=4096
        ):
            encoded = adapter.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES)
            cache_key = "sync.v2.relay.generation." + identifier
            cached = self.settings.get(cache_key)
            digest = hashlib.sha256(encoded).hexdigest()
            if isinstance(cached, dict) and cached.get("sha256") == digest:
                value = RelayGeneration.model_validate_json(json.dumps(cached["manifest"]))
            else:
                value = self.decode(encoded, RelayGeneration)
                self.settings.set(
                    cache_key, {"sha256": digest, "manifest": value.model_dump(mode="json")}
                )
            if value.generation_id != identifier:
                raise SyncConfigurationError("Provider generation identity failed verification.")
            if value.profile_id == self.profile:
                values[identifier] = value
        for value in values.values():
            if any(parent not in values for parent in value.parents):
                raise SyncConfigurationError(
                    "Provider handover is waiting for its base generation."
                )
        # A cycle cannot be resolved by picking an arbitrary collector.
        remaining, visited = dict(values), set()
        while remaining:
            ready = [
                key for key, value in remaining.items() if set(value.parents).issubset(visited)
            ]
            if not ready:
                raise SyncConfigurationError("Provider handover ancestry needs repair.")
            for key in ready:
                visited.add(key)
                del remaining[key]
        parents = {parent for value in values.values() for parent in value.parents}
        tips = sorted(set(values) - parents)
        self.settings.set("sync.v2.relay.observed_tips", tips)
        self.settings.set(
            "sync.v2.relay.generations", [values[key].model_dump(mode="json") for key in tips]
        )
        return values, tips

    def _generation(self, role, parents):
        self.check()
        pending = self.settings.get("sync.v2.relay.generation_pending")
        if pending is None:
            value = RelayGeneration(
                generation_id=uuid4().hex,
                profile_id=self.profile,
                device_id=self.device,
                incarnation_id=self.incarnation,
                parents=tuple(parents),
                role=role,
            )
            pending = {
                "manifest": value.model_dump(mode="json"),
                "encoded": base64.b64encode(self.encode(value)).decode(),
            }
            self.settings.set("sync.v2.relay.generation_pending", pending)
        value = RelayGeneration.model_validate_json(json.dumps(pending["manifest"]))
        if value.role != role or value.parents != tuple(parents):
            raise SyncConfigurationError(
                "Finish or review the pending provider handover before changing its decision."
            )
        encoded = base64.b64decode(pending["encoded"], validate=True)
        if self.decode(encoded, RelayGeneration) != value or (
            value.profile_id,
            value.device_id,
            value.incarnation_id,
        ) != (self.profile, self.device, self.incarnation):
            raise SyncConfigurationError("The pending provider handover has a different context.")
        adapter = self.adapter("relay-generations")
        adapter.create(value.generation_id, encoded)
        if adapter.read(value.generation_id, limit=MAX_COMMIT_BUNDLE_BYTES) != encoded:
            raise SyncConfigurationError("Provider handover readback failed.")
        self.check()
        self.settings.delete("sync.v2.relay.generation_pending")
        self.settings.delete("sync.provider_relay_action")
        self.settings.delete("sync.v2.relay.intent_base")
        return value

    def reconcile(self):
        self.check()
        role = self.service.provider_relay_role()
        action = self.settings.get("sync.provider_relay_action")
        if role == "local" and action != "release":
            return role
        if self.settings.get("sync.v2.writer_retired", False) is True and role == "collector":
            raise SyncConfigurationError(
                "This retired writer must rejoin before provider publication."
            )
        values, tips = self.generations()
        base = self.settings.get("sync.v2.relay.intent_base", [])
        if not isinstance(base, list) or any(parent not in values for parent in base):
            raise SyncConfigurationError("Provider handover is waiting for its selected base.")
        if action == "release":
            owned = [
                key
                for key in tips
                if values[key].device_id == self.device
                and values[key].incarnation_id == self.incarnation
            ]
            if owned:
                self._generation("released", owned)
            else:
                self.settings.delete("sync.provider_relay_action")
            values, tips = self.generations()
        elif role == "collector" and (action == "claim" or not tips):
            self._generation("collector", base)
            values, tips = self.generations()
        if len(tips) > 1:
            self.settings.set("sync.v2.relay.conflict", True)
            raise SyncConfigurationError(
                "Competing provider handovers need an explicit collector choice. The last validated snapshot is retained."
            )
        self.settings.set("sync.v2.relay.conflict", False)
        current = values[tips[0]] if tips else None
        self.settings.set(
            "sync.v2.relay.active", current.model_dump(mode="json") if current else None
        )
        if (
            role == "collector"
            and current
            and (
                current.role != "collector"
                or (current.device_id, current.incarnation_id) != (self.device, self.incarnation)
            )
        ):
            self.settings.set("sync.provider_relay_role", "consumer")
        return self.service.provider_relay_role()

    def active(self):
        value = self.settings.get("sync.v2.relay.active")
        return RelayGeneration.model_validate_json(json.dumps(value)) if value else None

    def _cursor_key(self, generation):
        return "sync.v2.relay.cursor." + generation.generation_id

    def _pending_key(self, generation):
        return "sync.v2.relay.pending." + generation.generation_id

    def _published_key(self, generation):
        return "sync.v2.relay.published." + generation.generation_id

    @staticmethod
    def _content_digest(snapshot):
        content = snapshot.model_dump(mode="json", exclude={"generated_at", "expires_at"})
        return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()

    def _already_published(self, generation, snapshot):
        """Published files are permanent, so repeat unchanged content only to extend its expiry.

        That is once a day for the 30-day validity used by the Hub.
        """
        saved = self.settings.get(self._published_key(generation))
        if not isinstance(saved, dict) or saved.get("digest") != self._content_digest(snapshot):
            return False
        age = snapshot.generated_at - datetime.fromisoformat(saved["generated_at"])
        validity = snapshot.expires_at - snapshot.generated_at
        return timedelta(0) <= age < validity / 30

    def publish(self, snapshot):
        self.check()
        generation = self.active()
        if (
            generation is None
            or generation.role != "collector"
            or (generation.device_id, generation.incarnation_id) != (self.device, self.incarnation)
        ):
            raise SyncConfigurationError("Select this writer explicitly as provider collector.")
        pending = self.settings.get(self._pending_key(generation))
        if pending is None:
            if self._already_published(generation, snapshot):
                return snapshot
            cursor = self.settings.get(self._cursor_key(generation), {})
            encoded = encrypt_provider_relay(snapshot, self.passphrase)
            objects = {
                uuid4().hex: encoded[offset : offset + 1024 * 1024]
                for offset in range(0, len(encoded), 1024 * 1024)
            }
            publication = RelayPublication(
                snapshot_id=uuid4().hex,
                profile_id=self.profile,
                generation_id=generation.generation_id,
                device_id=self.device,
                incarnation_id=self.incarnation,
                previous_snapshot_id=cursor.get("snapshot_id"),
                sequence=cursor.get("sequence", 0) + 1,
                chunks=tuple(
                    ObjectReference(
                        object_id=key,
                        byte_count=len(value),
                        sha256=hashlib.sha256(value).hexdigest(),
                    )
                    for key, value in objects.items()
                ),
            )
            header = self.encode(publication)
            with self.database.atomic_session(suppress_sync_capture=True) as session:
                retain(
                    session,
                    objects | {publication.snapshot_id: header},
                    kind="relay",
                    profile_id=self.profile,
                )
                pending = publication.model_dump(mode="json")
                self.settings.set(self._pending_key(generation), pending)
        publication = RelayPublication.model_validate_json(json.dumps(pending))
        files = self.adapter("relay-objects")
        chunks = []
        for reference in publication.chunks:
            with self.database.session() as session:
                row = session.scalar(
                    select(HubSyncV2ReplicaObjectRow).where(
                        HubSyncV2ReplicaObjectRow.kind == "relay",
                        HubSyncV2ReplicaObjectRow.object_id == reference.object_id,
                    )
                )
                if row is None:
                    raise SyncConfigurationError("A pending provider snapshot needs local repair.")
                content = row.content
            if (
                len(content) != reference.byte_count
                or hashlib.sha256(content).hexdigest() != reference.sha256
            ):
                raise SyncConfigurationError("A pending provider snapshot failed verification.")
            files.create(reference.object_id, content)
            chunks.append(content)
        with self.database.session() as session:
            header = session.scalar(
                select(HubSyncV2ReplicaObjectRow.content).where(
                    HubSyncV2ReplicaObjectRow.kind == "relay",
                    HubSyncV2ReplicaObjectRow.object_id == publication.snapshot_id,
                )
            )
        if header is None or self.decode(header, RelayPublication) != publication:
            raise SyncConfigurationError("A pending provider commit failed verification.")
        files.create(publication.snapshot_id, header)
        self.adapter("relay-index").create(
            _next(self.profile, generation.generation_id, publication.previous_snapshot_id), header
        )
        result = decrypt_provider_relay(b"".join(chunks), self.passphrase)
        if result.profile_id != self.profile or result.collector_device_id != self.device:
            raise SyncConfigurationError("A pending provider snapshot has a different identity.")
        self.check()
        self.settings.set(self._cursor_key(generation), pending)
        self.settings.set(
            self._published_key(generation),
            {
                "digest": self._content_digest(result),
                "generated_at": result.generated_at.isoformat(),
            },
        )
        self.settings.delete(self._pending_key(generation))
        return result

    def read(self):
        self.check()
        generation = self.active()
        if generation is None or generation.role != "collector":
            return None
        key = self._cursor_key(generation)
        saved = self.settings.get(key)
        publication = RelayPublication.model_validate_json(json.dumps(saved)) if saved else None
        newest, newest_snapshot = publication, None
        for _ in range(1):
            try:
                encoded = self.adapter("relay-index").read(
                    _next(
                        self.profile,
                        generation.generation_id,
                        newest.snapshot_id if newest else None,
                    ),
                    limit=MAX_COMMIT_BUNDLE_BYTES,
                )
            except ObjectMissing:
                break
            next_publication = self.decode(encoded, RelayPublication)
            if (
                next_publication.profile_id,
                next_publication.generation_id,
                next_publication.device_id,
                next_publication.incarnation_id,
                next_publication.previous_snapshot_id,
                next_publication.sequence,
            ) != (
                self.profile,
                generation.generation_id,
                generation.device_id,
                generation.incarnation_id,
                newest.snapshot_id if newest else None,
                newest.sequence + 1 if newest else 1,
            ):
                raise SyncConfigurationError("Provider publication prefix has diverged.")
            snapshot = self._read_snapshot(next_publication)
            newest, newest_snapshot = next_publication, snapshot
        if newest is None:
            return None
        if newest_snapshot is None:
            newest_snapshot = self._read_snapshot(newest)
        self.check()
        self.settings.set(key, newest.model_dump(mode="json"))
        return newest_snapshot

    def _read_snapshot(self, publication):
        chunks = []
        files = self.adapter("relay-objects")
        for reference in publication.chunks:
            content = files.read(reference.object_id, limit=1024 * 1024)
            if (
                len(content) != reference.byte_count
                or hashlib.sha256(content).hexdigest() != reference.sha256
            ):
                raise SyncConfigurationError("Provider snapshot readback failed verification.")
            chunks.append(content)
        snapshot = decrypt_provider_relay(b"".join(chunks), self.passphrase)
        if (
            snapshot.profile_id != self.profile
            or snapshot.collector_device_id != publication.device_id
        ):
            raise SyncConfigurationError("Provider snapshot has a different identity.")
        return snapshot
