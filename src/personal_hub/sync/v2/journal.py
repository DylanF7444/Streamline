"""Transactional change journal, exact-byte outbox and atomic receive receipts.

Native writers call append_in_session with their own SQLAlchemy Session. Nothing
in this module commits a caller-owned transaction or performs network I/O in it.
Prepared, published and received positions are deliberately independent.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from personal_hub.storage.database import (
    HubDatabase,
    HubSyncV2FamilyRow,
    HubSyncV2HeadRow,
    HubSyncV2OperationRow,
    HubSyncV2OutboxObjectRow,
    HubSyncV2OutboxRow,
    HubSyncV2ReceiptRow,
    HubSyncV2StreamRow,
)
from personal_hub.sync.v2.contracts import (
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    MAX_SEQUENCE,
    Operation,
    ReceiveCursor,
    RecordVersion,
    StreamIdentity,
    canonical_json,
)
from personal_hub.sync.v2.discovery import make_next, next_id
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.publication import (
    MAX_BATCHES_PER_PUBLICATION,
    LoadedPublication,
    PreparedPublication,
    PublicationGap,
    prepare_publications,
    publish,
    validate_prepared,
)
from personal_hub.sync.v2.transport import ObjectTransport, SyncPaused


class JournalConflict(ValueError):
    """Divergent immutable identity or cursor; private content is never echoed."""


def stream_key(identity: StreamIdentity) -> str:
    identity = StreamIdentity.model_validate(identity.model_dump())
    return "/".join(
        (identity.profile_id, identity.device_id, identity.incarnation_id, identity.collection)
    )


def _identity(operation: Operation | ReceiveCursor) -> StreamIdentity:
    return StreamIdentity.model_validate(
        operation.model_dump(include=set(StreamIdentity.model_fields))
    )


class SyncJournal:
    def __init__(self, database: HubDatabase) -> None:
        self.database = database

    @staticmethod
    def _ensure(session: Session, identity: StreamIdentity) -> HubSyncV2StreamRow:
        key = stream_key(identity)
        session.execute(
            insert(HubSyncV2StreamRow)
            .values(
                stream_key=key,
                identity_json=canonical_json(identity).decode(),
                **identity.model_dump(),
                local_sequence=0,
                prepared_sequence=0,
                published_sequence=0,
                received_sequence=0,
            )
            .on_conflict_do_nothing(index_elements=["stream_key"])
        )
        row = session.get(HubSyncV2StreamRow, key, populate_existing=True)
        if row is None or row.identity_json != canonical_json(identity).decode():
            raise JournalConflict("Sync stream identity is inconsistent.")
        return row

    @staticmethod
    def _position(
        row: HubSyncV2StreamRow | None, identity: StreamIdentity, kind: str
    ) -> ReceiveCursor:
        return ReceiveCursor(
            **identity.model_dump(),
            last_sequence=getattr(row, kind + "_sequence") if row else 0,
            commit_id=getattr(row, kind + "_commit_id") if row else None,
        )

    def cursor(self, identity: StreamIdentity, *, kind: str = "received") -> ReceiveCursor:
        if kind not in {"received", "prepared", "published"}:
            raise ValueError("Choose a sync progress position.")
        with self.database.session() as session:
            return self._position(
                session.get(HubSyncV2StreamRow, stream_key(identity)), identity, kind
            )

    @staticmethod
    def _heads(
        session: Session, identity: StreamIdentity, record_id: str
    ) -> tuple[RecordVersion, ...]:
        rows = session.execute(
            select(HubSyncV2HeadRow, HubSyncV2StreamRow)
            .join(HubSyncV2StreamRow, HubSyncV2HeadRow.stream_key == HubSyncV2StreamRow.stream_key)
            .where(
                HubSyncV2HeadRow.profile_id == identity.profile_id,
                HubSyncV2HeadRow.collection == identity.collection,
                HubSyncV2HeadRow.record_id == record_id,
            )
            .order_by(HubSyncV2HeadRow.stream_key)
            .limit(33)
        ).all()
        if len(rows) > 32:
            raise JournalConflict("This record has too many unresolved sync branches.")
        return tuple(
            RecordVersion(
                device_id=s.device_id, incarnation_id=s.incarnation_id, sequence=h.sequence
            )
            for h, s in rows
        )

    @staticmethod
    def _record(session: Session, operation: Operation, *, local: bool) -> None:
        identity = operation.stream
        key = stream_key(identity)
        encoded = canonical_json(operation)
        previous = session.get(HubSyncV2OperationRow, (key, operation.sequence))
        if previous:
            if previous.operation_json != encoded.decode():
                raise JournalConflict("A sync operation identity has divergent content.")
            return
        session.add(
            HubSyncV2OperationRow(
                stream_key=key,
                sequence=operation.sequence,
                record_id=operation.record_id,
                operation_json=encoded.decode(),
                digest=hashlib.sha256(encoded).hexdigest(),
                local=local,
            )
        )
        for parent in operation.parents:
            parent_identity = StreamIdentity(
                **(
                    identity.model_dump()
                    | {
                        "device_id": parent.device_id,
                        "incarnation_id": parent.incarnation_id,
                    }
                )
            )
            from personal_hub.sync.history import HISTORY_COLLECTIONS

            prior = session.get(
                HubSyncV2OperationRow, (stream_key(parent_identity), parent.sequence)
            )
            if (
                operation.kind == "upsert"
                and operation.collection in HISTORY_COLLECTIONS
                and prior
                and Operation.model_validate_json(prior.operation_json).kind == "delete"
            ):
                raise JournalConflict("Shared history requires an explicit restoration.")
            session.execute(
                delete(HubSyncV2HeadRow).where(
                    HubSyncV2HeadRow.profile_id == identity.profile_id,
                    HubSyncV2HeadRow.collection == identity.collection,
                    HubSyncV2HeadRow.record_id == operation.record_id,
                    HubSyncV2HeadRow.stream_key == stream_key(parent_identity),
                    HubSyncV2HeadRow.sequence == parent.sequence,
                )
            )
        session.add(
            HubSyncV2HeadRow(
                profile_id=identity.profile_id,
                collection=identity.collection,
                record_id=operation.record_id,
                stream_key=key,
                sequence=operation.sequence,
                semantic_digest=hashlib.sha256(
                    json.dumps(
                        {
                            "kind": operation.kind,
                            "payload": operation.payload,
                            "revision": operation.source_revision,
                        },
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                    ).encode()
                ).hexdigest(),
                byte_count=len(encoded),
                kind=operation.kind,
            )
        )
        from personal_hub.sync.v2.conflict_index import refresh

        refresh(session, operation)

    def append_in_session(
        self,
        session: Session,
        identity: StreamIdentity,
        *,
        record_id: str,
        kind: str,
        updated_at: datetime,
        payload: dict | None = None,
        source_revision: int | None = None,
        parents: tuple[RecordVersion, ...] | None = None,
        family_id: str | None = None,
    ) -> Operation:
        """Reserve the sequence and record the change within a native write transaction."""
        self._ensure(session, identity)
        sequence = session.execute(
            insert(HubSyncV2StreamRow)
            .values(
                stream_key=stream_key(identity),
                identity_json=canonical_json(identity).decode(),
                **identity.model_dump(),
                local_sequence=1,
                prepared_sequence=0,
                published_sequence=0,
                received_sequence=0,
            )
            .on_conflict_do_update(
                index_elements=["stream_key"],
                set_={"local_sequence": HubSyncV2StreamRow.local_sequence + 1},
                where=HubSyncV2StreamRow.local_sequence < MAX_SEQUENCE,
            )
            .returning(HubSyncV2StreamRow.local_sequence)
        ).scalar_one_or_none()
        if sequence is None:
            raise JournalConflict("The writer incarnation has exhausted its sequence range.")
        operation = Operation(
            **identity.model_dump(),
            sequence=sequence,
            kind=kind,
            record_id=record_id,
            updated_at=updated_at,
            payload=payload,
            source_revision=source_revision,
            parents=self._heads(session, identity, record_id) if parents is None else parents,
            family_id=family_id,
        )
        self._record(session, operation, local=True)
        session.flush()
        return operation

    def pending_operations(
        self, identity: StreamIdentity, *, limit: int = 4096
    ) -> tuple[Operation, ...]:
        if type(limit) is not int or not 1 <= limit <= 4096:
            raise ValueError("Choose a bounded operation page.")
        key = stream_key(identity)
        with self.database.session() as session:
            row = session.get(HubSyncV2StreamRow, key)
            after = row.prepared_sequence if row else 0
        operations, byte_count = [], 0
        while len(operations) < limit:
            with self.database.session() as session:
                data = session.execute(
                    select(HubSyncV2OperationRow.operation_json, HubSyncV2OperationRow.digest)
                    .where(
                        HubSyncV2OperationRow.stream_key == key,
                        HubSyncV2OperationRow.local.is_(True),
                        HubSyncV2OperationRow.sequence > after,
                    )
                    .order_by(HubSyncV2OperationRow.sequence)
                    .limit(min(16, limit - len(operations)))
                ).all()
            if not data:
                break
            for value, digest in data:
                size = len(value.encode("utf-8"))
                if hashlib.sha256(value.encode("utf-8")).hexdigest() != digest:
                    raise JournalConflict("A durable sync operation failed content verification.")
                if byte_count + size > 8 * 1024 * 1024:
                    return tuple(operations)
                operation = Operation.model_validate_json(value)
                if operations and operation.family_id != operations[0].family_id:
                    return tuple(operations)
                operations.append(operation)
                byte_count += size
                after = operation.sequence
        return tuple(operations)

    def append_initial_history_page(self, session, identity, projected):
        """Bulk first versions only; every existing causal identity uses normal append.

        The caller's fixed bootstrap boundary and native transaction own the page.
        No incoming receive path or ordinary edit may bypass parent validation.
        """
        from sqlalchemy import update

        from personal_hub.sync.history import HISTORY_COLLECTIONS

        if identity.collection not in HISTORY_COLLECTIONS or not 1 <= len(projected) <= 512:
            raise JournalConflict("Choose a bounded initial history page.")
        identifiers = [value["record_id"] for value in projected]
        if len(set(identifiers)) != len(identifiers) or any(
            value["kind"] != "upsert" for value in projected
        ):
            return None
        if (
            session.scalar(
                select(HubSyncV2HeadRow.record_id)
                .where(
                    HubSyncV2HeadRow.profile_id == identity.profile_id,
                    HubSyncV2HeadRow.collection == identity.collection,
                    HubSyncV2HeadRow.record_id.in_(identifiers),
                )
                .limit(1)
            )
            is not None
        ):
            return None
        key = stream_key(identity)
        if (
            session.scalar(
                select(HubSyncV2OperationRow.sequence)
                .where(
                    HubSyncV2OperationRow.stream_key == key,
                    HubSyncV2OperationRow.record_id.in_(identifiers),
                )
                .limit(1)
            )
            is not None
        ):
            return None
        self._ensure(session, identity)
        last = session.execute(
            update(HubSyncV2StreamRow)
            .where(
                HubSyncV2StreamRow.stream_key == key,
                HubSyncV2StreamRow.local_sequence <= MAX_SEQUENCE - len(projected),
            )
            .values(local_sequence=HubSyncV2StreamRow.local_sequence + len(projected))
            .returning(HubSyncV2StreamRow.local_sequence)
        ).scalar_one_or_none()
        if last is None:
            raise JournalConflict("The writer incarnation has exhausted its sequence range.")
        operations, heads, encoded_operations = [], [], []
        for sequence, value in enumerate(projected, last - len(projected) + 1):
            operation = Operation(
                **identity.model_dump(), sequence=sequence, parents=(), family_id=None, **value
            )
            encoded = canonical_json(operation)
            operations.append(operation)
            encoded_operations.append(
                dict(
                    stream_key=key,
                    sequence=sequence,
                    record_id=operation.record_id,
                    operation_json=encoded.decode(),
                    digest=hashlib.sha256(encoded).hexdigest(),
                    local=True,
                )
            )
            heads.append(
                dict(
                    profile_id=identity.profile_id,
                    collection=identity.collection,
                    record_id=operation.record_id,
                    stream_key=key,
                    sequence=sequence,
                    kind=operation.kind,
                    semantic_digest=hashlib.sha256(
                        json.dumps(
                            {
                                "kind": operation.kind,
                                "payload": operation.payload,
                                "revision": operation.source_revision,
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                            ensure_ascii=False,
                        ).encode()
                    ).hexdigest(),
                    byte_count=len(encoded),
                )
            )
        session.execute(insert(HubSyncV2OperationRow), encoded_operations)
        session.execute(insert(HubSyncV2HeadRow), heads)
        return tuple(operations)

    def prepare_next(self, identity: StreamIdentity, codec: ObjectCodec) -> str | None:
        """Persist exact IDs/bytes before any external transport operation."""
        cursor = self.cursor(identity, kind="prepared")
        pending = self.pending_operations(identity)
        if not pending:
            return None
        publication = next(prepare_publications(pending, cursor, codec))
        commit = validate_prepared(publication, codec)
        key = stream_key(identity)
        with self.database.session() as session:
            row = self._ensure(session, identity)
            if self._position(row, identity, "prepared") != cursor:
                raise JournalConflict(
                    "Another worker prepared this stream; retry its pending work."
                )
            session.add(
                HubSyncV2OutboxRow(
                    commit_id=publication.commit_id,
                    stream_key=key,
                    previous_sequence=commit.previous_sequence,
                    last_sequence=commit.last_sequence,
                    previous_commit_id=commit.previous_commit_id,
                    commit_bytes=publication.commit_bytes,
                    index_bytes=codec.encode(
                        canonical_json(make_next(publication.commit_id, commit)),
                        plaintext_limit=MAX_COMMIT_BYTES,
                        bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
                    ),
                )
            )
            session.flush()
            for position, (identifier, content) in enumerate(publication.objects):
                session.add(
                    HubSyncV2OutboxObjectRow(
                        object_id=identifier,
                        commit_id=publication.commit_id,
                        position=position,
                        content=content,
                    )
                )
            row.prepared_sequence = commit.last_sequence
            row.prepared_commit_id = publication.commit_id
        return publication.commit_id

    def prepared(self, commit_id: str) -> PreparedPublication:
        with self.database.session() as session:
            row = session.get(HubSyncV2OutboxRow, commit_id)
            if row is None:
                raise JournalConflict("The sync publication is not in the durable outbox.")
            objects = session.execute(
                select(HubSyncV2OutboxObjectRow.object_id, HubSyncV2OutboxObjectRow.content)
                .where(HubSyncV2OutboxObjectRow.commit_id == commit_id)
                .order_by(HubSyncV2OutboxObjectRow.position)
            ).all()
            return PreparedPublication(
                commit_id, row.commit_bytes, tuple((key, value) for key, value in objects)
            )

    def publish_next(
        self,
        identity: StreamIdentity,
        transport: ObjectTransport,
        codec: ObjectCodec,
        *,
        allowed: Callable[[], bool],
    ) -> str | None:
        if not allowed():
            raise SyncPaused("Synchronization is paused.")
        key = stream_key(identity)
        with self.database.session() as session:
            row = session.scalar(
                select(HubSyncV2OutboxRow)
                .where(
                    HubSyncV2OutboxRow.stream_key == key, HubSyncV2OutboxRow.published.is_(False)
                )
                .order_by(HubSyncV2OutboxRow.previous_sequence)
                .limit(1)
            )
            if row is None:
                return None
            commit_id, previous_sequence, previous_id = (
                row.commit_id,
                row.previous_sequence,
                row.previous_commit_id,
            )
            last_sequence = row.last_sequence
            stream = self._ensure(session, identity)
            if (stream.published_sequence, stream.published_commit_id) != (
                previous_sequence,
                previous_id,
            ):
                raise JournalConflict("The outbox publication chain has diverged.")
        publication = self.prepared(commit_id)
        commit = validate_prepared(publication, codec)
        with self.database.session() as session:
            outbox = session.get(HubSyncV2OutboxRow, commit_id)
            index_bytes = outbox.index_bytes
            families = set(
                op.family_id for op in self._prepared_operations(publication, codec) if op.family_id
            )
            family_objects = []
            for identifier in families:
                family = session.get(HubSyncV2FamilyRow, identifier)
                if family is None:
                    raise JournalConflict("A publication is missing its native transaction family.")
                if family.encoded is None:
                    family.encoded = codec.encode(
                        family.manifest_json.encode(),
                        plaintext_limit=MAX_COMMIT_BYTES,
                        bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
                    )
                family_objects.append((identifier, family.encoded))
        if not allowed():
            raise SyncPaused("Synchronization is paused.")
        for identifier, content in family_objects:
            transport.create(identifier, content)
            if transport.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES) != content:
                raise JournalConflict(
                    "A native transaction family failed publication verification."
                )
        publish(publication, transport, codec)
        previous = ReceiveCursor(
            **identity.model_dump(),
            last_sequence=commit.previous_sequence,
            commit_id=commit.previous_commit_id,
        )
        expected_index = make_next(commit_id, commit)
        from personal_hub.sync.v2.contracts import NextCommit

        if (
            NextCommit.model_validate_json(
                codec.decode(
                    index_bytes,
                    plaintext_limit=MAX_COMMIT_BYTES,
                    bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
                )
            )
            != expected_index
        ):
            raise JournalConflict("The durable publication index is inconsistent.")
        transport.create(next_id(previous), index_bytes)
        if transport.read(next_id(previous), limit=MAX_COMMIT_BUNDLE_BYTES) != index_bytes:
            raise JournalConflict("The publication index failed readback verification.")
        with self.database.session() as session:
            if not allowed():
                raise SyncPaused("Synchronization is paused.")
            row = session.get(HubSyncV2OutboxRow, commit_id)
            stream = self._ensure(session, identity)
            if (
                stream.published_sequence == last_sequence
                and stream.published_commit_id == commit_id
            ):
                return commit_id
            if (stream.published_sequence, stream.published_commit_id) != (
                previous_sequence,
                previous_id,
            ):
                raise JournalConflict("The outbox publication chain changed during transfer.")
            row.published = True
            stream.published_sequence, stream.published_commit_id = last_sequence, commit_id
        return commit_id

    @staticmethod
    def _prepared_operations(publication, codec):
        from personal_hub.sync.v2.contracts import OperationBatch

        return tuple(
            op
            for _, content in publication.objects
            for op in OperationBatch.model_validate_json(codec.decode(content)).operations
        )

    def apply_in_session(
        self,
        session: Session,
        loaded: LoadedPublication,
        apply: Callable[[Session, tuple[Operation, ...]], None],
    ) -> int:
        """Native effects, operation identity, receipt and cursor commit together."""
        next_cursor = ReceiveCursor.model_validate(loaded.next_cursor.model_dump())
        identity = _identity(next_cursor)
        key = stream_key(identity)
        operations = tuple(Operation.model_validate(op.model_dump()) for op in loaded.operations)
        if len(operations) > MAX_BATCHES_PER_PUBLICATION * 512:
            raise JournalConflict("Received publication exceeds its transaction budget.")
        digest = hashlib.sha256(canonical_json(loaded.next_cursor))
        for operation in operations:
            digest.update(canonical_json(operation))
        checksum = digest.hexdigest()
        known = session.get(HubSyncV2ReceiptRow, loaded.next_cursor.commit_id)
        if known:
            if (
                known.stream_key != key
                or known.last_sequence != loaded.next_cursor.last_sequence
                or (operations and known.digest != checksum)
            ):
                raise JournalConflict("A received publication has divergent content.")
            return 0
        stream = self._ensure(session, identity)
        cursor = self._position(stream, identity, "received")
        if not operations:
            if loaded.next_cursor != cursor:
                raise JournalConflict("An empty publication cannot advance the receive cursor.")
            return 0
        initial_locations = self._new_location_publication(session, identity, operations)
        seen = set()
        for offset, operation in enumerate(operations, start=1):
            if operation.stream != identity or operation.sequence != cursor.last_sequence + offset:
                raise PublicationGap("A preceding operation is missing or has a different stream.")
            for parent in operation.parents:
                parent_identity = StreamIdentity(
                    **(
                        identity.model_dump()
                        | {
                            "device_id": parent.device_id,
                            "incarnation_id": parent.incarnation_id,
                        }
                    )
                )
                parent_key = stream_key(parent_identity)
                present = session.get(HubSyncV2OperationRow, (parent_key, parent.sequence))
                same_unit = (parent_key, parent.sequence, operation.record_id) in seen
                if (present is None and not same_unit) or (
                    present is not None and present.record_id != operation.record_id
                ):
                    raise PublicationGap("A causal parent has not arrived for this record.")
            existing = (
                None
                if initial_locations
                else session.get(HubSyncV2OperationRow, (key, operation.sequence))
            )
            if existing and existing.operation_json != canonical_json(operation).decode():
                raise JournalConflict("A sync operation identity has divergent content.")
            seen.add((key, operation.sequence, operation.record_id))
        if operations[-1].sequence != loaded.next_cursor.last_sequence:
            raise JournalConflict("The receive cursor does not match the publication range.")
        if initial_locations:
            self._record_new_locations(session, operations)
        else:
            for operation in operations:
                self._record(session, operation, local=False)
                session.flush()
        apply(session, operations)
        session.add(
            HubSyncV2ReceiptRow(
                commit_id=loaded.next_cursor.commit_id,
                stream_key=key,
                last_sequence=loaded.next_cursor.last_sequence,
                digest=checksum,
            )
        )
        stream.received_sequence = loaded.next_cursor.last_sequence
        stream.received_commit_id = loaded.next_cursor.commit_id
        session.flush()
        return len(operations)

    @staticmethod
    def _new_location_publication(session, identity, operations):
        if (
            not operations
            or identity.collection != "locations"
            or any(op.kind != "upsert" or op.parents or op.family_id for op in operations)
        ):
            return False
        identifiers = [op.record_id for op in operations]
        if len(set(identifiers)) != len(identifiers):
            return False
        key = stream_key(identity)
        for offset in range(0, len(identifiers), 400):
            page = identifiers[offset : offset + 400]
            if (
                session.scalar(
                    select(HubSyncV2HeadRow.record_id)
                    .where(
                        HubSyncV2HeadRow.profile_id == identity.profile_id,
                        HubSyncV2HeadRow.collection == "locations",
                        HubSyncV2HeadRow.record_id.in_(page),
                    )
                    .limit(1)
                )
                is not None
            ):
                return False
            if (
                session.scalar(
                    select(HubSyncV2OperationRow.sequence)
                    .where(
                        HubSyncV2OperationRow.stream_key == key,
                        HubSyncV2OperationRow.record_id.in_(page),
                    )
                    .limit(1)
                )
                is not None
            ):
                return False
        # A restored database may retain a divergent sequence under another key.
        return (
            session.scalar(
                select(HubSyncV2OperationRow.sequence)
                .where(
                    HubSyncV2OperationRow.stream_key == key,
                    HubSyncV2OperationRow.sequence.between(
                        operations[0].sequence, operations[-1].sequence
                    ),
                )
                .limit(1)
            )
            is None
        )

    @staticmethod
    def _record_new_locations(session, operations):
        values, heads = [], []
        for operation in operations:
            encoded, key = canonical_json(operation), stream_key(operation.stream)
            values.append(
                dict(
                    stream_key=key,
                    sequence=operation.sequence,
                    record_id=operation.record_id,
                    operation_json=encoded.decode(),
                    digest=hashlib.sha256(encoded).hexdigest(),
                    local=False,
                )
            )
            heads.append(
                dict(
                    profile_id=operation.profile_id,
                    collection="locations",
                    record_id=operation.record_id,
                    stream_key=key,
                    sequence=operation.sequence,
                    kind="upsert",
                    byte_count=len(encoded),
                    semantic_digest=hashlib.sha256(
                        json.dumps(
                            {
                                "kind": operation.kind,
                                "payload": operation.payload,
                                "revision": operation.source_revision,
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                            ensure_ascii=False,
                        ).encode()
                    ).hexdigest(),
                )
            )
        session.execute(insert(HubSyncV2OperationRow), values)
        session.execute(insert(HubSyncV2HeadRow), heads)
