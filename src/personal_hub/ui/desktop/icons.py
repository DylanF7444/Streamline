"""Small native line icons that do not depend on a symbol font or remote assets."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QIconEngine, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class _LineIcon(QIconEngine):
    def __init__(self, name: str, color: str, selected_color: str) -> None:
        super().__init__()
        self.name = name
        self.color = color
        self.selected_color = selected_color

    def clone(self) -> _LineIcon:
        return _LineIcon(self.name, self.color, self.selected_color)

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(rect.width(), rect.height())
        painter.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
        painter.scale(side / 24, side / 24)
        color = QColor(self.selected_color if state == QIcon.State.On else self.color)
        if mode == QIcon.Mode.Disabled:
            color.setAlpha(130)
        painter.setPen(
            QPen(
                color,
                1.7,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)

        def line(*points: tuple[float, float]) -> None:
            path = QPainterPath(QPointF(*points[0]))
            for point in points[1:]:
                path.lineTo(QPointF(*point))
            painter.drawPath(path)

        if self.name == "Home":
            line(
                (3, 10),
                (12, 3),
                (21, 10),
                (21, 21),
                (15, 21),
                (15, 14),
                (9, 14),
                (9, 21),
                (3, 21),
                (3, 10),
            )
        elif self.name == "Calendar":
            painter.drawRoundedRect(QRectF(3, 5, 18, 16), 2, 2)
            line((3, 10), (21, 10))
            line((8, 3), (8, 7))
            line((16, 3), (16, 7))
            for x in (8, 13, 18):
                painter.drawPoint(QPointF(x, 15))
        elif self.name in {"Tasks", "check"}:
            line((3, 7), (5, 9), (8, 5))
            line((11, 7), (21, 7))
            line((3, 16), (5, 18), (8, 14))
            line((11, 16), (21, 16))
        elif self.name == "News":
            painter.drawRoundedRect(QRectF(4, 3, 16, 18), 2, 2)
            line((8, 7), (16, 7))
            line((8, 12), (16, 12))
            line((8, 17), (13, 17))
        elif self.name == "Watchlists":
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            painter.drawEllipse(QRectF(7, 7, 10, 10))
            line((12, 12), (20, 4))
        elif self.name == "Inbox":
            line(
                (3, 15),
                (6, 5),
                (18, 5),
                (21, 15),
                (21, 21),
                (3, 21),
                (3, 15),
                (8, 15),
                (10, 18),
                (14, 18),
                (16, 15),
                (21, 15),
            )
        elif self.name == "Sources":
            painter.drawRoundedRect(QRectF(7, 7, 10, 10), 2, 2)
            line((10, 3), (10, 7))
            line((14, 3), (14, 7))
            line((12, 17), (12, 22))
        elif self.name == "Settings":
            for y, x in ((6, 9), (12, 16), (18, 7)):
                line((3, y), (x - 2, y))
                line((x + 2, y), (21, y))
                painter.drawEllipse(QRectF(x - 2, y - 2, 4, 4))
        elif self.name == "Activity":
            line((3, 13), (7, 13), (10, 5), (14, 20), (17, 10), (21, 10))
        elif self.name == "Summary":
            painter.drawEllipse(QRectF(8, 8, 8, 8))
            for x, y in ((0, 1), (0.71, 0.71), (1, 0), (0.71, -0.71)):
                line((12 + 7 * x, 12 + 7 * y), (12 + 9.5 * x, 12 + 9.5 * y))
                line((12 - 7 * x, 12 - 7 * y), (12 - 9.5 * x, 12 - 9.5 * y))
        elif self.name == "Weekly review":
            painter.drawRoundedRect(QRectF(3, 5, 18, 16), 2, 2)
            line((3, 10), (21, 10))
            line((8, 3), (8, 7))
            line((16, 3), (16, 7))
            line((8.5, 15.5), (11, 18), (15.5, 13))
        elif self.name in {"Reflection", "edit"}:
            line((4, 20), (5, 15.5), (16, 4.5), (19.5, 8), (8.5, 19), (4, 20))
            line((13.5, 7), (17, 10.5))
        elif self.name in {"Metrics", "chart"}:
            line((3, 21), (21, 21))
            for x, top in ((5, 13), (10.5, 8), (16, 4)):
                line((x, 21), (x, top), (x + 3, top), (x + 3, 21))
        elif self.name in {"Screen time", "pc"}:
            painter.drawRoundedRect(QRectF(3, 4, 18, 12), 2, 2)
            line((12, 16), (12, 20))
            line((8, 20), (16, 20))
        elif self.name == "phone":
            painter.drawRoundedRect(QRectF(7, 2.5, 10, 19), 2.5, 2.5)
            line((11, 18.5), (13, 18.5))
        elif self.name in {"Devices", "devices"}:
            line((13, 16), (3, 16), (3, 4), (19, 4), (19, 7))
            line((7, 20), (12, 20))
            painter.drawRoundedRect(QRectF(15, 10, 6.5, 11), 1.5, 1.5)
        elif self.name in {"Listening history", "headphones"}:
            path = QPainterPath(QPointF(4, 17))
            path.lineTo(4, 12)
            path.cubicTo(4, 1.5, 20, 1.5, 20, 12)
            path.lineTo(20, 17)
            painter.drawPath(path)
            painter.drawRoundedRect(QRectF(4, 13.5, 4, 7), 1.5, 1.5)
            painter.drawRoundedRect(QRectF(16, 13.5, 4, 7), 1.5, 1.5)
        elif self.name in {"Travel history", "route"}:
            painter.drawEllipse(QRectF(3.5, 15.5, 5, 5))
            painter.drawEllipse(QRectF(15.5, 3.5, 5, 5))
            path = QPainterPath(QPointF(8.5, 18))
            path.lineTo(15, 18)
            path.cubicTo(20.5, 18, 20.5, 12, 15, 12)
            path.lineTo(9, 12)
            path.cubicTo(3.5, 12, 3.5, 6, 9, 6)
            path.lineTo(15.5, 6)
            painter.drawPath(path)
        elif self.name in {"Sync", "sync"}:
            line((4, 9), (19, 9), (15, 5))
            line((20, 15), (5, 15), (9, 19))
        elif self.name in {"website", "globe"}:
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            painter.drawEllipse(QRectF(8, 3, 8, 18))
            line((3, 12), (21, 12))
        elif self.name == "apps":
            for x in (4, 13.5):
                for y in (4, 13.5):
                    painter.drawRoundedRect(QRectF(x, y, 6.5, 6.5), 1.5, 1.5)
        elif self.name == "media":
            line((9, 18), (9, 5), (19, 3.5), (19, 16))
            painter.drawEllipse(QRectF(4, 15.5, 5, 5))
            painter.drawEllipse(QRectF(14, 13.5, 5, 5))
        elif self.name == "switch":
            line((4, 8), (20, 8), (16, 4))
            line((20, 16), (4, 16), (8, 20))
        elif self.name in {"unlock", "privacy"}:
            painter.drawRoundedRect(QRectF(5, 10.5, 14, 10.5), 2, 2)
            path = QPainterPath(QPointF(8, 10.5))
            path.lineTo(8, 7.5)
            path.cubicTo(8, 2, 16, 2, 16, 7.5)
            path.lineTo(16, 7.5 if self.name == "unlock" else 10.5)
            painter.drawPath(path)
        elif self.name == "steps":
            painter.drawEllipse(QRectF(5, 4, 5, 8.5))
            painter.drawEllipse(QRectF(5.7, 14.5, 3.6, 3.6))
            painter.drawEllipse(QRectF(14, 7, 5, 8.5))
            painter.drawEllipse(QRectF(14.7, 17.5, 3.6, 3.6))
        elif self.name == "time":
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            line((12, 7.5), (12, 12), (15.5, 14))
        elif self.name == "done":
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            line((8, 12.5), (11, 15.5), (16, 9))
        elif self.name == "progress":
            line((4, 17), (10, 11), (13, 14), (20, 7))
            line((15, 7), (20, 7), (20, 12))
        elif self.name == "alert":
            path = QPainterPath(QPointF(5, 17))
            path.cubicTo(8, 14, 5, 4, 12, 4)
            path.cubicTo(19, 4, 16, 14, 19, 17)
            path.closeSubpath()
            painter.drawPath(path)
            line((10.5, 20.5), (13.5, 20.5))
        elif self.name == "mail":
            painter.drawRoundedRect(QRectF(3, 5, 18, 14), 2, 2)
            line((4, 7), (12, 13), (20, 7))
        elif self.name == "chat":
            line((4, 4), (20, 4), (20, 16), (11, 16), (7, 20), (7, 16), (4, 16), (4, 4))
        elif self.name == "school":
            line((2, 9), (12, 4), (22, 9), (12, 14), (2, 9))
            line((6, 11.5), (6, 17), (12, 20), (18, 17), (18, 11.5))
        elif self.name == "storage":
            painter.drawEllipse(QRectF(4, 3, 16, 6))
            line((4, 6), (4, 18))
            line((20, 6), (20, 18))
            painter.drawArc(QRectF(4, 9, 16, 6), 180 * 16, 180 * 16)
            painter.drawArc(QRectF(4, 15, 16, 6), 180 * 16, 180 * 16)
        elif self.name == "appearance":
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            painter.setBrush(color)
            painter.drawPie(QRectF(3, 3, 18, 18), -90 * 16, 180 * 16)
        elif self.name == "price":
            line((3, 12), (12, 3), (21, 3), (21, 12), (12, 21), (3, 12))
            painter.drawEllipse(QRectF(15, 6, 3, 3))
        elif self.name == "folder":
            line((3, 19), (3, 5), (9, 5), (11, 8), (21, 8), (21, 19), (3, 19))
        elif self.name == "info":
            painter.drawEllipse(QRectF(3, 3, 18, 18))
            line((12, 11), (12, 16.5))
            line((12, 7.5), (12, 7.6))
        elif self.name in {"expand", "collapse"}:
            tip = 15 if self.name == "expand" else 9
            line((6, 24 - tip), (12, tip), (18, 24 - tip))
        elif self.name == "notes":
            painter.drawRoundedRect(QRectF(5, 3, 15, 18), 2, 2)
            line((3, 7), (7, 7))
            line((3, 12), (7, 12))
            line((3, 17), (7, 17))
            line((11, 8), (16, 8))
            line((11, 13), (16, 13))
        elif self.name == "Places":
            path = QPainterPath(QPointF(12, 22))
            path.cubicTo(0, 10, 5, 3, 12, 3)
            path.cubicTo(19, 3, 24, 10, 12, 22)
            painter.drawPath(path)
            painter.drawEllipse(QRectF(9, 7, 6, 6))
        elif self.name == "add":
            line((12, 4), (12, 20))
            line((4, 12), (20, 12))
        elif self.name == "refresh":
            painter.drawArc(QRectF(4, 4, 16, 16), 40 * 16, 285 * 16)
            line((21, 4), (20, 10), (14, 8))
        elif self.name == "undo":
            line((8, 4), (3, 9), (8, 14))
            path = QPainterPath(QPointF(3, 9))
            path.lineTo(14, 9)
            path.cubicTo(23, 9, 23, 21, 14, 21)
            painter.drawPath(path)
        else:
            painter.drawRoundedRect(QRectF(4, 4, 16, 16), 3, 3)
            line((8, 12), (11, 15), (17, 9))
        painter.restore()

    def pixmap(self, size, mode, state) -> QPixmap:
        pixmap = QPixmap(size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        self.paint(painter, QRect(0, 0, size.width(), size.height()), mode, state)
        painter.end()
        return pixmap


def paint_glyph(painter: QPainter, name: str, rect: QRect, color: QColor) -> None:
    """Draw a line icon in the caller's current palette color, so themes always match."""
    icon = _LineIcon(name, color.name(), color.name())
    painter.save()
    painter.setOpacity(painter.opacity() * color.alphaF())
    icon.paint(painter, rect, QIcon.Mode.Normal, QIcon.State.Off)
    painter.restore()


