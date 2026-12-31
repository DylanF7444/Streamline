"""Presentation-only controls for explicitly started task timers."""

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from personal_hub.ui.desktop.motion import MOVE_MS, STANDARD, Tween


class FocusRing(QProgressBar):
    """The same progress value and accessibility, drawn as a ring beside the clock.

    It steps once a second with the clock; only a jump, such as resuming, is eased.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 1000)
        self.setTextVisible(False)
        self.setFixedSize(self.sizeHint())
        self.paused = False
        self._from = 0.0
        self._shown = 0.0
        self._tween = Tween(self, duration=MOVE_MS, curve=STANDARD)

    def sizeHint(self):  # noqa: N802 - Qt API
        return QSize(56, 56)

    def set_progress(self, value, *, paused):
        self.paused = paused
        previous, self._from = self.value(), self._shown
        self.setValue(value)
        if abs(value - previous) > 5:
            self._tween.play()
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt API
        progress = self._tween.progress
        self._shown = self._from + (self.value() - self._from) * progress
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        track = self.palette().color(QPalette.ColorRole.Text)
        track.setAlpha(45)
        pen = QPen(track, 6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawEllipse(area)
        if self._shown > 0:
            color = self.palette().color(QPalette.ColorRole.Highlight)
            color.setAlpha(120 if self.paused else 255)
            pen.setColor(color)
            painter.setPen(pen)
            painter.drawArc(area, 90 * 16, round(-360 * 16 * self._shown / self.maximum()))


class FocusPanel(QFrame):
    action_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("taskFocusPanel")
        self.task_id = None
        self.private = False
        layout = QVBoxLayout(self)
        self.title = QLabel("Start a timed task to focus.")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.clock = QLabel("00:00:00")
        self.clock.setObjectName("focusClock")
        self.clock.setAccessibleName("Task timer remaining time")
        self.clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.progress = FocusRing()
        self.progress.setAccessibleName("Task time progress")
        time = QHBoxLayout()
        time.setSpacing(16)
        time.addStretch(1)
        time.addWidget(self.progress)
        time.addWidget(self.clock)
        time.addStretch(1)
        layout.addLayout(time)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = QGridLayout()
        self.controls = controls
        self.buttons = {}
        for action, label in (
            ("pause", "Pause"),
            ("resume", "Resume"),
            ("complete", "Finish & complete task"),
            ("stop", "Stop session"),
            ("cancel", "Discard session"),
            ("dismiss", "Dismiss"),
        ):
            button = QPushButton(label)
            button.setAccessibleName(label)
            button.clicked.connect(
                lambda checked=False, value=action: self.action_requested.emit(value)
            )
            index = len(self.buttons)
            controls.addWidget(button, index // 3, index % 3)
            self.buttons[action] = button
        layout.addLayout(controls)
        hint = QLabel(
            "Timers pause on exit, lock, and sleep. Restarting requires Resume. Only one timer runs at a time."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.hide()

    def set_private(self, private):
        self.private = private
        if private:
            self.title.clear()
            self.clock.clear()
            self.status.clear()
            self.task_id = None
            self.hide()

    def render(self, state, *, completed=False):
        if self.private:
            return
        if state is None:
            self.hide()
            self.task_id = None
            return
        self.task_id = state.task_id
        self.title.setText(state.title)
        self.progress.set_progress(
            min(1000, state.elapsed_seconds * 1000 // state.target_seconds),
            paused=not state.running,
        )
        remaining = max(0, state.target_seconds - state.elapsed_seconds)
        clock = f"{remaining // 3600:02}:{remaining // 60 % 60:02}:{remaining % 60:02}"
        self.clock.setText(clock)
        self.status.setText(
            "Time goal reached. Task completed."
            if completed
            else "Time target reached. Complete the task, stop the session, or keep working."
            if state.reached
            else f"{clock} remaining · {state.elapsed_seconds // 60} minutes elapsed"
            + (" · Paused" if not state.running else "")
        )
        for button in self.buttons.values():
            button.setVisible(not completed)
        self.buttons["dismiss"].setVisible(completed)
        self.buttons["pause"].setVisible(state.running and not completed)
        self.buttons["resume"].setVisible(not state.running and not completed)
        self.buttons["resume"].setText("Keep working" if state.reached else "Resume")
        self.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for index, button in enumerate(self.buttons.values()):
            self.controls.removeWidget(button)
            columns = 1 if self.width() < 650 else 3
            self.controls.addWidget(button, index // columns, index % columns)
