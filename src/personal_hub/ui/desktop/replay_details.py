"""Compact, read-only replay facts with full keyboard-accessible source detail."""

from html import escape

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from personal_hub.ui.desktop.day_stats import StatGrid, StatRow
from personal_hub.ui.desktop.readable import ReadableText


def replay_value(value, unit):
    if value is None:
        return "—"
    if unit == "seconds":
        if value >= 3600:
            return f"{int(value // 3600)}h {int(value % 3600 // 60)}m"
        if value >= 60:
            return f"{int(value // 60)}m {int(value % 60)}s"
        return f"{value:g} s"
    if unit == "count":
        return f"{value:,g}"
    return f"{value:g} {unit}"


# Short names for the narrow panel, where the device heading gives the context.
# Row details keep each source's full name.
SHORT_LABELS = {
    "Timestamped steps": "Steps",
    "Observed playing time": "Media playing",
}


# The kind of value beside each name, keyed by the stable part of a statistic's identifier.
STAT_GLYPHS = {
    "app_usage": "apps",
    "phone_usage": "apps",
    "site_usage": "website",
    "playback": "media",
    "steps": "steps",
}


class ReplayCounters(StatGrid):
    """Cumulative counters beside their whole-day values, grouped by device."""

    def __init__(self):
        super().__init__()
        self._details_text = ""

    def set_stats(self, stats, whole_day, device, extra=(), device_glyph=lambda _: ""):
        rows = []
        for definition, value in stats:
            origin = device(definition.device_id)
            total = whole_day.get(definition.stat_id)
            status = (
                definition.coverage
                if definition.coverage != "Recorded"
                else "Timing unavailable"
                if value is None
                else ""
            )
            detail = (
                f"{definition.label}: "
                + (f"{value:g} {definition.unit}" if value is not None else "Timing unavailable")
                + (f" · Whole day: {total:g} {definition.unit}" if total is not None else "")
                + f" · {definition.source_label} · {origin} · {definition.granularity}"
                + f" · {definition.coverage} · Device ID {definition.device_id}"
            )
            rows.append(
                StatRow(
                    origin,
                    SHORT_LABELS.get(definition.label, definition.label),
                    replay_value(value, definition.unit),
                    replay_value(total, definition.unit),
                    status,
                    detail,
                    value / total if value and total else None,
                    STAT_GLYPHS.get(definition.source_id, "chart"),
                    device_glyph(definition.device_id),
                )
            )
        rows.extend(extra)
        details = [row.detail for row in rows]
        # Keep each device's statistics together, in the order devices first appear.
        order = {group: index for index, group in enumerate(dict.fromkeys(r.group for r in rows))}
        self.set_rows(sorted(rows, key=lambda row: order[row.group]))
        self._details_text = "\n".join(details)
        self.setAccessibleDescription(self._details_text)

    def text(self):
        return self._details_text

    def clear(self):
        super().clear()
        self._details_text = ""


class ReplayFactsTable(QWidget):
    """One bounded scroll surface; selecting a row reveals its complete metadata."""

    def __init__(self, name, headers, icon_column=0):
        super().__init__()
        self.setAccessibleName(name)
        self.icon_column = icon_column
        self._rows = self._icons = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, len(headers))
        self.table.setAccessibleName(name)
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setWordWrap(True)
        self.table.setMinimumWidth(0)
        self.table.setMinimumHeight(60)
        self.table.hide()
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        self.detail = ReadableText()
        self.detail.setAccessibleName(f"Selected {name.lower()} details")
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(84)
        self.detail.hide()
        layout.addWidget(self.detail)
        self.table.currentCellChanged.connect(self._selection_changed)

    def set_rows(self, rows):
        """Rows are cells, detail and key, with an optional icon for the icon column."""
        rows = tuple(rows)
        icons = tuple(row[3] if len(row) > 3 else None for row in rows)
        rows = tuple((tuple(str(value) for value in row[0]), str(row[1]), row[2]) for row in rows)
        if rows == self._rows:
            if any(new is not old for new, old in zip(icons, self._icons, strict=True)):
                self._icons = icons
                for row, icon in enumerate(icons):
                    self.table.item(row, self.icon_column).setIcon(icon or QIcon())
            return
        selected = self.table.item(self.table.currentRow(), 0)
        selected_key = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        scroll = self.table.verticalScrollBar().value()
        self._rows, self._icons = rows, icons
        self.table.setVisible(bool(rows))
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(rows))
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
            for row, (cells, detail, key) in enumerate(rows):
                for column, value in enumerate(cells):
                    item = QTableWidgetItem(value)
                    item.setData(Qt.ItemDataRole.UserRole, key)
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{value}. {detail}")
                    item.setToolTip("<qt>" + escape(detail).replace("\n", "<br>") + "</qt>")
                    if column == self.icon_column and icons[row] is not None:
                        item.setIcon(icons[row])
                    self.table.setItem(row, column, item)
                if key == selected_key:
                    self.table.setCurrentCell(row, 0)
            self.table.resizeRowsToContents()
            self.table.verticalScrollBar().setValue(scroll)
        self._selection_changed()

    def _selection_changed(self, *_):
        row = self.table.currentRow()
        text = self._rows[row][1] if 0 <= row < len(self._rows) else ""
        if text != self.detail.toPlainText():
            self.detail.setPlainText(text)
        self.detail.setVisible(bool(self.detail.toPlainText()))

    def text(self):
        return "\n".join(" · ".join(cells) + "\n" + detail for cells, detail, _ in self._rows)

    def clear(self):
        self._rows = self._icons = ()
        self.table.setRowCount(0)
        self.table.hide()
        self.detail.clear()
        self.detail.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.table.resizeRowsToContents()
