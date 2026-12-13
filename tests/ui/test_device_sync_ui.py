"""Private source approval, shared review and automatic-sync setup controls."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QLabel

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window

pytestmark = pytest.mark.ui


def test_history_categories_phone_permission_device_review_and_privacy(qtbot, qapp, tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Private phone", metric_ids=("steps",))
        )
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        controls = coordinator.device_sync_coordinator
        try:
            assert not hub.history_sync.selected()
            controls.categories["usage"].setChecked(True)
            assert "phone_usage" in hub.history_sync.selected()
            hub.phone_usage_repository.configure("phone", True)
            assert hub.phone_usage_repository.permission("phone")
            stamp = datetime(2026, 11, 30, 12, tzinfo=UTC)
            hub.screen_time_repository.save(
                ScreenTimeSession(app="private.exe", start=stamp, end=stamp + timedelta(minutes=1))
            )
            hub.phone_usage_repository.ingest(
                PhoneUsageBatch(
                    source_id="phone",
                    records=(
                        PhoneUsage(
                            record_id=uuid4(),
                            day=stamp.date(),
                            timezone="UTC",
                            app="org.private.reader",
                            duration_millis=60_000,
                            revision=1,
                        ),
                    ),
                )
            )
            controls.usage.start.setDate(QDate(stamp.date()))
            controls.usage.end.setDate(QDate(stamp.date()))
            controls.usage.refresh()
            assert controls.usage.table.rowCount() == 2
            window.set_privacy_masked(True)
            assert controls.usage.table.rowCount() == 0
            assert not hasattr(controls, "phone")
            assert not window.sync_passphrase_input.text()
            window.set_privacy_masked(False)
            controls.tick()
            assert "No registration" in controls.panel.findChildren(QLabel)[-1].text()
        finally:
            coordinator.shutdown()
