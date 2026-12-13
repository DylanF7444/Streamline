import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.ui.desktop.metrics_page import MetricsActionStatus


def test_status_relayout_is_cancelled_when_widget_is_deleted(qapp):
    status = MetricsActionStatus()
    status.setText("Cloud relay status")
    status.changeEvent(QEvent(QEvent.Type.FontChange))
    assert status._fit_timer.isActive()
    status.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


def test_retired_cloud_automatic_setting_does_not_start_transport(tmp_path, monkeypatch):
    from personal_hub.cloud_relay.service import CloudRelayService

    settings = HubSettings(data_dir=tmp_path / "pc")
    with build_hub_container(settings) as container:
        container.settings_repository.set("cloud_relay.automatic", True)
    monkeypatch.setattr(
        CloudRelayService, "start", lambda self: pytest.fail("Retired relay started")
    )
    with build_hub_container(settings) as container:
        assert container.controller.metrics_cloud_relay is not None