class Glyph(QWidget):
    """A small decorative line icon that follows the palette of its surroundings."""

    def __init__(self, name: str = "", size: int = 16, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.name = name
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_name(self, name: str) -> None:
        if name != self.name:
            self.name = name
            self.update()

    def paintEvent(self, event) -> None:
        if self.name:
            color = QColor(self.palette().color(self.foregroundRole()))
            color.setAlpha(190 if self.isEnabled() else 110)
            paint_glyph(QPainter(self), self.name, self.rect(), color)


def topic_glyph(*texts: str, default: str = "info") -> str:
    """The line glyph that fits a source, alert or message, from its own plain labels."""
    text = " ".join(texts).casefold()
    for name, words in (
        ("school", ("canvas",)),
        ("chat", ("slack", "chat", "teams")),
        ("mail", ("gmail", "mail", "outlook")),
        ("Calendar", ("calendar", "event", "ical")),
        ("Tasks", ("task", "reminder", "focus")),
        ("Watchlists", ("watch",)),
        ("News", ("feed", "news", "rss")),
        ("sync", ("sync", "relay")),
        ("Sources", ("source", "google", "microsoft", "provider")),
    ):
        if any(word in text for word in words):
            return name
    return default


def hub_icon(name: str, color: str = "#aeb7c7", selected_color: str | None = None) -> QIcon:
    if name.startswith("collection.calendar-view."):
        name = "Calendar"
    elif name.startswith("collection.task-list."):
        name = "Tasks"
    return QIcon(_LineIcon(name, color, selected_color or color))
