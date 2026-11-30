from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QMessageBox, QVBoxLayout, QWidget

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.ui.desktop.metrics_page import MetricsActionStatus, MetricsPage


def test_status_relayout_is_cancelled_when_widget_is_deleted(qapp):
    status = MetricsActionStatus()
    status.setText("Cloud relay status")
    status.changeEvent(QEvent(QEvent.Type.FontChange))
    assert status._fit_timer.isActive()
    status.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


def test_cloud_setup_status_privacy_lock_and_disconnect(qtbot, tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "pc")) as container:
        controller = container.controller
        repo = controller.metrics_repository
        repo.enroll(MetricSource(source_id="phone", name="Phone", metric_ids=("steps",)))
        view = MetricsPage()
        qtbot.addWidget(view)
        daily = QWidget()
        qtbot.addWidget(daily)
        QVBoxLayout(daily)
        view.bind(controller, daily)
        view.refresh_devices(select_source="phone")
        relay = controller.metrics_cloud_relay
        submitted = []
        monkeypatch.setattr(relay, "submit", lambda *args: submitted.append(args))
        monkeypatch.setattr(view, "confirm", lambda *args: QMessageBox.StandardButton.Yes)
        answers = iter(("https://relay.example.com", "a" * 43))
        monkeypatch.setattr(view, "ask", lambda *args, **kwargs: next(answers))
        view.connect_cloud()
        assert submitted == [("provision", "phone", "https://relay.example.com", "a" * 43)]
        assert "Connecting relay" in view.status.text()
        view.poll_cloud()
        assert submitted[-1] == ("poll",)
        view.disconnect_cloud()
        assert submitted[-1] == ("disconnect", "phone")
        view.cloud_pairing.setPlainText("private cloud key")
        view.cloud_status.setText("private status")
        relay.pairing = "private cloud key"
        view.set_state(private=True, locked=False)
        assert not view.cloud_pairing.toPlainText()
        assert not view.cloud_status.text()
        assert relay.pairing == ""
        assert relay.presentation_hidden
        view.set_state(private=True, locked=True)
        assert relay.unavailable()
        assert not view.tabs.isEnabled()
        view.set_state(private=False, locked=False)
        assert not relay.unavailable()


def test_cloud_decline_and_cancel_have_no_network_authority(qtbot, tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "pc")) as container:
        controller = container.controller
        controller.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        view = MetricsPage()
        qtbot.addWidget(view)
        view.controller = controller
        view.receiver = controller.metrics_receiver
        view.refresh_devices(select_source="phone")
        monkeypatch.setattr(
            controller.metrics_cloud_relay,
            "submit",
            lambda *args: (_ for _ in ()).throw(AssertionError("unexpected network work")),
        )
        monkeypatch.setattr(view, "confirm", lambda *args: QMessageBox.StandardButton.No)
        view.connect_cloud()
        monkeypatch.setattr(view, "confirm", lambda *args: QMessageBox.StandardButton.Yes)
        monkeypatch.setattr(view, "ask", lambda *args: None)
        view.connect_cloud()
