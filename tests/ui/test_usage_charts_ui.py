"""Native chart rendering, date integration and presentation privacy, without collection."""

from datetime import UTC, date, datetime

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QLabel, QScrollArea
from sqlalchemy.exc import SQLAlchemyError
from test_weekly_review_ui import ui  # noqa: F401

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.screen_time.contracts import AppRule, ScreenTimeSession
from personal_hub.ui.desktop.usage_charts import UsageCharts

pytestmark = pytest.mark.ui


def test_native_charts_modes_legends_remainders_and_narrow_layout(qtbot):
    charts = UsageCharts()
    qtbot.addWidget(charts)
    scroll = QScrollArea()
    qtbot.addWidget(scroll)
    scroll.setWidgetResizable(True)
    scroll.setWidget(charts)
    rules = {"code.exe": AppRule(name="<b>Private editor</b>", category="Research")}
    charts.set_usage(
        {"code.exe": 3600, **{f"app{i}.exe": 60 for i in range(12)}},
        {"a" * 100 + ".com": 1800},
        rules,
        {},
        caption="Daily usage · 2026-11-22",
    )
    scroll.resize(1100, 850)
    scroll.show()
    qtbot.wait(30)
    assert charts.app_chart.total_seconds == 4320
    assert len(charts.app_chart.slices) == 8
    assert charts.app_chart.slices[-1].remainder
    assert "83.3%" in charts.app_chart.canvas.accessibleDescription()
    assert "<b>Private editor</b>" in charts.app_chart.legend_rows[0][1].text()
    assert all(w.textFormat() == Qt.TextFormat.PlainText for w in charts.findChildren(QLabel))
    assert (
        not charts.grab().isNull()
    )  # Exercises pie painting, including the single-site full circle.
    charts.chart_type.setCurrentText("Bar")
    qtbot.wait(30)
    assert charts.app_chart.canvas.chart_type == "Bar"
    for card in (charts.app_chart, charts.site_chart):
        assert card.canvas.geometry().bottom() < card.legend.geometry().top()
    assert not charts.grab().isNull()
    charts.group_by.setCurrentText("Categories")
    assert {s.label: s.seconds for s in charts.app_chart.slices} == {
        "Research": 3600,
        "Uncategorized": 720,
    }
    font = QFont(charts.font())
    font.setPointSizeF(font.pointSizeF() * 1.75)
    charts.setFont(font)
    scroll.resize(450, 600)
    qtbot.wait(30)
    assert charts.app_chart.canvas.height() >= 2 * (charts.fontMetrics().lineSpacing() + 14)
    assert charts.cards.getItemPosition(charts.cards.indexOf(charts.site_chart))[:2] == (1, 0)
    assert scroll.horizontalScrollBar().maximum() == 0
    charts.clear()
    assert charts.isHidden() and not charts.apps and not charts.app_rules
    assert charts.app_chart.slices == charts.site_chart.slices == ()
    assert not charts.app_chart.canvas.accessibleDescription()
    assert all(not text.text() for _, text in charts.app_chart.legend_rows)


