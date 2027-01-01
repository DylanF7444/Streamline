"""Quiet native review controls and accessible screen-time charts."""

from datetime import datetime, timedelta
from hashlib import sha256
from html import escape

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.motion import Morph, Tween
from personal_hub.ui.desktop.motion_widgets import RollingLabel


def text_label(text=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    return label


def rolling_label():
    label = RollingLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    return label


class Moment(str):
    """A short local date and time for a table; ``detail`` keeps the exact form with its offset."""

    def __new__(cls, when):
        value = super().__new__(cls, f"{when:%b} {when.day}, {when:%H:%M:%S}")
        value.detail = when.isoformat(timespec="seconds")
        return value


class Named(str):
    """A readable app or site name for a table; ``detail`` keeps the recorded identity."""

    def __new__(cls, name, identity):
        value = super().__new__(cls, name)
        value.detail = identity
        return value


def action(text, callback=None):
    button = QToolButton()
    button.setText(text)
    button.setAccessibleName(text)
    button.setAutoRaise(True)
    button.setStyleSheet(
        "QToolButton { border: none; background: transparent; padding: 4px 6px; }"
        "QToolButton:hover:enabled { border: 1px solid palette(highlight); padding: 3px 5px; }"
        "QToolButton:focus { border: 2px solid palette(highlight); padding: 2px 4px; }"
    )
    if callback is not None:
        button.clicked.connect(callback)
    return button


def quiet_table(title, headers):
    table = QTableWidget(0, len(headers))
    table.setAccessibleName(title)
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setShowGrid(False)
    table.setFrameShape(QFrame.Shape.NoFrame)
    table.setStyleSheet(
        "QTableWidget { border: none; background: transparent; }"
        "QTableWidget:focus { border: 2px solid palette(highlight); }"
        "QHeaderView::section { border: none; background: transparent; }"
    )
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.setMinimumWidth(0)
    table.setMinimumHeight(160)
    return table


def clear_table(table):
    table._usage_fingerprint = None
    table.setRowCount(0)


class CurrentPageStack(QStackedWidget):
    """Hidden settings and history must not force the review's scroll size."""

    def __init__(self):
        super().__init__()
        self.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.currentChanged.connect(self.update_height)

    def addWidget(self, widget):
        index = super().addWidget(widget)
        widget.installEventFilter(self)
        self.update_height()
        return index

    def update_height(self):
        height = self.heightForWidth(self.width())
        if height != self.minimumHeight():
            self.setFixedHeight(height)
            self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_height()

    def eventFilter(self, watched, event):
        if watched is self.currentWidget() and event.type() == QEvent.Type.LayoutRequest:
            self.update_height()
        return super().eventFilter(watched, event)

    def sizeHint(self):
        return self.currentWidget().sizeHint() if self.currentWidget() else super().sizeHint()

    def minimumSizeHint(self):
        return (
            self.currentWidget().minimumSizeHint()
            if self.currentWidget()
            else super().minimumSizeHint()
        )

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        widget = self.currentWidget()
        if widget is None:
            return 0
        height = widget.heightForWidth(width)
        return height if height >= 0 else widget.sizeHint().height()


def short_duration(seconds):
    if 0 < seconds < 60:
        return "<1m"
    minutes = seconds // 60
    return f"{minutes // 60}h {minutes % 60}m" if minutes >= 60 else f"{minutes}m"


class UsageTrend(QWidget):
    def __init__(self):
        super().__init__()
        self.values = ()
        self.bars = Morph(self)
        self.setAccessibleName("Recorded time for seven days ending on the selected date")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.update_height()

    def update_height(self):
        self.setFixedHeight(self.fontMetrics().lineSpacing() * 3 + 46)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.update_height()

    def set_data(self, values):
        values = tuple(values)
        if values == self.values:
            return
        self.values = values
        self.setAccessibleDescription(
            "; ".join(f"{day.isoformat()}: {short_duration(value)}" for day, value in values)
            + ". No recorded time does not establish that the device was unused."
            if values
            else ""
        )
        maximum = max((1, *(value for _, value in values)))
        self.bars.move_to({index: value / maximum for index, (_, value) in enumerate(values)})
        self.update()

    def clear(self):
        self.set_data(())

    def paintEvent(self, event):
        if not self.values:
            return
        painter = QPainter(self)
        palette = self.palette()
        metrics = painter.fontMetrics()
        line = metrics.lineSpacing()
        column = self.width() / len(self.values)
        top, bottom = line + 4, self.height() - line - 5
        for index, (day, value) in enumerate(self.values):
            x = index * column
            height = max(1, (bottom - top - line) * self.bars.value(index))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(palette.color(QPalette.ColorRole.Highlight))
            painter.drawRoundedRect(QRectF(x + 6, bottom - height, column - 12, height), 2, 2)
            painter.setPen(palette.color(QPalette.ColorRole.Text))
            painter.drawText(
                QRectF(x, bottom - height - line, column, line),
                Qt.AlignmentFlag.AlignCenter,
                short_duration(value),
            )
            painter.drawText(
                QRectF(x, bottom + 4, column, line),
                Qt.AlignmentFlag.AlignCenter,
                day.strftime("%m/%d"),
            )


class UsageReview(QWidget):
    edit_requested = Signal()

    def __init__(self, *, website=False):
        super().__init__()
        self.website = website
        self.expanded = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.total = rolling_label()
        self.total.setObjectName("screenTimeTotal")
        font = self.total.font()
        font.setPointSizeF(font.pointSizeF() * 2)
        font.setBold(True)
        self.total.setFont(font)
        layout.addWidget(self.total)
        self.scope = text_label(
            "This PC · Website time is included in browser app time; do not add it to app time."
            if website
            else "This PC · Recorded foreground app time"
        )
        self.device_toggle = action("Usage by device")
        self.device_toggle.setCheckable(True)
        scope_line = QHBoxLayout()
        scope_line.addWidget(self.scope, 1)
        scope_line.addWidget(self.device_toggle, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(scope_line)
        self.devices = quiet_table(
            "Website time by device" if website else "App time by device",
            ["Device", "Recorded time", "Reporting timezone"],
        )
        self.devices.hide()
        self.devices.setMinimumHeight(0)
        self.device_toggle.toggled.connect(self.devices.setVisible)
        layout.addWidget(self.devices)
        self.week = UsageTrend()
        layout.addWidget(text_label("Last 7 days ending on selected date"))
        layout.addWidget(self.week)
        tools = QHBoxLayout()
        tools.addWidget(text_label("Group by"))
        self.group = WheelSafeComboBox()
        self.group.addItems(["Website" if website else "App", "Category"])
        self.group.setAccessibleName("Website grouping" if website else "App grouping")
        tools.addWidget(self.group)
        tools.addStretch()
        self.filter = QLineEdit()
        self.filter.setMaxLength(253 if website else 160)
        self.filter.setPlaceholderText(
            "Find a website or category" if website else "Find an app or category"
        )
        self.filter.setAccessibleName("Filter website review" if website else "Filter app review")
        tools.addWidget(self.filter, 1)
        layout.addLayout(tools)
        self.tables = QStackedWidget()
        self.items = quiet_table(
            "Site totals" if website else "Top apps and categories",
            ["Website" if website else "App", "Category", "Recorded time"],
        )
        self.categories = quiet_table(
            "Site category totals" if website else "Category totals", ["Category", "Recorded time"]
        )
        for table in (self.items, self.categories):
            self.tables.addWidget(table)
        self.items.cellActivated.connect(lambda *_: self.edit_requested.emit())
        layout.addWidget(self.tables)
        self.empty = text_label("No recorded usage for these dates.")
        layout.addWidget(self.empty)
        footer = QHBoxLayout()
        self.footer = footer
        self.show_all = action("Show all websites" if website else "Show all apps", self.expand)
        footer.addWidget(self.show_all)
        self.count = text_label()
        footer.addWidget(self.count, 1)
        self.edit = action(
            "Edit selected website" if website else "Edit selected app", self.edit_requested.emit
        )
        footer.addWidget(self.edit)
        layout.addLayout(footer)
        self.group.currentIndexChanged.connect(self.change_group)
        layout.addStretch()

    def change_group(self, index):
        self.tables.setCurrentIndex(index)
        self.expanded = False
        self.edit.setVisible(index == 0)
        self.update_rows()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "items"):
            self.update_rows()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "footer"):
            needed = self.show_all.sizeHint().width() + self.edit.sizeHint().width() + 140
            self.footer.setDirection(
                QBoxLayout.Direction.TopToBottom
                if self.width() < needed
                else QBoxLayout.Direction.LeftToRight
            )

    def expand(self):
        self.expanded = True
        self.update_rows()

    def update_rows(self):
        table = self.tables.currentWidget()
        count = table.rowCount()
        visible = count if self.expanded else min(5, count)
        for row in range(count):
            table.setRowHidden(row, row >= visible)
        row_height = max(36, self.fontMetrics().lineSpacing() * 2 + 4)
        self.devices.verticalHeader().setDefaultSectionSize(row_height)
        self.devices.setFixedHeight(
            self.devices.horizontalHeader().sizeHint().height()
            + min(6, self.devices.rowCount()) * row_height
            + 4
        )
        table.verticalHeader().setDefaultSectionSize(row_height)
        height = table.horizontalHeader().sizeHint().height() + min(10, visible) * row_height + 4
        self.tables.setFixedHeight(max(1, height) if count else 0)
        table.setMinimumHeight(0)
        self.empty.setVisible(count == 0)
        self.show_all.setVisible(count > 5 and not self.expanded)
        self.edit.setEnabled(self.items.rowCount() > 0)
        self.count.setText(
            f"{visible} of {count} · total includes all matching items" if count else ""
        )

    def clear(self):
        clear_table(self.items)
        clear_table(self.categories)
        clear_table(self.devices)
        self.scope.clear()
        self.total.clear()
        self.week.clear()
        self.update_rows()


