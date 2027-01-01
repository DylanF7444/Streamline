"""Explicit incarnation management, separate from local device import removal."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)
from sqlalchemy import select

from personal_hub.devices import device_name
from personal_hub.storage.database import HubSyncV2RegistrationRow
from personal_hub.sync.v2.contracts import WriterRegistration
from personal_hub.sync.v2.runtime import writer_identity
from personal_hub.ui.desktop.notes import HelpNote


class SyncMembershipDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner.window)
        self.owner, self.hub = owner, owner.hub
        self.setWindowTitle("Manage sync writer incarnations")
        self.resize(740, 320)
        layout = QVBoxLayout(self)
        note = HelpNote(
            "Retiring a writer stops it from publishing to this sync profile. Save a fresh recovery checkpoint first.",
            (
                (
                    "What it does",
                    "Stops future publication from the selected writer incarnation across this sync profile.",
                ),
                ("Accepted history", "Remains recoverable."),
                (
                    "Unsent changes",
                    "Stay private until you rejoin from a checkpoint under a new incarnation.",
                ),
                ("Does not", "Revoke folder access, or erase copies another device already holds."),
                ("Offline devices", "Are never retired automatically."),
            ),
            glyph="alert",
        )
        layout.addWidget(note)
        self.writers = QComboBox()
        self.writers.setAccessibleName("Writer incarnation to retire")
        layout.addWidget(self.writers)
        self.passphrase = QLineEdit()
        self.passphrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.passphrase.setPlaceholderText("Existing sync passphrase")
        self.passphrase.setAccessibleName("Writer management sync passphrase")
        self.passphrase.setVisible(self.hub.sync_service.passphrase_required())
        layout.addWidget(self.passphrase)
        self.checkpoint = QPushButton("Save or resume a fresh recovery checkpoint")
        self.checkpoint.clicked.connect(self.save_checkpoint)
        layout.addWidget(self.checkpoint)
        self.retire = QPushButton("Retire selected writer across this profile…")
        self.retire.clicked.connect(self.retire_selected)
        layout.addWidget(self.retire)
        self.rejoin = QPushButton("Rejoin this PC from a verified checkpoint…")
        self.rejoin.clicked.connect(self.open_rejoin)
        layout.addWidget(self.rejoin)
        self.collector = QPushButton("Resolve provider handover using this PC as collector…")
        self.collector.clicked.connect(self.resolve_collector)
        layout.addWidget(self.collector)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        identity = writer_identity(self.hub)
        with self.hub.database.session() as session:
            for row in session.scalars(select(HubSyncV2RegistrationRow).limit(65)):
                value = WriterRegistration.model_validate_json(row.manifest_json)
                if value.profile_id != identity.profile_id or (
                    value.device_id,
                    value.incarnation_id,
                ) == (identity.device_id, identity.incarnation_id):
                    continue
                name = device_name(self.hub.settings_repository, value.device_id, "Device")
                self.writers.addItem(
                    f"{name} · {value.device_id[:12]} · incarnation {value.incarnation_id[:12]}",
                    (value.device_id, value.incarnation_id),
                )
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.tick()

    def tick(self):
        if self.owner.private() or self.hub.is_closed:
            self.passphrase.clear()
            self.close()
            return
        busy = bool(self.owner.automation.thread and self.owner.automation.thread.is_alive())
        self.retire.setEnabled(not busy and self.writers.currentData() is not None)
        self.checkpoint.setEnabled(not busy)
        self.rejoin.setEnabled(not busy)
        self.collector.setEnabled(
            not busy and self.hub.settings_repository.get("sync.v2.relay.conflict", False) is True
        )
        self.status.setText(self.owner.automation.status)

    def save_checkpoint(self):
        self.owner.automation.request_recovery_checkpoint(self.passphrase.text())
        self.tick()

    def open_rejoin(self):
        from personal_hub.ui.desktop.sync_rejoin import SyncRejoinDialog

        SyncRejoinDialog(self.owner).exec()

    def resolve_collector(self):
        if self.owner.private():
            return
        answer = QMessageBox.question(
            self,
            "Choose this provider collector?",
            "Make this PC the provider collector, explicitly succeeding every competing handover already observed? Its existing provider permissions apply. Another offline promotion can still create a later conflict.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes and not self.owner.private():
            self.hub.set_provider_relay_role("collector")
            self.hub.sync_service.resolve_provider_relay_here()
            self.owner.automation.request_sync(self.passphrase.text())
            self.passphrase.clear()

    def retire_selected(self):
        value = self.writers.currentData()
        if not value or self.owner.private():
            return
        answer = QMessageBox.question(
            self,
            "Retire this writer?",
            "Retire this specific incarnation across the profile? It will need a new incarnation and checkpoint rejoin. Existing history remains; unsent local changes require explicit reconciliation.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes or self.owner.private():
            return
        secret = self.passphrase.text()
        self.passphrase.clear()
        self.owner.automation.request_retirement(*value, secret)
        self.tick()

    def done(self, result):
        self.passphrase.clear()
        super().done(result)
