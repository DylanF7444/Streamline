"""Offline sync protection and actionable failure messages through the desktop UI."""

from threading import Event, Thread, get_ident

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window

pytestmark = pytest.mark.ui


def finish_sync(qtbot, coordinator):
    automation = coordinator.device_sync_coordinator.automation
    qtbot.waitUntil(lambda: not automation.thread.is_alive(), timeout=10_000)
    coordinator.device_sync_coordinator.tick()


def test_sync_protection_choice_and_passphrase_errors(qtbot, qapp, tmp_path):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    try:
        window.show_destination("Settings")
        window.sync_endpoint_input.setText(str(tmp_path / "shared"))
        window.sync_configure_button.click()
        assert window.sync_protection_combo.currentData() is True
        assert window.sync_passphrase_input.isEnabled()
        window.sync_button.click()
        finish_sync(qtbot, coordinator)
        assert "at least 12" in window.sync_status_label.text()
        window.sync_passphrase_input.setText("too short")
        window.sync_button.click()
        finish_sync(qtbot, coordinator)
        assert "at least 12" in window.sync_status_label.text()
        assert "Hub validation" not in window.sync_status_label.text()

        window.sync_protection_combo.setCurrentIndex(1)
        assert not container.controller.sync_status().passphrase_required
        assert not window.sync_passphrase_input.isEnabled()
        assert not window.sync_protection_notice.isHidden()
        window.sync_button.click()
        finish_sync(qtbot, coordinator)
        assert container.controller.sync_status().last_sync_at is not None
        assert container.controller.sync_status().last_error is None
        coordinator.render_all()
        assert window.sync_protection_combo.currentData() is False
        window.sync_protection_combo.setCurrentIndex(0)
        window.sync_passphrase_input.setText("long enough passphrase")
        window.sync_button.click()
        finish_sync(qtbot, coordinator)
        assert "uses no passphrase" in window.sync_status_label.text()
    finally:
        coordinator.shutdown()
        container.close()


def test_collector_handover_updates_role_control_and_can_switch_back(qtbot, qapp, tmp_path):
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "first")) as first,
        build_hub_container(HubSettings(data_dir=tmp_path / "second")) as second,
    ):
        for container, role in ((first, "collector"), (second, "consumer")):
            container.controller.configure_sync(tmp_path / "shared")
            container.controller.set_sync_passphrase_required(False)
            container.controller.set_provider_relay_role(role)
        first.controller.sync_now()
        second.controller.sync_now()
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(first, window, qapp)
        try:
            window.show_destination("Settings")
            assert window.sync_role_combo.currentData() == "collector"
            second.controller.set_provider_relay_role("collector")
            second.controller.sync_now()
            window.sync_button.click()
            finish_sync(qtbot, coordinator)
            assert first.controller.provider_relay_role() == "consumer"
            assert window.sync_role_combo.currentData() == "consumer"
            assert "Received" in window.settings_status_label.text()
            window.sync_role_combo.setCurrentIndex(window.sync_role_combo.findData("collector"))
            assert "takes over" in window.settings_status_label.text()
            assert first.controller.sync_status().relay_last_sync_at is None
            window.sync_button.click()
            finish_sync(qtbot, coordinator)
            assert window.sync_role_combo.currentData() == "collector"
            assert "Published" in window.settings_status_label.text()
            assert first.controller.sync_status().last_error is None
        finally:
            coordinator.shutdown()


@pytest.mark.parametrize("cancel", [None, "pause", "folder"])
def test_manual_sync_keeps_ui_responsive_and_rechecks_pause(
    qtbot, qapp, tmp_path, monkeypatch, cancel
):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        entered, release, expired = Event(), Event(), Event()
        main_thread = get_ident()
        original = hub.sync_now

        def slow_sync(passphrase, *, allowed):
            assert get_ident() != main_thread
            entered.set()
            if not release.wait(3):
                expired.set()
            return original(passphrase, allowed=allowed)

        monkeypatch.setattr(hub, "sync_now", slow_sync)
        try:
            window.show()
            window.show_destination("Settings")
            window.sync_passphrase_input.setText("not retained in the editor")
            window.sync_button.click()
            qtbot.waitUntil(entered.is_set)
            assert not expired.is_set()
            assert window.sync_passphrase_input.text() == ""
            worker = coordinator.device_sync_coordinator.automation.thread
            assert isinstance(worker, Thread) and worker.is_alive()
            window.sync_button.click()
            assert coordinator.device_sync_coordinator.automation.thread is worker
            assert window.show_destination("Tasks")
            if cancel == "pause":
                hub.set_network_paused(True)
            elif cancel == "folder":
                hub.configure_sync(tmp_path / "different-shared")
            release.set()
            qtbot.waitUntil(lambda: not worker.is_alive(), timeout=10_000)
            if cancel:
                assert hub.sync_status(inspect_folder=False).last_sync_at is None
                assert not (tmp_path / "shared" / ".personal-hub-sync").exists()
                if cancel == "pause":
                    hub.set_network_paused(False)
            coordinator.device_sync_coordinator.tick()
            assert not coordinator.device_sync_coordinator.manual_sync_pending
            assert (
                "failed safely" if cancel else "Sync complete"
            ) in window.settings_status_label.text()
        finally:
            release.set()
            coordinator.shutdown()
