"""Explicit version review; never silently merge editable prose."""

import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QDialog, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from personal_hub.sync.v2.conflicts import list_conflicts, resolve_conflict
from personal_hub.sync.v2.runtime import writer_identity


class SyncConflictDialog(QDialog):
    def __init__(self, hub, parent=None, *, allowed=lambda: True):
        super().__init__(parent)
        self.hub = hub
        self.after = None
        self.allowed = allowed
        self.setWindowTitle("Review sync conflicts")
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        self.status = QLabel(
            "Concurrent versions are retained. Choose a record and review each saved version."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.records = QComboBox()
        self.records.setAccessibleName("Conflicting records")
        layout.addWidget(self.records)
        self.versions = QComboBox()
        self.versions.setAccessibleName("Saved conflict versions")
        layout.addWidget(self.versions)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Selected saved version")
        layout.addWidget(self.preview)
        choose = QPushButton("Use this version")
        choose.clicked.connect(self.resolve)
        layout.addWidget(choose)
        self.next_page = QPushButton("Next conflict page")
        self.next_page.clicked.connect(self.load_next)
        layout.addWidget(self.next_page)
        first_page = QPushButton("Refresh from first page")
        first_page.clicked.connect(self.load_first)
        layout.addWidget(first_page)
        self.records.currentIndexChanged.connect(self.refresh_versions)
        self.versions.currentIndexChanged.connect(self.refresh_preview)
        self.reload()
        self.privacy_timer = QTimer(self)
        self.privacy_timer.setInterval(100)
        self.privacy_timer.timeout.connect(self.check_privacy)
        self.privacy_timer.start()

    def check_privacy(self):
        if (
            not self.allowed()
            or self.hub.is_closed
            or self.hub.metrics_locked
            or self.hub.settings.privacy_masking
        ):
            self.preview.clear()
            self.candidates = ()
            self.close()

    def reload(self):
        self.candidates = list_conflicts(
            self.hub.database, self.hub.settings_repository.get("sync.profile_id"), after=self.after
        )
        self.next_page.setEnabled(bool(self.candidates))
        self.records.clear()
        for collection, identifier, _ in self.candidates:
            self.records.addItem(collection + " · " + identifier)
        if not self.candidates:
            self.status.setText(
                "No further conflicts on this page."
                if self.after
                else "No unresolved editable-state conflicts."
            )
        self.refresh_versions()

    def load_first(self):
        self.after = None
        self.reload()

    def load_next(self):
        if self.candidates:
            self.after = self.candidates[-1][:2]
            self.reload()

    def refresh_versions(self):
        self.versions.clear()
        index = self.records.currentIndex()
        if 0 <= index < len(self.candidates):
            for version in self.candidates[index][2]:
                self.versions.addItem(
                    f"{version.kind} · {version.device_id[:8]} · {version.updated_at.isoformat()}"
                )
        self.refresh_preview()

    def refresh_preview(self):
        self.preview.clear()
        first, second = self.records.currentIndex(), self.versions.currentIndex()
        if 0 <= first < len(self.candidates) and 0 <= second < len(self.candidates[first][2]):
            version = self.candidates[first][2][second]
            self.preview.setPlainText(
                "Delete this record"
                if version.kind == "delete"
                else json.dumps(version.payload, ensure_ascii=False, indent=2)
            )

    def resolve(self):
        first, second = self.records.currentIndex(), self.versions.currentIndex()
        if not (0 <= first < len(self.candidates) and 0 <= second < len(self.candidates[first][2])):
            return
        collection, identifier, versions = self.candidates[first]
        chosen = versions[second]
        try:
            resolve_conflict(
                self.hub,
                writer_identity(self.hub, collection),
                identifier,
                (chosen.device_id, chosen.incarnation_id, chosen.sequence),
                allowed=lambda: (
                    self.allowed()
                    and not self.hub.metrics_locked
                    and not self.hub.settings.privacy_masking
                ),
            )
        except (ValueError, RuntimeError):
            self.status.setText(
                "The conflict or privacy state changed. Refresh and review it again."
            )
            return
        self.reload()
