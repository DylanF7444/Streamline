"""Review disclosure, day intervals and hidden-view privacy in the native UI."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QDate, Qt
from test_screen_time_ui import ui  # noqa: F401

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.screen_time.contracts import ScreenTimeSession

pytestmark = pytest.mark.ui


def seed(hub, page, count=6):
    start = datetime(2026, 11, 1, 12, tzinfo=UTC)
    for index in range(count):
        stamp = start + timedelta(minutes=index * 20)
        hub.screen_time_repository.save(
            ScreenTimeSession(app=f"app{index}.exe", start=stamp, end=stamp + timedelta(minutes=10))
        )
        hub.browser_time_repository.save(
            BrowserTimeSession(
                browser="brave",
                domain=f"site{index}.example.org",
                start=stamp,
                end=stamp + timedelta(minutes=5),
            )
        )
    page.start_date.setDate(QDate(2026, 11, 1))
    page.end_date.setDate(QDate(2026, 11, 1))
    page.timer.stop()


def show(window, qtbot):
    window.resize(1200, 850)
    window.show_destination("Screen time")
    window.show()
    qtbot.wait(30)


def test_review_only_one_breakdown_five_rows_grouping_and_settings(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, qtbot)
    workspace = page.workspace
    assert page.total.text() == "1h 0m"
    assert page.apps.isVisible() and not page.categories.isVisible()
    assert not page.browser.sites.isVisible() and not page.sessions.isVisible()
    assert not page.settings_group.isVisible() and not page.rules_group.isVisible()
    assert page.apps.isRowHidden(5)
    initial_scroll = page.verticalScrollBar().maximum()
    # Custom dates and the shared device selector add short forms, but hidden
    # settings must not reserve hundreds of blank scroll pixels on the review.
    assert initial_scroll <= (
        workspace.custom_dates.height()
        + workspace.source_controls.height()
        + workspace.content.layout().spacing()
        + 40
    )
    page.review.show_all.click()
    assert not page.apps.isRowHidden(5)
    page.review.group.setCurrentIndex(1)
    assert page.categories.isVisible() and not page.apps.isVisible()
    assert not page.review.edit.isVisible()
    page.review.group.setCurrentIndex(0)
    workspace.settings.click()
    assert workspace.mode == "settings" and page.settings_group.isVisible()
    workspace.back()
    assert workspace.mode == "review" and not page.settings_group.isVisible()
    qtbot.wait(20)
    assert page.verticalScrollBar().maximum() <= initial_scroll
    assert page.horizontalScrollBar().maximum() == 0


def test_day_timeline_parallel_lanes_selection_and_bounded_loading(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page, count=4)
    show(window, qtbot)
    workspace = page.workspace
    workspace.tabs.setCurrentIndex(2)
    workspace.timeline_limit = 2
    workspace.refresh_timeline()
    qtbot.wait(20)
    assert workspace.timeline_table.rowCount() == 4
    assert {row[0] for row in workspace.day_timeline.intervals} == {"Apps", "Websites"}
    assert workspace.timeline_more.isVisible()
    assert "Partial" in workspace.timeline_caption.text()
    assert "site0.example.org" in workspace.day_timeline.accessibleDescription()
    workspace.timeline_table.setCurrentCell(1, 0)
    assert "site0.example.org" in workspace.timeline_detail.text()
    assert workspace.day_timeline.selected == 1
    # Periodic updates retain the selected interval and its exact detail.
    workspace.refresh_timeline()
    assert workspace.day_timeline.selected == 1
    assert "site0.example.org" in workspace.timeline_detail.text()
    workspace.timeline_more.click()
    assert workspace.timeline_table.rowCount() == 8
    assert not workspace.timeline_more.isVisible()
    workspace.timeline_zoom.click()
    assert workspace.day_timeline.zoomed
    assert workspace.timeline_zoom.text() == "Show whole day"
    qtbot.wait(20)
    rect, index = workspace.day_timeline.hit_boxes[0]
    qtbot.mouseClick(workspace.day_timeline, Qt.MouseButton.LeftButton, pos=rect.center().toPoint())
    assert workspace.day_timeline.selected == index
    assert workspace.timeline_table.currentRow() == index


def test_timeline_dst_and_boundary_clipping_uses_selected_local_day(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    hub.settings.default_timezone = "America/New_York"
    start = datetime(2026, 11, 1, 3, 50, tzinfo=UTC)
    hub.screen_time_repository.save(
        ScreenTimeSession(app="code.exe", start=start, end=start + timedelta(minutes=30))
    )
    page.start_date.setDate(QDate(2026, 10, 30))
    page.end_date.setDate(QDate(2026, 11, 1))
    show(window, qtbot)
    workspace = page.workspace
    workspace.tabs.setCurrentIndex(2)
    canvas = workspace.day_timeline
    assert (canvas.upper - canvas.lower).total_seconds() == 25 * 3600
    assert canvas.intervals[0][2] == datetime(2026, 11, 1, 4, tzinfo=UTC)
    assert "last day" in workspace.timeline_caption.text()
    workspace.select_interval(0)
    assert "-04:00" in workspace.timeline_detail.text()
    assert "1200 seconds" in workspace.timeline_detail.text()


def test_hidden_history_is_not_queried_on_review_ticks(ui, qtbot, monkeypatch):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, qtbot)
    app_records = Mock(side_effect=AssertionError("Hidden app history queried"))
    site_records = Mock(side_effect=AssertionError("Hidden site history queried"))
    monkeypatch.setattr(hub.screen_time_repository, "records", app_records)
    monkeypatch.setattr(hub.browser_time_repository, "records", site_records)
    page.tick()
    page.workspace.tabs.setCurrentIndex(1)
    page.tick()
    assert not app_records.called and not site_records.called


def test_privacy_clears_hidden_charts_history_and_fingerprints(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, qtbot)
    workspace = page.workspace
    workspace.tabs.setCurrentIndex(1)
    workspace.open_history(page.browser)
    assert page.browser.sessions.rowCount()
    workspace.back()
    workspace.tabs.setCurrentIndex(2)
    assert workspace.day_timeline.intervals
    workspace.tabs.setCurrentIndex(0)
    window.set_privacy_masked(True)
    for table in (
        page.apps,
        page.categories,
        page.sessions,
        page.browser.sites,
        page.browser.categories,
        page.browser.sessions,
        workspace.timeline_table,
    ):
        assert table.rowCount() == 0
        assert getattr(table, "_usage_fingerprint", None) is None
    assert not workspace.day_timeline.intervals
    assert not workspace.day_timeline.accessibleDescription()
    assert not page.week.values and not page.browser.week.values
    assert not workspace.timeline_detail.text()
    assert not page.filter.text() and not page.browser.filter.text()


def test_view_changes_preserve_dates_and_search_and_editor_focus(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, qtbot)
    page.filter.setText("app0")
    page.workspace.tabs.setCurrentIndex(1)
    page.browser.filter.setText("site1")
    page.workspace.tabs.setCurrentIndex(0)
    assert page.filter.text() == "app0"
    assert page.start_date.date() == QDate(2026, 11, 1)
    page.apps.setCurrentCell(0, 0)
    page.review.edit.click()
    assert page.rule_app.isReadOnly()
    page.rule_category.setCurrentText("Unsaved category")
    page.tick()
    assert page.rule_category.currentText() == "Unsaved category"
    page.workspace.back()
    page.workspace.open_editor(page, manual=True)
    assert not page.rule_app.isReadOnly() and not page.rule_app.text()


def test_narrow_review_and_timeline_do_not_force_horizontal_scroll(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, qtbot)
    window.resize(720, 520)
    for index in (0, 1, 2, 3):
        page.workspace.tabs.setCurrentIndex(index)
        qtbot.wait(20)
        assert page.horizontalScrollBar().maximum() == 0
    window.apply_accessibility_preferences(text_scale=1.75, high_contrast=True, reduced_motion=True)
    for index in (0, 2):
        page.workspace.tabs.setCurrentIndex(index)
        qtbot.wait(30)
        assert page.horizontalScrollBar().maximum() == 0
