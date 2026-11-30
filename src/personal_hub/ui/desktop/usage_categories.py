"""Shared, keyboard-accessible controls for app and website category overrides."""

from PySide6.QtCore import QSignalBlocker, Qt

from personal_hub.screen_time.categories import USAGE_CATEGORIES
from personal_hub.ui.desktop.controls import WheelSafeComboBox


def category_picker():
    picker = WheelSafeComboBox()
    picker.setEditable(True)
    picker.setInsertPolicy(WheelSafeComboBox.InsertPolicy.NoInsert)
    picker.addItems(USAGE_CATEGORIES)
    picker.lineEdit().setMaxLength(64)
    picker.setAccessibleName("Category; choose one or type a custom category")
    picker.setToolTip("Choose a category or type a custom name (up to 64 characters).")
    return picker


def set_usage_identities(table, identities):
    for row, identity in enumerate(identities):
        item = table.item(row, 0)
        item.setData(Qt.ItemDataRole.UserRole, identity)
        item.setToolTip(identity)


def selected_identity(table):
    item = table.item(table.currentRow(), 0)
    return item.data(Qt.ItemDataRole.UserRole) if item is not None else None


def restore_usage_selection(table, identity):
    # Refreshes reorder totals as recording continues; keep the same app/site selected.
    with QSignalBlocker(table):
        table.clearSelection()
        table.setCurrentCell(-1, -1)
        if identity is not None:
            for row in range(table.rowCount()):
                if table.item(row, 0).data(Qt.ItemDataRole.UserRole) == identity:
                    table.setCurrentCell(row, 0)
                    break
