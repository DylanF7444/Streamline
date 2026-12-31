"""Offline collector handover, legacy migration and interrupted file operations."""

from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.sync import SyncBundleError, SyncError
from personal_hub.sync import service as relay_service
from personal_hub.sync.crypto import decrypt_provider_relay, encrypt_provider_relay
from personal_hub.sync.relay_contracts import ProviderRelaySnapshot

STAMP = datetime(2026, 12, 26, 12, tzinfo=UTC)
PASSPHRASE = "offline provider handover test passphrase"


@pytest.fixture
def peers(tmp_path):
    with ExitStack() as stack:
        hubs = [
            stack.enter_context(
                build_hub_container(HubSettings(data_dir=tmp_path / name))
            ).controller
            for name in ("first", "second")
        ]
        for hub in hubs:
            hub.configure_sync(tmp_path / "shared")
            hub.set_sync_passphrase_required(False)
        yield hubs


def relay(hub, *, profile="test-profile", at=STAMP):
    return ProviderRelaySnapshot(
        profile_id=profile,
        collector_device_id=hub.sync_service.device_id(),
        generated_at=at,
        expires_at=at + timedelta(days=30),
    )


def directory(hub):
    return Path(hub.sync_status(inspect_folder=False).endpoint) / ".personal-hub-sync"


def seed_legacy(hub, snapshot, passphrase=None):
    folder = directory(hub)
    folder.mkdir(exist_ok=True)
    path = folder / f"collector-{snapshot.collector_device_id}.relay"
    path.write_bytes(encrypt_provider_relay(snapshot, passphrase))
    return path


@pytest.mark.parametrize("passphrase", [None, PASSPHRASE])
def test_promotion_handover_and_demotion_keep_one_active_file(peers, passphrase):
    first, second = peers
    for hub, role in ((first, "collector"), (second, "consumer")):
        hub.set_sync_passphrase_required(passphrase is not None)
        hub.set_provider_relay_role(role)
    task = first.create_task(title="Keep shared history through role changes")
    first.sync_now(passphrase or "", now=STAMP)
    second.sync_now(passphrase or "", now=STAMP + timedelta(minutes=1))
    second.set_provider_relay_role("collector")
    second.sync_now(passphrase or "", now=STAMP + timedelta(minutes=2))
    first.sync_now(passphrase or "", now=STAMP + timedelta(minutes=3))
    assert first.provider_relay_role() == "consumer"
    assert first.sync_status().relay_device_id == second.sync_service.device_id()
    assert second.sync_status().last_error is None
    assert first.get_task(str(task.task_id)) == second.get_task(str(task.task_id)) == task
    assert [p.name for p in directory(first).glob("*.relay")] == ["provider.relay"]

    # An explicit selection can switch ownership back, but an old owner never
    # reclaims it just because its automatic sync runs later.
    first.set_provider_relay_role("collector")
    first.sync_now(passphrase or "", now=STAMP + timedelta(minutes=4))
    original = (directory(first) / "provider.relay").read_bytes()
    second.set_provider_relay_role("consumer")
    second.sync_now(passphrase or "", now=STAMP + timedelta(minutes=5))
    assert (directory(first) / "provider.relay").read_bytes() == original
    assert second.sync_status().last_error is None

    first.set_provider_relay_role("consumer")
    first.sync_now(passphrase or "", now=STAMP + timedelta(minutes=6))
    assert not list(directory(first).glob("*.relay"))
    assert (directory(first) / f"collector-{first.sync_service.device_id()}.retired").is_file()
    assert first.sync_status().relay_last_sync_at is None
    assert first.sync_status().last_error is None
    assert first.get_task(str(task.task_id)) == task


def test_role_change_is_local_clears_stale_status_and_cache(peers, monkeypatch):
    first, second = peers
    snapshot = relay(first)
    path = seed_legacy(first, snapshot)
    original = path.read_bytes()
    second.set_provider_relay_role("consumer")
    second.provider_relay_repository.save(snapshot)
    second.sync_service.record_provider_relay_sync(
        at=STAMP, item_count=12, collector_device_id=snapshot.collector_device_id
    )

    def disconnected():
        raise AssertionError("Role selection must not probe the shared folder")

    monkeypatch.setattr(second.sync_service, "endpoint", disconnected)
    status = second.set_provider_relay_role("collector")
    assert status.relay_device_id is None
    assert status.relay_last_sync_at is None
    assert status.relay_item_count == 0
    assert second.provider_relay_repository.get() is None
    assert second.settings_repository.get("sync.provider_relay_action") == "claim"
    assert path.read_bytes() == original


