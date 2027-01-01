"""Explicit, paged review before republishing retained deleted history."""

import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QDialog, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from personal_hub.sync.history import HISTORY_COLLECTIONS
from personal_hub.sync.v2.conflicts import list_deleted, restore_retained_history, retained_original
from personal_hub.sync.v2.runtime import selected_collections, writer_identity
from personal_hub.ui.desktop.notes import HelpNote


class SyncRestoreDialog(QDialog):
    def __init__(self, hub, parent=None, *, allowed=lambda: True):
        super().__init__(parent)
        self.hub, self.after = hub, None
        self._allowed = allowed
        self.setWindowTitle("Restore retained shared history")
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        note = HelpNote(
            "Restoring can share this content with your other devices again. Review it first.",
            (
                (
                    "What it does",
                    "Creates a new shared operation that can republish this content to participating devices.",
                ),
                ("Does not", "Start collection or grant a source permission."),
            ),
            glyph="sync",
        )
        layout.addWidget(note)
        self.records = QComboBox()
        self.records.setAccessibleName("Deleted shared history identities")
        layout.addWidget(self.records)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Retained original content")
        layout.addWidget(self.preview)
        self.restore = QPushButton("Restore and share this retained original")
        self.restore.clicked.connect(self.apply_restore)
        layout.addWidget(self.restore)
        self.next_page = QPushButton("Next deleted-history page")
        self.next_page.clicked.connect(self.load_next)
        layout.addWidget(self.next_page)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.records.currentIndexChanged.connect(self.show_original)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.check_privacy)
        self.timer.start()
        self.reload()

    def allowed(self):
        return self._allowed() and not (
            self.hub.is_closed or self.hub.metrics_locked or self.hub.settings.privacy_masking
        )

    def check_privacy(self):
        if not self.allowed():
            self.preview.clear()
            self.candidates = ()
            self.close()

    def reload(self):
        scopes = selected_collections(self.hub) & HISTORY_COLLECTIONS
        self.candidates = list_deleted(
            self.hub.database,
            self.hub.settings_repository.get("sync.profile_id"),
            scopes,
            after=self.after,
        )
        self.records.clear()
        for collection, identifier in self.candidates:
            self.records.addItem(collection + " · " + identifier)
        self.next_page.setEnabled(bool(self.candidates))
        self.show_original()

    def load_next(self):
        if self.candidates:
            self.after = self.candidates[-1]
            self.reload()

    def show_original(self):
        self.preview.clear()
        self.restore.setEnabled(False)
        index = self.records.currentIndex()
        if not self.allowed() or not 0 <= index < len(self.candidates):
            return
        collection, identifier = self.candidates[index]
        try:
            with self.hub.database.session() as session:
                original = retained_original(
                    session, writer_identity(self.hub, collection), identifier
                )
            self.preview.setPlainText(json.dumps(original.payload, ensure_ascii=False, indent=2))
            self.restore.setEnabled(True)
            self.status.setText("Review the original's source, time and content before restoring.")
        except ValueError:
            self.status.setText(
                "This device has no retained original. Recover a verified replica first."
            )

    def apply_restore(self):
        index = self.records.currentIndex()
        if not 0 <= index < len(self.candidates):
            return
        collection, identifier = self.candidates[index]
        try:
            restore_retained_history(
                self.hub, writer_identity(self.hub, collection), identifier, allowed=self.allowed
            )
        except (ValueError, RuntimeError):
            self.status.setText(
                "Restoration is waiting for valid original content, a completed bootstrap or unchanged privacy and sharing choices."
            )
            return
        self.reload()
        self.status.setText(
            "Original restored locally. Its shared restoration is queued for the next sync."
        )
