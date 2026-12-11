"""Daily/weekly private travel review with offline preview and an opt-in basemap."""

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QPointF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QHeaderView,
    QLabel,
    QMessageBox,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from personal_hub.location_history.files import MAX_FILE, decrypt_batch
from personal_hub.location_history.routes import period_bounds, route_features
from personal_hub.places.contracts import MapPosition
from personal_hub.ui.desktop.controls import WheelSafeComboBox, WheelSafeDateEdit, WheelSafeSpinBox

COLORS = ("#58bfa5", "#62a6ef", "#e6a45d", "#bf87e8", "#ef7991", "#a4b857", "#7bc8da")


class RoutePreview(QWidget):
    """Offline coordinate overview; no provider request, tiles or inferred roads."""

    def __init__(self):
        super().__init__()
        self.features = {"type": "FeatureCollection", "features": []}
        self.setMinimumHeight(250)
        self.setAccessibleName("Offline travel route overview. Exact coordinates are listed below.")

    def set_features(self, features):
        self.features = features
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.palette().base())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        segments = []
        for feature in self.features["features"]:
            coordinates = feature["geometry"]["coordinates"]
            if feature["geometry"]["type"] == "Point":
                coordinates = [coordinates]
            segments.append(
                (
                    coordinates,
                    COLORS[feature["properties"]["color"]],
                    feature["properties"].get("current", False),
                )
            )
        points = [p for segment, _, _ in segments for p in segment]
        painter.setPen(self.palette().text().color())
        if not points:
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "No recorded locations in this period"
            )
            return
        left, right = min(p[0] for p in points), max(p[0] for p in points)
        bottom, top = min(p[1] for p in points), max(p[1] for p in points)
        xspan, yspan = max(right - left, 0.0002), max(top - bottom, 0.0002)
        for coordinates, color, current in segments:
            painter.setPen(QPen(QColor(color), 3))
            previous = None
            for lon, lat in coordinates:
                point = QPointF(
                    30 + (lon - left) / xspan * (self.width() - 60),
                    self.height() - 40 - (lat - bottom) / yspan * (self.height() - 70),
                )
                if previous is not None:
                    painter.drawLine(previous, point)
                painter.drawEllipse(point, 8 if current else 3, 8 if current else 3)
                previous = point
        painter.setPen(self.palette().text().color())
        painter.drawText(8, 18, f"North ↑   {top:.4f}°")
        painter.drawText(
            8, self.height() - 8, f"{left:.4f}° to {right:.4f}° longitude · coordinate overview"
        )


