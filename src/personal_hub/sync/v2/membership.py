"""Explicit retirement fences; immutable published history remains recoverable."""

import hashlib
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import Field, field_validator, model_validator
from sqlalchemy import select

from personal_hub.storage.database import (
    HubSyncV2ChangeRow,
    HubSyncV2CheckpointPageRow,
    HubSyncV2CheckpointRow,
    HubSyncV2RegistrationRow,
    HubSyncV2RetirementRow,
    HubSyncV2StreamRow,
)
from personal_hub.sync.v2.contracts import (
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    OpaqueId,
    ProfileId,
    ReceiveCursor,
    WireContract,
    WriterRegistration,
    canonical_json,
)
from personal_hub.sync.v2.discovery import list_registrations, registration_id
from personal_hub.sync.v2.publication import PublicationError
from personal_hub.sync.v2.recovery import CoveragePage, ObjectReference, RecoveryManifest
from personal_hub.sync.v2.transport import SharedFolderObjectTransport, SyncPaused, TransportError


class WriterRetirement(WireContract):
    format: Literal["personal-hub-sync-retirement-v2"] = "personal-hub-sync-retirement-v2"
    retirement_id: OpaqueId
    profile_id: ProfileId
    requested_by_device_id: OpaqueId
    requested_by_incarnation_id: OpaqueId
    target_device_id: OpaqueId
    target_incarnation_id: OpaqueId
    replica_device_id: OpaqueId
    replica_incarnation_id: OpaqueId
    checkpoint: ObjectReference
    covered: tuple[ReceiveCursor, ...] = Field(default=(), max_length=20)
    requested_at: datetime

    @field_validator("requested_at")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("retirement requires an aware timestamp")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def consistent(self):
        if self.checkpoint.byte_count > MAX_COMMIT_BUNDLE_BYTES:
            raise ValueError("retirement checkpoint exceeds its metadata budget")
        if len({cursor.collection for cursor in self.covered}) != len(self.covered):
            raise ValueError("retirement coverage contains duplicate streams")
        for cursor in self.covered:
            if (cursor.profile_id, cursor.device_id, cursor.incarnation_id) != (
                self.profile_id,
                self.target_device_id,
                self.target_incarnation_id,
            ) or not cursor.last_sequence:
                raise ValueError("retirement coverage belongs to another writer")
        return self


def _encode(codec, value):
    return codec.encode(
        canonical_json(value),
        plaintext_limit=MAX_COMMIT_BYTES,
        bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
    )


def _decode(codec, encoded, model):
    return model.model_validate_json(
        codec.decode(
            encoded, plaintext_limit=MAX_COMMIT_BYTES, bundle_limit=MAX_COMMIT_BUNDLE_BYTES
        )
    )


def verify_checkpoint(retirement, codec, adapter):
    catalog = adapter(f"recovery/{retirement.checkpoint.object_id}/catalog")
    encoded = catalog.read(retirement.checkpoint.object_id, limit=MAX_COMMIT_BUNDLE_BYTES)
    if (
        len(encoded) != retirement.checkpoint.byte_count
        or hashlib.sha256(encoded).hexdigest() != retirement.checkpoint.sha256
    ):
        raise PublicationError("The retirement checkpoint failed verification.")
    manifest = _decode(codec, encoded, RecoveryManifest)
    if (
        manifest.profile_id,
        manifest.checkpoint_id,
        manifest.replica_device_id,
        manifest.replica_incarnation_id,
    ) != (
        retirement.profile_id,
        retirement.checkpoint.object_id,
        retirement.replica_device_id,
        retirement.replica_incarnation_id,
    ):
        raise PublicationError("The retirement checkpoint has a different identity.")
    covered = []
    for reference in manifest.coverage:
        content = catalog.read(reference.object_id, limit=MAX_COMMIT_BUNDLE_BYTES)
        if (
            len(content) != reference.byte_count
            or hashlib.sha256(content).hexdigest() != reference.sha256
        ):
            raise PublicationError("Retirement coverage failed verification.")
        for cursor in _decode(codec, content, CoveragePage).cursors:
            if (cursor.profile_id, cursor.device_id, cursor.incarnation_id) == (
                retirement.profile_id,
                retirement.target_device_id,
                retirement.target_incarnation_id,
            ):
                covered.append(cursor)
    if tuple(sorted(covered, key=lambda cursor: cursor.collection)) != tuple(
        sorted(retirement.covered, key=lambda cursor: cursor.collection)
    ):
        raise PublicationError("Retirement coverage does not match its sealed checkpoint.")
    return manifest


