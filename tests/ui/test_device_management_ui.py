"""Management controls preserve IDs, protect deletion, and clear private names."""

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.devices import REMOVED_PREFIX, device_name
from personal_hub.metrics.contracts import MetricSource
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window

pytestmark = pytest.mark.ui


def test_manage_names_summaries_removal_and_privacy(qtbot, qapp, tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            manager = coordinator.device_sync_coordinator.devices
            assert not manager.grab().isNull()
            manager.devices.setCurrentIndex(manager.devices.findData("phone"))
            manager.name.setText("My phone")
            manager.save_button.click()
            assert device_name(hub.settings_repository, "phone", "Phone") == "My phone"
            assert hub.metrics_repository.source("phone").source_id == "phone"
            manager.primary_button.click()
            assert hub.metrics_repository.primary("steps") == "phone"
            monkeypatch.setattr(manager, "confirm", lambda text: False)
            manager.remove_button.click()
            assert len(hub.metrics_repository.sources()) == 1
            window.set_privacy_masked(True)
            assert manager.devices.count() == 0
            assert not manager.name.text()
            assert not manager.details.text()
            assert not manager.isEnabled()
            window.set_privacy_masked(False)
            coordinator.device_sync_coordinator.tick()
            manager.devices.setCurrentIndex(manager.devices.findData("phone"))

            def mask_during_confirmation(text):
                window.set_privacy_masked(True)
                return True

            monkeypatch.setattr(manager, "confirm", mask_during_confirmation)
            manager.remove_button.click()
            assert len(hub.metrics_repository.sources()) == 1
            window.set_privacy_masked(False)
            coordinator.device_sync_coordinator.tick()
            manager.devices.setCurrentIndex(manager.devices.findData("phone"))
            monkeypatch.setattr(manager, "confirm", lambda text: True)
            manager.remove_button.click()
            assert not hub.metrics_repository.sources()
            assert hub.metrics_repository.source("phone").revoked
            assert not manager.remove_button.isEnabled()  # This PC remains.
        finally:
            coordinator.shutdown()


def test_remove_peer_retains_reconnect_control(qtbot, qapp, tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        peer = "b" * 32
        hub.settings_repository.set(REMOVED_PREFIX + peer, True)
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            manager = coordinator.device_sync_coordinator.devices
            manager.devices.setCurrentIndex(manager.devices.findData(peer))
            assert not manager.receive.isChecked()
            manager.receive.setChecked(True)
            manager.save_button.click()
            assert hub.settings_repository.get(REMOVED_PREFIX + peer) is False
            monkeypatch.setattr(manager, "confirm", lambda text: True)
            manager.remove_button.click()
            assert hub.settings_repository.get(REMOVED_PREFIX + peer) is True
            assert manager.devices.currentData() == peer
            assert not manager.receive.isChecked()
            hub.metrics_repository.enroll(
                MetricSource(source_id=peer, name="Phone", metric_ids=("steps",))
            )
            manager.refresh()
            manager.remove_button.click()
            assert not hub.metrics_repository.sources()
            assert hub.settings_repository.get(REMOVED_PREFIX + peer) is True
        finally:
            coordinator.shutdown()


def test_hide_device_keeps_history_and_imports(qtbot, qapp, tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        peer = "b" * 32
        hub.settings_repository.set(REMOVED_PREFIX + peer, False)
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            manager = coordinator.device_sync_coordinator.devices
            assert not manager.hide_button.isEnabled()  # This PC stays listed.
            for identity in (peer, "phone"):
                manager.devices.setCurrentIndex(manager.devices.findData(identity))
                manager.hide_button.click()
                assert manager.devices.findData(identity) == -1
            assert manager.devices.count() == 1
            assert hub.settings_repository.get(REMOVED_PREFIX + peer) is False
            assert hub.metrics_repository.source("phone").revoked is False
            manager.show_hidden.setChecked(True)
            assert manager.devices.count() == 3
            manager.devices.setCurrentIndex(manager.devices.findData(peer))
            assert manager.hide_button.text() == "Show in this list"
            manager.hide_button.click()
            manager.show_hidden.setChecked(False)
            assert manager.devices.findData(peer) >= 0
            assert manager.devices.findData("phone") == -1
        finally:
            coordinator.shutdown()
