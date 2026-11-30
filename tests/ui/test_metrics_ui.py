from datetime import UTC, datetime

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialogButtonBox, QMessageBox

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import (
    Measurement,
    MeasurementBatch,
    MetricDefinition,
    MetricSource,
)
from personal_hub.metrics.receiver import ReceiverStartError
from personal_hub.storage.secrets import DeterministicTestCipher, HubSecretVault
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window
from personal_hub.ui.desktop.metrics_page import MetricPermissionsDialog, MetricsPage


def test_metrics_navigation_privacy_and_listener_lock(qapp, qtbot, tmp_path):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    container.controller.metrics_receiver.vault = HubSecretVault(
        container.settings, cipher=DeterministicTestCipher()
    )
    try:
        window.show_destination("Metrics")
        assert window.workspace_mode == "Logging"
        view = window.metrics_page
        repo = container.controller.metrics_repository
        repo.define(
            MetricDefinition(metric_id="private", name="Private temperature", unit="celsius")
        )
        repo.enroll(
            MetricSource(source_id="sensor", name="Private source", metric_ids=("private",))
        )
        repo.ingest(
            MeasurementBatch(
                source_id="sensor",
                records=(
                    Measurement(
                        record_id="test",
                        metric_id="private",
                        revision=1,
                        value=23.5,
                        unit="celsius",
                        start=datetime.now(UTC),
                    ),
                ),
            )
        )
        view.refresh()
        assert view.devices.item(0, 5).text() != "Never"
        view.metric_choice.setCurrentIndex(view.metric_choice.findData("private"))
        assert "23.5" in view.summary.text()
        view.save_card(True)
        assert "23.5" in view.daily_label.toPlainText()
        view.receiver.start("127.0.0.1", 0)
        window.set_privacy_masked(True)
        assert not view.summary.text() and not view.values.toPlainText()
        assert view.metric_choice.count() == 0
        assert not view.daily_label.toPlainText()
        window.set_locked(True)
        assert view.receiver.thread is None
        window.set_privacy_masked(False)
        assert not view.summary.text()
        window.set_locked(False)
        assert view.metric_choice.count() > 0
    finally:
        coordinator.shutdown()
        container.close()


def test_metric_checklist_labels_keyboard_and_selection_bounds(qtbot):
    definitions = [
        MetricDefinition(metric_id=f"metric_{index}", name=f"Reading {index}", unit="celsius")
        for index in range(65)
    ]
    dialog = MetricPermissionsDialog(definitions, ())
    qtbot.addWidget(dialog)
    dialog.show()
    save = dialog.buttons.button(QDialogButtonBox.StandardButton.Save)
    assert not save.isEnabled()
    assert "Reading 0 (celsius)" in dialog.metrics.item(0).text()
    assert "Metric ID: metric_0" in dialog.metrics.item(0).text()
    dialog.metrics.setCurrentRow(0)
    dialog.metrics.setFocus()
    qtbot.keyClick(dialog.metrics, Qt.Key.Key_Space)
    assert dialog.selected_metrics() == ("metric_0",)
    assert save.isEnabled()
    for index in range(1, 65):
        dialog.metrics.item(index).setCheckState(Qt.CheckState.Checked)
    assert not save.isEnabled()
    dialog.metrics.item(64).setCheckState(Qt.CheckState.Unchecked)
    assert save.isEnabled()


