"""Browser consent, setup and hostname-only local review."""

import shutil
import sys
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)
from sqlalchemy.exc import SQLAlchemyError

from personal_hub.browser_time.bridge import BrowserTimeRuntime
from personal_hub.browser_time.contracts import BrowserTimeSettings
from personal_hub.browser_time.setup import register, unregister
from personal_hub.screen_time.categories import usage_label
from personal_hub.screen_time.contracts import AppRule
from personal_hub.screen_time.names import friendly_name
from personal_hub.screen_time.repository import bounds
from personal_hub.ui.desktop.controls import WheelSafeComboBox, WheelSafeSpinBox
from personal_hub.ui.desktop.screen_time_widgets import (
    Moment,
    Named,
    action,
    clear_table,
    quiet_table,
    text_label,
)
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
        self.hide()
        self.page = page
        self.private = False
        self.locked = False
        self.status = text_label("Browser recording paused")
        self.setup_button = action("Set up browser extension", self.setup_extension)
        self.remove_button = action("Disconnect browser helper", self.disconnect)
        self.toggle = action("Start browser recording", self.toggle_recording)
        self.startup = QCheckBox("Start browser recording when Hub opens")
        self.startup.setToolTip(
            "Saves immediately for the next launch. The extension must also be enabled."
        )
        self.idle = WheelSafeSpinBox()
        self.idle.setRange(30, 1800)
        self.idle.setSuffix(" seconds")
        self.exclusions = QLineEdit()
        self.exclusions.setMaxLength(65024)
        self.exclusions.setPlaceholderText("bank.example.com, private.example.org")
        self.save = QPushButton("Save browser settings")
        self.save.clicked.connect(self.save_settings)
        self.sessions = quiet_table(
            "Site intervals", ["Started", "Ended", "Browser", "Host", "Device"]
        )
        self.detail = text_label()
        self.limit = 200
        self.more = action("Load more site intervals", self.load_more)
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
        self.rule_reset = action("Use automatic website category", self.reset_rule_category)
        rules.addRow(self.rule_reset)
        self.rule_feedback = text_label(
            "Changes apply to this exact hostname, across browsers and all saved dates."
        )
        rules.addRow(self.rule_feedback)
        self.delete = action("Preview site history deletion", self.delete_history)

    def bind(self, controller):
        self.controller = controller
        self.load_settings()
        self.runtime = BrowserTimeRuntime(
            controller.settings.data_dir, controller.browser_time_repository, self.settings
        )
        self.runtime.set_private(self.private or self.locked)
        controller.browser_time_runtime = self.runtime
        self.page.icon_cache.site_store = self.runtime.icons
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
            self.settings_feedback.setText("Browser startup preference saved for the next launch.")
        except (ValueError, SQLAlchemyError):
            with QSignalBlocker(self.startup):
                self.startup.setChecked(self.settings.start_on_open)
            self.status.setText("Could not save browser startup preference. Try again.")
            self.settings_feedback.setText(self.status.text())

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
            self.settings_feedback.setText("Browser recording settings saved.")
        except (ValueError, SQLAlchemyError):
            self.status.setText("Could not save browser settings. Use hostnames without paths.")
            self.settings_feedback.setText(self.status.text())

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
        self.page.workspace.open_editor(self)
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

    def query_changed(self):
        self.limit = 200
        self.review.expanded = False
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
        if self.private or self.locked:
            return
        if not background:
            # Deletions, category edits and navigation must not reuse cached totals.
            self.page.workspace.clear_caches()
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
            if background and not (
                self.page.workspace.wants(1) or self.page.workspace.wants(1, history=True)
            ):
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
            query = self.filter.text().casefold()

            def label(domain):
                name, category = usage_label(domain, self.settings.rules, website=True)
                return (friendly_name(domain, website=True) if name == domain else name), category

            def matches(domain):
                return query in f"{domain} {' '.join(label(domain))}".casefold()

            from personal_hub.ui.desktop.screen_time_widgets import short_duration

            summary = self.page.workspace.summary(
                start, end, website=True, matches=matches, update=True
            )
            self.total.setText(
                short_duration(sum(summary.values())) if summary else "No recorded usage"
            )
            top_sites = sorted(summary.items(), key=lambda item: -item[1])
            selected_site = selected_identity(self.sites)
            self.fill(
                self.sites,
                [(*label(domain), short_duration(seconds)) for domain, seconds in top_sites],
                icons=[self.page.icon_cache.website_icon(domain) for domain, _ in top_sites],
            )
            set_usage_identities(self.sites, [domain for domain, _ in top_sites])
            restore_usage_selection(self.sites, selected_site)
            totals = {}
            for d, v in summary.items():
                category = label(d)[1]
                totals[category] = totals.get(category, 0) + v
            self.fill(
                self.categories,
                [
                    (c, short_duration(v))
                    for c, v in sorted(totals.items(), key=lambda item: -item[1])
                ],
            )
            lower, upper = bounds(start, end, zone_name)
            records = (
                self.page.workspace.history_records(start, end, website=True, limit=self.limit)
                if self.page.workspace.wants(1, history=True)
                else ()
            )
            matching_records = [record for record in records if matches(record.identity)]
            self.fill(
                self.sessions,
                [
                    (
                        Moment(max(r.start, lower).astimezone(zone)),
                        Moment(min(r.end, upper).astimezone(zone)),
                        r.browser,
                        Named(label(r.identity)[0], r.identity),
                        self.page.workspace.device_labels.get(r.device_id, r.device_id),
                    )
                    for r in matching_records
                ],
                icons=[
                    self.page.icon_cache.website_icon(record.identity)
                    for record in matching_records
                ],
                icon_column=3,
            )
            days = [
                end - timedelta(days=i) for i in reversed(range(min(7, (end - start.min).days + 1)))
            ]
            self.week.set_data(
                [
                    (
                        d,
                        sum(
                            v
                            for host, v in self.page.workspace.summary(d, d, website=True).items()
                            if matches(host)
                        ),
                    )
                    for d in days
                ]
            )
            self.review.update_rows()
        except (OSError, ValueError, SQLAlchemyError):
            self.runtime.pause()
            self.runtime.recorder.state = "error"
            self.runtime.recorder.status = "Browser history unavailable; check local storage"
            self.clear()
            self.status.setText("Browser history unavailable. Check local storage and retry.")

    @staticmethod
    def fill(table, rows, *, icons=None, icon_column=0):
        from personal_hub.ui.desktop.screen_time_page import ScreenTimePage

        ScreenTimePage.fill(table, rows, icons=icons, icon_column=icon_column)

    def clear(self):
        self.review.clear()
        for table in (self.sites, self.categories, self.sessions):
            clear_table(table)
        self.week.clear()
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
        self.settings_feedback.clear()
        self.connection_feedback.clear()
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
                self.runtime.icons.clear()
                self.page.icon_cache.clear()
        except (OSError, ValueError, SQLAlchemyError):
            self.status.setText(
                "Could not delete browser history or icons. Check storage and retry."
            )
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
        self.connection_feedback.setText(self.status.text())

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
            for name in ("manifest.json", "background.js", "popup.html", "popup.css", "popup.js"):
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
        self.connection_feedback.setText(self.status.text())
