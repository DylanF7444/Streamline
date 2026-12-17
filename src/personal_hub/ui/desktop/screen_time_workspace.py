"""Task-oriented presentation of existing recording, review and rule controls."""

from datetime import datetime, timedelta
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

from personal_hub.screen_time.categories import usage_label
from personal_hub.screen_time.repository import bounds
from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.screen_time_widgets import (
    CurrentPageStack,
    DayTimelineCanvas,
    UsageReview,
    action,
    clear_table,
    quiet_table,
    short_duration,
    text_label,
)


class ScreenTimeWorkspace:
    def __init__(self, page):
        self.page = page
        self.mode = "review"
        self.history_kind = 0
        self.timeline_limit = 200
        self.return_focus = None
        content = QWidget()
        self.content = content
        page.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        header = QHBoxLayout()
        heading = text_label("Screen time")
        heading.setObjectName("screenTimeTitle")
        font = heading.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        heading.setFont(font)
        header.addWidget(heading, 1)
        self.settings = action("Settings", self.open_settings)
        header.addWidget(self.settings)
        layout.addLayout(header)
        self.recording = action("Recording controls")
        self.recording.setCheckable(True)
        self.recording.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        layout.addWidget(self.recording, 0, Qt.AlignmentFlag.AlignLeft)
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

        self.stack = CurrentPageStack()
        layout.addWidget(self.stack)
        review_page = QWidget()
        review_layout = QVBoxLayout(review_page)
        review_layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabBar()
        self.tabs.setAccessibleName("Screen time views")
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        for title in ("Apps", "Websites", "Timeline", "Devices"):
            self.tabs.addTab(title)
        self.tabs.setStyleSheet(
            "QTabBar::tab { border: none; background: transparent; padding: 8px 12px; }"
            "QTabBar::tab:selected { background: transparent; border-bottom: 2px solid palette(highlight); font-weight: bold; }"
        )
        review_layout.addWidget(self.tabs)
        self.reviews = CurrentPageStack()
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
        self.timeline_caption = text_label()
        timeline_layout.addWidget(self.timeline_caption)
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
            "Day timeline intervals", ["Started", "Ended", "Kind", "App / website", "Duration"]
        )
        timeline_layout.addWidget(self.timeline_table)
        self.timeline_more = action("Load more day intervals", self.load_timeline)
        timeline_layout.addWidget(self.timeline_more, 0, Qt.AlignmentFlag.AlignLeft)
        self.day_timeline.interval_selected.connect(self.select_interval)
        self.timeline_table.currentCellChanged.connect(
            lambda row, *_: self.select_interval(row, select_row=False)
        )
        self.reviews.addWidget(self.timeline_page)
        devices = QWidget()
        self.devices_layout = QVBoxLayout(devices)
        self.devices_layout.setContentsMargins(0, 0, 0, 0)
        self.devices_layout.addWidget(page.combined_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.reviews.addWidget(devices)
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
            text_label(
                "Startup choices save immediately for the next launch. Pause this session using recording controls above."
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
            text_label(
                "The optional extension records focused hostnames while Hub runs. Private tabs, local addresses, page titles, full addresses and content are excluded. Setup does not enable recording in the extension."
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
        self.deletion_scope = text_label()
        box.addWidget(self.deletion_scope)
        box.addWidget(page.delete, 0, Qt.AlignmentFlag.AlignLeft)
        box.addWidget(page.browser.delete, 0, Qt.AlignmentFlag.AlignLeft)
        settings_layout.addWidget(deletion)
        self.stack.addWidget(settings_page)

        self.history = CurrentPageStack()
        for owner in (page, page.browser):
            history_page = QWidget()
            box = QVBoxLayout(history_page)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(action("Back to review", self.back), 0, Qt.AlignmentFlag.AlignLeft)
            box.addWidget(
                text_label(
                    "Exact website intervals · This PC"
                    if owner is page.browser
                    else "Exact app intervals · This PC"
                )
            )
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
        self.deletion_scope.setText(
            f"{caption}\nApp/site deletion covers all stored PCs for these dates, regardless of search or review scope. Complete overlapping intervals are deleted, including portions outside the selected dates. Each action previews its count and requires confirmation."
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
        self.timeline_limit = 200
        self.page.refresh()

    def open_settings(self):
        self.return_focus = self.settings
        self.mode = "settings"
        self.update_dates()
        self.stack.setCurrentIndex(1)
        self.stack.currentWidget().findChild(type(self.settings)).setFocus()

    def open_history(self, owner):
        self.history_kind = int(owner is self.page.browser)
        self.mode = "history"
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
        self.editors.setCurrentIndex(int(site))
        owner.rules_group.show()
        self.stack.setCurrentIndex(3)
        (target if manual else owner.category if site else owner.rule_category).setFocus()

    def back(self):
        self.mode = "review"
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

    def refresh_timeline(self):
        page = self.page
        if page.private or page.locked or not page.controller:
            self.clear_timeline()
            return
        zone_name = page.controller.settings.default_timezone
        zone = ZoneInfo(zone_name)
        day = page.end_date.date().toPython()
        if page.end_date.date() < page.start_date.date():
            self.clear_timeline()
            self.timeline_caption.setText("Choose an end date on or after the start date.")
            return
        lower, upper = bounds(day, day, zone_name)
        intervals = []
        partial = False
        device = page.controller.sync_service.device_id()
        for kind, repo, rules, website in (
            ("Apps", page.controller.screen_time_repository, page.settings.rules, False),
            (
                "Websites",
                page.controller.browser_time_repository,
                page.browser.settings.rules,
                True,
            ),
        ):
            records = repo.records(
                day, day, zone_name, limit=self.timeline_limit, local_device_id=device
            )
            partial |= len(records) == self.timeline_limit
            for record in records:
                name = usage_label(
                    record.domain if website else record.app, rules, website=website
                )[0]
                if website:
                    name += f" ({record.browser})"
                intervals.append((kind, name, max(record.start, lower), min(record.end, upper)))
        intervals.sort(key=lambda item: (item[2], item[0], item[1]))
        selected = (
            self.day_timeline.intervals[self.day_timeline.selected]
            if 0 <= self.day_timeline.selected < len(self.day_timeline.intervals)
            else None
        )
        # Axis labels use local wall-clock time while lengths use actual UTC time.
        self.day_timeline.display_zone = zone
        self.day_timeline.set_data(lower, upper, intervals, partial=partial)
        self.timeline_caption.setText(
            f"{day:%b %d, %Y} · This PC · {zone_name}\nApps and websites are parallel lanes; website time is included in browser app time. Blank areas are unrecorded. "
            + (
                f"Partial: first {self.timeline_limit} intervals per lane."
                if partial
                else "All recorded day intervals shown."
            )
            + (
                " Timeline shows the last day of the selected range."
                if page.start_date.date() != page.end_date.date()
                else ""
            )
        )
        page.fill(
            self.timeline_table,
            [
                (
                    start.astimezone(zone).isoformat(timespec="seconds"),
                    end.astimezone(zone).isoformat(timespec="seconds"),
                    kind,
                    name,
                    short_duration(round((end - start).total_seconds())),
                )
                for kind, name, start, end in intervals
            ],
        )
        self.timeline_more.setVisible(partial and self.timeline_limit < 10000)
        self.timeline_detail.setText(
            "Select an interval below or on the timeline for exact details."
            if intervals
            else "No recorded app or website intervals for this day."
        )
        if selected in intervals:
            self.select_interval(intervals.index(selected), select_row=False)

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
            f"{kind} · {name}\n{start.astimezone(zone).isoformat(timespec='seconds')} – {end.astimezone(zone).isoformat(timespec='seconds')} · {round((end - start).total_seconds())} seconds"
        )

    def clear_timeline(self):
        self.day_timeline.clear()
        clear_table(self.timeline_table)
        self.timeline_caption.clear()
        self.timeline_detail.clear()
        self.timeline_more.hide()
