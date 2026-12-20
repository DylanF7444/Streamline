"""Desktop peer setup and source-separated shared usage review."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from personal_hub.devices import device_name
from personal_hub.sync.automation import SyncAutomation
from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.database_access import try_database_access
from personal_hub.ui.desktop.device_labels import device_origin_label
from personal_hub.ui.desktop.screen_time_widgets import action, quiet_table


def label(text):
    view = QLabel(text)
    view.setWordWrap(True)
    view.setTextFormat(Qt.TextFormat.PlainText)
    return view


class DeviceSyncCoordinator:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.hub, self.window = coordinator.container.controller, coordinator.window
        self.automation = SyncAutomation(self.hub, coordinator.container.secret_vault)
        self.manual_sync_pending = False
        self.hub.sync_automation = self.automation
        self.panel = QGroupBox("Device sync")
        self.panel.setAccessibleName("Shared history and automatic sync")
        layout = QVBoxLayout(self.panel)
        layout.addWidget(
            label(
                "Both PCs can collect, edit and review data independently. Choose the same shared folder "
                "and protection on each PC above. Enable each history category on both PCs. "
                "Usage includes PC apps/websites and received daily phone app totals; metrics "
                "include phone steps. "
                "Collection settings, credentials and source permissions stay on their original PC. "
                "Turning sharing off leaves previously shared copies in place."
            )
        )
        self.connection_status = label("")
        self.connection_status.setAccessibleName("Cross-device connection health")
        layout.addWidget(self.connection_status)
        layout.addWidget(
            label(
                "Device snapshots from the last successful folder exchange. Times come from each "
                "device's clock and show when it created its snapshot. Records may be older. "
                "Sync now to update the list; it does not indicate whether a device is online."
            )
        )
        self.snapshot_table = QTableWidget(0, 3)
        self.snapshot_table.setAccessibleName("Latest snapshot by device")
        self.snapshot_table.setHorizontalHeaderLabels(["Device", "Last snapshot", "Snapshot age"])
        self.snapshot_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.snapshot_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.snapshot_table.verticalHeader().hide()
        self.snapshot_table.setMinimumHeight(150)
        self.snapshot_table.setMaximumHeight(240)
        layout.addWidget(self.snapshot_table)
        self.categories = {}
        for category, title in (
            ("usage", "Share PC and phone usage"),
            ("metrics", "Share received metrics"),
            ("travel", "Share precise travel history"),
            ("places", "Share saved Places and visits"),
            ("playback", "Share listening history"),
        ):
            box = QCheckBox(title)
            box.setChecked(
                self.hub.settings_repository.get("sync.history." + category, False) is True
            )
            box.toggled.connect(
                lambda enabled, category=category: self.hub.history_sync.configure(
                    category, enabled
                )
            )
            layout.addWidget(box)
            self.categories[category] = box
        self.automatic = QCheckBox("Automatic folder sync on this PC")
        self.automatic.setChecked(self.hub.settings_repository.get("sync.automatic", False) is True)
        layout.addWidget(self.automatic)
        self.interval = WheelSafeComboBox()
        self.interval.setAccessibleName("Automatic desktop sync interval")
        for minutes in (1, 5, 15, 30, 60):
            self.interval.addItem(f"Every {minutes} minute(s)", minutes)
        self.interval.setCurrentIndex(
            max(
                0,
                self.interval.findData(
                    self.hub.settings_repository.get("sync.automatic_interval", 5)
                ),
            )
        )
        layout.addWidget(self.interval)
        layout.addWidget(
            label(
                "To enable, enter the existing sync passphrase above, then Save automatic sync. "
                "Hub protects it in this PC's Windows vault. Automatic sync pauses on lock, privacy "
                "masking and network pause, and retries at the chosen interval while Hub runs in the tray."
            )
        )
        save = QPushButton("Save automatic sync")
        save.clicked.connect(self.save)
        layout.addWidget(save)
        self.status = label("")
        self.status.setAccessibleName("Automatic desktop sync status")
        layout.addWidget(self.status)
        layout.addWidget(
            label(
                "Phone history arrives through this shared folder. In the companion, choose the same "
                "folder and enable its step, app-usage and travel sharing choices. No registration "
                "or separate phone receipt permission is required."
            )
        )
        target = self.window.page_widgets["Settings"].widget()
        from personal_hub.ui.desktop.device_manager import DeviceManager

        self.devices = DeviceManager(self)
        target.layout().addWidget(self.devices)
        target.layout().addWidget(self.panel)
        self.usage = SharedUsagePanel(self.hub, self.window.screen_time_page)
        self.window.screen_time_page.shared_usage = self.usage
        self.window.screen_time_page.workspace.devices_layout.addWidget(self.usage)
        self.window.logging_workspace.privacy_changed.connect(self.privacy_changed)
        self.timer = QTimer(self.window)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.tick()

    def save(self):
        if not self.window.logging_workspace.flush():
            return
        passphrase = self.window.sync_passphrase_input.text()
        self.window.clear_sync_passphrase()
        try:
            self.automation.request_configure(
                self.automatic.isChecked(), self.interval.currentData(), passphrase
            )
        except (ValueError, RuntimeError):
            self.automation.status = "Wait for the active sync, then retry setup."
        self.status.setText(self.automation.status)

    def private(self):
        return (
            self.window.logging_workspace.masked
            or self.hub.metrics_locked
            or self.hub.settings.privacy_masking
        )

    def _format_time(self, value):
        if value is None:
            return ""
        zone = ZoneInfo(self.hub.settings.default_timezone)
        return value.astimezone(zone).strftime("%Y-%m-%d %H:%M %Z")

    def _refresh_connection_status(self):
        if self.private():
            self.connection_status.setText("Cross-device connection status is hidden.")
            self.snapshot_table.setRowCount(0)
            return
        status = self.hub.sync_status(inspect_folder=False)
        self._refresh_snapshot_table(status)
        if status.state == "error":
            shared = (
                f"Cross-device sync needs attention: {status.last_error}"
                if status.last_error
                else "Cross-device sync needs attention: the configured folder is unavailable. "
                "Check the folder path, then sync again."
            )
        elif not status.enabled:
            shared = (
                "Shared-folder sync is disabled."
                if status.endpoint
                else "Shared-folder sync is not configured."
            )
        elif status.last_sync_at is not None:
            shared = (
                f"Shared-folder sync last succeeded {self._format_time(status.last_sync_at)} · "
                f"{status.remote_device_count} other device(s) · {status.record_count} records."
            )
        else:
            shared = "Shared-folder sync is configured, but no successful exchange is recorded yet."
        lines = [shared]
        if status.relay_role in {"collector", "consumer"}:
            action = "published" if status.relay_role == "collector" else "received"
            relay_device = (
                "This PC"
                if status.relay_role == "collector"
                else device_origin_label(
                    status.relay_device_id,
                    self.hub.sync_service.device_id(),
                )
            )
            if status.relay_last_sync_at is not None:
                lines.append(
                    f"Provider snapshots from {relay_device} last {action} "
                    f"{self._format_time(status.relay_last_sync_at)} · "
                    f"{status.relay_item_count} item(s)."
                )
            else:
                lines.append(
                    f"Provider snapshots: waiting for the first successful transfer to be {action}."
                )
        if self.hub.network_refresh_paused:
            lines.append("Transfers are currently paused by network settings.")
        self.connection_status.setText("\n".join(lines))

    def _refresh_snapshot_table(self, status, *, now=None):
        now = now or datetime.now(UTC)
        snapshots = {item.device_id: item.generated_at for item in status.device_snapshots}
        snapshots.setdefault(status.device_id, None)
        devices = sorted(snapshots, key=lambda device: (device != status.device_id, device))
        self.snapshot_table.setUpdatesEnabled(False)
        try:
            metrics = self.snapshot_table.fontMetrics()
            self.snapshot_table.horizontalHeader().setMinimumSectionSize(
                max(
                    metrics.horizontalAdvance("ID 888888888888"),
                    metrics.horizontalAdvance("Snapshot age"),
                )
                + 16
            )
            self.snapshot_table.verticalHeader().setDefaultSectionSize(
                metrics.lineSpacing() * 2 + 12
            )
            self.snapshot_table.setRowCount(len(devices))
            for row, device in enumerate(devices):
                stamp = snapshots[device]
                if stamp is None:
                    age = "Not available"
                else:
                    seconds = (now - stamp).total_seconds()
                    minutes = int(seconds // 60)
                    if seconds < 0:
                        age = "Device clock\nahead"
                    elif minutes < 1:
                        age = "Under 1 min ago"
                    elif minutes < 60:
                        age = f"{minutes} min ago"
                    elif minutes < 1_440:
                        age = f"{minutes // 60}h {minutes % 60}m ago"
                    else:
                        age = f"{minutes // 1_440}d {minutes % 1_440 // 60}h ago"
                name = "This PC" if device == status.device_id else "Device"
                name = device_name(self.hub.settings_repository, device, name)
                values = (
                    f"{name}\nID {device[:12]}",
                    self._format_time(stamp).replace(" ", "\n", 1)
                    if stamp
                    else "No snapshot recorded\nSync now",
                    age,
                )
                for column, text in enumerate(values):
                    item = self.snapshot_table.item(row, column)
                    if item is None:
                        item = QTableWidgetItem(text)
                        item.setToolTip(text.replace("\n", " · "))
                        self.snapshot_table.setItem(row, column, item)
                    elif item.text() != text:
                        item.setText(text)
                        item.setToolTip(text.replace("\n", " · "))
        finally:
            self.snapshot_table.setUpdatesEnabled(True)

    def privacy_changed(self, *_):
        if self.private() or (_ and _[0] is True):
            self.devices.clear_private()
            self.usage.clear_private()
            self.snapshot_table.setRowCount(0)
            self.connection_status.setText("Cross-device connection status is hidden.")

    def tick(self):
        if self.hub.is_closed:
            return
        self.privacy_changed()
        self.panel.setEnabled(not self.private())
        with try_database_access(self.hub) as ready:
            if ready:
                self._tick()

    def _tick(self):
        if not self.private() and not self.devices.isEnabled():
            self.devices.refresh()
        self._refresh_connection_status()
        if self.automation.completed and not self.private() and not self.hub.network_refresh_paused:
            self.automation.completed = False
            if not self.private():
                self.coordinator.render_all()
                self.devices.refresh()
                self.usage.refresh()
                if self.manual_sync_pending:
                    self.manual_sync_pending = False
                    self.coordinator._sync_completed(self.automation.manual_result)
        self.automation.tick()
        self.status.setText(self.automation.status)

    def close(self):
        self.timer.stop()
        self.automation.close()


class SharedUsagePanel(QGroupBox):
    def __init__(self, hub, review_page):
        super().__init__("Usage by device")
        self.hub = hub
        layout = QVBoxLayout(self)
        layout.addWidget(
            label(
                "Review each PC and the phone separately. App and website time overlap. "
                "Simultaneous use on multiple devices is device usage, not elapsed time worked. "
                "Phone days retain their recorded timezone. Metrics and Travel use their existing pages."
            )
        )
        form = QFormLayout()
        self.start = review_page.start_date
        self.end = review_page.end_date
        self.device = WheelSafeComboBox()
        self.device.setSizeAdjustPolicy(
            WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device.setMinimumContentsLength(14)
        self.device.addItem("All devices", None)
        for title, control in (("Device", self.device),):
            control.setAccessibleName("Shared usage " + title)
            form.addRow(title, control)
        layout.addLayout(form)
        refresh = action("Refresh usage by device", self.refresh)
        layout.addWidget(refresh, 0, Qt.AlignmentFlag.AlignLeft)
        self.table = quiet_table(
            "Usage by original device", ["Device", "Kind", "App or website", "Minutes"]
        )
        self.table.setMinimumHeight(180)
        layout.addWidget(self.table)
        self.status = label("Choose dates and Refresh to review collected history by device.")
        layout.addWidget(self.status)
        remove = action("Preview phone usage deletion", self.delete_phone)
        review_page.workspace.data_layout.addWidget(remove, 0, Qt.AlignmentFlag.AlignLeft)
        self.device.currentIndexChanged.connect(self.refresh)

    def private(self):
        return self.hub.metrics_locked or self.hub.settings.privacy_masking

    def clear_private(self):
        self.table.setRowCount(0)
        with QSignalBlocker(self.device):
            self.device.clear()
            self.device.addItem("All devices", None)
        self.status.setText("Usage is hidden.")

    def refresh(self):
        if self.private():
            self.clear_private()
            return
        start, end = self.start.date().toPython(), self.end.date().toPython()
        if end < start or (end - start).days > 365:
            self.status.setText("Choose a range of up to 366 days.")
            return
        values = self.hub.history_sync.usage_summary(start, end, self.hub.settings.default_timezone)
        selected = self.device.currentData()
        names = {
            s.source_id: f"{device_name(self.hub.settings_repository, s.source_id, s.name)} · ID {s.source_id[:12]}"
            for s in self.hub.metrics_repository.sources()
        }
        local = self.hub.sync_service.device_id()
        for source, _, _ in values:
            names.setdefault(
                source,
                device_name(
                    self.hub.settings_repository,
                    source,
                    "This PC" if source == local else "Other device/source",
                )
                + f" · ID {source[:12]}",
            )
        with QSignalBlocker(self.device):
            self.device.clear()
            self.device.addItem("All devices", None)
            for source in sorted({key[0] for key in values}):
                self.device.addItem(names[source], source)
            self.device.setCurrentIndex(max(0, self.device.findData(selected)))
        rows = sorted(
            (key, value) for key, value in values.items() if not selected or key[0] == selected
        )
        self.table.setRowCount(len(rows))
        kinds = {"app_usage": "PC apps", "site_usage": "PC websites", "phone_usage": "Phone apps"}
        for index, ((source, kind, app), seconds) in enumerate(rows):
            for column, text in enumerate((names[source], kinds[kind], app, f"{seconds / 60:.2f}")):
                self.table.setItem(index, column, QTableWidgetItem(text))
        self.status.setText(
            f"{len(rows)} device/app groups. App/site and cross-device durations can overlap."
        )

    def delete_phone(self):
        if self.private():
            return
        start, end, source = (
            self.start.date().toPython(),
            self.end.date().toPython(),
            self.device.currentData(),
        )
        count = self.hub.phone_usage_repository.delete(start, end, source_id=source)
        if (
            count
            and QMessageBox.question(
                self,
                "Delete phone screen time?",
                f"Delete {count} received daily app totals from {start} through {end}, for {self.device.currentText()}? Shared deletion propagates when usage sync is enabled. Phone originals and backups remain.",
            )
            == QMessageBox.StandardButton.Yes
            and not self.private()
        ):
            self.hub.phone_usage_repository.delete(start, end, source_id=source, apply=True)
            self.refresh()
