"""Accessible screen-time review, explicit recording consent and local controls."""

from contextlib import suppress
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidgetItem,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from personal_hub.app_icons import AppIconStore
from personal_hub.screen_time.categories import usage_label
from personal_hub.screen_time.collector import Observation, ScreenTimeRecorder, WindowsObserver
from personal_hub.screen_time.contracts import AppRule, ScreenTimeSettings
from personal_hub.screen_time.names import friendly_name
from personal_hub.screen_time.repository import bounds
from personal_hub.screen_time.switches import SwitchRecorder
from personal_hub.ui.desktop.browser_time_panel import BrowserTimePanel
from personal_hub.ui.desktop.controls import WheelSafeDateEdit, WheelSafeSpinBox
from personal_hub.ui.desktop.database_access import try_database_access
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.recording_indicator import RecordingIndicator
from personal_hub.ui.desktop.screen_time_widgets import (
    Moment,
    Named,
    action,
    clear_table,
    quiet_table,
    short_duration,
    text_label,
)
from personal_hub.ui.desktop.screen_time_workspace import ScreenTimeWorkspace
from personal_hub.ui.desktop.usage_categories import (
    category_picker,
    restore_usage_selection,
    selected_identity,
    set_usage_identities,
)
from personal_hub.ui.desktop.usage_icons import UsageIconCache


def duration(seconds):
    return f"{seconds // 3600}h {(seconds % 3600) // 60}m {seconds % 60}s"


class UsageTimeline(QWidget):
    def __init__(self):
        super().__init__()
        self.segments = []
        self.setMinimumHeight(42)
        self.setAccessibleName(
            "Day timeline; gaps are unrecorded. Exact intervals follow in the table."
        )

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#252a33"))
        for start, end in self.segments:
            painter.fillRect(
                int(start * self.width()),
                5,
                max(1, int((end - start) * self.width())),
                self.height() - 10,
                QColor("#53bda4"),
            )


