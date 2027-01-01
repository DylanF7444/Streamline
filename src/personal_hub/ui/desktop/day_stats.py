"""The day's stationary statistics, and the page that keeps them beside its content."""

from html import escape
from typing import NamedTuple

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPalette
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from personal_hub.ui.desktop.icons import paint_glyph
from personal_hub.ui.desktop.readable import SummaryCards


class ElidedLabel(QLabel):
    """One line that shortens on screen; its text and tooltip stay complete."""

    def __init__(self, text=""):
        super().__init__()
        self.icon = None
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setText(text)

    def setText(self, text):
        super().setText(text)
        self.setToolTip("<qt>" + escape(text).replace("\n", "<br>") + "</qt>" if text else "")

    def clear(self):
        self.setText("")
        self.set_icon(None)

    def set_icon(self, icon):
        """Show an app or site icon, or a line glyph by name, before the text."""
        if icon is not self.icon and icon != self.icon:
            self.icon = icon
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        color = self.palette().color(self.foregroundRole())
        painter.setPen(color)
        rect = self.contentsRect()
        if self.icon:
            size = min(16, rect.height())
            place = QRect(rect.left(), rect.center().y() - size // 2 + 1, size, size)
            if isinstance(self.icon, str):
                color.setAlpha(190)
                paint_glyph(painter, self.icon, place, color)
            else:
                self.icon.paint(painter, place)
            rect.setLeft(rect.left() + size + 8)
        painter.drawText(
            rect,
            self.alignment() | Qt.AlignmentFlag.AlignVCenter,
            self.fontMetrics().elidedText(
                self.text().replace("\n", " "), Qt.TextElideMode.ElideRight, rect.width()
            ),
        )


class StatRow(NamedTuple):
    group: str
    label: str
    cursor: str
    day: str
    status: str = ""
    detail: str = ""
    share: float | None = None  # How much of the whole day's value the cursor has reached.
    icon: object = None  # A QIcon, or the name of a line glyph.
    group_icon: str = ""

    @property
    def unrecorded(self):
        return bool(self.status) and self.day in ("—", "0", "0 s")


class StatGrid(QWidget):
    """Grouped rows with a value at the cursor and a value for the whole day.

    Playback changes values several times a second, so rows update in place and are
    rebuilt only when the set of rows changes.
    """

    def __init__(self, row_height=0):
        super().__init__()
        self.row_height = row_height
        self.rows = ()
        self.values = []
        self._structure = None
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(1)
        self.grid.setColumnStretch(0, 1)
        self._size_columns()

    def _size_columns(self):
        # Equal columns keep separate grids in one panel aligned.
        width = self.fontMetrics().horizontalAdvance("00h 00m")
        for column in (1, 2):
            self.grid.setColumnMinimumWidth(column, width)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "grid"):
            self._size_columns()

    def set_rows(self, rows):
        rows = tuple(rows)
        if rows == self.rows:
            return
        structure = tuple((row.group, row.label, row.status, row.unrecorded) for row in rows)
        if structure != self._structure:
            self._build(rows)
            self._structure = structure
        self.rows = rows
        self.update()
        for row, (name, cursor, day) in zip(rows, self.values, strict=True):
            name.set_icon(row.icon)
            for label, value in ((cursor, row.cursor), (day, row.day)):
                if label.text() != value:
                    label.setText(value)
            tooltip = "<qt>" + escape(row.detail).replace("\n", "<br>") + "</qt>"
            for label in (name, cursor, day):
                label.setToolTip(tooltip if row.detail else "")
        self.setAccessibleDescription(self.text())

    def _build(self, rows):
        self._remove()
        line, group = 0, None
        for row in rows:
            if row.group and row.group != group:
                group = row.group
                heading = ElidedLabel(group)
                heading.setObjectName("dayStatGroup")
                heading.set_icon(row.group_icon or None)
                self.grid.addWidget(heading, line, 0, 1, 3)
                line += 1
            name = ElidedLabel(row.label)
            name.setObjectName("dayStatName")
            cursor, day = QLabel(), QLabel()
            for column, value in enumerate((cursor, day), 1):
                value.setTextFormat(Qt.TextFormat.PlainText)
                value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                value.setObjectName("dayStatCursor" if column == 1 else "dayStatDay")
                self.grid.addWidget(value, line, column)
            if self.row_height:
                self.grid.setRowMinimumHeight(line, self.row_height)
            self.grid.addWidget(name, line, 0)
            if row.status:
                status = QLabel(row.status)
                status.setTextFormat(Qt.TextFormat.PlainText)
                status.setObjectName("dayStatStatus")
                if row.unrecorded:
                    # Two empty values say less than the reason they are empty.
                    cursor.hide()
                    day.hide()
                    self.grid.addWidget(status, line, 1, 1, 2, Qt.AlignmentFlag.AlignRight)
                else:
                    line += 1
                    self.grid.addWidget(status, line, 0, 1, 3)
            line += 1
            self.values.append((name, cursor, day))

    def paintEvent(self, event):
        """A quiet bar behind each value fills as the replay reaches it."""

        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        color = self.palette().color(QPalette.ColorRole.Highlight)
        color.setAlpha(48)
        painter.setBrush(color)
        for row, (name, _, day) in zip(self.rows, self.values, strict=True):
            if row.share and not row.unrecorded:
                area = QRectF(name.geometry() | day.geometry()).adjusted(-3, 0, 3, 0)
                area.setWidth(max(4.0, area.width() * min(1.0, row.share)))
                painter.drawRoundedRect(area, 3, 3)

    def _remove(self):
        for line in range(self.grid.rowCount()):
            self.grid.setRowMinimumHeight(line, 0)
        while item := self.grid.takeAt(0):
            label = item.widget()
            label.clear()
            label.setToolTip("")
            label.hide()
            label.deleteLater()
        self.values = []

    def text(self):
        return "\n".join(
            f"{row.group} · {row.label}: {row.cursor} at cursor · {row.day} whole day"
            + (f" · {row.status}" if row.status else "")
            for row in self.rows
        )

    def clear(self):
        self._remove()
        self.rows, self._structure = (), None
        self.setAccessibleDescription("")