@pytest.mark.parametrize("editing", [False, True])
@pytest.mark.parametrize("cancel", [False, True])
def test_metric_permissions_checklist_persistence(qtbot, tmp_path, monkeypatch, editing, cancel):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    view = MetricsPage()
    qtbot.addWidget(view)
    repo = container.controller.metrics_repository
    repo.define(MetricDefinition(metric_id="temperature", name="Temperature", unit="celsius"))
    if editing:
        repo.enroll(MetricSource(source_id="phone", name="Phone", metric_ids=("temperature",)))
    else:
        answers = iter(("Phone", "phone"))
        monkeypatch.setattr(view, "ask", lambda *args: next(answers))
    view.controller = container.controller
    view.refresh_devices()

    def choose(dialog):
        assert dialog.selected_metrics() == (("temperature",) if editing else ("steps",))
        assert dialog.metrics.count() == 2
        for index in range(dialog.metrics.count()):
            dialog.metrics.item(index).setCheckState(Qt.CheckState.Checked)
        button = (
            QDialogButtonBox.StandardButton.Cancel
            if cancel
            else QDialogButtonBox.StandardButton.Save
        )
        dialog.buttons.button(button).click()
        return dialog.result()

    monkeypatch.setattr(MetricPermissionsDialog, "exec", choose)
    try:
        view.permissions() if editing else view.enroll()
        source = repo.source("phone")
        if cancel:
            if editing:
                assert source.metric_ids == ("temperature",)
            else:
                assert source is None
        else:
            assert source.metric_ids == ("steps", "temperature")
        assert not view.dialogs
    finally:
        container.close()


def test_metric_checklist_closes_on_privacy_mask(qtbot, tmp_path):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    view = MetricsPage()
    qtbot.addWidget(view)
    view.controller = container.controller
    try:
        QTimer.singleShot(0, lambda: view.set_state(private=True, locked=False))
        assert view.choose_metrics(("steps",)) is None
        assert not view.dialogs
        assert view.private
    finally:
        container.close()


