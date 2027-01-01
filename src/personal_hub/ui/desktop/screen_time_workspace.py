"""Task-oriented presentation of existing recording, review and rule controls."""

from datetime import datetime, timedelta
from html import escape
from time import monotonic
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from personal_hub.devices import device_name
from personal_hub.screen_time.categories import usage_label
from personal_hub.screen_time.names import friendly_name
from personal_hub.screen_time.review import device_usage_summary, usage_devices
from personal_hub.screen_time.timeline import device_timeline
from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.motion_widgets import SectionMotion, animate_tab_bar
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.screen_time_widgets import (
    CurrentPageStack,
    DayTimelineCanvas,
    Moment,
    Named,
    UsageReview,
    action,
    clear_table,
    quiet_table,
    short_duration,
    text_label,
)
from personal_hub.ui.desktop.usage_events_panel import UsageEventsPanel

# Background ticks re-read completed days once a minute (phone totals and synced
# history can still arrive for them); ranges that include today are reused only
# within one refresh pass. Navigation, filters and edits always query afresh.
PAST_SUMMARY_SECONDS = 60
CURRENT_SUMMARY_SECONDS = 1
LABEL_SECONDS = 60
_CACHE_LIMIT = 256
DEVICES_TAB, EVENTS_TAB = 3, 4
# Exact marks stay readable and bounded; the Unlocks & switches view has every event.
TIMELINE_MARKS = 2000


