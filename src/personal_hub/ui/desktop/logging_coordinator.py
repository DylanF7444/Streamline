"""Connect private Logging presentation to the local controller, never providers."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from personal_hub.browser_time.contracts import BrowserTimeSettings
from personal_hub.logging.weekly_review import week_bounds
from personal_hub.screen_time.contracts import ScreenTimeSettings
from personal_hub.ui.desktop.controls import WheelSafeSpinBox
from personal_hub.ui.desktop.database_access import try_database_access
from personal_hub.ui.desktop.notes import HelpNote


class LoggingCoordinator:
    def __init__(self, controller, window, *, refresh_home=None):
        self.controller = controller
        self.window = window
        self.view = window.logging_workspace
        self.view.local_device_id = controller.sync_service.device_id()
        self.view.daily.local_device_id = self.view.local_device_id
        self.view.daily.replay.controller = controller
        self.view.daily.replay.local_device_id = self.view.local_device_id
        self.view.weekly.local_device_id = self.view.local_device_id
        self.refresh_home = refresh_home
        self._reflection_day_initialized = False
        self.view.requested.connect(self.handle)
        self.view.privacy_changed.connect(lambda private: self.refresh() if not private else None)
        window.destination_changed.connect(self.destination_changed)
        self._build_settings()

    def _build_settings(self):
        # Settings is already a scrolling page; keep history controls together.
        panel = QWidget()
        panel.setAccessibleName("Logging privacy and history")
        layout = QVBoxLayout(panel)
        label = HelpNote(
            "Logging history is kept until you delete it.",
            (("Task cleanup", "Completed-task cleanup preserves Activity and reflections."),),
            glyph="Activity",
        )
        layout.addWidget(label)
        self.reflection_sync = QCheckBox("Include private reflections\nin shared-folder sync")
        self.reflection_sync.setAccessibleName(
            "Explicitly include private reflections in shared-folder sync"
        )
        self.reflection_sync.setChecked(
            self.controller.settings_repository.get("logging.sync_reflections", False) is True
        )
        self.reflection_sync.toggled.connect(self.controller.set_reflection_sync)
        layout.addWidget(self.reflection_sync)
        help_label = HelpNote(
            "Reflections stay on this device unless you turn this on.",
            (
                ("Default", "Off on each device. Activity follows enabled shared-folder sync."),
                (
                    "Protection",
                    "Reflections use your selected sync protection, including plaintext in No passphrase mode.",
                ),
                (
                    "Turning off",
                    "Stops sending and receiving reflections here. Copies already shared remain on other devices and in their sync files.",
                ),
            ),
            glyph="privacy",
        )
        layout.addWidget(help_label)
        line = QVBoxLayout()
        self.days = WheelSafeSpinBox()
        self.days.setRange(0, 36500)
        self.days.setSpecialValueText("Keep until deleted")
        self.days.setSuffix(" days")
        self.days.setAccessibleName("Logging history age for explicit deletion")
        self.days.valueChanged.connect(self._invalidate_preview)
        line.addWidget(self.days)
        preview = QPushButton("Preview Logging deletion")
        preview.setAccessibleName("Preview Logging history deletion")
        preview.clicked.connect(self.preview)
        line.addWidget(preview)
        self.apply_button = QPushButton("Delete previewed history")
        self.apply_button.setAccessibleName("Delete previewed Activity and reflections")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.apply_retention)
        line.addWidget(self.apply_button)
        layout.addLayout(line)
        self.preview_label = QLabel(
            "No Logging retention policy is enabled. Preview before deleting history."
        )
        self.preview_label.setWordWrap(True)
        layout.addWidget(self.preview_label)
        self.previewed = None
        self.preview_time = None
        # _build_page provides a scroll area with the actual vertical layout.
        self.window.add_settings_panel("privacy", panel)

    def _invalidate_preview(self, *_):
        self.previewed = None
        self.apply_button.setEnabled(False)

    def preview(self):
        from datetime import UTC, datetime

        if self.view.masked or not self.view.flush():
            return
        self.preview_time = datetime.now(UTC)
        self.previewed = self.controller.logging_retention(
            days=self.days.value() or None, now=self.preview_time
        )
        self.preview_label.setText(
            f"Will remove {self.previewed['activity']} Activity entries and {self.previewed['reflections']} reflections. Tasks will remain."
        )
        self.apply_button.setEnabled(self.days.value() > 0 and any(self.previewed.values()))

    def apply_retention(self):
        if self.view.masked or self.previewed is None or not self.view.flush():
            return
        current = self.controller.logging_retention(days=self.days.value(), now=self.preview_time)
        if current != self.previewed:
            self.preview()
            self.preview_label.setText(
                "History changed. Review the refreshed preview before deleting."
            )
            return
        self.controller.logging_retention(days=self.days.value(), now=self.preview_time, apply=True)
        if self.view.reflection and not self.controller.reflection_repository.get(
            self.view.reflection.reflection_id
        ):
            self.view.reflection = None
            self.view.dirty = False
            self.view._load_editor()
        self._invalidate_preview()
        self.preview_label.setText("Previewed Logging history deleted. Task items were preserved.")
        self.refresh_home() if self.refresh_home else self.refresh()

    def destination_changed(self, destination):
        preferences = self.window.workspace_mode_preferences()
        settings = self.controller.settings_repository
        if settings.get("workspace_modes", None) != preferences:
            settings.set("workspace_modes", preferences)
        if destination in self.view.pages:
            self.refresh(destination=destination)

    def refresh(self, *, destination=None):
        view = self.view
        if self.controller.is_closed:
            return
        view.timezone = self.controller.settings.default_timezone
        view.daily.timezone = view.timezone
        view.weekly.timezone = view.timezone
        if not self._reflection_day_initialized:
            with QSignalBlocker(view.reflection_date):
                view.reflection_date.setDate(QDate(datetime.now(ZoneInfo(view.timezone)).date()))
            self._reflection_day_initialized = True
        if view.masked:
            return
        if view.daily.follow_today:
            today = datetime.now(ZoneInfo(view.timezone)).date()
            if view.daily.day != today:
                view.daily.show_today()
        if view.weekly.follow_today:
            today = datetime.now(ZoneInfo(view.timezone)).date()
            if view.weekly.day != week_bounds(today)[0]:
                view.weekly.show_today()
        if destination is not None:
            # Task/list choices are maintained by full mutation refreshes.
            # Navigation only needs the requested history projection.
            self.query(destination)
            return
        if view.reflection and not view.dirty:
            current = self.controller.reflection_repository.get(view.reflection.reflection_id)
            if current != view.reflection:
                view.reflection = current
                view._load_editor()
        view.tasks = tuple(
            (str(task.task_id), task.title) for task in self.controller.list_tasks(limit=10_000)
        )
        lists = {str(item.list_id): item.name for item in self.controller.list_task_lists()}
        for identifier, label in self.controller.activity_repository.list_context():
            lists.setdefault(identifier, label)
        view.lists = tuple(lists.items())
        for filters in view.filters.values():
            selected = filters.task_list.currentData()
            with QSignalBlocker(filters.task_list):
                filters.task_list.clear()
                filters.task_list.addItem("All lists", None)
                for identifier, name in view.lists:
                    filters.task_list.addItem(name, identifier)
                filters.task_list.setCurrentIndex(max(0, filters.task_list.findData(selected)))
        selected_task = view.reflection_task.currentData()
        with QSignalBlocker(view.reflection_task):
            view.reflection_task.clear()
            view.reflection_task.addItem("No linked task", None)
            for identifier, name in view.tasks:
                view.reflection_task.addItem(name, identifier)
            if selected_task and view.reflection_task.findData(selected_task) < 0:
                view.reflection_task.addItem("Original task unavailable", selected_task)
            view.reflection_task.setCurrentIndex(
                max(0, view.reflection_task.findData(selected_task))
            )
        with QSignalBlocker(self.reflection_sync):
            self.reflection_sync.setChecked(
                self.controller.settings_repository.get("logging.sync_reflections", False) is True
            )
        for name in view.pages:
            self.query(name)

    def query(self, name):
        if self.view.masked or (
            name == "Weekly review" and self.window.active_destination != "Weekly review"
        ):
            return
        try:
            if name == "Weekly review":
                review = self.controller.weekly_review(
                    self.view.weekly.day,
                    limit=self.view.weekly.limit,
                )
                self.view.weekly.render_review(review)
                self.render_usage(self.view.weekly, apps=review.apps, sites=review.sites)
                self.render_listening(self.view.weekly, review.start, review.end)
                self.view.statuses[name].setText("")
                return
            if name == "Summary":
                options = self.view.daily.options()
                self.view.daily.render(
                    self.controller.activity_summary(options),
                    self.controller.list_activity(options),
                    self.controller.list_reflections(options.model_copy(update={"limit": 10_000})),
                )
                self.render_usage(self.view.daily)
                self.render_listening(self.view.daily, self.view.daily.day, self.view.daily.day)
                # Day Replay is the costly projection; navigation to Summary builds it.
                if self.window.active_destination == "Summary":
                    self.render_replay()
                self.view.statuses[name].setText("")
                return
            options = self.view.filters[name].options(
                self.view.timezone, limit=self.view.limits[name]
            )
            if name == "Activity":
                self.view.render_activity(self.controller.list_activity(options))
            elif name == "Reflection":
                self.view.render_reflections(self.controller.list_reflections(options))
        except (ValueError, OverflowError):
            self.clear_usage(name)
            self.view.statuses[name].setText("Choose a valid date range and filters.")
        except (SQLAlchemyError, OSError, RuntimeError):
            self.clear_usage(name)
            self.view.statuses[name].setText("Logging could not be loaded. Try again.")

    def clear_usage(self, name):
        if name in ("Summary", "Weekly review"):
            page = self.view.daily if name == "Summary" else self.view.weekly
            page.listening.clear()
            page.listening.hide()
        if name == "Summary":
            self.view.daily.replay.clear()
        if name in ("Summary", "Weekly review"):
            (self.view.daily if name == "Summary" else self.view.weekly).clear_usage()

    def render_replay(self):
        panel = self.view.daily.replay
        panel.sync_provider_filters()
        panel.set_projection(
            self.controller.day_replay(
                self.view.daily.day,
                visible_sources=panel.sources(),
                limit=panel.limit,
                timezone=panel.timezone.currentData(),
            )
        )

    def render_listening(self, page, start, end):
        values = self.controller.playback_repository.summary(
            start, end, self.controller.settings.default_timezone
        )
        totals = {}
        for device, _app, _artist, _title, seconds, _count in values:
            totals[device] = totals.get(device, 0) + seconds
        local = self.controller.sync_service.device_id()
        names = {
            source.source_id: source.name for source in self.controller.metrics_repository.sources()
        }
        page.listening.set_note(
            "Media playing · "
            + " · ".join(
                ("This PC" if device == local else names.get(device, f"Device {device[:12]}"))
                + f" {seconds // 3600}h {(seconds % 3600) // 60}m"
                for device, seconds in sorted(totals.items())
            ),
            (
                ("Overlap", "Devices and sessions can play at the same time."),
                ("Sound", "Playing does not show that sound was audible."),
                ("Device IDs", ", ".join(sorted(totals))),
            )
            if totals
            else (),
        )
        page.listening.setVisible(bool(totals) and not self.view.masked)

    def render_usage(self, page, *, apps=None, sites=None):
        options = page.options()
        if apps is None:
            apps = self.controller.screen_time_repository.summary(
                options.start, options.end, options.timezone
            )
        if sites is None:
            sites = self.controller.browser_time_repository.summary(
                options.start, options.end, options.timezone
            )
        settings = []
        for model, key in (
            (ScreenTimeSettings, "screen_time.settings"),
            (BrowserTimeSettings, "browser_time.settings"),
        ):
            try:
                settings.append(
                    model.model_validate(self.controller.settings_repository.get(key, {}))
                )
            except ValueError:
                settings.append(model(start_on_open=False))
        page.set_usage_details(
            apps,
            sites,
            settings[0].rules,
            settings[1].rules,
            visible=page.route == "Weekly review" or settings[0].overview_card,
        )

    def handle(self, action, payload):
        if self.view.masked:
            return
        try:
            if action == "replay_query":
                self.render_replay()
            elif action == "replay_open":
                self.window.show_destination(payload.destination)
                if payload.destination == "Activity":
                    entry = self.controller.activity_repository.get(payload.record_id)
                    if entry:
                        self.view.render_activity([entry])
                        for index in range(self.view.activity_list.count()):
                            item = self.view.activity_list.item(index)
                            if item.data(Qt.ItemDataRole.UserRole) == payload.record_id:
                                self.view.activity_list.setCurrentItem(item)
                                self.view.edit_activity()
                                break
                elif payload.kind == "travel":
                    travel = self.window.metrics_page.travel
                    travel.source.setCurrentIndex(travel.source.findData(payload.device_id))
                    travel.day.setDate(QDate(self.view.daily.day))
                    travel.period.setCurrentIndex(0)
                    self.window.metrics_page.tabs.setCurrentWidget(travel)
                elif payload.destination == "Screen time":
                    page = self.window.screen_time_page
                    with QSignalBlocker(page.start_date), QSignalBlocker(page.end_date):
                        page.start_date.setDate(QDate(self.view.daily.day))
                        page.end_date.setDate(QDate(self.view.daily.day))
                    page.refresh()
                elif payload.destination == "Listening history":
                    page = self.window.listening_page
                    with QSignalBlocker(page.start), QSignalBlocker(page.end):
                        page.start.setDate(QDate(self.view.daily.day))
                        page.end.setDate(QDate(self.view.daily.day))
                    page.filters_changed()
                elif payload.kind == "steps":
                    page = self.window.metrics_page
                    page.metric_choice.setCurrentIndex(page.metric_choice.findData("steps"))
                    page.source.setCurrentIndex(page.source.findData(payload.device_id))
                    page.start.setDate(QDate(self.view.daily.day))
                    page.end.setDate(QDate(self.view.daily.day))
                    page.tabs.setCurrentIndex(0)
                elif payload.kind == "calendar":
                    self.window._open_calendar_date(self.view.daily.day)
            elif action == "query":
                self.query(payload)
            elif action == "refresh_weekly_review":
                self.refresh(destination="Weekly review")
            elif action == "refresh_weekly_review_tick":
                with try_database_access(self.controller) as ready:
                    if ready:
                        self.refresh(destination="Weekly review")
            elif action == "save_activity":
                entry, values = payload["entry"], payload["values"]
                if entry:
                    self.controller.update_activity(str(entry.entry_id), **values)
                else:
                    # Missing optional context can inherit the linked task's context.
                    values = {
                        key: value for key, value in values.items() if value not in (None, ())
                    }
                    self.controller.log_progress(**values)
                payload["dialog"].accept()
                self.refresh_home() if self.refresh_home else self.refresh()
            elif action == "delete_activity":
                self.controller.delete_activity(payload)
                self.refresh_home() if self.refresh_home else self.refresh()
            elif action == "save_reflection":
                self.view.reflection_saved(self.controller.save_reflection(payload))
                self.query("Reflection")
                self.query("Summary")
                self.query("Weekly review")
            elif action == "save_daily_reflection":
                self.view.daily.reflection_saved(self.controller.save_reflection(payload))
                self.query("Summary")
                self.query("Reflection")
                self.query("Weekly review")
            elif action == "save_weekly_reflection":
                self.view.weekly.reflection_saved(self.controller.save_reflection(payload))
                self.query("Weekly review")
                self.query("Reflection")
                self.query("Summary")
            elif action == "weekly_metric":
                identifier, enabled = payload
                selected = set(self.view.weekly.selected_metrics)
                selected.add(identifier) if enabled else selected.discard(identifier)
                if len(selected) > 64:
                    self.view.statuses["Weekly review"].setText("Choose up to 64 review metrics.")
                    self.view.weekly.metric_changed()
                    return
                self.controller.settings_repository.set("logging.weekly_metrics", sorted(selected))
                self.query("Weekly review")
            elif action == "open_review_day":
                if self.view.flush():
                    self.view.daily.select_day(QDate(payload))
                    self.window.show_destination("Summary")
            elif action == "delete_reflection":
                self.controller.delete_reflection(payload)
                self.view.reflection = None
                self.view.dirty = False
                self.view._load_editor()
                self.query("Reflection")
                self.query("Summary")
                self.query("Weekly review")
            elif action == "open_task":
                if self.controller.get_task(payload):
                    self.window.show_destination("Tasks")
                    self.window.open_task_editor(payload)
                else:
                    self.view.statuses["Activity"].setText(
                        "Original task is no longer available. History is preserved."
                    )
            elif action == "navigate":
                self.window.show_destination(payload)
        except (ValueError, KeyError, TypeError, SQLAlchemyError, OSError, RuntimeError):
            if action == "save_activity":
                payload["dialog"].status.setText(
                    "Could not save. Enter a description, valid simple tags, and notes of at most 20,000 characters."
                )
            elif action == "save_reflection":
                self.view.saved.setText("Not saved. Your writing remains in the editor; try again.")
            elif action == "save_daily_reflection":
                self.view.daily.saved.setText(
                    "Not saved. Your writing remains in the editor; try again."
                )
            elif action == "save_weekly_reflection":
                self.view.weekly.saved.setText(
                    "Not saved. Your writing remains in the editor; try again."
                )
            elif action == "weekly_metric":
                self.view.weekly.metric_changed()
                self.view.statuses["Weekly review"].setText(
                    "Metric selection could not be saved. Try again."
                )
            else:
                self.view.statuses["Activity"].setText("Logging could not be updated. Try again.")
