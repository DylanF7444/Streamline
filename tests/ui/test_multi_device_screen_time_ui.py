"""One device scope drives app/site totals, trends, history and the timeline."""

from datetime import date
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate
from test_multi_device_timeline_ui import PEER, seed
from test_screen_time_ui import ui  # noqa: F401

from personal_hub.metrics.contracts import MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch

pytestmark = pytest.mark.ui


def show(window, page, qtbot):
    window.resize(1200, 950)
    window.show_destination("Screen time")
    window.show()
    qtbot.wait(30)


def test_shared_scope_updates_totals_trends_history_and_timeline(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, page, qtbot)
    workspace = page.workspace
    assert workspace.device_source.currentData() is None
    assert page.total.text() == "2h 0m"
    assert sum(seconds for _, seconds in page.week.values) == 7200
    assert page.review.devices.rowCount() == 2
    page.review.device_toggle.click()
    assert page.review.devices.isVisible()
    assert {page.review.devices.item(i, 1).text() for i in range(2)} == {"1h 0m"}
    workspace.open_history(page)
    assert page.sessions.rowCount() == 2
    assert (
        "Work <laptop>" in page.sessions.item(1, 3).text()
        or "Work <laptop>" in page.sessions.item(0, 3).text()
    )
    workspace.device_source.setCurrentIndex(workspace.device_source.findData(PEER))
    assert page.total.text() == "1h 0m" and page.sessions.rowCount() == 1
    assert "Work <laptop>" in workspace.history_titles[0].text()
    assert "Work <laptop>" in page.sessions.item(0, 3).text()
    workspace.back()
    workspace.tabs.setCurrentIndex(1)
    assert page.browser.total.text() == "1h 0m"
    assert sum(seconds for _, seconds in page.browser.week.values) == 3600
    workspace.open_history(page.browser)
    assert page.browser.sessions.rowCount() == 1
    assert "Work <laptop>" in page.browser.sessions.item(0, 4).text()
    workspace.back()
    workspace.tabs.setCurrentIndex(2)
    assert set(workspace.day_timeline.sources) == {PEER}
    workspace.device_source.setCurrentIndex(0)
    assert len(workspace.day_timeline.intervals) == 4
    workspace.tabs.setCurrentIndex(0)
    assert page.total.text() == "2h 0m"
    workspace.tabs.setCurrentIndex(3)
    assert not workspace.source_controls.isVisible()
    workspace.tabs.setCurrentIndex(0)
    workspace.open_settings()
    assert not workspace.source_controls.isVisible()
    workspace.back()
    assert workspace.source_controls.isVisible()
    assert workspace.device_source.currentData() is None
    page.filter.setText("not recorded")
    assert not page.review.devices.rowCount()
    assert not any(seconds for _, seconds in page.week.values)


def test_phone_review_preserves_reporting_zone_and_does_not_invent_history(ui, qtbot):  # noqa: F811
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
    workspace.device_source.setCurrentIndex(workspace.device_source.findData("phone"))
    assert page.total.text() == "10m"
    assert page.apps.item(0, 0).text() == "org.reader"
    assert "Asia/Tokyo" in page.review.devices.item(0, 2).text()
    assert sum(seconds for _, seconds in page.week.values) == 600
    workspace.open_history(page)
    assert not page.sessions.rowCount()
    assert "Phone daily totals have no exact intervals" in page.detail_caption.text()
    workspace.back()
    workspace.tabs.setCurrentIndex(1)
    assert page.browser.total.text() == "No recorded usage"
    assert "Phone sources do not supply website history" in page.browser.review.scope.text()
    workspace.tabs.setCurrentIndex(2)
    assert not workspace.day_timeline.intervals
    assert "Asia/Tokyo" in workspace.timeline_daily.text()


@pytest.mark.parametrize("locked", [False, True])
def test_device_scope_and_hidden_contributions_clear_under_privacy(ui, qtbot, locked):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, page, qtbot)
    workspace = page.workspace
    workspace.device_source.setCurrentIndex(workspace.device_source.findData(PEER))
    workspace.tabs.setCurrentIndex(1)
    page.set_state(private=not locked, locked=locked)
    assert workspace.device_source.count() == 1
    assert not workspace.device_source.isEnabled()
    assert not workspace.device_labels
    for review in (page.review, page.browser.review):
        assert not review.devices.rowCount()
        assert not review.scope.text()
        assert not review.week.values
    assert all(not title.text() for title in workspace.history_titles)
    assert not page.sessions.rowCount() and not page.browser.sessions.rowCount()


def test_empty_date_selection_and_scaled_device_comparison_fit(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, page, qtbot)
    workspace = page.workspace
    workspace.device_source.setCurrentIndex(workspace.device_source.findData(PEER))
    page.start_date.setDate(QDate(2026, 11, 2))
    page.end_date.setDate(QDate(2026, 11, 2))
    assert workspace.device_source.currentData() == PEER
    assert page.total.text() == "No recorded usage"
    assert workspace.device_source.findData(hub.sync_service.device_id()) > 0
    window.resize(720, 520)
    window.apply_accessibility_preferences(text_scale=1.75, high_contrast=True, reduced_motion=True)
    for kind, review in ((0, page.review), (1, page.browser.review)):
        workspace.tabs.setCurrentIndex(kind)
        review.device_toggle.setChecked(True)
        qtbot.wait(30)
        assert page.horizontalScrollBar().maximum() == 0
