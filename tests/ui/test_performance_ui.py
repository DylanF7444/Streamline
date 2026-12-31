"""Deterministic work bounds for navigation, history refresh and scrolling."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QListWidgetItem, QStyle, QStyleOptionViewItem, QWidget

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.screen_time.collector import Observation
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import (
    PersonalHubMainWindow,
    SettingsView,
    TaskView,
    create_main_window,
)
from personal_hub.ui.desktop.readable import ReadableList, present_item

pytestmark = pytest.mark.ui


@pytest.fixture
def ui(qapp, qtbot, tmp_path):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    window = create_main_window(close_to_tray=False)
    window.set_reduced_motion(True)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    for timer in window.findChildren(QTimer) + coordinator.findChildren(QTimer):
        timer.stop()
    window.show()
    yield container.controller, window, coordinator
    coordinator.shutdown()
    container.close()


def test_startup_theme_does_not_restyle_built_controls_and_live_changes_still_apply(
    qapp, qtbot, monkeypatch
):
    restyled_controls = []
    built_windows = []
    original_build = PersonalHubMainWindow._build_shell
    original = QApplication.setStyleSheet

    def build(window):
        original_build(window)
        built_windows.append(window)

    def apply(application, stylesheet):
        restyled_controls.append(sum(len(widget.findChildren(QWidget)) for widget in built_windows))
        return original(application, stylesheet)

    monkeypatch.setattr(PersonalHubMainWindow, "_build_shell", build)
    monkeypatch.setattr(QApplication, "setStyleSheet", apply)
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    assert restyled_controls and not any(restyled_controls)
    initial_stylesheet = window.styleSheet()
    assert qapp.styleSheet() == initial_stylesheet

    settings = SettingsView(ui_theme="light", text_scale=1.5, reduced_motion=True)
    window.render_settings(settings)
    assert restyled_controls[-1] > 0
    assert window.styleSheet() == qapp.styleSheet() != initial_stylesheet
    assert window.text_scale == 1.5 and window.reduced_motion
    applied_count = len(restyled_controls)
    window.render_settings(settings)
    assert len(restyled_controls) == applied_count


def test_hidden_history_ticks_keep_collection_without_querying_history(ui, monkeypatch):
    hub, window, _ = ui
    page = window.screen_time_page
    window.show_destination("Home")
    for repo in (hub.screen_time_repository, hub.browser_time_repository, hub.metrics_repository):
        for method in ("summary", "records"):
            monkeypatch.setattr(
                repo, method, Mock(side_effect=AssertionError("Hidden history read"))
            )
    page.recorder.running = True
    observation = Observation("editor.exe")
    monkeypatch.setattr(page.observer, "sample", lambda: observation)
    observe = Mock()
    browser_tick = Mock()
    monkeypatch.setattr(page.recorder, "observe", observe)
    monkeypatch.setattr(page.browser.runtime, "tick", browser_tick)
    for _ in range(3):
        page.tick()
        window.metrics_page.tick()
    assert observe.call_count == 3
    assert browser_tick.call_count == 3
    assert observe.call_args.args == (observation,)
    assert page.recorder.running


def test_visible_history_ticks_refresh_once_and_hidden_updates_appear_on_navigation(
    ui, monkeypatch
):
    hub, window, _ = ui
    page = window.screen_time_page
    day = page.start_date.date().toPython()
    start = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=12)
    hub.screen_time_repository.save(
        ScreenTimeSession(app="editor.exe", start=start, end=start + timedelta(minutes=10))
    )
    window.show_destination("Screen time")
    assert page.apps.rowCount() == 1
    refresh_browser = Mock(wraps=page.browser.refresh)
    monkeypatch.setattr(page.browser, "refresh", refresh_browser)
    page.tick()
    assert refresh_browser.call_count == 1
    window.show_destination("Metrics")
    refresh_metrics = Mock(wraps=window.metrics_page.refresh)
    monkeypatch.setattr(window.metrics_page, "refresh", refresh_metrics)
    window.metrics_page.tick()
    assert refresh_metrics.call_count == 1


def test_daily_cards_update_without_rebuilding_hidden_history(ui, monkeypatch):
    hub, window, _ = ui
    window.show_destination("Summary")
    page = window.screen_time_page
    app_summary = Mock(wraps=hub.screen_time_repository.summary)
    monkeypatch.setattr(hub.screen_time_repository, "summary", app_summary)
    monkeypatch.setattr(
        hub.screen_time_repository, "records", Mock(side_effect=AssertionError("Hidden intervals"))
    )
    page.tick()
    assert app_summary.call_count == 1
    assert app_summary.call_args.args[:2] == (page.window.logging_workspace.daily.day,) * 2
    window.set_privacy_masked(True)
    app_summary.reset_mock()
    page.tick()
    window.metrics_page.tick()
    assert not app_summary.called
    assert not window.logging_workspace.daily.daily_usage_facts.toPlainText()


def test_logging_navigation_queries_only_the_requested_projection(ui, monkeypatch):
    _, window, coordinator = ui
    query = Mock(wraps=coordinator.logging_coordinator.query)
    monkeypatch.setattr(coordinator.logging_coordinator, "query", query)
    for destination in ("Activity", "Reflection", "Summary"):
        query.reset_mock()
        window.show_destination(destination)
        query.assert_called_once_with(destination)


def test_desktop_status_timers_do_not_probe_the_shared_folder(ui, monkeypatch):
    hub, window, coordinator = ui
    endpoint = Mock(side_effect=AssertionError("Desktop folder probe"))
    monkeypatch.setattr(hub.sync_service, "endpoint", endpoint)
    coordinator.device_sync_coordinator.tick()
    coordinator.device_sync_coordinator.automation.context()
    window.show_destination("Metrics")
    window.metrics_page.tick()
    endpoint.assert_not_called()


@pytest.mark.parametrize("held_lock", ["metrics", "database"])
def test_periodic_ticks_yield_to_sync_and_resume_without_losing_pending_work(
    ui, monkeypatch, held_lock
):
    hub, window, coordinator = ui
    focus = coordinator.focus_coordinator
    focus.last_tick -= 2
    last_tick = focus.last_tick
    page = window.screen_time_page
    page.recorder.running = True
    observe = Mock()
    monkeypatch.setattr(page.observer, "sample", lambda: Observation("editor.exe"))
    monkeypatch.setattr(page.recorder, "observe", observe)
    sync = coordinator.device_sync_coordinator
    sync.automation.completed = True
    render = Mock()
    monkeypatch.setattr(coordinator, "render_all", render)
    monkeypatch.setattr(sync.usage, "refresh", Mock())
    weekly = window.logging_workspace.weekly
    monkeypatch.setattr(weekly, "isVisible", lambda: True)
    refresh_logging = Mock()
    monkeypatch.setattr(coordinator.logging_coordinator, "refresh", refresh_logging)
    locked, release, expired = Event(), Event(), Event()
    lock = hub.metrics_repository.lock if held_lock == "metrics" else hub.database.operation_lock

    def background_work():
        with lock:
            locked.set()
            if not release.wait(3):
                expired.set()

    worker = Thread(target=background_work, daemon=True)
    worker.start()
    assert locked.wait(3)
    try:
        page.tick()
        window.metrics_page.tick()
        focus.tick()
        sync.tick()
        weekly.refresh_if_visible()
        assert not expired.is_set(), "A desktop timer waited for the background database lock"
        assert sync.automation.completed
        assert not observe.called and not render.called and not refresh_logging.called
        assert page.recorder.running and focus.last_tick == last_tick
        # Privacy clearing must remain immediate even when a refresh is deferred.
        window.logging_workspace.masked = True
        sync.tick()
        assert sync.snapshot_table.rowCount() == 0
        window.logging_workspace.masked = False
    finally:
        release.set()
        worker.join(3)
    page.tick()
    focus.tick()
    sync.tick()
    observe.assert_called_once()
    render.assert_called_once()
    assert not sync.automation.completed


def test_ten_thousand_tasks_are_paged_searchable_and_reuse_unchanged_rows(qtbot):
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    tasks = tuple(TaskView(task_id=str(i), title=f"Task {i:05d}") for i in range(10_000))
    window.render_tasks(tasks)
    assert window.tasks_list.count() == 100
    assert "of 10000 tasks" in window.task_page_label.text()
    first = window.tasks_list.itemWidget(window.tasks_list.item(0))
    window.render_tasks(tasks, preserve_undo=True)
    window.show_destination("Tasks")
    assert window.tasks_list.itemWidget(window.tasks_list.item(0)) is first
    updated = (tasks[0], replace(tasks[1], notes="Changed notes"), *tasks[2:])
    second = window.tasks_list.itemWidget(window.tasks_list.item(1))
    window.render_tasks(updated, preserve_undo=True)
    assert window.tasks_list.itemWidget(window.tasks_list.item(0)) is first
    assert window.tasks_list.itemWidget(window.tasks_list.item(1)) is not second
    window.task_next_page.click()
    assert window.tasks_list.item(0).data(Qt.ItemDataRole.UserRole) == "100"
    window.task_previous_page.click()
    assert window.tasks_list.item(0).data(Qt.ItemDataRole.UserRole) == "0"
    window.set_task_filters(search="Task 09999")
    assert window.tasks_list.count() == 1
    assert window.tasks_list.item(0).data(Qt.ItemDataRole.UserRole) == "9999"
    assert not window.task_next_page.isEnabled()


def test_readable_layout_is_cached_remeasured_and_cleared_for_privacy(qtbot):
    view = ReadableList()
    qtbot.addWidget(view)
    view.resize(600, 400)
    item = QListWidgetItem("Private title")
    present_item(item, "Private title " * 6, "Context " * 12)
    view.addItem(item)
    option = QStyleOptionViewItem()
    option.font = view.font()
    index = view.model().index(0, 0)
    delegate = view.itemDelegate()
    original = delegate._document(option, index)[0]
    for _ in range(5):
        assert delegate._document(option, index)[0] is original
        delegate.sizeHint(option, index)
    option.state |= QStyle.StateFlag.State_Selected
    assert delegate._document(option, index)[0] is not original
    option.font.setPointSize(option.font.pointSize() + 4)
    assert delegate._document(option, index)[0] is not original
    present_item(item, "Revised title")
    assert not delegate._documents and not delegate._sizes
    revised = delegate._document(option, index)[0]
    assert revised.toPlainText() == "Revised title"
    view.clear()
    assert not delegate._documents and not delegate._sizes


def test_idle_sync_slices_do_not_rebuild_the_desktop(ui, monkeypatch):
    _, _, coordinator = ui
    sync = coordinator.device_sync_coordinator
    render = Mock()
    monkeypatch.setattr(coordinator, "render_all", render)
    monkeypatch.setattr(sync.usage, "refresh", Mock())
    sync.automation.completed = True
    sync.automation.render_needed = False
    sync.tick()
    assert not render.called and not sync.automation.completed
    sync.automation.completed = True
    sync.automation.render_needed = True
    sync.tick()
    render.assert_called_once()


def test_rerendering_unchanged_settings_neither_saves_nor_rebuilds_pages(ui, monkeypatch):
    hub, window, coordinator = ui
    window.set_calendar_mode("week")
    stamps = hub.settings_repository.all_with_timestamps()
    set_state = Mock(wraps=window.screen_time_page.set_state)
    monkeypatch.setattr(window.screen_time_page, "set_state", set_state)
    window.screen_time_page.filter.setText("editor")
    coordinator.render_all()
    after = hub.settings_repository.all_with_timestamps()
    # A shared preference rewritten with its current value would schedule another sync.
    for key in ("calendar_view_mode", "workspace_modes"):
        assert after.get(key) == stamps.get(key)
    assert after["calendar_view_mode"][0] == "week"
    assert not set_state.called
    assert window.screen_time_page.filter.text() == "editor"
    window.set_privacy_masked(True)
    coordinator.render_all()
    assert set_state.called and not window.privacy_masked


def test_background_ticks_reuse_completed_days_and_navigation_requeries(ui, monkeypatch):
    import personal_hub.ui.desktop.screen_time_workspace as workspace_module

    _, window, coordinator = ui
    page = window.screen_time_page
    window.show_destination("Screen time")
    calls = []
    original = workspace_module.device_usage_summary

    def counted(hub, start, end, timezone, **kwargs):
        calls.append((start, end, kwargs.get("website", False)))
        return original(hub, start, end, timezone, **kwargs)

    monkeypatch.setattr(workspace_module, "device_usage_summary", counted)
    now = [1000.0]
    page.workspace.clock = lambda: now[0]
    page.refresh()
    first = list(calls)
    # Seven trend days plus the selected range, each read once within a pass.
    assert len(first) == len(set(first))
    calls.clear()
    now[0] += 5
    page.refresh(background=True)
    today = page.end_date.date().toPython()
    # Only ranges that include today are queried again on a background tick.
    assert calls and all(end >= today for _, end, _ in calls)
    # A sync that applied peer history drops the reused completed days.
    coordinator.render_all()
    calls.clear()
    now[0] += 5
    page.refresh(background=True)
    assert any(end < today for _, end, _ in calls)
    calls.clear()
    window.show_destination("Home")
    window.show_destination("Screen time")
    assert any(end < today for _, end, _ in calls)