def test_overview_charts_follow_daily_weekly_dates_categories_and_privacy(ui):  # noqa: F811
    hub, window, coordinator = ui
    page = window.screen_time_page
    page.timer.stop()
    page.recorder.pause()
    page.browser.runtime.pause()
    hub.update_settings(default_timezone="America/Chicago")
    intervals = [
        (datetime(2026, 10, 26, 4, 59, tzinfo=UTC), datetime(2026, 10, 26, 5, 1, tzinfo=UTC)),
        (datetime(2026, 11, 1, 6, 30, tzinfo=UTC), datetime(2026, 11, 1, 8, 30, tzinfo=UTC)),
        (datetime(2026, 11, 2, 5, 59, tzinfo=UTC), datetime(2026, 11, 2, 6, 1, tzinfo=UTC)),
    ]
    for start, end in intervals:
        hub.screen_time_repository.save(ScreenTimeSession(app="code.exe", start=start, end=end))
        hub.browser_time_repository.save(
            BrowserTimeSession(browser="brave", domain="github.com", start=start, end=end)
        )
    hub.settings_repository.set(
        "screen_time.settings",
        {
            "start_on_open": False,
            "rules": {"code.exe": {"category": "Research"}},
        },
    )
    hub.settings_repository.set(
        "browser_time.settings",
        {
            "start_on_open": False,
            "rules": {"github.com": {"category": "Reference"}},
        },
    )
    coordinator.logging_coordinator.refresh()
    daily, weekly = window.logging_workspace.daily, window.logging_workspace.weekly
    window.show_destination("Summary")
    daily.select_day(QDate(2026, 11, 1))
    assert daily.usage_charts.app_chart.total_seconds == 7260
    assert daily.usage_charts.site_chart.total_seconds == 7260
    assert "2026-11-01" in daily.usage_charts.caption.text()
    assert "America/Chicago" in daily.usage_charts.caption.text()
    daily.usage_charts.group_by.setCurrentText("Categories")
    assert daily.usage_charts.app_chart.slices[0].label == "Research"
    assert daily.usage_charts.site_chart.slices[0].label == "Reference"
    # A Screen time refresh must keep charts on the daily review's selected date.
    page.refresh()
    assert daily.usage_charts.app_chart.total_seconds == 7260
    window.show_destination("Weekly review")
    weekly.select_day(QDate(2026, 11, 1))
    assert weekly.day == date(2026, 10, 26)
    assert weekly.usage_charts.app_chart.total_seconds == 7320
    assert weekly.usage_charts.site_chart.total_seconds == 7320
    assert "2026-10-26 – 2026-11-01" in weekly.usage_charts.caption.text()
    weekly.usage_charts.chart_type.setCurrentText("Bar")
    weekly.previous.click()
    assert weekly.usage_charts.app_chart.total_seconds == 60
    weekly.previous.click()
    assert not weekly.usage_charts.app_chart.slices
    assert "No recorded usage" in weekly.usage_charts.site_chart.total.text()
    weekly.next.click()
    weekly.next.click()
    assert weekly.usage_charts.app_chart.total_seconds == 7320
    assert weekly.usage_charts.chart_type.currentText() == "Bar"
    window.set_privacy_masked(True)
    for view in (daily, weekly):
        assert view.usage_charts.isHidden() and not view.usage_charts.apps
        assert not view.usage_charts.site_chart.canvas.accessibleDescription()
    window.set_privacy_masked(False)
    assert weekly.usage_charts.app_chart.total_seconds == 7320
    window.set_locked(True)
    assert not weekly.usage_charts.app_rules
    window.set_locked(False)
    assert weekly.usage_charts.app_chart.total_seconds == 7320


def test_empty_hidden_daily_preference_and_storage_failure_clear_charts(ui, monkeypatch):  # noqa: F811
    hub, window, coordinator = ui
    window.screen_time_page.timer.stop()
    window.show_destination("Summary")
    daily, weekly = window.logging_workspace.daily, window.logging_workspace.weekly
    assert not daily.usage_charts.app_chart.slices
    assert "No recorded usage" in daily.usage_charts.site_chart.total.text()
    hub.settings_repository.set("screen_time.settings", {"overview_card": False})
    coordinator.logging_coordinator.query("Summary")
    assert daily.usage_charts.isHidden() and not daily.daily_usage_facts.toPlainText()
    window.show_destination("Weekly review")
    assert not weekly.usage_charts.isHidden()  # Weekly review keeps its existing usage policy.
    weekly.set_usage_details({"secret.exe": 60}, {"private.example.com": 60}, {}, {})
    assert weekly.usage_charts.app_chart.total_seconds == 60

    def fail(*args, **kwargs):
        raise SQLAlchemyError("private storage details")

    monkeypatch.setattr(hub.screen_time_repository, "summary", fail)
    coordinator.logging_coordinator.query("Weekly review")
    assert weekly.usage_charts.isHidden() and not weekly.usage_charts.apps
    assert not weekly.usage_charts.app_chart.canvas.accessibleDescription()
    assert "private storage" not in window.logging_workspace.statuses["Weekly review"].text()
