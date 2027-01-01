"""Private source approval, shared review and automatic-sync setup controls."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.sync import FileSyncEngine, SyncSnapshot
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window
from personal_hub.ui.desktop.notes import HelpNote

pytestmark = pytest.mark.ui


def test_snapshot_list_shows_each_device_age_and_clears_on_mask_and_lock(
    qtbot, qapp, tmp_path, monkeypatch
):
    with build_hub_container(
        HubSettings(data_dir=tmp_path / "hub", default_timezone="America/Chicago")
    ) as container:
        hub = container.controller
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        controls = coordinator.device_sync_coordinator
        try:
            assert controls.snapshot_table.rowCount() == 1
            assert "No snapshot recorded" in controls.snapshot_table.item(0, 1).text()
            endpoint = tmp_path / "shared"
            stamp = datetime(2026, 12, 13, 18, tzinfo=UTC)
            passphrase = "test device snapshots passphrase"
            # One phone/PC shard is old; another device's clock is ahead.
            for device, generated in (
                ("b" * 32, stamp - timedelta(days=2)),
                ("c" * 32, stamp + timedelta(hours=1)),
            ):
                FileSyncEngine(endpoint, device_id=device).synchronize(
                    SyncSnapshot(
                        profile_id="test-profile", device_id=device, generated_at=generated
                    ),
                    passphrase,
                    now=generated,
                )
            hub.configure_sync(endpoint)
            hub.sync_now(passphrase, now=stamp)

            def disconnected():
                raise AssertionError("UI must only read saved sync metadata")

            monkeypatch.setattr(hub.sync_service, "endpoint", disconnected)
            controls.tick()
            controls._refresh_snapshot_table(hub.sync_status(inspect_folder=False), now=stamp)
            table = controls.snapshot_table
            assert table.rowCount() == 3
            assert table.item(0, 0).text().startswith("This PC\nID ")
            assert table.item(0, 1).text() == "2026-12-13\n12:00 CST"
            assert table.item(0, 2).text() == "Under 1 min ago"
            peers = {table.item(row, 0).text(): row for row in (1, 2)}
            old = peers["Device\nID " + "b" * 12]
            ahead = peers["Device\nID " + "c" * 12]
            assert table.item(old, 1).text() == "2026-12-11\n12:00 CST"
            assert table.item(old, 2).text() == "2d 0h ago"
            assert table.item(ahead, 2).text() == "Device clock\nahead"
            window.set_privacy_masked(True)
            assert table.rowCount() == 0
            controls.tick()
            assert table.rowCount() == 0
            window.set_privacy_masked(False)
            controls.tick()
            assert table.rowCount() == 3
            window.set_locked(True)
            assert table.rowCount() == 0
            controls.tick()
            assert table.rowCount() == 0
            window.set_locked(False)
            controls.tick()
            assert table.rowCount() == 3
        finally:
            coordinator.shutdown()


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
            notes = [note.text() for note in controls.panel.findChildren(HelpNote)]
            assert any("Not needed: Device registration" in text for text in notes)
        finally:
            coordinator.shutdown()


def test_daily_phone_upload_status_is_plain_and_hidden_when_private(
    qtbot, qapp, tmp_path, monkeypatch
):
    with build_hub_container(
        HubSettings(data_dir=tmp_path / "hub", default_timezone="America/Chicago")
    ) as container:
        hub = container.controller
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        controls = coordinator.device_sync_coordinator
        try:
            hub.settings_repository.set("sync.v2.enabled", True)

            def show(**upload):
                hub.settings_repository.set("sync.v2.progress", {"phone_uploads": upload})
                controls._refresh_connection_status()
                return controls.phone_upload_status.text()

            stamp = int(datetime(2027, 1, 2, 1, 30, tzinfo=UTC).timestamp())
            good = show(day="2027-01-01", updated_at=stamp, files=1)
            assert "2027-01-01, last changed 2027-01-01 19:30" in good
            assert "Everything uploaded so far was received." in good
            assert "earlier daily file is missing" in show(
                day="2027-01-03", updated_at=stamp, missing_earlier=True
            )
            assert "unfinished or damaged" in show(
                day="2027-01-03", updated_at=stamp, incomplete=True
            )
            assert show(day="2027-01-03", updated_at="x") == ""
            show(day="2027-01-01", updated_at=stamp)
            monkeypatch.setattr(controls, "private", lambda: True)
            controls._refresh_connection_status()
            assert controls.phone_upload_status.text() == ""
        finally:
            coordinator.shutdown()
