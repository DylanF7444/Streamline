"""Separate and overlapping native timelines retain device identity and privacy."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate, QPoint
from PySide6.QtWidgets import QToolTip
from test_screen_time_ui import ui  # noqa: F401

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.metrics.contracts import MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.storage.database import HubHistorySyncRow
from personal_hub.sync.history import identity

pytestmark = pytest.mark.ui
PEER = "b" * 32


def seed(hub, page):
    start = datetime(2026, 11, 1, 12, tzinfo=UTC)
    hub.metrics_repository.enroll(
        MetricSource(source_id=PEER, name="Work <laptop>", metric_ids=("steps",))
    )
    for source in (hub.sync_service.device_id(), PEER):
        for website in (False, True):
            values = {"start": start, "end": start + timedelta(hours=1)}
            record = (
                BrowserTimeSession(browser="brave", domain="github.com", **values)
                if website
                else ScreenTimeSession(app="code.exe", **values)
            )
            (hub.browser_time_repository if website else hub.screen_time_repository).save(record)
            collection = "site_usage" if website else "app_usage"
            with hub.database.session() as session:
                session.get(
                    HubHistorySyncRow, (collection, identity(collection, [str(record.session_id)]))
                ).origin = source
    page.start_date.setDate(QDate(2026, 11, 1))
    page.end_date.setDate(QDate(2026, 11, 1))
    page.timer.stop()


def show(window, page, qtbot):
    window.resize(1200, 950)
    window.show_destination("Screen time")
    window.show()
    page.workspace.tabs.setCurrentIndex(2)
    qtbot.wait(30)


def test_separate_and_overlap_preserve_same_instant_sources_selection_and_hover(
    ui,  # noqa: F811
    qtbot,
    monkeypatch,
):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, page, qtbot)
    workspace = page.workspace
    canvas = workspace.day_timeline
    assert len(canvas.intervals) == 4 and len(canvas.lane_definitions()) == 4
    assert len(set(canvas.sources)) == 2
    assert "Work &lt;laptop&gt;" in workspace.timeline_legend.text()
    workspace.select_interval(2)
    selected = canvas.selected
    from personal_hub.ui.desktop import screen_time_workspace

    query = Mock(side_effect=AssertionError("Layout changes must not query storage"))
    with monkeypatch.context() as patch:
        patch.setattr(screen_time_workspace, "device_timeline", query)
        workspace.timeline_mode.setCurrentIndex(1)
    assert not query.called
    assert canvas.overlap_devices and len(canvas.lane_definitions()) == 2
    assert canvas.selected == selected
    workspace.timeline_zoom.click()
    left, width, _, _ = canvas.plot_geometry()
    details = canvas.hover_details(QPoint(round(left + width * 0.5), 50))
    assert "This PC" in details and "Work <laptop>" in details
    assert (
        details.count("Apps: Visual Studio Code") == 2
        and details.count("Websites: github.com") == 2
    )
    qtbot.wait(20)
    app_boxes = [rect for rect, index in canvas.hit_boxes if canvas.intervals[index][0] == "Apps"]
    assert app_boxes[0].intersects(app_boxes[1])  # Concurrent use is actually overlaid.
    assert app_boxes[0] != app_boxes[1]  # Both device edges remain visible.
    workspace.timeline_source.setCurrentIndex(workspace.timeline_source.findData(PEER))
    assert set(canvas.sources) == {PEER}
    assert "This PC" not in workspace.timeline_detail.text()
    workspace.timeline_mode.setCurrentIndex(0)
    assert not canvas.overlap_devices


def test_phone_totals_are_labeled_without_fabricated_intervals(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
    )
    hub.phone_usage_repository.configure("phone", True)
    hub.phone_usage_repository.ingest(
        PhoneUsageBatch(
            source_id="phone",
            records=(
                PhoneUsage(
                    record_id=uuid4(),
                    day=date(2026, 11, 1),
                    timezone="Asia/Tokyo",
                    app="org.reader",
                    duration_millis=600_000,
                    revision=1,
                ),
            ),
        )
    )
    show(window, page, qtbot)
    workspace = page.workspace
    assert "Asia/Tokyo" in workspace.timeline_daily.text()
    workspace.timeline_source.setCurrentIndex(workspace.timeline_source.findData("phone"))
    assert not workspace.day_timeline.intervals and not workspace.day_timeline.isVisible()
    assert "time of day unavailable" in workspace.timeline_daily.text()
    assert "10m" in workspace.timeline_daily.text()
    assert not workspace.timeline_table.rowCount()


def test_privacy_clears_multidevice_controls_legend_and_native_hover(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, page, qtbot)
    workspace = page.workspace
    canvas = workspace.day_timeline
    left, width, _, _ = canvas.plot_geometry()
    point = QPoint(round(left + width * 0.52), 50)
    canvas.show_hover(point, canvas.mapToGlobal(point))
    assert QToolTip.isVisible()
    window.set_privacy_masked(True)
    assert not QToolTip.isVisible() and not QToolTip.text()
    assert not canvas.source_labels and not canvas.sources and not canvas.intervals
    assert workspace.timeline_source.count() == 1
    assert not workspace.timeline_legend.text() and not workspace.timeline_daily.text()
    assert not workspace.timeline_keys and not workspace.timeline_table.rowCount()


def test_multidevice_narrow_scaled_views_fit_and_empty_device_selection_persists(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, page, qtbot)
    workspace = page.workspace
    workspace.timeline_source.setCurrentIndex(workspace.timeline_source.findData(PEER))
    page.start_date.setDate(QDate(2026, 11, 2))
    page.end_date.setDate(QDate(2026, 11, 2))
    assert workspace.timeline_source.currentData() == PEER
    assert not workspace.day_timeline.intervals
    window.resize(720, 520)
    window.apply_accessibility_preferences(text_scale=1.75, high_contrast=True, reduced_motion=True)
    for mode in (0, 1):
        workspace.timeline_mode.setCurrentIndex(mode)
        qtbot.wait(30)
        assert page.horizontalScrollBar().maximum() == 0


def test_phone_exact_sessions_show_in_canvas_details_and_clear_for_privacy(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
    )
    hub.phone_usage_repository.configure("phone", True)
    start = datetime(2026, 11, 1, 12, tzinfo=UTC)
    hub.phone_usage_repository.ingest(
        PhoneUsageBatch(
            source_id="phone",
            records=(
                PhoneUsage(
                    record_id=uuid4(),
                    day=date(2026, 11, 1),
                    timezone="UTC",
                    app="org.reader",
                    duration_millis=600_000,
                    revision=1,
                    intervals=({"start": start, "end": start + timedelta(minutes=10)},),
                ),
            ),
        )
    )
    show(window, page, qtbot)
    workspace = page.workspace
    workspace.timeline_source.setCurrentIndex(workspace.timeline_source.findData("phone"))
    assert workspace.day_timeline.isVisible()
    assert len(workspace.day_timeline.intervals) == workspace.timeline_table.rowCount() == 1
    assert workspace.day_timeline.intervals[0][1] == "org.reader"
    assert not workspace.timeline_daily.text()
    workspace.select_interval(0)
    assert "org.reader" in workspace.timeline_detail.text()
    window.set_privacy_masked(True)
    assert not workspace.day_timeline.intervals and not workspace.timeline_detail.text()
