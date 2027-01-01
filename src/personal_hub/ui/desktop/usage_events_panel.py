"""Counts, hours and exact times of phone unlocks and app switches."""

from zoneinfo import ZoneInfo

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QSizePolicy, QToolTip, QVBoxLayout, QWidget

from personal_hub.screen_time.names import friendly_name
from personal_hub.ui.desktop.motion import Morph
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.screen_time_widgets import (
    Moment,
    Named,
    action,
    clear_table,
    quiet_table,
    rolling_label,
    text_label,
)

MAX_EVENTS = 10_000


def counted(count, noun):
    return f"{count:,} {noun}" + ("" if count == 1 else "s" if not noun.endswith("ch") else "es")


class HourlyBars(QWidget):
    """One measure across the 24 local hours, with hover values and a text equivalent."""

    def __init__(self, noun):
        super().__init__()
        self.noun = noun
        self.values = ()
        self.bars = Morph(self)
        self.hovered = -1
        self.setMouseTracking(True)
        self.setAccessibleName(f"{noun.capitalize()} counts by hour of day")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.update_height()

    def update_height(self):
        self.setFixedHeight(self.fontMetrics().lineSpacing() * 2 + 78)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.update_height()

    def set_data(self, values):
        values = tuple(values)
        if values == self.values:
            return
        self.values = values
        self.set_hovered(-1)
        self.setAccessibleDescription(
            "; ".join(self.describe(hour) for hour, value in enumerate(values) if value)
        )
        maximum = max((1, *values))
        self.bars.move_to({hour: value / maximum for hour, value in enumerate(values)})
        self.update()

    def clear(self):
        self.set_data(())

    def describe(self, hour):
        return f"{hour:02}:00–{(hour + 1) % 24:02}:00: {counted(self.values[hour], self.noun)}"

    def set_hovered(self, hour, position=None):
        changed, self.hovered = hour != self.hovered, hour
        if hour >= 0:
            QToolTip.showText(position, self.describe(hour), self, self.rect())
        elif changed:
            QToolTip.hideText()
        if changed:
            self.update()

    def mouseMoveEvent(self, event):
        # The whole column is the target; short bars are otherwise hard to point at.
        hour = int(event.position().x() / max(1, self.width()) * 24)
        self.set_hovered(
            hour if self.values and 0 <= hour < 24 else -1, event.globalPosition().toPoint()
        )
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.set_hovered(-1)
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.set_hovered(-1)
        super().hideEvent(event)

    def paintEvent(self, event):
        if not self.values:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        ink = palette.color(QPalette.ColorRole.Text)
        line = painter.fontMetrics().lineSpacing()
        column = self.width() / 24
        baseline = self.height() - line - 6
        room = baseline - line - 4
        maximum = max(self.values)
        rule = palette.color(QPalette.ColorRole.Text)
        rule.setAlpha(60)
        painter.setPen(rule)
        painter.drawLine(QPointF(0, baseline + 0.5), QPointF(self.width(), baseline + 0.5))
        bar = min(24.0, max(2.0, column - 2))
        for hour, value in enumerate(self.values):
            x = hour * column + (column - bar) / 2
            if value:
                height = max(3.0, room * self.bars.value(hour))
                radius = min(4.0, bar / 2, height)
                shape = QPainterPath()
                shape.moveTo(x, baseline)
                shape.lineTo(x, baseline - height + radius)
                shape.quadTo(x, baseline - height, x + radius, baseline - height)
                shape.lineTo(x + bar - radius, baseline - height)
                shape.quadTo(x + bar, baseline - height, x + bar, baseline - height + radius)
                shape.lineTo(x + bar, baseline)
                shape.closeSubpath()
                color = palette.color(QPalette.ColorRole.Highlight)
                if self.hovered not in (-1, hour):
                    color.setAlpha(130)
                painter.fillPath(shape, color)
            painter.setPen(ink)
            if value and value == maximum and hour == self.values.index(maximum):
                # Only the busiest hour is labeled; hover and the text give the rest.
                text = f"{value:,}"
                width = painter.fontMetrics().horizontalAdvance(text) + 4
                left = min(max(0, x + bar / 2 - width / 2), self.width() - width)
                painter.drawText(
                    QRectF(left, baseline - room - line - 2, width, line),
                    Qt.AlignmentFlag.AlignCenter,
                    text,
                )
            if hour % 6 == 0:
                painter.drawText(
                    QRectF(hour * column, baseline + 4, column * 6, line),
                    Qt.AlignmentFlag.AlignLeft,
                    f"{hour:02}:00",
                )


