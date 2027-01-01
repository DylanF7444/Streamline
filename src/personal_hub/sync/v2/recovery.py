"""Paged, sealed recovery replicas of original validated publication objects.

The first v2 release deliberately retains the original operation archive. A
checkpoint catalogs exact original envelopes and covered prefixes rather than
inventing new observations or dropping tombstones. Bootstrap replays normal
validated commits, including transaction families. Destructive GC is not enabled.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from sqlalchemy import select

from personal_hub.storage.database import (
    HubSyncV2CheckpointItemRow,
    HubSyncV2CheckpointPageRow,
    HubSyncV2CheckpointRow,
    HubSyncV2RegistrationRow,
    HubSyncV2ReplicaObjectRow,
)
from personal_hub.sync.contracts import SyncCollection
from personal_hub.sync.v2.contracts import (
    MAX_BUNDLE_BYTES,
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    OpaqueId,
    ProfileId,
    ReceiveCursor,
    StreamIdentity,
    WireContract,
    WriterRegistration,
    canonical_json,
)
from personal_hub.sync.v2.discovery import list_registrations, read_registration, registration_id
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.publication import PublicationError
from personal_hub.sync.v2.transport import (
    AdvisoryHeadTransport,
    ObjectMissing,
    SharedFolderObjectTransport,
    SyncPaused,
    TransportError,
    validate_object_id,
)


class ObjectReference(WireContract):
    object_id: OpaqueId
    byte_count: int = Field(ge=1, le=MAX_BUNDLE_BYTES)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class CatalogEntry(ObjectReference):
    kind: Literal["registry", "objects"]
    collection: SyncCollection | None = None
    archive_checkpoint_id: OpaqueId | None = None

    @property
    def key(self):
        return self.kind + ":" + self.object_id


class CatalogRange(ObjectReference):
    first_key: str = Field(pattern=r"^(registry|objects):[a-f0-9]{32}$")
    last_key: str = Field(pattern=r"^(registry|objects):[a-f0-9]{32}$")

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.first_key > self.last_key:
            raise ValueError("recovery catalog range is invalid")
        return self


class CatalogPage(WireContract):
    format: Literal["personal-hub-sync-recovery-catalog-v2"] = (
        "personal-hub-sync-recovery-catalog-v2"
    )
    items: tuple[CatalogEntry, ...] = Field(default=(), max_length=256)
    children: tuple[CatalogRange, ...] = Field(default=(), max_length=128)

    @model_validator(mode="after")
    def distinct_ordered(self) -> Self:
        if bool(self.items) == bool(self.children):
            raise ValueError("recovery catalog must contain either entries or child ranges")
        if self.items:
            keys = [item.key for item in self.items]
            if keys != sorted(set(keys)):
                raise ValueError("recovery entries must be distinct and ordered")
        else:
            for previous, following in zip(self.children, self.children[1:], strict=False):
                if previous.last_key >= following.first_key:
                    raise ValueError("recovery child ranges overlap")
        return self


class CoveragePage(WireContract):
    format: Literal["personal-hub-sync-recovery-coverage-v2"] = (
        "personal-hub-sync-recovery-coverage-v2"
    )
    cursors: tuple[ReceiveCursor, ...] = Field(min_length=1, max_length=256)


class RecoveryManifest(WireContract):
    format: Literal["personal-hub-sync-recovery-v2"] = "personal-hub-sync-recovery-v2"
    checkpoint_id: OpaqueId
    previous_checkpoint_id: OpaqueId | None = None
    profile_id: ProfileId
    replica_device_id: OpaqueId
    replica_incarnation_id: OpaqueId
    catalog: CatalogRange
    coverage: tuple[ObjectReference, ...] = Field(default=(), max_length=8)
    registrations: tuple[OpaqueId, ...] = Field(default=(), max_length=64)
    collections: tuple[SyncCollection, ...] = Field(max_length=20)
    object_count: int = Field(ge=1, le=1_048_576)


class RecoveryAnnouncement(WireContract):
    format: Literal["personal-hub-sync-recovery-next-v2"] = "personal-hub-sync-recovery-next-v2"
    profile_id: ProfileId
    replica_device_id: OpaqueId
    replica_incarnation_id: OpaqueId
    previous_checkpoint_id: OpaqueId | None = None
    checkpoint_id: OpaqueId


def announcement_id(profile, device, incarnation, previous):
    return hashlib.sha256(
        ("/".join((profile, device, incarnation, "recovery", previous or "first"))).encode()
    ).hexdigest()[:32]


def _encode(codec, value):
    return codec.encode(
        canonical_json(value),
        plaintext_limit=MAX_COMMIT_BYTES,
        bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
    )


def create_checkpoint(
    database, identity: StreamIdentity, codec: ObjectCodec, *, collections, fresh=False
):
    from personal_hub.sync.v2.recovery_builder import freeze

    return freeze(database, identity, collections=collections, fresh=fresh)


def publish_checkpoint(
    database, checkpoint_id, root: Path, codec: ObjectCodec, *, allowed, meter=lambda value: value
):
    """Resume exact original copies; seal metadata/index only after verified copy."""
    from personal_hub.sync.v2.recovery_builder import build_step

    with database.session() as session:
        checkpoint = session.get(HubSyncV2CheckpointRow, checkpoint_id)
        if checkpoint is None:
            raise PublicationError("The recovery checkpoint is not in this device's durable queue.")
        if checkpoint.published:
            return False

    def adapter(name, archive=None):
        return meter(
            SharedFolderObjectTransport(
                root / "recovery" / (archive or checkpoint_id) / name, allowed=allowed, anchor=root
            )
        )

    while True:
        with database.session() as session:
            item = session.scalar(
                select(HubSyncV2CheckpointItemRow)
                .where(
                    HubSyncV2CheckpointItemRow.checkpoint_id == checkpoint_id,
                    HubSyncV2CheckpointItemRow.copied.is_(False),
                )
                .order_by(HubSyncV2CheckpointItemRow.cache_id)
                .limit(1)
            )
            if item is None:
                break
            cached = session.get(HubSyncV2ReplicaObjectRow, item.cache_id)
            identifier, content, kind, cache_id = (
                cached.object_id,
                cached.content,
                cached.kind,
                cached.id,
            )
            archive = item.archive_checkpoint_id
            if not cached.verified or hashlib.sha256(content).hexdigest() != cached.sha256:
                raise PublicationError("A recovery original failed content verification.")
        reusable = False
        if archive:
            shared = adapter("archive-" + kind, archive)
            try:
                reusable = shared.read(identifier, limit=MAX_BUNDLE_BYTES) == content
            except SyncPaused:
                raise
            except TransportError:
                pass
            if not reusable:
                # New, missing and partly written files go in the shared archive, so
                # a checkpoint does not add another set of bucket folders.
                try:
                    shared.create(identifier, content)
                    reusable = shared.read(identifier, limit=MAX_BUNDLE_BYTES) == content
                except SyncPaused:
                    raise
                except TransportError:
                    pass
        if not reusable:
            # Damaged older files get a fresh immutable copy. The old checkpoint
            # and any divergent bytes are retained, never overwritten.
            archive = None
            target = adapter("archive-" + kind)
            target.create(identifier, content)
            if target.read(identifier, limit=MAX_BUNDLE_BYTES) != content:
                raise PublicationError("A recovery original failed readback verification.")
        with database.session() as session:
            if not allowed():
                raise SyncPaused("Synchronization is paused.")
            item = session.get(HubSyncV2CheckpointItemRow, (checkpoint_id, cache_id))
            item.archive_checkpoint_id, item.copied = archive, True
    # Archive references are fixed and verified before protecting catalog pages.
    while build_step(database, checkpoint_id, codec):
        if not allowed():
            raise SyncPaused("Synchronization is paused.")
    with database.session() as session:
        checkpoint = session.get(HubSyncV2CheckpointRow, checkpoint_id)
        encoded, announcement, announcement_bytes = (
            checkpoint.manifest_bytes,
            checkpoint.announcement_id,
            checkpoint.announcement_bytes,
        )
    catalog = adapter("catalog")
    while True:
        with database.session() as session:
            page = session.scalar(
                select(HubSyncV2CheckpointPageRow)
                .where(
                    HubSyncV2CheckpointPageRow.checkpoint_id == checkpoint_id,
                    HubSyncV2CheckpointPageRow.copied.is_(False),
                )
                .limit(1)
            )
            if page is None:
                break
            identifier, content = page.object_id, page.content
        catalog.create(identifier, content)
        if catalog.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES) != content:
            raise PublicationError("A recovery catalog page failed readback verification.")
        with database.session() as session:
            session.get(HubSyncV2CheckpointPageRow, identifier).copied = True
    catalog.create(checkpoint_id, encoded)
    with database.session() as session:
        checkpoint = session.get(HubSyncV2CheckpointRow, checkpoint_id)
        registration = WriterRegistration(
            profile_id=checkpoint.profile_id,
            device_id=checkpoint.device_id,
            incarnation_id=checkpoint.incarnation_id,
            receives=(),
        )
        stored = session.get(HubSyncV2RegistrationRow, registration_id(registration))
        if stored is None:
            raise PublicationError("Publish this writer registration before sealing recovery.")
        registration_bytes = stored.encoded
    registry = meter(
        SharedFolderObjectTransport(root / "recovery-registry", allowed=allowed, anchor=root)
    )
    registry.create(registration_id(registration), registration_bytes)
    indexes = meter(
        SharedFolderObjectTransport(root / "recovery-index", allowed=allowed, anchor=root)
    )
    indexes.create(announcement, announcement_bytes)
    if indexes.read(announcement, limit=MAX_COMMIT_BUNDLE_BYTES) != announcement_bytes:
        raise PublicationError("A recovery announcement failed readback verification.")
    heads = meter(AdvisoryHeadTransport(root / "recovery-heads", allowed=allowed, anchor=root))
    heads.create(registration_id(registration), announcement_bytes)
    with database.session() as session:
        if not allowed():
            raise SyncPaused("Synchronization is paused.")
        session.get(HubSyncV2CheckpointRow, checkpoint_id).published = True
    return True


class RecoveryReader:
    """Optional fallback for missing originals; corrupt active objects never downgrade."""

    def __init__(self, root, profile_id, codec, *, allowed, meter=lambda value: value, tips=None):
        self.root, self.profile_id, self.codec = Path(root), profile_id, codec
        self.allowed, self.meter = allowed, meter
        self._manifests = None
        self.tips = tips
        self._coverage = {}
        self._pages = {}
        self._previous_manifests = {}
        self.waiting = 0

    def adapter(self, path):
        return self.meter(
            SharedFolderObjectTransport(self.root / path, allowed=self.allowed, anchor=self.root)
        )

    def decode(self, encoded, model):
        return model.model_validate_json(
            self.codec.decode(
                encoded, plaintext_limit=MAX_COMMIT_BYTES, bundle_limit=MAX_COMMIT_BUNDLE_BYTES
            )
        )

    def manifests(self):
        if self._manifests is not None:
            return self._manifests
        result = []
        registry = self.adapter("recovery-registry")
        for identifier in list_registrations(self.root / "recovery-registry", allowed=self.allowed):
            try:
                self._read_peer_manifests(identifier, registry, result)
            except SyncPaused:
                raise
            except (ValueError, TransportError):
                self.waiting += 1
        self._manifests = tuple(reversed(result))
        return self._manifests

    def _read_peer_manifests(self, identifier, registry, result):
        peer = read_registration(identifier, registry, self.codec, profile_id=self.profile_id)
        previous = None
        key = "sync.v2.recovery.tip." + identifier
        saved = self.tips.get(key) if self.tips else None
        if isinstance(saved, dict):
            try:
                known = RecoveryManifest.model_validate_json(json.dumps(saved))
                if (
                    known.profile_id,
                    known.replica_device_id,
                    known.replica_incarnation_id,
                ) == (self.profile_id, peer.device_id, peer.incarnation_id):
                    result.append(known)
                    previous = known.checkpoint_id
            except ValueError:
                pass
        # A fresh reader can find the latest sealed root in bounded work.
        # Partial/stale/conflict hints never replace verified original replay.
        if previous is None:
            try:
                hint = self.decode(
                    self.adapter("recovery-heads").read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES),
                    RecoveryAnnouncement,
                )
                if (hint.profile_id, hint.replica_device_id, hint.replica_incarnation_id) != (
                    self.profile_id,
                    peer.device_id,
                    peer.incarnation_id,
                ):
                    raise PublicationError("The recovery discovery hint has a different identity.")
                catalog = self.adapter(Path("recovery") / hint.checkpoint_id / "catalog")
                known = self.decode(
                    catalog.read(hint.checkpoint_id, limit=MAX_COMMIT_BUNDLE_BYTES),
                    RecoveryManifest,
                )
                if (
                    known.profile_id,
                    known.checkpoint_id,
                    known.replica_device_id,
                    known.replica_incarnation_id,
                    known.previous_checkpoint_id,
                ) != (
                    self.profile_id,
                    hint.checkpoint_id,
                    peer.device_id,
                    peer.incarnation_id,
                    hint.previous_checkpoint_id,
                ):
                    raise PublicationError("The hinted recovery root has a different identity.")
                result.append(known)
                previous = known.checkpoint_id
                if self.tips:
                    self.tips.set(key, known.model_dump(mode="json"))
            except SyncPaused:
                raise
            except (ValueError, TransportError):
                pass
        for _ in range(64):
            try:
                encoded = self.adapter("recovery-index").read(
                    announcement_id(self.profile_id, peer.device_id, peer.incarnation_id, previous),
                    limit=MAX_COMMIT_BUNDLE_BYTES,
                )
            except ObjectMissing:
                break
            announcement = self.decode(encoded, RecoveryAnnouncement)
            if (
                announcement.profile_id,
                announcement.replica_device_id,
                announcement.replica_incarnation_id,
                announcement.previous_checkpoint_id,
            ) != (self.profile_id, peer.device_id, peer.incarnation_id, previous):
                raise PublicationError("Recovery announcement identity is invalid.")
            catalog = self.adapter(Path("recovery") / announcement.checkpoint_id / "catalog")
            manifest = self.decode(
                catalog.read(announcement.checkpoint_id, limit=MAX_COMMIT_BUNDLE_BYTES),
                RecoveryManifest,
            )
            if (
                manifest.profile_id,
                manifest.checkpoint_id,
                manifest.replica_device_id,
                manifest.replica_incarnation_id,
            ) != (
                self.profile_id,
                announcement.checkpoint_id,
                peer.device_id,
                peer.incarnation_id,
            ):
                raise PublicationError("Recovery manifest identity is invalid.")
            result.append(manifest)
            if self.tips:
                self.tips.set(key, manifest.model_dump(mode="json"))
            previous = announcement.checkpoint_id

    def covered_sequence(self, identity):
        key = tuple(identity.model_dump().values())
        if key in self._coverage:
            return self._coverage[key]
        after = 0
        for tip in self.manifests():
            try:
                manifest = tip
                for _ in range(64):
                    if identity.collection in manifest.collections:
                        after = max(after, self._covered_in(manifest, identity))
                        break
                    manifest = self._previous(manifest)
                    if manifest is None:
                        break
            except SyncPaused:
                raise
            except (ValueError, TransportError):
                self.waiting += 1
        self._coverage[key] = after
        return after

    def _covered_in(self, manifest, identity):
        after = 0
        for reference in manifest.coverage:
            catalog = self.adapter(Path("recovery") / manifest.checkpoint_id / "catalog")
            content = catalog.read(reference.object_id, limit=MAX_COMMIT_BUNDLE_BYTES)
            if (
                len(content) != reference.byte_count
                or hashlib.sha256(content).hexdigest() != reference.sha256
            ):
                raise PublicationError("Recovery coverage reference is invalid.")
            page = self.decode(content, CoveragePage)
            for cursor in page.cursors:
                stream = StreamIdentity.model_validate(
                    cursor.model_dump(include=set(StreamIdentity.model_fields))
                )
                if stream.profile_id != self.profile_id:
                    raise PublicationError("Recovery coverage belongs to another profile.")
                if stream == identity:
                    after = max(after, cursor.last_sequence)
        return after

    def _previous(self, manifest):
        identifier = manifest.previous_checkpoint_id
        if identifier is None:
            return None
        if identifier not in self._previous_manifests:
            catalog = self.adapter(Path("recovery") / identifier / "catalog")
            previous = self.decode(
                catalog.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES), RecoveryManifest
            )
            if (
                previous.profile_id,
                previous.checkpoint_id,
                previous.replica_device_id,
                previous.replica_incarnation_id,
            ) != (
                manifest.profile_id,
                identifier,
                manifest.replica_device_id,
                manifest.replica_incarnation_id,
            ):
                raise PublicationError("Recovery predecessor identity is invalid.")
            self._previous_manifests[identifier] = previous
        return self._previous_manifests[identifier]

    def _page(self, manifest, reference):
        key = (manifest.checkpoint_id, reference.object_id, reference.sha256)
        if key in self._pages:
            return self._pages[key]
        catalog = self.adapter(Path("recovery") / manifest.checkpoint_id / "catalog")
        content = catalog.read(reference.object_id, limit=MAX_COMMIT_BUNDLE_BYTES)
        if (
            len(content) != reference.byte_count
            or hashlib.sha256(content).hexdigest() != reference.sha256
        ):
            raise PublicationError("Recovery catalog reference is invalid.")
        page = self.decode(content, CatalogPage)
        if len(self._pages) < 128:
            self._pages[key] = page
        return page

    def read(self, kind, identifier, *, limit):
        if kind not in {"registry", "objects"}:
            raise PublicationError("Unsupported recovery object kind.")
        validate_object_id(identifier)
        key = kind + ":" + identifier
        candidates, seen = list(self.manifests()), set()
        while candidates and len(seen) < 128:
            manifest = candidates.pop(0)
            if manifest.checkpoint_id in seen:
                continue
            seen.add(manifest.checkpoint_id)
            try:
                reference = manifest.catalog
                for _ in range(4):
                    if not reference.first_key <= key <= reference.last_key:
                        break
                    page = self._page(manifest, reference)
                    if page.items:
                        item = next((item for item in page.items if item.key == key), None)
                        if item:
                            content = self.adapter(
                                Path("recovery")
                                / (item.archive_checkpoint_id or manifest.checkpoint_id)
                                / ("archive-" + kind)
                            ).read(identifier, limit=limit)
                            if (
                                len(content) != item.byte_count
                                or hashlib.sha256(content).hexdigest() != item.sha256
                            ):
                                raise PublicationError("Recovery original reference is invalid.")
                            return content
                        break
                    child = next(
                        (
                            child
                            for child in page.children
                            if child.first_key <= key <= child.last_key
                        ),
                        None,
                    )
                    if child is None:
                        break
                    reference = child
                previous = self._previous(manifest)
                if previous:
                    candidates.append(previous)
            except SyncPaused:
                raise
            except (ValueError, TransportError):
                self.waiting += 1
        raise ObjectMissing("A sync original is waiting for its publisher or recovery replica.")


class PinnedRecoveryReader(RecoveryReader):
    """One freshly verified sealed boundary, with no live or predecessor fallback."""

    def pin(self, manifest):
        if manifest.profile_id != self.profile_id:
            raise PublicationError("Choose a checkpoint for this sync profile.")
        encoded = self.adapter(Path("recovery") / manifest.checkpoint_id / "catalog").read(
            manifest.checkpoint_id, limit=MAX_COMMIT_BUNDLE_BYTES
        )
        if self.decode(encoded, RecoveryManifest) != manifest:
            raise PublicationError("The selected checkpoint root changed or failed verification.")
        self._manifests = (manifest,)
        cursors = {}
        for reference in manifest.coverage:
            content = self.adapter(Path("recovery") / manifest.checkpoint_id / "catalog").read(
                reference.object_id, limit=MAX_COMMIT_BUNDLE_BYTES
            )
            if (
                len(content) != reference.byte_count
                or hashlib.sha256(content).hexdigest() != reference.sha256
            ):
                raise PublicationError("The selected checkpoint coverage failed verification.")
            for cursor in self.decode(content, CoveragePage).cursors:
                identity = StreamIdentity.model_validate(
                    cursor.model_dump(include=set(StreamIdentity.model_fields))
                )
                key = tuple(identity.model_dump().values())
                if (
                    cursor.profile_id != self.profile_id
                    or cursor.collection not in manifest.collections
                    or key in cursors
                ):
                    raise PublicationError("The selected checkpoint has ambiguous coverage.")
                cursors[key] = cursor
        if len(cursors) > 2048:
            raise PublicationError("The selected checkpoint exceeds its stream budget.")
        self._coverage = {key: cursor.last_sequence for key, cursor in cursors.items()}
        return tuple(cursors.values())

    def _previous(self, manifest):
        return None


class CheckpointObjects:
    def __init__(self, reader, kind):
        self.reader, self.kind = reader, kind

    def read(self, identifier, *, limit):
        return self.reader.read(self.kind, identifier, limit=limit)


class WithRecovery:
    def __init__(self, primary, reader, kind):
        self.primary, self.reader, self.kind = primary, reader, kind

    def read(self, identifier, *, limit):
        try:
            return self.primary.read(identifier, limit=limit)
        except ObjectMissing:
            return self.reader.read(self.kind, identifier, limit=limit)

    def create(self, identifier, content):
        return self.primary.create(identifier, content)
