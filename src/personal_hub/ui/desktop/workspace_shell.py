"""Native, presentation-only workspace primitives shared by Personal Hub pages.

These widgets own no providers, settings persistence, permissions or data. Moving
between sections never starts collection, sync or network activity.
"""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.icons import hub_icon
from personal_hub.ui.desktop.motion_widgets import (
    SectionMotion,
    SlidingIndicator,
    checked_button_locator,
)


class ModeSwitch(QWidget):
    """Two visible mode buttons backed by the existing accessible selector."""

    def __init__(self, selector: WheelSafeComboBox, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("workspaceModeSwitch")
        self.setAccessibleName("Tracking and Logging workspaces")
        self.selector = selector
        selector.setParent(self)
        self.buttons: dict[str, QPushButton] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        for name in ("Tracking", "Logging"):
            button = QPushButton(name, self)
            button.setCheckable(True)
            button.setProperty("hubMode", True)
            button.setAccessibleName(f"{name} workspace")
            button.clicked.connect(lambda _checked=False, mode=name: self._request_mode(mode))
            layout.addWidget(button, 1)
            self.buttons[name] = button
        self.indicator = SlidingIndicator(
            self, checked_button_locator(self, lambda: self.buttons.values())
        )
        selector.currentTextChanged.connect(self.set_mode)
        selector.hide()
        self.set_mode(selector.currentText())

    def _request_mode(self, name: str) -> None:
        self.selector.setCurrentText(name)
        # A failed draft save can veto navigation and restore the selector.
        self.set_mode(self.selector.currentText())

    def set_mode(self, name: str) -> None:
        for mode, button in self.buttons.items():
            with QSignalBlocker(button):
                button.setChecked(mode == name)
        self.indicator.follow()


class WorkspaceSections(QWidget):
    """A responsive section picker with independent native scrolling pages."""

    changed = Signal(str)

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("workspaceSections")
        self.setAccessibleName(name)
        self.layouts: dict[str, QVBoxLayout] = {}
        self.forms: dict[str, QFormLayout] = {}
        self.buttons: dict[str, QPushButton] = {}
        self._keys: list[str] = []
        self.layout_root = QVBoxLayout(self)
        self.layout_root.setContentsMargins(0, 0, 0, 0)
        self.layout_root.setSpacing(14)
        self.selector = WheelSafeComboBox(self)
        self.selector.setAccessibleName(f"{name} section")
        self.selector.currentIndexChanged.connect(self._select_index)
        self.layout_root.addWidget(self.selector)
        self.bar = QWidget(self)
        self.bar.setObjectName("workspaceSectionBar")
        self.bar_layout = QHBoxLayout(self.bar)
        self.bar_layout.setContentsMargins(0, 0, 0, 0)
        self.bar_layout.setSpacing(4)
        self.layout_root.addWidget(self.bar)
        self.pages = QStackedWidget(self)
        self.layout_root.addWidget(self.pages, 1)
        self.indicator = SlidingIndicator(
            self.bar, checked_button_locator(self.bar, lambda: self.buttons.values())
        )
        self.motion = SectionMotion(self.pages)

    def add_section(self, key: str, title: str) -> QVBoxLayout:
        content = QWidget()
        content.setAccessibleName(title)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(14)
        scroll = QScrollArea(self.pages)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        self.pages.addWidget(scroll)
        self.layouts[key] = layout
        self._keys.append(key)
        button = QPushButton(title.replace("&", "&&"), self.bar)
        button.setCheckable(True)
        button.setProperty("hubSection", True)
        button.setAccessibleName(f"{title} section")
        button.clicked.connect(lambda _checked=False, section=key: self.select(section))
        self.bar_layout.addWidget(button)
        self.buttons[key] = button
        self.selector.addItem(title, key)
        self._select_index(self.selector.currentIndex())
        self._reflow()
        return layout

    def set_icons(self, glyphs: dict[str, str], color: str) -> None:
        for index, key in enumerate(self._keys):
            icon = hub_icon(glyphs[key], color)
            self.buttons[key].setIcon(icon)
            self.selector.setItemIcon(index, icon)

    def form(self, key: str) -> QFormLayout:
        if key not in self.forms:
            form = QFormLayout()
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            form.setHorizontalSpacing(16)
            form.setVerticalSpacing(12)
            self.layouts[key].addLayout(form)
            self.forms[key] = form
        return self.forms[key]

    def add_panel(self, key: str, widget: QWidget) -> None:
        self.layouts[key].addWidget(widget)

    def select(self, key: str) -> bool:
        if key not in self._keys:
            return False
        self.selector.setCurrentIndex(self._keys.index(key))
        return True

    def _select_index(self, index: int) -> None:
        if not 0 <= index < len(self._keys):
            return
        self.pages.setCurrentIndex(index)
        selected = self._keys[index]
        for key, button in self.buttons.items():
            button.setChecked(key == selected)
        self.indicator.follow()
        self.changed.emit(selected)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reflow()

    def _reflow(self) -> None:
        compact = self.width() < max(760, self.bar.minimumSizeHint().width())
        self.selector.setVisible(compact)
        self.bar.setVisible(not compact)
        for form in self.forms.values():
            form.setRowWrapPolicy(
                QFormLayout.RowWrapPolicy.WrapAllRows
                if self.width() < 580
                else QFormLayout.RowWrapPolicy.WrapLongRows
            )


def organize_settings(window, layout, editor, summary, sync_card) -> WorkspaceSections:
    """Move the existing controls into sections, preserving every signal/instance."""
    sections = WorkspaceSections("Settings", window.settings_page)
    sections.setMinimumHeight(480)
    for key, title in (
        ("appearance", "Appearance"),
        ("privacy", "Privacy & startup"),
        ("notifications", "Notifications"),
        ("retention", "Refresh & retention"),
        ("storage", "Storage"),
        ("sync", "Sync"),
        ("devices", "Devices"),
        ("diagnostics", "Diagnostics"),
    ):
        sections.add_section(key, title)
    for key, widget in (
        ("appearance", window.appearance_panel),
        ("diagnostics", window.settings_summary_button),
        ("diagnostics", summary),
        ("sync", sync_card),
        ("diagnostics", window.diagnostics_view),
    ):
        layout.removeWidget(widget)
        sections.add_panel(key, widget)
    summary.setVisible(window.settings_summary_button.isChecked())

    fields = {id(widget): key for key, widget in window.settings_checkboxes.items()}
    fields.update({id(widget): key for key, widget in window.settings_inputs.items()})
    fields[id(window.settings_text_scale_combo)] = "text_scale"
    original = window.settings_editor_form
    while original.rowCount():
        row = original.takeRow(0)
        item = row.fieldItem or row.labelItem
        if item is None:
            continue
        widget, child_layout = item.widget(), item.layout()
        if child_layout is not None:
            while child_layout.count():
                child = child_layout.takeAt(0).widget()
                if child is not None:
                    if child is window.settings_save_button:
                        child.hide()
                        child.deleteLater()
                    elif child is window.settings_save_status_label:
                        layout.insertWidget(3, child)
                    else:
                        sections.add_panel("storage", child)
            continue
        if widget is None:
            continue
        if isinstance(widget, QLabel) and widget.text() == "Preferences":
            widget.hide()
            widget.deleteLater()
            continue
        key = fields.get(id(widget), "")
        if key in {"high_contrast", "reduced_motion", "text_scale"}:
            section = "appearance"
        elif key.startswith(("quiet_hours", "digest")) or key == "notifications_enabled":
            section = "notifications"
        elif "retention" in key or "refresh" in key:
            section = "retention"
        else:
            section = "privacy"
        form = sections.form(section)
        label = row.labelItem.widget() if row.labelItem and row.labelItem is not item else None
        if label is not None:
            form.addRow(label, widget)
        else:
            form.addRow(widget)
    layout.removeWidget(editor)
    editor.hide()
    editor.deleteLater()
    window.settings_editor_form = sections.form("privacy")
    window.settings_save_button = window.settings_top_save_button
    if layout.count() and layout.itemAt(layout.count() - 1).spacerItem() is not None:
        layout.takeAt(layout.count() - 1)
    layout.addWidget(sections, 1)
    return sections
