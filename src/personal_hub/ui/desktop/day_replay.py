"""Keyboard-accessible playback of a read-only local day projection."""

from collections import Counter
from datetime import timedelta
from zoneinfo import ZoneInfo

from PySide6.QtCore import QElapsedTimer, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QVBoxLayout,
)

from personal_hub.places.contracts import MapPosition
from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.device_labels import device_origin_label
from personal_hub.ui.desktop.readable import ReadableList, present_item
from personal_hub.ui.desktop.travel_panel import RoutePreview

SOURCES = (
    ("activity", "Activity"),
    ("app_usage", "PC apps"),
    ("site_usage", "Websites"),
    ("steps", "Steps"),
    ("travel", "Recorded route"),
    ("phone_usage", "Phone daily totals"),
    ("calendar", "Scheduled calendar"),
    ("playback", "Listening"),
)


class DayReplayPanel(QGroupBox):
    requested = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__("Day Replay", parent)
        self.projection = None
        self.controller = None
        self.browser = None
        self.cursor = None
        self.private = False
        self.limit = 200
        self.local_device_id = ""
        self.device_labels = {}
        self.timeline_signature = None
        self.features = {"type": "FeatureCollection", "features": []}
        layout = QVBoxLayout(self)
        self.controls = QGridLayout()
        self.play = QPushButton("Play")
        self.restart = QPushButton("Restart")
        self.speed = WheelSafeComboBox()
        for speed in (60, 300, 900, 3600):
            self.speed.addItem(f"{speed}×", speed)
        self.speed.setAccessibleName("Replay speed in recorded seconds per second")
        self.state = QLabel("Paused · choose a day")
        self.state.setWordWrap(True)
        self.state.setAccessibleName("Playback state and local-time cursor")
        for index, control in enumerate((self.play, self.restart, self.speed)):
            self.controls.addWidget(control, 0, index)
        layout.addLayout(self.controls)
        layout.addWidget(self.state)
        self.scrub = QSlider(Qt.Orientation.Horizontal)
        self.scrub.setAccessibleName("Replay time in elapsed seconds since local midnight")
        self.scrub.setSingleStep(60)
        self.scrub.setPageStep(3600)
        layout.addWidget(self.scrub)
        self.filters = {}
        self.compact = False
        self.filter_layout = QGridLayout()
        for index, (key, label) in enumerate(SOURCES):
            control = QCheckBox(label)
            control.setChecked(key != "calendar")
            control.setAccessibleName(f"Show {label} in replay")
            control.toggled.connect(self.filter_changed)
            self.filters[key] = control
            self.filter_layout.addWidget(control, index // 2, index % 2)
        layout.addLayout(self.filter_layout)
        self.stats = self.label("Cumulative values · recorded sources stay separate", layout)
        self.stats.setAccessibleName("Cumulative replay statistics with source and device")
        self.coverage_summary = self.label("", layout)
        self.coverage_toggle = QPushButton("Show source coverage")
        self.coverage_toggle.setCheckable(True)
        self.coverage_toggle.setAccessibleName("Expand source and device coverage details")
        layout.addWidget(self.coverage_toggle)
        self.coverage = self.label("", layout)
        self.coverage.setAccessibleName("Replay source permissions and data coverage")
        self.coverage.hide()
        self.coverage_toggle.toggled.connect(self.coverage.setVisible)
        self.coverage_toggle.toggled.connect(
            lambda expanded: self.coverage_toggle.setText(
                "Hide source coverage" if expanded else "Show source coverage"
            )
        )
        self.timeline = ReadableList()
        self.timeline.setAccessibleName(
            "Chronological replay timeline; activate to open source detail"
        )
        self.timeline.setMinimumHeight(180)
        self.timeline.setMaximumHeight(340)
        self.timeline.itemActivated.connect(self.open_item)
        layout.addWidget(self.timeline)
        self.more = QPushButton("Load more timeline records")
        self.more.clicked.connect(self.load_more)
        layout.addWidget(self.more)
        self.daily_values = self.label("", layout)
        self.daily_values.setAccessibleName(
            "Day-level totals; timing within the day is unavailable"
        )
        self.map_group = QGroupBox("Recorded route · smoothed GPS overview")
        map_content = QVBoxLayout(self.map_group)
        self.preview = RoutePreview()
        map_content.addWidget(self.preview)
        self.position = self.label("", map_content)
        self.position.setAccessibleName("Latest revealed position, sample time and accuracy")
        self.map_layout = QVBoxLayout()
        map_content.addLayout(self.map_layout)
        self.online = QPushButton("Load online street map")
        self.online.clicked.connect(self.load_map)
        map_content.addWidget(self.online)
        self.close_map = QPushButton("Close online map")
        self.close_map.clicked.connect(self.stop_map)
        self.close_map.setEnabled(False)
        map_content.addWidget(self.close_map)
        self.map_status = self.label(
            "Offline overview sends nothing. Online map tiles reveal the viewed area to "
            "OpenFreeMap / OpenStreetMap providers. Exact samples and gaps: Metrics → Travel history.",
            map_content,
        )
        layout.addWidget(self.map_group)
        self.map_group.hide()
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.tick)
        self.play.clicked.connect(self.toggle_play)
        self.restart.clicked.connect(self.reset)
        self.scrub.valueChanged.connect(self.scrubbed)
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

    def sync_provider_filters(self):
        if not self.controller:
            return
        for source_id, label in self.controller.replay_stat_sources().items():
            if source_id not in self.filters:
                control = QCheckBox(label)
                control.setAccessibleName(f"Show {label} in replay")
                control.setChecked(True)
                control.toggled.connect(self.filter_changed)
                self.filters[source_id] = control
        self.set_compact(self.compact)

    def set_compact(self, compact):
        self.compact = compact
        for index, control in enumerate((self.play, self.restart, self.speed)):
            self.controls.removeWidget(control)
            self.controls.addWidget(control, index if compact else 0, 0 if compact else index)
        for index, control in enumerate(self.filters.values()):
            self.filter_layout.removeWidget(control)
            self.filter_layout.addWidget(
                control, index if compact else index // 2, 0 if compact else index % 2
            )

    def filter_changed(self):
        if not self.private:
            self.requested.emit("replay_query", None)

    def set_projection(self, projection):
        if self.private:
            return
        changed = self.projection is None or (self.projection.day, self.projection.timezone) != (
            projection.day,
            projection.timezone,
        )
        self.projection = projection
        self.timeline_signature = None
        self.device_labels = (
            {
                source.source_id: f"{source.name} · ID {source.source_id[:12]}"
                for source in self.controller.metrics_repository.sources()
            }
            if self.controller
            else {}
        )
        self.setEnabled(True)
        with QSignalBlocker(self.scrub):
            self.scrub.setRange(0, int((projection.upper - projection.lower).total_seconds()))
        if changed:
            self.reset()
        self.coverage.setText(
            "\n".join(
                f"{c.label} · {self.device(c.device_id)}: {c.state}. {c.detail}"
                for c in projection.coverage
            )
        )
        self.coverage_summary.setText(
            "Source coverage · "
            + " · ".join(
                f"{state}: {count}"
                for state, count in Counter(c.state for c in projection.coverage).items()
            )
        )
        self.daily_values.setText(
            "Day-level values · cannot accumulate within the day\n"
            + "\n".join(
                f"{v.label}: {v.value:g} {v.unit} · {v.source_label} · {self.device(v.device_id)} · "
                f"reporting {v.reporting_date} ({v.timezone})"
                for v in projection.day_values
            )
            if projection.day_values
            else "No daily-only values recorded for this reporting date."
        )
        self.map_group.setVisible(bool(projection.routes))
        if not projection.routes:
            self.stop_map()
        self.more.setVisible(len(projection.items) < projection.total_items)
        self.more.setEnabled(self.limit < 10_000)
        self.more.setText(
            f"Showing {len(projection.items)} of {projection.total_items} timeline records · "
            + ("Load more" if self.limit < 10_000 else "Open source detail for remaining records")
        )
        self.render_cursor()

    def device(self, identifier):
        # Metrics sources are independent device identities, not necessarily PC UUIDs.
        if identifier in self.device_labels:
            return self.device_labels[identifier]
        return device_origin_label(identifier, self.local_device_id)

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
            self.timer.start()
            self.render_state()

    def pause(self):
        self.timer.stop()
        self.render_state()

    def reset(self):
        self.timer.stop()
        if self.projection:
            self.cursor = self.projection.lower
            with QSignalBlocker(self.scrub):
                self.scrub.setValue(0)
            self.render_cursor()

    def tick(self):
        if not self.projection or self.private:
            self.pause()
            return
        elapsed = self.clock.restart() / 1000
        self.advance(elapsed)

    def advance(self, elapsed):
        if not self.projection or self.private:
            return
        self.cursor = min(
            self.projection.upper,
            self.cursor + timedelta(seconds=max(0, elapsed) * self.speed.currentData()),
        )
        if self.cursor >= self.projection.upper:
            self.timer.stop()
        with QSignalBlocker(self.scrub):
            self.scrub.setValue(int((self.cursor - self.projection.lower).total_seconds()))
        self.render_cursor()

    def scrubbed(self, seconds):
        if self.projection and not self.private:
            self.cursor = self.projection.lower + timedelta(seconds=seconds)
            if self.timer.isActive():
                self.clock.restart()
            self.render_cursor()

    def speed_changed(self):
        if self.timer.isActive():
            self.clock.restart()

    def render_state(self):
        playing = self.timer.isActive()
        self.play.setText("Pause" if playing else "Play")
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
        if not self.projection or self.private:
            return
        self.render_state()
        self.stats.setText(
            "Cumulative values through cursor · sources may overlap\n"
            + "\n".join(
                f"{d.label}: {value:g} {d.unit}"
                + f" · {d.source_label} · {self.device(d.device_id)} · {d.granularity} · {d.coverage}"
                if value is not None
                else f"{d.label}: Timing unavailable · {d.source_label} · {self.device(d.device_id)} · {d.coverage}"
                for d, value in self.projection.stats_through(self.cursor)
                if d.aggregation != "daily_only"
            )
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
        with QSignalBlocker(self.timeline):
            self.timeline.clear()
            for entry in revealed:
                when = entry.start.astimezone(zone).strftime("%H:%M:%S %Z %z")
                if entry.end:
                    when += " – " + entry.end.astimezone(zone).strftime("%H:%M:%S %Z %z")
                context = f"{when} · {entry.precision} · {entry.source_label} · {self.device(entry.device_id)}"
                item = QListWidgetItem(f"{entry.label}\n{context}\n{entry.detail}")
                present_item(item, entry.label, f"{context} · {entry.detail}")
                item.setData(Qt.ItemDataRole.UserRole, entry)
                self.timeline.addItem(item)
                if entry.item_id == selected_id:
                    self.timeline.setCurrentItem(item)
            if not self.timeline.count():
                item = QListWidgetItem(
                    "No revealed records at this cursor. Unobserved time remains a gap."
                )
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.timeline.addItem(item)
            scrollbar.setValue(scroll)

    def render_route(self, zone):
        self.features, latest = self.projection.routes_through(self.cursor)
        if latest:
            _, sample, source = latest
            self.features["features"].append(
                {
                    "type": "Feature",
                    "properties": {"color": 0, "current": True},
                    "geometry": {
                        "type": "Point",
                        "coordinates": [sample.longitude, sample.latitude],
                    },
                }
            )
            self.position.setText(
                f"Current recorded position · {source} · "
                f"{sample.recorded_at.astimezone(zone).isoformat(timespec='seconds')} · "
                f"{sample.latitude:.6f}, {sample.longitude:.6f} · ±{sample.accuracy_m:g} m"
            )
        else:
            self.position.setText("No route samples reached by this cursor.")
        self.preview.set_features(self.features)
        if self.browser:
            if self.map_allowed():
                self.browser.set_route(self.features, fit=True)
            else:
                self.stop_map()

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
            and not self.controller.network_requests_paused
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
        self.browser.setMinimumHeight(330)
        self.browser.set_route(self.features, fit=True)
        self.browser.status_changed.connect(self.map_status.setText)
        self.map_layout.addWidget(self.browser)
        self.close_map.setEnabled(True)

    def stop_map(self):
        if self.browser:
            self.browser.shutdown()
            self.browser.deleteLater()
            self.browser = None
        self.close_map.setEnabled(False)

    def clear(self):
        self.pause()
        self.stop_map()
        self.projection, self.cursor = None, None
        self.device_labels.clear()
        self.timeline_signature = None
        self.features = {"type": "FeatureCollection", "features": []}
        self.preview.set_features(self.features)
        for label in (
            self.stats,
            self.coverage,
            self.coverage_summary,
            self.daily_values,
            self.state,
            self.position,
        ):
            label.clear()
        self.timeline.clear()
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
        self.pause()
        self.stop_map()
        super().hideEvent(event)