class Membership:
    def __init__(self, database, root, identity, codec, *, allowed, meter=lambda value: value):
        self.database, self.root, self.identity, self.codec = database, root, identity, codec
        self.allowed, self.meter = allowed, meter
        self.targets, self.fences, self.pending_targets = set(), {}, set()
        self.fence_cursors, self.forked_targets = {}, set()
        self.waiting = 0

    def adapter(self, path):
        return self.meter(
            SharedFolderObjectTransport(self.root / path, allowed=self.allowed, anchor=self.root)
        )

    def _retain(self, value):
        target = (value.target_device_id, value.target_incarnation_id)
        self.targets.add(target)
        for cursor in value.covered:
            key = (*target, cursor.collection)
            previous = self.fence_cursors.get(key)
            if (
                previous
                and previous.last_sequence == cursor.last_sequence
                and previous.commit_id != cursor.commit_id
            ):
                self.forked_targets.add(target)
                self.waiting += 1
            if previous is None or previous.last_sequence < cursor.last_sequence:
                self.fence_cursors[key] = cursor
            self.fences[key] = max(self.fences.get(key, 0), cursor.last_sequence)

    def limit(self, identity):
        target = (identity.device_id, identity.incarnation_id)
        if target in self.forked_targets:
            return 0
        return (
            self.fences.get((*target, identity.collection), 0) if target in self.targets else None
        )

    def synchronize(self, *, publish_local=True):
        if not self.allowed():
            raise SyncPaused("Synchronization is paused.")
        catalog = self.adapter("membership")
        with self.database.session() as session:
            stored = list(
                session.scalars(
                    select(HubSyncV2RetirementRow)
                    .where(HubSyncV2RetirementRow.profile_id == self.identity.profile_id)
                    .limit(4097)
                )
            )
            if len(stored) > 4096:
                raise PublicationError("The retirement catalog exceeds its metadata budget.")
            known = {row.retirement_id for row in stored}
            pending = [
                (row.retirement_id, row.encoded)
                for row in stored
                if row.local and not row.published
            ]
            for row in stored:
                self._retain(WriterRetirement.model_validate_json(row.manifest_json))
        for identifier, encoded in pending if publish_local else ():
            catalog.create(identifier, encoded)
            if catalog.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES) != encoded:
                raise PublicationError("Retirement publication failed readback verification.")
            with self.database.session() as session:
                if not self.allowed():
                    raise SyncPaused("Synchronization is paused.")
                session.get(HubSyncV2RetirementRow, identifier).published = True
        for identifier in list_registrations(
            self.root / "membership", allowed=self.allowed, limit=4096
        ):
            if identifier in known:
                continue
            try:
                encoded = catalog.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES)
                value = _decode(self.codec, encoded, WriterRetirement)
                if value.retirement_id != identifier:
                    raise PublicationError("Retirement metadata identity is invalid.")
                if value.profile_id != self.identity.profile_id:
                    continue
                target = (value.target_device_id, value.target_incarnation_id)
                self.pending_targets.add(target)
                verify_checkpoint(value, self.codec, self.adapter)
                with self.database.session() as session:
                    if not self.allowed():
                        raise SyncPaused("Synchronization is paused.")
                    session.add(
                        HubSyncV2RetirementRow(
                            retirement_id=identifier,
                            profile_id=value.profile_id,
                            target_device_id=value.target_device_id,
                            target_incarnation_id=value.target_incarnation_id,
                            manifest_json=canonical_json(value).decode(),
                            encoded=encoded,
                            local=False,
                            published=True,
                        )
                    )
                self._retain(value)
                self.pending_targets.discard(target)
            except SyncPaused:
                raise
            except (ValueError, TransportError):
                self.waiting += 1