@pytest.mark.parametrize("role", ["consumer", "local"])
def test_offline_demotion_survives_restart_and_retires_own_legacy(tmp_path, role):
    settings = HubSettings(data_dir=tmp_path / "hub")
    with build_hub_container(settings) as container:
        hub = container.controller
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        hub.set_provider_relay_role("collector")
        hub.settings_repository.set("sync.profile_id", "test-profile")
        path = seed_legacy(hub, relay(hub))
        original = path.read_bytes()
        hub.set_provider_relay_role(role)
        assert path.read_bytes() == original
    with build_hub_container(settings) as container:
        hub = container.controller
        hub.sync_now(now=STAMP)
        assert hub.provider_relay_role() == role
        assert not path.exists()
        assert path.with_suffix(".retired").read_bytes() == original
        assert hub.settings_repository.get("sync.provider_relay_action") is None
        assert hub.sync_status().last_error is None


def test_takeover_migrates_multiple_valid_legacy_files_without_touching_history(peers):
    first, second = peers
    old = seed_legacy(first, relay(first))
    own = seed_legacy(second, relay(second))
    history = directory(first) / "device-unrelated.sync"
    history.write_bytes(b"unrelated history")
    second.set_provider_relay_role("collector")
    published = relay(second, at=STAMP + timedelta(minutes=1))
    second.sync_service.publish_provider_relay(published, None)
    assert second.sync_service.read_provider_relay(None) == published
    assert not old.exists() and not own.exists()
    assert old.with_suffix(".retired").is_file()
    assert own.with_suffix(".retired").is_file()
    assert history.read_bytes() == b"unrelated history"
    assert second.settings_repository.get("sync.provider_relay_action") is None


def test_legacy_reader_works_before_collector_migration(peers):
    first, second = peers
    snapshot = relay(first)
    seed_legacy(first, snapshot)
    assert second.sync_service.read_provider_relay(None) == snapshot
    # Upgrading an already configured collector does not require reselecting it.
    first.settings_repository.set("sync.provider_relay_role", "collector")
    first.sync_service.publish_provider_relay(snapshot, None)
    assert (directory(first) / "provider.relay").is_file()
    assert second.sync_service.read_provider_relay(None) == snapshot


@pytest.mark.parametrize(
    ("stable", "problem"),
    [
        (stable, problem)
        for stable in (False, True)
        for problem in ("profile", "protection", "invalid", "identity", "oversize")
        if not (stable and problem == "identity")
    ],
)
def test_takeover_preserves_invalid_or_unrelated_files(peers, monkeypatch, problem, stable):
    first, second = peers
    second.set_provider_relay_role("collector")
    snapshot = relay(first, profile="other-profile" if problem == "profile" else "test-profile")
    path = seed_legacy(first, snapshot, PASSPHRASE if problem == "protection" else None)
    if stable:
        path = path.rename(path.with_name("provider.relay"))
    if problem == "invalid":
        path.write_bytes(b"not a provider snapshot")
    elif problem == "identity":
        path = path.rename(path.with_name(f"collector-{'f' * 32}.relay"))
    elif problem == "oversize":
        monkeypatch.setattr(relay_service, "PROVIDER_RELAY_BUNDLE_MAX_BYTES", 8)
    before = path.read_bytes()
    with pytest.raises(SyncBundleError):
        second.sync_service.publish_provider_relay(relay(second), None)
    assert path.read_bytes() == before
    if not stable:
        assert not (directory(first) / "provider.relay").exists()
    assert second.settings_repository.get("sync.provider_relay_action") == "claim"


def test_pause_prevents_folder_access_and_keeps_pending_action(peers, monkeypatch):
    _, hub = peers
    hub.set_provider_relay_role("collector")

    def disconnected():
        raise AssertionError("Paused operations must not touch the folder")

    monkeypatch.setattr(hub.sync_service, "endpoint", disconnected)
    with pytest.raises(SyncError, match="paused"):
        hub.sync_service.reconcile_provider_relay("test-profile", None, allowed=lambda: False)
    with pytest.raises(SyncError, match="paused"):
        hub.sync_service.publish_provider_relay(relay(hub), None, allowed=lambda: False)
    assert hub.settings_repository.get("sync.provider_relay_action") == "claim"


def test_pause_after_staging_preserves_previous_file_and_retries(peers, monkeypatch):
    first, second = peers
    old = seed_legacy(first, relay(first))
    original = old.read_bytes()
    second.set_provider_relay_role("collector")
    active = True
    encrypt = relay_service.encrypt_provider_relay

    def pause_after_encrypt(snapshot, passphrase):
        nonlocal active
        bundle = encrypt(snapshot, passphrase)
        active = False
        return bundle

    monkeypatch.setattr(relay_service, "encrypt_provider_relay", pause_after_encrypt)
    with pytest.raises(SyncError, match="paused"):
        second.sync_service.publish_provider_relay(relay(second), None, allowed=lambda: active)
    assert old.read_bytes() == original
    assert not (directory(first) / "provider.relay").exists()
    assert not list(directory(first).glob("*.tmp"))
    monkeypatch.setattr(relay_service, "encrypt_provider_relay", encrypt)
    second.sync_service.publish_provider_relay(relay(second), None)
    assert second.sync_service.read_provider_relay(None) == relay(second)


