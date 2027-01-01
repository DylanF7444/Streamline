"""Shared, wrapping presentation for read-only lists, details and small totals.

Display text stays on each item for accessibility and native keyboard behavior.
Only escaped text is passed to QTextDocument; it never loads external content.
"""

from __future__ import annotations

from collections import OrderedDict
from html import escape

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QColor,
    QIcon,
    QPalette,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
    QTextOption,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from personal_hub.ui.desktop.icons import Glyph, paint_glyph

PRESENTATION_ROLE = int(Qt.ItemDataRole.UserRole) + 70
GLYPH_ROLE = PRESENTATION_ROLE + 1
ICON_SIZE = 22
ICON_ROOM = ICON_SIZE + 12


def present_item(item, title, metadata="", *, body="", section=False, icon=None):
    """Add visual hierarchy without changing the item's identity or plain text.

    ``icon`` is a QIcon, or the name of a line glyph that is drawn in the text color.
    """
    if isinstance(icon, str):
        item.setData(GLYPH_ROLE, icon)
    elif icon is not None:
        item.setIcon(icon)
    item.setData(PRESENTATION_ROLE, (str(title), str(metadata), str(body), bool(section)))
    item.setData(
        Qt.ItemDataRole.AccessibleTextRole,
        "\n".join(part for part in (str(title), str(metadata), str(body)) if part),
    )
    item.setToolTip("<qt>" + escape(item.text()).replace("\n", "<br>") + "</qt>")


class ReadableItemDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._documents = OrderedDict()
        self._sizes = OrderedDict()

    def clear_cache(self, *_):
        self._documents.clear()
        self._sizes.clear()

    @staticmethod
    def _remember(cache, key, value, limit):
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)

    @staticmethod
    def _icon(index):
        return index.data(GLYPH_ROLE) or index.data(Qt.ItemDataRole.DecorationRole)

    def _layout_key(self, option, index):
        data = index.data(PRESENTATION_ROLE)
        data = tuple(data) if data else (str(index.data(Qt.ItemDataRole.DisplayRole) or ""),)
        view = self.parent()
        width = view.viewport().width() if isinstance(view, QListWidget) else option.rect.width()
        check_width = 28 if index.data(Qt.ItemDataRole.CheckStateRole) is not None else 0
        if self._icon(index) is not None:
            check_width += ICON_ROOM
        return data, option.font.toString(), max(40, width - 32 - check_width), check_width

    def _document(self, option, index):
        layout_key = self._layout_key(option, index)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        foreground = option.palette.color(
            QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
        ).name()
        key = (layout_key, foreground)
        cached = self._documents.get(key)
        if cached is not None:
            self._documents.move_to_end(key)
            return cached
        data = index.data(PRESENTATION_ROLE)
        if data:
            title, metadata, body, section = data
        else:
            title, _, metadata = str(index.data(Qt.ItemDataRole.DisplayRole) or "").partition("\n")
            body, section = "", False
        document = QTextDocument()
        document.setUndoRedoEnabled(False)
        document.setDefaultFont(option.font)
        document.setDocumentMargin(0)
        text_option = document.defaultTextOption()
        text_option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        document.setDefaultTextOption(text_option)
        document.setDefaultStyleSheet(f"body {{ color: {foreground}; }} p {{ margin: 0; }}")
        content = f"<p><b>{escape(title)}</b></p>"
        if metadata:
            content += (
                f'<p style="margin-top: 4px;">{escape(metadata).replace(chr(10), "<br>")}</p>'
            )
        if body:
            content += f'<p style="margin-top: 7px;">{escape(body).replace(chr(10), "<br>")}</p>'
        document.setHtml(f"<body>{content}</body>")
        # Measure against the viewport, including at narrow widths and large text sizes.
        document.setTextWidth(layout_key[2])
        result = document, section, layout_key[3]
        self._remember(self._documents, key, result, 256)
        return result

    def sizeHint(self, option, index):
        key = self._layout_key(option, index)
        cached = self._sizes.get(key)
        if cached is not None:
            self._sizes.move_to_end(key)
            return cached
        document, section, _ = self._document(option, index)
        size = QSize(0, int(document.size().height()) + (24 if section else 28))
        self._remember(self._sizes, key, size, 10_000)
        return size

    def paint(self, painter, option, index):
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        document, section, check_width = self._document(styled, index)
        styled.text = ""
        # The icon is drawn beside the wrapped text, at one size for every list.
        styled.icon = QIcon()
        styled.features &= ~QStyleOptionViewItem.ViewItemFeature.HasDecoration
        style = styled.widget.style()
        painter.save()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, styled.widget)
        if section:
            tint = option.palette.color(QPalette.ColorRole.Highlight)
            tint.setAlpha(35)
            painter.fillRect(styled.rect, tint)
        rect = styled.rect.adjusted(14 + check_width, 12, -14, -12)
        icon = self._icon(index)
        if icon is not None:
            place = QRect(rect.left() - ICON_ROOM, rect.top() + 2, ICON_SIZE, ICON_SIZE)
            if isinstance(icon, str):
                selected = bool(option.state & QStyle.StateFlag.State_Selected)
                role = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
                color = QColor(option.palette.color(role))
                color.setAlpha(200)
                paint_glyph(painter, icon, place.adjusted(1, 1, -1, -1), color)
            else:
                icon.paint(painter, place)
        painter.setClipRect(rect)
        painter.translate(rect.topLeft())
        context = QAbstractTextDocumentLayout.PaintContext()
        document.documentLayout().draw(painter, context)
        painter.restore()
        if not section:
            painter.save()
            separator = option.palette.color(QPalette.ColorRole.Text)
            separator.setAlpha(45)
            painter.setPen(separator)
            painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
            painter.restore()


