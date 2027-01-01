"""A local daily review with factual history and an optional reflection draft."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QEvent, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from personal_hub.logging.contracts import ActivityEntry, LogFilter, ReflectionEntry
from personal_hub.ui.desktop.controls import WheelSafeComboBox, WheelSafeDateEdit
from personal_hub.ui.desktop.day_replay import DayReplayPanel
from personal_hub.ui.desktop.day_stats import DayFacts, DayStatsPanel
from personal_hub.ui.desktop.device_labels import device_origin_label
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.readable import ReadableList, SummaryCards, present_item
from personal_hub.ui.desktop.status_label import StatusLabel
from personal_hub.ui.desktop.usage_charts import UsageCharts

# Space kept below the replay so its frame ends inside the window.
PAGE_END = 10


def seconds_text(seconds):
    if seconds is None:
        return "No recorded usage"
    return f"{seconds // 3600}h {(seconds % 3600) // 60}m {seconds % 60}s"


class DailyOverview(QWidget):
    requested = Signal(str, object)
    route = "Summary"
    page = None
    save_action = "save_daily_reflection"
    step_days = 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.timezone = "UTC"
        self.local_device_id = ""
        self.day = datetime.now(ZoneInfo(self.timezone)).date()
        self.follow_today = True
        self.limit = 200
        self.masked = False
        self.dirty = False
        self.reflection: ReflectionEntry | None = None
        self.reflections: dict[str, ReflectionEntry] = {}
        self.loaded_day: date | None = None
        self.private_draft: tuple[str, str] | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.date_actions = QGridLayout()
        self.previous = QPushButton("Previous day")
        self.date = WheelSafeDateEdit(QDate(self.day))
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("ddd, MMM d, yyyy")
        self.date.setAccessibleName("Daily overview date")
        # The repository uses an exclusive next-day upper bound.
        self.date.setMaximumDate(QDate(9999, 12, 30))
        self.next = QPushButton("Next day")
        self.today = QPushButton("Today")
        for index, control in enumerate((self.previous, self.date, self.next, self.today)):
            self.date_actions.addWidget(control, 0, index)
        layout.addLayout(self.date_actions)
        self.previous.clicked.connect(
            lambda: self.select_day(self.date.date().addDays(-self.step_days))
        )
        self.next.clicked.connect(lambda: self.select_day(self.date.date().addDays(self.step_days)))
        self.today.clicked.connect(self.show_today)
        self.date.dateChanged.connect(self.select_day)
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        self.replay = None
        self.day_stats = None
        self.heading = None
        self.compact = False
        self.facts = DayFacts() if self.route == "Summary" else SummaryCards()
        if self.route == "Summary":
            self.replay = DayReplayPanel(self)
            self.replay.requested.connect(self.requested)
            layout.addWidget(self.replay)
            self.day_stats = DayStatsPanel(
                self.caption,
                self.replay.stats,
                self.replay.top_usage,
                self.facts,
                self.replay.stats_note,
            )
            layout.addWidget(self.day_stats)
        else:
            layout.addWidget(self.caption)
            layout.addWidget(self.facts)
        self.facts.setObjectName("dailyOverviewFacts")
        self.facts.setAccessibleName("Daily overview totals")
        self.listening = HelpNote(glyph="media")
        self.listening.setAccessibleName("Observed playing time by original device")
        self.listening.hide()
        layout.addWidget(self.listening)
        self.daily_usage_facts = SummaryCards()
        self.daily_usage_facts.setObjectName("dailyOverviewUsageFacts")
        self.daily_usage_facts.setAccessibleName("Daily app and website foreground time")
        layout.addWidget(self.daily_usage_facts)
        self.daily_usage_help = HelpNote()
        self.daily_usage_help.setAccessibleName("Daily usage totals explanation")
        layout.addWidget(self.daily_usage_help)
        self.usage_charts = UsageCharts(self)
        layout.addWidget(self.usage_charts)
        self.set_usage(None, None)
        self.completed = self._section(
            "Tasks completed", layout, "dailyOverviewCompleted", "Tasks completed"
        )
        self.progress = self._section(
            "Logged progress", layout, "dailyOverviewProgress", "Logged progress"
        )
        self.more = QPushButton("Load more of this day's activity")
        self.more.clicked.connect(self.load_more)
        layout.addWidget(self.more)
        reflection_group = QGroupBox("Reflection")
        reflection_layout = QVBoxLayout(reflection_group)
        help_text = QLabel("Optional · Autosaves on this device")
        help_text.setWordWrap(True)
        reflection_layout.addWidget(help_text)
        self.chooser = WheelSafeComboBox()
        self.chooser.setAccessibleName("Reflection for the selected day")
        self.chooser.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.chooser.setMinimumContentsLength(18)
        self.chooser.addItem("New reflection", None)
        self.chooser.currentIndexChanged.connect(self.choose_reflection)
        reflection_layout.addWidget(self.chooser)
        self.title = QLineEdit()
        self.title.setMaxLength(240)
        self.title.setPlaceholderText("Title (optional)")
        self.title.setAccessibleName("Daily reflection title (optional)")
        reflection_layout.addWidget(self.title)
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("Write about your day…")
        self.body.setAccessibleName("Daily reflection writing")
        self.body.setTabChangesFocus(True)
        self.body.setMinimumHeight(180)
        reflection_layout.addWidget(self.body)
        self.saved = StatusLabel("")
        self.saved.setTextFormat(Qt.TextFormat.PlainText)
        self.saved.setWordWrap(True)
        self.saved.setAccessibleName("Daily reflection saved state")
        reflection_layout.addWidget(self.saved)
        layout.addWidget(reflection_group)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self.flush)
        self.title.textChanged.connect(self.changed)
        self.body.textChanged.connect(self.changed)
        self._size_sections()

    @staticmethod
    def _section(title, layout, object_name, accessible_title):
        group = QGroupBox(title)
        content = QVBoxLayout(group)
        entries = ReadableList()
        entries.setObjectName(object_name)
        entries.setAccessibleName(f"Daily overview · {accessible_title}")
        entries.setWordWrap(True)
        content.addWidget(entries)
        layout.addWidget(group)
        return entries

    def _size_sections(self):
        for entries in (self.completed, self.progress):
            rows = max(1, min(entries.count(), 4))
            height = entries.fontMetrics().lineSpacing() * 3 * rows + 20
            entries.setFixedHeight(max(70, min(220, height)))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "progress"):
            self._size_sections()

    def set_compact(self, compact):
        self.compact = compact
        if self.replay:
            self.replay.set_compact(compact)
        self.facts.set_compact(compact)
        self.daily_usage_facts.set_compact(compact)
        self._arrange_date_controls()
        self.fit_page()

    def _arrange_date_controls(self):
        controls = (self.previous, self.date, self.next, self.today)
        if self.heading:
            controls = (self.heading, *controls)
        for index, control in enumerate(controls):
            self.date_actions.removeWidget(control)
            self.date_actions.addWidget(
                control, index if self.compact else 0, 0 if self.compact else index
            )

    def attach_page(self, page, heading):
        """Share the first row with the page title and fit the replay to one screen."""
        self.page, self.heading = page, heading
        self._arrange_date_controls()
        page.resized.connect(self.fit_page)
        self.fit_page()

    def fit_page(self):
        if self.page is None:
            return
        margins = self.page.widget().layout().contentsMargins()
        room = (
            self.page.width()
            - self.page.verticalScrollBar().sizeHint().width()
            - self.day_stats.preferred_width(self.page.width())
            - margins.left()
            - margins.right()
        )
        # Every control stays reachable: pin only when both fit side by side.
        needed = max(self.replay.minimumSizeHint().width(), self.date_actions.minimumSize().width())
        pinned = not self.compact and room >= needed
        if pinned != (self.page.pinned is self.day_stats):
            if pinned:
                self.layout().removeWidget(self.day_stats)
                self.page.set_pinned(self.day_stats)
            else:
                self.page.set_pinned(None)
                self.layout().insertWidget(2, self.day_stats)
            # Moving a widget changes its visibility; hidden content must stay hidden.
            self.day_stats.setVisible(not self.masked)
        # Inline, the statistics take their full height and scroll with the page.
        self.day_stats.setMinimumHeight(
            0 if pinned else self.day_stats.content.sizeHint().height() + 2
        )
        above = margins.top() + self.date_actions.sizeHint().height() + self.layout().spacing()
        height = max(
            self.replay.required_height(),
            self.page.viewport().height() - above - PAGE_END,
        )
        if self.replay.minimumHeight() != height or self.replay.maximumHeight() != height:
            self.replay.setFixedHeight(height)

    def event(self, event):
        handled = super().event(event)
        # Lanes, routes and text size change the replay's minimum height.
        if event.type() == QEvent.Type.LayoutRequest:
            self.fit_page()
        return handled

    def set_usage(self, app_seconds, site_seconds, *, visible=True):
        if self.masked or not visible:
            self.clear_usage()
            return
        self.daily_usage_facts.set_cards(
            (
                ("Apps on this PC", seconds_text(app_seconds), "", "apps"),
                ("Websites on this PC", seconds_text(site_seconds), "", "website"),
            )
        )
        self.daily_usage_facts.show()
        self.daily_usage_help.set_note(
            "Time in front on this PC. App and website time can overlap; gaps were not recorded."
        )
        self.daily_usage_help.show()

    def clear_usage(self):
        self.daily_usage_facts.clear()
        self.daily_usage_facts.hide()
        self.daily_usage_help.clear()
        self.daily_usage_help.hide()
        self.usage_charts.clear()

    def set_usage_details(self, apps, sites, app_rules, site_rules, *, visible=True):
        if self.masked or not visible:
            self.clear_usage()
            return
        if self.route == "Summary":
            self.set_usage(
                sum(apps.values()) if apps else None, sum(sites.values()) if sites else None
            )
        options = self.options()
        period = options.start.isoformat()
        if options.end != options.start:
            period += f" – {options.end.isoformat()}"
        self.usage_charts.set_usage(
            apps,
            sites,
            app_rules,
            site_rules,
            caption=f"Recorded usage · {period} · {self.timezone}",
        )

    def options(self):
        return LogFilter(start=self.day, end=self.day, timezone=self.timezone, limit=self.limit)

    def show_today(self):
        self.select_day(QDate(datetime.now(ZoneInfo(self.timezone)).date()), follow_today=True)

    def select_day(self, selected: QDate, *, follow_today=False):
        if self.masked:
            return
        if not self.flush():
            with QSignalBlocker(self.date):
                self.date.setDate(QDate(self.day))
            return
        with QSignalBlocker(self.date):
            self.date.setDate(selected)
        self.follow_today = follow_today
        if self.date.date().toPython() != self.day:
            self.day = self.date.date().toPython()
            if self.replay:
                self.replay.limit = 200
                self.replay.clear()
            self.clear_usage()
            self.limit = 200
            self.reflection = None
            self.loaded_day = None
            self._load_editor()
        self.requested.emit("query", self.route)

    def load_more(self):
        if not self.masked:
            self.limit = min(10_000, self.limit + 200)
            self.requested.emit("query", self.route)

    def render(self, facts, entries: list[ActivityEntry], reflections: list[ReflectionEntry]):
        if self.masked:
            return
        self.caption.setText(f"{self.day:%A, %B %d, %Y} · {self.timezone}")
        self.caption.setToolTip("Corrected (undone) completions are excluded from totals.")
        duration = facts["duration_minutes"]
        self.facts.set_cards(
            (
                ("Tasks completed", facts["task_completion"], "", "done"),
                ("Progress entries", facts["manual"], "", "progress"),
                (
                    "Logged time",
                    f"{duration} minutes" if duration is not None else "Not tracked",
                    "",
                    "time",
                ),
            )
        )
        self.completed.clear()
        self.progress.clear()
        for entry in entries:
            local = entry.occurred_at.astimezone(ZoneInfo(self.timezone))
            context = [
                entry.source_label,
                *((entry.list_name,) if entry.list_name else ()),
                *(f"#{tag}" for tag in entry.tags),
            ]
            if entry.duration_minutes is not None:
                context.append(f"{entry.duration_minutes} minutes ({entry.duration_source})")
            context.append(device_origin_label(entry.origin_device_id, self.local_device_id))
            if entry.kind == "task_completion":
                item_text = f"✓  {local:%H:%M}  {entry.description}\n    " + " · ".join(context)
                target = self.completed
            else:
                item_text = f"↗  {local:%H:%M}  {entry.description}\n    " + " · ".join(context)
                target = self.progress
            item = QListWidgetItem(item_text)
            present_item(
                item,
                entry.description,
                f"{local:%H:%M} · " + " · ".join(context),
                icon="done" if entry.kind == "task_completion" else "progress",
            )
            target.addItem(item)
        total = facts["task_completion"] + facts["manual"]
        for widget, kind, empty in (
            (self.completed, "task_completion", "No tasks completed on this day."),
            (self.progress, "manual", "No progress logged on this day."),
        ):
            if not widget.count():
                item = QListWidgetItem(
                    empty if not facts[kind] else "Load more to see these entries."
                )
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                widget.addItem(item)
        self._size_sections()
        self.more.setVisible(len(entries) < total)
        self.more.setEnabled(self.limit < 10_000)
        self.more.setText(
            f"Showing {len(entries)} of {total} entries · Load more"
            if self.limit < 10_000
            else f"Showing {len(entries)} of {total} entries · Use Activity filters to see more"
        )
        self.reflections = {str(entry.reflection_id): entry for entry in reflections}
        if not self.dirty:
            identifier = str(self.reflection.reflection_id) if self.reflection else None
            self.reflection = self.reflections.get(identifier)
            if self.loaded_day != self.day:
                self.reflection = next(iter(reflections), None)
            self.loaded_day = self.day
            with QSignalBlocker(self.chooser):
                self.chooser.clear()
                self.chooser.addItem("New reflection", None)
                for entry in reflections:
                    self.chooser.addItem(
                        entry.title or "Untitled reflection", str(entry.reflection_id)
                    )
                identifier = str(self.reflection.reflection_id) if self.reflection else None
                self.chooser.setCurrentIndex(max(0, self.chooser.findData(identifier)))
            # Refreshes must preserve cursor, selection, and the user's place in the draft.
            self._load_editor()

    def _load_editor(self):
        entry = self.reflection if not self.masked else None
        for control, text in (
            (self.title, entry.title if entry else ""),
            (self.body, entry.body if entry else ""),
        ):
            current = control.text() if control is self.title else control.toPlainText()
            if current != text:
                with QSignalBlocker(control):
                    control.setText(text) if control is self.title else control.setPlainText(text)
        self.saved.setText("Saved on this device" if entry else "")

    def choose_reflection(self, _index):
        if self.masked:
            return
        identifier = self.chooser.currentData()
        if not self.flush():
            with QSignalBlocker(self.chooser):
                current = str(self.reflection.reflection_id) if self.reflection else None
                self.chooser.setCurrentIndex(max(0, self.chooser.findData(current)))
            return
        self.reflection = self.reflections.get(identifier)
        with QSignalBlocker(self.chooser):
            self.chooser.setCurrentIndex(max(0, self.chooser.findData(identifier)))
        self._load_editor()

    def changed(self):
        if self.masked:
            return
        if self.reflection is None:
            self.reflection = self.new_reflection()
        self.dirty = True
        self.saved.setText("Saving on this device…")
        self.timer.start()

    def flush(self):
        if self.masked or not self.dirty:
            return True
        self.timer.stop()
        try:
            entry = ReflectionEntry.model_validate(
                {
                    **self.reflection.model_dump(),
                    "title": self.title.text(),
                    "body": self.body.toPlainText(),
                }
            )
        except ValueError:
            self.saved.setText(
                "Not saved: writing must be at most 20,000 characters. Shorten it and try again."
            )
            return False
        self.requested.emit(self.save_action, entry)
        return not self.dirty

    def new_reflection(self):
        return ReflectionEntry(display_date=self.day)

    def reflection_saved(self, entry):
        self.reflection = entry
        self.dirty = False
        self.saved.setText("Saved on this device")

    def set_private(self, private):
        if private == self.masked:
            return
        if private:
            self.flush()
            if self.dirty:
                self.private_draft = (self.title.text(), self.body.toPlainText())
        self.masked = private
        if self.replay:
            self.replay.set_private(private)
            self.day_stats.setVisible(not private)
        if private:
            self.completed.clear()
            self.progress.clear()
            self.clear_usage()
            self.caption.clear()
            self.listening.clear()
            self.listening.hide()
            self.facts.setPlainText("Logging is hidden for privacy.")
            with QSignalBlocker(self.chooser):
                self.chooser.clear()
        self._load_editor()
        if not private and self.private_draft:
            with QSignalBlocker(self.title), QSignalBlocker(self.body):
                self.title.setText(self.private_draft[0])
                self.body.setPlainText(self.private_draft[1])
            self.private_draft = None
            self.saved.setText(
                "Not saved. Your writing remains here; saving will retry when you edit or navigate."
            )
