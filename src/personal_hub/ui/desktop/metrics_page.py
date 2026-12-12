"""Accessible local metrics workspace and explicit device/transfer controls."""

from __future__ import annotations

import ipaddress
import json
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QEvent, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QPainter, QPen
from PySide6.QtNetwork import QNetworkInterface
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
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from personal_hub.cloud_relay.transport import RelayError
from personal_hub.metrics.contracts import MetricDefinition, MetricSource
from personal_hub.metrics.files import (
    MAX_FILE,
    decrypt_snapshot,
    encrypt_snapshot,
    export_snapshots,
    import_snapshot,
    parse_file,
)
from personal_hub.metrics.receiver import ReceiverStartError
from personal_hub.ui.desktop.controls import (
    WheelSafeComboBox,
    WheelSafeDateEdit,
    WheelSafeSpinBox,
)
from personal_hub.ui.desktop.readable import SummaryCards
from personal_hub.ui.desktop.status_label import StatusLabel


def local_receiver_interfaces():
    """List active private IPv4 interfaces locally, without DNS or probing peers."""
    choices = set()
    for interface in QNetworkInterface.allInterfaces():
        flags = interface.flags()
        if not flags & QNetworkInterface.InterfaceFlag.IsUp:
            continue
        if flags & QNetworkInterface.InterfaceFlag.IsLoopBack:
            continue
        for entry in interface.addressEntries():
            address = entry.ip().toString()
            try:
                parsed = ipaddress.IPv4Address(address)
            except ipaddress.AddressValueError:
                continue
            if parsed.is_private and not (
                parsed.is_loopback or parsed.is_unspecified or parsed.is_link_local
            ):
                choices.add((interface.humanReadableName(), address))
    return sorted(choices)[:64]


