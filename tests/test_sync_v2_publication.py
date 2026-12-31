"""Immutable publication under deterministic document-provider failure schedules."""

import itertools
import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from personal_hub.sync.v2.contracts import (
    MAX_BUNDLE_BYTES,
    MAX_OPERATIONS,
    Operation,
    ReceiveCursor,
)
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.publication import (
    PublicationError,
    PublicationGap,
    load,
    prepare_publications,
    publish,
)
from personal_hub.sync.v2.transport import (
    LocalObjectTransport,
    ObjectConflict,
    ObjectMissing,
    SyncPaused,
    TransportError,
    validate_object_id,
)

STREAM = dict(
    profile_id="synthetic-profile",
    device_id="a" * 32,
    incarnation_id="b" * 32,
    collection="tasks",
)
STAMP = datetime(2026, 12, 30, tzinfo=UTC)


def operations(count, start=1, payload=None):
    for n in range(start, start + count):
        yield Operation(
            **STREAM,
            sequence=n,
            kind="upsert",
            record_id=f"task-{n}",
            updated_at=STAMP,
            payload=payload or {"title": "Synthetic fixture"},
        )


def ids():
    return (f"{n:032x}" for n in itertools.count(1)).__next__


class FakeDocuments:
    """No clock/network: explicit visibility, partial writes, quota and read faults.

    The shared dict models files accepted by a provider; hidden IDs model cloud
    propagation order. Reported sizes deliberately have no influence on actual reads.
    """

    def __init__(self):
        self.objects = {}
        self.hidden = set()
        self.reads = []
        self.writes = []
        self.allowed = True
        self.fail_at = None
        self.truncate_at = None
        self.corrupt_read = None
        self.reported_size = 0

    def _check(self, identifier):
        if not self.allowed:
            raise SyncPaused("Synchronization is paused.")
        validate_object_id(identifier)

    def read(self, object_id, *, limit):
        self._check(object_id)
        self.reads.append(object_id)
        if object_id in self.hidden or object_id not in self.objects:
            raise ObjectMissing("A sync object is waiting to arrive.")
        data = self.objects[object_id]
        if object_id == self.corrupt_read:
            data = data[:-1]
        if not data or len(data) > limit:
            raise TransportError("Actual bytes exceed the read budget.")
        return data

    def create(self, object_id, content):
        self._check(object_id)
        self.writes.append(object_id)
        if object_id == self.fail_at:
            raise TransportError("Synthetic provider quota or interruption.")
        if object_id in self.objects:
            if self.objects[object_id] != content:
                raise ObjectConflict("Immutable content differs.")
            return
        if object_id == self.truncate_at:
            self.objects[object_id] = content[:10]
            raise TransportError("Synthetic partial document write.")
        self.objects[object_id] = content


def prepared(count=513, *, codec=None, **kwargs):
    return next(
        prepare_publications(
            operations(count),
            ReceiveCursor(**STREAM),
            codec or ObjectCodec(None),
            object_id=ids(),
            **kwargs,
        )
    )


@pytest.mark.parametrize("passphrase", [None, "synthetic protection password"])
def test_publication_roundtrip_locally_and_no_change_never_reads_history(tmp_path, passphrase):
    codec, transport = ObjectCodec(passphrase), FakeDocuments()
    item = prepared(codec=codec)
    publish(item, transport, codec)
    assert transport.writes[-1] == item.commit_id
    loaded = load(item.commit_id, transport, codec, ReceiveCursor(**STREAM))
    assert len(loaded.operations) == 513
    assert loaded.next_cursor.last_sequence == 513
    transport.reads.clear()
    assert load(item.commit_id, transport, codec, loaded.next_cursor).operations == ()
    assert transport.reads == [item.commit_id]
    assert list(prepare_publications([], loaded.next_cursor, codec)) == []
    # Same candidate works against a real temporary filesystem without rename fallback.
    local = LocalObjectTransport(tmp_path / "isolated", allowed=lambda: True)
    publish(item, local, codec)
    publish(item, local, codec)
    assert load(item.commit_id, local, codec, ReceiveCursor(**STREAM)) == loaded