class ScreenTimeWorkspace:
    def __init__(self, page):
        self.page = page
        self._summary_cache = {}
        self._label_cache = {}
        self.clock = monotonic
        self.mode = "review"
        self.history_kind = 0
        self.timeline_limit = 200
        self.timeline_keys = ()
        self.device_labels = {}
        self.app_icon_sources = {}
        self.return_focus = None
        content = QWidget()
        self.content = content
        page.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        header = QFormLayout()
        header.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        header.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        heading = text_label("Screen time")
        heading.setObjectName("screenTimeTitle")
        font = heading.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        heading.setFont(font)
        header_actions = QHBoxLayout()
        self.settings = action("Settings", self.open_settings)
        layout.addLayout(header)
        self.recording = action("Recording controls")
        self.recording.setCheckable(True)
        self.recording.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        header_actions.addStretch(1)
        header_actions.addWidget(self.recording)
        header_actions.addWidget(self.settings)
        header.addRow(heading, header_actions)
        self.recording_details = QWidget()
        recorder_layout = QFormLayout(self.recording_details)
        recorder_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        recorder_layout.addRow(page.status, page.toggle)
        recorder_layout.addRow(page.browser.status, page.browser.toggle)
        self.recording_details.hide()
        self.recording.toggled.connect(self.recording_details.setVisible)
        layout.addWidget(self.recording_details)
        self.error = text_label()
        self.error.hide()
        layout.addWidget(self.error)
        date_line = QHBoxLayout()
        self.period = WheelSafeComboBox()
        self.period.addItems(["Today", "Yesterday", "Last 7 days", "Custom range"])
        self.period.setAccessibleName("Screen time date range")
        date_line.addWidget(text_label("Date"))
        date_line.addWidget(self.period)
        self.dates_caption = text_label()
        date_line.addWidget(self.dates_caption, 1)
        layout.addLayout(date_line)
        self.custom_dates = QWidget()
        custom = QFormLayout(self.custom_dates)
        custom.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        custom.setContentsMargins(0, 0, 0, 0)
        custom.addRow("From", page.start_date)
        custom.addRow("Through", page.end_date)
        self.custom_dates.hide()
        layout.addWidget(self.custom_dates)
        self.period.currentIndexChanged.connect(self.choose_period)
        for editor in (page.start_date, page.end_date):
            editor.dateChanged.connect(self.dates_changed)

        self.source_controls = QWidget()
        source_line = QFormLayout(self.source_controls)
        source_line.setContentsMargins(0, 0, 0, 0)
        source_line.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.device_source = WheelSafeComboBox()
        self.device_source.setAccessibleName("Screen time devices")
        self.device_source.setMinimumContentsLength(12)
        self.device_source.setSizeAdjustPolicy(
            WheelSafeComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device_source.addItem("All devices", None)
        source_line.addRow("Devices", self.device_source)
        layout.addWidget(self.source_controls)

        self.stack = CurrentPageStack()
        self.stack_motion = SectionMotion(self.stack)
        layout.addWidget(self.stack)
        layout.addStretch(1)
        review_page = QWidget()
        review_layout = QVBoxLayout(review_page)
        review_layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabBar()
        self.tabs.setAccessibleName("Screen time views")
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        for title in ("Apps", "Websites", "Timeline", "Devices", "Unlocks && switches"):
            self.tabs.addTab(title)
        self.tabs.setStyleSheet(
            "QTabBar::tab { border: none; background: transparent; padding: 8px 12px; }"
            "QTabBar::tab:selected { background: transparent; font-weight: bold; }"
        )
        self.tab_indicator = animate_tab_bar(self.tabs)
        review_layout.addWidget(self.tabs)
        self.reviews = CurrentPageStack()
        self.review_motion = SectionMotion(self.reviews)
        review_layout.addWidget(self.reviews)
        self.app_review = UsageReview()
        self.site_review = UsageReview(website=True)
        for owner, review in ((page, self.app_review), (page.browser, self.site_review)):
            owner.review = review
            owner.total, owner.filter, owner.categories, owner.week = (
                review.total,
                review.filter,
                review.categories,
                review.week,
            )
            if owner is page:
                owner.apps = review.items
            else:
                owner.sites = review.items
                review.filter.textChanged.connect(owner.query_changed)
            owner.edit_category = review.edit
            review.edit_requested.connect(owner.edit_selected_rule)
            wrapper = QWidget()
            box = QVBoxLayout(wrapper)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(review)
            history = action("History", lambda _=False, owner=owner: self.open_history(owner))
            box.addWidget(history, 0, Qt.AlignmentFlag.AlignRight)
            self.reviews.addWidget(wrapper)

        self.timeline_page = QWidget()
        timeline_layout = QVBoxLayout(self.timeline_page)
        timeline_layout.setContentsMargins(0, 0, 0, 0)
        timeline_controls = QFormLayout()
        timeline_controls.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.timeline_source = self.device_source
        self.timeline_mode = WheelSafeComboBox()
        self.timeline_mode.setAccessibleName("Timeline device layout")
        self.timeline_mode.addItems(["Separate devices", "Overlap devices"])
        timeline_controls.addRow("View", self.timeline_mode)
        timeline_layout.addLayout(timeline_controls)
        self.timeline_caption = HelpNote(glyph="time")
        timeline_layout.addWidget(self.timeline_caption)
        self.timeline_legend = text_label()
        self.timeline_legend.setTextFormat(Qt.TextFormat.RichText)
        timeline_layout.addWidget(self.timeline_legend)
        self.timeline_daily = text_label()
        timeline_layout.addWidget(self.timeline_daily)
        self.timeline_zoom = action("Zoom to recorded hours", self.zoom_timeline)
        self.timeline_zoom.setCheckable(True)
        timeline_layout.addWidget(self.timeline_zoom, 0, Qt.AlignmentFlag.AlignLeft)
        self.day_timeline = DayTimelineCanvas()
        timeline_layout.addWidget(self.day_timeline)
        self.timeline_detail = text_label(
            "Select an interval below or on the timeline for exact details."
        )
        timeline_layout.addWidget(self.timeline_detail)
        self.timeline_table = quiet_table(
            "Day timeline intervals",
            ["Started", "Ended", "Device", "Kind", "App / website", "Duration"],
        )
        timeline_layout.addWidget(self.timeline_table)
        self.timeline_more = action("Load more day intervals", self.load_timeline)
        timeline_layout.addWidget(self.timeline_more, 0, Qt.AlignmentFlag.AlignLeft)
        self.day_timeline.interval_selected.connect(self.select_interval)
        self.day_timeline.colors_changed.connect(self.update_timeline_legend)
        self.device_source.currentIndexChanged.connect(self.change_device_source)
        self.timeline_mode.currentIndexChanged.connect(
            lambda index: self.day_timeline.set_overlap_devices(index == 1)
        )
        self.timeline_table.currentCellChanged.connect(
            lambda row, *_: self.select_interval(row, select_row=False)
        )
        self.reviews.addWidget(self.timeline_page)
        devices = QWidget()
        self.devices_layout = QVBoxLayout(devices)
        self.devices_layout.setContentsMargins(0, 0, 0, 0)
        self.devices_layout.addWidget(page.combined_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.reviews.addWidget(devices)
        self.usage_events = UsageEventsPanel(self)
        self.reviews.addWidget(self.usage_events)
        self.stack.addWidget(review_page)

        settings_page = QWidget()
        settings_layout = QVBoxLayout(settings_page)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.addWidget(
            action("Back to review", self.back), 0, Qt.AlignmentFlag.AlignLeft
        )
        app_form = page.settings_group.layout()
        app_form.insertRow(0, page.startup)
        app_form.insertRow(
            1,
            HelpNote(
                "Startup choices save right away and apply at the next launch.",
                (("This session", "Use the recording controls above to pause it."),),
            ),
        )
        settings_layout.addWidget(page.settings_group)
        browser_settings = QGroupBox("Browser recording and privacy")
        form = QFormLayout(browser_settings)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow(page.browser.startup)
        form.addRow(
            text_label(
                "Saves immediately for the next launch. Website time overlaps browser app time."
            )
        )
        form.addRow("Pause sites after no input", page.browser.idle)
        form.addRow("Exclude hosts and subdomains", page.browser.exclusions)
        form.addRow(page.browser.save)
        page.browser.settings_feedback = text_label()
        form.addRow(page.browser.settings_feedback)
        settings_layout.addWidget(browser_settings)
        connection = QGroupBox("Browser connection")
        box = QVBoxLayout(connection)
        box.addWidget(
            HelpNote(
                "The optional extension records which site is in front while Hub runs.",
                (
                    ("Recorded", "Hostnames, such as example.com."),
                    (
                        "Not recorded",
                        "Private tabs, local addresses, page titles, full addresses and content.",
                    ),
                    (
                        "After setup",
                        "Turn on recording in the extension yourself. Setup does not do it.",
                    ),
                ),
                glyph="website",
            )
        )
        box.addWidget(page.browser.setup_button, 0, Qt.AlignmentFlag.AlignLeft)
        box.addWidget(page.browser.remove_button, 0, Qt.AlignmentFlag.AlignLeft)
        page.browser.connection_feedback = text_label()
        box.addWidget(page.browser.connection_feedback)
        settings_layout.addWidget(connection)
        rules = QGroupBox("Display names and categories")
        box = QVBoxLayout(rules)
        box.addWidget(
            action("Add or edit app rule", lambda: self.open_editor(page, manual=True)),
            0,
            Qt.AlignmentFlag.AlignLeft,
        )
        box.addWidget(
            action("Add or edit website rule", lambda: self.open_editor(page.browser, manual=True)),
            0,
            Qt.AlignmentFlag.AlignLeft,
        )
        settings_layout.addWidget(rules)
        deletion = QGroupBox("Data management")
        box = QVBoxLayout(deletion)
        self.data_layout = box
        self.deletion_scope = HelpNote(glyph="alert")
        box.addWidget(self.deletion_scope)
        box.addWidget(page.delete, 0, Qt.AlignmentFlag.AlignLeft)
        box.addWidget(page.browser.delete, 0, Qt.AlignmentFlag.AlignLeft)
        settings_layout.addWidget(deletion)
        self.stack.addWidget(settings_page)

        self.history = CurrentPageStack()
        self.history_titles = []
        for owner in (page, page.browser):
            history_page = QWidget()
            box = QVBoxLayout(history_page)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(action("Back to review", self.back), 0, Qt.AlignmentFlag.AlignLeft)
            title = text_label()
            self.history_titles.append(title)
            box.addWidget(title)
            if owner is page:
                box.addWidget(page.timeline)
            box.addWidget(owner.sessions)
            box.addWidget(page.detail_caption if owner is page else owner.detail)
            box.addWidget(owner.more, 0, Qt.AlignmentFlag.AlignLeft)
            self.history.addWidget(history_page)
        self.stack.addWidget(self.history)
        editor_page = QWidget()
        box = QVBoxLayout(editor_page)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(action("Back / cancel", self.back), 0, Qt.AlignmentFlag.AlignLeft)
        self.editors = CurrentPageStack()
        self.editors.addWidget(page.rules_group)
        self.editors.addWidget(page.browser.rules_group)
        page.rules_group.show()
        box.addWidget(self.editors)
        box.addStretch()
        self.stack.addWidget(editor_page)
        self.tabs.currentChanged.connect(self.change_view)
        self.stack.setCurrentIndex(0)
        self.recording.toggled.connect(lambda: self.update_recording())

    def dates_changed(self):
        with QSignalBlocker(self.period):
            self.period.setCurrentIndex(3)
        self.custom_dates.show()
        self.timeline_limit = 200
        self.update_dates()

    def update_dates(self):
        page = self.page
        zone = page.controller.settings.default_timezone if page.controller else ""
        start, end = (
            page.start_date.date().toString("MMM d, yyyy"),
            page.end_date.date().toString("MMM d, yyyy"),
        )
        caption = f"{start} – {end} · {zone}"
        self.dates_caption.setText(caption)
        self.deletion_scope.set_note(
            f"Deletes from every stored PC for {start} – {end}.",
            (
                ("Dates", caption),
                ("Not limited by", "The search or device shown in the review."),
                (
                    "Overlaps",
                    "Intervals that cross these dates are deleted in full, including the part outside.",
                ),
                ("Before deleting", "Each action shows its count and asks you to confirm."),
            ),
        )

    def choose_period(self, index):
        self.custom_dates.setVisible(index == 3)
        if index == 3 or not self.page.controller:
            return
        today = datetime.now(ZoneInfo(self.page.controller.settings.default_timezone)).date()
        end = today - timedelta(days=index == 1)
        start = end - timedelta(days=6 if index == 2 else 0)
        with QSignalBlocker(self.page.start_date), QSignalBlocker(self.page.end_date):
            self.page.start_date.setDate(QDate(start))
            self.page.end_date.setDate(QDate(end))
        self.timeline_limit = 200
        self.update_dates()
        self.page.query_changed()

    def change_view(self, index):
        self.reviews.setCurrentIndex(index)
        self.source_controls.setVisible(index != DEVICES_TAB)
        self.timeline_limit = 200
        self.page.refresh()

    def open_settings(self):
        self.return_focus = self.settings
        self.mode = "settings"
        self.source_controls.hide()
        self.update_dates()
        self.stack.setCurrentIndex(1)
        self.stack.currentWidget().findChild(type(self.settings)).setFocus()

    def open_history(self, owner):
        self.history_kind = int(owner is self.page.browser)
        self.mode = "history"
        self.source_controls.show()
        self.history.setCurrentIndex(self.history_kind)
        self.stack.setCurrentIndex(2)
        self.page.refresh()
        owner.sessions.setFocus()

    def open_editor(self, owner, *, manual=False):
        if self.page.private or self.page.locked:
            return
        site = owner is self.page.browser
        target = owner.domain if site else owner.rule_app
        target.setReadOnly(not manual)
        if manual:
            target.clear()
            (owner.alias if site else owner.rule_name).clear()
            (owner.category if site else owner.rule_category).setCurrentText("")
        self.mode = "editor"
        self.source_controls.hide()
        self.editors.setCurrentIndex(int(site))
        owner.rules_group.show()
        self.stack.setCurrentIndex(3)
        (target if manual else owner.category if site else owner.rule_category).setFocus()

    def back(self):
        self.mode = "review"
        self.source_controls.setVisible(self.tabs.currentIndex() != DEVICES_TAB)
        self.stack.setCurrentIndex(0)
        self.page.refresh()
        self.tabs.setFocus()

    def wants(self, kind, *, history=False):
        if history:
            return self.mode == "history" and self.history_kind == kind
        return self.mode == "review" and self.tabs.currentIndex() == kind

    def update_recording(self):
        page = self.page
        if not hasattr(page, "indicator"):
            return
        titles = []
        errors = []
        for name, recorder in (("Apps", page.recorder), ("Sites", page.browser.runtime.recorder)):
            state = "Locked" if page.locked else recorder.state.capitalize()
            if not recorder.running and recorder.state != "error" and not page.locked:
                state = "Paused"
            titles.append(f"{name}: {state}")
            if recorder.state == "error":
                errors.append(f"{name}: {recorder.status}")
        self.recording.setArrowType(
            Qt.ArrowType.DownArrow if self.recording.isChecked() else Qt.ArrowType.RightArrow
        )
        self.recording.setText(" · ".join(titles))
        self.recording.setAccessibleName("Recording controls · " + " · ".join(titles))
        self.error.setText(" · ".join(errors) if not page.private else "")
        self.error.setVisible(bool(errors) and not page.private)
        if not page.private and not page.locked:
            for label, recorder in (
                (page.status, page.recorder),
                (page.browser.status, page.browser.runtime.recorder),
            ):
                if recorder.last_saved_at:
                    saved = recorder.last_saved_at.astimezone(
                        ZoneInfo(page.controller.settings.default_timezone)
                    )
                    label.setText(
                        label.text().split(" · Last saved")[0] + f" · Last saved {saved:%H:%M:%S}"
                    )
        self.update_dates()

    def load_timeline(self):
        self.timeline_limit = min(10000, self.timeline_limit + 200)
        self.page.refresh()

    def zoom_timeline(self):
        self.day_timeline.set_zoomed(self.timeline_zoom.isChecked())
        self.timeline_zoom.setText(
            "Show whole day" if self.day_timeline.zoomed else "Zoom to recorded hours"
        )
        self.day_timeline.update()

    def change_device_source(self):
        self.timeline_limit = 200
        # Clear cached tables from the previous scope, including hidden history.
        for owner in (self.page, self.page.browser):
            owner.review.clear()
            clear_table(owner.sessions)
        self.clear_timeline(clear_sources=False)
        self.page.query_changed()

    def refresh_sources_if_stale(self, max_age=60):
        """Background ticks re-list devices occasionally; new ones arrive via sync."""
        refreshed = getattr(self, "_sources_refreshed_at", None)
        if refreshed is None or self.clock() - refreshed >= max_age:
            self.refresh_sources()

    def refresh_sources(self):
        page = self.page
        if page.private or page.locked or not page.controller:
            return
        self._sources_refreshed_at = self.clock()
        source = self.device_source.currentData()
        local = page.controller.sync_service.device_id()
        known = {
            value.source_id: value.name for value in page.controller.metrics_repository.sources()
        }
        available = set(usage_devices(page.controller))
        if source is not None:
            available.add(source)
        self.device_labels = {}
        for identity in sorted(available, key=lambda value: (value != local, value)):
            label = (
                "This PC"
                if identity == local
                else f"{known.get(identity, 'Device')} · ID {identity[:12]}"
            )
            label = device_name(page.controller.settings_repository, identity, label)
            if label in self.device_labels.values():
                label += f" ({identity})"
            self.device_labels[identity] = label
        choices = [
            ("All devices", None),
            *[(label, identity) for identity, label in self.device_labels.items()],
        ]
        if choices != [
            (self.device_source.itemText(i), self.device_source.itemData(i))
            for i in range(self.device_source.count())
        ]:
            with QSignalBlocker(self.device_source):
                self.device_source.clear()
                for label, identity in choices:
                    self.device_source.addItem(label, identity)
                self.device_source.setCurrentIndex(max(0, self.device_source.findData(source)))
        for index, title in enumerate(self.history_titles):
            title.setText(f"Exact {'website' if index else 'app'} intervals · {self.scope_label()}")

    def scope_label(self):
        source = self.device_source.currentData()
        return "All devices" if source is None else self.device_labels.get(source, "Device")

    def clear_caches(self):
        self._summary_cache.clear()
        self._label_cache.clear()
        self._sources_refreshed_at = None

    def _usage_totals(self, start, end, website):
        page = self.page
        zone = page.controller.settings.default_timezone
        device = self.device_source.currentData()
        key = (start, end, website, device, zone)
        now = self.clock()
        ttl = (
            PAST_SUMMARY_SECONDS
            if end < datetime.now(ZoneInfo(zone)).date()
            else CURRENT_SUMMARY_SECONDS
        )
        cached = self._summary_cache.get(key)
        if cached is not None and now - cached[0] < ttl:
            return cached[1]
        totals = device_usage_summary(
            page.controller, start, end, zone, website=website, device_id=device
        )
        if len(self._summary_cache) >= _CACHE_LIMIT:
            self._summary_cache.clear()
        self._summary_cache[key] = (now, totals)
        return totals

    def summary(self, start, end, *, website=False, matches=lambda _: True, update=False):
        page = self.page
        totals = self._usage_totals(start, end, website)
        summary = {}
        contributions = {}
        if update and not website:
            self.app_icon_sources = {}
            for total in totals:
                if total.daily_only:
                    self.app_icon_sources.setdefault(total.identity, set()).add(total.device_id)
        for total in totals:
            if not matches(total.identity):
                continue
            summary[total.identity] = summary.get(total.identity, 0) + total.seconds
            key = total.device_id, total.timezone, total.daily_only
            contributions[key] = contributions.get(key, 0) + total.seconds
            if update and not website and total.daily_only:
                self.app_icon_sources.setdefault(total.identity, set()).add(total.device_id)
        if update:
            review = self.site_review if website else self.app_review
            review.scope.setText(
                f"{self.scope_label()} · "
                + (
                    "Website time overlaps browser app time. "
                    if website
                    else "Recorded app time, added across devices including simultaneous use. "
                )
                + (
                    "Phone app totals use source dates/timezones; time of day unavailable."
                    if any(total.daily_only for total in totals)
                    else "Phone sources do not supply website history."
                    if website and not totals and self.device_source.currentData() is not None
                    else ""
                )
            )
            page.fill(
                review.devices,
                [
                    (
                        self.device_labels.get(source, source),
                        short_duration(seconds),
                        f"{zone} · daily totals only" if daily else f"{zone} · timed intervals",
                    )
                    for (source, zone, daily), seconds in sorted(contributions.items())
                ],
            )
        return summary

    def application_icon(self, app, source_id=None):
        sources = (source_id,) if source_id else sorted(self.app_icon_sources.get(app, ()))
        return self.page.icon_cache.application_icon(app, source_ids=sources)

    def application_label(self, app, source_id=None):
        name, category = usage_label(app, self.page.settings.rules)
        rule = self.page.settings.rules.get(app.casefold())
        if rule and rule.name:
            return name, category
        name = friendly_name(app)
        sources = (source_id,) if source_id else tuple(sorted(self.app_icon_sources.get(app, ())))
        if not sources:
            return name, category
        # Phone labels are small files; a refresh asks for each one many times.
        key = (app, sources)
        now = self.clock()
        cached = self._label_cache.get(key)
        if cached is None or now - cached[0] >= LABEL_SECONDS:
            label = None
            store = self.page.controller.phone_usage_repository.icons
            for source in sources:
                try:
                    label = store.read_label(store.key(source, app))
                except ValueError:
                    continue
                if label:
                    break
            if len(self._label_cache) >= _CACHE_LIMIT * 4:
                self._label_cache.clear()
            cached = self._label_cache[key] = (now, label)
        return (cached[1], category) if cached[1] else (name, category)

    def history_records(self, start, end, *, website=False, limit=200):
        projection = device_timeline(
            self.page.controller,
            end,
            self.page.controller.settings.default_timezone,
            start_day=start,
            kind="Websites" if website else "Apps",
            limit=limit,
            device_id=self.device_source.currentData(),
        )
        owner = self.page.browser if website else self.page
        (owner.detail if website else owner.detail_caption).setText(
            (
                f"Partial: first {limit} intervals per device, capped at 10,000. "
                if projection.partial
                else "All timed intervals loaded. "
            )
            + "Totals and trends cover all matching history. Gaps are unrecorded."
            + (
                " Phone daily totals have no exact intervals; phone Home and system screens are not listed."
                if not website
                else ""
            )
        )
        owner.more.setVisible(projection.can_load_more and limit < 10000)
        return projection.intervals

    def update_timeline_legend(self):
        self.timeline_legend.setText(
            " · ".join(
                f'<span style="color:{self.day_timeline.device_color(identity).name()}">●</span> {escape(label)}'
                for identity, label in self.day_timeline.source_labels.items()
            )
        )

    def refresh_timeline(self, *, sources_ready=False):
        page = self.page
        if page.private or page.locked or not page.controller:
            self.clear_timeline()
            return
        zone_name = page.controller.settings.default_timezone
        zone = ZoneInfo(zone_name)
        day = page.end_date.date().toPython()
        if page.end_date.date() < page.start_date.date():
            self.clear_timeline(clear_sources=False)
            self.timeline_caption.setText("Choose an end date on or after the start date.")
            return
        source = self.timeline_source.currentData()
        projection = device_timeline(
            page.controller, day, zone_name, limit=self.timeline_limit, device_id=source
        )
        if not sources_ready:
            self.refresh_sources()
        daily_sources = {value[0] for value in projection.daily_totals}
        labels = self.device_labels
        selected = (
            self.timeline_keys[self.day_timeline.selected]
            if 0 <= self.day_timeline.selected < len(self.timeline_keys)
            else None
        )
        intervals = []
        sources = []
        for record in projection.intervals:
            name = (
                page.identify("site_usage", record.identity)[0]
                if record.kind == "Websites"
                else self.application_label(record.identity, record.device_id)[0]
            )
            if record.browser:
                name += f" ({record.browser})"
            intervals.append((record.kind, name, record.start, record.end))
            sources.append(record.device_id)
        self.timeline_keys = tuple(record.key for record in projection.intervals)
        marks = [
            (
                event.device_id,
                event.kind,
                self.application_label(event.app, event.device_id)[0] if event.app else "",
                event.at,
            )
            for event in page.controller.usage_event_repository.events(
                day, day, zone_name, device_id=source, limit=TIMELINE_MARKS
            )
        ]
        marked = {mark[0] for mark in marks}
        timed_sources = {
            identity: label
            for identity, label in labels.items()
            if identity in {*projection.devices, *marked} and (source is None or identity == source)
        }
        if source is not None and source not in daily_sources:
            timed_sources.setdefault(source, labels[source])
        self.day_timeline.display_zone = zone
        self.day_timeline.set_data(
            projection.lower,
            projection.upper,
            intervals,
            partial=projection.partial,
            sources=sources,
            source_labels=timed_sources,
            marks=marks,
        )
        self.day_timeline.setVisible(bool(timed_sources))
        self.update_timeline_legend()
        daily = [value for value in projection.daily_totals if source is None or value[0] == source]
        self.timeline_daily.setText(
            "Daily totals only — time of day unavailable:\n"
            + "\n".join(
                f"{labels[identity]} · {short_duration(round(seconds))} · {day} in {source_zone}"
                for identity, source_zone, seconds, _ in daily
            )
            if daily
            else ""
        )
        self.timeline_daily.setVisible(bool(daily))
        scope = "All devices" if source is None else labels[source]
        self.timeline_caption.set_note(
            f"{day:%b} {day.day}, {day:%Y} · {scope} · {zone_name}"
            + (
                " · last day of the selected range"
                if page.start_date.date() != page.end_date.date()
                else ""
            )
            + (" · Partial" if projection.partial else ""),
            (
                *(
                    (("Marks", "Triangles mark unlocks; short ticks mark app switches."),)
                    if marks
                    else ()
                ),
                ("Blank areas", "Not recorded."),
                (
                    "Overlap",
                    "Devices share one clock, so use at the same time lines up. "
                    "Website time overlaps browser app time.",
                ),
                (
                    "Shown",
                    f"The first {self.timeline_limit} intervals per device and kind, capped at "
                    "10,000 per kind across devices."
                    if projection.partial
                    else "All intervals recorded for this day and available on this PC.",
                ),
            ),
        )
        page.fill(
            self.timeline_table,
            [
                (
                    Moment(start.astimezone(zone)),
                    Moment(end.astimezone(zone)),
                    labels[identity],
                    kind,
                    Named(name, record.identity),
                    short_duration(round((end - start).total_seconds())),
                )
                for identity, (kind, name, start, end), record in zip(
                    sources, intervals, projection.intervals, strict=True
                )
            ],
            icons=[
                page.icon_cache.website_icon(record.identity)
                if record.kind == "Websites"
                else self.application_icon(record.identity, record.device_id)
                for record in projection.intervals
            ],
            icon_column=4,
        )
        self.timeline_more.setVisible(projection.can_load_more and self.timeline_limit < 10000)
        self.timeline_detail.setText(
            "Select an interval below or on the timeline for exact details."
            if intervals
            else "No timed app or website intervals for this day and device selection."
        )
        if selected in self.timeline_keys:
            self.select_interval(self.timeline_keys.index(selected), select_row=False)

    def select_interval(self, index, *, select_row=True):
        if not 0 <= index < len(self.day_timeline.intervals):
            return
        if select_row:
            self.timeline_table.setCurrentCell(index, 0)
            self.timeline_table.scrollToItem(self.timeline_table.item(index, 0))
        self.day_timeline.selected = index
        self.day_timeline.update()
        kind, name, start, end = self.day_timeline.intervals[index]
        zone = ZoneInfo(self.page.controller.settings.default_timezone)
        self.timeline_detail.setText(
            f"{self.day_timeline.source_labels.get(self.day_timeline.sources[index], 'This PC')} · {kind} · {name}\n{start.astimezone(zone).isoformat(timespec='seconds')} – {end.astimezone(zone).isoformat(timespec='seconds')} · {round((end - start).total_seconds())} seconds"
        )

    def clear_timeline(self, *, clear_sources=True):
        self.day_timeline.clear()
        self.usage_events.clear()
        self.timeline_keys = ()
        self.timeline_legend.clear()
        self.timeline_daily.clear()
        if clear_sources:
            self.device_labels = {}
            self.app_icon_sources = {}
            with QSignalBlocker(self.timeline_source):
                self.timeline_source.clear()
                self.timeline_source.addItem("All devices", None)
            for title in self.history_titles:
                title.clear()
        clear_table(self.timeline_table)
        self.timeline_caption.clear()
        self.timeline_detail.clear()
        self.timeline_more.hide()