@pytest.mark.parametrize("failure", ["publish", "retire"])
def test_interrupted_migration_keeps_a_readable_snapshot_and_retries(peers, monkeypatch, failure):
    first, second = peers
    old_snapshot = relay(first)
    old = seed_legacy(first, old_snapshot)
    second.set_provider_relay_role("collector")
    replace = relay_service.os.replace

    def fail_selected(source, destination):
        if (failure == "publish" and Path(destination).name == "provider.relay") or (
            failure == "retire" and Path(source) == old
        ):
            raise OSError("Synthetic disconnected shared folder")
        return replace(source, destination)

    monkeypatch.setattr(relay_service.os, "replace", fail_selected)
    with pytest.raises(OSError):
        second.sync_service.publish_provider_relay(relay(second), None)
    expected = old_snapshot if failure == "publish" else relay(second)
    assert first.sync_service.read_provider_relay(None) == expected
    assert old.exists()
    assert second.settings_repository.get("sync.provider_relay_action") == (
        "claim" if failure == "publish" else None
    )
    assert not list(directory(first).glob("*.tmp"))
    monkeypatch.setattr(relay_service.os, "replace", replace)
    second.sync_service.publish_provider_relay(relay(second), None)
    assert not old.exists()
    assert second.settings_repository.get("sync.provider_relay_action") is None


def test_role_change_during_sync_is_rejected_until_worker_finishes(peers, monkeypatch):
    hub, _ = peers
    hub.set_provider_relay_role("collector")
    build = hub._build_provider_relay_snapshot

    def try_role_change(**kwargs):
        with pytest.raises(SyncError, match="already running"):
            hub.set_provider_relay_role("consumer")
        return build(**kwargs)

    monkeypatch.setattr(hub, "_build_provider_relay_snapshot", try_role_change)
    hub.sync_now(now=STAMP)
    assert hub.provider_relay_role() == "collector"
    assert hub.sync_status().last_error is None
    hub.set_provider_relay_role("consumer")
    assert hub.provider_relay_role() == "consumer"


def test_racing_handover_never_overwrites_the_new_publication(peers, monkeypatch):
    first, second = peers
    first.set_provider_relay_role("collector")
    first.sync_service.publish_provider_relay(relay(first), None)
    second.set_provider_relay_role("collector")
    successor = relay(first, at=STAMP + timedelta(minutes=1))
    replacement = encrypt_provider_relay(successor, None)
    encrypt = relay_service.encrypt_provider_relay

    def concurrent_publish(snapshot, passphrase):
        bundle = encrypt(snapshot, passphrase)
        (directory(first) / "provider.relay").write_bytes(replacement)
        return bundle

    monkeypatch.setattr(relay_service, "encrypt_provider_relay", concurrent_publish)
    with pytest.raises(SyncError, match="changed during sync"):
        second.sync_service.publish_provider_relay(relay(second), None)
    assert (directory(first) / "provider.relay").read_bytes() == replacement
    assert decrypt_provider_relay(replacement, None) == successor
    assert second.settings_repository.get("sync.provider_relay_action") == "claim"


@pytest.mark.parametrize("target", ["legacy", "stable", "archive"])
def test_handover_rejects_symlink_paths_without_touching_them(peers, monkeypatch, target):
    first, second = peers
    old = seed_legacy(first, relay(first))
    second.set_provider_relay_role("collector")
    if target == "stable":
        old = old.rename(old.with_name("provider.relay"))
    protected = old if target != "archive" else old.with_suffix(".retired")
    if target == "archive":
        protected.write_bytes(b"unrelated target")
    original = old.read_bytes()
    is_symlink = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda p: p == protected or is_symlink(p))
    with pytest.raises(SyncBundleError, match="invalid"):
        second.sync_service.publish_provider_relay(relay(second), None)
    assert old.read_bytes() == original
    if target == "archive":
        assert protected.read_bytes() == b"unrelated target"


def test_pending_handover_does_not_carry_into_a_different_folder(peers, tmp_path):
    _, hub = peers
    hub.set_provider_relay_role("collector")
    hub.configure_sync(tmp_path / "another-profile")
    assert hub.settings_repository.get("sync.provider_relay_action") is None


def test_selecting_the_same_role_preserves_transfer_status(peers):
    hub, _ = peers
    hub.set_provider_relay_role("collector")
    hub.sync_service.record_provider_relay_sync(
        at=STAMP, item_count=3, collector_device_id=hub.sync_service.device_id()
    )
    before = hub.sync_status(inspect_folder=False)
    assert hub.set_provider_relay_role("collector") == before