class DayTimelineCanvas(QWidget):
    """Two parallel interval lanes with gaps, names and selectable exact detail."""

    interval_selected = Signal(int)
    colors_changed = Signal()

    def __init__(self):
        super().__init__()
        self.intervals = ()
        self.lower = self.upper = None
        self.hit_boxes = []
        self.sweep = Tween(self)
        self.selected = -1
        self.zoomed = False
        self.partial = False
        self.sources = ()
        self.source_labels = {}
        self.marks = ()
        self.overlap_devices = False
        self._hover_position = self._hover_global_position = None
        self.setMouseTracking(True)
        self.setMinimumHeight(170)
        self.setMinimumWidth(0)
        self.setAccessibleName("Day timeline: Apps and Websites in separate lanes")

    def set_data(
        self,
        lower,
        upper,
        intervals,
        *,
        partial=False,
        sources=None,
        source_labels=None,
        marks=(),
    ):
        """``marks`` are (source, "unlock" or "switch", app name, time) on the Apps lanes."""
        intervals = tuple(intervals)
        marks = tuple(marks)
        sources = tuple(sources) if sources is not None else ("",) * len(intervals)
        if len(sources) != len(intervals):
            raise ValueError("Timeline intervals require matching source identities")
        source_labels = dict(source_labels or {})
        changed = (lower, upper, intervals, partial, sources, source_labels, marks) != (
            self.lower,
            self.upper,
            self.intervals,
            self.partial,
            self.sources,
            self.source_labels,
            self.marks,
        )
        hover = self._hover_position, self._hover_global_position
        # Another day, or the first records of this one; a live update just extends the bars.
        arrives = bool(intervals) and (lower != self.lower or not self.intervals)
        if changed:
            self.hide_hover()
        self.lower, self.upper = lower, upper
        self.intervals = intervals
        self.partial = partial
        self.sources, self.source_labels = sources, source_labels
        self.marks = marks
        self.selected = -1
        self.setAccessibleDescription(
            "\n".join(
                f"{self.source_labels.get(source, 'This PC')} · {kind}: {name}, {start.isoformat()} to {end.isoformat()}"
                for source, (kind, name, start, end) in zip(
                    self.sources, self.intervals, strict=True
                )
            )
        )
        self.update_height()
        if changed and hover[0] is not None and self.isVisible():
            self.show_hover(*hover)
        if arrives:
            self.sweep.play()
        self.update()

    def clear(self):
        self.hide_hover()
        self.sweep.finish()
        self.lower = self.upper = None
        self.intervals = ()
        self.sources = ()
        self.source_labels = {}
        self.marks = ()
        self.hit_boxes = []
        self.selected = -1
        self.setAccessibleDescription("")
        self.update_height()
        self.update()

    def device_order(self):
        return tuple(self.source_labels) or tuple(dict.fromkeys(self.sources)) or ("",)

    def lane_definitions(self):
        devices = self.device_order()
        if self.overlap_devices:
            return [(None, kind, kind) for kind in ("Apps", "Websites")]
        return [
            (
                source,
                kind,
                f"{self.source_labels.get(source, source)} · {kind}" if len(devices) > 1 else kind,
            )
            for source in devices
            for kind in ("Apps", "Websites")
        ]

    def update_height(self):
        line = self.fontMetrics().lineSpacing()
        self.setFixedHeight(max(170, line * 2 + len(self.lane_definitions()) * (line * 3 + 12) + 8))

    def set_overlap_devices(self, enabled):
        self.hide_hover()
        self.overlap_devices = enabled
        self.update_height()
        self.update()

    def device_color(self, source):
        color = self.palette().color(QPalette.ColorRole.Highlight)
        if source:
            hue = int.from_bytes(sha256(source.encode()).digest()[:2], "big") % 360
            dark = self.palette().color(QPalette.ColorRole.Window).lightness() < 128
            color = QColor.fromHsv(hue, 110 if dark else 180, 240 if dark else 130)
        return color

    @staticmethod
    def bar_ink(color, background):
        alpha = color.alphaF()
        channels = [
            (front * alpha + back * (1 - alpha)) / 255
            for front, back in zip(color.getRgb()[:3], background.getRgb()[:3], strict=True)
        ]
        linear = [
            value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
            for value in channels
        ]
        luminance = sum(
            value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True)
        )
        return Qt.GlobalColor.black if luminance > 0.179 else Qt.GlobalColor.white

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "sources"):
            self.update_height()
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "source_labels"):
            self.colors_changed.emit()
            self.update()

    def plot_geometry(self):
        """Share the exact UTC scale between painting and pointer inspection."""
        label_width = max(
            self.fontMetrics().horizontalAdvance(label) for _, _, label in self.lane_definitions()
        )
        left = min(label_width + 12, max(72, int(self.width() * 0.3)))
        width = max(1, self.width() - left - 8)
        lower, upper = self.lower, self.upper
        if lower and upper and self.zoomed and self.intervals:
            lower = max(lower, min(item[2] for item in self.intervals) - timedelta(minutes=5))
            upper = min(upper, max(item[3] for item in self.intervals) + timedelta(minutes=5))
        return left, width, lower, upper

    def set_zoomed(self, zoomed):
        self.hide_hover()
        self.zoomed = zoomed
        self.update()

    def hover_details(self, position):
        left, width, lower, upper = self.plot_geometry()
        if not lower or not upper or not left <= position.x() <= left + width:
            return ""
        span = (upper - lower).total_seconds()
        # The right edge still belongs to the displayed day, not the next one.
        seconds = min(int((position.x() - left) / width * span), max(0, int(span) - 1))
        stamp = lower + timedelta(seconds=seconds)
        local = stamp.astimezone(getattr(self, "display_zone", lower.tzinfo))
        lines = [local.isoformat(timespec="seconds")]
        devices = self.device_order()
        if len(devices) > 1:
            active = {
                source
                for source, (_, _, start, end) in zip(self.sources, self.intervals, strict=True)
                if start <= stamp < end
            }
            devices = tuple(sorted(devices, key=lambda source: source not in active))
        # Marks are thinner than a pointer, so include those within a few pixels.
        reach = timedelta(seconds=max(1, span / width * 4))
        nearby = [mark for mark in self.marks if abs(mark[3] - stamp) <= reach]
        for source in devices[:8]:
            if self.source_labels:
                lines.append(self.source_labels.get(source, source))
            events = sorted((mark for mark in nearby if mark[0] == source), key=lambda m: m[3])
            for _, event, name, at in events[:3]:
                at = at.astimezone(getattr(self, "display_zone", lower.tzinfo))
                lines.append(
                    f"{at:%H:%M:%S} " + ("Unlocked" if event == "unlock" else f"Switched to {name}")
                )
            if len(events) > 3:
                lines.append(f"{len(events) - 3} more events nearby")
            for kind in ("Apps", "Websites"):
                names = list(
                    dict.fromkeys(
                        name
                        for item_source, (item_kind, name, start, end) in zip(
                            self.sources, self.intervals, strict=True
                        )
                        if item_source == source and item_kind == kind and start <= stamp < end
                    )
                )
                value = ", ".join(names[:5]) if names else "No recorded interval"
                if len(names) > 5:
                    value += f" (+{len(names) - 5} more)"
                lines.append(f"{kind}: {value}")
        if len(devices) > 8:
            lines.append(f"{len(devices) - 8} more devices; see the interval table.")
        if self.partial:
            lines.append("Loaded intervals only; load more for additional history.")
        return "\n".join(lines)

    def show_hover(self, position, global_position):
        detail = self.hover_details(position)
        if detail:
            self._hover_position, self._hover_global_position = position, global_position
            # Usage aliases/hostnames are untrusted; never interpret them as markup.
            markup = "<qt>" + escape(detail).replace("\n", "<br>") + "</qt>"
            QToolTip.showText(global_position, markup, self, self.rect())
        else:
            self.hide_hover()

    def hide_hover(self):
        owned = self._hover_position is not None
        self._hover_position = self._hover_global_position = None
        if owned:
            QToolTip.hideText()
            # Qt's hideText normally waits briefly. Privacy/lock clearing must
            # remove our native popup immediately, without that linger period.
            if QToolTip.isVisible():
                for widget in QApplication.topLevelWidgets():
                    if widget.windowType() == Qt.WindowType.ToolTip:
                        if isinstance(widget, QLabel):
                            widget.clear()
                        widget.hide()

    def mouseMoveEvent(self, event):
        self.show_hover(event.position(), event.globalPosition().toPoint())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hide_hover()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.hide_hover()
        super().hideEvent(event)

    def resizeEvent(self, event):
        self.hide_hover()
        super().resizeEvent(event)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            self.show_hover(event.pos(), event.globalPos())
            event.accept()
            return True
        return super().event(event)

    def paintEvent(self, event):
        self.hit_boxes = []
        if not self.lower or not self.upper:
            return
        painter = QPainter(self)
        palette = self.palette()
        line = painter.fontMetrics().lineSpacing()
        left, width, lower, upper = self.plot_geometry()
        span = max(1, (upper - lower).total_seconds())
        grouped = {}
        for index, (source, interval) in enumerate(zip(self.sources, self.intervals, strict=True)):
            key = (None if self.overlap_devices else source, interval[0])
            grouped.setdefault(key, []).append(index)
        devices = self.device_order()
        for lane, (source, kind, label) in enumerate(self.lane_definitions()):
            top = line * 2 + lane * (line * 3 + 12)
            painter.setPen(palette.color(QPalette.ColorRole.Text))
            painter.drawText(
                QRectF(0, top, left - 6, line * 2),
                Qt.AlignmentFlag.AlignVCenter,
                painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(left - 6)),
            )
            track = palette.color(QPalette.ColorRole.Window)
            track = track.lighter(120) if track.lightness() < 128 else track.darker(105)
            painter.fillRect(QRectF(left, top, width, line * 2), track)
            painter.save()
            if self.sweep.active:
                # Only the picture is revealed; every bar can be selected from the start.
                painter.setClipRect(QRectF(0, 0, left + width * self.sweep.progress, self.height()))
            for index in sorted(grouped.get((source, kind), ()), key=lambda i: i == self.selected):
                _, name, start, end = self.intervals[index]
                # UTC fractions preserve real gaps and 23/25-hour days.
                x = left + (start - lower).total_seconds() / span * width
                length = max(2, (end - start).total_seconds() / span * width)
                offset = (
                    (devices.index(self.sources[index]) * min(4, line / max(1, len(devices))))
                    if self.overlap_devices
                    else 0
                )
                rect = QRectF(x, top + offset, length, line * 2 - offset)
                color = self.device_color(self.sources[index])
                if index != self.selected:
                    color.setAlpha(230)
                painter.fillRect(rect, color)
                if index == self.selected:
                    painter.setPen(self.bar_ink(color, track))
                    painter.drawRect(rect)
                if length > painter.fontMetrics().horizontalAdvance(name) + 8:
                    painter.setPen(self.bar_ink(color, track))
                    painter.drawText(
                        rect.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, name
                    )
                self.hit_boxes.append((rect, index))
            if kind == "Apps":
                self.paint_marks(painter, source, left, width, lower, span, top, line * 2)
            painter.restore()
        painter.setPen(palette.color(QPalette.ColorRole.Text))
        for fraction in (0, 0.25, 0.5, 0.75, 1):
            stamp = datetime.fromtimestamp(
                lower.timestamp() + span * fraction,
                getattr(self, "display_zone", self.lower.tzinfo),
            )
            caption = stamp.strftime("%H:%M")
            painter.drawText(
                QRectF(min(self.width() - 50, left + width * fraction - 25), 0, 50, line * 2),
                Qt.AlignmentFlag.AlignCenter,
                caption,
            )

    def paint_marks(self, painter, source, left, width, lower, span, top, height):
        """Keep marks outside the bars, where they stay visible against any device color."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().color(QPalette.ColorRole.Text))
        for mark_source, event, _, at in self.marks:
            if source is not None and mark_source != source:
                continue
            x = left + (at - lower).total_seconds() / span * width
            if not left <= x <= left + width:
                continue
            if event == "unlock":
                painter.drawPolygon(
                    QPolygonF([QPointF(x - 4, top - 7), QPointF(x + 4, top - 7), QPointF(x, top)])
                )
            else:
                painter.drawRect(QRectF(x - 0.5, top + height + 1, 1, 5))
        painter.restore()

    def mousePressEvent(self, event):
        for rect, index in reversed(self.hit_boxes):
            if rect.contains(event.position()):
                self.selected = index
                self.interval_selected.emit(index)
                self.update()
                break
        super().mousePressEvent(event)