class ScreenTimePage(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setAccessibleName("Screen time")
        self.private = False
        self.locked = False
        self.icon_cache = UsageIconCache()
        self.controller = None
        self.window = parent
        self.status = text_label("Paused · Record foreground app usage on this PC")
        self.combined_button = action(
            "Create or review a total across devices", self.open_combined_metrics
        )
        self.toggle = action("Start recording screen time", self.toggle_recording)
        self.settings_group = QGroupBox("App recording and privacy")
        form = QFormLayout(self.settings_group)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow(
            HelpNote(
                "Records app names and times while Hub runs, including in the tray.",
                (
                    ("Recorded", "App names, durations and the time of each app switch."),
                    ("Not recorded", "Window titles, text, screenshots and website addresses."),
                    ("App switch", "Counts after the new app stays in front for one second."),
                    ("Gaps", "Idle and unavailable periods."),
                ),
                glyph="privacy",
            )
        )
        self.startup = QCheckBox("Start recording when Hub opens")
        self.card = QCheckBox("Show screen and website time in Daily overview")
        self.idle = WheelSafeSpinBox()
        self.idle.setRange(30, 1800)
        self.idle.setSuffix(" seconds")
        self.exclusions = QLineEdit()
        self.exclusions.setMaxLength(160 * 256)
        self.exclusions.setPlaceholderText("passwordmanager.exe, banking.exe")
        form.addRow(self.card)
        form.addRow("Pause after no input", self.idle)
        form.addRow("Exclude executable names", self.exclusions)
        self.save = QPushButton("Save recording settings")
        self.save.clicked.connect(self.save_settings)
        form.addRow(self.save)
        self.settings_feedback = text_label()
        form.addRow(self.settings_feedback)
        self.start_date = WheelSafeDateEdit(QDate.currentDate())
        self.end_date = WheelSafeDateEdit(QDate.currentDate())
        for control in (self.start_date, self.end_date):
            control.setCalendarPopup(True)
            control.setMaximumDate(QDate(9999, 12, 30))
        self.timeline = UsageTimeline()
        self.sessions = quiet_table(
            "App intervals", ["Started", "Ended", "App", "Device", "Duration"]
        )
        self.limit = 200
        self.detail_caption = text_label()
        self.more = action("Load more intervals", self.load_more)
        self.rules_group = QGroupBox("App display and category")
        rule_form = QFormLayout(self.rules_group)
        rule_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.rule_app, self.rule_name = QLineEdit(), QLineEdit()
        self.rule_category = category_picker()
        for editor in (self.rule_app, self.rule_name):
            editor.setMaxLength(160)
        rule_form.addRow("Executable name", self.rule_app)
        rule_form.addRow("Display name", self.rule_name)
        rule_form.addRow("Category", self.rule_category)
        self.rule_save = QPushButton("Save app rule")
        self.rule_save.clicked.connect(self.save_rule)
        rule_form.addRow(self.rule_save)
        self.rule_reset = action("Use automatic app category", self.reset_rule_category)
        rule_form.addRow(self.rule_reset)
        self.rule_feedback = text_label("Changes apply to all saved usage for this app.")
        rule_form.addRow(self.rule_feedback)
        self.delete = action("Preview app history deletion", self.delete_history)
        self.browser = BrowserTimePanel(self)
        self.workspace = ScreenTimeWorkspace(self)
        self.settings_button = self.workspace.settings
        for editor in (self.start_date, self.end_date):
            editor.dateChanged.connect(self.query_changed)
        self.filter.textChanged.connect(self.query_changed)
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.tick)
        # Foreground changes are observed immediately, then confirmed after one second.
        self.switch_timer = QTimer(self)
        self.switch_timer.setSingleShot(True)
        self.switch_timer.timeout.connect(self.observe_switch)

    def open_combined_metrics(self):
        if self.window and not self.private and not self.locked:
            self.window.show_destination("Metrics")
            page = self.window.metrics_page
            page.tabs.setCurrentWidget(page.combined_tab)

    def bind(self, controller, window):
        self.controller, self.window = controller, window
        self.icon_cache.phone_store = controller.phone_usage_repository.icons
        self.icon_cache.app_store = AppIconStore(controller.settings.data_dir)
        for view in (
            window.logging_workspace.daily.replay,
            window.logging_workspace.daily.usage_charts,
            window.logging_workspace.weekly,
            window.logging_workspace.weekly.usage_charts,
            window.listening_page,
        ):
            view.identify = self.identify
        try:
            self.settings = ScreenTimeSettings.model_validate(
                controller.settings_repository.get("screen_time.settings", {})
            )
        except ValueError:
            self.settings = ScreenTimeSettings(start_on_open=False)
        migration_key = "screen_time.daily_overview_cards_enabled"
        if not controller.settings_repository.get(migration_key, False):
            self.settings = self.settings.model_copy(update={"overview_card": True})
            try:
                controller.settings_repository.set(
                    "screen_time.settings", self.settings.model_dump(mode="json")
                )
                controller.settings_repository.set(migration_key, True)
            except SQLAlchemyError:
                self.status.setText("Could not enable time cards in Daily overview settings.")
        self.startup.setChecked(self.settings.start_on_open)
        self.card.setChecked(self.settings.overview_card)
        self.idle.setValue(self.settings.idle_seconds)
        self.exclusions.setText(", ".join(self.settings.excluded_apps))
        self.observer = WindowsObserver()
        self.recorder = ScreenTimeRecorder(controller.screen_time_repository, self.settings)
        self.switches = SwitchRecorder(
            controller.usage_event_repository, controller.sync_service.device_id(), self.settings
        )
        controller.screen_time_runtime = self.recorder
        self.browser.bind(controller)
        self.tray_action = QAction("Start screen-time recording", window)
        self.tray_action.triggered.connect(self.toggle_recording)
        window.tray_controller.menu.insertAction(
            window.tray_controller.quit_action, self.tray_action
        )
        self.indicator = RecordingIndicator(self, window.tray_controller)
        window.destination_changed.connect(
            lambda destination: self.refresh() if destination == "Screen time" else None
        )
        self.daily_label = window.logging_workspace.daily.daily_usage_help
        window.logging_workspace.daily.date.dateChanged.connect(
            lambda: self.refresh(background=True)
        )
        self.startup.toggled.connect(self.save_startup_preference)
        if self.settings.start_on_open and self.observer.supported and not window.locked:
            self.recorder.running = True
        self.observer.watch(lambda: self.switch_timer.start(0))
        self.timer.start()
        self.tick()

    def identify(self, kind, identity, device=None):
        """The readable name and icon of a recorded app, site or media player."""
        if kind == "site_usage":
            name = usage_label(identity, self.browser.settings.rules, website=True)[0]
            if name == identity:
                name = friendly_name(identity, website=True)
            return name, self.icon_cache.website_icon(identity)
        name = self.workspace.application_label(identity, device)[0]
        # Packaged media players report an application ID; their icon is the program's.
        program = f"{name}.exe" if kind == "playback" and "!" in identity else identity
        return name, self.icon_cache.application_icon(
            program, source_ids=(device,) if device else ()
        )

    def save_startup_preference(self, enabled):
        if self.private or not self.controller or self.locked:
            return
        try:
            stored = ScreenTimeSettings.model_validate(
                self.controller.settings_repository.get("screen_time.settings", {})
            ).model_copy(update={"start_on_open": enabled})
            self.controller.settings_repository.set(
                "screen_time.settings", stored.model_dump(mode="json")
            )
            self.settings = self.recorder.settings = stored
            self.settings_feedback.setText("Startup preference saved for the next launch.")
        except (ValueError, SQLAlchemyError):
            with QSignalBlocker(self.startup):
                self.startup.setChecked(self.settings.start_on_open)
            self.status.setText("Could not save startup preference. Try again.")
            self.settings_feedback.setText(self.status.text())

    def toggle_recording(self):
        if not self.controller or self.controller.is_closed or self.window.locked:
            return
        if self.recorder.running:
            self.recorder.pause()
        elif self.observer.supported:
            self.recorder.reset()
            self.recorder.running = True
        else:
            self.status.setText("Automatic screen-time collection requires Windows.")
            return
        self.tick()

    def observe_switch(self, observation=None):
        """In-memory only, so a busy database never delays or loses a switch time."""
        if not self.controller or self.controller.is_closed:
            return
        self.switches.settings = self.settings
        if not self.recorder.running:
            self.switches.stop()
            return
        if self.window.locked:
            self.switches.interrupt()
            return
        try:
            wait = self.switches.observe(observation or self.observer.sample())
        except OSError:
            self.switches.interrupt()
            return
        if wait is not None:
            self.switch_timer.start(int(wait * 1000) + 50)

    def save_switches(self):
        if self.switches.due() or not self.recorder.running or self.workspace.wants(4):
            self.switches.flush()

    def tick(self):
        if not self.controller or self.controller.is_closed:
            return
        with try_database_access(self.controller) as ready:
            if ready:
                self._tick()

    def _tick(self):
        try:
            observation = Observation(None)
            if self.window.locked:
                self.recorder.reset()
            elif self.recorder.running or self.browser.runtime.running:
                observation = self.observer.sample()
                if self.recorder.running:
                    if (
                        observation.app
                        and observation.executable_path
                        and observation.app.casefold() not in self.settings.excluded_apps
                        and not self.private
                        and not self.locked
                    ):
                        self.icon_cache.application_icon(
                            observation.app, observation.executable_path
                        )
                    self.recorder.observe(observation)
            self.observe_switch(observation)
            self.save_switches()
            self.browser.tick(observation)
            self.refresh(background=True)
        except (OSError, ValueError, SQLAlchemyError):
            self.recorder.pause()
            self.browser.runtime.pause()
            self.recorder.state = self.browser.runtime.recorder.state = "error"
            self.recorder.status = self.browser.runtime.recorder.status = (
                "Storage error; start to retry"
            )
            self.indicator.update()
            self.status.setText(
                "Recording paused because a sample could not be saved. Start to retry."
            )

    def save_settings(self):
        if self.private or not self.controller:
            return
        try:
            updated = ScreenTimeSettings(
                start_on_open=self.startup.isChecked(),
                overview_card=self.card.isChecked(),
                idle_seconds=self.idle.value(),
                rules=self.settings.rules,
                excluded_apps=tuple(
                    x.strip().casefold() for x in self.exclusions.text().split(",") if x.strip()
                ),
            )
            self.controller.settings_repository.set(
                "screen_time.settings", updated.model_dump(mode="json")
            )
            self.settings = self.recorder.settings = updated
            self.recorder.reset()
            self.refresh()
            self.settings_feedback.setText("Recording settings saved.")
        except (ValueError, SQLAlchemyError):
            self.status.setText("Could not save settings. Use executable names without paths.")
            self.settings_feedback.setText(self.status.text())

    def save_rule(self):
        self.update_rule_category(self.rule_category.currentText().strip())

    def reset_rule_category(self):
        self.update_rule_category(None)

    def edit_selected_rule(self):
        if self.private or self.locked or not self.controller:
            return
        app = selected_identity(self.apps)
        if app is None:
            self.status.setText("Select an app in Top apps and categories first.")
            return
        if len(app) > self.rule_app.maxLength():
            self.status.setText("This phone package name is too long for a local app rule.")
            return
        rule = self.settings.rules.get(app.casefold(), AppRule())
        self.rule_app.setText(app)
        self.rule_name.setText(rule.name)
        self.rule_category.setCurrentText(usage_label(app, self.settings.rules)[1])
        self.rule_feedback.setText(
            "Choose a category or type your own. Changes apply to all saved usage for this app."
        )
        self.workspace.open_editor(self)
        self.rule_category.setFocus()

    def update_rule_category(self, category):
        if self.private or self.locked or not self.controller:
            return
        try:
            stored = ScreenTimeSettings.model_validate(
                self.controller.settings_repository.get("screen_time.settings", {})
            )
            rules = dict(stored.rules)
            app = self.rule_app.text().strip().casefold()
            rules[app] = AppRule(
                name=self.rule_name.text().strip(),
                category=category,
            )
            updated = ScreenTimeSettings.model_validate({**stored.model_dump(), "rules": rules})
            self.controller.settings_repository.set(
                "screen_time.settings", updated.model_dump(mode="json")
            )
            self.settings = self.recorder.settings = updated
            self.refresh()
            self.rule_category.setCurrentText(usage_label(app, updated.rules)[1])
            self.rule_feedback.setText("App category saved. Applied to past and future usage.")
        except (ValueError, SQLAlchemyError):
            self.rule_feedback.setText(
                "Could not save app rule. Check the executable name and category."
            )

    def query_changed(self):
        self.limit = 200
        self.browser.limit = 200
        self.review.expanded = False
        self.browser.review.expanded = False
        self.refresh()

    def show_today(self):
        self.workspace.period.setCurrentIndex(0)
        self.workspace.choose_period(0)

    def load_more(self):
        self.limit = min(10000, self.limit + 200)
        self.refresh()

    @staticmethod
    def fill(table, rows, *, icons=None, icon_column=0):
        rows = tuple(rows)
        fingerprint = (
            rows,
            tuple(icon.cacheKey() if icon else None for icon in icons) if icons else (),
        )
        if getattr(table, "_usage_fingerprint", None) == fingerprint and table.rowCount() == len(
            rows
        ):
            return
        table._usage_fingerprint = fingerprint
        scroll = table.verticalScrollBar().value()
        table.setUpdatesEnabled(False)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                item = QTableWidgetItem(str(value))
                if detail := getattr(value, "detail", ""):
                    item.setToolTip(detail)
                if icons is not None and j == icon_column and icons[i] is not None:
                    item.setIcon(icons[i])
                if j == len(row) - 1:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                table.setItem(i, j, item)
        table.verticalScrollBar().setValue(scroll)
        table.setUpdatesEnabled(True)

    def refresh(self, *_, background=False):
        try:
            self._refresh(background=background)
        except (OSError, ValueError, SQLAlchemyError):
            if hasattr(self, "recorder"):
                self.recorder.pause()
            self.browser.runtime.pause()
            self.recorder.state = self.browser.runtime.recorder.state = "error"
            self.recorder.status = self.browser.runtime.recorder.status = "History unavailable"
            self.indicator.update()
            self.status.setText(
                "Screen-time history is unavailable. Check local storage and retry."
            )
            self.review.clear()
            self.browser.clear()
            self.workspace.clear_timeline()
            self.workspace.update_recording()
            self.window.logging_workspace.daily.clear_usage()

    def _refresh(self, *, background=False):
        if not self.controller or self.controller.is_closed:
            return
        if not background or self.private or self.locked:
            # Navigation, filters and edits always show freshly queried history;
            # phone totals and imports can change completed days at any time.
            self.workspace.clear_caches()
        if not self.private and not self.locked and (not background or self.isVisible()):
            if background:
                self.workspace.refresh_sources_if_stale()
            else:
                self.workspace.refresh_sources()
        self.browser.refresh(background=background)
        self.indicator.update()
        running = self.recorder.running
        self.toggle.setText("Pause recording" if running else "Start recording screen time")
        self.tray_action.setText(
            "Pause screen-time recording" if running else "Start screen-time recording"
        )
        self.status.setText(
            self.recorder.status if not self.private else "Screen-time details hidden"
        )
        self.workspace.update_recording()
        if self.private or self.locked:
            return
        stored = ScreenTimeSettings.model_validate(
            self.controller.settings_repository.get("screen_time.settings", {})
        )
        if stored != self.settings:
            self.settings = self.recorder.settings = stored
            with QSignalBlocker(self.startup):
                self.startup.setChecked(stored.start_on_open)
            self.card.setChecked(stored.overview_card)
            self.idle.setValue(stored.idle_seconds)
            self.exclusions.setText(", ".join(stored.excluded_apps))
        if background and not self.isVisible():
            if self.window.logging_workspace.daily.isVisible():
                self.refresh_daily_usage()
            return
        if self.workspace.wants(2):
            self.workspace.refresh_timeline(sources_ready=True)
            return
        if self.workspace.wants(3):
            if not background and hasattr(self, "shared_usage"):
                self.shared_usage.refresh()
            return
        if self.workspace.wants(4):
            # Long ranges take noticeably longer to read, so only explicit refreshes do it.
            days = self.start_date.date().daysTo(self.end_date.date())
            if not background or days <= 31:
                self.workspace.usage_events.refresh()
            return
        if self.workspace.mode == "settings":
            return
        if background and not (self.workspace.wants(0) or self.workspace.wants(0, history=True)):
            return
        start, end = self.start_date.date().toPython(), self.end_date.date().toPython()
        if end < start:
            self.review.clear()
            self.total.setText("Choose an end date on or after the start date.")
            for table in (self.apps, self.categories, self.sessions):
                clear_table(table)
            self.week.clear()
            self.timeline.segments = []
            self.timeline.update()
            self.detail_caption.clear()
            return
        zone_name = self.controller.settings.default_timezone
        zone = ZoneInfo(zone_name)

        def label(app):
            return self.workspace.application_label(app)

        query = self.filter.text().casefold()

        def matches(app):
            return query in f"{app} {' '.join(label(app))}".casefold()

        summary = self.workspace.summary(start, end, matches=matches, update=True)

        self.total.setText(
            short_duration(sum(summary.values())) if summary else "No recorded usage"
        )
        top_apps = sorted(summary.items(), key=lambda item: -item[1])
        selected_app = selected_identity(self.apps)
        self.fill(
            self.apps,
            [(*label(app), short_duration(seconds)) for app, seconds in top_apps],
            icons=[self.workspace.application_icon(app) for app, _ in top_apps],
        )
        set_usage_identities(self.apps, [app for app, _ in top_apps])
        restore_usage_selection(self.apps, selected_app)
        lower, upper = bounds(start, end, zone_name)
        records = (
            self.workspace.history_records(start, end, limit=self.limit)
            if self.workspace.wants(0, history=True)
            else ()
        )
        selected = [record for record in records if matches(record.identity)]
        category_totals = {}
        for app, seconds in summary.items():
            category = label(app)[1]
            category_totals[category] = category_totals.get(category, 0) + seconds
        self.fill(
            self.categories,
            [
                (category, short_duration(seconds))
                for category, seconds in sorted(category_totals.items(), key=lambda item: -item[1])
            ],
        )
        matching_sessions = selected
        self.fill(
            self.sessions,
            [
                (
                    Moment(max(r.start, lower).astimezone(zone)),
                    Moment(min(r.end, upper).astimezone(zone)),
                    Named(self.workspace.application_label(r.identity, r.device_id)[0], r.identity),
                    self.workspace.device_labels.get(r.device_id, r.device_id),
                    duration(round((min(r.end, upper) - max(r.start, lower)).total_seconds())),
                )
                for r in matching_sessions
            ],
            icons=[
                self.workspace.application_icon(record.identity, record.device_id)
                for record in matching_sessions
            ],
            icon_column=2,
        )
        self.sessions.setAccessibleDescription(
            f"First {self.limit} intervals per device, capped at 10,000; totals cover all matching history."
        )
        span = (upper - lower).total_seconds()
        self.timeline.segments = [
            (
                (max(r.start, lower) - lower).total_seconds() / span,
                (min(r.end, upper) - lower).total_seconds() / span,
            )
            for r in selected
        ]
        self.timeline.update()
        days = [
            end - timedelta(days=i)
            for i in reversed(range(min(7, (end - datetime.min.date()).days + 1)))
        ]
        self.week.set_data(
            [
                (
                    day,
                    sum(
                        value
                        for app, value in self.workspace.summary(day, day).items()
                        if matches(app)
                    ),
                )
                for day in days
            ]
        )
        self.review.update_rows()
        self.refresh_daily_usage()

    def refresh_daily_usage(self):
        daily = self.window.logging_workspace.daily
        repo = self.controller.screen_time_repository
        zone_name = self.controller.settings.default_timezone
        daily_usage = repo.summary(daily.day, daily.day, zone_name)
        site_usage = self.controller.browser_time_repository.summary(
            daily.day, daily.day, zone_name
        )
        daily.set_usage_details(
            daily_usage,
            site_usage,
            self.settings.rules,
            self.browser.settings.rules,
            visible=self.settings.overview_card,
        )

    def set_state(self, *, private=False, locked=False):
        if (private or locked) and hasattr(self, "shared_usage"):
            self.shared_usage.clear_private()
        self.locked = locked
        self.browser.set_state(private=private, locked=locked)
        changed = private != self.private or locked
        self.private = private
        if changed and hasattr(self, "recorder"):
            self.recorder.reset()
        if changed:
            self.icon_cache.clear()
        for table in (self.apps, self.categories, self.sessions):
            clear_table(table)
        self.week.clear()
        self.workspace.clear_timeline()
        self.review.clear()
        self.total.clear()
        self.detail_caption.clear()
        self.timeline.segments = []
        self.timeline.update()
        self.rule_app.clear()
        self.rule_name.clear()
        self.rule_category.setCurrentText("")
        self.rule_feedback.clear()
        self.settings_feedback.clear()
        self.filter.clear()
        self.exclusions.setText(
            ""
            if private or not hasattr(self, "settings")
            else ", ".join(self.settings.excluded_apps)
        )
        for control in (
            self.startup,
            self.card,
            self.idle,
            self.exclusions,
            self.save,
            self.rule_save,
            self.rule_reset,
            self.edit_category,
            self.rule_app,
            self.rule_name,
            self.rule_category,
            self.delete,
            self.filter,
        ):
            control.setEnabled(not private and not locked)
        self.toggle.setEnabled(not locked)
        self.workspace.settings.setEnabled(not private and not locked)
        self.workspace.device_source.setEnabled(not private and not locked)
        self.workspace.error.clear()
        if hasattr(self, "daily_label"):
            self.window.logging_workspace.daily.clear_usage()
        self.refresh()

    def delete_history(self):
        if self.private or not self.controller:
            return
        start, end = self.start_date.date().toPython(), self.end_date.date().toPython()
        try:
            zone = self.controller.settings.default_timezone
            count = self.controller.screen_time_repository.delete_range(
                start, end, zone, preview=True
            )
            events = self.controller.usage_event_repository
            self.switches.flush()
            hours = events.delete_range(start, end, zone, platform="windows", preview=True)
            answer = QMessageBox.question(
                self,
                "Delete screen-time history",
                f"Delete {count} complete sessions and {hours} hour(s) of app switches overlapping "
                "these dates? Sessions and hours crossing the range boundary are deleted in full. "
                "This affects PC screen-time history only.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes and not self.private:
                self.recorder.reset()
                self.controller.screen_time_repository.delete_range(start, end, zone)
                events.delete_range(start, end, zone, platform="windows")
                # Icons of deleted apps must not outlive their history; the rest return by use.
                self.icon_cache.app_store.clear()
                self.icon_cache.clear()
                self.refresh()
        except (ValueError, SQLAlchemyError):
            self.status.setText("Could not delete history. Check the dates and retry.")

    def close_runtime(self):
        self.timer.stop()
        self.switch_timer.stop()
        if hasattr(self, "switches"):
            self.observer.unwatch()
            with suppress(OSError, ValueError, SQLAlchemyError, RuntimeError):
                if not self.controller.is_closed:
                    self.switches.flush()
        if hasattr(self.browser, "runtime"):
            self.browser.runtime.pause()
        if hasattr(self, "recorder"):
            self.recorder.pause()
