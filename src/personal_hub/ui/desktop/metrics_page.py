"""Accessible local metrics workspace and explicit device/transfer controls."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QEvent, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from personal_hub.devices import device_name
from personal_hub.metrics.contracts import MetricDefinition
from personal_hub.metrics.files import (
    MAX_FILE,
    parse_file,
)
from personal_hub.ui.desktop.controls import (
    WheelSafeComboBox,
    WheelSafeDateEdit,
)
from personal_hub.ui.desktop.database_access import try_database_access
from personal_hub.ui.desktop.motion import Tween
from personal_hub.ui.desktop.motion_widgets import animate_tabs
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.readable import SummaryCards
from personal_hub.ui.desktop.status_label import StatusLabel
from personal_hub.ui.desktop.tables import set_readonly_rows


class MeasurementValues(QTabWidget):
    """Exact values in labeled tables, keeping long record IDs out of prose."""

    def __init__(self):
        super().__init__()
        self.tables = []
        for title, headers in (
            ("Daily values", ("Date", "Value", "Unit")),
            (
                "Measurement records",
                ("Started", "Value", "Unit", "Timezone", "Record ID", "Revision"),
            ),
        ):
            table = QTableWidget(0, len(headers))
            table.setHorizontalHeaderLabels(headers)
            table.setAccessibleName(title)
            table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            table.verticalHeader().hide()
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            table.horizontalHeader().setStretchLastSection(True)
            table.setMinimumHeight(220)
            copy = QAction("Copy selection", table)
            copy.setShortcut(QKeySequence.StandardKey.Copy)
            copy.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            copy.triggered.connect(lambda _checked=False, target=table: self.copy_selection(target))
            table.addAction(copy)
            table.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
            self.addTab(table, title)
            self.tables.append(table)
        self.tables[0].horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for column in range(4):
            self.tables[1].horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        self.tables[1].setColumnWidth(4, 180)
        self.setAccessibleName("Daily metric values and measurement records")

    @staticmethod
    def copy_selection(table):
        indexes = table.selectedIndexes()
        if not indexes:
            return
        selected = {(index.row(), index.column()): index.data() for index in indexes}
        rows, columns = [index.row() for index in indexes], [index.column() for index in indexes]
        text = "\n".join(
            "\t".join(
                str(selected.get((row, column), ""))
                for column in range(min(columns), max(columns) + 1)
            )
            for row in range(min(rows), max(rows) + 1)
        )
        QApplication.clipboard().setText(text)

    def set_rows(self, daily, records):
        for table, rows in zip(self.tables, (daily, records), strict=True):
            set_readonly_rows(table, rows, tooltips=True, resize_rows=True)
        self.setTabText(1, f"Measurement records ({len(records)} shown, up to 200)")

    def clear(self):
        self.set_rows([], [])

    def toPlainText(self):
        return "\n".join(
            "\t".join(table.item(row, col).text() for col in range(table.columnCount()))
            for table in self.tables
            for row in range(table.rowCount())
        )


class Trend(QWidget):
    def __init__(self):
        super().__init__()
        self.points = []
        self.draw_in = Tween(self)
        self.setMinimumHeight(120)
        self.setAccessibleName("Metric trend; exact daily values are listed below")

    def set_points(self, points):
        points = list(points)
        changed, self.points = points != self.points, points
        if changed and any(point is not None for point in points):
            self.draw_in.play()
        elif not points:
            self.draw_in.finish()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.draw_in.active:
            painter.setClipRect(0, 0, round(self.width() * self.draw_in.progress), self.height())
        painter.setPen(QPen(self.palette().highlight().color(), 2))
        values = [p for p in self.points if p is not None]
        if not values:
            return
        low, high = min(values), max(values)
        previous = None
        for index, value in enumerate(self.points):
            if value is None:
                previous = None
                continue
            x = 12 + index * (self.width() - 24) / max(1, len(self.points) - 1)
            y = self.height() - 12 - (value - low) * (self.height() - 24) / (high - low or 1)
            if previous:
                painter.drawLine(*previous, int(x), int(y))
            painter.drawEllipse(int(x) - 2, int(y) - 2, 4, 4)
            previous = (int(x), int(y))


class MetricsActionStatus(QScrollArea):
    """Keep long action details readable without crowding out section navigation."""

    def __init__(self):
        super().__init__()
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self._fit_text)
        self.setObjectName("metricsActionResult")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.label = StatusLabel()
        self.label.setAccessibleName("Metrics action result details")
        self.setWidget(self.label)

    def text(self):
        return self.label.text()

    def setText(self, text):
        self.setVisible(bool(text))
        self.label.setText(text)
        self._fit_text()

    def clear(self):
        self.setText("")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_text()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "label") and event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
        ):
            self._fit_timer.start(0)

    def _fit_text(self):
        height = max(
            self.label.fontMetrics().lineSpacing(),
            self.label.heightForWidth(max(1, self.viewport().width())),
        )
        self.label.setMinimumHeight(height)
        self.setFixedHeight(min(96, height + 4))


class MetricsPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.controller = self.receiver = None
        self.private = self.locked = False
        self.dialogs = []
        self.setAccessibleName("Personal metrics and shared-folder history")
        layout = QVBoxLayout(self)
        heading = QLabel("Metrics")
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        description = QLabel("Review measurements and travel by source and device.")
        description.setTextFormat(Qt.TextFormat.PlainText)
        description.setWordWrap(True)
        layout.addWidget(description)
        self.status = MetricsActionStatus()
        self.status.setAccessibleName("Metrics action result")
        self.status.hide()
        layout.addWidget(self.status)
        self.section_choice = WheelSafeComboBox()
        self.section_choice.setAccessibleName("Metrics section")
        self.section_choice.hide()
        layout.addWidget(self.section_choice)
        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("Metrics sections")
        self.section_choice.currentIndexChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.section_choice.setCurrentIndex)
        layout.addWidget(self.tabs, 1)
        animate_tabs(self.tabs)
        overview = self.tab("Overview")
        self.metric_choice = WheelSafeComboBox()
        self.source = WheelSafeComboBox()
        self.start = WheelSafeDateEdit(QDate.currentDate().addDays(-6))
        self.end = WheelSafeDateEdit(QDate.currentDate())
        for combo in (self.metric_choice, self.source):
            combo.setSizeAdjustPolicy(
                WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(12)
        filters = QGroupBox("Choose measurements")
        filter_form = QFormLayout(filters)
        filter_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        overview.addWidget(filters)
        for name, control in (
            ("Metric", self.metric_choice),
            ("Source and device", self.source),
            ("From", self.start),
            ("Through", self.end),
        ):
            control.setAccessibleName(name)
            filter_form.addRow(name, control)
        self.start.setCalendarPopup(True)
        self.end.setCalendarPopup(True)
        self.button(overview, "Use selected source for summaries", self.primary)
        self.summary = QLabel("No measurements")
        self.summary.setObjectName("readingSummaryValue")
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        overview.addWidget(self.summary)
        self.summary_note = HelpNote("Set up Shared folder to receive phone history.")
        overview.addWidget(self.summary_note)
        self.trend = Trend()
        overview.addWidget(self.trend)
        self.values = MeasurementValues()
        overview.addWidget(self.values)
        self.card = QCheckBox("Show this metric in Daily overview")
        overview.addWidget(self.card)
        self.card.toggled.connect(self.save_card)
        maintenance = self.disclosure(overview, "Measurement history controls")
        self.button(maintenance, "Preview deletion in selected range", self.delete_history)
        self.button(maintenance, "Allow re-import of a deleted record", self.restore)

        transfer = self.tab("Shared folder")
        shared = self.group(transfer, "Phone and PC history")
        note = HelpNote(
            "Phone steps, app use and routes arrive through your shared folder.",
            (
                (
                    "1. Folder",
                    "Choose the same shared folder and protection on your phone, laptop and desktop.",
                ),
                (
                    "2. Phone",
                    "On Android, open Settings → Direct shared-folder upload and select the phone data to share.",
                ),
                ("3. Each PC", "Turn on the matching categories in Settings → Device sync."),
                ("4. Done", "Sources appear after folder sync. No device registration is needed."),
            ),
            glyph="sync",
        )
        shared.addWidget(note)
        self.folder_status = HelpNote(glyph="folder")
        self.folder_status.setAccessibleName("Shared-folder history status")
        shared.addWidget(self.folder_status)
        self.button(shared, "Open shared-folder settings", self.open_folder_settings)
        transfer.addStretch()

        custom = self.tab("Custom metrics and files")
        self.button(custom, "Define numeric metric or timed session", self.define)
        self.button(custom, "Import measurement JSON", lambda: self.raw_import(False))
        self.button(custom, "Import measurement CSV", lambda: self.raw_import(True))
        custom_hint = QLabel(
            "Custom files use the source selected in Overview. Phone history arrives through Shared folder."
        )
        custom_hint.setWordWrap(True)
        custom.addWidget(custom_hint)
        custom.addStretch()
        from personal_hub.ui.desktop.travel_panel import TravelPanel

        self.travel = TravelPanel(self)
        self.tabs.addTab(self.travel, "Travel history")
        from personal_hub.ui.desktop.combined_metrics import CombinedMetricsPanel

        self.combined = CombinedMetricsPanel(self, self.tab("Combined metrics"))
        self.combined_tab = self.tabs.widget(self.tabs.count() - 1)
        self.tabs.currentChanged.connect(self._section_changed)
        self.section_choice.addItems(
            [self.tabs.tabText(index) for index in range(self.tabs.count())]
        )
        for control in (self.metric_choice, self.source):
            control.currentIndexChanged.connect(self.refresh)
        for control in (self.start, self.end):
            control.dateChanged.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.tick)

    def tab(self, name):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setAccessibleName(f"Metrics · {name}")
        content = QWidget()
        layout = QVBoxLayout(content)
        scroll.setWidget(content)
        self.tabs.addTab(scroll, name)
        return layout

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 760
        self.section_choice.setVisible(compact)
        self.tabs.tabBar().setVisible(not compact)

    def _section_changed(self, _index):
        self._refresh_current_section(background=True)

    def _refresh_current_section(self, *, background=False):
        if self.tabs.currentWidget() is self.travel:
            self.safe(self.travel.refresh, refresh_after=False)
        elif self.tabs.currentWidget() is self.combined_tab and self.combined.service:
            self.safe(self.combined.refresh_choices, refresh_after=False)
        elif self.tabs.currentIndex() == 0:
            self.safe(lambda: self.refresh(background=background), refresh_after=False)
        elif self.tabs.currentIndex() == 1:
            self.safe(self.refresh_folder_status, refresh_after=False)

    @staticmethod
    def disclosure(layout, title):
        button = QToolButton()
        button.setText(title)
        button.setAccessibleName(title)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setCheckable(True)
        button.setArrowType(Qt.ArrowType.RightArrow)
        layout.addWidget(button)
        content = QWidget()
        content.hide()
        layout.addWidget(content)
        button.toggled.connect(content.setVisible)
        button.toggled.connect(
            lambda expanded: button.setArrowType(
                Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
            )
        )
        return QVBoxLayout(content)

    @staticmethod
    def group(layout, title):
        group = QGroupBox(title)
        layout.addWidget(group)
        return QVBoxLayout(group)

    def button(self, layout, name, handler, *, refresh_after=True):
        button = QPushButton(name)
        button.setAccessibleName(name)
        button.clicked.connect(lambda: self.safe(handler, refresh_after=refresh_after))
        layout.addWidget(button)
        return button

    def bind(self, controller, daily):
        self.controller, self.receiver = controller, controller.metrics_receiver
        today = QDate(datetime.now(ZoneInfo(controller.settings.default_timezone)).date())
        with QSignalBlocker(self.start), QSignalBlocker(self.end):
            self.start.setDate(today.addDays(-6))
            self.end.setDate(today)
        self.daily = daily
        self.travel.bind(controller)
        self.combined.bind(controller)
        self.daily_label = SummaryCards()
        self.daily_label.setAccessibleName("Selected personal metrics for this day")
        daily.layout().insertWidget(2, self.daily_label)
        self.timer.start()
        self.refresh()
        window = self.window()
        if hasattr(window, "destination_changed"):
            window.destination_changed.connect(
                lambda destination: (
                    self._refresh_current_section(background=True)
                    if destination == "Metrics"
                    else None
                )
            )

    def safe(self, handler, *, refresh_after=True):
        if self.private or not self.controller or self.controller.is_closed:
            return
        try:
            handler()
            if refresh_after:
                self.refresh()
        except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError, SQLAlchemyError):
            self.status.setText(
                "Could not complete this action. Check the source, permissions, file format, and connection."
            )

    def ask(self, title, value="", *, secret=False):
        dialog = QInputDialog(self)
        self.dialogs.append(dialog)
        dialog.setWindowTitle(title)
        dialog.setLabelText(title)
        dialog.setTextValue(value)
        dialog.setTextEchoMode(QLineEdit.EchoMode.Password if secret else QLineEdit.EchoMode.Normal)
        try:
            return dialog.textValue() if dialog.exec() else None
        finally:
            self.dialogs.remove(dialog)
            dialog.deleteLater()

    def confirm(self, title, text):
        if self.private:
            return QMessageBox.StandardButton.No
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(text)
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        self.dialogs.append(dialog)
        try:
            return dialog.exec()
        finally:
            self.dialogs.remove(dialog)
            dialog.deleteLater()

    def choose_file(
        self, title, *, directory=False, save=False, pattern="All files (*)", suffix="phmetrics"
    ):
        if self.private:
            return None
        dialog = QFileDialog(self, title)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.setFileMode(
            QFileDialog.FileMode.Directory
            if directory
            else QFileDialog.FileMode.AnyFile
            if save
            else QFileDialog.FileMode.ExistingFile
        )
        dialog.setNameFilter(pattern)
        if save:
            dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            dialog.setDefaultSuffix(suffix)
        self.dialogs.append(dialog)
        try:
            return dialog.selectedFiles()[0] if dialog.exec() else None
        finally:
            self.dialogs.remove(dialog)
            dialog.deleteLater()

    def set_state(self, *, private, locked):
        was_private = self.private
        self.private, self.locked = private, locked
        self.travel.set_private(private)
        if private:
            self.combined.clear_private()
        elif was_private and self.combined.service:
            self.combined.reload_saved()
            self.combined.load()
        if self.controller:
            if hasattr(self.controller, "mobile_workspace"):
                self.controller.mobile_workspace.hidden = private
            self.controller.metrics_locked = locked
            if self.controller.metrics_cloud_relay:
                self.controller.metrics_cloud_relay.presentation_hidden = private
                if locked:
                    self.controller.metrics_cloud_relay.pause()
                elif private:
                    self.controller.metrics_cloud_relay.clear_pairing()
        if private:
            for dialog in tuple(self.dialogs):
                dialog.reject()
            self.summary.clear()
            self.summary_note.clear()
            self.values.clear()
            self.status.clear()
            self.trend.set_points([])
            self.folder_status.clear()
            for combo in (self.metric_choice, self.source):
                with QSignalBlocker(combo):
                    combo.clear()
            if hasattr(self, "daily_label"):
                self.daily_label.clear()
            if self.receiver:
                with self.receiver.guard:
                    self.receiver.enrollments.clear()
        if locked and self.receiver:
            self.receiver.stop()
        self.tabs.setEnabled(not private)
        self.section_choice.setEnabled(not private)
        if not private:
            self.refresh()

    def tick(self):
        if not self.controller or self.controller.is_closed:
            self.timer.stop()
            return
        with try_database_access(self.controller) as ready:
            if ready:
                self._tick()

    def _tick(self):
        if not self.private:
            if self.isVisible():
                self._refresh_current_section(background=True)
            elif self.daily.isVisible():
                self.safe(lambda: self.refresh(background=True), refresh_after=False)

    def open_folder_settings(self):
        window = self.window()
        if hasattr(window, "show_destination"):
            window.show_destination("Settings")

    def refresh_folder_status(self):
        status = self.controller.sync_status(inspect_folder=False)
        if status.last_error:
            text = f"Shared-folder sync needs attention: {status.last_error}"
        elif not status.enabled:
            text = "Choose and save your shared folder in Settings → Sync across devices."
        elif status.last_sync_at:
            stamp = status.last_sync_at.astimezone(
                ZoneInfo(self.controller.settings.default_timezone)
            ).strftime("%Y-%m-%d %H:%M %Z")
            text = f"Last folder exchange: {stamp} · {status.remote_device_count} other device(s)."
        else:
            text = "Folder configured. Choose Sync now in Settings for the first exchange."
        selected = self.controller.history_sync.selected()
        categories = [
            name
            for collection, name in (
                ("measurements", "Steps and metrics"),
                ("phone_usage", "Phone app usage"),
                ("locations", "Travel history"),
            )
            if collection in selected
        ]
        text += "\nReceiving: " + (
            ", ".join(categories) if categories else "No phone history categories enabled"
        )
        self.folder_status.set_note(
            text,
            (
                ("Steps", "Overview"),
                ("Phone apps", "Screen time → Devices"),
                ("Routes", "Travel history"),
            ),
        )

    def populate(self, combo, items):
        selected = combo.currentData()
        with QSignalBlocker(combo):
            combo.clear()
            for label, value in items:
                combo.addItem(label, value)
            index = combo.findData(selected)
            combo.setCurrentIndex(index if index >= 0 else 0)

    def refresh(self, *_, background=False):
        if self.private or not self.controller or self.controller.is_closed:
            return
        repo = self.controller.metrics_repository
        definitions = repo.definitions()
        sources = repo.sources()
        if background and not self.isVisible():
            self.refresh_daily_cards(definitions, sources)
            return
        self.refresh_folder_status()
        self.populate(self.metric_choice, [(d.name, d.metric_id) for d in definitions])
        metric = self.metric_choice.currentData()
        self.populate(
            self.source,
            [("Primary source", None)]
            + [
                (
                    f"{device_name(self.controller.settings_repository, source.source_id, source.name)} · ID {source.source_id[:12]}",
                    source.source_id,
                )
                for source in sources
                if metric in source.metric_ids
            ],
        )
        chosen = self.source.currentData() or repo.primary(metric)
        start, end = self.start.date().toPython(), self.end.date().toPython()
        if end < start:
            self.summary.setText("Choose an end date on or after the start date.")
            self.summary_note.clear()
            self.values.clear()
            self.trend.set_points([])
            return
        summary = repo.summary(metric, start, end, chosen)
        self.summary.setText(
            f"{summary.value:,g} {summary.unit}" if summary.value is not None else "No measurements"
        )
        source_by_id = {source.source_id: source for source in sources}
        selected_source = source_by_id.get(summary.source_id)
        source_label = (
            f"{device_name(self.controller.settings_repository, selected_source.source_id, selected_source.name)} · ID {selected_source.source_id[:12]}"
            if selected_source is not None
            else f"ID {summary.source_id[:12]}"
            if summary.source_id
            else "No source selected"
        )
        self.summary_note.set_note(
            f"{source_label} · {summary.count:,} record{'' if summary.count == 1 else 's'}"
            if summary.value is not None
            else f"{source_label} · Nothing recorded for these dates",
            ()
            if summary.value is not None
            else (
                ("Try", "Another source or date range."),
                ("Phone history", "Check Shared folder for setup and sync status."),
            ),
        )
        daily, points = [], []
        for index in range(min((end - start).days + 1, 366)):
            day = start + timedelta(days=index)
            item = repo.summary(metric, day, day, chosen)
            points.append(item.value)
            daily.append(
                (
                    str(day),
                    f"{item.value:g}" if item.value is not None else "Unavailable",
                    item.unit,
                )
            )
        records = repo.records(metric, chosen, start, end, limit=200) if chosen else []
        detail = [
            (
                r.start.isoformat(),
                r.value if r.value is not None else "Session",
                r.unit,
                r.timezone,
                r.record_id,
                r.revision,
            )
            for _, r in records
        ]
        self.values.set_rows(daily, detail)
        self.trend.set_points(points)
        cards = self.controller.settings_repository.get("metrics.daily_cards", [])
        with QSignalBlocker(self.card):
            self.card.setChecked(metric in cards)
        if not background or self.daily.isVisible():
            self.refresh_daily_cards(definitions, sources)
        if self.tabs.currentWidget() is self.combined_tab:
            self.combined.preview()

    def refresh_daily_cards(self, definitions, sources):
        repo = self.controller.metrics_repository
        source_by_id = {source.source_id: source for source in sources}
        cards = self.controller.settings_repository.get("metrics.daily_cards", [])
        lines = []
        definitions = {definition.metric_id: definition.name for definition in definitions}
        for identifier in cards:
            try:
                item = repo.summary(identifier, self.daily.day, self.daily.day)
                lines.append(
                    (
                        definitions.get(identifier, identifier),
                        f"{item.value:g} {item.unit}" if item.value is not None else "Unavailable",
                        (
                            f"Source/device: {source_by_id[item.source_id].name} · "
                            f"ID {item.source_id[:12]}"
                            if item.source_id in source_by_id
                            else f"Source ID {item.source_id[:12]}"
                            if item.source_id
                            else "Source/device: not recorded"
                        ),
                    )
                )
            except (ValueError, StopIteration):
                continue
        lines.extend(self.combined.daily_cards(self.daily.day))
        self.daily_label.set_cards(lines)
        self.daily_label.set_compact(self.daily.width() < 650)

    def save_card(self, enabled):
        if self.private or not self.controller:
            return
        cards = set(self.controller.settings_repository.get("metrics.daily_cards", []))
        identifier = self.metric_choice.currentData()
        cards.add(identifier) if enabled else cards.discard(identifier)
        self.controller.settings_repository.set("metrics.daily_cards", sorted(cards))
        self.refresh()

    def primary(self):
        self.controller.metrics_repository.set_primary(
            self.metric_choice.currentData(), self.source.currentData()
        )
        self.status.setText("Selected source saved for summaries on this device.")

    def define(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Define a personal metric")
        form = QFormLayout(dialog)
        identifier, name, unit = QLineEdit(), QLineEdit(), QLineEdit()
        kind, aggregation = WheelSafeComboBox(), WheelSafeComboBox()
        kind.addItem("Numeric reading at a time", "point")
        kind.addItem("Total over an interval", "interval")
        kind.addItem("Timed session", "session")
        for label, value in (
            ("Latest", "latest"),
            ("Sum", "sum"),
            ("Minimum", "min"),
            ("Maximum", "max"),
            ("Arithmetic mean", "mean"),
            ("Duration", "duration"),
        ):
            aggregation.addItem(label, value)
        for label, control in (
            ("Metric ID (simple lowercase name)", identifier),
            ("Display name", name),
            ("Unit (for example celsius)", unit),
            ("Measurement type", kind),
            ("Summary calculation", aggregation),
        ):
            control.setAccessibleName(label)
            form.addRow(label, control)

        def update_kind():
            session = kind.currentData() == "session"
            aggregation.setEnabled(not session)
            unit.setEnabled(not session)
            aggregation.setCurrentIndex(aggregation.findData("duration" if session else "latest"))
            if session:
                unit.setText("seconds")

        kind.currentIndexChanged.connect(update_kind)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        error = QLabel()
        error.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow(error)

        def save():
            try:
                definition = MetricDefinition(
                    metric_id=identifier.text().strip(),
                    name=name.text().strip(),
                    unit=unit.text().strip(),
                    kind=kind.currentData(),
                    aggregation=aggregation.currentData(),
                )
                self.controller.metrics_repository.define(definition)
                dialog.accept()
            except (ValueError, SQLAlchemyError):
                error.setText(
                    "Check the ID, unit and calculation. Sessions use duration in seconds."
                )

        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        self.dialogs.append(dialog)
        try:
            dialog.exec()
        finally:
            self.dialogs.remove(dialog)
            dialog.deleteLater()

    def read_file(self, path, maximum=MAX_FILE):
        with Path(path).open("rb") as stream:
            data = stream.read(maximum + 1)
        if len(data) > maximum:
            raise ValueError("file too large")
        return data

    def show_import_result(self, result):
        self.status.setText(
            f"Import complete · Saved: {result['accepted']} · Unchanged: {result['unchanged']} · "
            f"Skipped previously deleted: {result['suppressed']}. Review in Overview."
        )

    def raw_import(self, csv_mode):
        source = self.source.currentData() or self.controller.metrics_repository.primary(
            self.metric_choice.currentData()
        )
        if not source:
            raise ValueError("select an imported source in Overview first")
        path = self.choose_file("Import measurements")
        if not path:
            return
        options = {}
        if csv_mode:
            saved = self.controller.settings_repository.get(
                "metrics.csv_mapping", {"start": "timestamp", "value": "value"}
            )
            mapping = self.ask("CSV field-to-column mapping JSON", json.dumps(saved))
            timezone = self.ask("CSV reporting timezone", self.controller.settings.default_timezone)
            if not mapping or not timezone:
                return
            definition = next(
                d
                for d in self.controller.metrics_repository.definitions()
                if d.metric_id == self.metric_choice.currentData()
            )
            options = dict(
                csv_mapping=json.loads(mapping),
                timezone=timezone,
                metric_id=definition.metric_id,
                unit=definition.unit,
            )
        batch = parse_file(self.read_file(path, 1024 * 1024), source_id=source, **options)
        if (
            self.confirm(
                "Import preview",
                f"Import {len(batch.records)} records for {source}?\nMetrics: {', '.join(sorted({r.metric_id for r in batch.records}))}",
            )
            == QMessageBox.StandardButton.Yes
        ):
            result = self.controller.metrics_repository.ingest(batch)
            if csv_mode:
                self.controller.settings_repository.set(
                    "metrics.csv_mapping", options["csv_mapping"]
                )
            self.show_import_result(result)

    def delete_history(self):
        repo = self.controller.metrics_repository
        options = dict(
            metric_id=self.metric_choice.currentData(),
            source_id=self.source.currentData() or repo.primary(self.metric_choice.currentData()),
            start=self.start.date().toPython(),
            end=self.end.date().toPython(),
        )
        count = repo.delete_history(**options)
        if not count:
            self.status.setText(
                "No measurement records in this range to delete. Choose another source or date range."
            )
        if (
            count
            and self.confirm(
                "Delete metrics",
                f"Delete {count} records in this range? Old files will remain suppressed.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            repo.delete_history(**options, apply=True)
            self.status.setText(f"Deleted {count} measurement records from this PC.")

    def restore(self):
        identifier = self.ask("Exact deleted record ID to allow again")
        source = self.source.currentData() or self.controller.metrics_repository.primary(
            self.metric_choice.currentData()
        )
        if identifier and source:
            self.controller.metrics_repository.restore_identity(source, identifier)
