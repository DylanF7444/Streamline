"""Companion grants remain explicit and private across desktop UI transitions."""

from PySide6.QtWidgets import QCheckBox, QDialog

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.ui.desktop.metrics_page import MetricsPage


def test_companion_dialog_saves_independent_grants_and_masking_blocks_access(
    qtbot, tmp_path, monkeypatch
):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        view = MetricsPage()
        qtbot.addWidget(view)
        view.controller = hub
        view.refresh_devices()
        view.devices.selectRow(0)
        assert view.mobile_button.isEnabled()

        def approve(dialog):
            boxes = dialog.findChildren(QCheckBox)
            assert len(boxes) == 2
            assert not any(box.isChecked() for box in boxes)
            boxes[0].setChecked(True)
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(QDialog, "exec", approve)
        view.mobile_permissions()
        assert hub.mobile_workspace.permissions("phone") == {"read": True, "capture": False}
        view.set_state(private=True, locked=False)
        assert hub.mobile_workspace.hidden
        assert not view.mobile_button.isEnabled()
        monkeypatch.setattr(view, "refresh", lambda: None)
        view.set_state(private=False, locked=False)
        assert not hub.mobile_workspace.hidden
        assert hub.mobile_workspace.permissions("phone")["read"]
