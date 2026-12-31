"""Shared motion: one policy, one set of timings, and transitions that only paint.

Every animation runs over a finished result. State, text and accessibility values are
final before the first frame, so stopping at any moment is always safe.
"""

from __future__ import annotations

import sys
from contextlib import contextmanager, suppress
from typing import ClassVar

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget

QUICK_MS = 120
ENTER_MS = 180
MOVE_MS = 220
DRAW_MS = 380
ENTER_OFFSET = 14


def _curve(x1: float, y1: float, x2: float, y2: float) -> QEasingCurve:
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1, 1))
    return curve


# Material standard and emphasized-decelerate curves.
STANDARD = _curve(0.2, 0.0, 0.0, 1.0)
DECELERATE = _curve(0.05, 0.7, 0.1, 1.0)
LINEAR = QEasingCurve(QEasingCurve.Type.Linear)


def system_allows_motion() -> bool:
    """Read the Windows "Animation effects" choice; other systems allow motion."""

    if sys.platform != "win32":
        return True
    import ctypes

    enabled = ctypes.c_int(1)
    get_client_area_animation = 0x1042
    if not ctypes.windll.user32.SystemParametersInfoW(
        get_client_area_animation, 0, ctypes.byref(enabled), 0
    ):
        return True
    return bool(enabled.value)


class MotionPolicy(QObject):
    """Whether motion is allowed, shared by every animated widget in the process."""

    settled = Signal()
    released = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._reduced = False
        self._system_reduced = False
        self._holders: set[int] = set()
        self._suspended = 0

    @property
    def enabled(self) -> bool:
        return not (self._reduced or self._system_reduced or self._suspended)

    @contextmanager
    def suspended(self):
        """Finish everything, and start nothing until the block ends.

        Masking and locking use this: pictures of the content being hidden must go at
        once, and the change itself must never be animated from the old content.
        """
        self._suspended += 1
        self.settle()
        try:
            yield
        finally:
            self._suspended -= 1

    @property
    def held(self) -> bool:
        """A page is still entering, so its own charts wait for it."""
        return bool(self._holders)

    def set_reduced(self, reduced: bool) -> None:
        self._reduced = bool(reduced)
        if not self.enabled:
            self.settle()

    def set_system_reduced(self, reduced: bool) -> None:
        self._system_reduced = bool(reduced)
        if not self.enabled:
            self.settle()

    def hold(self, holder: object) -> None:
        self._holders.add(id(holder))

    def release(self, holder: object) -> None:
        if id(holder) in self._holders:
            self._holders.discard(id(holder))
            if not self._holders:
                # At exit Qt can delete this object before the last widget it served.
                with suppress(RuntimeError):
                    self.released.emit()

    def settle(self) -> None:
        """Finish every animation now and drop the pictures it holds."""
        self._holders.clear()
        self.settled.emit()


MOTION = MotionPolicy()


def visible_area(widget: QWidget) -> QRect:
    """The part inside every ancestor, in widget coordinates. Covers above do not count."""

    if not widget.isVisible():
        return QRect()
    area, offset = widget.rect(), QPoint()
    while not widget.isWindow() and (parent := widget.parentWidget()) is not None:
        offset += widget.pos()
        area = area.translated(widget.pos()) & parent.rect()
        widget = parent
    return area.translated(-offset)


def on_screen(widget: QWidget) -> bool:
    return not visible_area(widget).isEmpty()


def picture_of(widget: QWidget, area: QRect) -> QPixmap:
    """``area`` of the widget as the window shows it, including what is behind it."""

    window = widget.window()
    return window.grab(QRect(widget.mapTo(window, area.topLeft()), area.size()))