class TravelPanel(QScrollArea):
    def __init__(self, owner):
        super().__init__()
        self.owner, self.controller = owner, None
        self.private, self.browser = False, None
        self.features = {"type": "FeatureCollection", "features": []}
        self.records = ()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAccessibleName("Metrics · Travel history")
        content = QWidget()
        self.setWidget(content)
        layout = QVBoxLayout(content)
        intro = QLabel(
            "Review your phone's recorded route by day or Monday–Sunday week. Location collection is separate from steps and requires explicit permission on both devices."
        )
        intro.setWordWrap(True)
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
            owner.button(layout, text, handler)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.summary)
        self.preview = RoutePreview()
        layout.addWidget(self.preview)
        self.map_layout = QVBoxLayout()
        layout.addLayout(self.map_layout)
        self.load_map_button = owner.button(layout, "Load online street map", self.load_map)
        self.close_map_button = owner.button(layout, "Close online map", self.stop_map)
        self.close_map_button.setEnabled(False)
        credits = QLabel(
            "Online basemap: OpenFreeMap · © OpenMapTiles · © OpenStreetMap contributors. Map tiles reveal the viewed area to the provider. Offline overview sends nothing."
        )
        credits.setWordWrap(True)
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
        permissions = owner.disclosure(layout, "Location permission and retention")
        self.approved = QCheckBox("Allow location receipt")
        self.approved.setAccessibleName("Allow this device to send location history")
        permissions.addWidget(self.approved)
        self.retention = WheelSafeSpinBox()
        self.retention.setRange(1, 365)
        self.retention.setValue(90)
        self.retention.setAccessibleName("Days to keep this device's location history")
        retention_form = QFormLayout()
        retention_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        retention_form.addRow("Keep location history (days)", self.retention)
        permissions.addLayout(retention_form)
        self.configure_button = owner.button(permissions, "Save location settings", self.configure)
        self.configure_button.setAccessibleName("Save location permission and retention")
        files = owner.disclosure(layout, "Location files and deletion")
        for text, handler in (
            ("Import encrypted location file", self.import_file),
            ("Export displayed route (GeoJSON)", self.export_file),
            ("Delete history for selected period…", self.delete),
        ):
            owner.button(files, text, handler)
        self.source.currentIndexChanged.connect(self.refresh)
        self.period.currentIndexChanged.connect(self.refresh)
        self.day.dateChanged.connect(self.refresh)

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
            self.stop_map()
            self.records = ()
            self.features = {"type": "FeatureCollection", "features": []}
            self.preview.set_features(self.features)
            self.details.setRowCount(0)
            self.summary.clear()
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
                    f"{s.name} · ID {s.source_id[:12]}" + (" (revoked)" if s.revoked else ""),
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
            self.approved.setChecked(enabled)
            self.retention.setValue(days)
            self._permission_source = source
        start, end = self.bounds()
        key = (source, start, end)
        fit = getattr(self, "_selection_key", None) != key or not self.records
        self._selection_key = key
        self.records = repository.records(source, start, end) if source else ()
        self.features, distance = route_features(
            self.records, self.controller.settings.default_timezone
        )
        self.preview.set_features(self.features)
        count = repository.count(source, start, end) if source else 0
        selected_source = self.controller.metrics_repository.source(source) if source else None
        source_label = (
            f"{selected_source.name} · ID {selected_source.source_id[:12]}"
            if selected_source is not None
            else f"Source ID {source[:12]}"
            if source
            else "No device/source selected"
        )
        self.summary.setText(
            f"Device/source: {source_label}\n"
            f"{start.date()} through {(end - timedelta(days=1)).date()} · {self.controller.settings.default_timezone}\n"
            f"{count:,} recorded fixes; {len(self.records):,} displayed. Approximate connected distance: {distance / 1000:.2f} km.\n"
            "Lines connect samples only; gaps, pauses and poor accuracy break routes. Days use different colors. No data means unrecorded travel, not staying home."
            + (
                " Narrow the range to see the remaining samples."
                if count > len(self.records)
                else ""
            )
            + (
                "\nNo registered source. Open Devices and transfer to register your phone first."
                if not source
                else "\nThis source is revoked. Existing history remains available; review it in Devices and transfer."
                if self.controller.metrics_repository.source(source).revoked
                else "\nLocation receipt is off. Open Location permission and retention to review access. Existing history remains available."
                if not enabled
                else "\nNo samples in this period. Try another date or device, or import a location file. Check phone recording and sync if you expected new samples."
                if not count
                else ""
            )
        )
        self.configure_button.setEnabled(bool(source))
        self.details.setRowCount(min(200, len(self.records)))
        zone = ZoneInfo(self.controller.settings.default_timezone)
        for row, record in enumerate(self.records[:200]):
            values = (
                record.recorded_at.astimezone(zone).isoformat(timespec="seconds"),
                f"{record.latitude:.6f}",
                f"{record.longitude:.6f}",
                f"±{record.accuracy_m:g} m",
                record.provider + (" (mock)" if record.mocked else ""),
                record.timezone,
            )
            for column, value in enumerate(values):
                self.details.setItem(row, column, QTableWidgetItem(value))
        if self.browser:
            if not self.map_allowed():
                self.stop_map()
            else:
                self.browser.set_route(self.features, fit=fit)

    def configure(self):
        source = self.source.currentData()
        if (
            source
            and self.owner.confirm(
                "Location history permission",
                f"{'Allow' if self.approved.isChecked() else 'Stop'} receiving location history for this device and keep {self.retention.value()} days? Shortening retention permanently deletes older coordinates. Existing files and phone history are separate copies.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.controller.location_repository.configure(
                source, enabled=self.approved.isChecked(), retention_days=self.retention.value()
            )
            self.owner.status.setText("Location permission and retention saved on this PC.")

    def map_allowed(self):
        return bool(
            self.controller
            and not self.controller.is_closed
            and not self.private
            and self.isVisible()
            and not self.controller.network_requests_paused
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
        self.stop_map()
        super().hideEvent(event)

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
                "GeoJSON contains precise location history in plaintext. Anyone with the file can read it. Export the displayed route?",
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