def test_missing_cloud_batch_does_not_return_partial_operations_or_advance_cursor():
    codec, transport = ObjectCodec(None), FakeDocuments()
    item = prepared()
    publish(item, transport, codec)
    cursor = ReceiveCursor(**STREAM)
    transport.hidden.add(item.objects[-1][0])
    with pytest.raises(ObjectMissing):
        load(item.commit_id, transport, codec, cursor)
    assert cursor.last_sequence == 0 and cursor.commit_id is None
    transport.hidden.clear()
    assert load(item.commit_id, transport, codec, cursor).next_cursor.last_sequence == 513


@pytest.mark.parametrize("failure_index", [0, 1, 2])
def test_retry_after_interruption_reuses_exact_prepared_bytes(failure_index):
    codec, transport = ObjectCodec(None), FakeDocuments()
    item = prepared()
    target = [identifier for identifier, _ in item.objects] + [item.commit_id]
    transport.fail_at = target[failure_index]
    with pytest.raises(TransportError):
        publish(item, transport, codec)
    assert item.commit_id not in transport.objects
    before = dict(transport.objects)
    transport.fail_at = None
    publish(item, transport, codec)
    assert all(transport.objects[k] == v for k, v in before.items())
    assert (
        load(item.commit_id, transport, codec, ReceiveCursor(**STREAM)).next_cursor.last_sequence
        == 513
    )


def test_partial_write_never_replaces_a_valid_generation():
    codec, transport = ObjectCodec(None), FakeDocuments()
    first = prepared(count=1)
    publish(first, transport, codec)
    cursor = load(first.commit_id, transport, codec, ReceiveCursor(**STREAM)).next_cursor
    second = next(prepare_publications(operations(1, start=2), cursor, codec))
    transport.truncate_at = second.objects[0][0]
    with pytest.raises(TransportError):
        publish(second, transport, codec)
    transport.truncate_at = None
    with pytest.raises(ObjectConflict):
        publish(second, transport, codec)
    assert second.commit_id not in transport.objects
    assert load(first.commit_id, transport, codec, ReceiveCursor(**STREAM)).next_cursor == cursor


def test_readback_verification_precedes_commit_visibility():
    codec, transport = ObjectCodec(None), FakeDocuments()
    item = prepared()
    transport.corrupt_read = item.objects[-1][0]
    with pytest.raises(TransportError):
        publish(item, transport, codec)
    assert item.commit_id not in transport.objects


def test_receiver_checks_actual_bytes_even_with_zero_or_stale_reported_size():
    codec, transport = ObjectCodec(None), FakeDocuments()
    item = prepared()
    publish(item, transport, codec)
    transport.reported_size = 0
    transport.objects[item.objects[0][0]] = b"x" * (MAX_BUNDLE_BYTES + 1)
    with pytest.raises(TransportError):
        load(item.commit_id, transport, codec, ReceiveCursor(**STREAM))


def test_receiver_rejects_wrong_bytes_same_length_and_wrong_profile():
    codec, transport = ObjectCodec(None), FakeDocuments()
    item = prepared()
    publish(item, transport, codec)
    identifier, data = item.objects[0]
    transport.objects[identifier] = data.replace(b"Synthetic", b"Different")
    with pytest.raises(PublicationError):
        load(item.commit_id, transport, codec, ReceiveCursor(**STREAM))
    transport.objects[identifier] = data
    with pytest.raises(PublicationError, match="stream or profile"):
        load(item.commit_id, transport, codec, ReceiveCursor(**(STREAM | {"profile_id": "other"})))


def test_later_commit_waits_for_predecessor_and_same_sequence_forks_are_rejected():
    codec, transport = ObjectCodec(None), FakeDocuments()
    first = prepared(count=1)
    publish(first, transport, codec)
    cursor = load(first.commit_id, transport, codec, ReceiveCursor(**STREAM)).next_cursor
    second = next(prepare_publications(operations(1, start=2), cursor, codec))
    publish(second, transport, codec)
    with pytest.raises(PublicationGap):
        load(second.commit_id, transport, codec, ReceiveCursor(**STREAM))
    assert load(second.commit_id, transport, codec, cursor).next_cursor.last_sequence == 2
    fork = replace(first, commit_id="f" * 32)
    publish(fork, transport, codec)
    with pytest.raises(PublicationGap):
        load(fork.commit_id, transport, codec, cursor)


