"""Bounded preparation and whole-publication verification, independent of native apply.

The journal persists prepared bytes before transport. Loading returns a verified
unit; native changes and receive cursors commit together in the engine.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from uuid import uuid4

from personal_hub.sync.v2.contracts import (
    BATCH_FORMAT,
    MAX_BATCH_BYTES,
    MAX_BUNDLE_BYTES,
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    MAX_OPERATIONS,
    BatchReference,
    Operation,
    OperationBatch,
    PublicationCommit,
    ReceiveCursor,
    StreamIdentity,
    canonical_json,
)
from personal_hub.sync.v2.envelope import ObjectCodec, parse_json
from personal_hub.sync.v2.transport import ObjectTransport, TransportError, validate_object_id

MAX_BATCHES_PER_PUBLICATION = 8


class PublicationError(ValueError):
    """Invalid content/version/range; do not expose native records or advance a cursor."""


class PublicationGap(PublicationError):
    """An earlier publication must arrive before this one can be applied."""


@dataclass(frozen=True)
class PreparedPublication:
    commit_id: str
    commit_bytes: bytes = field(repr=False)
    objects: tuple[tuple[str, bytes], ...] = field(repr=False)


@dataclass(frozen=True)
class LoadedPublication:
    operations: tuple[Operation, ...] = field(repr=False)
    next_cursor: ReceiveCursor


def _batches(operations: Iterable[Operation], cursor: ReceiveCursor) -> Iterator[OperationBatch]:
    stream = StreamIdentity.model_validate(
        cursor.model_dump(include=set(StreamIdentity.model_fields))
    )
    fields = stream.model_dump()
    # Account for the entire UTF-8 document, including array commas and its header.
    empty_size = len(
        json.dumps(
            {**fields, "format": BATCH_FORMAT, "operations": []},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    expected = cursor.last_sequence + 1
    pending = []
    byte_count = empty_size
    for supplied in operations:
        if not isinstance(supplied, Operation):
            raise PublicationError("Publication requires validated operations.")
        operation = Operation.model_validate(supplied.model_dump())
        if operation.stream != stream or operation.sequence != expected:
            raise PublicationError("Publication operations have a stream or sequence mismatch.")
        encoded_size = len(canonical_json(operation))
        if pending and (
            len(pending) == MAX_OPERATIONS or byte_count + encoded_size + 1 > MAX_BATCH_BYTES
        ):
            yield OperationBatch(**fields, operations=tuple(pending))
            pending = []
            byte_count = empty_size
        byte_count += encoded_size + bool(pending)
        if byte_count > MAX_BATCH_BYTES:
            raise PublicationError("A sync operation does not fit its batch.")
        pending.append(operation)
        expected += 1
    if pending:
        yield OperationBatch(**fields, operations=tuple(pending))


def prepare_publications(
    operations: Iterable[Operation],
    cursor: ReceiveCursor,
    codec: ObjectCodec,
    *,
    object_id: Callable[[], str] = lambda: uuid4().hex,
) -> Iterator[PreparedPublication]:
    """Stream a synthetic/local source without holding its entire archive in RAM.

    At most eight 1 MiB batches are prepared at once. A caller must not advance its
    durable publication cursor merely because this generator yielded bytes.
    """
    references, objects = [], []
    previous_sequence, previous_commit_id = cursor.last_sequence, cursor.commit_id
    fields = cursor.model_dump(include=set(StreamIdentity.model_fields))

    def prepared():
        commit_id = object_id()
        if commit_id in {reference.object_id for reference in references}:
            raise PublicationError("Publication object identities must be distinct.")
        commit = PublicationCommit(
            **fields,
            previous_commit_id=previous_commit_id,
            previous_sequence=previous_sequence,
            batches=tuple(references),
        )
        # Validate IDs even for the outer storage identity.
        ReceiveCursor(**fields, last_sequence=commit.last_sequence, commit_id=commit_id)
        return PreparedPublication(
            commit_id,
            codec.encode(
                canonical_json(commit),
                plaintext_limit=MAX_COMMIT_BYTES,
                bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
            ),
            tuple(objects),
        )

    for batch in _batches(operations, cursor):
        encoded = codec.encode(canonical_json(batch))
        identifier = object_id()
        reference = BatchReference(
            object_id=identifier,
            first_sequence=batch.operations[0].sequence,
            last_sequence=batch.operations[-1].sequence,
            operation_count=len(batch.operations),
            byte_count=len(encoded),
            sha256=hashlib.sha256(encoded).hexdigest(),
        )
        references.append(reference)
        objects.append((identifier, encoded))
        if len(references) == MAX_BATCHES_PER_PUBLICATION:
            publication = prepared()
            yield publication
            previous_sequence, previous_commit_id = reference.last_sequence, publication.commit_id
            references, objects = [], []
    if references:
        yield prepared()


def _commit(encoded: bytes, codec: ObjectCodec) -> PublicationCommit:
    try:
        payload = codec.decode(
            encoded, plaintext_limit=MAX_COMMIT_BYTES, bundle_limit=MAX_COMMIT_BUNDLE_BYTES
        )
        parse_json(payload)  # Reject duplicate keys, which model_validate_json alone accepts.
        commit = PublicationCommit.model_validate_json(payload)
        if len(commit.batches) > MAX_BATCHES_PER_PUBLICATION:
            raise PublicationError("Publication exceeds its work-slice budget.")
        return commit
    except (ValueError, TypeError, RecursionError) as error:
        raise PublicationError("Sync publication metadata is invalid.") from error


def _batch(encoded: bytes, reference: BatchReference, commit, codec) -> OperationBatch:
    try:
        if len(encoded) != reference.byte_count or (
            hashlib.sha256(encoded).hexdigest() != reference.sha256
        ):
            raise PublicationError("Sync object does not match its publication.")
        payload = codec.decode(encoded)
        parse_json(payload)
        batch = OperationBatch.model_validate_json(payload)
        fields = set(StreamIdentity.model_fields)
        if batch.model_dump(include=fields) != commit.model_dump(include=fields) or (
            batch.operations[0].sequence != reference.first_sequence
            or batch.operations[-1].sequence != reference.last_sequence
            or len(batch.operations) != reference.operation_count
        ):
            raise PublicationError("Sync object has a stream or range mismatch.")
        return batch
    except (ValueError, TypeError, RecursionError) as error:
        raise PublicationError("Sync publication content is invalid.") from error


def validate_prepared(publication: PreparedPublication, codec: ObjectCodec) -> PublicationCommit:
    """Validate a complete work unit before persisting or publishing its bytes."""
    commit = _commit(publication.commit_bytes, codec)
    validate_object_id(publication.commit_id)
    if len(publication.objects) != len(commit.batches):
        raise PublicationError("Publication is missing prepared objects.")
    if publication.commit_id in {reference.object_id for reference in commit.batches}:
        raise PublicationError("Publication object identities must be distinct.")
    # Validate the whole work unit before its first external write.
    for (identifier, encoded), reference in zip(publication.objects, commit.batches, strict=True):
        if identifier != reference.object_id:
            raise PublicationError("Publication object identity mismatch.")
        _batch(encoded, reference, commit, codec)
    return commit


def publish(
    publication: PreparedPublication, transport: ObjectTransport, codec: ObjectCodec
) -> None:
    """Verify every batch before publishing its commit; retry identical prepared bytes."""
    validate_prepared(publication, codec)
    for identifier, encoded in publication.objects:
        transport.create(identifier, encoded)
        if transport.read(identifier, limit=MAX_BUNDLE_BYTES) != encoded:
            raise TransportError("A sync object could not be verified after publication.")
    transport.create(publication.commit_id, publication.commit_bytes)
    if transport.read(publication.commit_id, limit=MAX_COMMIT_BUNDLE_BYTES) != (
        publication.commit_bytes
    ):
        raise TransportError("Sync publication metadata could not be verified.")


def load(
    commit_id: str,
    transport: ObjectTransport,
    codec: ObjectCodec,
    cursor: ReceiveCursor,
) -> LoadedPublication:
    """Return all verified operations or raise, with no native apply or cursor writes."""
    validate_object_id(commit_id)
    encoded = transport.read(commit_id, limit=MAX_COMMIT_BUNDLE_BYTES)
    commit = _commit(encoded, codec)
    fields = set(StreamIdentity.model_fields)
    if commit.model_dump(include=fields) != cursor.model_dump(include=fields):
        raise PublicationError("Publication belongs to a different stream or profile.")
    if commit.last_sequence == cursor.last_sequence and commit_id == cursor.commit_id:
        return LoadedPublication((), cursor)
    if (
        commit.previous_sequence != cursor.last_sequence
        or commit.previous_commit_id != cursor.commit_id
    ):
        raise PublicationGap("An earlier publication is missing or the stream has diverged.")
    operations = []
    for reference in commit.batches:
        data = transport.read(reference.object_id, limit=MAX_BUNDLE_BYTES)
        operations.extend(_batch(data, reference, commit, codec).operations)
    return LoadedPublication(
        tuple(operations),
        ReceiveCursor(
            **cursor.model_dump(include=fields),
            last_sequence=commit.last_sequence,
            commit_id=commit_id,
        ),
    )