def test_device_list_identity_filter_selection_and_actions(qapp, qtbot, tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            hub = container.controller
            repo = hub.metrics_repository
            for identifier in ("phone-counting", "phone-health", "old-phone"):
                repo.enroll(MetricSource(source_id=identifier, name="Phone", metric_ids=("steps",)))
            repo.revoke("old-phone")
            hub.location_repository.configure("phone-health", enabled=True, retention_days=30)
            view = window.metrics_page
            window.show_destination("Metrics")
            view.tabs.setCurrentIndex(1)
            view.refresh()
            assert view.devices.rowCount() == 3
            assert "2 approved" in view.device_count.text()
            assert view.devices.item(0, 1).text() == "old-phone"
            assert view.devices.item(0, 2).text() == "Revoked"
            assert view.devices.item(0, 5).text() == "Never"
            assert not view.revoke_button.isEnabled()
            assert not view.pair_button.isEnabled()
            assert not view.permissions_button.isEnabled()

            view.devices.selectRow(2)
            assert view.selected_device_id() == "phone-health"
            assert view.devices.item(2, 3).text() == "Steps"
            assert view.devices.item(2, 4).text() == "Allowed"
            assert "Location retention: 30 days" in view.device_status.text()
            view.copy_device_button.click()
            assert qapp.clipboard().text() == "phone-health"
            view.refresh()
            assert view.selected_device_id() == "phone-health"
            repo.enroll(MetricSource(source_id="new-phone", name="A phone", metric_ids=("steps",)))
            view.refresh()
            assert view.selected_device_id() == "phone-health"
            selected = []
            monkeypatch.setattr(view, "choose_metrics", lambda current: ("steps",))
            monkeypatch.setattr(
                repo, "update_permissions", lambda sid, metrics: selected.append(sid)
            )
            view.permissions_button.click()
            assert selected == ["phone-health"]
            monkeypatch.setattr(view.receiver, "status", "Receiving")
            monkeypatch.setattr(view.receiver, "enrollment", lambda sid: f"pair:{sid}")
            view.refresh_devices()
            assert view.pair_button.isEnabled()
            view.pair_button.click()
            assert view.pairing.toPlainText() == "pair:phone-health"

            view.travel_button.click()
            assert view.tabs.currentWidget() is view.travel
            assert view.travel.source.currentData() == "phone-health"
            view.tabs.setCurrentIndex(1)
            view.pairing.setPlainText("private pairing string")
            view.device_search.setText("counting")
            assert view.devices.rowCount() == 1
            assert view.selected_device_id() == "phone-counting"
            assert not view.pairing.toPlainText()
            view.revoke_button.click()
            assert repo.source("phone-counting").revoked
            assert view.selected_device_id() == "phone-counting"
            assert view.devices.item(0, 2).text() == "Revoked"
            assert not view.pair_button.isEnabled()
            view.device_search.setText("no-such-device")
            assert view.devices.rowCount() == 0
            assert view.selected_device_id() is None
            assert "No matching sources" in view.device_count.text()
            assert not view.export_button.isEnabled()
            assert not view.copy_device_button.isEnabled()
            assert not view.device_status.text()
            view.device_search.clear()
            assert view.devices.rowCount() == 4
            window.set_privacy_masked(True)
            assert view.devices.rowCount() == 0
            assert not view.device_count.text()
            assert not view.device_search.text()
            assert view._selected_device_id is None
            window.set_privacy_masked(False)
            assert view.devices.rowCount() == 4
        finally:
            coordinator.shutdown()


def test_delete_device_confirmation_identity_and_empty_list(qapp, qtbot, tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            hub = container.controller
            repo = hub.metrics_repository
            for identifier in ("phone-a", "phone-b"):
                repo.enroll(MetricSource(source_id=identifier, name="Phone", metric_ids=("steps",)))
            repo.revoke("phone-b")
            view = window.metrics_page
            window.show_destination("Metrics")
            view.refresh()
            view.devices.selectRow(1)
            assert view.delete_device_button.isEnabled()
            assert not view.revoke_button.isEnabled()
            confirmations = []

            def cancel(title, text):
                confirmations.append(text)
                return QMessageBox.StandardButton.No

            monkeypatch.setattr(view, "confirm", cancel)
            view.delete_device_button.click()
            assert "phone-b" in confirmations[0] and "0 metric records" in confirmations[0]
            assert len(repo.sources()) == 2
            assert view.selected_device_id() == "phone-b"
            monkeypatch.setattr(view, "confirm", lambda *args: QMessageBox.StandardButton.Yes)
            view.pairing.setPlainText("private pairing string")
            view.delete_device_button.click()
            assert [source.source_id for source in repo.sources()] == ["phone-a"]
            assert view.devices.rowCount() == 1
            assert view.selected_device_id() == "phone-a"
            assert not view.pairing.toPlainText()
            assert view.travel.source.findData("phone-b") == -1
            assert "deleted from this PC" in view.status.text()
            view.delete_device_button.click()
            assert not repo.sources() and view.devices.rowCount() == 0
            assert not view.delete_device_button.isEnabled()
            assert not view.device_status.text()
            assert not view.travel.records
        finally:
            coordinator.shutdown()


def test_device_delete_is_canceled_by_privacy_mask(qtbot, tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        view = MetricsPage()
        qtbot.addWidget(view)
        view.controller = container.controller
        repo = container.controller.metrics_repository
        repo.enroll(MetricSource(source_id="phone", name="Phone", metric_ids=("steps",)))
        view.refresh_devices()
        QTimer.singleShot(0, lambda: view.set_state(private=True, locked=False))
        view.delete_device()
        assert len(repo.sources()) == 1
        assert not repo.source("phone").revoked
        assert not view.dialogs


def test_lan_address_selection_and_start_failure_guidance(qapp, qtbot, tmp_path, monkeypatch):
    import personal_hub.ui.desktop.metrics_page as metrics_page

    addresses = [("Wi-Fi", "192.168.1.20"), ("Ethernet", "10.0.0.8")]
    monkeypatch.setattr(metrics_page, "local_receiver_interfaces", lambda: addresses)
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            view = window.metrics_page
            receiver = view.receiver
            receiver.vault = HubSecretVault(container.settings, cipher=DeterministicTestCipher())
            container.controller.metrics_repository.enroll(
                MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
            )
            view.refresh()
            assert view.host.text() == "127.0.0.1"
            assert "Wi-Fi" in view.network_interface.itemText(1)
            view.network_interface.setCurrentIndex(1)
            view.network_interface.activated.emit(1)
            assert view.host.text() == "192.168.1.20"
            assert receiver.thread is None  # Choosing an interface never starts networking.
            addresses.clear()
            view.refresh_network_interfaces()
            assert view.network_interface.count() == 1
            assert view.host.text() == "192.168.1.20"  # Manual input stays available.

            view.host.setText("127.0.0.1")
            receiver.start("127.0.0.1", 0)
            view.safe(view.pair)
            assert "works only on this PC" in view.status.text()
            assert view.pairing.toPlainText()
            receiver.stop()

            def fail(*args):
                raise ReceiverStartError(
                    "The receiving port is already in use. Choose another port."
                )

            monkeypatch.setattr(receiver, "start", fail)
            view.want_receiver = True
            view.safe(view.start_receiver)
            assert "port is already in use" in view.status.text()
            assert view.receiver_state.text() == "LAN receiver: Disabled"
            assert not view.pairing.toPlainText() and not view.want_receiver
            assert not view.pair_button.isEnabled()
        finally:
            coordinator.shutdown()


def test_lan_picker_lists_only_active_private_interfaces(monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtNetwork import QHostAddress, QNetworkInterface

    from personal_hub.ui.desktop.metrics_page import local_receiver_interfaces

    up = QNetworkInterface.InterfaceFlag.IsUp
    loopback = QNetworkInterface.InterfaceFlag.IsLoopBack

    def interface(name, flags, addresses):
        return SimpleNamespace(
            flags=lambda: flags,
            humanReadableName=lambda: name,
            addressEntries=lambda: [
                SimpleNamespace(ip=lambda address=address: QHostAddress(address))
                for address in addresses
            ],
        )

    monkeypatch.setattr(
        QNetworkInterface,
        "allInterfaces",
        lambda: [
            interface("Wi-Fi", up, ["192.168.1.20", "192.168.1.20", "fe80::1"]),
            interface("Ethernet", up, ["10.0.0.8"]),
            interface("Offline", QNetworkInterface.InterfaceFlag(0), ["10.0.0.9"]),
            interface("Loopback", up | loopback, ["127.0.0.1"]),
            interface("Other", up, ["8.8.8.8", "169.254.1.2", "0.0.0.0"]),
        ],
    )
    assert local_receiver_interfaces() == [("Ethernet", "10.0.0.8"), ("Wi-Fi", "192.168.1.20")]


def test_receiver_startup_survives_restart_and_respects_pause_lock_and_stop(qapp, qtbot, tmp_path):
    settings = HubSettings(data_dir=tmp_path / "hub")
    port = None
    for launch in range(3):
        with build_hub_container(settings) as container:
            window = create_main_window(close_to_tray=False)
            qtbot.addWidget(window)
            coordinator = HubDesktopCoordinator(container, window, qapp)
            view = window.metrics_page
            view.receiver.vault = HubSecretVault(settings, cipher=DeterministicTestCipher())
            try:
                assert view.receiver_startup.isChecked() == (launch == 1)
                if launch == 0:
                    view.port.setMinimum(0)  # Isolated test uses an available ephemeral port.
                    view.port.setValue(0)
                    view.receiver_startup.setChecked(True)
                    assert view.receiver.status == "Receiving"
                    port = view.receiver.port
                    assert container.settings_repository.get("metrics.port") == port
                    window.set_locked(True)
                    view.tick()
                    assert view.receiver.thread is None
                    assert view.receiver_startup.isChecked()
                    window.set_locked(False)
                    view.tick()
                    assert view.receiver.status == "Receiving"
                elif launch == 1:
                    container.controller.set_network_paused(True)
                    view.tick()
                    assert view.receiver.thread is None
                    container.controller.set_network_paused(False)
                    view.tick()
                    assert view.receiver.status == "Receiving"
                    assert view.receiver.port == port
                    view.stop_receiver()
                    assert not view.receiver_startup.isChecked()
                    assert not container.settings_repository.get("metrics.receiver_startup")
                    view.tick()
                    assert view.receiver.thread is None
                else:
                    view.tick()
                    assert not view.want_receiver and view.receiver.thread is None
            finally:
                coordinator.shutdown()