def test_large_sources_are_consumed_lazily_in_bounded_publications():
    codec = ObjectCodec(None)
    consumed = []

    def source():
        for item in operations(50_001):
            consumed.append(item.sequence)
            yield item

    iterator = prepare_publications(source(), ReceiveCursor(**STREAM), codec, object_id=ids())
    first = next(iterator)
    assert len(first.objects) == 8 and max(consumed) <= 8 * MAX_OPERATIONS + 1
    all_items = [first, *iterator]
    transport = FakeDocuments()
    cursor = ReceiveCursor(**STREAM)
    for item in all_items:
        publish(item, transport, codec)
        cursor = load(item.commit_id, transport, codec, cursor).next_cursor
    assert cursor.last_sequence == 50_001


def test_utf8_batching_obeys_actual_byte_budget():
    codec = ObjectCodec(None)
    payload = {f"part-{n}": "😀" * 10_000 for n in range(5)}
    result = next(
        prepare_publications(operations(7, payload=payload), ReceiveCursor(**STREAM), codec)
    )
    assert len(result.objects) == 2
    transport = FakeDocuments()
    publish(result, transport, codec)
    assert len(load(result.commit_id, transport, codec, ReceiveCursor(**STREAM)).operations) == 7


def test_permission_revocation_and_foreign_or_invalid_metadata_do_not_acknowledge():
    codec, transport = ObjectCodec(None), FakeDocuments()
    item = prepared()
    transport.allowed = False
    with pytest.raises(SyncPaused):
        publish(item, transport, codec)
    assert transport.objects == {}
    transport.allowed = True
    publish(item, transport, codec)
    transport.allowed = False
    with pytest.raises(SyncPaused):
        load(item.commit_id, transport, codec, ReceiveCursor(**STREAM))


def test_prepared_unit_is_validated_before_any_write():
    codec, transport = ObjectCodec(None), FakeDocuments()
    item = prepared()
    identifier, data = item.objects[-1]
    invalid = replace(item, objects=(*item.objects[:-1], (identifier, data[:-1])))
    with pytest.raises(PublicationError):
        publish(invalid, transport, codec)
    assert transport.writes == []
    malformed = replace(item, commit_bytes=codec.encode(b'{"format":"unknown"}'))
    with pytest.raises(PublicationError):
        publish(malformed, transport, codec)
    assert transport.writes == []
    with pytest.raises(TransportError):
        load("../outside", transport, codec, ReceiveCursor(**STREAM))
    assert transport.reads == []


def test_ambiguous_json_batch_cannot_hide_behind_matching_reference():
    codec, transport = ObjectCodec(None), FakeDocuments()
    item = prepared(count=1)
    publish(item, transport, codec)
    commit = json.loads(codec.decode(item.commit_bytes))
    commit["format"] = "personal-hub-sync-commit-v99"
    transport.objects[item.commit_id] = codec.encode(json.dumps(commit).encode())
    with pytest.raises(PublicationError):
        load(item.commit_id, transport, codec, ReceiveCursor(**STREAM))


def test_local_transport_pause_precedes_filesystem_and_immutable_conflicts_preserve_bytes(tmp_path):
    root = tmp_path / "must-not-exist"
    gate = [False]
    local = LocalObjectTransport(root, allowed=lambda: gate[0])
    for action in (
        lambda: local.create("a" * 32, b"synthetic"),
        lambda: local.read("a" * 32, limit=100),
    ):
        with pytest.raises(SyncPaused):
            action()
        assert not root.exists()
    gate[0] = True
    local.create("a" * 32, b"synthetic")
    local.create("a" * 32, b"synthetic")
    with pytest.raises(ObjectConflict):
        local.create("a" * 32, b"different")
    assert local.read("a" * 32, limit=100) == b"synthetic"
    with pytest.raises(TransportError):
        local.read("a" * 32, limit=1)
    assert list(root.rglob(".pending-*")) == []


@pytest.mark.parametrize("identity", ["../outside", "a/" * 16, "A" * 32, "a" * 31])
def test_local_transport_cannot_escape_object_storage(tmp_path, identity):
    local = LocalObjectTransport(tmp_path / "isolated", allowed=lambda: True)
    with pytest.raises(TransportError):
        local.create(identity, b"synthetic")
    assert not (tmp_path / "isolated").exists()
