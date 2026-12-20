"""Device management persists locally without changing original identities."""

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.devices import REMOVED_PREFIX, device_name, rename_device
from personal_hub.sync import FileSyncEngine


def test_names_are_local_bounded_and_persistent(tmp_path):
    settings = HubSettings(data_dir=tmp_path / "hub")
    identity = "Phone-" + "x" * 120
    with build_hub_container(settings) as container:
        repo = container.controller.settings_repository
        rename_device(repo, identity, "  My phone  ")
        assert device_name(repo, identity, "Phone") == "My phone"
        for name in (" ", "x" * 121, "line\nbreak"):
            with pytest.raises(ValueError):
                rename_device(repo, identity, name)
    with build_hub_container(settings) as container:
        assert (
            device_name(container.controller.settings_repository, identity, "Phone") == "My phone"
        )


def test_removed_peer_is_skipped_and_can_be_reconnected(tmp_path):
    folder = tmp_path / "shared"
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "peer")) as peer_container,
        build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container,
    ):
        peer_hub, hub = peer_container.controller, container.controller
        for controller in (peer_hub, hub):
            controller.configure_sync(folder)
            controller.set_sync_passphrase_required(False)
        original = peer_hub.create_task(title="Original task")
        peer_hub.sync_now()
        hub.sync_now()
        peer = peer_hub.sync_service.device_id()
        hub.settings_repository.set(REMOVED_PREFIX + peer, True)
        rename_device(hub.settings_repository, peer, "Private laptop name")
        later = peer_hub.create_task(title="Later task")
        peer_hub.sync_now()
        result = hub.sync_now()
        assert result.remote_device_count == 0
        assert hub.get_task(str(original.task_id)) is not None
        assert hub.get_task(str(later.task_id)) is None
        assert FileSyncEngine(folder, device_id=peer).shard_path.exists()
        hub.settings_repository.set(REMOVED_PREFIX + peer, False)
        result = hub.sync_now()
        assert result.remote_device_count == 1
        assert hub.get_task(str(later.task_id)) is not None
        peer_hub.sync_now()
        assert device_name(peer_hub.settings_repository, peer, "Default") == "Default"
