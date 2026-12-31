"""Provider collector generations are causal; concurrent promotions need review."""

from datetime import UTC, datetime, timedelta

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.sync.relay_contracts import ProviderRelaySnapshot
from personal_hub.sync.service import SyncConfigurationError
from personal_hub.sync.v2.relay import ProviderRelay


def fixture(service, device, stamp):
    return ProviderRelaySnapshot(
        profile_id="synthetic-relay",
        collector_device_id=device,
        generated_at=stamp,
        expires_at=stamp + timedelta(days=1),
    )


def test_immutable_generations_keep_offline_promotions_in_conflict_until_explicit_resolution(
    tmp_path,
):
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "one")) as one,
        build_hub_container(HubSettings(data_dir=tmp_path / "two")) as two,
    ):
        hubs = [one.controller, two.controller]
        for index, hub in enumerate(hubs):
            hub.configure_sync(tmp_path / "shared")
            hub.set_sync_passphrase_required(False)
            hub.settings_repository.set("sync.profile_id", "synthetic-relay")
            hub.settings_repository.set("sync.v2.enabled", True)
            hub.settings_repository.set("sync.v2.incarnation", ("a" if index == 0 else "b") * 32)
        first, second = (hub.sync_service for hub in hubs)
        first.set_provider_relay_role("collector")
        second.set_provider_relay_role("consumer")
        a, b = (
            ProviderRelay(service, None, "synthetic-relay", allowed=lambda: True)
            for service in (first, second)
        )
        assert a.reconcile() == "collector"
        stamp = datetime(2026, 12, 31, tzinfo=UTC)
        old = fixture(first, first.device_id(), stamp)
        assert a.publish(old) == old
        assert b.reconcile() == "consumer" and b.read() == old
        before = {p: p.read_bytes() for p in (tmp_path / "shared").rglob("*.object")}
        # Both decisions use the same previously observed base, even though the
        # second writer sees the other's new claim when delivery catches up.
        first.resolve_provider_relay_here()
        second.set_provider_relay_role("collector")
        assert a.reconcile() == "collector"
        with pytest.raises(SyncConfigurationError, match="Competing"):
            b.reconcile()
        with pytest.raises(SyncConfigurationError, match="Competing"):
            a.reconcile()
        assert one.settings_repository.get("sync.v2.relay.conflict") is True
        assert all(path.read_bytes() == content for path, content in before.items())
        second.resolve_provider_relay_here()
        assert b.reconcile() == "collector"
        new = fixture(second, second.device_id(), stamp + timedelta(minutes=1))
        assert b.publish(new) == new
        assert a.reconcile() == "consumer" and a.read() == new
        assert all(path.read_bytes() == content for path, content in before.items())
        # Publication does not rewrite the v1 provider slot.
        assert not (tmp_path / "shared" / ".personal-hub-sync" / "provider.relay").exists()


def test_unchanged_provider_snapshots_do_not_add_files(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        hub.settings_repository.set("sync.profile_id", "synthetic-relay")
        hub.settings_repository.set("sync.v2.enabled", True)
        hub.settings_repository.set("sync.v2.incarnation", "a" * 32)
        service = hub.sync_service
        service.set_provider_relay_role("collector")

        def publish(snapshot):
            relay = ProviderRelay(service, None, "synthetic-relay", allowed=lambda: True)
            relay.reconcile()
            assert relay.publish(snapshot) == snapshot
            return len(list((tmp_path / "shared").rglob("*.object"))), relay

        def snapshot(age, **changes):
            stamp = datetime(2026, 12, 31, tzinfo=UTC) + age
            return ProviderRelaySnapshot(
                profile_id="synthetic-relay",
                collector_device_id=service.device_id(),
                generated_at=stamp,
                expires_at=stamp + timedelta(days=30),
                **changes,
            )

        first, _ = publish(snapshot(timedelta(0)))
        for minutes in (1, 30, 23 * 60):
            assert publish(snapshot(timedelta(minutes=minutes)))[0] == first
        # Changed content is published at once; unchanged content once a day.
        changed, _ = publish(snapshot(timedelta(hours=23), categories=("calendar",)))
        assert changed > first
        assert publish(snapshot(timedelta(hours=24), categories=("calendar",)))[0] == changed
        renewed, relay = publish(snapshot(timedelta(hours=47), categories=("calendar",)))
        assert renewed > changed
        assert relay.read() == snapshot(timedelta(hours=47), categories=("calendar",))