class MetricPermissionsDialog(QDialog):
    """Choose only known metrics, with the source contract's selection bounds."""

    def __init__(self, definitions, selected, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Permitted metrics")
        self.resize(540, 380)
        layout = QVBoxLayout(self)
        for text in (
            "Choose the metrics this source may send. Check all that apply.",
            "Android Companion sends Steps. Custom metrics appear here after you define "
            "or import them and need a compatible sender.",
        ):
            label = QLabel(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        self.metrics = QListWidget()
        self.metrics.setAccessibleName("Permitted metrics; check one or more")
        self.metrics.setMinimumHeight(140)
        for definition in definitions:
            item = QListWidgetItem(
                f"{definition.name} ({definition.unit})\nMetric ID: {definition.metric_id}"
            )
            item.setData(Qt.ItemDataRole.UserRole, definition.metric_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if definition.metric_id in selected
                else Qt.CheckState.Unchecked
            )
            self.metrics.addItem(item)
        layout.addWidget(self.metrics)
        note = QLabel(
            "Travel history has separate permissions in the Travel history tab. "
            "Phone screen time stays on the phone."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.selection_status = QLabel()
        layout.addWidget(self.selection_status)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.metrics.itemChanged.connect(self.update_selection)
        self.update_selection()

    def selected_metrics(self):
        return tuple(
            self.metrics.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.metrics.count())
            if self.metrics.item(index).checkState() == Qt.CheckState.Checked
        )

    def update_selection(self, *_):
        count = len(self.selected_metrics())
        self.selection_status.setText(f"{count} selected. Choose 1–64 metrics.")
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(1 <= count <= 64)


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
            table.setRowCount(len(rows))
            for row, values in enumerate(rows):
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    item.setToolTip(str(value))
                    table.setItem(row, column, item)
            table.resizeRowsToContents()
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
        self.setMinimumHeight(120)
        self.setAccessibleName("Metric trend; exact daily values are listed below")

    def paintEvent(self, event):
        painter = QPainter(self)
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
        self.want_receiver = False
        self.dialogs = []
        self.setAccessibleName("Personal metrics and device transfer")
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
        self.summary = QLabel(
            "No measurements. Open Devices and transfer to register a source or import readings."
        )
        self.summary.setObjectName("readingSummaryValue")
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        overview.addWidget(self.summary)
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

        transfer = self.tab("Devices and transfer")
        devices = self.group(transfer, "Registered devices and sources")
        intro = QLabel(
            "Select a row to manage that source. Phone counting and Health Connect can have "
            "separate source IDs on the same phone. Approval does not indicate online status."
        )
        intro.setWordWrap(True)
        devices.addWidget(intro)
        self.device_search = QLineEdit()
        self.device_search.setPlaceholderText("Search by name, source ID or metric…")
        self.device_search.setAccessibleName("Search registered devices and sources")
        self.device_search.setClearButtonEnabled(True)
        devices.addWidget(self.device_search)
        self.device_count = QLabel()
        self.device_count.setTextFormat(Qt.TextFormat.PlainText)
        self.device_count.setWordWrap(True)
        devices.addWidget(self.device_count)
        self.devices = QTableWidget(0, 6)
        self.devices.setHorizontalHeaderLabels(
            ("Name", "Source ID", "Status", "Permitted metrics", "Travel", "Last metrics received")
        )
        self.devices.setAccessibleName("Registered devices and sources")
        self.devices.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.devices.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.devices.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.devices.verticalHeader().hide()
        self.devices.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.devices.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((150, 210, 90, 160, 110, 210)):
            self.devices.setColumnWidth(column, width)
        self.devices.setMinimumHeight(220)
        devices.addWidget(self.devices)
        self._selected_device_id = None
        self.device_status = QLabel()
        self.device_status.setTextFormat(Qt.TextFormat.PlainText)
        self.device_status.setWordWrap(True)
        devices.addWidget(self.device_status)
        self.receiver_state = QLabel("LAN receiver: Disabled")
        self.receiver_state.setWordWrap(True)
        self.receiver_state.setAccessibleName("LAN receiver status")
        self.receiver_state.setTextFormat(Qt.TextFormat.PlainText)
        devices.addWidget(self.receiver_state)
        self.button(devices, "Register source and permitted metrics", self.enroll)
        self.copy_device_button = self.button(
            devices, "Copy selected source ID", self.copy_device_id
        )
        self.permissions_button = self.button(
            devices, "Edit selected source permissions", self.permissions
        )
        self.mobile_button = self.button(
            devices, "Desktop access for companion…", self.mobile_permissions
        )
        self.travel_button = self.button(
            devices, "Review travel permissions", self.review_device_travel
        )
        self.revoke_button = self.button(devices, "Revoke selected source", self.revoke)
        self.delete_device_button = self.button(
            devices, "Delete selected device and history…", self.delete_device
        )
        cloud = self.group(transfer, "Encrypted cloud relay")
        cloud_note = QLabel(
            "Sync steps and separately approved travel across Wi-Fi or cellular. "
            "Deploy your private HTTPS relay first; no public PC port is needed. "
            "The relay stores encrypted batches for up to 30 days. Phone screen time stays local."
        )
        cloud_note.setWordWrap(True)
        cloud.addWidget(cloud_note)
        self.cloud_status = QLabel("Cloud relay: Not configured")
        self.cloud_status.setWordWrap(True)
        self.cloud_status.setTextFormat(Qt.TextFormat.PlainText)
        self.cloud_status.setAccessibleName("Encrypted cloud relay status")
        cloud.addWidget(self.cloud_status)
        self.cloud_auto = QCheckBox("Check automatically every minute")
        self.cloud_auto.setAccessibleName("Check cloud relay automatically every minute")
        self.cloud_auto.toggled.connect(self.save_cloud_auto)
        cloud.addWidget(self.cloud_auto)
        self.button(cloud, "Connect selected source…", self.connect_cloud)
        self.button(cloud, "Check relay now", self.poll_cloud)
        self.button(cloud, "Disconnect selected source…", self.disconnect_cloud)
        self.cloud_pairing = QPlainTextEdit()
        self.cloud_pairing.setReadOnly(True)
        self.cloud_pairing.setMaximumHeight(110)
        self.cloud_pairing.setAccessibleName("Private cloud relay pairing string")
        cloud.addWidget(self.cloud_pairing)
        network = self.group(transfer, "Local network pairing")
        self.host = QLineEdit("127.0.0.1")
        self.host.setAccessibleName("Local receiving interface IP address")
        self.network_interface = WheelSafeComboBox()
        self.network_interface.setSizeAdjustPolicy(
            WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.network_interface.setMinimumContentsLength(12)
        self.network_interface.setAccessibleName("PC network interface for Android transfer")
        self.network_interface.activated.connect(self.choose_network_interface)
        self.port = WheelSafeSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(8765)
        self.port.setAccessibleName("Metrics receiver port")
        network_hint = QLabel(
            "For Android, choose this PC's Wi-Fi or Ethernet address and connect both devices "
            "to the same network. 127.0.0.1 works only on this PC."
        )
        network_hint.setWordWrap(True)
        network.addWidget(network_hint)
        network_form = QFormLayout()
        network_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        network_form.addRow("PC network interface", self.network_interface)
        network_form.addRow("Receiving address", self.host)
        network_form.addRow("Port", self.port)
        network.addLayout(network_form)
        self.button(network, "Refresh network addresses", self.refresh_network_interfaces)
        self.button(network, "Start LAN receiver", self.start_receiver)
        self.button(network, "Stop LAN receiver", self.stop_receiver)
        self.receiver_startup = QCheckBox("Start receiver when Hub opens")
        self.receiver_startup.setAccessibleName("Start LAN receiver automatically when Hub opens")
        self.receiver_startup.toggled.connect(self.save_receiver_startup)
        network.addWidget(self.receiver_startup)
        explanation = QLabel(
            "Pair once: saved phone credentials survive restarts. Keep Hub running on the "
            "same network for automatic phone sync. Network pause and lock stop the receiver. "
            "Changing the PC address or port requires updating the phone connection."
        )
        explanation.setWordWrap(True)
        network.addWidget(explanation)
        self.pair_button = self.button(network, "Create five-minute pairing string", self.pair)
        self.pairing = QPlainTextEdit()
        self.pairing.setReadOnly(True)
        self.pairing.setAccessibleName("Private single-use device pairing string")
        self.pairing.setMaximumHeight(110)
        network.addWidget(self.pairing)
        snapshots = self.group(transfer, "Encrypted snapshot files")
        self.button(snapshots, "Import encrypted snapshot file", self.snapshot_import)
        self.button(snapshots, "Import snapshots from folder", self.folder_import)
        self.export_button = self.button(
            snapshots, "Export encrypted source snapshots", self.snapshot_export
        )

        custom = self.tab("Custom metrics and files")
        self.button(custom, "Define numeric metric or timed session", self.define)
        self.button(custom, "Import measurement JSON", lambda: self.raw_import(False))
        self.button(custom, "Import measurement CSV", lambda: self.raw_import(True))
        custom_hint = QLabel(
            "Custom senders use the same paired HTTPS API as Android. See the metrics guide."
        )
        custom_hint.setWordWrap(True)
        custom.addWidget(custom_hint)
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
        self.devices.itemSelectionChanged.connect(self.device_selected)
        self.device_search.textChanged.connect(lambda: self.refresh_devices())
        self.device_selected()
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
        if self.tabs.currentWidget() is self.travel:
            self.safe(self.travel.refresh)
        elif self.tabs.currentWidget() is self.combined_tab and self.combined.service:
            self.combined.refresh_choices()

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

    def button(self, layout, name, handler):
        button = QPushButton(name)
        button.setAccessibleName(name)
        button.clicked.connect(lambda: self.safe(handler))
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
        self.host.setText(controller.settings_repository.get("metrics.host", "127.0.0.1"))
        self.port.setValue(controller.settings_repository.get("metrics.port", 8765))
        self.want_receiver = controller.settings_repository.get("metrics.receiver_startup", False)
        with QSignalBlocker(self.receiver_startup):
            self.receiver_startup.setChecked(self.want_receiver)
        self.refresh_network_interfaces()
        with QSignalBlocker(self.cloud_auto):
            self.cloud_auto.setChecked(
                controller.settings_repository.get("cloud_relay.automatic", False)
            )
        self.timer.start()
        self.refresh()

    def safe(self, handler):
        if self.private or not self.controller or self.controller.is_closed:
            return
        try:
            handler()
            self.refresh()
        except ReceiverStartError as error:
            self.refresh_devices()
            self.receiver_state.setText(f"LAN receiver: {self.receiver.status}")
            self.status.setText(str(error))
        except RelayError as error:
            self.status.setText(str(error))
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
        self.pairing.clear()
        self.cloud_pairing.clear()
        self.cloud_status.clear()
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
            self.values.clear()
            self.device_status.clear()
            self.device_count.clear()
            self.receiver_state.clear()
            self.status.clear()
            self.trend.points = []
            self.trend.update()
            for combo in (self.metric_choice, self.source, self.device_search):
                with QSignalBlocker(combo):
                    combo.clear()
            with QSignalBlocker(self.devices):
                self.devices.setRowCount(0)
            self._selected_device_id = None
            self.device_selected()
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
        relay = self.controller.metrics_cloud_relay
        if relay:
            if relay.unavailable():
                relay.pause()
            elif self.controller.settings_repository.get("cloud_relay.automatic", False):
                relay.start()
            if not self.private:
                self.cloud_status.setText(relay.status)
                self.cloud_pairing.setPlainText(relay.pairing_text())
                with QSignalBlocker(self.cloud_auto):
                    self.cloud_auto.setChecked(
                        self.controller.settings_repository.get("cloud_relay.automatic", False)
                    )
        if self.receiver and self.receiver.blocked():
            if self.receiver.status == "Receiving":
                self.receiver.stop()
        elif self.want_receiver and self.receiver and self.receiver.status != "Receiving":
            self.safe(self.start_receiver)
        if not self.private:
            self.safe(self.refresh)
            if self.travel.isVisible():
                self.safe(self.travel.refresh)

    def populate(self, combo, items):
        selected = combo.currentData()
        with QSignalBlocker(combo):
            combo.clear()
            for label, value in items:
                combo.addItem(label, value)
            index = combo.findData(selected)
            combo.setCurrentIndex(index if index >= 0 else 0)

    def selected_device_id(self):
        rows = self.devices.selectionModel().selectedRows()
        return self.devices.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole) if rows else None

    def received_time(self, source):
        if source.last_received_at is None:
            return "Never"
        zone = ZoneInfo(self.controller.settings.default_timezone)
        return source.last_received_at.astimezone(zone).strftime("%Y-%m-%d %H:%M %Z")

    def refresh_devices(self, sources=None, definitions=None, *, select_source=None):
        if self.private or not self.controller or self.controller.is_closed:
            return
        repo = self.controller.metrics_repository
        sources = repo.sources() if sources is None else sources
        definitions = repo.definitions() if definitions is None else definitions
        names = {definition.metric_id: definition.name for definition in definitions}
        selected = select_source or self.selected_device_id()
        query = self.device_search.text().strip().casefold()
        rows = []
        for source in sorted(
            sources, key=lambda source: (source.name.casefold(), source.source_id)
        ):
            travel, _ = self.controller.location_repository.permission(source.source_id)
            metrics = ", ".join(names.get(metric, metric) for metric in source.metric_ids)
            values = (
                source.name,
                source.source_id,
                "Revoked"
                if source.revoked
                else "Shared history"
                if source.history_only
                else "Approved",
                metrics,
                "Blocked" if source.revoked else "Allowed" if travel else "Not allowed",
                self.received_time(source),
            )
            if query and query not in " ".join((*values, *source.metric_ids)).casefold():
                continue
            rows.append((source.source_id, values))
        with QSignalBlocker(self.devices):
            self.devices.setRowCount(len(rows))
            for row, (source_id, values) in enumerate(rows):
                for column, value in enumerate(values):
                    item = self.devices.item(row, column)
                    if item is None:
                        item = QTableWidgetItem()
                        self.devices.setItem(row, column, item)
                    item.setText(value)
                    item.setToolTip(value)
                    item.setData(Qt.ItemDataRole.UserRole, source_id)
            row = next((index for index, (sid, _) in enumerate(rows) if sid == selected), 0)
            if rows:
                self.devices.selectRow(row)
            self.devices.resizeRowsToContents()
        approved = sum(not source.revoked for source in sources)
        self.device_count.setText(
            f"{len(rows)} of {len(sources)} sources · {approved} approved · "
            f"{len(sources) - approved} revoked"
            if rows
            else "No matching sources. Clear the search to see all registered sources."
            if sources
            else "No registered sources. Register a source or import an encrypted snapshot to begin."
        )
        self.device_selected()

    def device_selected(self):
        identifier = self.selected_device_id()
        if identifier != self._selected_device_id:
            self.pairing.clear()
            self.cloud_pairing.clear()
            if self.controller and self.controller.metrics_cloud_relay:
                self.controller.metrics_cloud_relay.clear_pairing()
            self._selected_device_id = identifier
        source = (
            self.controller.metrics_repository.source(identifier)
            if identifier and self.controller and not self.private
            else None
        )
        active = source is not None and not source.revoked
        self.copy_device_button.setEnabled(source is not None)
        self.permissions_button.setEnabled(active)
        self.mobile_button.setEnabled(active)
        self.travel_button.setEnabled(source is not None)
        self.revoke_button.setEnabled(active)
        self.delete_device_button.setEnabled(source is not None)
        self.export_button.setEnabled(source is not None)
        self.pair_button.setEnabled(
            active
            and self.receiver is not None
            and self.receiver.status == "Receiving"
            and not self.receiver.blocked()
        )
        if source:
            mobile = getattr(self.controller, "mobile_workspace", None)
            grant = mobile.permissions(identifier) if mobile else {}
            mobile_status = (
                f"Read {'allowed' if grant.get('read') else 'off'} · "
                f"Capture {'allowed' if grant.get('capture') else 'off'}"
            )
            enabled, days = self.controller.location_repository.permission(identifier)
            travel = (
                "Blocked (source revoked)"
                if source.revoked
                else "Allowed"
                if enabled
                else "Not allowed"
            )
            self.device_status.setText(
                f"Selected: {source.name}\nSource ID: {identifier}\n"
                f"Permitted metric IDs: {', '.join(source.metric_ids)}\n"
                f"Travel: {travel} · Location retention: {days} days\n"
                f"Reporting timezone: {source.reporting_timezone or 'Not reported'}\n"
                f"Last metrics received: {self.received_time(source)}"
                f"\nCompanion desktop access: {mobile_status}"
            )
        else:
            self.device_status.clear()

    def copy_device_id(self):
        identifier = self.selected_device_id()
        if identifier:
            QApplication.clipboard().setText(identifier)

    def review_device_travel(self):
        identifier = self.selected_device_id()
        if identifier:
            self.travel.refresh()
            self.travel.source.setCurrentIndex(self.travel.source.findData(identifier))
            self.tabs.setCurrentWidget(self.travel)

    def refresh(self, *_):
        if self.private or not self.controller or self.controller.is_closed:
            return
        repo = self.controller.metrics_repository
        receiver_status = (
            "Paused or locked"
            if self.receiver and self.receiver.blocked()
            else self.receiver.status
            if self.receiver
            else "Unavailable"
        )
        self.receiver_state.setText(f"LAN receiver: {receiver_status}")
        definitions = repo.definitions()
        self.populate(self.metric_choice, [(d.name, d.metric_id) for d in definitions])
        sources = repo.sources()
        self.refresh_devices(sources, definitions)
        metric = self.metric_choice.currentData()
        self.populate(
            self.source,
            [("Primary source", None)]
            + [
                (f"{source.name} · ID {source.source_id[:12]}", source.source_id)
                for source in sources
                if metric in source.metric_ids
            ],
        )
        chosen = self.source.currentData() or repo.primary(metric)
        start, end = self.start.date().toPython(), self.end.date().toPython()
        if end < start:
            self.summary.setText("Choose an end date on or after the start date.")
            self.values.clear()
            self.trend.points = []
            self.trend.update()
            return
        summary = repo.summary(metric, start, end, chosen)
        self.summary.setText(
            f"{summary.value:g} {summary.unit} · {summary.count} records"
            if summary.value is not None
            else "No measurements for this metric, source and date range. Try another source or "
            "date range, or open Devices and transfer to register a source and import readings."
        )
        source_by_id = {source.source_id: source for source in sources}
        selected_source = source_by_id.get(summary.source_id)
        source_label = (
            f"{selected_source.name} · ID {selected_source.source_id[:12]}"
            if selected_source is not None
            else f"ID {summary.source_id[:12]}"
            if summary.source_id
            else "No source selected"
        )
        self.summary.setText(self.summary.text() + f"\nSource/device: {source_label}")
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
        self.trend.points = points
        self.trend.update()
        cards = self.controller.settings_repository.get("metrics.daily_cards", [])
        with QSignalBlocker(self.card):
            self.card.setChecked(metric in cards)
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
        if self.tabs.currentWidget() is self.combined_tab:
            self.combined.preview()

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

    def enroll(self):
        name = self.ask("Source display name")
        if not name:
            return
        identifier = self.ask("Source ID (use this same ID on your device)", uuid4().hex)
        if not identifier:
            return
        allowed = self.choose_metrics(("steps",))
        if allowed:
            self.controller.metrics_repository.enroll(
                MetricSource(
                    source_id=identifier,
                    name=name,
                    metric_ids=allowed,
                ),
                replace_deleted=True,
            )
            self.device_search.clear()
            self.refresh_devices(select_source=identifier)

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

    def choose_metrics(self, selected):
        if self.private:
            return None
        dialog = MetricPermissionsDialog(
            self.controller.metrics_repository.definitions(), selected, self
        )
        self.dialogs.append(dialog)
        try:
            return dialog.selected_metrics() if dialog.exec() else None
        finally:
            self.dialogs.remove(dialog)
            dialog.deleteLater()

    def mobile_permissions(self):
        source = self.selected_device_id()
        workspace = getattr(self.controller, "mobile_workspace", None)
        if not source or workspace is None or self.private or self.locked:
            return
        current = workspace.permissions(source)
        dialog = QDialog(self)
        dialog.setWindowTitle("Companion desktop access")
        dialog.resize(600, 400)
        layout = QVBoxLayout(dialog)
        explanation = QLabel(
            "Pair this source first, then approve access here. Read access includes tasks, "
            "calendar, alerts, news, message previews, source health, private reflections, app/site usage, metrics, saved places "
            "and travel coordinates. The phone keeps encrypted offline copies for up to seven "
            "days. Revocation stops future transfers; clear downloaded data on the phone to "
            "erase existing copies. Capture creates local tasks, progress and reflections. "
            "No provider accounts or credentials are shared. Internet relay is not used."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        read = QCheckBox("Allow reading desktop tracking and logging data")
        capture = QCheckBox("Allow sending new tasks, progress and reflections")
        read.setChecked(current["read"])
        capture.setChecked(current["capture"])
        layout.addWidget(read)
        layout.addWidget(capture)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self.dialogs.append(dialog)
        try:
            if (
                dialog.exec() == QDialog.DialogCode.Accepted
                and not self.private
                and not self.locked
            ):
                workspace.configure(source, read=read.isChecked(), capture=capture.isChecked())
                self.device_selected()
        finally:
            self.dialogs.remove(dialog)
            dialog.deleteLater()

    def permissions(self):
        source = self.controller.metrics_repository.source(self.selected_device_id())
        if source:
            allowed = self.choose_metrics(source.metric_ids)
            if allowed:
                self.controller.metrics_repository.update_permissions(source.source_id, allowed)

    def start_receiver(self):
        if self.receiver is None:
            raise ValueError("receiver unavailable")
        self.want_receiver = False
        self.pairing.clear()
        self.receiver.start(self.host.text().strip(), self.port.value())
        self.port.setValue(self.receiver.port)
        self.want_receiver = True
        self.controller.settings_repository.set("metrics.host", self.host.text().strip())
        self.controller.settings_repository.set("metrics.port", self.receiver.port)
        message = f"Receiving on {self.host.text()}:{self.receiver.port}. "
        if ipaddress.ip_address(self.receiver.host).is_loopback:
            message += "This address works only on this PC. For Android, choose a Wi-Fi or Ethernet address and start again."
        else:
            message += (
                "Previously paired phones can sync automatically. For a new phone, select "
                "its source and create a pairing string."
            )
        self.status.setText(message)

    def save_receiver_startup(self, enabled):
        if not self.controller or self.private:
            return
        self.controller.settings_repository.set("metrics.receiver_startup", enabled)
        if enabled:
            self.want_receiver = True
            if (
                self.receiver
                and not self.receiver.blocked()
                and self.receiver.status != "Receiving"
            ):
                self.safe(self.start_receiver)

    def refresh_network_interfaces(self):
        with QSignalBlocker(self.network_interface):
            self.network_interface.clear()
            self.network_interface.addItem("Choose Wi-Fi or Ethernet address…", None)
            for name, address in local_receiver_interfaces():
                self.network_interface.addItem(f"{name} — {address}", address)

    def choose_network_interface(self, index):
        address = self.network_interface.itemData(index)
        if address:
            self.host.setText(address)

    def stop_receiver(self):
        self.want_receiver = False
        self.controller.settings_repository.set("metrics.receiver_startup", False)
        with QSignalBlocker(self.receiver_startup):
            self.receiver_startup.setChecked(False)
        if self.receiver:
            self.receiver.stop()
        self.pairing.clear()
        self.status.setText("LAN receiver stopped")

    def pair(self):
        self.pairing.setPlainText(self.receiver.enrollment(self.selected_device_id()))
        if ipaddress.ip_address(self.receiver.host).is_loopback:
            self.status.setText(
                "This pairing string works only on this PC. For Android, choose a Wi-Fi or "
                "Ethernet address, start the receiver again, and create a new pairing string."
            )
        else:
            self.status.setText(
                "Paste this new pairing string into Android and pair within five minutes, "
                "then select Paired local network and Sync now. If connection is blocked, "
                "check Windows Firewall access for Hub on your private network."
            )

    def revoke(self):
        identifier = self.selected_device_id()
        if not identifier:
            return
        if self.receiver:
            self.receiver.revoke(identifier)
        else:
            self.controller.metrics_repository.revoke(identifier)
        self.pairing.clear()
        relay = self.controller.metrics_cloud_relay
        if relay:
            relay.clear_pairing()
            if not relay.unavailable():
                relay.submit("poll")

    def delete_device(self):
        identifier = self.selected_device_id()
        if not identifier or self.private:
            return
        repo = self.controller.metrics_repository
        source = repo.source(identifier)
        if source is None:
            return
        counts = repo.delete_source(identifier)
        if (
            self.confirm(
                "Delete device and local history",
                f"Delete {source.name} ({identifier}) from this PC?\n\n"
                f"This removes its registration and pairing, {counts['metrics']:,} metric records "
                f"and {counts['locations']:,} location samples, plus {counts.get('phone_usage', 0):,} "
                "phone app totals. This cannot be undone here.\n\n"
                "The phone, exported files and existing backups keep their copies. "
                "Old imports stay blocked. To use this source ID again, register it explicitly "
                "and pair it again.\n\nUse Revoke instead to keep its history.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        if self.private:
            return
        if self.receiver:
            self.receiver.delete_source(identifier)
        else:
            repo.delete_source(identifier, apply=True)
        self.pairing.clear()
        self.travel.stop_map()
        relay = self.controller.metrics_cloud_relay
        if relay:
            relay.clear_pairing()
            if not relay.unavailable():
                relay.submit("poll")
        self.travel.refresh()
        self.status.setText("Device and its metric and travel history deleted from this PC.")

    def save_cloud_auto(self, enabled):
        if not self.controller or self.private:
            return
        self.controller.settings_repository.set("cloud_relay.automatic", enabled)
        relay = self.controller.metrics_cloud_relay
        if enabled and relay and not relay.unavailable():
            relay.submit("poll")
        elif relay:
            relay.pause()

    def connect_cloud(self):
        relay = self.controller.metrics_cloud_relay
        source = self.selected_device_id()
        active = self.controller.metrics_repository.source(source) if source else None
        if not relay or not active or active.revoked:
            raise ValueError("select an active registered source")
        if (
            self.confirm(
                "Enable encrypted cloud delivery",
                "Send this source's encrypted steps and separately approved travel through your "
                "relay? Its operator can see IP addresses, timing and batch sizes. The phone keeps "
                "records until this PC confirms import. Keep the pairing string private; it "
                "contains the source's encryption key and upload credential.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        origin = self.ask("Public HTTPS relay URL")
        if not origin:
            return
        admin = self.ask("Relay admin token (used once; not saved)", secret=True)
        if not admin or self.private:
            return
        relay.submit("provision", source, origin.strip(), admin.strip())
        self.status.setText("Connecting relay. Its pairing string will appear below when ready.")

    def poll_cloud(self):
        if self.controller.metrics_cloud_relay:
            self.controller.metrics_cloud_relay.submit("poll")

    def disconnect_cloud(self):
        source = self.selected_device_id()
        relay = self.controller.metrics_cloud_relay
        if (
            source
            and relay
            and self.confirm(
                "Disconnect encrypted relay",
                "Delete this source's relay mailbox, queued ciphertext and pairing credentials? "
                "History already on the PC or phone is retained. Reconnect and pair again to resume.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            relay.submit("disconnect", source)

    def read_file(self, path, maximum=MAX_FILE):
        with Path(path).open("rb") as stream:
            data = stream.read(maximum + 1)
        if len(data) > maximum:
            raise ValueError("file too large")
        return data

    def confirm_snapshot(self, data, passphrase):
        snapshot = decrypt_snapshot(data, passphrase)
        repo = self.controller.metrics_repository
        if repo.source(snapshot.source.source_id) is None:
            text = (
                f"Approve {snapshot.source.name} ({snapshot.source.source_id})?\nMetrics: {', '.join(snapshot.source.metric_ids)}\nRecords: {sum(len(b.records) for b in snapshot.batches)}\nDefinitions: "
                + ", ".join(f"{d.name}: {d.unit}, {d.aggregation}" for d in snapshot.definitions)
            )
            if self.confirm("Approve snapshot source", text) != QMessageBox.StandardButton.Yes:
                return
            for definition in snapshot.definitions:
                repo.define(definition)
            repo.enroll(snapshot.source)
        self.show_import_result(import_snapshot(repo, snapshot))

    def show_import_result(self, result):
        self.status.setText(
            f"Import complete · Saved: {result['accepted']} · Unchanged: {result['unchanged']} · "
            f"Skipped previously deleted: {result['suppressed']}. Review in Overview."
        )

    def snapshot_import(self):
        path = self.choose_file("Import encrypted metrics", pattern="Metrics (*.phmetrics)")
        if path:
            passphrase = self.ask("Snapshot passphrase", secret=True)
            if passphrase:
                self.confirm_snapshot(self.read_file(path), passphrase)

    def folder_import(self):
        directory = self.choose_file("Metrics folder", directory=True)
        if not directory:
            return
        passphrase = self.ask("Snapshot passphrase", secret=True)
        if passphrase:
            paths = sorted(Path(directory).glob("*.phmetrics"))
            if len(paths) > 100:
                raise ValueError("import at most 100 files per folder operation")
            for path in paths:
                self.confirm_snapshot(self.read_file(path), passphrase)

    def snapshot_export(self):
        identifier = self.selected_device_id()
        if not identifier:
            return
        path = self.choose_file(
            "Export encrypted metrics", save=True, pattern="Metrics (*.phmetrics)"
        )
        if not path:
            return
        passphrase = self.ask("Export passphrase (at least 12 characters)", secret=True)
        if passphrase:
            for index, snapshot in enumerate(
                export_snapshots(self.controller.metrics_repository, identifier), 1
            ):
                target = Path(path).with_name(f"{Path(path).stem}-{index:04d}.phmetrics")
                with target.open("xb") as stream:
                    stream.write(encrypt_snapshot(snapshot, passphrase))
            self.status.setText("Encrypted snapshot parts exported.")

    def raw_import(self, csv_mode):
        source = self.selected_device_id()
        if not source:
            raise ValueError("register a source first")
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
