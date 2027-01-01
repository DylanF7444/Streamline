"""Native playback, accessibility, route gating and private presentation clearing."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate, QPoint, Qt, Signal
from PySide6.QtWidgets import QApplication, QWidget

from personal_hub.bootstrap import build_hub_container
from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.metrics.contracts import Measurement, MeasurementBatch, MetricSource, StepBucket
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch, PhoneUsageInterval
from personal_hub.playback.contracts import PlaybackInterval
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.screen_time.events import ObservedSwitch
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
    hub.sync_service.set_provider_relay_role("consumer")
    assert hub.network_requests_paused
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


def test_taipei_day_gps_marker_first_fix_stale_gap_and_gif_export(ui, qtbot, tmp_path, monkeypatch):
    hub, window, _coordinator = ui
    start = datetime(2026, 12, 26, 1, tzinfo=UTC)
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
            recorded_at=start + timedelta(seconds=seconds),
            latitude=25.04 if provider == "gps" else 26.0,
            longitude=121.53 + seconds * 0.00001,
            accuracy_m=8,
            timezone="America/Chicago",
            provider=provider,
        )
        for seconds, provider in ((0, "gps"), (5, "network"), (10, "gps"))
    )
    hub.location_repository.ingest(LocationBatch(source_id="phone", records=records))
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 12, 26))
    panel = daily.replay
    assert not panel.projection.routes
    panel.timezone.setCurrentIndex(panel.timezone.findData("Asia/Taipei"))
    assert panel.projection.routes and panel.projection.timezone == "Asia/Taipei"
    assert panel.gif_export.isEnabled()
    extent = panel.preview.extent
    panel.first_gps.click()
    assert "09:00:01" in panel.state.text()
    panel.scrub.setValue(9 * 3600 + 6)
    assert "25.040000" in panel.position.text() and "26.000000" not in panel.position.text()
    assert panel.preview.extent == extent
    panel.scrub.setValue(9 * 3600 + 90)
    assert "GPS gap" in panel.position.text()
    assert panel.preview.extent == extent
    path = tmp_path / "day.gif"
    panel.start_gif_export(str(path))
    assert not panel.gif_export.isEnabled()
    qtbot.waitUntil(lambda: panel._gif_job is None, timeout=20000)
    assert path.read_bytes().startswith(b"GIF89a") and "exported" in panel.gif_status.text()
    from threading import Event

    from personal_hub.location_history.replay_gif import ExportCancelled
    from personal_hub.ui.desktop import day_replay

    entered, release, completed = Event(), Event(), Event()

    def blocked_export(_projection, _destination, *, allowed):
        entered.set()
        try:
            assert release.wait(5)
            assert not allowed()
            raise ExportCancelled()
        finally:
            completed.set()

    monkeypatch.setattr(day_replay, "export_day_gif", blocked_export)
    cancelled_path = tmp_path / "cancelled.gif"
    panel.start_gif_export(str(cancelled_path))
    qtbot.waitUntil(entered.is_set, timeout=5000)
    window.set_privacy_masked(True)
    release.set()
    qtbot.waitUntil(completed.is_set, timeout=5000)
    assert not cancelled_path.exists()
    assert not panel.gif_status.text() and panel.preview.extent is None


def test_weak_gps_and_network_fallback_are_visible_with_uncertainty(ui):
    hub, window, _coordinator = ui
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
            recorded_at=start + timedelta(seconds=seconds),
            latitude=25.04,
            longitude=121.53,
            accuracy_m=accuracy,
            timezone="America/Chicago",
            provider=provider,
        )
        for seconds, provider, accuracy in ((0, "gps", 250), (40, "network", 1000), (50, "gps", 8))
    )
    hub.location_repository.ingest(LocationBatch(source_id="phone", records=records))
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 11, 1))
    panel = daily.replay
    panel.first_gps.click()
    assert "Approximate gps position" in panel.position.text()
    marker = panel.features["features"][-1]
    assert marker["properties"]["approximate"]
    assert marker["properties"]["accuracy_m"] == 250
    assert marker["properties"]["uncertainty_zoom0"] > 0
    panel.scrub.setValue(3600 + 41)
    assert "Approximate network position" in panel.position.text()
    assert all(f["geometry"]["type"] == "Point" for f in panel.features["features"])
    panel.scrub.setValue(3600 + 51)
    assert "Last observed GPS position" in panel.position.text()
    assert not panel.features["features"][-1]["properties"]["approximate"]


def test_visual_timeline_scrubs_device_apps_sites_media_and_steps_without_gps(ui, qtbot):
    hub, window, _coordinator = ui
    day = date(2026, 11, 1)
    lower = datetime(2026, 11, 1, 5, tzinfo=UTC)
    start = lower + timedelta(hours=8)
    end = start + timedelta(minutes=10)
    local = hub.sync_service.device_id()
    hub.screen_time_repository.save(ScreenTimeSession(app="editor.exe", start=start, end=end))
    hub.browser_time_repository.save(
        BrowserTimeSession(browser="chrome", domain="example.com", start=start, end=end)
    )
    hub.playback_repository.save(
        PlaybackInterval(
            device_id=local,
            platform="windows",
            app="player.exe",
            title="Synthetic episode",
            start=start,
            end=end,
        )
    )
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Test phone", metric_ids=("steps",))
    )
    hub.phone_usage_repository.configure("phone", True)
    hub.phone_usage_repository.ingest(
        PhoneUsageBatch(
            source_id="phone",
            records=(
                PhoneUsage(
                    record_id=uuid4(),
                    day=day,
                    timezone="America/Chicago",
                    app="org.reader",
                    duration_millis=600_000,
                    revision=1,
                    intervals=(PhoneUsageInterval(start=start, end=end),),
                ),
            ),
        )
    )
    step_end = start + timedelta(minutes=15)
    hub.metrics_repository.ingest(
        MeasurementBatch(
            format="personal-hub-metrics-v2",
            source_id="phone",
            records=(
                Measurement(
                    record_id="steps:America/Chicago:2026-11-01",
                    metric_id="steps",
                    revision=1,
                    value=42,
                    unit="count",
                    start=lower,
                    end=lower + timedelta(hours=25),
                    timezone="America/Chicago",
                    reporting_date=day,
                    step_buckets=(StepBucket(start=start, end=step_end, count=42),),
                ),
            ),
        )
    )
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 11, 1))
    panel = daily.replay
    chart = panel.day_timeline
    assert len(chart.lanes) == 5 and not panel.projection.routes
    assert panel.gif_export.isEnabled() and not panel.map_group.isVisible()
    qtbot.waitUntil(lambda: chart.width() > 250)
    left, width = chart.plot_bounds()
    target = 8 * 3600 + 5 * 60
    x = round(left + target / panel.scrub.maximum() * width)
    qtbot.mouseClick(chart, Qt.MouseButton.LeftButton, pos=QPoint(x, 70))
    assert abs((panel.cursor - (start + timedelta(minutes=5))).total_seconds()) < 100
    for text in (
        "editor.exe",
        "example.com",
        "Synthetic episode",
        "Test phone",
        "org.reader",
        "This PC",
    ):
        assert text in panel.now.text()
    assert "Timestamped steps: 0 count" in panel.stats.text()
    panel.scrub.setValue(8 * 3600 + 15 * 60)
    assert "Timestamped steps: 42 count" in panel.stats.text()
    assert "Nothing recorded at the cursor" in panel.now_note.text()
    assert "600 seconds" in panel.usage_values.text()
    qtbot.keyClick(chart, Qt.Key.Key_Home)
    assert panel.cursor == lower and "editor.exe" not in panel.now.text()
    assert not panel.usage_values.text().endswith("600 seconds")
    qtbot.keyClick(chart, Qt.Key.Key_End)
    assert panel.cursor == panel.projection.upper
    panel.filters["site_usage"].click()
    assert all(key[1] != "site_usage" for key, _ in chart.lanes)
    window.set_privacy_masked(True)
    assert not chart.lanes and chart.projection is None
    assert not panel.now.text() and not panel.usage_values.text()


def test_dense_day_totals_are_tabbed_selectable_and_clear_on_privacy(ui, qtbot):
    hub, window, _coordinator = ui
    source = "synthetic-phone-original-source"
    day = date(2026, 11, 1)
    lower = datetime(2026, 11, 1, 5, tzinfo=UTC)
    hub.metrics_repository.enroll(
        MetricSource(source_id=source, name="Test phone", metric_ids=("steps",))
    )
    hub.phone_usage_repository.configure(source, True)
    hub.phone_usage_repository.ingest(
        PhoneUsageBatch(
            source_id=source,
            records=tuple(
                PhoneUsage(
                    record_id=uuid4(),
                    day=day,
                    timezone="America/Chicago",
                    app=f"org.example.application{index:02}",
                    duration_millis=(index + 1) * 60_000,
                    revision=1,
                    intervals=(PhoneUsageInterval(start=lower, end=lower + timedelta(minutes=1)),)
                    if index == 0
                    else (),
                )
                for index in range(30)
            ),
        )
    )
    window.resize(1280, 900)
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 11, 1))
    panel = daily.replay
    panel.scrub.setValue(30)
    assert panel.details.currentIndex() == 0 and not panel.records.isVisible()
    assert panel.daily_values.table.rowCount() == 30
    assert panel.daily_values.table.item(0, 0).text() == "org.example.application29"
    reported = next(row for row in panel.stats.rows if row.label == "Apps reported")
    assert (reported.cursor, reported.day) == ("—", "7h 45m")
    assert any(row.label == "App time" and row.unrecorded for row in panel.stats.rows)
    requests = []
    panel.requested.connect(lambda action, payload: requests.append(action))
    panel.now.table.setCurrentCell(0, 0)
    assert source in panel.now.detail.toPlainText()
    panel.scrub.setValue(31)
    assert panel.now.table.currentRow() == 0
    panel.details.setCurrentIndex(2)
    panel.daily_values.table.setCurrentCell(0, 0)
    for value in ("America/Chicago", source, "timing within the day is unavailable"):
        assert value in panel.daily_values.detail.toPlainText()
    panel.details.setCurrentWidget(panel.records)
    panel.timeline.setCurrentRow(0)
    assert panel.timeline_detail.toPlainText()
    assert not requests  # Presentation changes do not query or contact a source.
    panel.details.setCurrentIndex(0)
    qtbot.wait(50)
    assert panel.now.table.geometry().bottom() < panel.now.detail.y()
    evidence = Path(".benchmark-data/daily-overview-layout")
    evidence.mkdir(parents=True, exist_ok=True)
    assert panel.grab().save(str(evidence / "replay-summary.png"))
    panel.details.setCurrentIndex(2)
    qtbot.wait(50)
    assert panel.grab().save(str(evidence / "day-totals.png"))
    window.apply_accessibility_preferences(text_scale=1.75, high_contrast=True, reduced_motion=True)
    window.resize(720, 460)
    for index in range(panel.details.count()):
        panel.details.setCurrentIndex(index)
        # The resized page can need a second layout pass on a busy machine.
        qtbot.waitUntil(
            lambda: window.page_widgets["Summary"].horizontalScrollBar().maximum() == 0,
            timeout=1000,
        )
    labels = tuple(label for row in panel.stats.values for label in row)
    assert labels
    window.set_privacy_masked(True)
    for view in (panel.now, panel.usage_values, panel.daily_values, panel.coverage):
        assert view.table.rowCount() == 0 and not view.text()
        assert not view.detail.toPlainText()
    assert not panel.stats.text() and all(
        not label.toolTip() and not label.text() for label in labels
    )
    assert not panel.timeline_detail.toPlainText() and not panel.timeline.count()
    assert panel.details.tabText(2) == "Day totals"


def full_day(hub, start):
    """One record for every lane, so the replay has its usual height, plus a route."""
    local = hub.sync_service.device_id()
    end = start + timedelta(minutes=10)
    hub.screen_time_repository.save(ScreenTimeSession(app="editor.exe", start=start, end=end))
    hub.browser_time_repository.save(
        BrowserTimeSession(browser="chrome", domain="example.com", start=start, end=end)
    )
    hub.playback_repository.save(
        PlaybackInterval(
            device_id=local,
            platform="windows",
            app="player.exe",
            title="Song",
            start=start,
            end=end,
        )
    )
    hub.log_progress(description="Replay milestone", occurred_at=start)
    hub.usage_event_repository.record_switches(
        local,
        [ObservedSwitch(start + timedelta(minutes=m), f"app{m}.exe") for m in (1, 2, 30)],
    )
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Test phone", metric_ids=("steps",))
    )
    hub.location_repository.clock = lambda: start + timedelta(hours=1)
    hub.location_repository.configure("phone", enabled=True)
    session = uuid4()
    hub.location_repository.ingest(
        LocationBatch(
            source_id="phone",
            records=tuple(
                LocationSample(
                    record_id=uuid4(),
                    session_id=session,
                    recorded_at=start + timedelta(seconds=30 * index),
                    latitude=41 + index * 0.001,
                    longitude=-87,
                    accuracy_m=10,
                    timezone="America/Chicago",
                )
                for index in range(4)
            ),
        )
    )


@pytest.mark.parametrize("size", [(1280, 820), (1920, 1032), (1100, 720)])
def test_replay_fits_one_screen_beside_stationary_day_statistics(ui, qtbot, size):
    hub, window, _coordinator = ui
    start = datetime(2026, 11, 3, 15, tzinfo=UTC)
    full_day(hub, start)
    window.resize(*size)
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 11, 3))
    panel, page = daily.replay, window.page_widgets["Summary"]
    qtbot.waitUntil(panel.map_group.isVisible)
    qtbot.wait(20)

    def shown(widget):
        return widget.visibleRegion().boundingRect().size() == widget.size()

    assert page.verticalScrollBar().value() == 0 and page.horizontalScrollBar().maximum() == 0
    for widget in (panel, panel.play, panel.day_timeline, panel.details, panel.map_status):
        assert shown(widget), widget
    stats = daily.day_stats
    if size[0] < 1280:
        # Too narrow for both: the statistics follow the replay instead of squeezing it.
        assert page.pinned is None and stats.parentWidget() is daily
        assert stats.mapTo(page.widget(), QPoint()).y() > panel.geometry().bottom()
        return
    assert page.pinned is stats and shown(stats)
    place = stats.geometry()
    page.verticalScrollBar().setValue(page.verticalScrollBar().maximum())
    assert page.verticalScrollBar().value() > 0
    assert stats.geometry() == place and shown(stats)


def test_day_statistics_keep_whole_day_values_while_cursor_values_advance(ui):
    hub, window, _coordinator = ui
    lower = datetime(2026, 11, 3, 6, tzinfo=UTC)
    start = lower + timedelta(hours=9)
    full_day(hub, start)
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 11, 3))
    panel = daily.replay

    def values():
        return {row.label: (row.cursor, row.day) for row in panel.stats.rows}

    assert values()["App time"] == ("0 s", "10m 0s")
    assert values()["App switches"] == ("0", "3")
    widgets = [label for row in panel.stats.values for label in row]
    panel.scrub.setValue(9 * 3600 + 5 * 60)
    assert values()["App time"] == ("5m 0s", "10m 0s")
    assert values()["App switches"] == ("2", "3")
    # Playback updates the labels in place rather than rebuilding the panel.
    assert widgets == [label for row in panel.stats.values for label in row]
    top = {row.label: (row.cursor, row.day) for row in panel.top_usage.rows}
    assert top["Editor"] == ("5m 0s", "10m 0s")
    assert "Progress entries: 1" in daily.facts.toPlainText()
    panel.timezone.setCurrentIndex(panel.timezone.findData("Asia/Taipei"))
    assert "Asia/Taipei" in panel.stats_note.text()
    assert "America/Chicago" in panel.stats_note.text()

    window.set_privacy_masked(True)
    assert not daily.day_stats.isVisible()
    assert not panel.stats.text() and not panel.top_usage.rows and not panel.stats_note.text()
    assert not panel.day_events and not panel.day_rows and not panel.day_usage
    # Resizing past the point where the panel moves must not reveal it.
    page = window.page_widgets["Summary"]
    for width in (1100, 1280):
        window.resize(width, 820)
        QApplication.processEvents()
        assert (page.pinned is None) == (width == 1100)
        assert not daily.day_stats.isVisible()
    window.set_privacy_masked(False)
    assert daily.day_stats.isVisible() and values()["App switches"][1] == "3"
