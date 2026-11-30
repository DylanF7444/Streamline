"""Screen time controls, privacy, date review and saved local preferences."""

from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QMessageBox

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.screen_time.collector import Observation, WindowsObserver
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window

pytestmark = pytest.mark.ui


@pytest.fixture
def ui(qtbot, qapp, tmp_path, monkeypatch, request):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    choices = getattr(request, "param", {"apps": False, "sites": False})
    for kind, key in (("apps", "screen_time.settings"), ("sites", "browser_time.settings")):
        if choices[kind] is not None:
            container.settings_repository.set(key, {"start_on_open": choices[kind]})
    monkeypatch.setattr(WindowsObserver, "sample", lambda self: Observation("editor.exe"))
    monkeypatch.setattr(WindowsObserver, "supported", True)
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    view = window.screen_time_page
    view.observer.sample = lambda: Observation("editor.exe")
    view.observer.supported = True
    yield container.controller, window, view
    coordinator.shutdown()
    container.close()


def test_navigation_consent_settings_rules_and_mask(ui):
    hub, window, view = ui
    window.show_destination("Screen time")
    assert window.workspace_mode == "Logging"
    assert not view.recorder.running
    view.toggle.click()
    assert view.recorder.running
    view.tray_action.trigger()
    assert not view.recorder.running
    view.exclusions.setText("SECRET.exe")
    view.card.setChecked(True)
    view.save.click()
    assert view.recorder.settings.excluded_apps == ("secret.exe",)
    view.rule_app.setText("editor.exe")
    view.rule_name.setText("My editor")
    view.rule_category.setCurrentText("Writing")
    view.rule_save.click()
    assert (
        hub.settings_repository.get("screen_time.settings")["rules"]["editor.exe"]["category"]
        == "Writing"
    )
    window.set_privacy_masked(True)
    assert view.apps.rowCount() == 0
    assert not view.daily_label.text()
    assert not view.exclusions.text()
    window.set_privacy_masked(False)
    assert view.exclusions.text() == "secret.exe"


def test_review_delete_and_restore_pause(ui, tmp_path, monkeypatch):
    hub, window, view = ui
    start = datetime(2026, 11, 9, 12, tzinfo=UTC)
    hub.screen_time_repository.save(
        ScreenTimeSession(app="editor.exe", start=start, end=start + timedelta(minutes=10))
    )
    view.start_date.setDate(QDate(2026, 11, 9))
    view.end_date.setDate(QDate(2026, 11, 9))
    view.refresh()
    assert "10m" in view.total.text()
    assert view.apps.rowCount() == 1
    backup = hub.backup_database(tmp_path / "backup.db")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    view.delete.click()
    assert not hub.screen_time_repository.records()
    view.recorder.running = True
    hub.restore_database(backup)
    assert not view.recorder.running


def test_lock_blocks_native_sampling_and_failure_pauses(ui, monkeypatch):
    hub, window, view = ui
    view.recorder.running = True
    window.set_locked(True)

    def fail_sample():
        raise AssertionError("Locked windows must not sample foreground apps")

    monkeypatch.setattr(view.observer, "sample", fail_sample)
    view.tick()
    assert view.recorder.running
    window.set_locked(False)

    def unavailable():
        raise OSError("private details that must not reach the UI")

    monkeypatch.setattr(view.observer, "sample", unavailable)
    view.tick()
    assert not view.recorder.running
    assert "private details" not in view.status.text()
    window.set_locked(True)
    view.toggle_recording()
    assert not view.recorder.running


def test_background_indicator_and_independent_controls(ui):
    hub, window, page = ui
    page.timer.stop()
    page.toggle_recording()
    assert "Waiting" in page.indicator.app_status.text()
    page.recorder.observe(
        Observation("editor.exe"), now=datetime(2026, 11, 10, tzinfo=UTC), monotonic=0
    )
    page.recorder.observe(
        Observation("editor.exe"),
        now=datetime(2026, 11, 10, tzinfo=UTC) + timedelta(seconds=5),
        monotonic=5,
    )
    page.indicator.update()
    assert "Recording" in page.indicator.app_status.text()
    assert "Last saved" in page.indicator.app_status.text()
    assert "editor.exe" not in page.indicator.app_status.text()
    page.indicator.browser_action.trigger()
    assert page.browser.runtime.running
    page.tray_action.trigger()
    assert not page.recorder.running
    assert page.browser.runtime.running
    window.set_privacy_masked(True)
    assert "Last saved" not in page.indicator.app_status.text()
    window.set_locked(True)
    assert "Locked" in page.indicator.app_status.text()
    assert not page.indicator.browser_action.isEnabled()
    assert not page.browser.runtime.running
    window.set_locked(False)
    window.set_privacy_masked(False)
    page.indicator.open_action.trigger()
    assert window.active_destination == "Screen time"


def test_storage_error_revokes_browser_lease_and_shows_tray_error(ui, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    hub, window, page = ui
    page.timer.stop()
    page.toggle_recording()
    page.browser.toggle_recording()
    page.browser.runtime.tick(Observation("chrome.exe"))
    assert (page.browser.runtime.root / "lease.json").exists()

    def fail(*args, **kwargs):
        raise SQLAlchemyError("private database detail")

    monkeypatch.setattr(hub.screen_time_repository, "summary", fail)
    page.refresh()
    assert not page.recorder.running
    assert not page.browser.runtime.running
    assert not (page.browser.runtime.root / "lease.json").exists()
    assert page.recorder.state == "error"
    assert "History unavailable" in page.indicator.app_status.text()
    assert "private" not in page.indicator.app_status.text()


@pytest.mark.parametrize(
    "ui, apps, sites",
    [
        ({"apps": None, "sites": None}, True, True),
        ({"apps": False, "sites": False}, False, False),
        ({"apps": True, "sites": False}, True, False),
    ],
    indirect=["ui"],
)
def test_startup_defaults_saved_opt_out_and_independent_immediate_preferences(ui, apps, sites):
    hub, window, page = ui
    page.timer.stop()
    assert page.recorder.running is apps
    assert page.browser.runtime.running is sites
    assert page.startup.isChecked() is apps
    assert page.browser.startup.isChecked() is sites
    page.startup.setChecked(not apps)
    page.browser.startup.setChecked(not sites)
    assert hub.settings_repository.get("screen_time.settings")["start_on_open"] is not apps
    assert hub.settings_repository.get("browser_time.settings")["start_on_open"] is not sites
    # A startup choice affects the next launch, not the current recording session.
    assert page.recorder.running is apps
    assert page.browser.runtime.running is sites
    page.recorder.pause()
    page.browser.runtime.pause()
    page.tick()
    assert not page.recorder.running and not page.browser.runtime.running
    window.set_locked(True)
    assert not page.startup.isEnabled()
    assert not page.browser.startup.isEnabled()


def test_startup_preference_save_failure_restores_checkbox(ui, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    hub, window, page = ui
    page.timer.stop()

    def fail(*args, **kwargs):
        raise SQLAlchemyError("private details")

    monkeypatch.setattr(hub.settings_repository, "set", fail)
    page.startup.setChecked(True)
    assert not page.startup.isChecked()
    assert "Could not save startup" in page.status.text()
    page.browser.startup.setChecked(True)
    assert not page.browser.startup.isChecked()
    assert "Could not save browser startup" in page.browser.status.text()
