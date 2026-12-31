"""Candidate wire bounds, version isolation and synthetic cross-runtime fixture."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from personal_hub.sync.crypto import SyncBundleError, decrypt_snapshot
from personal_hub.sync.v2.contracts import (
    MAX_BATCH_BYTES,
    MAX_SEQUENCE,
    BatchReference,
    Operation,
    OperationBatch,
    PublicationCommit,
    ReceiveCursor,
    RecordVersion,
    canonical_json,
)
from personal_hub.sync.v2.envelope import ObjectCodec

STAMP = datetime(2026, 12, 30, tzinfo=UTC)
STREAM = dict(
    profile_id="synthetic-v2-profile",
    device_id="a" * 32,
    incarnation_id="b" * 32,
    collection="tasks",
)


def test_shared_protected_cross_runtime_fixture():
    fixture = json.loads(
        (Path(__file__).parents[1] / "contracts/sync-v2.fixture.json").read_text(encoding="utf-8")
    )
    assert (
        ObjectCodec(fixture["synthetic_passphrase"]).decode(fixture["protected_envelope"].encode())
        == fixture["canonical_batch"].encode()
    )


def operation(**changes):
    return Operation(
        **(
            dict(
                **STREAM,
                sequence=1,
                kind="upsert",
                record_id="task-one",
                updated_at=STAMP,
                payload={"title": "Synthetic 日本語 / 😀"},
            )
            | changes
        )
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"sequence": True},
        {"sequence": 0},
        {"sequence": MAX_SEQUENCE + 1},
        {"device_id": "../outside"},
        {"record_id": " padded "},
        {"kind": "run"},
        {"kind": "delete"},
        {"payload": None},
        {"payload": {"value": float("nan")}},
        {"payload": {"value": float("inf")}},
        {"payload": {"title": "x" * 20_001}},
        {"updated_at": STAMP.replace(tzinfo=None)},
        {"collection": "credentials"},
        {"source_revision": 0},
        {"unknown": "forbidden"},
    ],
)
def test_invalid_operations_are_rejected(changes):
    with pytest.raises((ValueError, TypeError)):
        operation(**changes)


def test_deletion_is_explicit_and_cannot_embed_private_content():
    deleted = operation(kind="delete", payload=None)
    assert deleted.kind == "delete" and deleted.payload is None
    with pytest.raises(ValueError):
        operation(kind="delete", payload=None, source_revision=1)
    with pytest.raises(ValueError):
        operation(kind="restore", payload=None)


def test_parent_versions_are_bounded_unique_and_cannot_reference_future_self():
    parent = RecordVersion(device_id="a" * 32, incarnation_id="b" * 32, sequence=1)
    assert operation(sequence=2, parents=(parent,)).parents == (parent,)
    for parents in ((parent,), (parent, parent), (parent,) * 33):
        with pytest.raises(ValueError):
            operation(parents=parents)


def test_frozen_shell_does_not_bypass_validation_via_nested_payload_mutation():
    item = operation()
    item.payload["title"] = "x" * 20_001
    with pytest.raises(ValueError):
        canonical_json(item)


@pytest.mark.parametrize("sequences", [(1, 3), (2, 1), (1, 1)])
def test_batch_requires_contiguous_order_without_duplicates(sequences):
    with pytest.raises(ValueError):
        OperationBatch(**STREAM, operations=tuple(operation(sequence=n) for n in sequences))


def test_batch_cannot_cross_profiles_or_permission_scopes():
    for change in ({"profile_id": "other"}, {"collection": "reflections"}):
        with pytest.raises(ValueError):
            OperationBatch(**STREAM, operations=(operation(**change),))


def test_batch_rejects_excess_operations_and_utf8_bytes():
    with pytest.raises(ValueError):
        OperationBatch(**STREAM, operations=tuple(operation(sequence=n) for n in range(1, 514)))
    large = {f"part-{n}": "😀" * 10_000 for n in range(5)}
    items = tuple(operation(sequence=n, payload=large) for n in range(1, 8))
    with pytest.raises(ValueError, match="byte limit"):
        OperationBatch(**STREAM, operations=items)
    assert len(canonical_json(OperationBatch(**STREAM, operations=items[:2]))) < MAX_BATCH_BYTES


def test_commit_cannot_skip_ranges_or_reuse_object_ids():
    reference = BatchReference(
        object_id="c" * 32,
        first_sequence=1,
        last_sequence=1,
        operation_count=1,
        byte_count=123,
        sha256="d" * 64,
    )
    assert PublicationCommit(**STREAM, batches=(reference,)).last_sequence == 1
    with pytest.raises(ValueError):
        PublicationCommit(**STREAM, batches=(reference, reference))
    with pytest.raises(ValueError):
        PublicationCommit(**STREAM, previous_sequence=1, batches=(reference,))
    with pytest.raises(ValueError):
        BatchReference(**(reference.model_dump() | {"operation_count": 2}))
    with pytest.raises(ValueError):
        ReceiveCursor(**STREAM, last_sequence=1)


@pytest.mark.parametrize("passphrase", [None, "synthetic fixture password"])
def test_v2_envelope_roundtrip_and_v1_format_separation(passphrase):
    payload = canonical_json(OperationBatch(**STREAM, operations=(operation(),)))
    codec = ObjectCodec(passphrase)
    encoded = codec.encode(payload)
    assert codec.decode(encoded) == payload
    if passphrase:
        assert "日本語".encode() not in encoded
    with pytest.raises(SyncBundleError):
        decrypt_snapshot(encoded, passphrase)
    with pytest.raises(SyncBundleError):
        ObjectCodec(None if passphrase else "synthetic fixture password").decode(encoded)


def test_candidate_envelope_rejects_ambiguous_or_oversized_content_without_echoing_it():
    codec = ObjectCodec(None)
    for data in (
        b'{"private":"one","private":"two"}',
        b'{"private":NaN}',
        b"[]",
        b'{"private":' + b"[" * 1500 + b"0" + b"]" * 1500 + b"}",
    ):
        with pytest.raises(SyncBundleError) as error:
            codec.encode(data)
        assert "private" not in str(error.value)
    payload = b'{"value":"' + b"x" * 100 + b'"}'
    encoded = codec.encode(payload)
    with pytest.raises(SyncBundleError):
        codec.decode(encoded, bundle_limit=len(encoded) - 1)
    with pytest.raises(SyncBundleError):
        codec.decode(encoded, plaintext_limit=10)
    with pytest.raises(SyncBundleError):
        codec.decode(b'{"format":"x","format":"y","payload":{}}')


def test_encrypted_object_rejects_wrong_passphrase_and_changed_bytes():
    codec = ObjectCodec("synthetic fixture password")
    encoded = codec.encode(b'{"value":"synthetic only"}')
    with pytest.raises(SyncBundleError):
        ObjectCodec("different fixture password").decode(encoded)
    envelope = json.loads(encoded)
    envelope["ciphertext"] = "AAAA" + envelope["ciphertext"][4:]
    with pytest.raises(SyncBundleError):
        codec.decode(json.dumps(envelope).encode())


def test_shared_fixture_roundtrips_and_unknown_versions_fail():
    fixture = json.loads(
        (Path(__file__).parents[1] / "contracts/sync-v2.fixture.json").read_text(encoding="utf-8")
    )
    batch = OperationBatch.model_validate_json(json.dumps(fixture["batch"]))
    assert canonical_json(batch).decode() == fixture["canonical_batch"]
    commit = PublicationCommit.model_validate_json(json.dumps(fixture["commit"]))
    assert commit.last_sequence == 3
    assert [op.kind for op in batch.operations] == ["upsert", "delete", "restore"]
    with pytest.raises(ValidationError):
        OperationBatch.model_validate_json(
            json.dumps(fixture["batch"] | {"format": "personal-hub-sync-operations-v999"})
        )
