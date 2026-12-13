"""Batch read-only table updates without repeated content-sizing passes."""

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QHeaderView, QTableWidgetItem


def set_readonly_rows(table, rows, *, tooltips=False, resize_rows=False):
    rows = tuple(tuple(str(value) for value in row) for row in rows)
    unchanged = table.rowCount() == len(rows) and all(
        (item := table.item(row, column)) is not None and item.text() == value
        for row, values in enumerate(rows)
        for column, value in enumerate(values)
    )
    font_key = table.font().toString()
    if unchanged and getattr(table, "_readonly_font_key", None) == font_key:
        return False
    header = table.horizontalHeader()
    modes = tuple(header.sectionResizeMode(column) for column in range(table.columnCount()))
    updates_enabled = table.updatesEnabled()
    table.setUpdatesEnabled(False)
    try:
        # ResizeToContents during setItem can remeasure every existing cell for
        # each insertion. Restore sizing only after the entire batch is present.
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        with QSignalBlocker(table):
            table.setRowCount(len(rows))
            for row, values in enumerate(rows):
                for column, value in enumerate(values):
                    item = table.item(row, column)
                    if item is None:
                        item = QTableWidgetItem(value)
                        table.setItem(row, column, item)
                    elif item.text() != value:
                        item.setText(value)
                    if tooltips:
                        item.setToolTip(value)
    finally:
        for column, mode in enumerate(modes):
            header.setSectionResizeMode(column, mode)
        if resize_rows:
            table.resizeRowsToContents()
        table.setUpdatesEnabled(updates_enabled)
    # Only non-sensitive geometry state is cached. Privacy clearing deletes the
    # native cells; no second copy of their text remains in a row cache.
    table._readonly_font_key = font_key
    return True
