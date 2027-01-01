"""Keyboard-accessible playback of a read-only local day projection."""

from bisect import bisect_right
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import timedelta
from math import cos, radians
from threading import Event
from zoneinfo import ZoneInfo, available_timezones

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from personal_hub.location_history.replay_gif import ExportCancelled, export_day_gif
from personal_hub.location_history.routes import precise_gps, route_tracks, track_between
from personal_hub.places.contracts import MapPosition
from personal_hub.screen_time.names import friendly_name
from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.day_stats import ElidedLabel, StatGrid, StatRow
from personal_hub.ui.desktop.device_labels import device_origin_label
from personal_hub.ui.desktop.motion import ENTER_MS, MOTION, STANDARD, Tween
from personal_hub.ui.desktop.motion_widgets import animate_tabs
from personal_hub.ui.desktop.readable import ReadableList, ReadableText, present_item
from personal_hub.ui.desktop.replay_details import (
    STAT_GLYPHS,
    ReplayCounters,
    ReplayFactsTable,
    replay_value,
)
from personal_hub.ui.desktop.replay_timeline import KINDS, ReplayTimeline
from personal_hub.ui.desktop.travel_panel import RoutePreview

SOURCES = (
    ("activity", "Activity"),
    ("app_usage", "PC apps"),
    ("site_usage", "Websites"),
    ("steps", "Steps"),
    ("travel", "Recorded route"),
    ("phone_usage", "Phone apps"),
    ("calendar", "Scheduled calendar"),
    ("playback", "Media playing"),
)
KIND_GLYPHS = {
    **STAT_GLYPHS,
    "activity": "Activity",
    "travel": "route",
    "calendar": "Calendar",
}
RECORDS_TAB = 4
TOP_USAGE = 6
FRAME_MS = 16  # The playhead and route marker.
DATA_MS = 250  # Every number, table and list; reading them is far more work than drawing.
SCRUB_MS = 60  # The same data while a drag is still moving.


class PlayButton(QPushButton):
    """Play and Pause, whose sign turns from one into the other."""

    def __init__(self, text):
        super().__init__(text)
        blank = QPixmap(16, 16)
        blank.fill(Qt.GlobalColor.transparent)
        # The style keeps this room for the sign and centers it with the text.
        self.setIcon(QIcon(blank))
        self.setIconSize(QSize(16, 16))
        self.playing = False
        self.turn = Tween(self, duration=ENTER_MS, curve=STANDARD, waits=False)

    def set_playing(self, playing):
        if playing != self.playing:
            self.playing = playing
            self.setText("Pause" if playing else "Play")
            self.turn.play()

    def paintEvent(self, event):
        super().paintEvent(event)
        bars = self.turn.progress if self.playing else 1 - self.turn.progress
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().buttonText())
        used = 16 + 4 + self.fontMetrics().horizontalAdvance(self.text())
        left, top = (self.width() - used) / 2, (self.height() - 12) / 2
        halves = (
            (
                ((0, 0), (0.5, 0.25), (0.5, 0.75), (0, 1)),
                ((0.05, 0), (0.37, 0), (0.37, 1), (0.05, 1)),
            ),
            (
                ((0.5, 0.25), (1, 0.5), (1, 0.5), (0.5, 0.75)),
                ((0.63, 0), (0.95, 0), (0.95, 1), (0.63, 1)),
            ),
        )
        for triangle, bar in halves:
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(
                            left + 2 + 12 * (a[0] + (b[0] - a[0]) * bars),
                            top + 12 * (a[1] + (b[1] - a[1]) * bars),
                        )
                        for a, b in zip(triangle, bar, strict=True)
                    ]
                )
            )