def prepare_retirement(hub, identity, codec, target_device, target_incarnation, *, allowed):
    """Freeze local evidence, protect outside the native lock, then reserve exact bytes."""
    if not allowed():
        raise SyncPaused("Synchronization is paused.")
    from personal_hub.sync.v2.runtime import selected_collections

    scopes = selected_collections(hub)
    target = WriterRegistration(
        profile_id=identity.profile_id,
        device_id=target_device,
        incarnation_id=target_incarnation,
        receives=(),
    )
    with hub.database.session() as session:
        if session.get(HubSyncV2RegistrationRow, registration_id(target)) is None:
            raise PublicationError("Choose a known writer incarnation before retiring it.")
        checkpoint = session.scalar(
            select(HubSyncV2CheckpointRow)
            .where(
                HubSyncV2CheckpointRow.profile_id == identity.profile_id,
                HubSyncV2CheckpointRow.device_id == identity.device_id,
                HubSyncV2CheckpointRow.incarnation_id == identity.incarnation_id,
                HubSyncV2CheckpointRow.published.is_(True),
            )
            .order_by(HubSyncV2CheckpointRow.created_at.desc())
            .limit(1)
        )
        if checkpoint is None:
            raise PublicationError("Save a verified recovery checkpoint before retiring a writer.")
        manifest = RecoveryManifest.model_validate_json(checkpoint.manifest_json)
        if set(manifest.collections) != set(scopes):
            raise PublicationError("Save a fresh checkpoint for the current sharing choices first.")
        root_bytes = checkpoint.manifest_bytes
        pages = []
        for reference in manifest.coverage:
            page = session.get(HubSyncV2CheckpointPageRow, reference.object_id)
            if page is None or not page.copied:
                raise PublicationError("Finish publishing the recovery checkpoint first.")
            pages.append((reference, page.content))
    covered = []
    if _decode(codec, root_bytes, RecoveryManifest) != manifest:
        raise PublicationError("The saved recovery root failed verification.")
    for reference, content in pages:
        if not allowed():
            raise SyncPaused("Synchronization is paused.")
        if (
            len(content) != reference.byte_count
            or hashlib.sha256(content).hexdigest() != reference.sha256
        ):
            raise PublicationError("The saved checkpoint coverage failed verification.")
        for cursor in _decode(codec, content, CoveragePage).cursors:
            if (cursor.device_id, cursor.incarnation_id) == (target_device, target_incarnation):
                covered.append(cursor)
    value = WriterRetirement(
        retirement_id=uuid4().hex,
        profile_id=identity.profile_id,
        requested_by_device_id=identity.device_id,
        requested_by_incarnation_id=identity.incarnation_id,
        target_device_id=target_device,
        target_incarnation_id=target_incarnation,
        replica_device_id=manifest.replica_device_id,
        replica_incarnation_id=manifest.replica_incarnation_id,
        checkpoint=ObjectReference(
            object_id=manifest.checkpoint_id,
            byte_count=len(root_bytes),
            sha256=hashlib.sha256(root_bytes).hexdigest(),
        ),
        covered=tuple(covered),
        requested_at=datetime.now(UTC),
    )
    encoded = _encode(codec, value)
    with hub.database.atomic_session(suppress_sync_capture=True) as session:
        if not allowed() or selected_collections(hub) != scopes:
            raise SyncPaused("Synchronization permissions changed.")
        own = (target_device, target_incarnation) == (identity.device_id, identity.incarnation_id)
        for stream in session.scalars(
            select(HubSyncV2StreamRow).where(
                HubSyncV2StreamRow.profile_id == identity.profile_id,
                HubSyncV2StreamRow.device_id == target_device,
                HubSyncV2StreamRow.incarnation_id == target_incarnation,
            )
        ):
            accepted = stream.published_sequence if own else stream.received_sequence
            accepted_commit = stream.published_commit_id if own else stream.received_commit_id
            covered_cursor = next(
                (cursor for cursor in covered if cursor.collection == stream.collection), None
            )
            if (
                covered_cursor
                and accepted == covered_cursor.last_sequence
                and accepted_commit != covered_cursor.commit_id
            ):
                raise PublicationError(
                    "The writer prefix diverges from this checkpoint; use explicit recovery."
                )
            if accepted > next(
                (
                    cursor.last_sequence
                    for cursor in covered
                    if cursor.collection == stream.collection
                ),
                0,
            ):
                raise PublicationError(
                    "The checkpoint does not cover this writer's latest accepted data; refresh it first."
                )
            if own and stream.local_sequence > stream.published_sequence:
                raise PublicationError(
                    "Self-retirement requires completed publication; use checkpoint rejoin to quarantine pending edits."
                )
        if own and session.scalar(select(HubSyncV2ChangeRow.id).limit(1)):
            raise PublicationError(
                "Self-retirement is waiting for local edits; use explicit checkpoint rejoin."
            )
        session.add(
            HubSyncV2RetirementRow(
                retirement_id=value.retirement_id,
                profile_id=value.profile_id,
                target_device_id=target_device,
                target_incarnation_id=target_incarnation,
                manifest_json=canonical_json(value).decode(),
                encoded=encoded,
                local=True,
                published=False,
            )
        )
    return value
