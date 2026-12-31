"""A full-day, device-attributed time axis sharing the replay's UTC cursor."""

from datetime import timedelta
from html import escape
from zoneinfo import ZoneInfo

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QToolTip, QWidget

KINDS = {
    "app_usage": ("Apps", "#72c9b5"),
    "phone_usage": ("Phone apps", "#72c9b5"),
    "site_usage": ("Websites", "#83b6ed"),
    "steps": ("Steps", "#e9ba78"),
    "playback": ("Media", "#d9a2e8"),
    "activity": ("Activity", "#a8cb79"),
    "calendar": ("Scheduled", "#98a6ed"),
}


MAXIMUM_LANE = 42


class ReplayTimeline(QWidget):
    seek = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.projection = None
        self.cursor = None
        self.lanes = ()
        self.labels = {}
        self.hits = []
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Day timeline by device and source")
        self.setAccessibleDescription(
            "Click or drag to scrub. Left and right move one minute; Page Up and Down move "
            "one hour; Home and End select the day boundaries. Exact records are listed below."
        )
        self._size()

    def set_projection(self, projection, device_label):
        self.projection = projection
        self.labels = {r.device_id: device_label(r.device_id) for r in projection.timed_items}
        lanes = {}
        for record in projection.timed_items:
            if record.kind in KINDS:
                lanes.setdefault((record.device_id, record.kind), []).append(record)
        self.lanes = tuple(sorted(lanes.items(), key=lambda row: (row[0][0] or "", row[0][1])))
        self._size()
        self.hits.clear()
        self.update()

    def set_cursor(self, cursor):
        self.cursor = cursor
        self.update()

    def clear(self):
        self.projection, self.cursor = None, None
        self.lanes, self.labels, self.hits = (), {}, []
        QToolTip.hideText()
        self.setToolTip("")
        self._size()
        self.update()

    def lane_top(self):
        return self.fontMetrics().height() + 12

    def lane_minimum(self):
        return self.fontMetrics().height() + 6

    def lane_height(self):
        room = (self.height() - self.lane_top()) / max(1, len(self.lanes))
        return min(MAXIMUM_LANE, max(self.lane_minimum(), room))

    def _size(self):
        lanes = max(2, len(self.lanes))
        self.setMinimumHeight(self.lane_top() + lanes * self.lane_minimum())

    def preferred_height(self):
        return self.lane_top() + max(2, len(self.lanes)) * MAXIMUM_LANE

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "lanes"):
            self._size()

    def plot_bounds(self):
        left = min(200, max(100, self.width() * 0.30))
        return left, max(1, self.width() - left - 12)

    def seconds_at(self, x):
        left, width = self.plot_bounds()
        seconds = (self.projection.upper - self.projection.lower).total_seconds()
        return round(min(1, max(0, (x - left) / width)) * seconds)

    def mousePressEvent(self, event):
        if self.projection and event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            self.seek.emit(self.seconds_at(event.position().x()))
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.projection and event.buttons() & Qt.MouseButton.LeftButton:
            self.seek.emit(self.seconds_at(event.position().x()))
            QToolTip.hideText()
        else:
            records = [r for rect, r in self.hits if rect.contains(event.position())]
            if records:
                zone = ZoneInfo(self.projection.timezone)
                text = "\n".join(
                    f"{r.label} · {self.labels[r.device_id]} · {r.precision}\n"
                    f"{r.start.astimezone(zone):%H:%M:%S %Z %z}"
                    + (f" – {r.end.astimezone(zone):%H:%M:%S %Z %z}" if r.end else "")
                    for r in records[:8]
                )
                QToolTip.showText(
                    event.globalPosition().toPoint(),
                    "<p>" + escape(text).replace("\n", "<br>") + "</p>",
                    self,
                )
            else:
                QToolTip.hideText()
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event):
        if not self.projection or self.cursor is None:
            return super().keyPressEvent(event)
        current = (self.cursor - self.projection.lower).total_seconds()
        length = (self.projection.upper - self.projection.lower).total_seconds()
        values = {
            Qt.Key.Key_Left: current - 60,
            Qt.Key.Key_Right: current + 60,
            Qt.Key.Key_PageUp: current - 3600,
            Qt.Key.Key_PageDown: current + 3600,
            Qt.Key.Key_Home: 0,
            Qt.Key.Key_End: length,
        }
        if event.key() in values:
            self.seek.emit(round(max(0, min(length, values[event.key()]))))
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.brush(QPalette.ColorRole.Base))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.hits = []
        if not self.projection:
            return
        left, width = self.plot_bounds()
        length = (self.projection.upper - self.projection.lower).total_seconds()
        if length <= 0:
            return
        zone = ZoneInfo(self.projection.timezone)
        top, lane = self.lane_top(), self.lane_height()
        advance = painter.fontMetrics().horizontalAdvance("00:00")
        # Wider steps at large text sizes; two labels never touch.
        step = next(
            (s for s in (7200, 14400, 21600) if s / length * width > advance * 1.4), int(length)
        )
        for second in range(0, int(length), step):
            x = left + second / length * width
            painter.setPen(palette.color(QPalette.ColorRole.Mid))
            painter.drawLine(int(x), top - 4, int(x), self.height())
            if x + advance * 1.6 > left + width:
                continue  # Leaves room for the day-end label, including 25-hour days.
            painter.setPen(palette.color(QPalette.ColorRole.Text))
            when = self.projection.lower + timedelta(seconds=second)
            painter.drawText(
                QRectF(x - advance, 0, advance * 2, top - 6),
                Qt.AlignmentFlag.AlignCenter,
                when.astimezone(zone).strftime("%H:%M"),
            )
        painter.setPen(palette.color(QPalette.ColorRole.Text))
        painter.drawText(
            QRectF(left, 0, width + 8, top - 6),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "24:00",
        )
        if not self.lanes:
            painter.drawText(
                QRectF(8, top, self.width() - 16, self.height() - top),
                Qt.AlignmentFlag.AlignCenter,
                "No timed records · gaps are unobserved",
            )
        for index, ((device, kind), records) in enumerate(self.lanes):
            y = top + index * lane
            title, color = KINDS[kind]
            painter.setPen(palette.color(QPalette.ColorRole.Text))
            label = f"{self.labels[device]} · {title}"
            painter.drawText(
                QRectF(4, y, left - 10, lane),
                Qt.AlignmentFlag.AlignVCenter,
                painter.fontMetrics().elidedText(
                    label, Qt.TextElideMode.ElideRight, int(left - 10)
                ),
            )
            for record in records:
                start = record.end if kind == "steps" else record.start
                x = left + (start - self.projection.lower).total_seconds() / length * width
                end = record.end or record.start
                end_x = left + (end - self.projection.lower).total_seconds() / length * width
                rect = QRectF(x, y + 2, max(3, end_x - x), lane - 4)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(rect, 3, 3)
                if rect.width() > 45:
                    painter.setPen(QColor("#111827"))
                    painter.drawText(
                        rect.adjusted(4, 0, -3, 0),
                        Qt.AlignmentFlag.AlignVCenter,
                        painter.fontMetrics().elidedText(
                            record.label, Qt.TextElideMode.ElideRight, int(rect.width() - 7)
                        ),
                    )
                self.hits.append((rect, record))
        if self.cursor is not None:
            x = left + (self.cursor - self.projection.lower).total_seconds() / length * width
            painter.setPen(QPen(palette.color(QPalette.ColorRole.Text), 2))
            painter.drawLine(int(x), top - 4, int(x), self.height())
        if self.hasFocus():
            painter.setPen(QPen(palette.color(QPalette.ColorRole.Highlight), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
