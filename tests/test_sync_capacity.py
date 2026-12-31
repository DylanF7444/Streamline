"""Large merged histories cross the former limit without dropping bounded records."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.sync import contracts, crypto
from personal_hub.sync.contracts import SyncRecord, SyncSnapshot
from personal_hub.sync.crypto import SyncBundleError, decrypt_snapshot, encrypt_snapshot
from personal_hub.sync.service import FileSyncEngine, SyncError

STAMP = datetime(2026, 12, 30, tzinfo=UTC)


def snapshot(device, *, count=1, padding=14_000):
    return SyncSnapshot(
        profile_id="capacity-fixture",
        device_id=device * 32,
        generated_at=STAMP,
        records=tuple(
            SyncRecord(
                collection="tasks",
                record_id=f"{device}-{index}",
                updated_at=STAMP,
                payload={"title": "Fixture", "notes": "x" * padding},
            )
            for index in range(count)
        ),
    )


@pytest.mark.parametrize("passphrase", [None, "capacity fixture password"])
def test_two_valid_shards_merge_past_sixteen_mib_and_publish_roundtrip(tmp_path, passphrase):
    first, second = (snapshot(device, count=600, padding=16_000) for device in ("a", "b"))
    a, b = (FileSyncEngine(tmp_path, device_id=value.device_id) for value in (first, second))
    a._publish(first, passphrase)
    b._publish(second, passphrase)
    applied = []
    result = a.synchronize(first, passphrase, apply=applied.append, now=STAMP)
    assert result.record_count == 1200 and len(applied) == 1
    merged = decrypt_snapshot(a.shard_path.read_bytes(), passphrase)
    assert len(merged.model_dump_json().encode()) > 16 * 1024 * 1024
    assert {r.record_id for r in merged.records} == {
        r.record_id for value in (first, second) for r in value.records
    }
    if passphrase:
        assert len(a.shard_path.read_bytes()) > 20 * 1024 * 1024
    assert a.synchronize(merged, passphrase, now=STAMP).record_count == 1200


def test_oversize_merge_keeps_existing_file_and_never_applies(tmp_path, monkeypatch):
    first, second = snapshot("a"), snapshot("b")
    a, b = (FileSyncEngine(tmp_path, device_id=value.device_id) for value in (first, second))
    a._publish(first, None)
    b._publish(second, None)
    previous = a.shard_path.read_bytes()
    monkeypatch.setattr(contracts, "SYNC_SNAPSHOT_MAX_BYTES", 24_000)
    applied = []
    with pytest.raises(ValidationError, match="64 MiB"):
        a.synchronize(first, None, apply=applied.append, now=STAMP)
    assert not applied and a.shard_path.read_bytes() == previous


def test_file_size_rejection_precedes_json_parsing(monkeypatch):
    monkeypatch.setattr(crypto, "SYNC_BUNDLE_MAX_BYTES", 32)
    with pytest.raises(SyncBundleError, match="size"):
        decrypt_snapshot(b"x" * 33, None)
    # Provider relay keeps its old independent file and plaintext ceilings.
    assert crypto.PROVIDER_RELAY_BUNDLE_MAX_BYTES == 20 * 1024 * 1024
    monkeypatch.setattr(crypto, "PROVIDER_RELAY_BUNDLE_MAX_BYTES", 16)
    with pytest.raises(SyncBundleError, match="size"):
        crypto.decrypt_provider_relay(b"x" * 17, None)


def test_copy_cannot_publish_a_snapshot_over_plaintext_budget(monkeypatch):
    value = snapshot("a")
    monkeypatch.setattr(crypto, "SYNC_SNAPSHOT_MAX_BYTES", 100)
    with pytest.raises(SyncBundleError, match="too large"):
        encrypt_snapshot(value, None)


def test_controller_reports_capacity_without_raw_validation_data(tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        monkeypatch.setattr(contracts, "SYNC_SNAPSHOT_MAX_BYTES", 100)
        with pytest.raises(SyncError, match="64 MiB.*No history was discarded"):
            hub.sync_now()
        assert "64 MiB" in hub.sync_status().last_error
        assert "value_error" not in hub.sync_status().last_error
