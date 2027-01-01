"""Daily/weekly private travel review with offline preview and an opt-in basemap."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime, timedelta
from threading import Event
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QPointF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHeaderView,
    QMessageBox,
    QScrollArea,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from personal_hub.devices import device_name
from personal_hub.location_history.files import MAX_FILE, decrypt_batch
from personal_hub.location_history.road_matching import RoadMatchError, match_features, road_bounds
from personal_hub.location_history.road_network import download_roads
from personal_hub.location_history.routes import (
    period_bounds,
    review_route_features,
    route_features,
)
from personal_hub.places.contracts import MapPosition
from personal_hub.ui.desktop.controls import WheelSafeComboBox, WheelSafeDateEdit, WheelSafeSpinBox
from personal_hub.ui.desktop.motion import DRAW_MS, STANDARD, Tween
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.tables import set_readonly_rows

COLORS = ("#58bfa5", "#62a6ef", "#e6a45d", "#bf87e8", "#ef7991", "#a4b857", "#7bc8da")


ROUTE_NOTE = (
    "Lines are precise GPS. Gray points are approximate fixes.",
    (
        ("Road matching", "Runs on this PC and estimates a connected road or path."),
        ("Uncertain sections", "Stay unsnapped."),
        ("Recorded fixes", "Stay unchanged. Choose Recorded GPS to see them."),
    ),
)


class RoutePreview(QWidget):
    """Offline coordinate overview; no provider request, tiles or inferred roads.

    Drawn parts stay in one picture, so playback only adds what is new, plus the marker.
    """

    def __init__(self):
        super().__init__()
        self.features = {"type": "FeatureCollection", "features": []}
        self.extent = None
        self.draw_in = Tween(self, duration=DRAW_MS * 2, curve=STANDARD)
        self._trail = ()
        self._strokes = ()
        self._loose = ()
        self._bounds = None
        self._base = self._layer = self._key = None
        self._drawn = set()
        self.setMinimumHeight(250)
        self.setAccessibleName("Offline travel route overview. Exact coordinates are listed below.")

    def set_features(self, features, *, draw=False):
        """``draw`` lets a newly chosen route trace itself once."""

        changed = features != self.features
        self.features = features
        self._trail = ()
        self._collect()
        if draw and changed and self._strokes:
            self._layer = None
            self.draw_in.play()
        elif not features["features"]:
            self._base = self._layer = None
            self.draw_in.finish()
        self.update()

    def set_extent(self, features=None):
        self.extent = features
        self._base = None
        self._collect()
        self.update()

    def set_trail(self, coordinates):
        """The path walked since the last features, ending at the marker's position."""

        self._trail = tuple(coordinates)
        self.update()

    @staticmethod
    def _parts(features):
        for feature in features["features"]:
            geometry, properties = feature["geometry"], feature["properties"]
            points = geometry["coordinates"]
            points = [points] if geometry["type"] == "Point" else points
            yield (
                [tuple(point) for point in points],
                "#94a3b8" if properties.get("approximate") else COLORS[properties["color"]],
                properties.get("current", False),
            )

    def _collect(self):
        strokes, loose, self._current = [], [], None
        for points, color, current in self._parts(self.features):
            if current:
                self._current = points[0], color
                continue
            part = [
                (previous, point, color)
                for previous, point in zip((None, *points), points, strict=False)
            ]
            # Smoothing still moves the newest fixes, so they are drawn over the picture.
            settled = len(part) - 3 if self.extent and len(points) > 1 else len(part)
            strokes += part[: max(0, settled)]
            loose += part[max(0, settled) :]
        self._strokes, self._loose = strokes, loose
        source = self.extent if self.extent and self.extent["features"] else self.features
        every = [point for points, _, _ in self._parts(source) for point in points]
        bounds = (
            (
                min(p[0] for p in every),
                max(p[0] for p in every),
                min(p[1] for p in every),
                max(p[1] for p in every),
            )
            if every
            else None
        )
        if bounds != self._bounds:
            self._bounds, self._base = bounds, None

    def _place(self, point):
        left, right, bottom, top = self._bounds
        return QPointF(
            30 + (point[0] - left) / max(right - left, 0.0002) * (self.width() - 60),
            self.height()
            - 40
            - (point[1] - bottom) / max(top - bottom, 0.0002) * (self.height() - 70),
        )

    def _stroke(self, painter, stroke):
        previous, point, color = stroke
        painter.setPen(QPen(QColor(color), 3))
        end = self._place(point)
        if previous is not None:
            painter.drawLine(self._place(previous), end)
        painter.drawEllipse(end, 3, 3)

    def _picture(self):
        ratio = self.devicePixelRatioF()
        picture = QPixmap(self.size() * ratio)
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setFont(self.font())
        painter.fillRect(self.rect(), self.palette().base())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = self.palette().text().color()
        if self.extent:
            # The whole day's route, faintly, so the part already travelled has its context.
            ahead = QColor(text)
            ahead.setAlpha(70)
            painter.setPen(QPen(ahead, 2))
            for points, _, _ in self._parts(self.extent):
                if len(points) > 1:
                    painter.drawPolyline(QPolygonF([self._place(point) for point in points]))
                else:
                    painter.drawEllipse(self._place(points[0]), 1.5, 1.5)
        left, right, _, top = self._bounds
        painter.setPen(text)
        painter.drawText(8, 18, f"North ↑   {top:.4f}°")
        painter.drawText(
            8, self.height() - 8, f"{left:.4f}° to {right:.4f}° longitude · coordinate overview"
        )
        painter.end()
        return picture

    def _update_layer(self):
        key = (
            self.size(),
            self.devicePixelRatioF(),
            self.palette().cacheKey(),
            self.font().key(),
        )
        if self._base is None or key != self._key:
            self._base, self._key, self._layer = self._picture(), key, None
        strokes = self._strokes
        if self.draw_in.active:
            strokes = strokes[: round(len(strokes) * self.draw_in.progress)]
        wanted = set(strokes)
        if self._layer is None or not self._drawn <= wanted:
            # Moving back in time, or another route: start from the empty overview.
            self._layer, self._drawn = QPixmap(self._base), set()
        if new := [stroke for stroke in strokes if stroke not in self._drawn]:
            painter = QPainter(self._layer)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            for stroke in new:
                self._stroke(painter, stroke)
            painter.end()
            self._drawn = wanted

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._bounds is None or not (self.features["features"] or self.extent):
            painter.fillRect(self.rect(), self.palette().base())
            painter.setPen(self.palette().text().color())
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "No recorded locations in this period"
            )
            return
        self._update_layer()
        painter.drawPixmap(0, 0, self._layer)
        for stroke in self._loose if not self.draw_in.active else ():
            self._stroke(painter, stroke)
        if self._current is None:
            return
        point, color = self._current
        if self._trail:
            point = self._trail[-1]
            painter.setPen(QPen(QColor(color), 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(QPolygonF([self._place(p) for p in self._trail]))
        center = self._place(point)
        halo = QColor(color)
        halo.setAlpha(70)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(center, 13, 13)
        painter.setPen(QPen(self.palette().text().color(), 2))
        painter.setBrush(QColor(color))
        painter.drawEllipse(center, 7, 7)


class TravelPanel(QScrollArea):
    road_result = Signal(object)

    def __init__(self, owner):
        super().__init__()
        self.owner, self.controller = owner, None
        self.private, self.browser = False, None
        self.features = {"type": "FeatureCollection", "features": []}
        self.records = ()
        self._road_features = None
        self._road_job = None
        self._road_pool = None
        self._road_future = None
        self._route_revision = 0
        self.road_result.connect(self._road_finished)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAccessibleName("Metrics · Travel history")
        content = QWidget()
        self.setWidget(content)
        layout = QVBoxLayout(content)
        intro = HelpNote(
            "Your phone's route by day or by Monday–Sunday week.",
            (
                (
                    "Turn on",
                    "Enable travel sharing on your phone and in Settings → Device sync on each PC.",
                ),
            ),
            glyph="route",
        )
        layout.addWidget(intro)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.source, self.period = WheelSafeComboBox(), WheelSafeComboBox()
        self.source.setSizeAdjustPolicy(
            WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.source.setMinimumContentsLength(12)
        self.source.setAccessibleName("Travel history device")
        self.period.setAccessibleName("Travel day or week")
        self.period.addItem("Day", False)
        self.period.addItem("Week (Monday–Sunday)", True)
        self.day = WheelSafeDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setAccessibleName("Travel history date")
        for name, control in (("Device", self.source), ("Period", self.period), ("Date", self.day)):
            form.addRow(name, control)
        layout.addLayout(form)
        for text, handler in (
            ("Previous period", lambda: self.move(-1)),
            ("Next period", lambda: self.move(1)),
            ("Today / this week", self.today),
            ("Refresh travel history", self.refresh),
        ):
            owner.button(layout, text, handler, refresh_after=False)
        self.summary = HelpNote(glyph="route")
        layout.addWidget(self.summary)
        self.route_view = WheelSafeComboBox()
        self.route_view.addItem("Smoothed GPS", "smoothed")
        self.route_view.addItem("Recorded GPS", "recorded")
        self.route_view.setAccessibleName("Travel route display")
        layout.addWidget(self.route_view)
        self.snap_button = owner.button(
            layout, "Snap to roads and paths…", self.snap_roads, refresh_after=False
        )
        self.route_status = HelpNote(*ROUTE_NOTE, glyph="route")
        layout.addWidget(self.route_status)
        self.preview = RoutePreview()
        layout.addWidget(self.preview)
        self.map_layout = QVBoxLayout()
        layout.addLayout(self.map_layout)
        self.load_map_button = owner.button(
            layout, "Load online street map", self.load_map, refresh_after=False
        )
        self.close_map_button = owner.button(
            layout, "Close online map", self.stop_map, refresh_after=False
        )
        self.close_map_button.setEnabled(False)
        credits = HelpNote(
            "OpenFreeMap · © OpenMapTiles · © OpenStreetMap contributors",
            (
                ("Online map", "Map tiles reveal the viewed area to the provider."),
                ("Offline overview", "Sends nothing."),
            ),
            glyph="globe",
        )
        layout.addWidget(credits)
        self.details = QTableWidget(0, 6)
        self.details.setHorizontalHeaderLabels(
            ("Time", "Latitude", "Longitude", "Accuracy", "Provider", "Recorded timezone")
        )
        self.details.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.details.setAccessibleName("Recorded location samples, first 200 shown")
        self.details.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.details.setMinimumHeight(210)
        layout.addWidget(self.details)
        permissions = owner.disclosure(layout, "Location retention")
        self.retention = WheelSafeSpinBox()
        self.retention.setRange(1, 365)
        self.retention.setValue(90)
        self.retention.setAccessibleName("Days to keep this device's location history")
        retention_form = QFormLayout()
        retention_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        retention_form.addRow("Keep location history (days)", self.retention)
        permissions.addLayout(retention_form)
        self.configure_button = owner.button(
            permissions, "Save location settings", self.configure, refresh_after=False
        )
        self.configure_button.setAccessibleName("Save location retention")
        files = owner.disclosure(layout, "Location files and deletion")
        for text, handler in (
            ("Export displayed route (GeoJSON)", self.export_file),
            ("Delete history for selected period…", self.delete),
        ):
            owner.button(files, text, handler, refresh_after=False)
        self.source.currentIndexChanged.connect(self.refresh)
        self.period.currentIndexChanged.connect(self.refresh)
        self.day.dateChanged.connect(self.refresh)
        self.route_view.currentIndexChanged.connect(self.render_route)

    def bind(self, controller):
        self.controller = controller
        self.today()

    def today(self):
        if self.controller:
            self.day.setDate(
                QDate(datetime.now(ZoneInfo(self.controller.settings.default_timezone)).date())
            )
        self.refresh()

    def move(self, direction):
        self.day.setDate(
            self.day.date().addDays(direction * (7 if self.period.currentData() else 1))
        )

    def bounds(self):
        return period_bounds(
            self.day.date().toPython(),
            self.period.currentData(),
            self.controller.settings.default_timezone,
        )

    def set_private(self, private):
        self.private = private
        self.setEnabled(not private)
        if private:
            self.clear_matching()
            self.stop_map()
            self.records = ()
            self.features = {"type": "FeatureCollection", "features": []}
            self.preview.set_features(self.features)
            self.details.setRowCount(0)
            self.summary.clear()
            self.route_status.clear()
            self.recorded_features = {"type": "FeatureCollection", "features": []}
            self.smoothed_features = {"type": "FeatureCollection", "features": []}
            with QSignalBlocker(self.source):
                self.source.clear()
        else:
            self.refresh()

    def refresh(self, *_):
        if not self.controller or self.private or self.controller.is_closed:
            return
        self.owner.populate(
            self.source,
            [
                (
                    f"{device_name(self.controller.settings_repository, s.source_id, s.name)} · ID {s.source_id[:12]}"
                    + (" (revoked)" if s.revoked else ""),
                    s.source_id,
                )
                for s in self.controller.metrics_repository.sources()
            ],
        )
        source = self.source.currentData()
        repository = self.controller.location_repository
        repository.cleanup()
        enabled, days = repository.permission(source)
        if getattr(self, "_permission_source", None) != source:
            self.retention.setValue(days)
            self._permission_source = source
        start, end = self.bounds()
        key = (source, start, end)
        fit = getattr(self, "_selection_key", None) != key or not self.records
        self._selection_key = key
        records = repository.records(source, start, end) if source else ()
        if records != self.records or key != getattr(self, "_route_key", None):
            self.clear_matching()
            self._route_key = key
        self.records = records
        self.recorded_features, _ = route_features(
            self.records, self.controller.settings.default_timezone
        )
        self.smoothed_features, distance = review_route_features(
            self.records, self.controller.settings.default_timezone
        )
        self.render_route(fit=fit)
        self.snap_button.setEnabled(
            bool(self.records) and self.map_allowed() and not self._road_job
        )
        count = repository.count(source, start, end) if source else 0
        selected_source = self.controller.metrics_repository.source(source) if source else None
        source_label = (
            f"{device_name(self.controller.settings_repository, selected_source.source_id, selected_source.name)} · ID {selected_source.source_id[:12]}"
            if selected_source is not None
            else f"Source ID {source[:12]}"
            if source
            else "No device/source selected"
        )
        first, last = start.date(), (end - timedelta(days=1)).date()
        problem = (
            "No shared phone history yet. Enable travel sharing and sync your shared folder."
            if not source
            else "This source is revoked. Existing history remains available."
            if self.controller.metrics_repository.source(source).revoked
            else "No samples in this period. Try another date or device, or sync the shared folder."
            if not count
            else "Narrow the range to see the remaining samples."
            if count > len(self.records)
            else ""
        )
        self.summary.set_note(
            f"{distance / 1000:.2f} km (approximate) · {count:,} recorded fixes"
            + (f"\n{problem}" if problem else ""),
            (
                ("Device", source_label),
                ("Dates", f"{first} through {last} · {self.controller.settings.default_timezone}"),
                ("Shown", f"{len(self.records):,} of {count:,} fixes. Days use different colors."),
                ("Distance", "GPS-preferred connected distance. Approximate fixes add none."),
                (
                    "Breaks",
                    "Gaps over 1 minute, pauses and accuracy worse than 50 m break route lines.",
                ),
                *(
                    (("Expected samples?", "Check phone recording and sharing."),)
                    if source and not count
                    else ()
                ),
            ),
        )
        self.configure_button.setEnabled(bool(source))
        zone = ZoneInfo(self.controller.settings.default_timezone)
        set_readonly_rows(
            self.details,
            (
                (
                    record.recorded_at.astimezone(zone).isoformat(timespec="seconds"),
                    f"{record.latitude:.6f}",
                    f"{record.longitude:.6f}",
                    f"±{record.accuracy_m:g} m",
                    record.provider + (" (mock)" if record.mocked else ""),
                    record.timezone,
                )
                for record in self.records[:200]
            ),
        )
        if not self.map_allowed():
            self.cancel_matching()
            self.stop_map()

    def render_route(self, *_args, fit=False):
        if self.private or not hasattr(self, "smoothed_features"):
            return
        view = self.route_view.currentData()
        self.features = (
            self._road_features
            if view == "roads" and self._road_features is not None
            else self.recorded_features
            if view == "recorded"
            else self.smoothed_features
        )
        self.preview.set_features(self.features, draw=True)
        if self.browser and self.map_allowed():
            self.browser.set_route(self.features, fit=fit)

    def cancel_matching(self):
        if self._road_job:
            self._road_job.set()
            self._road_job = None
        if self._road_future:
            self._road_future.cancel()
            self._road_future = None

    def clear_matching(self):
        self.cancel_matching()
        self._route_revision += 1
        self._road_features = None
        with QSignalBlocker(self.route_view):
            index = self.route_view.findData("roads")
            if index >= 0:
                selected = self.route_view.currentData() == "roads"
                self.route_view.removeItem(index)
                if selected:
                    self.route_view.setCurrentIndex(0)
        self.route_status.set_note(*ROUTE_NOTE)
        self.render_route()

    def snap_roads(self):
        if not self.map_allowed() or not self.records or self._road_job:
            return
        try:
            bounds = road_bounds(self.records)
        except RoadMatchError as error:
            self.route_status.setText(str(error))
            return
        if (
            self.owner.confirm(
                "Download roads for local matching?",
                "Download OpenStreetMap roads and paths from overpass-api.de for this range? "
                "The provider receives a rounded map area and your IP address. Individual GPS "
                "fixes and timestamps stay on this PC. The estimated route and road data remain "
                "in memory for this selection; changing the range, hiding this page or privacy "
                "masking clears them. Matching can be wrong where roads overlap or data is missing.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        if not self.map_allowed():
            return
        stopped = Event()
        self._road_job = stopped
        revision = self._route_revision
        controller = self.controller
        features, _ = route_features(
            self.records,
            controller.settings.default_timezone,
            prefer_gps=True,
            gps_only=True,
            max_gap_seconds=180,
        )
        self.snap_button.setEnabled(False)
        self.route_status.setText("Downloading area road data and matching locally…")

        def allowed():
            return not (
                stopped.is_set()
                or controller.is_closed
                or controller.network_refresh_paused
                or controller.metrics_locked
                or controller.settings.privacy_masking
            )

        def work():
            try:
                graph = download_roads(bounds, allowed=allowed)
                shaped, count = match_features(features, graph, cancelled=lambda: not allowed())
                result = (revision, stopped, shaped, count, "")
            except RoadMatchError as error:
                result = (revision, stopped, None, 0, str(error))
            except Exception:
                result = (
                    revision,
                    stopped,
                    None,
                    0,
                    "Road matching could not finish. Try a smaller range.",
                )
            if not stopped.is_set():
                with suppress(RuntimeError):
                    self.road_result.emit(result)

        if self._road_pool is None:
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hub-road-match")
            self._road_pool = pool
            self.destroyed.connect(lambda: pool.shutdown(wait=False, cancel_futures=True))
        self._road_future = self._road_pool.submit(work)

    def _road_finished(self, result):
        revision, stopped, features, count, error = result
        if stopped.is_set() or revision != self._route_revision or self._road_job is not stopped:
            return
        self._road_job = None
        if not self.map_allowed():
            return
        self.snap_button.setEnabled(bool(self.records))
        if error:
            self.route_status.setText(error)
            return
        if not count:
            self.route_status.setText(
                "No confident connected road match. Showing GPS; try a shorter range or compare recorded fixes."
            )
            return
        self._road_features = features
        if self.route_view.findData("roads") < 0:
            self.route_view.addItem("Roads and paths (estimated)", "roads")
        self.route_view.setCurrentIndex(self.route_view.findData("roads"))
        self.render_route()
        self.route_status.set_note(
            f"{count:,} fixes matched locally to roads or paths (estimated). "
            "© OpenStreetMap contributors",
            (
                ("Other sections", "Remain GPS."),
                ("Check a match", "Compare Recorded GPS to review uncertainty."),
            ),
        )

    def configure(self):
        source = self.source.currentData()
        if (
            source
            and self.owner.confirm(
                "Location history retention",
                f"Keep {self.retention.value()} days of history for this source? Shortening retention permanently deletes older coordinates. Existing files and phone history are separate copies.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.controller.location_repository.configure(
                source,
                enabled=self.controller.location_repository.permission(source)[0],
                retention_days=self.retention.value(),
            )
            self.refresh()
            self.owner.status.setText("Location retention saved on this PC.")

    def map_allowed(self):
        return bool(
            self.controller
            and not self.controller.is_closed
            and not self.private
            and self.isVisible()
            and not self.controller.network_refresh_paused
        )

    def load_map(self):
        if not self.map_allowed():
            self.owner.status.setText(
                "Open Travel history with network refresh enabled to load street tiles."
            )
            return
        self.stop_map()
        from personal_hub.ui.desktop.map_browser import MapBrowser

        self.browser = MapBrowser(
            self, allowed=self.map_allowed, position=MapPosition(), features=[]
        )
        self.browser.setAccessibleName("Travel history street map. Exact samples are listed below.")
        self.browser.setMinimumHeight(330)
        self.browser.set_route(self.features, fit=True)
        self.browser.status_changed.connect(self.owner.status.setText)
        self.map_layout.addWidget(self.browser)
        self.close_map_button.setEnabled(True)

    def stop_map(self):
        if self.browser:
            self.browser.shutdown()
            self.browser.deleteLater()
            self.browser = None
        self.close_map_button.setEnabled(False)

    def hideEvent(self, event):
        self.clear_matching()
        self.stop_map()
        super().hideEvent(event)

    def close_runtime(self):
        self.clear_matching()
        self.stop_map()
        if self._road_pool:
            self._road_pool.shutdown(wait=False, cancel_futures=True)
            self._road_pool = None

    def import_file(self):
        path = self.owner.choose_file(
            "Import encrypted location history", pattern="Location files (*.phlocations)"
        )
        if not path:
            return
        passphrase = self.owner.ask("Location file passphrase", secret=True)
        if not passphrase:
            return
        batch = decrypt_batch(self.owner.read_file(path, MAX_FILE), passphrase)
        if batch.source_id != self.source.currentData():
            raise ValueError("select the source matching this file")
        if (
            self.owner.confirm(
                "Import location history",
                f"Import {len(batch.records)} locations from the selected device? Location permission must be enabled first.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.controller.location_repository.ingest(batch)
            self.refresh()
            self.owner.status.setText(
                "Location file imported. Review the recorded dates in Travel history."
            )

    def export_file(self):
        if not self.records:
            return
        if (
            self.owner.confirm(
                "Export private route",
                "GeoJSON contains precise location history in plaintext. Anyone with the file can read it. "
                "Smoothed or road-matched displays contain estimates labeled in the file. "
                "Choose Recorded GPS for original coordinates. Export the displayed route?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        path = self.owner.choose_file(
            "Export private route GeoJSON",
            save=True,
            pattern="GeoJSON (*.geojson)",
            suffix="geojson",
        )
        if path:
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(self.features, stream)
            self.owner.status.setText("Displayed route exported as a GeoJSON file.")

    def delete(self):
        source = self.source.currentData()
        if not source:
            return
        start, end = self.bounds()
        count = self.controller.location_repository.delete(source, start, end)
        if not count:
            self.owner.status.setText(
                "No location samples in this period to delete. Choose another date or device."
            )
        if (
            count
            and self.owner.confirm(
                "Delete location history",
                f"Permanently remove {count} samples in this period from Hub? Existing files and the phone retain their copies. Re-importing these record IDs remains blocked.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.controller.location_repository.delete(source, start, end, apply=True)
            self.refresh()
            self.owner.status.setText(f"Deleted {count} location samples from this PC.")
