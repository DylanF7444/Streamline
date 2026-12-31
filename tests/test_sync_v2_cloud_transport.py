import pytest

from personal_hub.sync.v2.transport import (
    ObjectConflict,
    SharedFolderObjectTransport,
    SyncPaused,
)


def test_shared_folder_retry_resumes_only_a_verified_prefix(tmp_path):
    transport = SharedFolderObjectTransport(tmp_path, allowed=lambda: True)
    identifier = "a" * 32
    target = transport._path(identifier, create=True)
    target.write_bytes(b"synthetic prefix")
    expected = b"synthetic prefix and durable suffix"
    transport.create(identifier, expected)
    transport.create(identifier, expected)
    assert target.read_bytes() == expected
    with pytest.raises(ObjectConflict):
        transport.create(identifier, b"a different publication")
    assert target.read_bytes() == expected


def test_meter_includes_existing_prefix_internal_verification_and_outer_readback(tmp_path):
    from personal_hub.sync.v2.engine import _Budget, _Metered

    budget = _Budget(lambda: True, byte_limit=4096, seconds=30, clock=lambda: 0)
    transport = _Metered(SharedFolderObjectTransport(tmp_path, allowed=lambda: True), budget)
    payload = b"s" * 100
    transport.create("d" * 32, payload)
    assert budget.used == 200  # write plus the adapter's internal readback
    assert transport.read("d" * 32, limit=100) == payload
    assert budget.used == 300
    transport.create("d" * 32, payload)
    assert budget.used == 500  # existing prefix plus internal verification, no write


def test_meter_yields_without_advancing_or_overrunning_the_byte_budget(tmp_path):
    from personal_hub.sync.v2.engine import SliceComplete, _Budget, _Metered

    budget = _Budget(lambda: True, byte_limit=150, seconds=30, clock=lambda: 0)
    adapter = SharedFolderObjectTransport(tmp_path, allowed=lambda: True)
    payload = b"s" * 100
    with pytest.raises(SliceComplete):
        _Metered(adapter, budget).create("e" * 32, payload)
    assert budget.used == 100
    assert adapter._path("e" * 32, create=False).read_bytes() == payload
    resumed = _Budget(lambda: True, byte_limit=4096, seconds=30, clock=lambda: 0)
    _Metered(adapter, resumed).create("e" * 32, payload)
    assert resumed.used == 200


def test_pause_mid_write_retains_a_retryable_prefix(tmp_path):
    calls = 0

    def allowed():
        nonlocal calls
        calls += 1
        return calls < 9

    transport = SharedFolderObjectTransport(tmp_path, allowed=allowed)
    expected = b"s" * (512 * 1024)
    with pytest.raises(SyncPaused):
        transport.create("b" * 32, expected)
    transport.allowed = lambda: True
    transport.create("b" * 32, expected)
    assert transport.read("b" * 32, limit=len(expected)) == expected


def test_empty_partial_object_can_be_resumed_but_longer_or_divergent_cannot(tmp_path):
    transport = SharedFolderObjectTransport(tmp_path, allowed=lambda: True)
    target = transport._path("c" * 32, create=True)
    target.touch()
    transport.create("c" * 32, b"synthetic")
    with pytest.raises(ObjectConflict):
        transport.create("c" * 32, b"syn")
    assert target.read_bytes() == b"synthetic"