class Tween(QVariantAnimation):
    """Progress from 0 to 1 for a widget that paints its own in-between states."""

    def __init__(
        self,
        widget: QWidget,
        *,
        duration: int = DRAW_MS,
        curve: QEasingCurve = DECELERATE,
        waits: bool = True,
    ) -> None:
        super().__init__(widget)
        self._widget = widget
        self._waits = waits
        self._waiting = False
        self.progress = 1.0
        self.setDuration(duration)
        self.setEasingCurve(curve)
        self.setStartValue(0.0)
        self.setEndValue(1.0)
        self.valueChanged.connect(self._advance)
        self.finished.connect(self.finish)
        MOTION.settled.connect(self.finish)
        MOTION.released.connect(self._released)

    @property
    def active(self) -> bool:
        return self.progress < 1.0

    def _advance(self, value: float) -> None:
        # Bezier curves may overshoot by a rounding error; progress must stay a fraction.
        self.progress = min(1.0, max(0.0, float(value)))
        self._widget.update()

    def play(self, duration: int | None = None) -> bool:
        """Start over. Returns False when the final state is shown at once instead."""

        self.stop()
        self._waiting = False
        if not MOTION.enabled or not on_screen(self._widget):
            self.finish()
            return False
        if duration is not None:
            self.setDuration(max(1, duration))
        self.progress = 0.0
        if self._waits and MOTION.held:
            self._waiting = True
            self._widget.update()
        else:
            self.start()
        return True

    def _released(self) -> None:
        if self._waiting:
            self._waiting = False
            self.start()

    def finish(self) -> None:
        self._waiting = False
        if self.state() != QAbstractAnimation.State.Stopped:
            self.stop()
        if self.progress != 1.0:
            self.progress = 1.0
            self._widget.update()


class Morph(Tween):
    """Numbers that move from what is drawn now to their new values, by key."""

    def __init__(self, widget: QWidget, *, duration: int = DRAW_MS) -> None:
        super().__init__(widget, duration=duration)
        self._from: dict[object, float] = {}
        self._to: dict[object, float] = {}

    @property
    def first(self) -> bool:
        """Nothing was drawn before, so the chart is being drawn in."""
        return not any(self._from.values())

    def move_to(self, values: dict[object, float]) -> None:
        present = {key: self.value(key) for key in values}
        self._from, self._to = present, dict(values)
        if values:
            self.play()
        else:
            self.finish()

    def value(self, key: object) -> float:
        start, end = self._from.get(key, 0.0), self._to.get(key, 0.0)
        return start + (end - start) * self.progress


