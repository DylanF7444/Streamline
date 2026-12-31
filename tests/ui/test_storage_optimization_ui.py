"""Native Settings storage maintenance, responsiveness and restore integration."""

import threading
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window


@pytest.fixture
def ui(qtbot, tmp_path):
    container = build_hub_container(HubSettings(profile="testing", data_dir=tmp_path / "hub"))
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, QApplication.instance())
    try:
        yield container, window, coordinator
    finally:
        coordinator.shutdown()
        container.close()


def test_optimization_runs_off_ui_thread_and_preserves_backup_restore(ui, qtbot, monkeypatch):
    container, window, coordinator = ui
    task = container.controller.create_task(title="Retained task")
    backup = container.controller.backup_database(container.settings.backups_dir / "historical.db")
    entered, release = threading.Event(), threading.Event()
    optimize = container.controller.optimize_storage
    threads = []

    def blocked_optimize(**kwargs):
        threads.append(threading.current_thread())
        entered.set()
        assert release.wait(5)
        return optimize(**kwargs)

    monkeypatch.setattr(container.controller, "optimize_storage", blocked_optimize)
    ticks = []
    timer = QTimer(window)
    timer.setInterval(5)
    timer.timeout.connect(lambda: ticks.append(True))
    timer.start()
    try:
        window.settings_storage_optimize_button.click()
        qtbot.waitUntil(entered.is_set, timeout=3000)
        assert threads[0] is not threading.current_thread()
        assert not window.settings_storage_optimize_button.isEnabled()
        assert not window.settings_restore_button.isEnabled()
        qtbot.waitUntil(lambda: len(ticks) >= 3, timeout=1000)
    finally:
        release.set()
        qtbot.waitUntil(lambda: coordinator._storage_thread is None, timeout=5000)
        timer.stop()
    assert window.settings_storage_optimize_button.isEnabled()
    assert window.settings_restore_button.isEnabled()
    assert not backup.exists()
    compressed = backup.with_name(backup.name + ".gz")
    assert compressed.exists()
    assert container.controller.get_task(task.task_id) is not None
    from personal_hub.ui.desktop import application as application_module

    monkeypatch.setattr(
        application_module.QFileDialog, "getOpenFileName", lambda *a, **kw: (str(compressed), "")
    )
    extra = container.controller.create_task(title="After archived backup")
    window.settings_restore_button.click()
    assert container.controller.get_task(task.task_id) is not None
    assert container.controller.get_task(extra.task_id) is None


def test_compressed_backup_is_default_and_raw_format_stays_available(ui, monkeypatch):
    container, window, _coordinator = ui
    from personal_hub.ui.desktop import application as application_module

    selections = []

    def choose(_parent, _title, path, file_filter):
        selections.append((path, file_filter))
        return path, ""

    monkeypatch.setattr(application_module.QFileDialog, "getSaveFileName", choose)
    window.settings_backup_button.click()
    assert selections[0][0].endswith(".db.gz")
    assert "SQLite database (*.db)" in selections[0][1]
    assert Path(selections[0][0]).is_file()
    raw_selected = container.settings.backups_dir / "raw.db.gz"
    monkeypatch.setattr(
        application_module.QFileDialog,
        "getSaveFileName",
        lambda *_: (str(raw_selected), "SQLite database (*.db)"),
    )
    window.settings_backup_button.click()
    assert raw_selected.with_suffix("").read_bytes().startswith(b"SQLite format 3")
    assert not raw_selected.exists()


def test_failed_optimization_recovers_controls_without_exposing_error_text(ui, qtbot, monkeypatch):
    _container, window, coordinator = ui

    def fail(**_kwargs):
        raise ValueError("private file path or content")

    monkeypatch.setattr(coordinator.container.controller, "optimize_storage", fail)
    window.settings_storage_optimize_button.click()
    qtbot.waitUntil(lambda: coordinator._storage_thread is None, timeout=3000)
    assert window.settings_storage_optimize_button.isEnabled()
    assert window.settings_backup_button.isEnabled()
    assert window.settings_restore_button.isEnabled()
    assert "private file path" not in window.settings_status_label.text()
    assert "could not finish" in window.settings_status_label.text()
