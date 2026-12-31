"""Bounded incremental stream, family and receipt contracts.

Wire validation is independent from native domain validation and sharing authority.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from personal_hub.sync.contracts import SyncCollection, SyncRecord

BATCH_FORMAT = "personal-hub-sync-operations-v2"
COMMIT_FORMAT = "personal-hub-sync-commit-v2"
MAX_BATCH_BYTES = 1024 * 1024
MAX_BUNDLE_BYTES = 2 * 1024 * 1024
MAX_COMMIT_BYTES = 64 * 1024
MAX_COMMIT_BUNDLE_BYTES = 128 * 1024
MAX_OPERATIONS = 512
MAX_REFERENCES = 256
MAX_OPERATION_BYTES = 256 * 1024
MAX_SEQUENCE = 2**53 - 1

OpaqueId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
ProfileId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
RecordId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,255}$")]
Sequence = Annotated[int, Field(ge=1, le=MAX_SEQUENCE)]


class WireContract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


def canonical_json(value: WireContract) -> bytes:
    """Validate again: frozen model shells still contain mutable JSON containers."""
    checked = type(value).model_validate(value.model_dump())
    return json.dumps(
        checked.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


class StreamIdentity(WireContract):
    profile_id: ProfileId
    device_id: OpaqueId
    incarnation_id: OpaqueId
    collection: SyncCollection


class RecordVersion(WireContract):
    device_id: OpaqueId
    incarnation_id: OpaqueId
    sequence: Sequence


class Operation(StreamIdentity):
    sequence: Sequence
    kind: Literal["upsert", "delete", "restore"]
    record_id: RecordId
    updated_at: datetime
    payload: dict | None = None
    source_revision: Annotated[int, Field(ge=1, le=MAX_SEQUENCE)] | None = None
    parents: tuple[RecordVersion, ...] = Field(default=(), max_length=32)
    family_id: OpaqueId | None = None

    @field_validator("updated_at")
    @classmethod
    def aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("operation timestamps must be timezone-aware")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def valid_operation(self) -> Self:
        if self.kind == "delete":
            if self.payload is not None or self.source_revision is not None:
                raise ValueError("delete operations cannot carry record content")
        else:
            if self.payload is None:
                raise ValueError("record operations require a payload")
            # Retain v1's finite JSON, string, depth and payload limits.
            SyncRecord(
                collection=self.collection,
                record_id=self.record_id,
                updated_at=self.updated_at,
                payload=self.payload,
            )
        if len(set(self.parents)) != len(self.parents):
            raise ValueError("operation parent versions must be unique")
        for parent in self.parents:
            if (
                parent.device_id == self.device_id
                and parent.incarnation_id == self.incarnation_id
                and parent.sequence >= self.sequence
            ):
                raise ValueError("an operation cannot depend on its future stream")
        if len(self.model_dump_json().encode("utf-8")) > MAX_OPERATION_BYTES:
            raise ValueError("operation exceeds its byte limit")
        return self

    @property
    def stream(self) -> StreamIdentity:
        return StreamIdentity.model_validate(
            self.model_dump(include=set(StreamIdentity.model_fields))
        )


class OperationBatch(StreamIdentity):
    format: Literal["personal-hub-sync-operations-v2"] = BATCH_FORMAT
    operations: tuple[Operation, ...] = Field(min_length=1, max_length=MAX_OPERATIONS)

    @model_validator(mode="after")
    def contiguous_stream(self) -> Self:
        stream = StreamIdentity.model_validate(
            self.model_dump(include=set(StreamIdentity.model_fields))
        )
        first = self.operations[0].sequence
        for offset, operation in enumerate(self.operations):
            if operation.stream != stream or operation.sequence != first + offset:
                raise ValueError("batch operations must form one contiguous stream")
        if len(self.model_dump_json().encode("utf-8")) > MAX_BATCH_BYTES:
            raise ValueError("batch exceeds its byte limit")
        return self


class BatchReference(WireContract):
    object_id: OpaqueId
    first_sequence: Sequence
    last_sequence: Sequence
    operation_count: int = Field(ge=1, le=MAX_OPERATIONS)
    byte_count: int = Field(ge=1, le=MAX_BUNDLE_BYTES)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if self.last_sequence - self.first_sequence + 1 != self.operation_count:
            raise ValueError("batch reference range and count disagree")
        return self


class PublicationCommit(StreamIdentity):
    format: Literal["personal-hub-sync-commit-v2"] = COMMIT_FORMAT
    previous_commit_id: OpaqueId | None = None
    previous_sequence: int = Field(default=0, ge=0, le=MAX_SEQUENCE)
    batches: tuple[BatchReference, ...] = Field(min_length=1, max_length=MAX_REFERENCES)

    @model_validator(mode="after")
    def contiguous_references(self) -> Self:
        if (self.previous_commit_id is None) != (self.previous_sequence == 0):
            raise ValueError("commit predecessor and sequence disagree")
        if len({batch.object_id for batch in self.batches}) != len(self.batches):
            raise ValueError("commit batch identities must be unique")
        expected = self.previous_sequence + 1
        for batch in self.batches:
            if batch.first_sequence != expected:
                raise ValueError("commit references must form one contiguous range")
            expected = batch.last_sequence + 1
        if len(self.model_dump_json().encode("utf-8")) > MAX_COMMIT_BYTES:
            raise ValueError("commit exceeds its byte limit")
        return self

    @property
    def last_sequence(self) -> int:
        return self.batches[-1].last_sequence


class ReceiveCursor(StreamIdentity):
    last_sequence: int = Field(default=0, ge=0, le=MAX_SEQUENCE)
    commit_id: OpaqueId | None = None

    @model_validator(mode="after")
    def consistent_cursor(self) -> Self:
        if (self.commit_id is None) != (self.last_sequence == 0):
            raise ValueError("cursor commit and sequence disagree")
        return self


class FamilyMember(StreamIdentity):
    first_sequence: Sequence
    last_sequence: Sequence

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if self.last_sequence < self.first_sequence:
            raise ValueError("family range is invalid")
        return self


MAX_FAMILY_OPERATIONS = 50_000
MAX_FAMILY_BYTES = 64 * 1024 * 1024


class AtomicFamily(WireContract):
    format: Literal["personal-hub-sync-family-v2"] = "personal-hub-sync-family-v2"
    family_id: OpaqueId
    members: tuple[FamilyMember, ...] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def same_writer(self) -> Self:
        identities = {(m.profile_id, m.device_id, m.incarnation_id) for m in self.members}
        if len(identities) != 1 or len({m.collection for m in self.members}) != len(self.members):
            raise ValueError("a family must belong to one writer and distinct collections")
        if (
            sum(m.last_sequence - m.first_sequence + 1 for m in self.members)
            > MAX_FAMILY_OPERATIONS
        ):
            raise ValueError("family exceeds its atomic apply budget")
        return self


# Registrations are immutable and compared exactly, and released readers accept only
# these names. Later additive collections are discovered by their own streams, so
# advertising them here would only invalidate existing writers and older readers.
REGISTERED_COLLECTIONS: tuple[SyncCollection, ...] = (
    "settings",
    "task_lists",
    "tasks",
    "calendar_imports",
    "calendar_events",
    "feed_subscriptions",
    "watches",
    "activity",
    "reflections",
    "metric_definitions",
    "metric_sources",
    "measurements",
    "locations",
    "app_usage",
    "site_usage",
    "phone_usage",
    "media_usage",
    "places",
    "visits",
)


class WriterRegistration(WireContract):
    format: Literal["personal-hub-sync-writer-v2"] = "personal-hub-sync-writer-v2"
    profile_id: ProfileId
    device_id: OpaqueId
    incarnation_id: OpaqueId
    # Capabilities describe implemented domain adapters, never consent or grants.
    receives: tuple[SyncCollection, ...] = Field(max_length=19)

    @field_validator("receives")
    @classmethod
    def unique_capabilities(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("duplicate writer capabilities")
        return value


class NextCommit(StreamIdentity):
    format: Literal["personal-hub-sync-next-v2"] = "personal-hub-sync-next-v2"
    previous_commit_id: OpaqueId | None
    previous_sequence: int = Field(ge=0, le=MAX_SEQUENCE)
    commit_id: OpaqueId
    last_sequence: Sequence

    @model_validator(mode="after")
    def advances(self) -> Self:
        if (self.previous_sequence == 0) != (self.previous_commit_id is None):
            raise ValueError("index predecessor is inconsistent")
        if self.last_sequence <= self.previous_sequence:
            raise ValueError("index does not advance its stream")
        return self


class AppliedAcknowledgement(WireContract):
    format: Literal["personal-hub-sync-applied-v2"] = "personal-hub-sync-applied-v2"
    receiver_device_id: OpaqueId
    receiver_incarnation_id: OpaqueId
    cursor: ReceiveCursor
