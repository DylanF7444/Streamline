"""Motion never delays input, never shows hidden content and stops on request."""

from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtWidgets import (
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.metrics.contracts import MetricSource
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.ui.desktop import motion
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.day_replay import DATA_MS, FRAME_MS
from personal_hub.ui.desktop.main_window import create_main_window
from personal_hub.ui.desktop.motion import MOTION, Morph, SurfaceTransition, Tween
from personal_hub.ui.desktop.motion_widgets import ListMotion, RollingLabel, animate_tabs

pytestmark = pytest.mark.ui


@pytest.fixture
def page(qtbot):
    widget = QWidget()
    widget.resize(320, 240)
    QVBoxLayout(widget)
    qtbot.addWidget(widget)
    widget.show()
    qtbot.waitExposed(widget)
    return widget


@pytest.mark.parametrize("setting", ["set_reduced", "set_system_reduced"])
def test_either_setting_finishes_running_motion_and_prevents_more(page, qtbot, setting):
    tween = Tween(page, duration=5000)
    assert tween.play() and tween.active and tween.progress < 1
    getattr(MOTION, setting)(True)
    assert not tween.active and tween.progress == 1
    assert not tween.play() and tween.progress == 1
    getattr(MOTION, setting)(False)
    assert tween.play()


def test_both_settings_must_allow_motion():
    MOTION.set_reduced(True)
    MOTION.set_system_reduced(True)
    MOTION.set_reduced(False)
    assert not MOTION.enabled
    MOTION.set_system_reduced(False)
    assert MOTION.enabled


def test_every_timing_is_short():
    assert max(motion.QUICK_MS, motion.ENTER_MS, motion.MOVE_MS, motion.DRAW_MS) < 400


def test_morph_starts_from_what_is_on_screen(page):
    bars = Morph(page, duration=5000)
    bars.move_to({"a": 10.0})
    MOTION.settle()
    assert bars.value("a") == 10
    bars.move_to({"a": 20.0, "b": 4.0})
    assert bars.active
    assert 10 <= bars.value("a") < 20 and 0 <= bars.value("b") < 4
    MOTION.settle()
    assert (bars.value("a"), bars.value("b")) == (20, 4)


def test_rolling_total_is_final_at_once(page):
    label = RollingLabel("1h 05m")
    page.layout().addWidget(label)
    label.setText("2h 45m")
    assert label.text() == "2h 45m"
    label.grab()
    label.clear()
    assert label.text() == "" and label._previous == "" and not label._rolls.active


def test_page_picture_lets_clicks_through_and_is_dropped(page, qtbot):
    button = QPushButton("Save")
    page.layout().addWidget(button)
    pressed = []
    button.clicked.connect(lambda: pressed.append(True))
    transition = SurfaceTransition(page, duration=5000)
    transition.capture()
    transition.start()
    qtbot.waitUntil(lambda: transition.cover.picture is not None, timeout=2000)
    assert page.childAt(button.geometry().center()) is button
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert pressed == [True]
    MOTION.set_reduced(True)
    assert transition.cover.isHidden() and transition.cover.picture is None


def rows(target, *names):
    target.clear()
    for name in names:
        item = QListWidgetItem(name)
        item.setData(Qt.ItemDataRole.UserRole, name)
        target.addItem(item)


def test_list_glide_accepts_input_and_forgets_the_old_rows(page, qtbot):
    target = QListWidget()
    page.layout().addWidget(target)
    glide = ListMotion(target, duration=5000)
    rows(target, "one", "two", "three")
    qtbot.wait(20)
    glide.capture()
    rows(target, "one", "three")
    glide.play()
    qtbot.waitUntil(lambda: glide.new is not None, timeout=2000)
    assert target.count() == 2
    spot = target.visualItemRect(target.item(1)).center()
    qtbot.mouseClick(target.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    assert target.currentItem().text() == "three"
    with MOTION.suspended():
        assert glide.isHidden() and glide.old is None and glide.new is None
        glide.capture()
        rows(target, "hidden")
        glide.play()
        assert glide.old is None and glide.isHidden()


def test_unchanged_list_does_not_animate(page, qtbot):
    target = QListWidget()
    page.layout().addWidget(target)
    glide = ListMotion(target)
    rows(target, "one", "two")
    qtbot.wait(20)
    glide.capture()
    rows(target, "one", "two")
    glide.play()
    assert not glide.tween.active and glide.old is None


def test_tab_underline_reaches_the_chosen_tab(page, qtbot):
    tabs = QTabWidget()
    for name in ("First", "Second", "Third"):
        tabs.addTab(QLabel(name), name)
    page.layout().addWidget(tabs)
    animate_tabs(tabs)
    qtbot.wait(20)
    tabs.setCurrentIndex(2)
    assert tabs.currentWidget().text() == "Third"
    MOTION.settle()
    qtbot.wait(20)
    mark = tabs.tabBar().findChild(QWidget, "motionIndicator")
    chosen = tabs.tabBar().tabRect(2)
    assert chosen.left() <= mark.geometry().center().x() <= chosen.right()


@pytest.fixture
def replay(qtbot, qapp, tmp_path):
    container = build_hub_container(
        HubSettings(data_dir=tmp_path / "hub", default_timezone="America/Chicago")
    )
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    hub = container.controller
    start = datetime(2026, 11, 10, 14, tzinfo=UTC)
    for index in range(4):
        begin = start + timedelta(minutes=20 * index)
        hub.screen_time_repository.save(
            ScreenTimeSession(app="editor.exe", start=begin, end=begin + timedelta(minutes=10))
        )
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Test phone", metric_ids=("steps",))
    )
    hub.location_repository.configure("phone", enabled=True)
    walk = uuid4()
    hub.location_repository.ingest(
        LocationBatch(
            source_id="phone",
            records=tuple(
                LocationSample(
                    record_id=uuid4(),
                    session_id=walk,
                    recorded_at=start + timedelta(seconds=second),
                    latitude=41.9 + second / 100000,
                    longitude=-87.6,
                    accuracy_m=5,
                    provider="gps",
                    timezone="America/Chicago",
                )
                # Ten joined fixes, then a gap longer than the joining limit.
                for second in (*range(0, 300, 30), *range(1800, 2100, 30))
            ),
        )
    )
    window.resize(1280, 820)
    window.show()
    window.show_destination("Summary")
    window.logging_workspace.daily.select_day(QDate(2026, 11, 10))
    MOTION.settle()
    qapp.processEvents()
    yield window, window.logging_workspace.daily.replay, start
    coordinator.shutdown()
    container.close()


def at(panel, moment):
    panel.scrub.setValue(int((moment - panel.projection.lower).total_seconds()))


def test_frames_between_data_only_move_the_cursor(replay, monkeypatch):
    _, panel, start = replay
    at(panel, start + timedelta(seconds=40))
    panel.toggle_play()
    assert panel.timer.interval() == FRAME_MS
    calls = []
    for name in ("stats_through", "usage_through", "routes_through", "active_at"):
        original = getattr(type(panel.projection), name)
        monkeypatch.setattr(
            type(panel.projection),
            name,
            lambda self, *a, _name=name, _original=original: (
                calls.append(_name) or _original(self, *a)
            ),
        )
    monkeypatch.setattr(panel, "data_pause", 10**6)
    before = panel.cursor
    for _ in range(5):
        panel.tick()
    assert panel.cursor > before and calls == []
    assert panel.day_timeline.cursor == panel.cursor
    panel.pause()
    # Pausing always leaves the numbers at the exact cursor.
    assert set(calls) == {"stats_through", "usage_through", "routes_through", "active_at"}
    assert panel._rendered == panel.cursor


def test_playback_keeps_the_selected_speed(replay, qtbot):
    _, panel, start = replay
    at(panel, start)
    began = perf_counter()
    panel.toggle_play()
    qtbot.wait(700)
    panel.tick()
    passed = perf_counter() - began
    shown = (panel.cursor - start).total_seconds() / panel.speed.currentData()
    panel.pause()
    assert shown == pytest.approx(passed, abs=0.03)


def test_without_motion_replay_steps_with_its_data(replay):
    _, panel, start = replay
    MOTION.set_reduced(True)
    at(panel, start)
    panel.toggle_play()
    assert panel.timer.interval() == DATA_MS
    panel.tick()
    assert panel._rendered == panel.cursor
    assert not panel.day_timeline.glide.active and not panel.play.turn.active


def test_jump_glides_the_playhead_but_not_the_time(replay):
    _, panel, start = replay
    at(panel, start + timedelta(hours=1))
    line = panel.day_timeline
    assert panel.cursor == start + timedelta(hours=1) == line.cursor
    assert line.glide.active
    MOTION.settle()
    assert line._shown_seconds() == (panel.cursor - panel.projection.lower).total_seconds()


def test_dragging_follows_the_pointer_and_ends_on_exact_numbers(replay, qtbot):
    _, panel, start = replay
    line = panel.day_timeline
    left, width = line.plot_bounds()[:2]
    y = line.height() // 2
    qtbot.mousePress(line, Qt.MouseButton.LeftButton, pos=QPoint(int(left + width * 0.2), y))
    for share in (0.3, 0.4, 0.5, 0.6):
        qtbot.mouseMove(line, QPoint(int(left + width * share), y))
    qtbot.mouseRelease(line, Qt.MouseButton.LeftButton, pos=QPoint(int(left + width * 0.6), y))
    assert not line.dragging and not panel.scrub_timer.isActive()
    assert panel._rendered == panel.cursor == line.cursor


def test_records_list_keeps_its_rows_while_the_day_advances(replay):
    _, panel, start = replay
    at(panel, start + timedelta(minutes=5))
    first, count = panel.timeline.item(0), panel.timeline.count()
    at(panel, start + timedelta(minutes=45))
    assert panel.timeline.item(0) is first and panel.timeline.count() > count
    texts = [panel.timeline.item(i).text() for i in range(panel.timeline.count())]
    panel.timeline_signature = None
    panel.render_cursor()
    assert texts == [panel.timeline.item(i).text() for i in range(panel.timeline.count())]
    at(panel, start + timedelta(minutes=5))
    assert panel.timeline.count() == count


def test_route_does_not_move_through_a_gap(replay):
    _, panel, start = replay
    at(panel, start + timedelta(seconds=45))
    assert panel._on_track and panel.preview._trail
    at(panel, start + timedelta(minutes=15))
    assert not panel._on_track or not panel.preview._trail


def test_masking_mid_animation_leaves_nothing_behind(replay, qapp):
    window, panel, start = replay
    at(panel, start + timedelta(seconds=45))
    panel.toggle_play()
    panel.tick()
    window.set_privacy_masked(True)
    assert not panel.timer.isActive() and panel.projection is None
    assert panel.tracks == () and not panel.preview._trail
    assert not panel.day_timeline.glide.active
    for cover in window.findChildren(ListMotion):
        assert cover.old is None and cover.new is None
