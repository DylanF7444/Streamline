"""A full-day, device-attributed time axis sharing the replay's UTC cursor."""

from bisect import bisect_right
from datetime import timedelta
from html import escape
from zoneinfo import ZoneInfo

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPalette, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QToolTip, QWidget

from personal_hub.ui.desktop.motion import MOVE_MS, STANDARD, Tween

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
GLOW = 36


class ReplayTimeline(QWidget):
    """Lanes are drawn once into a picture; playback only moves what lies over it."""

    seek = Signal(int)
    drag_finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.projection = None
        self.cursor = None
        self.lanes = ()
        self.labels = {}
        self.identify = lambda record: (record.label, None)
        self.hits = []
        self.playing = False
        self.dragging = False
        self.shown = None  # Seconds at which the playhead is drawn; it may still be gliding.
        self._glide_from = 0.0
        self.glide = Tween(self, duration=MOVE_MS, curve=STANDARD)
        self.reveal = Tween(self)
        self._pointer = None
        self._layer = self._layer_key = None
        self._bands = ()
        self._hours = ()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Day timeline by device and source")
        self.setAccessibleDescription(
            "Click or drag to scrub. Left and right move one minute; Page Up and Down move "
            "one hour; Home and End select the day boundaries. Exact records are listed below."
        )
        self._size()

    def set_projection(self, projection, device_label, identify=None):
        arrives = self.projection is None or (self.projection.day, self.projection.timezone) != (
            projection.day,
            projection.timezone,
        )
        self.projection = projection
        self.labels = {r.device_id: device_label(r.device_id) for r in projection.timed_items}
        self.identify = identify or (lambda record: (record.label, None))
        lanes = {}
        for record in projection.timed_items:
            if record.kind in KINDS:
                lanes.setdefault((record.device_id, record.kind), []).append(record)
        self.lanes = tuple(sorted(lanes.items(), key=lambda row: (row[0][0] or "", row[0][1])))
        self._size()
        self.hits.clear()
        self._layer = None
        if arrives:
            # Another day starts at its own beginning instead of gliding from the last one.
            self.glide.finish()
            self.shown = None
            if self.lanes:
                self.reveal.play()
        self.update()

    def set_cursor(self, cursor):
        """Move the playhead. A jump glides there; the cursor itself is exact at once."""

        self.cursor = cursor
        seconds = (cursor - self.projection.lower).total_seconds() if self.projection else 0.0
        previous = self._shown_seconds()
        if self.shown is None or self.playing or self.dragging:
            self.glide.finish()
        elif seconds != self.shown:
            self._glide_from = previous
            self.glide.play()
        self.shown = seconds
        self.update()

    def _shown_seconds(self):
        if self.shown is None:
            return 0.0
        return self._glide_from + (self.shown - self._glide_from) * self.glide.progress

    def set_playing(self, playing):
        if playing != self.playing:
            self.playing = playing
            self.update()

    def clear(self):
        self.projection, self.cursor = None, None
        self.playing = self.dragging = False
        self.glide.finish()
        self.reveal.finish()
        self.shown = self._pointer = None
        self._layer, self._bands = None, ()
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
        if hasattr(self, "_layer") and event.type() in {
            QEvent.Type.FontChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        }:
            self._layer = None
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

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.MouseButton.LeftButton:
            self.dragging = False
            self.drag_finished.emit()
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        self._point_at(None)
        super().leaveEvent(event)

    def _point_at(self, x):
        left, width = self.plot_bounds()
        pointer = x if x is not None and left <= x <= left + width else None
        if pointer != self._pointer:
            self._pointer = pointer
            self.update()

    def mouseMoveEvent(self, event):
        dragged = self.projection and event.buttons() & Qt.MouseButton.LeftButton
        self._point_at(None if dragged else event.position().x())
        if dragged:
            self.dragging = True
            self.seek.emit(self.seconds_at(event.position().x()))
            QToolTip.hideText()
        else:
            records = [r for rect, r in self.hits if rect.contains(event.position())]
            if records:
                zone = ZoneInfo(self.projection.timezone)
                text = "\n".join(
                    f"{self.identify(r)[0]} · {self.labels[r.device_id]} · {r.precision}\n"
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

    def _draw_layer(self):
        """Everything that stays the same while the cursor moves."""

        ratio = self.devicePixelRatioF()
        layer = QPixmap(self.size() * ratio)
        layer.setDevicePixelRatio(ratio)
        layer.fill(Qt.GlobalColor.transparent)
        painter = QPainter(layer)
        painter.setFont(self.font())
        palette = self.palette()
        painter.fillRect(self.rect(), palette.brush(QPalette.ColorRole.Base))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.hits, bands, hours = [], [], []
        left, width = self.plot_bounds()
        length = (self.projection.upper - self.projection.lower).total_seconds()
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
            hours.append(QRectF(x - advance / 2 - 1, 0, advance + 2, top - 6))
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
        hours.append(QRectF(left + width + 7 - advance, 0, advance + 2, top - 6))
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
            band = []
            for record in records:
                start = record.end if kind == "steps" else record.start
                x = left + (start - self.projection.lower).total_seconds() / length * width
                end = record.end or record.start
                end_x = left + (end - self.projection.lower).total_seconds() / length * width
                rect = QRectF(x, y + 2, max(3, end_x - x), lane - 4)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(rect, 3, 3)
                if rect.width() > 21:
                    name, icon = self.identify(record)
                    text = rect.adjusted(4, 0, -3, 0)
                    if icon is not None:
                        side = min(16, int(rect.height()) - 2)
                        icon.paint(
                            painter,
                            QRect(
                                int(rect.left()) + 3, int(rect.center().y() - side / 2), side, side
                            ),
                        )
                        text.setLeft(text.left() + side + 3)
                    if text.width() > 38:
                        painter.setPen(QColor("#111827"))
                        painter.drawText(
                            text,
                            Qt.AlignmentFlag.AlignVCenter,
                            painter.fontMetrics().elidedText(
                                name, Qt.TextElideMode.ElideRight, int(text.width())
                            ),
                        )
                self.hits.append((rect, record))
                if kind != "steps" and record.end is not None:
                    band.append((x, rect))
            band.sort(key=lambda item: item[0])
            bands.append(([x for x, _ in band], [rect for _, rect in band]))
        painter.end()
        self._bands, self._hours = tuple(bands), tuple(hours)
        return layer

    def paintEvent(self, event):
        painter = QPainter(self)
        palette = self.palette()
        if (
            not self.projection
            or (length := (self.projection.upper - self.projection.lower).total_seconds()) <= 0
        ):
            self.hits = []
            painter.fillRect(self.rect(), palette.brush(QPalette.ColorRole.Base))
            return
        key = self.size(), self.devicePixelRatioF()
        if self._layer is None or key != self._layer_key:
            self._layer, self._layer_key = self._draw_layer(), key
        left, width = self.plot_bounds()
        top = self.lane_top()
        self._draw_day(painter, left, width, top, length)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.shown is not None:
            self._draw_playhead(painter, left, width, top, length)
        if self._pointer is not None and not self.dragging:
            pen = QPen(palette.color(QPalette.ColorRole.Text), 1, Qt.PenStyle.DotLine)
            painter.setPen(pen)
            painter.drawLine(QPointF(self._pointer, top - 4), QPointF(self._pointer, self.height()))
            self._draw_time(painter, self._pointer, self.seconds_at(self._pointer), strong=False)
        if self.hasFocus():
            painter.setPen(QPen(palette.color(QPalette.ColorRole.Highlight), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))

    def _draw_day(self, painter, left, width, top, length):
        """The cached day, without painting over it: the page behind owns the background."""

        times = [
            self._time_area(x)
            for x in (
                None if self.shown is None else left + self._shown_seconds() / length * width,
                None if self.dragging else self._pointer,
            )
            if x is not None
        ]
        # Half an hour label beside a time would read as another time.
        hidden = [
            hour.toAlignedRect() for hour in self._hours if any(hour.intersects(t) for t in times)
        ]
        header = QRegion(0, 0, self.width(), top)
        for area in hidden:
            header -= QRegion(area)
        painter.save()
        painter.setClipRegion(header)
        painter.drawPixmap(0, 0, self._layer)
        end = left + width * self.reveal.progress if self.reveal.active else self.width()
        seconds = 0 if self.shown is None else self._shown_seconds()
        reached = end
        if 0 < seconds < length and not getattr(self.window(), "high_contrast", False):
            reached = min(end, left + seconds / length * width)
        height = self.height() - top
        painter.setClipRect(QRectF(0, top, reached, height))
        painter.drawPixmap(0, 0, self._layer)
        if reached < end:
            # Hours still ahead step back, so progress through the day shows at a glance.
            painter.setClipRect(QRectF(reached, top, end - reached, height))
            painter.setOpacity(0.42)
            painter.drawPixmap(0, 0, self._layer)
        painter.restore()

    def _time_area(self, x):
        wide = self.fontMetrics().horizontalAdvance("00:00") + 12
        return QRectF(
            min(max(0, x - wide / 2), self.width() - wide), 0.5, wide, self.lane_top() - 7
        )

    def _draw_playhead(self, painter, left, width, top, length):
        palette = self.palette()
        text = palette.color(QPalette.ColorRole.Text)
        seconds = self._shown_seconds()
        x = left + seconds / length * width
        bottom = self.height()
        if self.playing:
            accent = palette.color(QPalette.ColorRole.Highlight)
            glow = QLinearGradient(x - GLOW, 0, x, 0)
            for stop, alpha in ((0, 0), (1, 90)):
                accent.setAlpha(alpha)
                glow.setColorAt(stop, accent)
            start = max(left, x - GLOW)
            painter.fillRect(QRectF(start, top, x - start, bottom - top), glow)
        painter.setPen(QPen(text, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for starts, rects in self._bands:
            # Records may overlap on one lane; a few starts back are enough to find them.
            index = bisect_right(starts, x)
            for rect in rects[max(0, index - 4) : index]:
                if rect.left() <= x < rect.right():
                    painter.drawRoundedRect(rect.adjusted(0.5, -0.5, -0.5, 0.5), 3.5, 3.5)
        painter.setPen(QPen(text, 2))
        painter.drawLine(QPointF(x, top - 5), QPointF(x, bottom))
        self._draw_time(painter, x, seconds, strong=True)

    def _draw_time(self, painter, x, seconds, *, strong):
        palette = self.palette()
        when = self.projection.lower + timedelta(seconds=seconds)
        ends = seconds >= (self.projection.upper - self.projection.lower).total_seconds()
        caption = (
            "24:00" if ends else f"{when.astimezone(ZoneInfo(self.projection.timezone)):%H:%M}"
        )
        area = self._time_area(x)
        text = palette.color(QPalette.ColorRole.Text)
        back = QColor("#111418" if text.lightness() > 128 else "#ffffff")
        painter.setPen(QPen(text, 1))
        painter.setBrush(text if strong else back)
        painter.drawRoundedRect(area, 5, 5)
        painter.setPen(back if strong else text)
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, caption)
