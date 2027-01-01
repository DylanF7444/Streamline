"""Unlocks and app switches in Screen time: recording, review, timeline and privacy."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import QDate, QPointF
from PySide6.QtWidgets import QMessageBox
from test_screen_time_ui import ui  # noqa: F401

from personal_hub.screen_time.collector import Observation
from personal_hub.screen_time.events import ObservedSwitch
from personal_hub.sync.contracts import SyncRecord, SyncSnapshot

pytestmark = pytest.mark.ui

STAMP = datetime(2026, 12, 30, 14, tzinfo=UTC)
FIXTURE = json.loads(
    (Path(__file__).parents[2] / "contracts" / "usage-events.fixture.json").read_text("utf-8")
)


def seed(hub, page):
    hub.settings.default_timezone = "UTC"
    hub.history_sync.configure("usage", True)
    incoming = SyncSnapshot(
        profile_id="synthetic",
        device_id="b" * 32,
        generated_at=STAMP,
        records=(
            SyncRecord(
                collection="usage_events",
                record_id=FIXTURE["identity"],
                updated_at=STAMP,
                payload=FIXTURE["payload"],
            ),
        ),
    )
    hub.history_sync.apply(incoming, hub.history_sync.validate(incoming))
    hub.usage_event_repository.record_switches(
        hub.sync_service.device_id(),
        [
            ObservedSwitch(STAMP + timedelta(hours=1), "editor.exe"),
            ObservedSwitch(STAMP + timedelta(hours=1, minutes=1), "browser.exe"),
            ObservedSwitch(STAMP + timedelta(hours=1, minutes=2), "editor.exe"),
        ],
    )
    for editor in (page.start_date, page.end_date):
        editor.setDate(QDate(2026, 12, 30))


def show(window, page, qtbot, tab):
    window.resize(1200, 950)
    window.show_destination("Screen time")
    window.show()
    page.workspace.tabs.setCurrentIndex(tab)
    qtbot.wait(30)


def cells(table):
    return [
        tuple(table.item(row, column).text() for column in range(table.columnCount()))
        for row in range(table.rowCount())
    ]


def test_review_counts_scope_paging_and_privacy(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, page, qtbot, 4)
    panel = page.workspace.usage_events
    assert page.workspace.source_controls.isVisible()
    assert panel.total.text() == "2 unlocks · 5 app switches"
    assert panel.unlock_hours.values[14] == 2 and panel.switch_hours.values[15] == 3
    assert panel.switch_hours.describe(15) == "15:00–16:00: 3 app switches"
    assert {row[1:] for row in cells(panel.devices)} == {("–", "3"), ("2", "2")}
    assert cells(panel.apps)[0][2] == "2"
    assert cells(panel.events)[0][3] == "Dec 30, 15:02:00"
    assert panel.events.item(0, 3).toolTip().startswith("2026-12-30T15:02:00")
    assert cells(panel.events)[-1][:2] == ("Unlocked", "")
    assert not panel.more.isVisible()
    source = page.workspace.device_source
    source.setCurrentIndex(source.findData(hub.sync_service.device_id()))
    assert panel.total.text() == "0 unlocks · 3 app switches"
    assert not panel.unlock_hours.isVisible() and panel.switch_hours.isVisible()
    page.start_date.setDate(QDate(2026, 12, 29))
    page.end_date.setDate(QDate(2026, 12, 29))
    assert panel.total.text() == "No unlocks or app switches recorded"
    page.end_date.setDate(QDate(2026, 12, 30))
    assert panel.events.rowCount() == 3
    window.set_privacy_masked(True)
    assert not panel.total.text() and not panel.events.rowCount() and not panel.apps.rowCount()
    assert not panel.switch_hours.values and not panel.switch_hours.accessibleDescription()
    window.set_privacy_masked(False)
    assert panel.events.rowCount() == 7  # Unmasking returns to all devices.


def test_load_more_reaches_every_event(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    hub.settings.default_timezone = "UTC"
    hub.usage_event_repository.record_switches(
        hub.sync_service.device_id(),
        [ObservedSwitch(STAMP + timedelta(seconds=i), f"app{i % 2}.exe") for i in range(250)],
    )
    for editor in (page.start_date, page.end_date):
        editor.setDate(QDate(2026, 12, 30))
    show(window, page, qtbot, 4)
    panel = page.workspace.usage_events
    assert panel.events.rowCount() == 200 and panel.more.isVisible()
    panel.more.click()
    assert panel.events.rowCount() == 250 and not panel.more.isVisible()


def test_timeline_marks_include_phones_without_timed_intervals(ui, qtbot):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    show(window, page, qtbot, 2)
    canvas = page.workspace.day_timeline
    assert len(canvas.marks) == 7 and "phone-7f3a" in canvas.source_labels
    assert "Triangles mark unlocks" in page.workspace.timeline_caption.text()
    left, width, lower, upper = canvas.plot_geometry()
    x = left + (STAMP - lower).total_seconds() / (upper - lower).total_seconds() * width + 1
    assert "Unlocked" in canvas.hover_details(QPointF(x, 40))
    assert not canvas.grab().isNull()
    window.set_privacy_masked(True)
    assert canvas.marks == ()


def test_foreground_changes_are_recorded_only_while_recording(ui, monkeypatch):  # noqa: F811
    hub, window, page = ui
    clock = [100.0]
    monkeypatch.setattr("personal_hub.screen_time.switches.time.monotonic", lambda: clock[0])
    current = ["editor.exe"]
    page.observer.sample = lambda: Observation(current[0])
    today = datetime.now(UTC).date()

    def saved():
        events = hub.usage_event_repository.events(
            today - timedelta(days=1), today + timedelta(days=1), "UTC"
        )
        return [event.app for event in reversed(events)]

    def visit(app):
        current[0] = app
        page.observe_switch()  # What the Windows foreground notification triggers.
        assert page.switch_timer.isActive()
        clock[0] += 1.1
        page.observe_switch()

    current[0] = "browser.exe"
    page.observe_switch()
    assert page.switches.last is None
    current[0] = "editor.exe"
    page.toggle.click()
    visit("browser.exe")
    page.tick()
    assert saved() == []  # Batched, not written for every switch.
    clock[0] += 61
    page.tick()
    assert saved() == ["browser.exe"]
    visit("mail.exe")
    page.toggle.click()  # Pausing saves what was already observed.
    assert saved() == ["browser.exe", "mail.exe"]
    current[0] = "editor.exe"
    page.observe_switch()
    assert page.switches.candidate is None and page.switches.last is None
    page.toggle.click()
    visit("browser.exe")
    page.close_runtime()
    assert saved()[-1] == "browser.exe"


def test_deleting_app_history_includes_this_range_of_switches(ui, monkeypatch):  # noqa: F811
    hub, window, page = ui
    seed(hub, page)
    prompts = []

    def answer(*arguments):
        prompts.append(arguments[2])
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", answer)
    page.delete_history()
    assert "1 hour(s) of app switches" in prompts[0]
    assert [record.platform for record in hub.usage_event_repository.all()] == ["android"]
