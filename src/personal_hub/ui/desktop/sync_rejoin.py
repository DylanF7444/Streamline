"""Private recovery review; folder I/O and native comparisons use the sync worker."""

import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from personal_hub.sync.v2.runtime import selected_collections
from personal_hub.ui.desktop.notes import HelpNote


class SyncRejoinDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner.window)
        self.owner, self.hub, self.worker = owner, owner.hub, owner.automation
        self.seen, self.after, self.rows = -1, None, []
        self.setWindowTitle("Rejoin from a verified checkpoint")
        self.resize(800, 620)
        layout = QVBoxLayout(self)
        note = HelpNote(
            "Preparing changes nothing yet. Hub keeps its active data and saves a private backup first.",
            (
                ("Before you start", "Pause any focus timer."),
                ("Backup", "Holds the original data, including versions that were never sent."),
                (
                    "Candidate",
                    "Replays only the selected sealed checkpoint under a new writer incarnation.",
                ),
                (
                    "Activation",
                    "Switches to that checkpoint. All old local differences stay in the backup for you to reconcile; they are never republished automatically.",
                ),
                (
                    "If data changes",
                    "When local data changes during review, prepare a fresh candidate.",
                ),
                ("Automatic delivery", "Is held during recovery and stays off after activation."),
            ),
            glyph="storage",
        )
        layout.addWidget(note)
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret.setPlaceholderText("Existing sync passphrase")
        self.secret.setAccessibleName("Checkpoint rejoin passphrase")
        self.secret.setVisible(self.hub.sync_service.passphrase_required())
        layout.addWidget(self.secret)
        self.discover = QPushButton("Find sealed recovery checkpoints")
        self.discover.clicked.connect(lambda: self.request("discover"))
        layout.addWidget(self.discover)
        self.checkpoints = QComboBox()
        self.checkpoints.setAccessibleName("Sealed recovery checkpoint")
        layout.addWidget(self.checkpoints)
        self.prepare = QPushButton("Prepare a fresh private candidate")
        self.prepare.clicked.connect(
            lambda: self.request("prepare", checkpoint=self.checkpoints.currentData())
        )
        layout.addWidget(self.prepare)
        self.resume = QPushButton("Resume private checkpoint copying")
        self.resume.clicked.connect(lambda: self.request("resume"))
        layout.addWidget(self.resume)
        self.collections = QComboBox()
        self.collections.setAccessibleName("Quarantined local collection")
        self.collections.addItems(sorted(selected_collections(self.hub)))
        self.collections.currentTextChanged.connect(self.reset_review)
        layout.addWidget(self.collections)
        self.review = QPushButton("Review next page of local differences")
        self.review.clicked.connect(self.review_page)
        layout.addWidget(self.review)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Private local versions retained in quarantine")
        layout.addWidget(self.preview)
        self.activate = QPushButton("Use checkpoint and keep old versions private…")
        self.activate.clicked.connect(self.activate_candidate)
        layout.addWidget(self.activate)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.tick()

    def request(self, action, **arguments):
        if self.owner.private():
            return
        if action in {"prepare", "activate"} and not self.owner.window.logging_workspace.flush():
            self.status.setText(
                "Save or correct the current local draft before preparing recovery."
            )
            return
        try:
            self.worker.request_rejoin(action, self.secret.text(), **arguments)
        except ValueError as error:
            self.status.setText(str(error))
        self.tick()

    def reset_review(self):
        self.after, self.rows = None, []
        self.preview.clear()

    def review_page(self):
        self.request("review", collection=self.collections.currentText(), after=self.after)

    def tick(self):
        if self.owner.private() or self.hub.is_closed:
            self.secret.clear()
            self.preview.clear()
            self.rows = []
            self.close()
            return
        busy = bool(self.worker.thread and self.worker.thread.is_alive())
        self.discover.setEnabled(not busy)
        self.prepare.setEnabled(not busy and self.checkpoints.currentData() is not None)
        self.resume.setEnabled(not busy and bool(self.worker.rejoin_id))
        self.review.setEnabled(not busy and self.worker.rejoin_ready)
        self.activate.setEnabled(
            not busy and self.worker.rejoin_ready and bool(self.worker.rejoin_id)
        )
        self.status.setText(self.worker.status)
        if busy or self.seen == self.worker.rejoin_updated:
            return
        self.seen = self.worker.rejoin_updated
        if self.checkpoints.count() != len(self.worker.rejoin_options):
            self.checkpoints.clear()
            for manifest in self.worker.rejoin_options:
                self.checkpoints.addItem(
                    f"{manifest.replica_device_id[:12]} · {manifest.checkpoint_id[:12]} · {manifest.object_count} original objects",
                    manifest,
                )
        if self.worker.rejoin_review != self.rows:
            self.rows = self.worker.rejoin_review
            self.preview.setPlainText(json.dumps(self.rows, ensure_ascii=False, indent=2))
            if self.rows:
                self.after = self.rows[-1]["key"]

    def activate_candidate(self):
        if self.owner.private():
            return
        answer = QMessageBox.question(
            self,
            "Choose this checkpoint?",
            "Use the verified checkpoint under a new writer incarnation, keeping every original local version in the private quarantine backup? Local differences will require explicit reconciliation. Automatic sync stays off. Restart Hub afterward to resume device-local collection deliberately.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.request("activate")

    def done(self, result):
        self.worker.rejoin_cancelled.set()
        self.secret.clear()
        self.preview.clear()
        self.rows = []
        # Closing review resumes the previous automatic policy only when no
        # activation stopped it. No private draft is promoted by cancellation.
        self.worker.rejoin_id = None
        self.worker.rejoin_ready = False
        self.worker.rejoin_review = []
        super().done(result)
