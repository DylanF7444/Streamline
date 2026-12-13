"""Shared-folder setup does not grant the retired paired desktop workspace access."""

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.ui.desktop.metrics_page import MetricsPage


def test_shared_folder_ui_leaves_desktop_workspace_grants_off(qtbot, tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        view = MetricsPage()
        qtbot.addWidget(view)
        view.controller = hub
        assert not hasattr(view, "mobile_button")
        assert hub.mobile_workspace.permissions("phone") == {"read": False, "capture": False}
        view.set_state(private=True, locked=False)
        assert hub.mobile_workspace.hidden
        assert not view.folder_status.text()
