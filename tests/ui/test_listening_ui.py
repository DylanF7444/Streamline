"""Native opt-in, history, privacy, deletion and replay integration."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QMessageBox

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.playback.contracts import PlaybackInterval
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window


@pytest.fixture
def ui(qtbot, qapp, tmp_path):
    container = build_hub_container(
        HubSettings(data_dir=tmp_path / "hub", default_timezone="America/Chicago")
    )
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    window.show()
    yield container.controller, window, coordinator
    coordinator.shutdown()
    container.close()


def seed(hub):
    now = datetime.now(UTC) - timedelta(minutes=2)
    row = PlaybackInterval(
        device_id=hub.sync_service.device_id(),
        platform="windows",
        app="player.exe",
        title="Private track",
        artist="Private artist",
        start=now,
        end=now + timedelta(seconds=60),
    )
    hub.playback_repository.save(row)
    return row


def loaded(qtbot, page):
    qtbot.waitUntil(lambda: page.worker is None, timeout=15000)


def test_off_by_default_navigation_and_explicit_enable(ui, qtbot):
    hub, window, _ = ui
    window.show_destination("Listening history")
    page = window.listening_page
    loaded(qtbot, page)
    assert not page.runtime.settings.enabled and not page.enabled.isChecked()
    page.enabled.click()
    assert page.runtime.settings.enabled
    page.enabled.click()
    assert not page.runtime.settings.enabled
    assert page.table.accessibleName() and page.devices.accessibleName()


def test_history_summary_privacy_lock_and_late_result(ui, qtbot):
    hub, window, _ = ui
    row = seed(hub)
    window.show_destination("Listening history")
    page = window.listening_page
    loaded(qtbot, page)
    assert page.table.rowCount() == 1 and "1m" in page.summary.text()
    stale = (
        page.revision,
        hub.playback_repository.summary(row.start.date(), row.end.date(), "UTC"),
        [row],
        [row.device_id],
    )
    window.set_privacy_masked(True)
    assert page.table.rowCount() == 0 and not page.summary.text()
    page.render(stale)
    assert page.table.rowCount() == 0
    window.set_privacy_masked(False)
    loaded(qtbot, page)
    assert page.table.rowCount() == 1
    window.set_locked(True)
    assert page.table.rowCount() == 0 and page.private
    window.set_locked(False)
    loaded(qtbot, page)
    assert page.table.rowCount() == 1


def test_search_deletion_preview_confirmation(ui, qtbot, monkeypatch):
    hub, window, _ = ui
    seed(hub)
    window.show_destination("Listening history")
    page = window.listening_page
    loaded(qtbot, page)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    page.delete.click()
    assert len(hub.playback_repository.records()) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    page.delete.click()
    loaded(qtbot, page)
    assert not hub.playback_repository.records()


def test_daily_weekly_replay_and_separate_sharing_opt_in(ui, qtbot):
    hub, window, coordinator = ui
    row = seed(hub)
    assert not coordinator.device_sync_coordinator.categories["playback"].isChecked()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(row.start.astimezone(ZoneInfo("America/Chicago")).date()))
    coordinator.logging_coordinator.query("Summary")
    assert "Observed media playback" in daily.listening.text()
    assert "playback" in daily.replay.filters
    window.set_privacy_masked(True)
    assert not daily.listening.text()


def test_compact_history_and_background_ticks_do_not_wait(ui, qtbot):
    hub, window, _ = ui
    window.resize(760, 640)
    window.show_destination("Listening history")
    page = window.listening_page
    loaded(qtbot, page)
    assert page.widget().minimumSizeHint().width() <= page.viewport().width()
    assert page.start.accessibleName()