class ReadableList(QListWidget):
    """Native list with a bold title, wrapping context, and comfortable row spacing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(ReadableItemDelegate(self))
        # Drop sensitive text/layouts immediately when models are cleared for
        # privacy or rows change; width/font/palette are also part of the key.
        for signal in (
            self.model().modelReset,
            self.model().dataChanged,
            self.model().rowsRemoved,
        ):
            signal.connect(self.itemDelegate().clear_cache)
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.scheduleDelayedItemsLayout()


class ReadableDetails(QTextBrowser):
    """Selectable read-only details with labeled fields and preserved paragraphs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setTabChangesFocus(True)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)

    def show_details(self, title, fields=(), notes=""):
        content = f'<h3 style="margin: 0 0 12px;">{escape(str(title))}</h3>'
        for label, value in fields:
            if value:
                content += f"<p><b>{escape(str(label))}:</b> {escape(str(value))}</p>"
        if notes:
            content += "<p><b>Notes</b></p>" + "".join(
                f"<p>{escape(paragraph).replace(chr(10), '<br>')}</p>"
                for paragraph in notes.split("\n\n")
            )
        self.setHtml(content)


class ReadableText(QPlainTextEdit):
    """Plain, inert message text with breathing room between lines and paragraphs."""

    def setPlainText(self, text):
        super().setPlainText(text)
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.SelectionType.Document)
        block = QTextBlockFormat()
        block.setLineHeight(135, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        block.setBottomMargin(6)
        cursor.mergeBlockFormat(block)


class SummaryCards(QWidget):
    """Responsive factual totals; plain text remains available to assistive clients."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.cards = []
        self._text = ""
        self._compact = False
        self._columns = None

    def set_cards(self, values):
        """Each entry is a label and value, then optional metadata and a glyph name."""
        values = tuple((*entry, "", "")[:4] for entry in values)
        text = "\n".join(
            f"{label}: {value}" + (f" · {metadata}" if metadata else "")
            for label, value, metadata, _ in values
        )
        if text == self._text:
            return
        self.clear()
        self._text = text
        self.setAccessibleDescription(self._text)
        self.cards = [self._card(*entry) for entry in values]
        self.set_compact(self._compact)

    def _card(self, title, value, metadata, glyph=""):
        card = QFrame()
        card.setObjectName("readingSummaryCard")
        outer = QHBoxLayout(card)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(12)
        if glyph:
            outer.addWidget(Glyph(glyph, 22), 0, Qt.AlignmentFlag.AlignVCenter)
        layout = QVBoxLayout()
        outer.addLayout(layout, 1)
        for text, name in (
            (title, "readingSummaryCaption"),
            (value, "readingSummaryValue"),
            (metadata, "readingSummaryMetadata"),
        ):
            if text == "" and name == "readingSummaryMetadata":
                continue
            label = QLabel(str(text))
            label.setObjectName(name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        return card

    def set_compact(self, compact):
        self._compact = compact
        self._reflow()

    def _column_count(self):
        return 1 if self._compact or self.width() < 600 else 3

    def _reflow(self):
        columns = self._column_count()
        if columns == self._columns:
            return
        self._columns = columns
        for index, card in enumerate(self.cards):
            self.grid.removeWidget(card)
            self.grid.addWidget(card, index // columns, index % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow()

    def clear(self):
        for card in self.cards:
            self.grid.removeWidget(card)
            for label in card.findChildren(QLabel):
                label.clear()
            card.hide()
            card.deleteLater()
        self.cards = []
        self._columns = None
        self._text = ""
        self.setAccessibleDescription("")

    def setPlainText(self, text):
        self.set_cards((("Overview", text),))

    def toPlainText(self):
        return self._text
