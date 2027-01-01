"""Create and review saved cross-device totals with their source contributions."""

from datetime import datetime
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from personal_hub.metrics.combined import (
    SCREEN_TIME,
    CombinedMetric,
    CombinedMetrics,
    display_value,
)
from personal_hub.ui.desktop.controls import WheelSafeComboBox, WheelSafeDateEdit
from personal_hub.ui.desktop.notes import HelpNote


class CombinedMetricsPanel:
    def __init__(self, page, layout):
        self.page = page
        self.service = None
        self.current_id = None
        self.loading = False
        self.saved = WheelSafeComboBox()
        self.saved.setAccessibleName("Saved combined metric")
        self.name = QLineEdit("Total screen time across all devices")
        self.name.setMaxLength(120)
        self.metric = WheelSafeComboBox()
        for combo in (self.saved, self.metric):
            combo.setSizeAdjustPolicy(
                WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(12)
        self.all_devices = QCheckBox("Include current and future devices")
        self.all_devices.setChecked(True)
        self.devices = QListWidget()
        self.devices.setAccessibleName("Devices and sources to combine")
        self.devices.setMinimumHeight(130)
        self.card = QCheckBox("Show in Daily overview")
        self.start = WheelSafeDateEdit(QDate.currentDate().addDays(-6))
        self.end = WheelSafeDateEdit(QDate.currentDate())
        form = QFormLayout()
        self.form = form
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for title, control in (
            ("Saved metric", self.saved),
            ("Name", self.name),
            ("Add together", self.metric),
            ("Devices", self.all_devices),
            ("Choose sources", self.devices),
            ("Daily card", self.card),
            ("From", self.start),
            ("Through", self.end),
        ):
            control.setAccessibleName(
                title if control is not self.devices else "Devices and sources to combine"
            )
            form.addRow(title, control)
        for editor in (self.start, self.end):
            editor.setCalendarPopup(True)
        layout.addLayout(form)
        actions = QVBoxLayout()
        for text, handler in (
            ("Save combined metric", self.save),
            ("Delete saved combined metric", self.remove),
            ("Refresh combined total", self.refresh_choices),
        ):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, handler=handler: page.safe(handler))
            actions.addWidget(button)
        layout.addLayout(actions)
        note = HelpNote(
            "Adds the sources you choose. Times on several devices can overlap.",
            (
                (
                    "Screen time",
                    "PC app time plus received phone app totals. Website time is left out because it overlaps app time.",
                ),
                ("Several devices", "Using two at once counts for both."),
                (
                    "Dates",
                    "Phone and numeric metrics keep their reporting dates and timezones. PCs use the Hub timezone.",
                ),
                ("Coverage", "Totals use the history available on this PC."),
                (
                    "Steps",
                    "Choose sources with separate histories so the same steps are not counted twice.",
                ),
            ),
        )
        layout.addWidget(note)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setAccessibleName("Combined metric total")
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 6)
        self.table.setAccessibleName("Combined metric contribution by device and source")
        self.table.setHorizontalHeaderLabels(
            (
                "Device/source",
                "Source identity",
                "Contribution",
                "Share of total",
                "Records",
                "Timezone",
            )
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(200)
        layout.addWidget(self.table)
        self.saved.currentIndexChanged.connect(self.load)
        self.metric.currentIndexChanged.connect(self.metric_changed)
        self.all_devices.toggled.connect(self.selection_changed)
        self.devices.itemChanged.connect(self.preview)
        for editor in (self.start, self.end):
            editor.dateChanged.connect(self.preview)

    def bind(self, hub):
        self.service = CombinedMetrics(hub)
        today = QDate(datetime.now(ZoneInfo(hub.settings.default_timezone)).date())
        with QSignalBlocker(self.start), QSignalBlocker(self.end):
            self.start.setDate(today.addDays(-6))
            self.end.setDate(today)
        self.reload_saved()
        self.load()

    def reload_saved(self):
        with QSignalBlocker(self.saved):
            self.saved.clear()
            self.saved.addItem("Create a combined metric…", None)
            for metric in self.service.saved():
                self.saved.addItem(metric.name, metric.combined_id)
            self.saved.setCurrentIndex(max(0, self.saved.findData(self.current_id)))

    def load(self, *_):
        if not self.service or self.page.private:
            return
        self.loading = True
        try:
            self.current_id = self.saved.currentData()
            saved = next(
                (m for m in self.service.saved() if m.combined_id == self.current_id), None
            )
            self.name.setText(saved.name if saved else "Total screen time across all devices")
            with QSignalBlocker(self.metric):
                self.metric.clear()
                for identifier, (name, unit) in self.service.definitions().items():
                    self.metric.addItem(f"{name} ({unit})", identifier)
                self.metric.setCurrentIndex(
                    max(0, self.metric.findData(saved.metric_id if saved else SCREEN_TIME))
                )
            self.all_devices.setChecked(saved is None or saved.devices is None)
            self.card.setChecked(saved.daily_card if saved else False)
            self.populate_devices(saved.devices if saved else None)
        finally:
            self.loading = False
        self.preview()

    def populate_devices(self, selected=None):
        names = self.service.devices(self.metric.currentData())
        for key in selected or ():
            names.setdefault(key, "Unavailable source")
        with QSignalBlocker(self.devices):
            self.devices.clear()
            for key, name in sorted(names.items()):
                item = QListWidgetItem(f"{name} · {key}")
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setToolTip(key)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked
                    if selected is None or key in selected
                    else Qt.CheckState.Unchecked
                )
                self.devices.addItem(item)
        self.devices.setEnabled(not self.all_devices.isChecked())
        self.form.setRowVisible(self.devices, not self.all_devices.isChecked())

    def metric_changed(self, *_):
        if self.service and not self.loading and not self.page.private:
            self.populate_devices()
            self.preview()

    def refresh_choices(self):
        if self.page.private:
            return
        selected = tuple(
            self.devices.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.devices.count())
            if self.devices.item(i).checkState() == Qt.CheckState.Checked
        )
        identifier = self.metric.currentData()
        with QSignalBlocker(self.metric):
            self.metric.clear()
            for key, (name, unit) in self.service.definitions().items():
                self.metric.addItem(f"{name} ({unit})", key)
            self.metric.setCurrentIndex(max(0, self.metric.findData(identifier)))
        self.populate_devices(None if self.all_devices.isChecked() else selected)
        self.preview()

    def selection_changed(self, *_):
        self.devices.setEnabled(not self.all_devices.isChecked())
        self.form.setRowVisible(self.devices, not self.all_devices.isChecked())
        self.preview()

    def configuration(self):
        values = dict(
            name=self.name.text(),
            metric_id=self.metric.currentData(),
            daily_card=self.card.isChecked(),
            devices=None
            if self.all_devices.isChecked()
            else tuple(
                self.devices.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.devices.count())
                if self.devices.item(i).checkState() == Qt.CheckState.Checked
            ),
        )
        if self.current_id:
            values["combined_id"] = self.current_id
        return CombinedMetric(**values)

    def preview(self, *_):
        if not self.service or self.page.private or self.loading:
            return
        self.table.setRowCount(0)
        try:
            metric = self.configuration()
            result = self.service.summary(
                metric, self.start.date().toPython(), self.end.date().toPython()
            )
        except ValueError:
            self.summary.setText(
                "Enter a name, select at least one source, and choose a range of up to 366 days."
            )
            return
        recorded = sum(c.value is not None for c in result.contributions)
        self.summary.setText(
            f"{metric.name}: {display_value(result.value, result.unit)}\n"
            f"{recorded} of {len(result.contributions)} device/source histories have data in this range."
        )
        self.table.setRowCount(len(result.contributions))
        for row, item in enumerate(result.contributions):
            share = (
                f"{item.value / result.value:.1%}"
                if item.value is not None
                and result.value is not None
                and result.value > 0
                and all(c.value is None or c.value >= 0 for c in result.contributions)
                else "—"
            )
            for column, value in enumerate(
                (
                    item.name,
                    item.device,
                    display_value(item.value, result.unit),
                    share,
                    item.count,
                    ", ".join(item.timezones) or "No data",
                )
            ):
                cell = QTableWidgetItem(str(value))
                cell.setToolTip(str(value))
                self.table.setItem(row, column, cell)

    def save(self):
        metric = self.configuration()
        self.service.save(metric)
        self.current_id = metric.combined_id
        self.reload_saved()
        self.page.status.setText("Combined metric saved on this PC.")
        self.preview()

    def remove(self):
        if self.current_id:
            self.service.remove(self.current_id)
            self.current_id = None
            self.reload_saved()
            self.load()
            self.page.status.setText("Combined metric removed. Recorded history is unchanged.")

    def clear_private(self):
        self.loading = True
        try:
            self.saved.clear()
            self.metric.clear()
            self.devices.clear()
            self.name.clear()
            self.summary.clear()
            self.table.setRowCount(0)
            self.current_id = None
        finally:
            self.loading = False

    def daily_cards(self, day):
        if self.page.private:
            return []
        lines = []
        for metric in self.service.saved():
            if metric.daily_card:
                try:
                    result = self.service.summary(metric, day, day)
                except ValueError:
                    continue
                detail = "; ".join(
                    f"{c.name} · {c.device}: {display_value(c.value, result.unit)}"
                    for c in result.contributions
                )
                lines.append((metric.name, display_value(result.value, result.unit), detail))
        return lines
