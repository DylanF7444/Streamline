"""Explanations as one plain line, with the complete facts one click away."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from personal_hub.ui.desktop.icons import Glyph


def _plain(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    label.setMinimumWidth(0)
    label.setObjectName("helpNoteText")
    return label


class HelpNote(QWidget):
    """A short summary; "Details" opens labeled points instead of a block of text.

    ``points`` holds ``(label, text)`` pairs or plain strings. Nothing is dropped: the
    accessible description and ``text()`` always hold the summary and every point.
    """

    def __init__(self, summary="", points=(), *, glyph="info", parent=None):
        super().__init__(parent)
        self.setObjectName("helpNote")
        policy = self.sizePolicy()
        policy.setVerticalPolicy(QSizePolicy.Policy.Minimum)
        self.setSizePolicy(policy)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(4)
        self.grid.setColumnStretch(1, 1)
        self.glyph = Glyph(glyph)
        self.grid.addWidget(self.glyph, 0, 0, Qt.AlignmentFlag.AlignTop)
        self.summary = _plain(summary)
        self.grid.addWidget(self.summary, 0, 1)
        self.toggle = QToolButton()
        self.toggle.setObjectName("helpNoteToggle")
        self.toggle.setText("Details")
        self.toggle.setCheckable(True)
        self.toggle.setAutoRaise(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.RightArrow)
        # A quiet text control on the summary's line; the border space keeps focus steady.
        self.toggle.setStyleSheet(
            "QToolButton { border: 1px solid transparent; background: transparent;"
            " padding: 0 4px; min-height: 0; }"
            "QToolButton:hover:enabled, QToolButton:focus { border-color: palette(highlight); }"
        )
        self.toggle.toggled.connect(self._reveal)
        self.grid.addWidget(self.toggle, 0, 2, Qt.AlignmentFlag.AlignTop)
        self.body = QWidget()
        self.rows = QGridLayout(self.body)
        self.rows.setContentsMargins(0, 2, 0, 4)
        self.rows.setHorizontalSpacing(12)
        self.rows.setVerticalSpacing(4)
        self.rows.setColumnStretch(1, 1)
        self.body.hide()
        self.grid.addWidget(self.body, 1, 1, 1, 2)
        self.points = ()
        self.set_note(summary, points)

    def set_note(self, summary, points=()):
        points = tuple((point if isinstance(point, tuple) else ("", point)) for point in points)
        if summary != self.summary.text():
            self.summary.setText(summary)
        if points != self.points:
            self.points = points
            while item := self.rows.takeAt(0):
                item.widget().hide()
                item.widget().deleteLater()
            for row, (name, text) in enumerate(points):
                if name:
                    heading = _plain(name)
                    heading.setObjectName("helpNoteLabel")
                    heading.setWordWrap(False)
                    self.rows.addWidget(heading, row, 0, Qt.AlignmentFlag.AlignTop)
                    self.rows.addWidget(_plain(text), row, 1)
                else:
                    self.rows.addWidget(_plain(text), row, 0, 1, 2)
        self.toggle.setVisible(bool(points))
        self.body.setVisible(bool(points) and self.toggle.isChecked())
        self.glyph.setVisible(bool(summary))
        self.setAccessibleDescription(self.text())
        self.toggle.setAccessibleName(f"Details: {summary}" if summary else "Details")

    def text(self):
        return "\n".join(
            (
                self.summary.text(),
                *(f"{name}: {text}" if name else text for name, text in self.points),
            )
        ).strip()

    def setText(self, text):
        self.set_note(text)

    def clear(self):
        self.set_note("")

    def _reveal(self, shown):
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow)
        self.body.setVisible(shown and bool(self.points))
        self.updateGeometry()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "glyph"):
            side = max(14, self.fontMetrics().height())
            self.glyph.setFixedSize(side, side)