class DayFacts(SummaryCards):
    """Summary totals as single rows, for the narrow stationary panel."""

    def __init__(self):
        super().__init__()
        self.grid.setSpacing(1)

    def _card(self, title, value, metadata, glyph=""):
        card = QFrame()
        layout = QGridLayout(card)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(8)
        layout.setColumnStretch(0, 1)
        caption = ElidedLabel(str(title))
        caption.setObjectName("dayStatName")
        caption.set_icon(glyph or None)
        layout.addWidget(caption, 0, 0)
        # Sentences such as "Duration was not tracked." need their own line.
        sentence = len(str(value)) > 14
        number = QLabel(str(value))
        number.setTextFormat(Qt.TextFormat.PlainText)
        number.setWordWrap(sentence)
        number.setObjectName("dayStatStatus" if sentence else "dayStatDay")
        if sentence:
            layout.addWidget(number, 1, 0, 1, 2)
        else:
            layout.addWidget(number, 0, 1, Qt.AlignmentFlag.AlignRight)
        return card

    def _column_count(self):
        return 1


class DayStatsPanel(QFrame):
    """Every total for the selected day. It keeps its place while the replay plays."""

    def __init__(self, caption, counters, usage, facts, note):
        super().__init__()
        self.setObjectName("dayStatsPanel")
        self.setAccessibleName("Statistics for the selected day")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # Short windows and very large text scroll here instead of hiding a total.
        self.scroll = QScrollArea()
        self.scroll.setObjectName("dayStatsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setAccessibleName("Day statistics")
        outer.addWidget(self.scroll)
        self.content = QWidget()
        self.content.setObjectName("dayStatsContent")
        self.scroll.setWidget(self.content)
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(6)
        title = QLabel("Day stats")
        title.setObjectName("dayStatsTitle")
        layout.addWidget(title)
        layout.addWidget(caption)
        self.columns = StatGrid()
        self.columns.set_rows((StatRow("", "Totals", "At cursor", "Whole day"),))
        layout.addWidget(self.columns)
        layout.addWidget(counters)
        layout.addWidget(self.heading("Tasks and progress"))
        layout.addWidget(facts)
        layout.addWidget(usage)
        layout.addWidget(note)
        layout.addStretch()

    @staticmethod
    def heading(text):
        label = ElidedLabel(text)
        label.setObjectName("dayStatGroup")
        return label

    def preferred_width(self, page_width):
        character = self.fontMetrics().averageCharWidth()
        return int(max(character * 44, min(character * 56, page_width * 0.2)))


class PinnedPanelScrollArea(QScrollArea):
    """A scrolling page with an optional panel that never scrolls with it."""

    resized = Signal()

    def __init__(self):
        super().__init__()
        self.pinned = None

    def set_pinned(self, panel):
        if panel is self.pinned:
            return
        self.pinned = panel
        if panel is not None:
            panel.setParent(self)
        self._place()

    def _place(self):
        width = self.pinned.preferred_width(self.width()) if self.pinned else 0
        if self.viewportMargins().right() != width:
            self.setViewportMargins(0, 0, width, 0)
        if self.pinned:
            view = self.viewport().geometry()
            self.pinned.setGeometry(view.right() + 1, view.top(), width, view.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()
        self.resized.emit()
