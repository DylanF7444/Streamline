"""Private local management of known PCs and received device sources."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)
from sqlalchemy.exc import SQLAlchemyError

from personal_hub.devices import (
    REMOVED_PREFIX,
    device_name,
    hidden_key,
    is_hidden,
    managed_peers,
    name_key,
    rename_device,
    set_hidden,
)
from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.notes import HelpNote


class DeviceManager(QGroupBox):
    def __init__(self, owner):
        super().__init__("Manage devices")
        self.owner, self.hub = owner, owner.hub
        self.sources = {}
        self.peers = set()
        self.dialog = None
        layout = QVBoxLayout(self)
        note = HelpNote(
            "Rename, hide or remove devices. These choices apply only on this PC.",
            (
                (
                    "Imports",
                    "Choose which device snapshots this PC reads and which source its summaries use.",
                ),
                ("Remove", "Deletes the history received from a device after you confirm."),
                (
                    "IDs",
                    "A phone history source and the device that publishes it may have different IDs.",
                ),
            ),
            glyph="devices",
        )
        layout.addWidget(note)
        form = QFormLayout()
        layout.addLayout(form)
        self.devices = WheelSafeComboBox()
        self.devices.setAccessibleName("Device to manage")
        self.devices.setMinimumContentsLength(18)
        self.devices.setSizeAdjustPolicy(
            WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        form.addRow("Device", self.devices)
        self.show_hidden = QCheckBox("Show hidden devices")
        self.show_hidden.toggled.connect(lambda _: self.safe(self.refresh))
        form.addRow("", self.show_hidden)
        self.name = QLineEdit()
        self.name.setMaxLength(120)
        self.name.setAccessibleName("Device name on this PC")
        form.addRow("Name", self.name)
        self.details = QLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        self.receive = QCheckBox("Import this device's shared-folder snapshot")
        layout.addWidget(self.receive)
        self.save_button = QPushButton("Save device settings")
        self.save_button.clicked.connect(lambda: self.safe(self.save))
        layout.addWidget(self.save_button)
        self.summary_metric = WheelSafeComboBox()
        self.summary_metric.setAccessibleName("Metric to summarize from this device")
        summary_form = QFormLayout()
        self.summary_label = QLabel("Summary metric")
        self.summary_label.setBuddy(self.summary_metric)
        summary_form.addRow(self.summary_label, self.summary_metric)
        layout.addLayout(summary_form)
        self.primary_button = QPushButton("Use device for this metric's summaries")
        self.primary_button.clicked.connect(lambda: self.safe(self.primary))
        layout.addWidget(self.primary_button)
        self.hide_button = QPushButton("Hide from this list")
        self.hide_button.clicked.connect(lambda: self.safe(self.toggle_hidden))
        layout.addWidget(self.hide_button)
        self.remove_button = QPushButton("Remove selected device…")
        self.remove_button.clicked.connect(lambda: self.safe(self.remove))
        layout.addWidget(self.remove_button)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setAccessibleName("Device management result")
        layout.addWidget(self.status)
        self.devices.currentIndexChanged.connect(self.selected)
        refresh = QPushButton("Refresh devices")
        refresh.clicked.connect(lambda: self.safe(self.refresh))
        layout.addWidget(refresh)
        layout.addStretch()
        self.refresh()

    def clear_private(self):
        if self.dialog:
            self.dialog.reject()
        with QSignalBlocker(self.devices):
            self.devices.clear()
        self.sources = {}
        self.peers = set()
        self.name.clear()
        self.details.clear()
        self.summary_metric.clear()
        self.receive.setChecked(False)
        with QSignalBlocker(self.show_hidden):
            self.show_hidden.setChecked(False)
        self.status.clear()
        self.setEnabled(False)

    def showEvent(self, event):
        super().showEvent(event)
        self.safe(self.refresh)

    def safe(self, handler):
        if self.owner.private() or self.hub.is_closed:
            return
        if self.owner.automation.thread and self.owner.automation.thread.is_alive():
            self.status.setText("Wait for the active folder sync to finish, then retry.")
            return
        try:
            handler()
        except (ValueError, RuntimeError, OSError, SQLAlchemyError):
            self.status.setText("Could not save device settings. Refresh devices and try again.")

    def refresh(self):
        if self.owner.private():
            self.clear_private()
            return
        self.setEnabled(True)
        current = self.devices.currentData()
        local = self.hub.sync_service.device_id()
        snapshots = self.hub.sync_status(inspect_folder=False).device_snapshots
        self.sources = {s.source_id: s for s in self.hub.metrics_repository.sources()}
        self.peers = {s.device_id for s in snapshots} | managed_peers(self.hub.settings_repository)
        identities = {
            local,
            *self.sources,
            *self.peers,
        }
        settings = self.hub.settings_repository
        hidden = {value for value in identities if value != local and is_hidden(settings, value)}
        self.show_hidden.setText(f"Show hidden devices ({len(hidden)})")
        self.show_hidden.setVisible(bool(hidden))
        if not self.show_hidden.isChecked():
            identities -= hidden
        with QSignalBlocker(self.devices):
            self.devices.clear()
            for identity in sorted(identities, key=lambda value: (value != local, value)):
                fallback = self.fallback(identity)
                name = device_name(settings, identity, fallback)
                suffix = " · hidden" if identity in hidden else ""
                self.devices.addItem(f"{name} · ID {identity[:12]}{suffix}", identity)
            self.devices.setCurrentIndex(max(0, self.devices.findData(current)))
        self.selected()

    def fallback(self, identity):
        if identity == self.hub.sync_service.device_id():
            return "This PC"
        source = self.sources.get(identity)
        return source.name if source else "Device"

    def selected(self):
        identity = self.devices.currentData()
        if not identity or self.owner.private():
            return
        source = self.sources.get(identity)
        local = identity == self.hub.sync_service.device_id()
        peer = identity in self.peers and not local
        self.name.setText(
            device_name(self.hub.settings_repository, identity, self.fallback(identity))
        )
        self.receive.setVisible(peer)
        self.receive.setChecked(
            self.hub.settings_repository.get(REMOVED_PREFIX + identity) is not True
        )
        state = "This PC" if local else "Shared-folder device"
        if source:
            state = "Received history source" if source.history_only else "Registered source"
            if source.revoked:
                state += " · revoked"
        self.details.setText(f"{state}\nID: {identity}")
        self.summary_metric.clear()
        if source:
            for definition in self.hub.metrics_repository.definitions():
                if definition.metric_id in source.metric_ids:
                    self.summary_metric.addItem(definition.name, definition.metric_id)
        self.primary_button.setEnabled(bool(source and not source.revoked))
        self.primary_button.setVisible(bool(source))
        self.summary_label.setVisible(bool(source))
        self.summary_metric.setVisible(bool(source))
        self.summary_metric.setEnabled(bool(source and not source.revoked))
        self.hide_button.setEnabled(not local)
        self.hide_button.setText(
            "Show in this list"
            if is_hidden(self.hub.settings_repository, identity)
            else "Hide from this list"
        )
        self.remove_button.setEnabled(not local)
        self.remove_button.setText("Remove source and history…" if source else "Remove device…")

    def save(self):
        identity = self.devices.currentData()
        if not identity:
            return
        rename_device(self.hub.settings_repository, identity, self.name.text())
        if identity in self.peers and identity != self.hub.sync_service.device_id():
            self.hub.settings_repository.set(
                REMOVED_PREFIX + identity, not self.receive.isChecked()
            )
        self.refresh()
        self.owner._refresh_connection_status()
        self.status.setText(
            "Device settings saved on this PC. Import changes apply to the next sync."
        )

    def toggle_hidden(self):
        identity = self.devices.currentData()
        if not identity or identity == self.hub.sync_service.device_id():
            return
        hidden = not is_hidden(self.hub.settings_repository, identity)
        set_hidden(self.hub.settings_repository, identity, hidden)
        self.refresh()
        self.status.setText(
            "Hidden from this list. Its history, imports and summaries are unchanged."
            if hidden
            else "Shown in this list again."
        )

    def primary(self):
        self.hub.metrics_repository.set_primary(
            self.summary_metric.currentData(), self.devices.currentData()
        )
        self.status.setText("Device selected for this metric's summaries on this PC.")

    def confirm(self, text):
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Remove device?")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(text)
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        self.dialog = dialog
        try:
            return dialog.exec() == QMessageBox.StandardButton.Yes
        finally:
            self.dialog = None
            dialog.deleteLater()

    def remove(self):
        identity = self.devices.currentData()
        if not identity or identity == self.hub.sync_service.device_id():
            return
        source = self.sources.get(identity)
        if source:
            counts = self.hub.metrics_repository.delete_source(identity)
            text = ", ".join(
                f"{value} hour(s) of unlocks and app switches"
                if key == "usage_events"
                else f"{value} {key.replace('_', ' ')}"
                for key, value in counts.items()
            )
            text = (
                f"Remove {self.devices.currentText()} and {text}? This revokes local receipt access "
                "and deletes this source's received measurements, locations, phone app totals, unlocks and app switches. "
                "Shared deletion propagates for enabled categories. Phone originals and backups remain."
            )
            if identity in self.peers:
                text += " Direct imports of this device's snapshot will also stop on this PC."
        else:
            text = (
                f"Remove {self.devices.currentText()} from snapshot imports on this PC? "
                "Existing history stays. Its shared file and other PCs are unchanged. Copies relayed "
                "by other devices can still arrive. Provider relay settings stay separate. "
                "Re-enable snapshot imports here to reconnect."
            )
        if (
            not self.confirm(text)
            or self.owner.private()
            or (self.owner.automation.thread and self.owner.automation.thread.is_alive())
        ):
            return
        if source:
            self.hub.metrics_receiver.delete_source(identity)
            self.hub.settings_repository.delete(name_key(identity))
            self.hub.settings_repository.delete(hidden_key(identity))
        if not source or identity in self.peers:
            self.hub.settings_repository.set(REMOVED_PREFIX + identity, True)
        self.refresh()
        self.owner.usage.refresh()
        self.status.setText(
            "Source and received history removed." if source else "Device snapshot imports stopped."
        )
