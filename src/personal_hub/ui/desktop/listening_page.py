"""Opt-in playback collection and source-separated local history."""

from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QSignalBlocker, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGridLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from personal_hub.playback.collector import PlaybackRuntime
from personal_hub.playback.contracts import PlaybackSettings
from personal_hub.ui.desktop.controls import WheelSafeComboBox, WheelSafeDateEdit, WheelSafeSpinBox
from personal_hub.ui.desktop.icons import hub_icon
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.tables import set_readonly_rows


def duration(seconds):
    return f"{int(seconds) // 3600}h {(int(seconds) % 3600) // 60}m {int(seconds) % 60}s"


class _ListeningQuery(QThread):
    ready = Signal(object)
    failed = Signal()

    def __init__(self, repository, options, revision, parent):
        super().__init__(parent)
        self.repository, self.options, self.revision = repository, options, revision

    def run(self):
        try:
            start, end, zone, device, search, offset = self.options
            summary = self.repository.summary(start, end, zone, device=device, search=search)
            rows = self.repository.records(
                start, end, zone, device=device, search=search, limit=100, offset=offset
            )
            self.ready.emit((self.revision, summary, rows, self.repository.devices()))
        except Exception:
            self.failed.emit()


class ListeningPage(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.private = False
        self.controller = self.runtime = self.worker = None
        self.revision, self.offset = 0, 0
        # Supplied by the Screen time page, which owns the names, rules and icon caches.
        self.identify = lambda kind, identity, device=None: (identity, None)
        self.device_names = {}
        self.pending = False
        self.stopped = False
        content = QWidget()
        self.setWidget(content)
        layout = QVBoxLayout(content)
        title = QLabel("Listening history")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        layout.addWidget(
            HelpNote(
                "See what played on your PC and phone. Plays are saved after one minute.",
                (
                    ("Sources", "Windows and Android apps that report media playback."),
                    ("Counted", "The first minute is included once playback is continuous."),
                    ("Titles", "Can include videos and podcasts."),
                    ("Artist, album", "Saved only when the player provides them."),
                    (
                        "Gaps",
                        "Pauses, unavailable apps and samples over 15 seconds apart add no time. "
                        "Recording pauses while Hub is locked or masked.",
                    ),
                    ("Overlap", "Apps and devices playing at the same time each count."),
                    (
                        "Never captured",
                        "Audio, screenshots, notification content or provider accounts.",
                    ),
                ),
            )
        )
        self.enabled = QCheckBox("Record playback on this PC")
        self.enabled.setAccessibleName("Opt in to Windows media playback recording")
        self.enabled.setToolTip("Recording continues while Hub runs in the tray.")
        layout.addWidget(self.enabled)
        self.state = self.label("Recording is off until you enable it.", layout)
        form = QFormLayout()
        self.settings_form = form
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.exclusions = QLineEdit()
        self.exclusions.setMaxLength(4096)
        self.exclusions.setAccessibleName("Excluded media app identifiers")
        self.retention = WheelSafeSpinBox()
        self.retention.setRange(1, 365)
        self.retention.setValue(30)
        self.retention.setSuffix(" days")
        form.addRow("Exclude apps (comma-separated IDs)", self.exclusions)
        form.addRow("Keep observed history", self.retention)
        layout.addLayout(form)
        self.save = QPushButton("Save playback settings")
        layout.addWidget(self.save)
        layout.addWidget(
            HelpNote(
                "Add plays from your phone",
                (
                    ("1", "On the phone, allow media-session access."),
                    ("2", "Turn on Playback recording in the companion."),
                    ("3", "Turn on Share listening history on the phone."),
                    ("4", "Turn it on here in Settings → Device sync."),
                ),
                glyph="phone",
            )
        )
        filters = QGridLayout()
        self.filters_layout = filters
        self.start, self.end = (
            WheelSafeDateEdit(QDate.currentDate().addDays(-6)),
            WheelSafeDateEdit(QDate.currentDate()),
        )
        for control, name in (
            (self.start, "Listening history start date"),
            (self.end, "Listening history end date"),
        ):
            control.setCalendarPopup(True)
            control.setDisplayFormat("yyyy-MM-dd")
            control.setMaximumDate(QDate(9999, 12, 30))
            control.setAccessibleName(name)
            filters.addWidget(control, 0, filters.count())
        self.devices = WheelSafeComboBox()
        self.devices.setAccessibleName("Filter listening history by original device")
        self.devices.addItem("All devices (kept separate)", None)
        self.devices.setSizeAdjustPolicy(
            WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.devices.setMinimumContentsLength(14)
        filters.addWidget(self.devices, 0, 2)
        layout.addLayout(filters)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search title, artist, album or app")
        self.search.setAccessibleName("Search listening history")
        self.search.setMaxLength(200)
        layout.addWidget(self.search)
        self.summary = self.label("No observed playback.", layout)
        self.summary.setAccessibleName("Observed playback totals by source device")
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ("Started", "Device", "App", "Title", "Artist", "Album", "Playing time")
        )
        self.table.setAccessibleName("Observed background media playback intervals")
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setMaximumSectionSize(300)
        self.table.setMinimumHeight(280)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        layout.addWidget(self.table)
        actions = QGridLayout()
        self.actions_layout = actions
        self.previous, self.more, self.refresh_button = (
            QPushButton("Previous 100"),
            QPushButton("Next 100"),
            QPushButton("Refresh local history"),
        )
        for button in (self.previous, self.more, self.refresh_button):
            actions.addWidget(button, 0, actions.count())
        layout.addLayout(actions)
        self.delete = QPushButton("Delete selected history…")
        self.delete.setAccessibleName("Delete selected period's listening history")
        layout.addWidget(self.delete)
        self.feedback = self.label("", layout)
        self.save.clicked.connect(self.configure)
        self.enabled.toggled.connect(self.configure)
        self.delete.clicked.connect(self.erase)
        self.refresh_button.clicked.connect(self.refresh)
        self.previous.clicked.connect(lambda: self.page(-100))
        self.more.clicked.connect(lambda: self.page(100))
        for control in (self.start, self.end):
            control.dateChanged.connect(self.filters_changed)
        self.devices.currentIndexChanged.connect(self.filters_changed)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setInterval(250)
        self.delay.timeout.connect(self.filters_changed)
        self.search.textChanged.connect(lambda: self.delay.start())
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.tick)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.viewport().width() < 760
        if not hasattr(self, "filters_layout"):
            return
        for layout, widgets in (
            (self.filters_layout, (self.start, self.end, self.devices)),
            (self.actions_layout, (self.previous, self.more, self.refresh_button)),
        ):
            for index, widget in enumerate(widgets):
                layout.removeWidget(widget)
                layout.addWidget(widget, index if compact else 0, 0 if compact else index)
        self.settings_form.setRowWrapPolicy(
            QFormLayout.RowWrapPolicy.WrapAllRows
            if compact
            else QFormLayout.RowWrapPolicy.WrapLongRows
        )

    @staticmethod
    def label(text, layout):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    def bind(self, controller, window):
        self.controller, self.window = controller, window
        self.runtime = PlaybackRuntime(
            controller.playback_repository,
            controller.settings_repository,
            controller.sync_service.device_id(),
            blocked=lambda: self.stopped or self.private or controller.is_closed,
        )
        controller.playback_runtime = self.runtime
        settings = self.runtime.settings
        with QSignalBlocker(self.enabled):
            self.enabled.setChecked(settings.enabled)
        self.exclusions.setText(", ".join(settings.excluded_apps))
        self.retention.setValue(settings.retention_days)
        self.runtime.start()
        self.timer.start()
        window.destination_changed.connect(
            lambda name: self.refresh() if name == "Listening history" else None
        )

    def configure(self, *_):
        if not self.runtime or self.private:
            return
        try:
            settings = PlaybackSettings(
                enabled=self.enabled.isChecked(),
                retention_days=self.retention.value(),
                excluded_apps=tuple(
                    v.strip() for v in self.exclusions.text().split(",") if v.strip()
                ),
            )
            if (
                settings.retention_days < self.runtime.settings.retention_days
                and QMessageBox.question(
                    self,
                    "Shorten retention",
                    "Delete local listening history older than this retention period? Shared deletion markers prevent it returning from peers.",
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
            self.runtime.configure(settings)
            self.controller.playback_repository.cleanup(settings.retention_days)
            self.feedback.setText(
                "Playback settings saved on this PC. Collection and sharing are separate."
            )
            self.refresh()
        except (ValueError, OSError, RuntimeError):
            self.feedback.setText(
                "Could not save playback settings. Use exact app IDs and 1–365 days."
            )

    def options(self):
        start, end = self.start.date().toPython(), self.end.date().toPython()
        if end < start:
            raise ValueError("Choose an end date on or after the start date")
        return (
            start,
            end,
            self.controller.settings.default_timezone,
            self.devices.currentData(),
            self.search.text(),
            self.offset,
        )

    def filters_changed(self, *_):
        self.offset = 0
        self.refresh()

    def page(self, delta):
        self.offset = max(0, self.offset + delta)
        self.refresh()

    def refresh(self, *_):
        if self.stopped or self.private or not self.controller or not self.isVisible():
            return
        self.revision += 1
        if self.worker:
            self.pending = True
            return
        try:
            options = self.options()
        except ValueError:
            self.feedback.setText("Choose an end date on or after the start date.")
            return
        self.worker = _ListeningQuery(
            self.controller.playback_repository, options, self.revision, self
        )
        self.worker.ready.connect(self.render)
        self.worker.failed.connect(
            lambda: (
                self.feedback.setText("Listening history could not be loaded.")
                if not self.private
                else None
            )
        )
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def render(self, result):
        revision, summary, records, devices = result
        if self.private or self.stopped or revision != self.revision:
            return
        self.device_names = {
            source.source_id: source.name for source in self.controller.metrics_repository.sources()
        }
        totals = {}
        for device, _app, _artist, _title, seconds, _count in summary:
            totals[device] = totals.get(device, 0) + seconds
        self.summary.setText(
            "\n".join(
                f"{self.device_name(device)} · {duration(seconds)} playing"
                for device, seconds in sorted(totals.items())
            )
            or "No playback recorded in this period."
        )
        selected = self.devices.currentData()
        with QSignalBlocker(self.devices):
            self.devices.clear()
            self.devices.addItem("All devices (kept separate)", None)
            for device in devices:
                self.devices.addItem(
                    f"{self.device_name(device)} · {device[:12]}",
                    device,
                )
            self.devices.setCurrentIndex(max(0, self.devices.findData(selected)))
        zone = ZoneInfo(self.controller.settings.default_timezone)
        described = [self.identify("playback", r.app, r.device_id) for r in records]
        set_readonly_rows(
            self.table,
            [
                (
                    r.start.astimezone(zone).strftime("%Y-%m-%d %I:%M:%S %p %Z"),
                    self.device_name(r.device_id),
                    name,
                    r.title,
                    r.artist,
                    r.album,
                    duration((r.end - r.start).total_seconds()),
                )
                for r, (name, _) in zip(records, described, strict=True)
            ],
            tooltips=True,
        )
        for row, (record, (_, icon)) in enumerate(zip(records, described, strict=True)):
            self.table.item(row, 1).setIcon(
                hub_icon(
                    "phone" if record.platform == "android" else "pc",
                    self.palette().color(self.foregroundRole()).name(),
                )
            )
            self.table.item(row, 1).setToolTip(f"{record.platform} · {record.device_id}")
            self.table.item(row, 2).setToolTip(record.app)
            if icon is not None:
                self.table.item(row, 2).setIcon(icon)
        self.previous.setEnabled(self.offset > 0)
        self.more.setEnabled(len(records) == 100)

    def device_name(self, device):
        if device == self.controller.sync_service.device_id():
            return "This PC"
        return self.device_names.get(device, f"Device {device[:12]}")

    def finished(self):
        old, self.worker = self.worker, None
        if old:
            old.deleteLater()
        if self.pending:
            self.pending = False
            self.refresh()

    def tick(self):
        if not self.runtime or self.stopped:
            return
        if self.private:
            return
        # Never wait on a provider/database lock from a recurring Qt tick.
        if self.runtime.guard.acquire(blocking=False):
            try:
                self.state.setText(self.runtime.state)
                with QSignalBlocker(self.enabled):
                    self.enabled.setChecked(self.runtime.settings.enabled)
            finally:
                self.runtime.guard.release()
        self.refresh()

    def erase(self):
        if not self.controller or self.private:
            return
        try:
            start, end, zone, device, _, _ = self.options()
            count = self.controller.playback_repository.delete_range(
                start, end, zone, preview=True, device=device
            )
            if (
                QMessageBox.question(
                    self,
                    "Delete listening history",
                    f"Delete {count} entire intervals overlapping these dates for the selected device(s)? Existing exports/backups and phone originals remain separate copies.",
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
            self.runtime.clear_transient()
            self.controller.playback_repository.delete_range(start, end, zone, device=device)
            self.feedback.setText(
                "Selected listening history deleted; future observations start a new interval."
            )
            self.refresh()
        except (ValueError, RuntimeError, OSError):
            self.feedback.setText("Listening history deletion failed safely.")

    def set_private(self, private):
        self.private = bool(private)
        self.revision += 1
        if self.private:
            self.table.setRowCount(0)
            self.summary.clear()
            self.feedback.clear()
            self.exclusions.clear()
            self.search.clear()
            self.devices.clear()
            self.state.setText("Listening history hidden for privacy")
        elif self.runtime:
            self.exclusions.setText(", ".join(self.runtime.settings.excluded_apps))
            self.refresh()
        self.widget().setEnabled(not private)
        if self.runtime:
            self.runtime.clear_transient()

    def close_runtime(self):
        self.stopped = True
        self.timer.stop()
        if self.runtime:
            self.runtime.close()
        if self.worker:
            self.worker.wait()
            self.worker.deleteLater()
            self.worker = None
