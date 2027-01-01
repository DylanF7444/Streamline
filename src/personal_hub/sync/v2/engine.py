"""Resumable shared-folder composition: publish, stage, atomically apply and acknowledge."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import defer

from personal_hub.storage.database import (
    HubSyncV2AckRow,
    HubSyncV2BackfillRow,
    HubSyncV2ChangeRow,
    HubSyncV2FamilyRow,
    HubSyncV2InboxRow,
    HubSyncV2OutboxRow,
    HubSyncV2PeerProgressRow,
    HubSyncV2RegistrationRow,
    HubSyncV2ReplicaObjectRow,
    HubSyncV2StreamRow,
)
from personal_hub.sync.v2.backfill import BootstrapError, backfill_one, start_backfill
from personal_hub.sync.v2.capture import configure_capture
from personal_hub.sync.v2.contracts import (
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    MAX_FAMILY_BYTES,
    MAX_FAMILY_OPERATIONS,
    REGISTERED_COLLECTIONS,
    AppliedAcknowledgement,
    AtomicFamily,
    Operation,
    ReceiveCursor,
    StreamIdentity,
    WriterRegistration,
    canonical_json,
)
from personal_hub.sync.v2.discovery import (
    list_registrations,
    publish_registration,
    read_next,
    read_registration,
    registration_id,
)
from personal_hub.sync.v2.drain import drain_one
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.journal import SyncJournal, stream_key
from personal_hub.sync.v2.membership import Membership
from personal_hub.sync.v2.native import NativeApply
from personal_hub.sync.v2.publication import LoadedPublication, PublicationError, load
from personal_hub.sync.v2.recovery import RecoveryReader, WithRecovery
from personal_hub.sync.v2.replica import RecordingReads, retain
from personal_hub.sync.v2.transport import (
    LocalObjectTransport,
    SharedFolderObjectTransport,
    SyncPaused,
    TransportError,
)
from personal_hub.sync.v2.uploads import PhoneUploads, WithUploads


class SliceComplete(RuntimeError):
    """Persisted work will resume in the next bounded run."""


@dataclass
class SliceResult:
    published: int = 0
    applied: int = 0
    prepared: int = 0
    transferred_bytes: int = 0
    pending: bool = False
    peers: int = 0
    confirmed_peer_sequences: int = 0
    waiting: list[str] = field(default_factory=list)
    retired: bool = False
    phone_uploads: dict | None = None


class _Budget:
    def __init__(self, allowed, *, byte_limit, seconds, clock):
        self.allowed, self.limit, self.clock = allowed, byte_limit, clock
        self.deadline = clock() + seconds
        self.used = 0

    def check(self, reserve=0):
        if not self.allowed():
            raise SyncPaused("Synchronization is paused.")
        if self.clock() >= self.deadline or self.used + reserve > self.limit:
            raise SliceComplete()


class _Metered:
    def __init__(self, adapter, budget):
        self.adapter, self.budget = adapter, budget
        self.instrumented = isinstance(adapter, LocalObjectTransport)
        if self.instrumented:
            adapter.before_io = budget.check
            adapter.after_io = self._count

    def _count(self, count):
        self.budget.used += count
        self.budget.check()

    def read(self, identifier, *, limit):
        self.budget.check(limit)
        value = self.adapter.read(identifier, limit=limit)
        if not self.instrumented:
            self.budget.used += len(value)
        self.budget.check()
        return value

    def create(self, identifier, value):
        self.budget.check(len(value))
        self.adapter.create(identifier, value)
        if not self.instrumented:
            self.budget.used += len(value)
        self.budget.check()


def acknowledgement_id(ack):
    return hashlib.sha256(canonical_json(ack)).hexdigest()[:32]


class IncrementalSyncEngine:
    def __init__(
        self,
        controller,
        root: Path,
        identity: StreamIdentity,
        codec: ObjectCodec,
        *,
        collections: frozenset[str],
        allowed,
        clock=time.monotonic,
        uploads: Path | None = None,
    ):
        self._uploads_root = Path(uploads) if uploads is not None else None
        self.hub, self.database, self.identity = controller, controller.database, identity
        from personal_hub.devices import removed_peers

        self.excluded_devices = removed_peers(controller.settings_repository)
        self.root, self.codec, self.collections = Path(root), codec, collections
        self._scope_revision, self._scope_permitted = None, False
        from personal_hub.sync.history import HISTORY_COLLECTIONS

        def scoped_allowed():
            if not allowed():
                return False
            # Scope changes invalidate synchronously at native commit. Between
            # them, each 64 KiB I/O check must not re-query every setting.
            if self.database.settings_revision != self._scope_revision:
                with self.database.operation_lock:
                    self._scope_permitted = (
                        removed_peers(controller.settings_repository) == self.excluded_devices
                        and (self.collections & HISTORY_COLLECTIONS).issubset(
                            controller.history_sync.selected()
                        )
                        and (
                            "reflections" not in self.collections
                            or controller.settings_repository.get("logging.sync_reflections", False)
                            is True
                        )
                    )
                    self._scope_revision = self.database.settings_revision
            return self._scope_permitted

        self.allowed, self.clock = scoped_allowed, clock
        self.journal = SyncJournal(self.database)
        self.native = NativeApply(controller)
        self.membership = None
        self._rejoining = False
        self._held = frozenset()
        self._checkpoint_limits = {}

    def _identity(self, collection):
        return self.identity.model_copy(update={"collection": collection})

    def _ordered_collections(self):
        priority = {
            "metric_definitions": 0,
            "metric_sources": 1,
            "places": 2,
            "task_lists": 3,
            "calendar_imports": 4,
        }
        return sorted(
            self.collections, key=lambda collection: (priority.get(collection, 5), collection)
        )

    def _registration(self):
        return WriterRegistration(
            **self.identity.model_dump(exclude={"collection"}),
            receives=REGISTERED_COLLECTIONS,
        )

    def _register(self, registry):
        registration = self._registration()
        identifier = registration_id(registration)
        with self.database.session() as session:
            stored = session.get(HubSyncV2RegistrationRow, identifier)
            if stored is None:
                encoded = self.codec.encode(
                    canonical_json(registration),
                    plaintext_limit=MAX_COMMIT_BYTES,
                    bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
                )
                stored = HubSyncV2RegistrationRow(
                    registration_id=identifier,
                    manifest_json=canonical_json(registration).decode(),
                    encoded=encoded,
                )
                session.add(stored)
            encoded = stored.encoded
        publish_registration(registration, registry, self.codec, encoded=encoded)
        with self.database.session() as session:
            retain(
                session,
                {identifier: encoded},
                kind="registry",
                profile_id=self.identity.profile_id,
                verified=True,
            )

    def _stage_cursor(self, identity):
        with self.database.session() as session:
            row = session.scalar(
                select(HubSyncV2InboxRow)
                .where(HubSyncV2InboxRow.stream_key == stream_key(identity))
                .order_by(HubSyncV2InboxRow.last_sequence.desc())
                .limit(1)
            )
            if row:
                return ReceiveCursor.model_validate_json(row.cursor_json)
        return self.journal.cursor(identity)

    def stage_next(self, identity, transport):
        from personal_hub.sync.history import HISTORY_COLLECTIONS

        if not self._rejoining and identity.collection in HISTORY_COLLECTIONS:
            with self.database.session() as session:
                bootstrap = session.get(HubSyncV2BackfillRow, identity.collection)
                if bootstrap is not None and not bootstrap.completed:
                    # A typed delete has an opaque portable identity. Establish
                    # native identity mappings before claiming it was applied.
                    # Do not fill global staging while this local baseline waits.
                    return False
        cursor = self._stage_cursor(identity)
        fence = self.membership.limit(identity) if self.membership else None
        if self._rejoining:
            boundary = self._checkpoint_limits.get(stream_key(identity))
            if boundary is None:
                return False
            fence = (
                min(fence, boundary.last_sequence) if fence is not None else boundary.last_sequence
            )
        if fence is not None and cursor.last_sequence >= fence:
            return False
        primary = RecordingReads(
            transport.primary if isinstance(transport, WithRecovery) else transport
        )
        announcement = read_next(cursor, primary, self.codec)
        recorded = RecordingReads(transport)
        recorded.objects.update(primary.objects)
        if (
            announcement is None
            and isinstance(transport, WithRecovery)
            and transport.reader.covered_sequence(identity) > cursor.last_sequence
        ):
            announcement = read_next(cursor, recorded, self.codec)
        if announcement is None:
            return False
        if fence is not None and announcement.last_sequence > fence:
            raise PublicationError(
                "Updates beyond the retired writer's verified prefix are quarantined."
            )
        transport = recorded
        loaded = load(announcement.commit_id, transport, self.codec, cursor)
        if loaded.next_cursor.last_sequence != announcement.last_sequence:
            raise PublicationError("Publication index does not match its referenced commit.")
        if (
            self._rejoining
            and loaded.next_cursor.last_sequence == boundary.last_sequence
            and loaded.next_cursor.commit_id != boundary.commit_id
        ):
            raise PublicationError("The checkpoint prefix has a divergent final commit.")
        families = {op.family_id for op in loaded.operations}
        if len(families) != 1:
            raise PublicationError("A publication mixes native transaction families.")
        family_id = next(iter(families))
        encoded_family = None
        if family_id:
            encoded_family = transport.read(family_id, limit=MAX_COMMIT_BUNDLE_BYTES)
            family = AtomicFamily.model_validate_json(
                self.codec.decode(
                    encoded_family,
                    plaintext_limit=MAX_COMMIT_BYTES,
                    bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
                )
            )
            if family.family_id != family_id:
                raise PublicationError("Native transaction family identity is invalid.")
            member = next(
                (
                    member
                    for member in family.members
                    if StreamIdentity.model_validate(
                        member.model_dump(include=set(StreamIdentity.model_fields))
                    )
                    == identity
                ),
                None,
            )
            if member is None or any(
                not member.first_sequence <= op.sequence <= member.last_sequence
                for op in loaded.operations
            ):
                raise PublicationError("A publication is outside its declared native family.")
        encoded_operations = json.dumps(
            [op.model_dump(mode="json") for op in loaded.operations],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        with self.database.session() as session:
            # Cap private download staging independently of total native history.
            used = session.scalar(select(func.coalesce(func.sum(HubSyncV2InboxRow.byte_count), 0)))
            if used + len(encoded_operations.encode()) > 128 * 1024 * 1024:
                raise PublicationError("Sync staging is full; repair the waiting dependency first.")
            if self._stage_cursor(identity) != cursor:
                raise PublicationError("Another worker changed the download cursor.")
            if encoded_family:
                existing = session.get(HubSyncV2FamilyRow, family_id)
                manifest = canonical_json(family).decode()
                if existing and (
                    existing.manifest_json != manifest or existing.encoded != encoded_family
                ):
                    raise PublicationError("A native transaction family has divergent content.")
                if existing is None:
                    session.add(
                        HubSyncV2FamilyRow(
                            family_id=family_id, manifest_json=manifest, encoded=encoded_family
                        )
                    )
            session.add(
                HubSyncV2InboxRow(
                    commit_id=loaded.next_cursor.commit_id,
                    stream_key=stream_key(identity),
                    previous_sequence=cursor.last_sequence,
                    last_sequence=loaded.next_cursor.last_sequence,
                    cursor_json=canonical_json(loaded.next_cursor).decode(),
                    operations_json=encoded_operations,
                    byte_count=len(encoded_operations.encode()),
                    family_id=family_id,
                )
            )
            retain(
                session,
                transport.objects,
                kind="objects",
                profile_id=identity.profile_id,
                collection=identity.collection,
                commit_id=loaded.next_cursor.commit_id,
            )
        return True

    @staticmethod
    def _loaded(row):
        return LoadedPublication(
            tuple(
                Operation.model_validate_json(json.dumps(op))
                for op in json.loads(row.operations_json)
            ),
            ReceiveCursor.model_validate_json(row.cursor_json),
        )

    def apply_staged(self):
        self._budget.check()
        applied = 0
        drained = False
        with (
            self.hub.metrics_repository.lock,
            self.database.atomic_session(suppress_sync_capture=True) as session,
        ):
            # Capture edits committed while transport was downloading before an
            # incoming provisional view can replace their visible native values.
            excluded = set()
            for _ in range(0 if self._rejoining else 64):
                self._budget.check()
                try:
                    with session.begin_nested():
                        count = drain_one(
                            self.journal,
                            apply=self.native.apply,
                            session=session,
                            excluded_transactions=frozenset(excluded),
                        )
                except ValueError:
                    held = select(HubSyncV2BackfillRow.collection).where(
                        HubSyncV2BackfillRow.completed.is_(False)
                    )
                    held_transactions = select(HubSyncV2ChangeRow.transaction_id).where(
                        HubSyncV2ChangeRow.collection.in_(held)
                    )
                    failed = session.scalar(
                        select(HubSyncV2ChangeRow.transaction_id)
                        .where(
                            HubSyncV2ChangeRow.transaction_id.not_in(held_transactions),
                            HubSyncV2ChangeRow.transaction_id.not_in(excluded),
                        )
                        .order_by(HubSyncV2ChangeRow.id)
                        .limit(1)
                    )
                    if failed is None:
                        break
                    excluded.add(failed)
                    self._waiting_native = True
                    continue
                if not count:
                    break
                drained = True
            earliest = (
                select(
                    HubSyncV2InboxRow.stream_key.label("stream"),
                    func.min(HubSyncV2InboxRow.previous_sequence).label("previous"),
                )
                .group_by(HubSyncV2InboxRow.stream_key)
                .subquery()
            )
            rows = list(
                session.scalars(
                    select(HubSyncV2InboxRow)
                    .join(
                        earliest,
                        (HubSyncV2InboxRow.stream_key == earliest.c.stream)
                        & (HubSyncV2InboxRow.previous_sequence == earliest.c.previous),
                    )
                    .options(defer(HubSyncV2InboxRow.operations_json))
                    .limit(2048)
                )
            )
            priority = {
                "metric_definitions": 0,
                "metric_sources": 1,
                "places": 2,
                "calendar_imports": 3,
                "task_lists": 4,
            }
            rows.sort(
                key=lambda row: (priority.get(row.stream_key.rsplit("/", 1)[-1], 5), row.stream_key)
            )
            for first in rows:
                next_cursor = ReceiveCursor.model_validate_json(first.cursor_json)
                identity = StreamIdentity.model_validate(
                    next_cursor.model_dump(include=set(StreamIdentity.model_fields))
                )
                if identity.collection not in self.collections:
                    continue
                if identity.device_id in self.excluded_devices:
                    continue
                fence = self.membership.limit(identity) if self.membership else None
                if fence is not None and first.last_sequence > fence:
                    self._waiting_apply = True
                    continue
                cursor = self.journal.cursor(identity)
                if first.previous_sequence != cursor.last_sequence:
                    continue
                unit = [first]
                if first.family_id:
                    family = AtomicFamily.model_validate_json(
                        session.get(HubSyncV2FamilyRow, first.family_id).manifest_json
                    )
                    unit = []
                    complete = True
                    for member in family.members:
                        if member.collection not in self.collections:
                            complete = False
                            self._waiting_apply = True
                            break
                        fence = self.membership.limit(member) if self.membership else None
                        if fence is not None and member.last_sequence > fence:
                            complete = False
                            self._waiting_apply = True
                            break
                        member_identity = StreamIdentity.model_validate(
                            member.model_dump(include=set(StreamIdentity.model_fields))
                        )
                        position = self.journal.cursor(member_identity)
                        if position.last_sequence >= member.last_sequence:
                            continue
                        if position.last_sequence != member.first_sequence - 1:
                            complete = False
                            break
                        candidates = list(
                            session.scalars(
                                select(HubSyncV2InboxRow)
                                .where(
                                    HubSyncV2InboxRow.family_id == first.family_id,
                                    HubSyncV2InboxRow.stream_key == stream_key(member_identity),
                                )
                                .options(defer(HubSyncV2InboxRow.operations_json))
                                .order_by(HubSyncV2InboxRow.previous_sequence)
                                .limit(4097)
                            )
                        )
                        after = position.last_sequence
                        for candidate in candidates:
                            if candidate.previous_sequence != after:
                                break
                            unit.append(candidate)
                            after = candidate.last_sequence
                        if after != member.last_sequence:
                            complete = False
                            break
                    if not complete:
                        self._waiting_apply = True
                        continue
                if (
                    sum(row.byte_count for row in unit) > MAX_FAMILY_BYTES
                    or sum(row.last_sequence - row.previous_sequence for row in unit)
                    > MAX_FAMILY_OPERATIONS
                ):
                    self._waiting_apply = True
                    continue
                try:
                    with session.begin_nested():
                        operations = []
                        for row in unit:
                            publication = self._loaded(row)
                            self.journal.apply_in_session(session, publication, lambda *_: None)
                            operations.extend(publication.operations)
                            ack = AppliedAcknowledgement(
                                receiver_device_id=self.identity.device_id,
                                receiver_incarnation_id=self.identity.incarnation_id,
                                cursor=publication.next_cursor,
                            )
                            identifier = acknowledgement_id(ack)
                            if (
                                not self._rejoining
                                and session.get(HubSyncV2AckRow, identifier) is None
                            ):
                                session.add(
                                    HubSyncV2AckRow(
                                        acknowledgement_id=identifier,
                                        manifest_json=canonical_json(ack).decode(),
                                    )
                                )
                            session.delete(row)
                            for cached in session.scalars(
                                select(HubSyncV2ReplicaObjectRow).where(
                                    (HubSyncV2ReplicaObjectRow.commit_id == row.commit_id)
                                    | (HubSyncV2ReplicaObjectRow.object_id == row.family_id)
                                )
                            ):
                                cached.verified = True
                        if operations:
                            self.native.apply(session, tuple(operations))
                            self._budget.check()
                    applied = len(operations)
                    break
                except ValueError:
                    self._waiting_apply = True
                    continue
        if applied or drained:
            self.native.after_commit()
        return applied

    def _upload_range_wanted(self, key, first, last):
        """Whether a stored phone range continues a stream this device still receives."""
        identity, position = self._upload_position(key)
        return identity is not None and first <= position < last

    def _upload_gap(self, key, first):
        identity, position = self._upload_position(key)
        return identity is not None and position < first

    def _upload_position(self, key):
        try:
            profile, device, incarnation, collection = key.rsplit("/", 3)
            identity = StreamIdentity(
                profile_id=profile,
                device_id=device,
                incarnation_id=incarnation,
                collection=collection,
            )
        except ValueError:
            return None, 0
        position = self._stage_cursor(identity).last_sequence
        fence = self.membership.limit(identity) if self.membership else None
        if (
            collection not in self.collections
            or device in self.excluded_devices
            or profile != self.identity.profile_id
            or (fence is not None and position >= fence)
        ):
            return None, 0
        return identity, position

    def _finish_uploads(self, uploads, result):
        if not self._download_pending and not uploads.truncated:
            with self.database.session() as session:
                uploads.finish(session, lambda value: self._stage_cursor(value).last_sequence)
            uploads.save()
            if uploads.skipped_file_wanted(self._upload_range_wanted):
                result.pending = True
        elif uploads.truncated:
            result.pending = True
        result.phone_uploads = uploads.summary(self._upload_gap)

    def _publish_acknowledgement(self, transport):
        with self.database.session() as session:
            row = session.scalar(
                select(HubSyncV2AckRow).where(HubSyncV2AckRow.published.is_(False)).limit(1)
            )
            if row is None:
                return False
            if row.encoded is None:
                row.encoded = self.codec.encode(
                    row.manifest_json.encode(),
                    plaintext_limit=MAX_COMMIT_BYTES,
                    bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
                )
            identifier, encoded = row.acknowledgement_id, row.encoded
        transport.create(identifier, encoded)
        if transport.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES) != encoded:
            raise PublicationError("An applied acknowledgement failed readback verification.")
        with self.database.session() as session:
            self._budget.check()
            session.get(HubSyncV2AckRow, identifier).published = True
        return True

    def _check_peer_application(self, peer, transport):
        for collection in sorted(self.collections.intersection(peer.receives)):
            identity = self._identity(collection)
            key = (peer.device_id, peer.incarnation_id, stream_key(identity))
            for _ in range(8):
                with self.database.session() as session:
                    known = session.get(HubSyncV2PeerProgressRow, key)
                    after = known.last_sequence if known else 0
                    publication = session.scalar(
                        select(HubSyncV2OutboxRow)
                        .where(
                            HubSyncV2OutboxRow.stream_key == stream_key(identity),
                            HubSyncV2OutboxRow.published.is_(True),
                            HubSyncV2OutboxRow.last_sequence > after,
                        )
                        .order_by(HubSyncV2OutboxRow.previous_sequence)
                        .limit(1)
                    )
                    if publication is None:
                        break
                    expected = AppliedAcknowledgement(
                        receiver_device_id=peer.device_id,
                        receiver_incarnation_id=peer.incarnation_id,
                        cursor=ReceiveCursor(
                            **identity.model_dump(),
                            last_sequence=publication.last_sequence,
                            commit_id=publication.commit_id,
                        ),
                    )
                from personal_hub.sync.v2.transport import ObjectMissing

                try:
                    encoded = transport.read(
                        acknowledgement_id(expected), limit=MAX_COMMIT_BUNDLE_BYTES
                    )
                except ObjectMissing:
                    break
                actual = AppliedAcknowledgement.model_validate_json(
                    self.codec.decode(
                        encoded,
                        plaintext_limit=MAX_COMMIT_BYTES,
                        bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
                    )
                )
                if actual != expected:
                    raise PublicationError("Peer application acknowledgement identity is invalid.")
                with self.database.session() as session:
                    self._budget.check()
                    progress = session.get(HubSyncV2PeerProgressRow, key)
                    if progress is None:
                        progress = HubSyncV2PeerProgressRow(
                            peer_device_id=peer.device_id,
                            peer_incarnation_id=peer.incarnation_id,
                            stream_key=key[2],
                        )
                        session.add(progress)
                    progress.last_sequence = max(
                        progress.last_sequence or 0, expected.cursor.last_sequence
                    )
                    progress.commit_id = expected.cursor.commit_id

    def _publish_stream(self, identity, objects, result):
        collection = identity.collection
        for _ in range(2):
            self._budget.check()
            prepared = self.journal.prepare_next(identity, self.codec)
            result.prepared += bool(prepared)
            published = self.journal.publish_next(
                identity, objects, self.codec, allowed=self.allowed
            )
            result.published += bool(published)
            if published:
                publication = self.journal.prepared(published)
                with self.database.session() as session:
                    row = session.get(HubSyncV2OutboxRow, published)
                    from personal_hub.sync.v2.discovery import next_id

                    previous = ReceiveCursor(
                        **identity.model_dump(),
                        last_sequence=row.previous_sequence,
                        commit_id=row.previous_commit_id,
                    )
                    retain(
                        session,
                        dict(publication.objects)
                        | {
                            publication.commit_id: publication.commit_bytes,
                            next_id(previous): row.index_bytes,
                        },
                        kind="objects",
                        profile_id=identity.profile_id,
                        collection=collection,
                        commit_id=published,
                        verified=True,
                    )
                    for operation in self.journal._prepared_operations(publication, self.codec):
                        if operation.family_id:
                            family = session.get(HubSyncV2FamilyRow, operation.family_id)
                            retain(
                                session,
                                {operation.family_id: family.encoded},
                                kind="objects",
                                profile_id=identity.profile_id,
                                collection=collection,
                                commit_id=published,
                                verified=True,
                            )
            if not prepared and not published:
                break

    def _publish_local(self, objects, result):
        metadata = {
            "metric_definitions",
            "metric_sources",
            "places",
            "task_lists",
            "calendar_imports",
        }
        ordered = [value for value in self._ordered_collections() if value not in self._held]
        ordinary = [collection for collection in ordered if collection not in metadata]
        turn = self.hub.settings_repository.get("sync.v2.publish_turn", 0)
        if type(turn) is not int:
            turn = 0
        if ordinary:
            turn %= len(ordinary)
            ordinary = ordinary[turn:] + ordinary[:turn]
        for collection in [value for value in ordered if value in metadata] + ordinary:
            if collection in ordinary:
                self.hub.settings_repository.set(
                    "sync.v2.publish_turn", (sorted(ordinary).index(collection) + 1) % len(ordinary)
                )
            try:
                self._publish_stream(self._identity(collection), objects, result)
            except SyncPaused:
                raise
            except (ValueError, TransportError):
                result.waiting.append(
                    "A local publication stream needs provider or identity repair."
                )

    def run_checkpoint(self, manifest, *, byte_limit=32 * 1024 * 1024, seconds=30):
        """Receive into private rejoin staging without writing to the shared folder.

        Only a single sealed prefix is eligible. Live publications, registrations,
        local baselines, local drafts and outgoing acknowledgements are excluded.
        The caller owns the private staging database and final activation review.
        """
        from personal_hub.sync.v2.recovery import CheckpointObjects, PinnedRecoveryReader

        result = SliceResult()
        self._rejoining = True
        self.native.derive_corrections = False
        self._waiting_apply = self._waiting_native = False
        self._budget = _Budget(
            self.allowed, byte_limit=byte_limit, seconds=seconds, clock=self.clock
        )
        self._budget.check()
        reader = PinnedRecoveryReader(
            self.root,
            self.identity.profile_id,
            self.codec,
            allowed=self.allowed,
            meter=lambda adapter: _Metered(adapter, self._budget),
        )
        try:
            boundaries = reader.pin(manifest)
            if not self.collections.issubset(manifest.collections):
                raise PublicationError("The checkpoint does not cover all selected collections.")
            self._checkpoint_limits = {
                stream_key(
                    StreamIdentity.model_validate(
                        cursor.model_dump(include=set(StreamIdentity.model_fields))
                    )
                ): cursor
                for cursor in boundaries
                if cursor.collection in self.collections
            }
            with self.database.session() as session:
                if session.scalar(select(HubSyncV2ChangeRow.id).limit(1)) or session.scalar(
                    select(HubSyncV2OutboxRow.commit_id).limit(1)
                ):
                    raise PublicationError(
                        "Use an isolated rejoin database without local outgoing changes."
                    )
            objects, registry = (
                CheckpointObjects(reader, "objects"),
                CheckpointObjects(reader, "registry"),
            )
            for identifier in manifest.registrations:
                self._budget.check()
                peer = read_registration(
                    identifier, registry, self.codec, profile_id=self.identity.profile_id
                )
                result.peers += 1
                for collection in sorted(self.collections):
                    identity = StreamIdentity(
                        profile_id=peer.profile_id,
                        device_id=peer.device_id,
                        incarnation_id=peer.incarnation_id,
                        collection=collection,
                    )
                    try:
                        while self.stage_next(identity, objects):
                            self._budget.check()
                    except (ValueError, TransportError):
                        result.waiting.append(
                            "The selected checkpoint is waiting for a valid original prefix."
                        )
            while count := self.apply_staged():
                result.applied += count
            for cursor in self._checkpoint_limits.values():
                identity = StreamIdentity.model_validate(
                    cursor.model_dump(include=set(StreamIdentity.model_fields))
                )
                if self.journal.cursor(identity) != cursor:
                    result.pending = True
            with self.database.session() as session:
                if session.scalar(select(HubSyncV2InboxRow.commit_id).limit(1)):
                    result.pending = True
                    result.waiting.append(
                        "A checkpoint transaction needs its complete dependencies or approved collections."
                    )
        except SliceComplete:
            result.pending = True
        finally:
            self._rejoining = False
            self.native.derive_corrections = True
        if reader.waiting:
            result.waiting.append("The selected checkpoint contains a missing or damaged original.")
            result.pending = True
        result.transferred_bytes = self._budget.used
        return result

    def run(self, *, byte_limit=32 * 1024 * 1024, seconds=30, held=frozenset()) -> SliceResult:
        """Run one slice. Local operations of `held` collections stay queued for a later batch."""
        result = SliceResult()
        self._held = frozenset(held)
        self._waiting_apply = False
        self._waiting_native = False
        self._download_pending = False
        self._budget = _Budget(
            self.allowed, byte_limit=byte_limit, seconds=seconds, clock=self.clock
        )
        self._budget.check()
        objects = _Metered(
            SharedFolderObjectTransport(
                self.root / "objects", allowed=self.allowed, anchor=self.root
            ),
            self._budget,
        )
        registry_root = self.root / "registry"
        registry = _Metered(
            SharedFolderObjectTransport(registry_root, allowed=self.allowed, anchor=self.root),
            self._budget,
        )
        recovery = RecoveryReader(
            self.root,
            self.identity.profile_id,
            self.codec,
            allowed=self.allowed,
            meter=lambda adapter: _Metered(adapter, self._budget),
            tips=self.hub.settings_repository,
        )
        primary_objects, primary_registry = objects, registry
        uploads = None
        if self._uploads_root is not None:
            uploads = PhoneUploads(
                self._uploads_root,
                self.codec,
                self.hub.settings_repository,
                allowed=self.allowed,
                budget=self._budget,
            )
            objects = WithUploads(primary_objects, uploads, "objects")
            registry = WithUploads(primary_registry, uploads, "registry")
        objects = WithRecovery(objects, recovery, "objects")
        registry = WithRecovery(registry, recovery, "registry")
        self.membership = Membership(
            self.database,
            self.root,
            self.identity,
            self.codec,
            allowed=self.allowed,
            meter=lambda adapter: _Metered(adapter, self._budget),
        )
        try:
            self.membership.synchronize()
            own = (self.identity.device_id, self.identity.incarnation_id)
            if own in self.membership.targets or own in self.membership.pending_targets:
                result.retired = own in self.membership.targets
                result.pending = True
                result.waiting.append(
                    "This writer is retired or awaiting its retirement checkpoint. Publication is held; local changes are retained for explicit rejoin."
                )
                self.hub.settings_repository.set("sync.v2.writer_retired", result.retired)
                self.hub.settings_repository.set("sync.v2.membership_status", result.waiting[-1])
                result.transferred_bytes = self._budget.used
                return result
            self.hub.settings_repository.set("sync.v2.writer_retired", False)
            configure_capture(self.database, self.identity, self.collections)
            start_backfill(self.database, self.collections)
            self._register(registry)
            receive_first = self.hub.settings_repository.get("sync.v2.receive_first", False) is True
            self.hub.settings_repository.set("sync.v2.receive_first", not receive_first)
            local_deadline = min(
                self._budget.deadline, self.clock() + min(5, max(0.001, seconds / 3))
            )
            excluded_bootstrap = set()
            for _ in range(32):
                if self.clock() >= local_deadline:
                    break
                try:
                    with self.hub.metrics_repository.lock:
                        count = backfill_one(
                            self.journal,
                            apply=self.native.apply,
                            excluded_collections=frozenset(excluded_bootstrap),
                        )
                except BootstrapError as error:
                    excluded_bootstrap.add(error.collection)
                    result.waiting.append(
                        "An initial collection needs validation repair; other channels continue."
                    )
                    continue
                if not count:
                    break
                self._budget.check()
                result.pending = True
            drained = False
            excluded = set()
            for _ in range(512):
                if self.clock() >= local_deadline:
                    break
                self._budget.check()
                try:
                    with self.hub.metrics_repository.lock:
                        count = drain_one(
                            self.journal,
                            apply=self.native.apply,
                            excluded_transactions=frozenset(excluded),
                        )
                except ValueError:
                    with self.database.session() as session:
                        held = select(HubSyncV2BackfillRow.collection).where(
                            HubSyncV2BackfillRow.completed.is_(False)
                        )
                        transactions = select(HubSyncV2ChangeRow.transaction_id).where(
                            HubSyncV2ChangeRow.collection.in_(held)
                        )
                        failed = session.scalar(
                            select(HubSyncV2ChangeRow.transaction_id)
                            .where(
                                HubSyncV2ChangeRow.transaction_id.not_in(transactions),
                                HubSyncV2ChangeRow.transaction_id.not_in(excluded),
                            )
                            .order_by(HubSyncV2ChangeRow.id)
                            .limit(1)
                        )
                    if failed is None:
                        break
                    excluded.add(failed)
                    result.waiting.append(
                        "A native transaction needs validation repair; other channels continue."
                    )
                    if len(excluded) >= 128:
                        break
                    continue
                if not count:
                    break
                drained = True
            if drained:
                self.native.after_commit()
            if not receive_first:
                self._publish_local(objects, result)
            identifiers = set(list_registrations(registry_root, allowed=self.allowed))
            uploaded = set()
            if uploads is not None:
                try:
                    uploads.load(self._upload_range_wanted)
                    uploaded = set(uploads.registrations)
                    identifiers |= uploaded
                except SyncPaused:
                    raise
                except TransportError:
                    result.waiting.append("The phone upload folder could not be read.")
                    uploads = None
            for manifest in recovery.manifests():
                identifiers.update(manifest.registrations)
            for identifier in sorted(identifiers):
                self._budget.check()
                try:
                    registry_reads = RecordingReads(registry)
                    peer = read_registration(
                        identifier, registry_reads, self.codec, profile_id=self.identity.profile_id
                    )
                    with self.database.session() as session:
                        retain(
                            session,
                            registry_reads.objects,
                            kind="registry",
                            profile_id=self.identity.profile_id,
                            verified=True,
                        )
                        if session.get(HubSyncV2RegistrationRow, identifier) is None:
                            session.add(
                                HubSyncV2RegistrationRow(
                                    registration_id=identifier,
                                    manifest_json=canonical_json(peer).decode(),
                                    encoded=registry_reads.objects[identifier],
                                )
                            )
                    if (peer.device_id, peer.incarnation_id) == (
                        self.identity.device_id,
                        self.identity.incarnation_id,
                    ):
                        continue
                    result.peers += 1
                    from personal_hub.devices import removed_peers

                    if peer.device_id in removed_peers(self.hub.settings_repository):
                        continue
                    for collection in self._ordered_collections():
                        identity = StreamIdentity(
                            profile_id=peer.profile_id,
                            device_id=peer.device_id,
                            incarnation_id=peer.incarnation_id,
                            collection=collection,
                        )
                        try:
                            # A daily file holds a whole day of small publications.
                            for _ in range(64 if identifier in uploaded else 2):
                                if not self.stage_next(identity, objects):
                                    break
                                self._budget.check()
                            else:
                                self._download_pending = True
                                result.pending = True
                        except (ValueError, TransportError):
                            result.waiting.append(
                                "A peer collection is waiting for valid complete files."
                            )
                    try:
                        self._check_peer_application(peer, primary_objects)
                    except (ValueError, TransportError):
                        result.waiting.append("A peer application acknowledgement needs repair.")
                except (ValueError, TransportError):
                    result.waiting.append(
                        "A peer registration needs repair or matching protection."
                    )
            # Retry independent staged units even if another channel is waiting.
            while True:
                try:
                    count = self.apply_staged()
                except ValueError:
                    result.waiting.append(
                        "A staged transaction needs a dependency or conflict repair."
                    )
                    break
                if not count:
                    break
                result.applied += count
            if receive_first:
                self._publish_local(objects, result)
            while self._publish_acknowledgement(objects):
                self._budget.check()
            if uploads is not None:
                self._finish_uploads(uploads, result)
        except SliceComplete:
            result.pending = True
        result.transferred_bytes = self._budget.used
        with self.database.session() as session:
            eligible_streams = select(HubSyncV2StreamRow.stream_key).where(
                HubSyncV2StreamRow.profile_id == self.identity.profile_id,
                HubSyncV2StreamRow.device_id == self.identity.device_id,
                HubSyncV2StreamRow.incarnation_id == self.identity.incarnation_id,
                HubSyncV2StreamRow.collection.in_(self.collections),
            )
            result.confirmed_peer_sequences = session.scalar(
                select(func.coalesce(func.sum(HubSyncV2PeerProgressRow.last_sequence), 0))
            )
            staged_pending = bool(
                session.scalar(
                    select(HubSyncV2InboxRow.commit_id)
                    .where(
                        func.json_extract(HubSyncV2InboxRow.cursor_json, "$.profile_id")
                        == self.identity.profile_id,
                        func.json_extract(HubSyncV2InboxRow.cursor_json, "$.collection").in_(
                            self.collections
                        ),
                    )
                    .limit(1)
                )
            )
            if staged_pending:
                result.pending = True
            if (
                session.scalar(
                    select(HubSyncV2ChangeRow.id)
                    .where(HubSyncV2ChangeRow.collection.in_(self.collections))
                    .limit(1)
                )
                or session.scalar(
                    select(HubSyncV2OutboxRow.commit_id)
                    .where(
                        HubSyncV2OutboxRow.published.is_(False),
                        HubSyncV2OutboxRow.stream_key.in_(eligible_streams),
                    )
                    .limit(1)
                )
                or session.scalar(
                    select(HubSyncV2BackfillRow.collection)
                    .where(
                        HubSyncV2BackfillRow.completed.is_(False),
                        HubSyncV2BackfillRow.collection.in_(self.collections),
                    )
                    .limit(1)
                )
            ):
                result.pending = True
            if session.scalar(
                select(HubSyncV2StreamRow.stream_key)
                .where(
                    HubSyncV2StreamRow.profile_id == self.identity.profile_id,
                    HubSyncV2StreamRow.device_id == self.identity.device_id,
                    HubSyncV2StreamRow.incarnation_id == self.identity.incarnation_id,
                    HubSyncV2StreamRow.collection.in_(self.collections - self._held),
                    HubSyncV2StreamRow.local_sequence > HubSyncV2StreamRow.prepared_sequence,
                )
                .limit(1)
            ):
                result.pending = True
        if self._waiting_apply and staged_pending and not self._download_pending:
            result.waiting.append("A staged transaction needs a dependency or conflict repair.")
        if self._waiting_native:
            result.waiting.append(
                "A local transaction needs validation repair; original edits remain queued."
            )
        if recovery.waiting:
            result.waiting.append(
                "A recovery replica needs repair; verified healthy channels continue."
            )
        if self.membership.waiting:
            result.waiting.append(
                "Retirement metadata is waiting for a complete verified checkpoint."
            )
        return result