class _Picture(QWidget):
    """An opaque cover that shows one picture of the finished surface arriving."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clear()
        self.hide()

    def clear(self) -> None:
        self.picture: QPixmap | None = None
        self.previous: QPixmap | None = None
        self.background = None
        self.progress = 0.0
        self.offset = (0, 0)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.background or self.palette().window())
        if self.previous is not None:
            painter.drawPixmap(0, 0, self.previous)
        if self.picture is not None:
            painter.setOpacity(self.progress)
            remaining = 1.0 - self.progress
            painter.drawPixmap(
                QPointF(self.offset[0] * remaining, self.offset[1] * remaining), self.picture
            )


class SurfaceTransition(QObject):
    """Bring in a surface whose content already changed.

    A picture of the finished surface is taken when the event loop is free again, so slow
    page rendering cannot eat the animation and the live page is not repainted per frame.
    A surface inside one that is already entering simply arrives with it.
    """

    _running: ClassVar[list[SurfaceTransition]] = []

    def __init__(self, widget: QWidget, *, duration: int = ENTER_MS) -> None:
        super().__init__(widget)
        self.widget = widget
        self.reduced_motion = False
        self.cover = _Picture(widget)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(duration)
        self.animation.setEasingCurve(DECELERATE)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.valueChanged.connect(self._advance)
        self.animation.finished.connect(self._settle)
        MOTION.settled.connect(self.cancel)
        widget.installEventFilter(self)

    def set_reduced_motion(self, enabled: bool) -> None:
        self.reduced_motion = bool(enabled)
        if enabled:
            self.cancel()

    def capture(self) -> None:
        """Keep the present look, for a cross-fade when only colors change."""

        self.cancel()
        if self._allowed():
            self.cover.previous = self._grab()

    def start(self, direction: tuple[int, int] = (0, 1)) -> None:
        """Enter from ``direction``: (1, 0) is from the right, (0, 1) from just below."""

        previous = self.cover.previous
        self.cancel()
        if not self._allowed() or any(
            other.widget.isAncestorOf(self.widget) for other in self._running
        ):
            return
        for other in tuple(self._running):
            if self.widget.isAncestorOf(other.widget):
                other.cancel()
        self._running.append(self)
        self.cover.previous = previous
        self.cover.offset = (
            (0, 0)
            if previous is not None
            else (direction[0] * ENTER_OFFSET * 2, direction[1] * ENTER_OFFSET)
        )
        # A page's own margin is the exact background behind it, in every theme.
        self.cover.background = self._grab(1).toImage().pixelColor(0, 0)
        self.cover.picture = None
        # Cover the live page before its first paint; otherwise it would flash.
        self.cover.setGeometry(visible_area(self.widget))
        self.cover.show()
        self.cover.raise_()
        MOTION.hold(self)
        self.animation.start()

    def cancel(self) -> None:
        self.animation.stop()
        self._settle()

    def _allowed(self) -> bool:
        return MOTION.enabled and not self.reduced_motion and on_screen(self.widget)

    def _grab(self, size: int = 0) -> QPixmap:
        area = visible_area(self.widget)
        if size:
            area = QRect(area.x() + 2, area.y() + 2, size, size)
        return picture_of(self.widget, area)

    def _advance(self, value: float) -> None:
        cover = self.cover
        # The first value arrives inside start(), before the page is laid out again.
        if self.animation.state() != QAbstractAnimation.State.Running or value <= 0:
            return
        if cover.picture is None:
            if not self._allowed():
                self.cancel()
                return
            cover.hide()
            cover.setGeometry(visible_area(self.widget))
            cover.picture = self._grab()
            cover.show()
        cover.raise_()
        cover.progress = min(1.0, max(0.0, float(value)))
        cover.update()

    def _settle(self) -> None:
        self.cover.hide()
        self.cover.clear()
        if self in self._running:
            self._running.remove(self)
        MOTION.release(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API
        if self.animation.state() == QAbstractAnimation.State.Running:
            # A picture of the old size, or of a hidden page, must not linger.
            if event.type() == QEvent.Type.Hide or (
                event.type() == QEvent.Type.Resize and self.cover.picture is not None
            ):
                self.cancel()
            elif event.type() == QEvent.Type.Resize:
                self.cover.setGeometry(visible_area(self.widget))
        return super().eventFilter(watched, event)


PageTransition = SurfaceTransition


class DisclosureTransition(QObject):
    """Animate a vertical disclosure panel while keeping its final layout unconstrained."""

    def __init__(self, widget: QWidget, *, duration_ms: int = ENTER_MS) -> None:
        super().__init__(widget)
        self.widget = widget
        self.reduced_motion = False
        self._target_visible = not widget.isHidden()
        self._expanded_maximum = widget.maximumHeight()
        self.animation = QPropertyAnimation(widget, b"maximumHeight", self)
        self.animation.setDuration(duration_ms)
        self.animation.setEasingCurve(STANDARD)
        self.animation.finished.connect(self._settle)
        MOTION.settled.connect(self._stop)

    def _settle(self) -> None:
        self.widget.setMaximumHeight(self._expanded_maximum)
        self.widget.setVisible(self._target_visible)
        self.widget.updateGeometry()

    def _stop(self) -> None:
        if self.animation.state() != QAbstractAnimation.State.Stopped:
            self.animation.stop()
            self._settle()

    def set_reduced_motion(self, enabled: bool) -> None:
        self.reduced_motion = bool(enabled)
        if self.reduced_motion:
            self.animation.stop()
            self._settle()

    def set_visible(self, visible: bool) -> None:
        """Show or hide the panel, animating only while its containing page is visible."""

        visible = bool(visible)
        animation_was_running = self.animation.state() == QAbstractAnimation.State.Running
        current_extent = (
            self.widget.maximumHeight() if animation_was_running else self.widget.height()
        )
        self.animation.stop()
        self._target_visible = visible

        if visible and not animation_was_running and not self.widget.isHidden():
            self._settle()
            return

        parent = self.widget.parentWidget()
        if self.reduced_motion or not MOTION.enabled or parent is None or not parent.isVisible():
            self._settle()
            return

        if visible:
            if self.widget.isHidden():
                self.widget.setMaximumHeight(0)
                self.widget.show()
                self.widget.ensurePolished()
                parent_layout = parent.layout()
                if parent_layout is not None:
                    parent_layout.activate()
                layout = self.widget.layout()
                if layout is not None:
                    layout.activate()
                start_extent = 0
            else:
                start_extent = min(max(0, current_extent), self._expanded_maximum)
            target_extent = min(
                max(self.widget.sizeHint().height(), self.widget.minimumHeight()),
                self._expanded_maximum,
            )
            if target_extent <= 0 or start_extent == target_extent:
                self._settle()
                return
            self.animation.setStartValue(start_extent)
            self.animation.setEndValue(target_extent)
        else:
            if self.widget.isHidden():
                self._settle()
                return
            start_extent = current_extent if animation_was_running else self.widget.height()
            start_extent = max(0, start_extent)
            if start_extent <= 0:
                self._settle()
                return
            self.widget.setMaximumHeight(start_extent)
            self.animation.setStartValue(start_extent)
            self.animation.setEndValue(0)

        self.animation.start()
