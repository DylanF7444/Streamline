"""Reusable animated pieces: selection indicators, list changes and rolling totals."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from functools import wraps

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QLabel,
    QListWidget,
    QStackedWidget,
    QStyle,
    QStyleOption,
    QTabBar,
    QTabWidget,
    QWidget,
)

from personal_hub.ui.desktop.motion import (
    MOTION,
    MOVE_MS,
    STANDARD,
    SurfaceTransition,
    Tween,
    on_screen,
    picture_of,
)

INDICATOR = 3


class SlidingIndicator(QWidget):
    """A short accent bar that slides to the selected item of its parent.

    ``locate`` returns the selected item's rectangle in the parent, or None. The bar keeps
    its place through resizing, scrolling and font changes without animating those.
    """

    def __init__(
        self, parent: QWidget, locate: Callable[[], QRect | None], *, vertical: bool = False
    ) -> None:
        super().__init__(parent)
        self.setObjectName("motionIndicator")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.locate = locate
        self.vertical = vertical
        self.tween = Tween(self, duration=MOVE_MS, curve=STANDARD, waits=False)
        self.tween.valueChanged.connect(self._move)
        self.tween.finished.connect(self.place)
        MOTION.settled.connect(self.place)
        self._from = self._to = QRectF()
        # Geometry events arrive before the parent has laid out its children again.
        self._replace = QTimer(self)
        self._replace.setSingleShot(True)
        self._replace.setInterval(0)
        self._replace.timeout.connect(self._keep_place)
        self.hide()
        self.watch(parent)

    def watch(self, widget: QWidget) -> None:
        """Keep the place when this widget, which holds the items, is laid out again."""
        widget.installEventFilter(self)

    def _keep_place(self) -> None:
        if self.tween.active:
            self._to = self._target() or self._to
        else:
            self.place()

    def _target(self) -> QRectF | None:
        area = self.locate()
        if area is None or area.isEmpty():
            return None
        if self.vertical:
            length = area.height() * 0.5
            return QRectF(area.left(), area.center().y() - length / 2 + 1, INDICATOR, length)
        length = max(16.0, area.width() - 24.0)
        return QRectF(
            area.center().x() - length / 2 + 0.5,
            area.bottom() - INDICATOR + 1,
            length,
            INDICATOR,
        )

    def place(self) -> None:
        """Show the bar at the selected item without motion."""

        target = self._target()
        if target is None:
            self.hide()
            return
        self._from = self._to = target
        self.setGeometry(target.toAlignedRect())
        self.show()
        self.raise_()

    def follow(self) -> None:
        """Slide to the selected item."""

        target = self._target()
        if target is None or self.isHidden():
            self.place()
            return
        if target == self._to:
            return
        start = QRectF(self.geometry())
        self.show()
        self.raise_()
        self._from, self._to = start, target
        if not self.tween.play():
            self.place()

    def _move(self, _value: float) -> None:
        # The leading edge arrives first, so the bar stretches in its direction of travel.
        lead = min(1.0, self.tween.progress * 1.35)
        trail = self.tween.progress**1.6
        start, end = self._from, self._to
        if self.vertical:
            down = end.top() >= start.top()
            top = start.top() + (end.top() - start.top()) * (trail if down else lead)
            bottom = start.bottom() + (end.bottom() - start.bottom()) * (lead if down else trail)
            area = QRectF(end.left(), top, INDICATOR, max(INDICATOR, bottom - top))
        else:
            forward = end.left() >= start.left()
            left = start.left() + (end.left() - start.left()) * (trail if forward else lead)
            right = start.right() + (end.right() - start.right()) * (lead if forward else trail)
            area = QRectF(left, end.top(), max(INDICATOR, right - left), INDICATOR)
        self.setGeometry(area.toAlignedRect())

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API
        if event.type() in {
            QEvent.Type.Resize,
            QEvent.Type.LayoutRequest,
            QEvent.Type.Show,
        } or (
            # Scrolling a crowded tab bar moves its tabs without any other event.
            event.type() == QEvent.Type.Paint
            and not self.tween.active
            and (target := self._target()) is not None
            and target != self._to
        ):
            self._replace.start()
        return super().eventFilter(watched, event)


def checked_button_locator(
    parent: QWidget, buttons: Callable[[], object]
) -> Callable[[], QRect | None]:
    def locate() -> QRect | None:
        for button in buttons():
            if button.isChecked() and not button.isHidden():
                return QRect(button.mapTo(parent, button.rect().topLeft()), button.size())
        return None

    return locate


class SectionMotion(QObject):
    """Content enters from the side of the section that was chosen."""

    def __init__(self, stack: QStackedWidget, *, enters: bool = True) -> None:
        super().__init__(stack)
        self.stack = stack
        self.index = stack.currentIndex()
        self.transition = SurfaceTransition(stack) if enters else None
        stack.currentChanged.connect(self._changed)

    def _changed(self, index: int) -> None:
        previous, self.index = self.index, index
        # Pages are added and removed while building; only a real move between two enters.
        if self.transition is not None and previous >= 0 and index >= 0 and previous != index:
            self.transition.start((1 if index > previous else -1, 0))


def animate_tabs(tabs: QTabWidget, *, enters: bool = True) -> None:
    """Add the sliding underline and directional content to a tab widget."""

    stack = tabs.findChild(QStackedWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
    tabs.tab_indicator = animate_tab_bar(tabs.tabBar())
    tabs.tab_motion = SectionMotion(stack, enters=enters) if stack is not None else None


def animate_tab_bar(bar: QTabBar) -> SlidingIndicator:
    indicator = SlidingIndicator(bar, lambda: _tab_area(bar))
    # The rectangle is known only after the bar has applied its own change.
    bar.currentChanged.connect(lambda _index: indicator.follow())
    return indicator


def _tab_area(bar: QTabBar) -> QRect | None:
    index = bar.currentIndex()
    return bar.tabRect(index) if index >= 0 else None


class ListMotion(QWidget):
    """Glide, fade and strike list rows between two finished states of one list.

    Call ``capture`` before rebuilding the list and ``play`` afterwards. Both states are
    pictures, so no row widget moves and the new rows accept input from the start.
    """

    def __init__(self, target: QListWidget, *, duration: int = MOVE_MS) -> None:
        super().__init__(target.viewport())
        self.target = target
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.duration = duration
        self.tween = Tween(self, duration=duration, curve=STANDARD, waits=False)
        self.tween.valueChanged.connect(self._tick)
        self.tween.finished.connect(self._drop)
        MOTION.settled.connect(self._drop)
        self.old: QPixmap | None = None
        self.new: QPixmap | None = None
        self.background: QColor | None = None
        self.titles: dict[object, list[tuple[QPointF, float]]] = {}
        self.before: dict[object, QRect] = {}
        self.known: tuple[object, ...] = ()
        self.goal: tuple[object, ...] = ()
        self.moves: list[tuple[object, QRect | None, QRect | None]] = []
        self.struck: frozenset[object] = frozenset()
        self.hide()
        target.viewport().installEventFilter(self)
        # A picture of rows that have since scrolled away would be wrong.
        target.verticalScrollBar().valueChanged.connect(lambda _value: self._scrolled())

    def _picture(self) -> QPixmap:
        viewport = self.target.viewport()
        return picture_of(viewport, viewport.rect())

    def _title_lines(self, key: object) -> list[tuple[QPointF, float]]:
        """Where the title of a row is written, line by line, before the row goes."""

        for row in range(self.target.count()):
            item = self.target.item(row)
            if item.data(Qt.ItemDataRole.UserRole) != key:
                continue
            title = getattr(self.target.itemWidget(item), "title_label", None)
            if title is None:
                break
            metrics = title.fontMetrics()
            corner = title.mapTo(self.target.viewport(), title.contentsRect().topLeft())
            width = title.contentsRect().width()
            left, lines = metrics.horizontalAdvance(title.text()), []
            count = max(1, title.contentsRect().height() // metrics.lineSpacing())
            top = (title.contentsRect().height() - count * metrics.lineSpacing()) / 2
            for line in range(count):
                y = corner.y() + top + metrics.lineSpacing() * line + metrics.ascent() * 0.68
                lines.append((QPointF(corner.x(), y), min(width, max(0, left))))
                left -= width
            return [line for line in lines if line[1] > 0]
        return []

    def _keys(self) -> tuple[object, ...]:
        return tuple(
            self.target.item(row).data(Qt.ItemDataRole.UserRole)
            for row in range(self.target.count())
        )

    def _places(self) -> dict[object, QRect]:
        view = self.target.viewport().rect()
        places = {}
        row = self.target.indexAt(view.topLeft()).row()
        for index in range(max(0, row), self.target.count()):
            item = self.target.item(index)
            area = self.target.visualItemRect(item)
            if area.top() > view.bottom():
                break
            if area.intersects(view):
                places[item.data(Qt.ItemDataRole.UserRole)] = area
        return places

    def capture(self, struck: Iterable[object] = ()) -> None:
        """Remember the present rows; ``struck`` keys are being completed, not deleted."""

        if self.tween.active and self._keys() == self.goal:
            # A refresh often follows the change that is still being shown; keep showing it.
            return
        self._drop()
        if not MOTION.enabled or MOTION.held or not on_screen(self.target.viewport()):
            return
        self.known = self._keys()
        self.before = self._places()
        self.titles = {key: self._title_lines(key) for key in struck if key in self.before}
        self.old = self._picture()

    def play(self) -> None:
        """Animate from the captured state to the present one."""

        if self.old is None:
            return
        present = self._keys()
        if self.tween.active and present == self.goal:
            self.new = None
            return
        if present == self.known or not MOTION.enabled:
            self._drop()
            return
        self.goal = present
        # A completed task that stays in the list, for example under All, is not leaving it.
        self.struck = frozenset(self.titles).difference(present)
        self.setGeometry(self.target.viewport().rect())
        self.new = None
        # Before the first frame the old picture stands in, so nothing flashes.
        self.show()
        self.raise_()
        if not self.tween.play(self.duration + (160 if self.struck else 0)):
            self._drop()

    def _tick(self, value: float) -> None:
        # The first value arrives inside play(), before the list is laid out again.
        if self.old is not None and self.new is None and value > 0 and not self._prepare():
            self._drop()

    def _prepare(self) -> bool:
        """Compare both states once the list has laid out its new rows."""

        after, present = self._places(), set(self._keys())
        known = set(self.known)
        self.moves = []
        self.hide()
        self.new = self._picture()
        # The commonest color of a coarse sample is the list's background in every theme.
        image = self.new.toImage()
        self.background = QColor(
            Counter(
                image.pixel(image.width() * x // 12, image.height() * y // 12)
                for x in range(12)
                for y in range(12)
            ).most_common(1)[0][0]
        )
        self.show()
        self.raise_()
        for key, area in after.items():
            old = self.before.get(key)
            if old is not None or key not in known:
                self.moves.append((key, old, area))
            else:
                # It was in the list but out of view: arrive from the nearer edge.
                edge = QRect(area)
                edge.moveTop(self.height() if area.top() > self.height() / 2 else -area.height())
                self.moves.append((key, edge, area))
        for key, area in self.before.items():
            if key not in after and key not in present:
                self.moves.append((key, area, None))
        return bool(self.moves)

    def _scrolled(self) -> None:
        if self.new is not None:
            self._drop()

    def _drop(self) -> None:
        self.hide()
        self.old = self.new = None
        self.before, self.known, self.goal, self.moves = {}, (), (), []
        self.titles = {}
        self.struck = frozenset()
        if self.tween.active:
            self.tween.finish()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API
        if self.old is not None:
            if event.type() == QEvent.Type.Hide or (
                event.type() == QEvent.Type.Resize and self.new is not None
            ):
                self._drop()
            elif event.type() == QEvent.Type.Resize:
                # The change itself may add a button above or remove the scroll bar.
                self.resize(event.size())
        return super().eventFilter(watched, event)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        if self.old is None:
            return
        if self.new is None:
            painter.drawPixmap(0, 0, self.old)
            return
        painter.fillRect(self.rect(), self.background)
        progress = self.tween.progress
        # A completed row is struck first; the others then close the gap.
        strike = min(1.0, progress / 0.42) if self.struck else 1.0
        rest = max(0.0, (progress - 0.42) / 0.58) if self.struck else progress
        for key, old, area in sorted(self.moves, key=lambda move: move[2] is not None):
            if area is None:
                painter.setOpacity(max(0.0, 1.0 - rest * 1.6))
                self._draw(painter, self.old, old, old.top())
                painter.setPen(QPen(self.target.palette().color(QPalette.ColorRole.Text), 1.4))
                for start, width in self.titles.get(key, ()):
                    painter.drawLine(start, start + QPointF(width * strike, 0))
            elif old is None:
                painter.setOpacity(rest)
                self._draw(painter, self.new, area, area.top() + 8 * (1.0 - rest))
            else:
                painter.setOpacity(1.0)
                self._draw(painter, self.new, area, old.top() + (area.top() - old.top()) * rest)

    @staticmethod
    def _draw(painter: QPainter, picture: QPixmap, area: QRect, top: float) -> None:
        ratio = picture.devicePixelRatio()
        source = QRectF(
            area.left() * ratio, area.top() * ratio, area.width() * ratio, area.height() * ratio
        )
        painter.drawPixmap(QRectF(area.left(), top, area.width(), area.height()), picture, source)


class RollingLabel(QLabel):
    """A total whose changed digits roll. ``text()`` is the final value throughout."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._previous = ""
        self._rolls = Tween(self, duration=MOVE_MS + 60)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        previous = self.text()
        if text == previous:
            return
        super().setText(text)
        # Only totals roll: a first value, a dash or a sentence simply appears.
        if (
            any(c.isdigit() for c in previous)
            and any(c.isdigit() for c in text)
            and max(len(previous), len(text)) <= 14
        ):
            self._previous = previous
            self._rolls.play()
        else:
            self._rolls.finish()

    def clear(self) -> None:
        self._previous = ""
        super().clear()
        self._rolls.finish()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        text = self.text()
        metrics = self.fontMetrics()
        area = self.contentsRect()
        if not self._rolls.active or metrics.horizontalAdvance(text) > area.width():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        option = QStyleOption()
        option.initFrom(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, painter, self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        line = QStyle.alignedRect(
            self.layoutDirection(),
            self.alignment(),
            metrics.size(0, text),
            area,
        )
        painter.setClipRect(line)
        progress, height = self._rolls.progress, metrics.height()
        baseline = line.top() + metrics.ascent()
        # Compare from the right, where the units of both values line up.
        old = self._previous.rjust(len(text))[-len(text) :]
        x = float(line.left())
        for index, (before, after) in enumerate(zip(old, text, strict=True)):
            if before == after or not after.isdigit():
                painter.setOpacity(1.0)
                painter.drawText(QPointF(x, baseline), after)
            else:
                painter.setOpacity(progress)
                painter.drawText(QPointF(x, baseline + height * (1.0 - progress)), after)
                painter.setOpacity(1.0 - progress)
                painter.drawText(QPointF(x, baseline - height * progress), before)
            x = line.left() + metrics.horizontalAdvance(text[: index + 1])


def animates_list(attribute: str, *, struck: Callable[[object], object] | None = None):
    """Show how the list rebuilt by the decorated method differs from the one before.

    ``attribute`` names the owner's ListMotion; the method runs plainly until it exists.
    """

    def decorate(render):
        @wraps(render)
        def run(self, *args, **kwargs):
            motion = getattr(self, attribute, None)
            if motion is None:
                return render(self, *args, **kwargs)
            motion.capture(struck(self) if struck is not None else ())
            result = render(self, *args, **kwargs)
            motion.play()
            return result

        return run

    return decorate
