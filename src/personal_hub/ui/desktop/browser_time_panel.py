"""Browser consent, setup and hostname-only local review."""

import shutil
import sys
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from sqlalchemy.exc import SQLAlchemyError

from personal_hub.browser_time.bridge import BrowserTimeRuntime
from personal_hub.browser_time.contracts import BrowserTimeSettings
from personal_hub.browser_time.setup import register, unregister
from personal_hub.screen_time.categories import usage_label
from personal_hub.screen_time.contracts import AppRule
from personal_hub.screen_time.repository import bounds
from personal_hub.ui.desktop.controls import WheelSafeComboBox, WheelSafeSpinBox
from personal_hub.ui.desktop.usage_categories import (
    category_picker,
    restore_usage_selection,
    selected_identity,
    set_usage_identities,
)


def duration(seconds):
    return f"{seconds // 3600}h {(seconds % 3600) // 60}m {seconds % 60}s"


class BrowserTimePanel(QGroupBox):
    def __init__(self, page):
        super().__init__("Browser sites", page)
        self.page = page
        self.private = False
        self.locked = False
        self.box = QVBoxLayout(self)
        self.status = QLabel("Browser recording paused")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.box.addWidget(self.status)
        help_text = QLabel(
            "Optional Chrome / Edge / Brave extension records the focused site's hostname while Hub "
            "runs. Private tabs, local addresses, page titles, full addresses and content are "
            "excluded. Site time is part of browser app time; do not add them together. "
            "The date range above applies to sites too."
        )
        help_text.setWordWrap(True)
        self.box.addWidget(help_text)
        self.setup_button = QPushButton("Set up browser extension")
        self.setup_button.clicked.connect(self.setup_extension)
        self.box.addWidget(self.setup_button)
        self.remove_button = QPushButton("Disconnect browser helper")
        self.remove_button.clicked.connect(self.disconnect)
        self.box.addWidget(self.remove_button)
        self.toggle = QPushButton("Start browser recording")
        self.toggle.clicked.connect(self.toggle_recording)
        self.box.addWidget(self.toggle)
        self.startup = QCheckBox("Start browser recording when Hub opens")
        self.startup.setToolTip(
            "Saves immediately for the next launch. The browser extension must also be enabled."
        )
        self.box.addWidget(self.startup)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.idle = WheelSafeSpinBox()
        self.idle.setRange(30, 1800)
        self.idle.setSuffix(" seconds")
        self.exclusions = QLineEdit()
        self.exclusions.setMaxLength(65024)
        self.exclusions.setPlaceholderText("bank.example.com, private.example.org")
        self.filter = QLineEdit()
        self.filter.setMaxLength(253)
        self.filter.textChanged.connect(self.refresh)
        form.addRow("Pause sites after no input", self.idle)
        form.addRow("Exclude hosts and subdomains", self.exclusions)
        form.addRow("Filter site, alias or category", self.filter)
        self.box.addLayout(form)
        self.save = QPushButton("Save browser settings")
        self.save.clicked.connect(self.save_settings)
        self.box.addWidget(self.save)
        self.total = QLabel()
        self.total.setTextFormat(Qt.TextFormat.PlainText)
        self.total.setWordWrap(True)
        self.box.addWidget(self.total)
        self.sites = self.table("Site totals", ["Site", "Category", "Foreground time"])
        self.sites.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.sites.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.sites.cellActivated.connect(lambda *_: self.edit_selected_rule())
        self.edit_category = QPushButton("Change selected website category")
        self.edit_category.clicked.connect(self.edit_selected_rule)
        self.box.addWidget(self.edit_category)
        self.categories = self.table("Site category totals", ["Category", "Foreground time"])
        self.sessions = self.table("Site intervals", ["Started", "Ended", "Browser", "Host"])
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.box.addWidget(self.detail)
        self.limit = 200
        self.more = QPushButton("Load more site intervals")
        self.more.clicked.connect(self.load_more)
        self.box.addWidget(self.more)
        self.week = self.table("Site seven-day trend", ["Date", "Foreground time"])
        self.rules_group = QGroupBox("Website display and category")
        rules = QFormLayout(self.rules_group)
        rules.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.domain, self.alias = QLineEdit(), QLineEdit()
        self.category = category_picker()
        self.domain.setMaxLength(253)
        self.alias.setMaxLength(160)
        rules.addRow("Rule hostname", self.domain)
        rules.addRow("Display name", self.alias)
        rules.addRow("Category", self.category)
        self.rule_save = QPushButton("Save site rule")
        self.rule_save.clicked.connect(self.save_rule)
        rules.addRow(self.rule_save)
        self.rule_reset = QPushButton("Use automatic website category")
        self.rule_reset.clicked.connect(self.reset_rule_category)
        rules.addRow(self.rule_reset)
        self.rule_feedback = QLabel(
            "Choose a category or type your own. Changes apply to this exact hostname, "
            "across browsers and all saved dates."
        )
        self.rule_feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.rule_feedback.setWordWrap(True)
        rules.addRow(self.rule_feedback)
        self.box.insertWidget(self.box.indexOf(self.edit_category) + 1, self.rules_group)
        self.delete = QPushButton("Preview site history deletion")
        self.delete.clicked.connect(self.delete_history)
        self.box.addWidget(self.delete)

    def table(self, title, headers):
        table = QTableWidget(0, len(headers))
        table.setAccessibleName(title)
        table.setIconSize(QSize(24, 24))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setMinimumHeight(130)
        self.box.addWidget(QLabel(title))
        self.box.addWidget(table)
        return table

    def bind(self, controller):
        self.controller = controller
        self.load_settings()
        self.runtime = BrowserTimeRuntime(
            controller.settings.data_dir, controller.browser_time_repository, self.settings
        )
        self.runtime.set_private(self.private or self.locked)
        controller.browser_time_runtime = self.runtime
        self.startup.toggled.connect(self.save_startup_preference)
        if (
            self.settings.start_on_open
            and self.page.observer.supported
            and not self.page.window.locked
        ):
            self.runtime.start()

    def load_settings(self):
        try:
            self.settings = BrowserTimeSettings.model_validate(
                self.controller.settings_repository.get("browser_time.settings", {})
            )
        except ValueError:
            self.settings = BrowserTimeSettings(start_on_open=False)
        with QSignalBlocker(self.startup):
            self.startup.setChecked(self.settings.start_on_open)
        self.idle.setValue(self.settings.idle_seconds)
        self.exclusions.setText(", ".join(self.settings.excluded_domains))

    def save_startup_preference(self, enabled):
        if self.private or self.locked:
            return
        try:
            stored = BrowserTimeSettings.model_validate(
                self.controller.settings_repository.get("browser_time.settings", {})
            ).model_copy(update={"start_on_open": enabled})
            self.controller.settings_repository.set(
                "browser_time.settings", stored.model_dump(mode="json")
            )
            self.settings = self.runtime.settings = stored
        except (ValueError, SQLAlchemyError):
            with QSignalBlocker(self.startup):
                self.startup.setChecked(self.settings.start_on_open)
            self.status.setText("Could not save browser startup preference. Try again.")

    def toggle_recording(self):
        if self.private or self.locked:
            return
        if self.runtime.running:
            self.runtime.pause()
        else:
            self.runtime.start()
        self.refresh()
        if hasattr(self.page, "indicator"):
            self.page.indicator.update()

    def tick(self, observation):
        self.runtime.timezone = self.controller.settings.default_timezone
        self.runtime.tick(observation, locked=self.locked)

    def save_settings(self):
        if self.private:
            return
        try:
            settings = BrowserTimeSettings(
                start_on_open=self.startup.isChecked(),
                idle_seconds=self.idle.value(),
                rules=self.settings.rules,
                excluded_domains=tuple(
                    v.strip() for v in self.exclusions.text().split(",") if v.strip()
                ),
            )
            self.persist(settings)
        except (ValueError, SQLAlchemyError):
            self.status.setText("Could not save browser settings. Use hostnames without paths.")

    def persist(self, settings):
        self.controller.settings_repository.set(
            "browser_time.settings", settings.model_dump(mode="json")
        )
        running = self.runtime.running
        self.runtime.pause()
        self.settings = self.runtime.settings = settings
        if running:
            self.runtime.start()
        self.refresh()

    def save_rule(self):
        self.update_rule_category(self.category.currentText().strip())

    def reset_rule_category(self):
        self.update_rule_category(None)

    def edit_selected_rule(self):
        if self.private or self.locked:
            return
        domain = selected_identity(self.sites)
        if domain is None:
            self.status.setText("Select a website in Site totals first.")
            return
        rule = self.settings.rules.get(domain, AppRule())
        self.domain.setText(domain)
        self.alias.setText(rule.name)
        self.category.setCurrentText(usage_label(domain, self.settings.rules, website=True)[1])
        self.rule_feedback.setText(
            "Choose a category or type your own. Changes apply to this exact hostname, "
            "across browsers and all saved dates."
        )
        self.page.ensureWidgetVisible(self.rules_group)
        self.category.setFocus()

    def update_rule_category(self, category):
        if self.private or self.locked:
            return
        try:
            stored = BrowserTimeSettings.model_validate(
                self.controller.settings_repository.get("browser_time.settings", {})
            )
            rules = dict(stored.rules)
            domain = self.domain.text().strip().lower().rstrip(".")
            rules[domain] = AppRule(
                name=self.alias.text().strip(),
                category=category,
            )
            updated = BrowserTimeSettings.model_validate({**stored.model_dump(), "rules": rules})
            self.controller.settings_repository.set(
                "browser_time.settings", updated.model_dump(mode="json")
            )
            self.settings = self.runtime.settings = updated
            self.refresh()
            self.category.setCurrentText(usage_label(domain, updated.rules, website=True)[1])
            self.rule_feedback.setText("Website category saved. Applied to past and future usage.")
        except (ValueError, SQLAlchemyError):
            self.rule_feedback.setText("Could not save rule. Check the hostname and category.")

    def load_more(self):
        self.limit = min(10000, self.limit + 200)
        self.refresh()

    def refresh(self, *_, background=False):
        if not hasattr(self, "runtime") or self.controller.is_closed:
            return
        self.toggle.setText(
            "Pause browser recording" if self.runtime.running else "Start browser recording"
        )
        self.status.setText(
            "Browser details hidden"
            if self.private
            else (
                self.runtime.recorder.status
                if self.runtime.running or self.runtime.recorder.state == "error"
                else "Browser recording paused"
            )
        )
        if self.private:
            return
        try:
            stored = BrowserTimeSettings.model_validate(
                self.controller.settings_repository.get("browser_time.settings", {})
            )
            if stored != self.settings:
                self.load_settings()
                self.runtime.settings = self.settings
                self.runtime.recorder.reset()
            # Collection and lease maintenance continue on every sample. History
            # queries and table rebuilding belong only to the visible review.
            if background and not self.page.isVisible():
                return
            start, end = (
                self.page.start_date.date().toPython(),
                self.page.end_date.date().toPython(),
            )
            if end < start:
                self.clear()
                self.total.setText("Choose an end date on or after the start date.")
                return
            zone_name = self.controller.settings.default_timezone
            zone = ZoneInfo(zone_name)
            repo = self.controller.browser_time_repository
            query = self.filter.text().casefold()

            def label(domain):
                return usage_label(domain, self.settings.rules, website=True)

            def matches(domain):
                return query in f"{domain} {' '.join(label(domain))}".casefold()

            summary = {d: v for d, v in repo.summary(start, end, zone_name).items() if matches(d)}
            self.total.setText(
                f"This PC · Browser sites · {duration(sum(summary.values()))} · included in browser app time"
            )
            top_sites = sorted(summary.items(), key=lambda item: -item[1])
            selected_site = selected_identity(self.sites)
            self.fill(
                self.sites,
                [(*label(domain), duration(seconds)) for domain, seconds in top_sites],
                icons=[self.page.icon_cache.website_icon(domain) for domain, _ in top_sites],
            )
            set_usage_identities(self.sites, [domain for domain, _ in top_sites])
            restore_usage_selection(self.sites, selected_site)
            totals = {}
            for d, v in summary.items():
                category = label(d)[1]
                totals[category] = totals.get(category, 0) + v
            self.fill(self.categories, [(c, duration(v)) for c, v in sorted(totals.items())])
            lower, upper = bounds(start, end, zone_name)
            records = repo.records(start, end, zone_name, limit=self.limit)
            matching_records = [record for record in records if matches(record.domain)]
            self.fill(
                self.sessions,
                [
                    (
                        max(r.start, lower).astimezone(zone).isoformat(timespec="seconds"),
                        min(r.end, upper).astimezone(zone).isoformat(timespec="seconds"),
                        r.browser,
                        r.domain,
                    )
                    for r in matching_records
                ],
                icons=[
                    self.page.icon_cache.website_icon(record.domain) for record in matching_records
                ],
                icon_column=3,
            )
            self.detail.setText(
                f"Intervals use the first {self.limit} records; totals cover all matching history. Gaps are unrecorded."
            )
            self.more.setVisible(len(records) == self.limit and self.limit < 10000)
            days = [
                end - timedelta(days=i) for i in reversed(range(min(7, (end - start.min).days + 1)))
            ]
            self.fill(
                self.week,
                [
                    (
                        d.isoformat(),
                        duration(
                            sum(
                                v
                                for host, v in repo.summary(d, d, zone_name).items()
                                if matches(host)
                            )
                        ),
                    )
                    for d in days
                ],
            )
        except (OSError, ValueError, SQLAlchemyError):
            self.runtime.pause()
            self.runtime.recorder.state = "error"
            self.runtime.recorder.status = "Browser history unavailable; check local storage"
            self.clear()
            self.status.setText("Browser history unavailable. Check local storage and retry.")

    @staticmethod
    def fill(table, rows, *, icons=None, icon_column=0):
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                item = QTableWidgetItem(str(value))
                if icons is not None and j == icon_column and icons[i] is not None:
                    item.setIcon(icons[i])
                table.setItem(i, j, item)

    def clear(self):
        for table in (self.sites, self.categories, self.sessions, self.week):
            table.setRowCount(0)
        self.total.clear()
        self.detail.clear()

    def set_state(self, *, private=False, locked=False):
        self.private, self.locked = private, locked
        if hasattr(self, "runtime"):
            self.runtime.set_private(private or locked)
        if locked and hasattr(self, "runtime"):
            self.runtime.pause()
        self.clear()
        for editor in (self.filter, self.domain, self.alias, self.exclusions):
            editor.clear()
        self.category.setCurrentText("")
        self.rule_feedback.clear()
        for control in (
            self.startup,
            self.toggle,
            self.setup_button,
            self.remove_button,
            self.save,
            self.rule_save,
            self.rule_reset,
            self.edit_category,
            self.delete,
            self.idle,
            self.exclusions,
            self.filter,
            self.domain,
            self.alias,
            self.category,
            self.more,
        ):
            control.setEnabled(not private and not locked)
        if not private and hasattr(self, "controller"):
            self.load_settings()
        self.refresh()

    def delete_history(self):
        if self.private:
            return
        start, end = self.page.start_date.date().toPython(), self.page.end_date.date().toPython()
        running = self.runtime.running
        self.runtime.pause()
        generation = self.runtime.generation
        try:
            repo = self.controller.browser_time_repository
            zone = self.controller.settings.default_timezone
            count = repo.delete_range(start, end, zone, preview=True)
            answer = QMessageBox.question(
                self,
                "Delete browser site history",
                f"Delete {count} complete site intervals overlapping these dates? Boundary-crossing intervals are deleted in full.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes and not self.private:
                repo.delete_range(start, end, zone)
        except (ValueError, SQLAlchemyError):
            self.status.setText("Could not delete browser history. Check the dates and retry.")
        finally:
            if (
                running
                and not self.private
                and not self.locked
                and generation == self.runtime.generation
            ):
                self.runtime.start()
            self.refresh()

    def disconnect(self):
        if self.private:
            return
        self.runtime.pause()
        try:
            unregister()
            self.status.setText(
                "Helper disconnected. Remove the extension in your browser if desired. Saved history is retained."
            )
        except OSError:
            self.status.setText("Could not unregister helper. Browser recording is paused.")

    def setup_extension(self):
        if self.private:
            return
        directory = QFileDialog.getExistingDirectory(
            self, "Choose a folder for the browser extension"
        )
        if not directory or self.private:
            return
        try:
            source = Path(__file__).parents[2] / "browser_time" / "extension"
            target = Path(directory) / "PersonalHubBrowserTime"
            target.mkdir(exist_ok=True)
            for name in ("manifest.json", "background.js", "popup.html", "popup.js"):
                shutil.copyfile(source / name, target / name)
            QMessageBox.information(
                self,
                "Load browser extension",
                f"Open chrome://extensions, edge://extensions or brave://extensions, turn on Developer mode, choose Load unpacked and select:\n{target}\n\nCopy the extension ID, then continue setup here.",
            )
            browser_dialog = QDialog(self)
            browser_dialog.setWindowTitle("Browser")
            browser_layout = QVBoxLayout(browser_dialog)
            browser_label = QLabel("Browser to connect", browser_dialog)
            browser_label.setTextFormat(Qt.TextFormat.PlainText)
            browser_layout.addWidget(browser_label)
            browser_combo = WheelSafeComboBox(browser_dialog)
            browser_combo.setAccessibleName("Browser to connect")
            browser_combo.addItems(["chrome", "edge", "brave"])
            browser_layout.addWidget(browser_combo)
            browser_buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
                parent=browser_dialog,
            )
            browser_buttons.accepted.connect(browser_dialog.accept)
            browser_buttons.rejected.connect(browser_dialog.reject)
            browser_layout.addWidget(browser_buttons)
            ok = browser_dialog.exec() == QDialog.DialogCode.Accepted
            browser = browser_combo.currentText()
            if not ok or self.private:
                return
            extension_id, ok = QInputDialog.getText(
                self, "Extension ID", "32-letter ID shown by the browser"
            )
            if not ok or self.private:
                return
            executable = Path(sys.executable).parent / "PersonalHubBrowserHost.exe"
            if not executable.exists():
                candidate = Path(__file__).parents[4] / "dist" / "PersonalHubBrowserHost.exe"
                executable = candidate if candidate.exists() else executable
            if not executable.exists():
                chosen, _ = QFileDialog.getOpenFileName(
                    self, "Choose PersonalHubBrowserHost.exe", "", "Helper executable (*.exe)"
                )
                if not chosen or self.private:
                    return
                executable = Path(chosen)
            register(browser, extension_id.strip(), executable, self.controller.settings.data_dir)
            self.status.setText(
                "Connected. Enable tracking in the extension (select Brave there if automatic detection fails), then choose Start browser recording here."
            )
        except (OSError, ValueError):
            self.status.setText(
                "Setup failed. Check the extension ID and helper executable, then retry."
            )
