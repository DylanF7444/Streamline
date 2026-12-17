"""Pointer inspection uses the painted UTC scale and loaded, privacy-cleared data."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QToolTip

from personal_hub.ui.desktop.screen_time_widgets import DayTimelineCanvas

pytestmark = pytest.mark.ui


@pytest.fixture
def timeline(qtbot, monkeypatch):
    canvas = DayTimelineCanvas()
    qtbot.addWidget(canvas)
    # Polish before measuring: earlier UI tests can leave an application stylesheet
    # whose font metrics take effect only when this standalone canvas is shown.
    canvas.ensurePolished()
    # A 1000-pixel plot gives exact sample fractions, independently of font metrics.
    canvas.resize(canvas.fontMetrics().horizontalAdvance("Websites") + 1020, 180)
    canvas.show()
    canvas.resize(canvas.width() + 1000 - canvas.plot_geometry()[1], 180)
    lower = datetime(2026, 11, 1, tzinfo=UTC)
    intervals = (
        ("Apps", "Code", lower + timedelta(hours=11), lower + timedelta(hours=13)),
        (
            "Websites",
            "github.com (brave)",
            lower + timedelta(hours=11, minutes=30),
            lower + timedelta(hours=12, minutes=30),
        ),
    )
    canvas.set_data(lower, lower + timedelta(days=1), intervals)
    shown, hidden = [], []
    monkeypatch.setattr(QToolTip, "showText", lambda *args: shown.append(args))
    monkeypatch.setattr(QToolTip, "hideText", lambda: hidden.append(True))
    qtbot.mouseMove(canvas, QPoint(0, 0))
    return canvas, lower, intervals, shown, hidden


def point_at(canvas, fraction):
    left, width, _, _ = canvas.plot_geometry()
    return QPoint(round(left + width * fraction), canvas.fontMetrics().lineSpacing() * 3)


def test_mouse_hover_shows_exact_time_and_both_parallel_lanes(timeline, qtbot):
    canvas, _, _, shown, _ = timeline
    qtbot.mouseMove(canvas, point_at(canvas, 0.5))
    assert shown
    detail = shown[-1][1]
    assert "2026-11-01T12:00:00+00:00" in detail
    assert "Apps: Code" in detail
    assert "Websites: github.com (brave)" in detail
    assert canvas.selected == -1  # Hover does not change pinned selection.


def test_hover_in_gaps_and_at_interval_boundaries(timeline):
    canvas, lower, _, _, _ = timeline
    canvas.set_data(
        lower,
        lower + timedelta(days=1),
        (
            ("Apps", "Earlier app", lower + timedelta(hours=11), lower + timedelta(hours=12)),
            ("Apps", "New app", lower + timedelta(hours=12), lower + timedelta(hours=13)),
        ),
    )
    detail = canvas.hover_details(point_at(canvas, 0.5))
    assert "Apps: New app" in detail and "Earlier app" not in detail
    assert "Websites: No recorded interval" in detail
    gap = canvas.hover_details(point_at(canvas, 0.25))
    assert "06:00:00+00:00" in gap
    assert gap.count("No recorded interval") == 2
    assert "New app" not in gap


def test_hover_uses_time_not_minimum_painted_segment_width(timeline):
    canvas, lower, _, _, _ = timeline
    start = lower + timedelta(hours=12)
    canvas.set_data(
        lower,
        lower + timedelta(days=1),
        (("Apps", "Brief app", start, start + timedelta(seconds=5)),),
    )
    position = point_at(canvas, 0.5)
    assert "Brief app" in canvas.hover_details(position)
    assert "Brief app" not in canvas.hover_details(position + QPoint(1, 0))
    # The right edge remains the last second of the day.
    assert "23:59:59+00:00" in canvas.hover_details(point_at(canvas, 1))


def test_zoom_and_repeated_dst_hour_show_correct_utc_offset(timeline):
    canvas, _, _, _, _ = timeline
    lower = datetime(2026, 11, 1, 4, tzinfo=UTC)
    intervals = (
        ("Apps", "First hour", lower + timedelta(hours=1), lower + timedelta(hours=2)),
        ("Apps", "Repeated hour", lower + timedelta(hours=2), lower + timedelta(hours=3)),
    )
    canvas.display_zone = ZoneInfo("America/New_York")
    canvas.set_data(lower, lower + timedelta(hours=25), intervals)
    first = canvas.hover_details(point_at(canvas, 1.5 / 25))
    repeated = canvas.hover_details(point_at(canvas, 2.5 / 25))
    assert "01:30:00-04:00" in first and "Apps: First hour" in first
    assert "01:30:00-05:00" in repeated and "Apps: Repeated hour" in repeated
    canvas.set_zoomed(True)
    # Zoomed endpoints are 04:55Z and 07:05Z; the midpoint is 06:00Z.
    zoomed = canvas.hover_details(point_at(canvas, 0.5))
    assert "01:00:00-05:00" in zoomed and "Apps: Repeated hour" in zoomed


def test_native_tooltip_event_escapes_untrusted_names_and_marks_partial_history(timeline):
    canvas, lower, _, shown, _ = timeline
    canvas.set_data(
        lower,
        lower + timedelta(days=1),
        (("Apps", "<b>Code & notes</b>", lower, lower + timedelta(days=1)),),
        partial=True,
    )
    point = point_at(canvas, 0.5)
    QApplication.sendEvent(
        canvas, QHelpEvent(QEvent.Type.ToolTip, point, canvas.mapToGlobal(point))
    )
    markup = shown[-1][1]
    assert "&lt;b&gt;Code &amp; notes&lt;/b&gt;" in markup
    assert "<b>Code" not in markup
    assert "Loaded intervals only" in markup


def test_refresh_updates_hover_and_clear_or_leave_dismisses_it(timeline, qtbot):
    canvas, lower, intervals, shown, hidden = timeline
    qtbot.mouseMove(canvas, point_at(canvas, 0.5))
    assert shown
    canvas.set_data(
        lower,
        lower + timedelta(days=1),
        (("Apps", "Renamed app", intervals[0][2], intervals[0][3]),),
    )
    assert "Renamed app" in shown[-1][1] and "Apps: Code" not in shown[-1][1]
    canvas.clear()
    assert hidden
    assert canvas._hover_position is None
    assert not canvas.hover_details(point_at(canvas, 0.5))
    assert not canvas.intervals and not canvas.accessibleDescription()
    canvas.set_data(lower, lower + timedelta(days=1), intervals)
    qtbot.mouseMove(canvas, point_at(canvas, 0.25))
    count = len(hidden)
    QApplication.sendEvent(canvas, QEvent(QEvent.Type.Leave))
    assert len(hidden) > count and canvas._hover_position is None


def test_privacy_clear_hides_real_native_tooltip_immediately(qtbot):
    canvas = DayTimelineCanvas()
    qtbot.addWidget(canvas)
    canvas.resize(1000, 180)
    canvas.show()
    lower = datetime(2026, 11, 1, tzinfo=UTC)
    canvas.set_data(
        lower,
        lower + timedelta(days=1),
        (("Apps", "Private app", lower, lower + timedelta(days=1)),),
    )
    point = point_at(canvas, 0.5)
    canvas.show_hover(point, canvas.mapToGlobal(point))
    assert QToolTip.isVisible()
    canvas.clear()
    assert not QToolTip.isVisible()
    assert not QToolTip.text()
