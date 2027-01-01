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
from personal_hub.ui.desktop.icons import hub_icon
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.screen_time_widgets import action, quiet_table, short_duration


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
            HelpNote(
                "Each PC records on its own. A shared folder combines their history.",
                (
                    (
                        "Set up",
                        "Choose the same shared folder and protection on each PC above, then turn on each history category on both PCs.",
                    ),
                    (
                        "Usage",
                        "PC apps and websites, received daily phone app totals, and exact phone unlock and app-switch times from phones and PCs.",
                    ),
                    ("Metrics", "Include phone steps."),
                    (
                        "Stays on each PC",
                        "Collection settings, credentials and source permissions.",
                    ),
                    ("Turning sharing off", "Copies already shared stay in place."),
                ),
                glyph="devices",
            )
        )
        self.connection_status = label("")
        self.connection_status.setAccessibleName("Cross-device connection health")
        layout.addWidget(self.connection_status)
        self.incremental_status = label("")
        self.incremental_status.setAccessibleName(
            "Incremental publication and application progress"
        )
        layout.addWidget(self.incremental_status)
        self.phone_upload_status = label("")
        self.phone_upload_status.setAccessibleName("Daily phone upload status")
        layout.addWidget(self.phone_upload_status)
        self.upgrade = QPushButton("Upgrade this PC to incremental sync")
        self.upgrade.clicked.connect(self.upgrade_sync)
        layout.addWidget(self.upgrade)
        layout.addWidget(
            HelpNote(
                "Upgrading first saves a verified backup on this PC.",
                (
                    ("Existing files", "Available legacy files are reconciled once."),
                    (
                        "Older PCs",
                        "Version 2 uses separate files. Older PCs must upgrade and reconcile their edits before rejoining.",
                    ),
                    (
                        "Phone",
                        "The companion supports approved shared history. Unsupported phone collections remain unapplied.",
                    ),
                ),
            )
        )
        self.conflicts = QPushButton("Review sync conflicts")
        self.conflicts.clicked.connect(self.review_conflicts)
        layout.addWidget(self.conflicts)
        self.restore_history = QPushButton("Review and restore retained shared history")
        self.restore_history.clicked.connect(self.review_restoration)
        layout.addWidget(self.restore_history)
        self.membership = QPushButton("Manage sync writer incarnations")
        self.membership.clicked.connect(self.manage_writers)
        layout.addWidget(self.membership)
        self.checkpoint = QPushButton("Save or resume a recovery checkpoint")
        self.checkpoint.clicked.connect(self.save_checkpoint)
        layout.addWidget(self.checkpoint)
        self.storage_limit = WheelSafeComboBox()
        self.storage_limit.setAccessibleName("Private desktop sync storage limit")
        for mib in (4096, 8192, 16384, 32768, 65536):
            self.storage_limit.addItem(
                f"{mib // 1024} GiB private sync storage warning/stop limit", mib
            )
        self.storage_limit.setCurrentIndex(
            max(
                0,
                self.storage_limit.findData(
                    self.hub.settings_repository.get("sync.v2.storage_limit_mib", 16384)
                ),
            )
        )
        self.storage_limit.currentIndexChanged.connect(
            lambda: self.hub.settings_repository.set(
                "sync.v2.storage_limit_mib", self.storage_limit.currentData()
            )
        )
        layout.addWidget(self.storage_limit)
        layout.addWidget(
            HelpNote(
                "Hub warns at 75% of this limit and stops sync when it is reached. It never deletes history to make room.",
                (
                    (
                        "What counts",
                        "The database, journal, private staging and recovery candidates, and known recovery copies written by this PC.",
                    ),
                    ("Low disk space", "Sync also stops when less than 256 MiB is free."),
                    ("Pending changes", "Kept until sync can continue."),
                    ("Applies to", "This device only."),
                ),
                glyph="storage",
            )
        )
        layout.addWidget(
            HelpNote(
                "Recovery copies hold verified changes that were already published or applied.",
                (
                    ("Pending edits", "Stay queued on this PC."),
                    ("Earlier versions", "Encrypted versions remain available for recovery."),
                    ("Deleted history", "Shared deletion keeps it from reappearing."),
                    ("Cleanup", "Automatic destructive cleanup is off in this release."),
                ),
            )
        )
        layout.addWidget(
            HelpNote(
                "The last snapshot received from each device. Sync now updates this list.",
                (
                    (
                        "Times",
                        "Come from each device's clock and show when it created its snapshot. Records may be older.",
                    ),
                    ("Online status", "This list does not show whether a device is online."),
                ),
                glyph="time",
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
            HelpNote(
                "Automatic sync works while Hub is open or in the tray.",
                (
                    (
                        "Turn on",
                        "Enter the existing sync passphrase above, then choose Save automatic sync.",
                    ),
                    ("Passphrase", "Protected in this PC's Windows vault."),
                    ("Pauses", "On lock, privacy masking and network pause."),
                    ("Retries", "At the interval you choose."),
                ),
                glyph="sync",
            )
        )
        save = QPushButton("Save automatic sync")
        save.clicked.connect(self.save)
        layout.addWidget(save)
        self.status = label("")
        self.status.setAccessibleName("Automatic desktop sync status")
        layout.addWidget(self.status)
        layout.addWidget(
            HelpNote(
                "Phone history arrives through this same folder.",
                (
                    (
                        "On your phone",
                        "In the companion, choose the same folder and turn on its step, app-usage and travel sharing choices.",
                    ),
                    ("Not needed", "Device registration or a separate phone receipt permission."),
                ),
                glyph="phone",
            )
        )
        from personal_hub.ui.desktop.device_manager import DeviceManager

        self.devices = DeviceManager(self)
        self.window.add_settings_panel("devices", self.devices)
        self.window.add_settings_panel("sync", self.panel)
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

    def upgrade_sync(self):
        if not self.window.logging_workspace.flush():
            return
        passphrase = self.window.sync_passphrase_input.text()
        self.window.clear_sync_passphrase()
        try:
            self.automation.request_upgrade(passphrase)
        except (ValueError, RuntimeError):
            self.automation.status = "Wait for sync to finish, then retry the upgrade."
        self.status.setText(self.automation.status)

    def review_conflicts(self):
        if self.private():
            return
        from personal_hub.ui.desktop.sync_conflicts import SyncConflictDialog

        SyncConflictDialog(self.hub, self.window, allowed=lambda: not self.private()).exec()

    def review_restoration(self):
        if self.private():
            return
        from personal_hub.ui.desktop.sync_restore import SyncRestoreDialog

        SyncRestoreDialog(self.hub, self.window, allowed=lambda: not self.private()).exec()

    def manage_writers(self):
        if self.private():
            return
        from personal_hub.ui.desktop.sync_membership import SyncMembershipDialog

        SyncMembershipDialog(self).exec()

    def save_checkpoint(self):
        passphrase = self.window.sync_passphrase_input.text()
        self.window.clear_sync_passphrase()
        try:
            self.automation.request_recovery_checkpoint(passphrase)
        except (ValueError, RuntimeError):
            self.automation.status = "Wait for the current sync, then retry recovery copying."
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

    def _phone_upload_text(self, progress):
        upload = progress.get("phone_uploads") if isinstance(progress, dict) else None
        if not isinstance(upload, dict):
            return ""
        try:
            updated = self._format_time(datetime.fromtimestamp(upload["updated_at"], UTC))
            text = f"Phone upload: newest daily file is {upload['day']}, last changed {updated}."
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            return ""
        if upload.get("missing_earlier"):
            return text + (
                " An earlier daily file is missing. Run the phone's upload again; "
                "later days wait until it arrives."
            )
        if upload.get("incomplete"):
            return text + " Part of a file is unfinished or damaged. Run the phone's upload again."
        return text + " Everything uploaded so far was received."

    def _refresh_connection_status(self):
        active = self.hub.settings_repository.get("sync.v2.enabled", False) is True
        self.snapshot_table.setVisible(not active)
        self.upgrade.setEnabled(not active and not self.private())
        self.conflicts.setEnabled(active and not self.private())
        self.restore_history.setEnabled(active and not self.private())
        self.membership.setEnabled(active and not self.private())
        self.checkpoint.setEnabled(active and not self.private())
        progress = self.hub.settings_repository.get("sync.v2.progress", {})
        self.incremental_status.setText(
            "Sync progress is hidden."
            if self.private()
            else (
                f"Incremental sync: {progress.get('published_batches', 0)} batches published; "
                f"{progress.get('applied_operations', 0)} operations applied in the last slice; "
                f"{progress.get('confirmed_peer_sequences', 0)} operation applications confirmed by peers; "
                f"{progress.get('conflicts', 0)} conflicts to review. "
                + str(progress.get("message", "Preparing the first slice."))
                + f" Queued: {progress.get('queued_operations', 0)} operations, {progress.get('queued_publications', 0)} publications, {progress.get('native_changes', 0)} native changes."
                + f" Prepared batches/commits: {progress.get('prepared_outbound_bytes', 0) / 1048576:.1f} MiB."
                + (
                    " Initial baseline: "
                    + ", ".join(progress.get("bootstrap_collections", []))
                    + "."
                    if progress.get("bootstrap_collections")
                    else ""
                )
                + f" Known sync storage {progress.get('storage_used_mib', 0)} / {progress.get('storage_limit_mib', 16384)} MiB."
                + (
                    " Storage is near its limit; review private recovery copies or increase capacity."
                    if progress.get("storage_warning")
                    else ""
                )
                if active and isinstance(progress, dict)
                else "Legacy snapshot sync is active."
            )
        )
        upload = "" if self.private() or not active else self._phone_upload_text(progress)
        self.phone_upload_status.setText(upload)
        self.phone_upload_status.setVisible(bool(upload))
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
        if self.hub.settings_repository.get("sync.v2.relay.conflict", False) is True:
            lines.append(
                "Provider collector handover is in conflict. The last validated snapshot is retained; choose a collector in Manage sync writer incarnations."
            )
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
            # Rebuild once after unmasking, even while Settings is not shown.
            self._status_rendered = False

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
        # Status, progress and the snapshot table are only on the Settings page;
        # opening it brings them up to date within one tick.
        if self.panel.isVisible() or not getattr(self, "_status_rendered", False):
            self._refresh_connection_status()
            self._status_rendered = not self.private()
        if self.automation.completed and not self.private() and not self.hub.network_refresh_paused:
            self.automation.completed = False
            # Rebuilding every surface takes the UI thread for over a second;
            # do it only when a slice brought in peer data or the user asked.
            render = self.manual_sync_pending or getattr(self.automation, "render_needed", True)
            if render and not self.private():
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
        self.hub, self.review_page = hub, review_page
        layout = QVBoxLayout(self)
        layout.addWidget(
            HelpNote(
                "Time on each device. App, website and device times can overlap.",
                (
                    (
                        "Several devices",
                        "Using two at once counts for both. The sum is device usage, not elapsed time worked.",
                    ),
                    ("Phone days", "Keep the timezone they were recorded in."),
                    ("Other history", "Steps and routes are in Metrics and Travel history."),
                ),
                glyph="devices",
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
            "Usage by original device", ["App or website", "Kind", "Device", "Time"]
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
            ((key, value) for key, value in values.items() if not selected or key[0] == selected),
            key=lambda row: (row[0][0] != local, row[0][0], -row[1], row[0]),
        )
        self.table.setRowCount(len(rows))
        kinds = {"app_usage": "PC app", "site_usage": "PC website", "phone_usage": "Phone app"}
        text = self.palette().color(self.foregroundRole()).name()
        glyphs = {
            kind: hub_icon("phone" if kind == "phone_usage" else "pc", text) for kind in kinds
        }
        for index, ((source, kind, app), seconds) in enumerate(rows):
            name, icon = self.review_page.identify(kind, app, source)
            for column, (value, detail, picture) in enumerate(
                (
                    (name, app, icon),
                    (kinds[kind], kinds[kind], None),
                    (names[source].rpartition(" · ID ")[0], names[source], glyphs[kind]),
                    (short_duration(round(seconds)), f"{seconds / 60:.2f} minutes", None),
                )
            ):
                item = QTableWidgetItem(value)
                item.setToolTip(detail)
                if picture is not None:
                    item.setIcon(picture)
                self.table.setItem(index, column, item)
        self.status.setText(
            f"{len(rows)} app{'' if len(rows) == 1 else 's'} and websites"
            if rows
            else "No usage recorded for these dates."
        )

    def delete_phone(self):
        if self.private():
            return
        start, end, source = (
            self.start.date().toPython(),
            self.end.date().toPython(),
            self.device.currentData(),
        )
        zone, events = self.hub.settings.default_timezone, self.hub.usage_event_repository
        count = self.hub.phone_usage_repository.delete(start, end, source_id=source)
        hours = events.delete_range(
            start, end, zone, platform="android", device_id=source, preview=True
        )
        if (
            (count or hours)
            and QMessageBox.question(
                self,
                "Delete phone screen time?",
                f"Delete {count} received daily app totals and {hours} hour(s) of unlocks and app switches from {start} through {end}, for {self.device.currentText()}? Shared deletion propagates when usage sync is enabled. Phone originals and backups remain.",
            )
            == QMessageBox.StandardButton.Yes
            and not self.private()
        ):
            self.hub.phone_usage_repository.delete(start, end, source_id=source, apply=True)
            events.delete_range(start, end, zone, platform="android", device_id=source)
            self.refresh()