class UsageEventsPanel(QWidget):
    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.limit = 200
        self.scope_key = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.total = rolling_label()
        self.total.setObjectName("usageEventsTotal")
        font = self.total.font()
        font.setPointSizeF(font.pointSizeF() * 2)
        font.setBold(True)
        self.total.setFont(font)
        layout.addWidget(self.total)
        self.scope = HelpNote(glyph="switch")
        layout.addWidget(self.scope)
        self.unlock_title = text_label("Phone unlocks by hour")
        self.unlock_hours = HourlyBars("unlock")
        self.switch_title = text_label("App switches by hour")
        self.switch_hours = HourlyBars("app switch")
        for widget in (
            self.unlock_title,
            self.unlock_hours,
            self.switch_title,
            self.switch_hours,
        ):
            layout.addWidget(widget)
        self.devices_title = text_label("By device")
        self.devices = quiet_table(
            "Unlocks and app switches by device", ["Device", "Unlocks", "App switches"]
        )
        self.apps_title = text_label("Apps you switched to")
        self.apps = quiet_table("App switches by app", ["App", "Category", "Switches"])
        self.events_title = text_label("Exact times, newest first")
        self.events = quiet_table(
            "Exact unlock and app-switch times", ["Event", "App", "Device", "Time"]
        )
        for widget in (
            self.devices_title,
            self.devices,
            self.apps_title,
            self.apps,
            self.events_title,
            self.events,
        ):
            layout.addWidget(widget)
        self.more = action("Load more events", self.load_more)
        layout.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        self.clear()

    def load_more(self):
        self.limit = min(MAX_EVENTS, self.limit + 200)
        self.workspace.page.refresh()

    def clear(self):
        self.total.clear()
        self.scope.clear()
        self.unlock_hours.clear()
        self.switch_hours.clear()
        for table in (self.devices, self.apps, self.events):
            clear_table(table)
        self.show_sections(unlocks=False, switches=False, more=False)

    def show_sections(self, *, unlocks, switches, more):
        for visible, widgets in (
            (unlocks, (self.unlock_title, self.unlock_hours)),
            (switches, (self.switch_title, self.switch_hours, self.apps_title, self.apps)),
            (
                unlocks or switches,
                (self.devices_title, self.devices, self.events_title, self.events),
            ),
            (more, (self.more,)),
        ):
            for widget in widgets:
                widget.setVisible(visible)

    def refresh(self):
        page = self.workspace.page
        if page.private or page.locked or not page.controller:
            self.clear()
            return
        start, end = page.start_date.date().toPython(), page.end_date.date().toPython()
        if end < start:
            self.clear()
            self.total.setText("Choose an end date on or after the start date.")
            return
        device = self.workspace.device_source.currentData()
        zone_name = page.controller.settings.default_timezone
        zone = ZoneInfo(zone_name)
        if (start, end, device) != self.scope_key:
            self.scope_key, self.limit = (start, end, device), 200
        repository = page.controller.usage_event_repository
        summary = repository.summary(start, end, zone_name, device_id=device)
        events = repository.events(start, end, zone_name, device_id=device, limit=self.limit)
        labels = self.workspace.device_labels
        recorded = summary.unlocks + summary.switches
        self.total.setText(
            f"{counted(summary.unlocks, 'unlock')} · {counted(summary.switches, 'app switch')}"
            if recorded
            else "No unlocks or app switches recorded"
        )
        self.scope.set_note(
            f"{self.workspace.scope_label()} · {zone_name}",
            (
                ("App switch", "Counts after the new app stays in front for one second."),
                (
                    "Not counted",
                    "Reopening the same app, the phone home screen and system screens.",
                ),
                ("Gaps", "Times when recording was off are not included."),
            ),
        )
        self.unlock_hours.set_data(summary.unlock_hours)
        self.switch_hours.set_data(summary.switch_hours)
        page.fill(
            self.devices,
            [
                (labels.get(source, source), f"{unlocks:,}" if unlocks else "–", f"{switches:,}")
                for source, (unlocks, switches) in summary.devices.items()
            ],
        )
        apps = sorted(summary.apps.items(), key=lambda item: (-item[1], item[0]))
        phones = {app: summary.app_devices[app] for app, _ in apps}
        page.fill(
            self.apps,
            [(*self.app_label(app, phones[app]), f"{count:,}") for app, count in apps],
            icons=[self.app_icon(app, phones[app]) for app, _ in apps],
        )
        page.fill(
            self.events,
            [
                (
                    "Unlocked" if event.kind == "unlock" else "Switched to",
                    Named(self.app_label(event.app, (event.device_id,))[0], event.app)
                    if event.app
                    else "",
                    labels.get(event.device_id, event.device_id),
                    Moment(event.at.astimezone(zone)),
                )
                for event in events
            ],
            icons=[
                self.app_icon(event.app, (event.device_id,)) if event.app else None
                for event in events
            ],
            icon_column=1,
        )
        for table, rows in ((self.devices, 6), (self.apps, 10), (self.events, 12)):
            self.fit(table, rows)
        self.show_sections(
            unlocks=summary.unlocks > 0,
            switches=summary.switches > 0,
            more=len(events) < min(recorded, MAX_EVENTS),
        )

    def app_label(self, app, sources):
        for source in sources:
            name, category = self.workspace.application_label(app, source)
            if name not in (app, friendly_name(app)):
                break
        return name, category

    def app_icon(self, app, sources):
        return self.workspace.page.icon_cache.application_icon(app, source_ids=sources)

    def fit(self, table, maximum):
        height = max(36, self.fontMetrics().lineSpacing() * 2 + 4)
        table.verticalHeader().setDefaultSectionSize(height)
        table.setMinimumHeight(0)
        table.setFixedHeight(
            table.horizontalHeader().sizeHint().height()
            + max(1, min(maximum, table.rowCount())) * height
            + 4
        )