class DayReplayPanel(QGroupBox):
    requested = Signal(str, object)
    gif_result = Signal(object)

    def __init__(self, parent=None):
        super().__init__("Day Replay", parent)
        self.projection = None
        self.controller = None
        self.browser = None
        self.cursor = None
        self.private = False
        self.limit = 200
        self.local_device_id = ""
        # Supplied by the Screen time page, which owns the names, rules and icon caches.
        self.identify = lambda kind, identity, device: (
            friendly_name(identity, website=kind == "site_usage"),
            None,
        )
        self._identities = {}
        self.device_labels = {}
        self.timeline_signature = None
        self.features = {"type": "FeatureCollection", "features": []}
        self.tracks = ()
        self._rendered = None  # The cursor whose data is on screen; frames may be ahead of it.
        self._on_track = False
        self._map_joined = None
        self._gif_job = None
        self._gif_pool = None
        self.gif_result.connect(self._gif_finished)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(6)
        self.controls = QGridLayout()
        self.play = PlayButton("Play")
        self.restart = QPushButton("Restart")
        self.speed = WheelSafeComboBox()
        for speed in (60, 300, 900, 3600):
            self.speed.addItem(f"{speed}×", speed)
        self.speed.setAccessibleName("Replay speed in recorded seconds per second")
        self.timezone = WheelSafeComboBox()
        self.timezone.setSizeAdjustPolicy(
            WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.timezone.setMinimumContentsLength(12)
        self.timezone.setAccessibleName("Replay timezone and local day boundary")
        self.timezone.addItem("Hub timezone", None)
        for name in sorted(available_timezones()):
            self.timezone.addItem(name, name)
        self.timezone.currentIndexChanged.connect(self.filter_changed)
        self.sources_button = QPushButton("Sources")
        self.sources_button.setAccessibleName("Choose the sources shown in replay")
        self.sources_button.clicked.connect(self.show_sources)
        self.gif_export = QPushButton("Export GIF…")
        self.gif_export.setAccessibleName(
            "Export selected day's timeline, selected statistics and travel as GIF"
        )
        self.gif_export.setToolTip(
            "GIF includes checked sources, device activity, stats and any GPS route. "
            "Export stays offline and preserves recording gaps."
        )
        self.gif_export.clicked.connect(self.export_gif)
        self.control_row = (
            self.play,
            self.restart,
            self.speed,
            self.timezone,
            self.sources_button,
            self.gif_export,
        )
        layout.addLayout(self.controls)
        position = QHBoxLayout()
        self.state = QLabel("Paused · choose a day")
        self.state.setAccessibleName("Playback state and local-time cursor")
        self.state.setWordWrap(True)
        self.scrub = QSlider(Qt.Orientation.Horizontal)
        self.scrub.setAccessibleName("Replay time in elapsed seconds since local midnight")
        self.scrub.setSingleStep(60)
        self.scrub.setPageStep(3600)
        self.scrub.setMinimumWidth(120)
        position.addWidget(self.state, 3)
        position.addWidget(self.scrub, 4)
        layout.addLayout(position)
        self.day_timeline = ReplayTimeline()
        self.day_timeline.seek.connect(self.scrub.setValue)
        self.day_timeline.drag_finished.connect(self.finish_scrub)
        self.timeline_scroll = QScrollArea()
        self.timeline_scroll.setWidgetResizable(True)
        self.timeline_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.timeline_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.timeline_scroll.setWidget(self.day_timeline)
        layout.addWidget(self.timeline_scroll, 1)
        self.timeline_note = ElidedLabel()
        self.timeline_note.setObjectName("dayStatStatus")
        layout.addWidget(self.timeline_note)
        self.filters = {}
        self.compact = False
        # A popup keeps the choices one click away without a permanent block of checkboxes.
        self.sources_popup = QFrame(self, Qt.WindowType.Popup)
        self.sources_popup.setObjectName("replaySourcesPopup")
        self.sources_popup.setAccessibleName("Replay sources")
        self.filter_layout = QVBoxLayout(self.sources_popup)
        for key, label in SOURCES:
            self._add_filter(key, label, checked=key != "calendar")
        # Stationary counterparts, shown in the day statistics panel beside the replay.
        self.stats = ReplayCounters()
        self.stats.setAccessibleName("Cumulative replay statistics with source and device")
        self.top_usage = StatGrid(row_height=24)
        self.top_usage.setAccessibleName("Most used apps and websites for the day")
        self.stats_note = QLabel()
        self.stats_note.setObjectName("dayStatStatus")
        self.stats_note.setTextFormat(Qt.TextFormat.PlainText)
        self.stats_note.setWordWrap(True)
        self.whole_day = {}
        self.day_rows = ()
        self.day_usage = ()
        self.day_events = {}
        self.lower_area = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.lower_area.setSpacing(12)
        layout.addLayout(self.lower_area, 2)
        self.details = QTabWidget()
        animate_tabs(self.details)
        self.details.setAccessibleName("Replay detail views")
        self.details.setMinimumHeight(170)
        self.details.tabBar().setUsesScrollButtons(True)
        self.now, self.now_note = self.detail_tab(
            "Now",
            "Observed activity at cursor",
            ["Observed activity", "Kind", "Device"],
            "No app, website or playing-media observations at this cursor.",
        )
        self.usage_values, self.usage_note = self.detail_tab(
            "Apps",
            "App and website time through replay cursor",
            ["App / website", "Time", "Kind", "Device"],
            "Time up to the cursor.",
        )
        self.daily_values, self.daily_note = self.detail_tab(
            "Day totals",
            "Day-level totals; timing within the day is unavailable",
            ["Item", "Day total", "Device", "Reporting day"],
            "Whole-day totals without a time of day.",
        )
        self.coverage, self.coverage_summary = self.detail_tab(
            "Sources",
            "Replay source permissions and data coverage",
            ["Source", "Device", "Coverage"],
            "",
        )
        self.lower_area.addWidget(self.details, 3)
        self.records = QWidget()
        records_layout = QVBoxLayout(self.records)
        records_layout.setContentsMargins(0, 6, 0, 0)
        records_layout.setSpacing(4)
        self.timeline = ReadableList()
        self.timeline.setAccessibleName(
            "Chronological replay timeline; activate to open source detail"
        )
        self.timeline.setMinimumHeight(60)
        self.timeline.itemActivated.connect(self.open_item)
        records_layout.addWidget(self.timeline, 1)
        self.timeline_detail = ReadableText()
        self.timeline_detail.setAccessibleName("Selected replay record source and exact timing")
        self.timeline_detail.setReadOnly(True)
        self.timeline_detail.setMaximumHeight(84)
        self.timeline_detail.hide()
        records_layout.addWidget(self.timeline_detail)
        self.timeline.currentItemChanged.connect(self._timeline_selection_changed)
        self.more = QPushButton("Load more timeline records")
        self.more.clicked.connect(self.load_more)
        self.more.hide()
        records_layout.addWidget(self.more)
        self.details.addTab(self.records, "Records")
        self.map_group = QWidget()
        self.map_group.setAccessibleName("Recorded route · smoothed GPS overview")
        map_content = QVBoxLayout(self.map_group)
        map_content.setContentsMargins(0, 0, 0, 0)
        map_content.setSpacing(4)
        self.map_actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.first_gps = QPushButton("First location fix")
        self.online = QPushButton("Load online street map")
        self.online.clicked.connect(self.load_map)
        self.close_map = QPushButton("Close online map")
        self.close_map.clicked.connect(self.stop_map)
        self.close_map.hide()
        for button in (self.first_gps, self.online, self.close_map):
            self.map_actions.addWidget(button)
        map_content.addLayout(self.map_actions)
        self.preview = RoutePreview()
        self.preview.setMinimumHeight(80)
        map_content.addWidget(self.preview, 1)
        self.map_layout = QVBoxLayout()
        map_content.addLayout(self.map_layout, 1)
        self.position = ElidedLabel()
        self.position.setAccessibleName("Latest revealed position, sample time and accuracy")
        map_content.addWidget(self.position)
        self.map_status = self.label(
            "Loading the street map shows the viewed area to OpenFreeMap / OpenStreetMap.",
            map_content,
        )
        self.map_status.setObjectName("dayStatStatus")
        self.map_status.setToolTip(
            "The overview is offline and sends nothing. "
            "Exact samples and gaps: Metrics → Travel history."
        )
        self.lower_area.addWidget(self.map_group, 2)
        self.map_group.hide()
        self.gif_status = ElidedLabel()
        self.gif_status.hide()
        layout.addWidget(self.gif_status)
        self.set_compact(False)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(FRAME_MS)
        self.timer.timeout.connect(self.tick)
        self.data_clock = QElapsedTimer()
        self.data_pause = DATA_MS
        self.scrub_timer = QTimer(self)
        self.scrub_timer.setSingleShot(True)
        self.scrub_timer.setInterval(SCRUB_MS)
        self.scrub_timer.timeout.connect(self.render_cursor)
        self.play.clicked.connect(self.toggle_play)
        self.restart.clicked.connect(self.reset)
        self.first_gps.clicked.connect(self.jump_to_first_gps)
        self.scrub.valueChanged.connect(self.scrubbed)
        self.scrub.sliderReleased.connect(self.finish_scrub)
        self.speed.currentIndexChanged.connect(self.speed_changed)
        self.setEnabled(False)

    @staticmethod
    def label(text, layout):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    def sources(self):
        return tuple(key for key, control in self.filters.items() if control.isChecked())

    def _add_filter(self, key, label, *, checked=True):
        control = QCheckBox(label)
        control.setChecked(checked)
        control.setAccessibleName(f"Show {label} in replay")
        control.toggled.connect(self.filter_changed)
        self.filters[key] = control
        self.filter_layout.addWidget(control)

    def _count_sources(self):
        self.sources_button.setText(f"Sources ({len(self.sources())}/{len(self.filters)})")

    def show_sources(self):
        self.sources_popup.adjustSize()
        button = self.sources_button
        corner = button.mapToGlobal(button.rect().bottomLeft())
        screen = button.screen().availableGeometry()
        size = self.sources_popup.size()
        self.sources_popup.move(
            max(screen.left(), min(corner.x(), screen.right() - size.width())),
            max(screen.top(), min(corner.y() + 4, screen.bottom() - size.height())),
        )
        self.sources_popup.show()
        next(iter(self.filters.values())).setFocus()

    def _set_gif_status(self, text):
        self.gif_status.setText(text)
        self.gif_status.setVisible(bool(text))

    def detail_tab(self, title, name, headers, note):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(4)
        caption = ElidedLabel(note)
        layout.addWidget(caption)
        facts = ReplayFactsTable(name, headers)
        layout.addWidget(facts, 1)
        self.details.addTab(page, title)
        return facts, caption

    def sync_provider_filters(self):
        if not self.controller:
            return
        for source_id, label in self.controller.replay_stat_sources().items():
            if source_id not in self.filters:
                self._add_filter(source_id, label)
        self._count_sources()

    def set_compact(self, compact):
        self.compact = compact
        for index, control in enumerate(self.control_row):
            self.controls.removeWidget(control)
            self.controls.addWidget(control, index if compact else 0, 0 if compact else index)
        self.controls.setColumnStretch(0, int(compact))
        self.controls.setColumnStretch(self.control_row.index(self.timezone), int(not compact))
        self._count_sources()
        self._arrange()

    def _arrange(self):
        """Details and route share a row, unless either would become unreadable."""
        direction = QBoxLayout.Direction
        stacked = self.compact or self.width() < self.fontMetrics().averageCharWidth() * 85
        self.lower_area.setDirection(direction.TopToBottom if stacked else direction.LeftToRight)
        self.map_actions.setDirection(
            direction.TopToBottom if self.compact else direction.LeftToRight
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def required_height(self):
        """The least height that shows every control, counting wrapped lines."""
        return max(
            self.minimumSizeHint().height(),
            self.layout().totalMinimumHeightForWidth(self.width()),
        )

    def _size_timeline(self):
        # Show every lane of an ordinary day; only an unusual number of devices scrolls.
        lanes = self.day_timeline
        limit = lanes.lane_top() + 9 * lanes.lane_minimum()
        self.timeline_scroll.setMinimumHeight(min(lanes.minimumHeight(), limit))
        self.timeline_scroll.setMaximumHeight(lanes.preferred_height())

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "timer"):
            self._size_timeline()

    def filter_changed(self):
        self._count_sources()
        if not self.private:
            self.requested.emit("replay_query", None)

    def set_projection(self, projection):
        if self.private:
            return
        changed = self.projection is None or (self.projection.day, self.projection.timezone) != (
            projection.day,
            projection.timezone,
        )
        routes_changed = self.projection is not None and self.projection.routes != projection.routes
        self.projection = projection
        if changed or routes_changed or self._gif_job:
            self.cancel_export()
        self.timeline_signature = None
        self._identities.clear()
        self.device_labels = (
            {
                source.source_id: f"{source.name} · ID {source.source_id[:12]}"
                for source in self.controller.metrics_repository.sources()
            }
            if self.controller
            else {}
        )
        self.setEnabled(True)
        self.day_timeline.set_projection(
            projection, self.device, lambda r: self.described(r.kind, r.label, r.device_id)
        )
        self._size_timeline()
        self.timeline_note.setText(
            ("Partial day · narrow Sources to export. " if projection.timeline_partial else "")
            + "Click or drag to move through the day · Blank means not recorded"
        )
        self.timeline_note.setToolTip(
            "<qt>Hover a band for exact details. Each device keeps its own rows. "
            "Steps appear when their recorded period ends."
            + (
                " This day has more than 10,000 provider records plus 1,000 events; "
                "counters still include all of them."
                if projection.timeline_partial
                else ""
            )
            + "</qt>"
        )
        with QSignalBlocker(self.scrub):
            self.scrub.setRange(0, int((projection.upper - projection.lower).total_seconds()))
        if changed:
            # Rewind without rendering; the cursor is rendered once below.
            self.timer.stop()
            self.scrub_timer.stop()
            self.cursor = projection.lower
            with QSignalBlocker(self.scrub):
                self.scrub.setValue(0)
        source_rows = [
            (
                (c.label, self.device(c.device_id), c.state),
                f"{c.label} · {self.device(c.device_id)} · Source ID {c.source_id}\n"
                f"Device ID {c.device_id}\n{c.state}: {c.detail}",
                ("coverage", c.source_id, c.device_id),
            )
            for c in projection.coverage
        ]
        source_rows.extend(
            (
                (d.label, self.device(d.device_id), d.coverage),
                f"{d.source_label} · {self.device(d.device_id)} · Source ID {d.source_id}\n"
                f"Device ID {d.device_id}\n{d.granularity} · {d.aggregation}\n{d.permission}\n{d.privacy}",
                ("stat", d.stat_id),
            )
            for provider in projection.providers
            for d in (provider.definition,)
        )
        self.coverage.set_rows(source_rows)
        self.coverage_summary.setText(
            " · ".join(
                f"{state}: {count}"
                for state, count in Counter(c.state for c in projection.coverage).items()
            )
        )
        self.daily_values.set_rows(
            (
                (
                    self.day_value_label(v)[0],
                    replay_value(v.value, v.unit),
                    self.device(v.device_id),
                    str(v.reporting_date),
                ),
                f"{v.label}: {v.value:g} {v.unit}\n{v.source_label} · {self.device(v.device_id)} · "
                f"Source ID {v.source_id} · Device ID {v.device_id}\nReporting {v.reporting_date} ({v.timezone}); "
                "timing within the day is unavailable.",
                (v.source_id, v.device_id, v.label, v.reporting_date, v.timezone),
                self.day_value_label(v)[1],
            )
            for v in sorted(
                projection.day_values, key=lambda value: (value.unit, -value.value, value.label)
            )
        )
        self.daily_note.setText(
            "Whole-day totals without a time of day · Select a row for its source and timezone"
            if projection.day_values
            else "No daily-only values recorded for this reporting date."
        )
        self.details.setTabText(2, f"Day totals ({len(projection.day_values)})")
        self.details.setTabToolTip(
            RECORDS_TAB, f"{len(projection.items)} of {projection.total_items} records loaded"
        )
        self._set_day_statistics(projection)
        self.map_group.setVisible(bool(projection.routes))
        complete, latest = projection.routes_through(projection.upper)
        if changed or routes_changed or self.preview.extent is None:
            self.preview.set_extent(complete)
            self.tracks = tuple(
                sorted(
                    (
                        track
                        for route in projection.routes
                        for track in route_tracks(route.records, projection.timezone)
                    ),
                    key=lambda track: track[0][0],
                )
            )
            if self.browser and self.map_allowed():
                self.browser.set_route(complete, fit=True)
        self.first_gps.setEnabled(latest is not None)
        self.gif_export.setEnabled(
            bool(projection.timed_items or projection.routes or projection.day_values)
            and not projection.timeline_partial
            and self._gif_job is None
        )
        if not projection.routes:
            self.stop_map()
        self.more.setVisible(len(projection.items) < projection.total_items)
        self.more.setEnabled(self.limit < 10_000)
        self.more.setText(
            f"Showing {len(projection.items)} of {projection.total_items} timeline records · "
            + ("Load more" if self.limit < 10_000 else "Open source detail for remaining records")
        )
        self.render_cursor()

    def _set_day_statistics(self, projection):
        """Values that belong to the whole day, so playback never recalculates them."""
        self.whole_day = {
            definition.stat_id: value
            for definition, value in projection.stats_through(projection.upper)
            if definition.aggregation != "daily_only"
        }
        self.day_usage = projection.usage_through(projection.upper)[:TOP_USAGE]
        totals = {}
        for value in projection.day_values:
            label = (
                "Apps reported"
                if value.source_id == "phone_usage"
                else "Steps reported"
                if value.source_id == "steps"
                else value.label
            )
            key = (
                value.device_id,
                label,
                value.unit,
                value.timezone,
                value.source_label,
                value.source_id,
            )
            totals[key] = totals.get(key, 0) + value.value
        self.day_rows = tuple(
            StatRow(
                self.device(device),
                label,
                "—",
                replay_value(total, unit),
                "",
                f"{label}: {total:g} {unit} · {source} · Device ID {device} · reporting "
                f"{projection.day} ({timezone}); timing within the day is unavailable.",
                icon=STAT_GLYPHS.get(source_id, "chart"),
                group_icon=self.device_glyph(device),
            )
            for (device, label, unit, timezone, source, source_id), total in totals.items()
        )
        hub_zone = self.controller.settings.default_timezone if self.controller else None
        self.stats_note.setText(
            "App and website time can overlap · — means no time of day"
            + (
                f"\nReplay: {projection.timezone} · Tasks and progress: {hub_zone}"
                if hub_zone and hub_zone != projection.timezone
                else ""
            )
        )
        self.day_events = {}
        if self.controller:
            for event in self.controller.usage_event_repository.events(
                projection.day, projection.day, projection.timezone, limit=10_000
            ):
                self.day_events.setdefault((event.device_id, event.kind), []).append(event.at)
        for times in self.day_events.values():
            times.sort()

    def _event_rows(self):
        for (device, kind), times in sorted(self.day_events.items()):
            label = "Phone unlocks" if kind == "unlock" else "App switches"
            reached = bisect_right(times, self.cursor)
            yield StatRow(
                self.device(device),
                label,
                f"{reached:,}",
                f"{len(times):,}",
                "",
                f"{label}: {reached:,} count · Whole day: {len(times):,} count · "
                f"{self.device(device)} · Device ID {device}. Times when recording was off "
                "are not included.",
                reached / len(times),
                "unlock" if kind == "unlock" else "switch",
                self.device_glyph(device),
            )

    def described(self, kind, identity, device):
        """The readable name and icon of one app or site; looked up once per projection."""
        if kind not in {"app_usage", "site_usage", "phone_usage"}:
            return identity, None
        key = kind, identity, device
        if key not in self._identities:
            self._identities[key] = self.identify(kind, identity, device)
        return self._identities[key]

    def day_value_label(self, value):
        return self.described(value.source_id, value.label, value.device_id)

    def device_glyph(self, identifier):
        # Only phones and other metric sources register here; PCs have their own identity.
        return "phone" if identifier in self.device_labels else "pc"

    def device(self, identifier):
        # Metrics sources are independent device identities, not necessarily PC UUIDs.
        if self.projection and identifier in dict(self.projection.device_names):
            return self.projection.device_label(identifier)
        if identifier in self.device_labels:
            return self.device_labels[identifier]
        fallback = device_origin_label(identifier, self.local_device_id)
        if fallback == "Origin device not recorded" and identifier:
            fallback = f"Device · ID {identifier[:12]}"
        return fallback

    def load_more(self):
        self.limit = min(10_000, self.limit + 200)
        self.requested.emit("replay_query", None)

    def toggle_play(self):
        if self.timer.isActive():
            self.pause()
        elif self.projection and not self.private:
            if self.cursor >= self.projection.upper:
                self.reset()
            self.clock.start()
            self.data_clock.start()
            # Without motion the replay steps with its data, as a clock does.
            self.timer.setInterval(FRAME_MS if MOTION.enabled else DATA_MS)
            self.timer.start()
            self.render_state()

    def pause(self):
        self.timer.stop()
        if self._rendered != self.cursor:
            self.render_cursor()
        self.render_state()

    def reset(self):
        self.timer.stop()
        if self.projection:
            self.cursor = self.projection.lower
            with QSignalBlocker(self.scrub):
                self.scrub.setValue(0)
            self.render_cursor()

    def jump_to_first_gps(self):
        if not self.projection or self.private:
            return
        first = min(
            (
                r.recorded_at
                for route in self.projection.routes
                for r in route.records
                if not r.mocked
            ),
            default=None,
        )
        if first is not None:
            self.pause()
            self.scrub.setValue(int((first - self.projection.lower).total_seconds()) + 1)

    def tick(self):
        if not self.projection or self.private:
            self.pause()
            return
        # Whole milliseconds would lose a few percent of every short frame.
        elapsed = self.clock.nsecsElapsed() / 1e9
        self.clock.restart()
        if not MOTION.enabled:
            self.timer.setInterval(DATA_MS)
            self.advance(elapsed)
        elif self.data_clock.elapsed() >= self.data_pause:
            self.data_clock.restart()
            self.advance(elapsed)
            # On a very full day the numbers refresh less often, so frames stay even.
            self.data_pause = max(DATA_MS, self.data_clock.restart() * 8)
        else:
            self.move(elapsed)
            if self.timer.isActive():
                self.render_frame()
            else:
                self.render_cursor()

    def move(self, elapsed):
        self.cursor = min(
            self.projection.upper,
            self.cursor + timedelta(seconds=max(0, elapsed) * self.speed.currentData()),
        )
        if self.cursor >= self.projection.upper:
            self.timer.stop()
        with QSignalBlocker(self.scrub):
            self.scrub.setValue(int((self.cursor - self.projection.lower).total_seconds()))

    def advance(self, elapsed):
        if not self.projection or self.private:
            return
        self.move(elapsed)
        self.render_cursor()

    def render_frame(self):
        """What moves between two data refreshes. It reads nothing but the cursor."""

        self.day_timeline.set_cursor(self.cursor)
        if self._on_track:
            self.preview.set_trail(track_between(self.tracks, self._rendered, self.cursor))

    def scrubbed(self, seconds):
        if self.projection and not self.private:
            self.cursor = self.projection.lower + timedelta(seconds=seconds)
            if self.timer.isActive():
                self.clock.restart()
            if self.day_timeline.dragging or self.scrub.isSliderDown():
                # The playhead stays under the pointer; the numbers follow a moment later.
                self.day_timeline.dragging = True
                self.day_timeline.set_cursor(self.cursor)
                if not self.scrub_timer.isActive():
                    self.scrub_timer.start()
            else:
                self.render_cursor()

    def finish_scrub(self):
        self.day_timeline.dragging = False
        if self.scrub_timer.isActive():
            self.render_cursor()

    def speed_changed(self):
        if self.timer.isActive():
            self.clock.restart()

    def render_state(self):
        playing = self.timer.isActive()
        self.play.set_playing(playing)
        self.day_timeline.set_playing(playing)
        if self.cursor and self.projection and not self.private:
            local = self.cursor.astimezone(ZoneInfo(self.projection.timezone))
            state = (
                "Playing"
                if playing
                else "Complete"
                if self.cursor >= self.projection.upper
                else "Paused"
            )
            self.state.setText(
                f"{state} · {local:%Y-%m-%d %H:%M:%S %Z %z} · {self.speed.currentText()}"
            )
            self.scrub.setAccessibleDescription(self.state.text())

    def render_cursor(self):
        self.scrub_timer.stop()
        if not self.projection or self.private:
            return
        self._rendered = self.cursor
        self.render_state()
        self.day_timeline.set_cursor(self.cursor)
        active = self.projection.active_at(self.cursor)
        self.now.set_rows(
            (
                (
                    self.described(r.kind, r.label, r.device_id)[0],
                    KINDS[r.kind][0],
                    self.device(r.device_id),
                ),
                f"{r.label}\n{r.source_label} · {self.device(r.device_id)} · Source ID {r.source_id}\n"
                f"Device ID {r.device_id}\n"
                f"{r.start.astimezone(ZoneInfo(self.projection.timezone)).isoformat(timespec='seconds')}"
                f" – {r.end.astimezone(ZoneInfo(self.projection.timezone)).isoformat(timespec='seconds')}\n"
                f"{r.precision}. {r.detail}",
                r.item_id,
                self.described(r.kind, r.label, r.device_id)[1],
            )
            for r in active
        )
        self.now_note.setText(
            "In front or playing at the cursor" if active else "Nothing recorded at the cursor"
        )
        usage = self.projection.usage_through(self.cursor)
        self.usage_values.set_rows(
            (
                (
                    self.described(kind, name, device)[0],
                    replay_value(round(seconds), "seconds"),
                    KINDS[kind][0],
                    self.device(device),
                ),
                f"{name}: {round(seconds):g} seconds · {KINDS[kind][0]} · {self.device(device)}\n"
                f"Device ID {device}\n"
                "Through cursor; source measurements may overlap.",
                (kind, device, name),
                self.described(kind, name, device)[1],
            )
            for (kind, device, name), seconds in usage[:12]
        )
        self.usage_note.setText(
            (
                "Time up to the cursor · App and website time can overlap"
                if usage
                else "No app or website time before the cursor"
            )
            + (" · Partial day" if self.projection.timeline_partial else "")
            + (f" · Top 12 of {len(usage)}; see Screen time" if len(usage) > 12 else "")
        )
        self.stats.set_stats(
            (
                (d, value)
                for d, value in self.projection.stats_through(self.cursor)
                if d.aggregation != "daily_only"
            ),
            self.whole_day,
            self.device,
            (*self.day_rows, *self._event_rows()),
            self.device_glyph,
        )
        reached = dict(usage)
        self.top_usage.set_rows(
            StatRow(
                "Most used apps and websites",
                self.described(kind, name, device)[0],
                replay_value(round(reached.get((kind, device, name), 0)), "seconds"),
                replay_value(round(seconds), "seconds"),
                "",
                f"{name} · {KINDS[kind][0]} · {self.device(device)}\n"
                "Recorded intervals; app and website measurements may overlap.",
                reached.get((kind, device, name), 0) / seconds if seconds else None,
                self.described(kind, name, device)[1] or KIND_GLYPHS[kind],
            )
            for (kind, device, name), seconds in self.day_usage
        )
        zone = ZoneInfo(self.projection.timezone)
        revealed = tuple(entry for entry in self.projection.items if entry.start <= self.cursor)
        signature = tuple(entry.item_id for entry in revealed)
        if signature != self.timeline_signature:
            self.render_timeline(revealed, zone)
            self.timeline_signature = signature
        self.render_route(zone)

    def render_timeline(self, revealed, zone):
        selected = self.timeline.currentItem()
        selected_id = (
            selected.data(Qt.ItemDataRole.UserRole).item_id
            if selected and selected.data(Qt.ItemDataRole.UserRole)
            else None
        )
        scrollbar = self.timeline.verticalScrollBar()
        scroll = scrollbar.value()
        previous = self.timeline_signature or ()
        kept = 0
        for old, entry in zip(previous, revealed, strict=False):
            if old != entry.item_id:
                break
            kept += 1
        with QSignalBlocker(self.timeline):
            if kept:
                # Playback adds to the end and rewinding removes from it; the rest stays.
                while self.timeline.count() > kept:
                    self.timeline.takeItem(self.timeline.count() - 1)
            else:
                self.timeline.clear()
            for entry in revealed[kept:]:
                self.timeline.addItem(self._timeline_item(entry, zone))
                if entry.item_id == selected_id:
                    self.timeline.setCurrentRow(self.timeline.count() - 1)
            if not self.timeline.count():
                item = QListWidgetItem(
                    "No revealed records at this cursor. Unobserved time remains a gap."
                )
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.timeline.addItem(item)
            scrollbar.setValue(scroll)
        self._timeline_selection_changed()

    def _timeline_item(self, entry, zone):
        when = entry.start.astimezone(zone).strftime("%H:%M:%S %Z %z")
        if entry.end:
            when += " – " + entry.end.astimezone(zone).strftime("%H:%M:%S %Z %z")
        context = (
            f"{when} · {entry.precision} · {entry.source_label} · {self.device(entry.device_id)}"
        )
        item = QListWidgetItem(f"{entry.label}\n{context}\n{entry.detail}")
        short_time = entry.start.astimezone(zone).strftime("%H:%M:%S")
        name, icon = self.described(entry.kind, entry.label, entry.device_id)
        present_item(
            item,
            name,
            f"{short_time} · {dict(SOURCES).get(entry.kind, entry.source_label)} · {self.device(entry.device_id)}",
            icon=icon or KIND_GLYPHS.get(entry.kind, "time"),
        )
        item.setData(Qt.ItemDataRole.AccessibleTextRole, item.text())
        item.setData(Qt.ItemDataRole.UserRole, entry)
        return item

    def _timeline_selection_changed(self, *_):
        item = self.timeline.currentItem()
        self.timeline_detail.setPlainText(item.text() if item else "")
        self.timeline_detail.setVisible(bool(item))

    def render_route(self, zone):
        self.features, latest = self.projection.routes_through(self.cursor)
        self._on_track = bool(latest) and precise_gps(latest[1])
        trail = track_between(self.tracks, self.cursor, self.cursor) if self._on_track else []
        if latest:
            _, sample, source = latest
            # The street map glides between two positions only along one recorded line.
            joined = self._track_at(sample.recorded_at) if self._on_track else None
            self.features["features"].append(
                {
                    "type": "Feature",
                    "properties": {
                        "color": sample.recorded_at.astimezone(zone).weekday(),
                        "current": True,
                        "joined": joined is not None and joined == self._map_joined,
                        "approximate": not precise_gps(sample),
                        "accuracy_m": sample.accuracy_m,
                        "uncertainty_zoom0": sample.accuracy_m
                        / (78271.51696 * max(0.05, cos(radians(sample.latitude)))),
                    },
                    "geometry": {
                        "type": "Point",
                        "coordinates": [sample.longitude, sample.latitude],
                    },
                }
            )
            self._map_joined = joined
            age = max(0, (self.cursor - sample.recorded_at).total_seconds())
            quality = (
                "Last observed GPS position"
                if precise_gps(sample)
                else f"Approximate {sample.provider} position"
            )
            gap = (
                (
                    f"GPS gap: no precise fix for {int(age)} seconds · "
                    if precise_gps(sample)
                    else f"Location gap: no new observation for {int(age)} seconds · "
                )
                if age > 60
                else ""
            )
            self.position.setText(
                gap + f"{quality} · {source} · "
                f"{sample.recorded_at.astimezone(zone).isoformat(timespec='seconds')} · "
                f"{sample.latitude:.6f}, {sample.longitude:.6f} · ±{sample.accuracy_m:g} m"
            )
        else:
            self._map_joined = None
            self.position.setText("No location observations reached by this cursor.")
        self.preview.set_features(self.features)
        self.preview.set_trail(trail)
        if self.browser:
            if self.map_allowed():
                self.browser.set_route(self.features)
            else:
                self.stop_map()

    def _track_at(self, moment):
        return next(
            (
                index
                for index, (times, _) in enumerate(self.tracks)
                if times[0] <= moment <= times[-1]
            ),
            None,
        )

    def export_allowed(self):
        return bool(
            self.projection
            and not self.private
            and self.controller
            and not self.controller.is_closed
            and not self.controller.metrics_locked
            and not self.controller.settings.privacy_masking
        )

    def export_gif(self):
        if not self.export_allowed() or self._gif_job:
            return
        self.pause()
        if (
            QMessageBox.question(
                self,
                "Export private day replay",
                "This GIF reveals the checked sources: app and website history, steps, device "
                "activity, media titles and any precise GPS route. Anyone with the file can view "
                "it. Export this day as an offline animation?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        if not self.export_allowed():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export day replay", f"day-replay-{self.projection.day}.gif", "GIF (*.gif)"
        )
        if path:
            self.start_gif_export(path if path.lower().endswith(".gif") else path + ".gif")

    def start_gif_export(self, path):
        if not self.export_allowed() or self._gif_job:
            return
        projection, cancelled = self.projection, Event()
        self._gif_job = cancelled
        self.gif_export.setEnabled(False)
        self._set_gif_status("Exporting day timeline and selected statistics…")
        if self._gif_pool is None:
            self._gif_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="travel-gif")
        future = self._gif_pool.submit(
            export_day_gif, projection, path, allowed=lambda: not cancelled.is_set()
        )

        def finished(result):
            error = ExportCancelled() if result.cancelled() else result.exception()
            with suppress(RuntimeError):
                self.gif_result.emit((cancelled, path, error))

        future.add_done_callback(finished)

    def _gif_finished(self, result):
        token, path, error = result
        if self._gif_job is not token:
            return
        self._gif_job = None
        if not self.export_allowed():
            return
        self.gif_export.setEnabled(True)
        if isinstance(error, ExportCancelled):
            self._set_gif_status("GIF export cancelled.")
        elif error:
            self._set_gif_status(f"GIF export failed: {error}")
        else:
            self._set_gif_status(f"Day replay exported: {path}")

    def cancel_export(self):
        if self._gif_job:
            self._gif_job.set()
            self._gif_job = None
        if self._gif_pool:
            self._gif_pool.shutdown(wait=False, cancel_futures=True)
            self._gif_pool = None

    def open_item(self, item):
        entry = item.data(Qt.ItemDataRole.UserRole)
        if entry and not self.private:
            self.requested.emit("replay_open", entry)

    def map_allowed(self):
        return bool(
            self.controller
            and not self.controller.is_closed
            and not self.private
            and not self.controller.metrics_locked
            and not self.controller.settings.privacy_masking
            and self.isVisible()
            and not self.controller.network_refresh_paused
        )

    def load_map(self):
        if not self.map_allowed():
            self.map_status.setText(
                "Online map requires visible replay with network refresh enabled."
            )
            return
        self.stop_map()
        from personal_hub.ui.desktop.map_browser import MapBrowser

        self.browser = MapBrowser(
            self, allowed=self.map_allowed, position=MapPosition(), features=[]
        )
        self.browser.setMinimumHeight(80)
        # Frame the whole day once; playing then never moves or zooms the map by itself.
        self.browser.set_route(self.preview.extent or self.features, fit=True)
        self.browser.set_route(self.features)
        self.browser.status_changed.connect(self.map_status.setText)
        self.map_layout.addWidget(self.browser)
        self._show_online_map(True)

    def stop_map(self):
        if self.browser:
            self.browser.shutdown()
            self.browser.deleteLater()
            self.browser = None
        self._show_online_map(False)

    def _show_online_map(self, online):
        # The street map takes the overview's place, so the replay keeps its height.
        self.preview.setVisible(not online)
        self.online.setVisible(not online)
        self.close_map.setVisible(online)

    def clear(self):
        self.cancel_export()
        self.pause()
        self.stop_map()
        self.scrub_timer.stop()
        self.projection, self.cursor = None, None
        self.tracks, self._rendered = (), None
        self._on_track, self._map_joined = False, None
        self.device_labels.clear()
        self._identities.clear()
        self.timeline_signature = None
        self.features = {"type": "FeatureCollection", "features": []}
        self.preview.set_features(self.features)
        self.preview.set_extent()
        self.day_timeline.clear()
        self._set_gif_status("")
        self.sources_popup.hide()
        self.whole_day, self.day_rows = {}, ()
        self.day_usage, self.day_events = (), {}
        for label in (
            self.stats,
            self.top_usage,
            self.stats_note,
            self.coverage,
            self.coverage_summary,
            self.daily_values,
            self.state,
            self.position,
            self.now,
            self.usage_values,
            self.timeline_note,
        ):
            label.clear()
        self.timeline.clear()
        self.timeline_detail.clear()
        self.timeline_detail.hide()
        self.details.setTabToolTip(RECORDS_TAB, "")
        self.details.setTabText(2, "Day totals")
        self.details.setCurrentIndex(0)
        for note in (self.now_note, self.usage_note, self.daily_note):
            note.clear()
        self.more.hide()
        self.scrub.setAccessibleDescription("")
        with QSignalBlocker(self.scrub):
            self.scrub.setValue(0)
        self.map_group.hide()
        self.setEnabled(False)

    def set_private(self, private):
        self.private = private
        if private:
            self.clear()

    def hideEvent(self, event):
        self.day_timeline.dragging = False
        self.cancel_export()
        self.pause()
        self.stop_map()
        super().hideEvent(event)
