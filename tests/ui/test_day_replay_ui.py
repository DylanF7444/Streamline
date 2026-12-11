"""Native playback, accessibility, route gating and private presentation clearing."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import QWidget

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.metrics.contracts import MetricSource
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window

pytestmark = pytest.mark.ui


@pytest.fixture
def ui(qtbot, qapp, tmp_path):
    container = build_hub_container(
        HubSettings(data_dir=tmp_path / "hub", default_timezone="America/Chicago")
    )
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    yield container.controller, window, coordinator
    coordinator.shutdown()
    container.close()


def test_controls_single_cursor_dst_date_reset_and_reflection_preserved(ui, qtbot):
    hub, window, coordinator = ui
    start = datetime(2026, 11, 1, 5, tzinfo=UTC)
    hub.screen_time_repository.save(
        ScreenTimeSession(app="editor.exe", start=start, end=start + timedelta(hours=2))
    )
    hub.log_progress(description="Replay milestone", occurred_at=start + timedelta(minutes=30))
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 11, 1))
    panel = daily.replay
    assert panel.scrub.maximum() == 25 * 3600
    assert panel.cursor == start and "Paused" in panel.state.text()
    panel.scrub.setFocus()
    qtbot.keyClick(panel.scrub, Qt.Key.Key_Right)
    assert panel.cursor == start + timedelta(minutes=1)
    assert "60 seconds" in panel.stats.text()
    panel.speed.setCurrentIndex(1)
    panel.play.click()
    assert panel.timer.isActive() and panel.play.text() == "Pause"
    panel.advance(6)
    panel.play.click()
    assert not panel.timer.isActive() and panel.cursor == start + timedelta(minutes=31)
    assert any(
        "Replay milestone" in panel.timeline.item(i).text() for i in range(panel.timeline.count())
    )
    cursor = panel.cursor
    daily.body.setPlainText("Reflection remains editable during replay")
    assert daily.flush()
    coordinator.logging_coordinator.query("Summary")
    assert panel.cursor == cursor
    assert daily.body.toPlainText() == "Reflection remains editable during replay"
    panel.filters["app_usage"].click()
    assert "editor.exe" not in "\n".join(
        panel.timeline.item(i).text() for i in range(panel.timeline.count())
    )
    assert panel.cursor == cursor
    panel.restart.click()
    assert panel.cursor == start
    panel.scrub.setValue(panel.scrub.maximum())
    assert "Complete" in panel.state.text()
    daily.next.click()
    assert panel.projection.day == date(2026, 11, 2)
    assert panel.cursor == panel.projection.lower
    assert not panel.timer.isActive()
    assert panel.timeline.accessibleName() and panel.speed.accessibleName()


def test_route_cursor_online_map_gating_mask_lock_and_hide(ui, monkeypatch):
    from personal_hub.ui.desktop import map_browser

    class FakeMap(QWidget):
        status_changed = Signal(str)

        def __init__(self, parent, **options):
            super().__init__(parent)
            self.allowed = options["allowed"]
            self.stopped = False

        def set_route(self, features, *, fit=False):
            self.features = features

        def shutdown(self):
            self.stopped = True

    monkeypatch.setattr(map_browser, "MapBrowser", FakeMap)
    hub, window, coordinator = ui
    start = datetime(2026, 11, 1, 6, tzinfo=UTC)
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Test phone", metric_ids=("steps",))
    )
    hub.location_repository.clock = lambda: start + timedelta(hours=1)
    hub.location_repository.configure("phone", enabled=True)
    session = uuid4()
    records = tuple(
        LocationSample(
            record_id=uuid4(),
            session_id=session,
            recorded_at=start + timedelta(minutes=minute),
            latitude=41 + minute * 0.001,
            longitude=-87,
            accuracy_m=10,
            timezone="America/Chicago",
        )
        for minute in (0, 5)
    )
    hub.location_repository.ingest(LocationBatch(source_id="phone", records=records))
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 11, 1))
    panel = daily.replay
    assert panel.browser is None and not panel.features["features"]
    panel.scrub.setValue(3600)
    assert len(panel.features["features"]) == 2  # One revealed sample and current-position marker.
    assert "41.000000" in panel.position.text()
    assert "41.005000" not in panel.position.text()
    panel.load_map()
    browser = panel.browser
    assert browser and browser.allowed()
    hub.set_network_paused(True)
    panel.render_cursor()
    assert browser.stopped and panel.browser is None
    panel.load_map()
    assert panel.browser is None
    hub.set_network_paused(False)
    panel.load_map()
    browser = panel.browser
    window.set_privacy_masked(True)
    assert browser.stopped and panel.projection is None and panel.cursor is None
    assert not panel.timeline.count() and not panel.features["features"]
    assert not panel.position.text() and not panel.scrub.accessibleDescription()
    window.set_privacy_masked(False)
    coordinator.logging_coordinator.query("Summary")
    panel.scrub.setValue(3900)
    assert "41.005000" in panel.position.text()
    panel.play.click()
    window.set_locked(True)
    assert not panel.timer.isActive() and panel.projection is None
    window.set_locked(False)
    coordinator.logging_coordinator.query("Summary")
    panel.play.click()
    window.show_destination("Activity")
    assert not panel.timer.isActive() and panel.browser is None
