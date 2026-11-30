"""Real app/site category editing with fake usage and an isolated database."""

from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import QDate
from sqlalchemy.exc import SQLAlchemyError
from test_screen_time_ui import ui  # noqa: F401

from personal_hub.browser_time.contracts import BrowserTimeSession, BrowserTimeSettings
from personal_hub.screen_time.contracts import ScreenTimeSession, ScreenTimeSettings
from personal_hub.ui.desktop.usage_categories import selected_identity

pytestmark = pytest.mark.ui


@pytest.fixture(params=[False, True], ids=["app", "website"])
def category_ui(ui, request):  # noqa: F811
    hub, window, page = ui
    page.timer.stop()
    website = request.param
    panel = page.browser if website else page
    repo = hub.browser_time_repository if website else hub.screen_time_repository
    identity = "github.com" if website else "code.exe"
    other = "gitlab.com" if website else "cursor.exe"
    table = panel.sites if website else page.apps
    target = panel.domain if website else page.rule_app
    alias = panel.alias if website else page.rule_name
    category = panel.category if website else page.rule_category
    start = datetime(2026, 11, 22, 12, tzinfo=UTC)
    records = []
    for name, minutes in ((identity, 10), (other, 5)):
        interval = {"start": start, "end": start + timedelta(minutes=minutes)}
        record = (
            BrowserTimeSession(browser="brave", domain=name, **interval)
            if website
            else ScreenTimeSession(app=name, **interval)
        )
        repo.save(record)
        records.append(record)
    page.start_date.setDate(QDate(2026, 11, 22))
    page.end_date.setDate(QDate(2026, 11, 22))
    panel.refresh()
    return hub, window, page, panel, table, target, alias, category, repo, records


def test_edit_selected_category_custom_alias_reset_and_filter(category_ui):
    hub, window, page, panel, table, target, alias, category, repo, records = category_ui
    assert table.item(0, 1).text() == "Development"
    table.setCurrentCell(0, 1)
    identity = selected_identity(table)
    panel.edit_category.click()
    assert target.text() == identity
    assert category.currentText() == "Development"
    assert category.findText("Education") >= 0
    if panel is page.browser:
        panel.runtime.start()
        recorder = panel.runtime.recorder
        generation = panel.runtime.generation
    else:
        recorder = panel.recorder
        recorder.running = True
    session_id = recorder.session_id
    alias.setText("My work")
    category.setCurrentText("Research")
    panel.rule_save.click()
    assert table.item(0, 0).text() == "My work"
    assert table.item(0, 1).text() == "Research"
    panel.filter.setText("Research")
    assert table.rowCount() == 1
    assert panel.categories.item(0, 0).text() == "Research"
    assert "10m" in panel.categories.item(0, 1).text()
    panel.filter.clear()
    table.setCurrentCell(0, 0)
    panel.edit_category.click()
    assert target.text() == identity  # Identity is independent of the display alias.
    category.setCurrentText("Uncategorized")
    panel.rule_save.click()
    assert table.item(0, 1).text() == "Uncategorized"
    panel.rule_reset.click()
    assert table.item(0, 1).text() == "Development"
    assert table.item(0, 0).text() == "My work"
    assert category.currentText() == "Development"
    assert {r.session_id: r for r in repo.all()} == {r.session_id: r for r in records}
    key = "browser_time.settings" if panel is page.browser else "screen_time.settings"
    model = BrowserTimeSettings if panel is page.browser else ScreenTimeSettings
    saved = model.model_validate(hub.settings_repository.get(key))
    assert saved.rules[identity].category is None
    assert saved.rules[identity].name == "My work"
    assert recorder.running and recorder.session_id == session_id
    if panel is page.browser:
        assert panel.runtime.generation == generation


def test_refresh_keeps_selected_identity_and_unsaved_edits(category_ui):
    hub, window, page, panel, table, target, alias, category, repo, records = category_ui
    table.setCurrentCell(0, 0)
    identity = selected_identity(table)
    panel.edit_category.click()
    category.setCurrentText("Unsaved custom")
    # Reorder rows during periodic refresh while the editor is active.
    repo.save(records[1].model_copy(update={"end": records[1].end + timedelta(minutes=20)}))
    panel.refresh()
    assert selected_identity(table) == identity
    assert table.currentRow() == 1
    assert target.text() == identity
    assert category.currentText() == "Unsaved custom"
    panel.rule_save.click()
    assert table.item(1, 1).text() == "Unsaved custom"
    assert table.item(0, 1).text() == "Development"


def test_category_save_errors_and_privacy_guards(category_ui, monkeypatch):
    hub, window, page, panel, table, target, alias, category, repo, records = category_ui
    table.setCurrentCell(0, 0)
    panel.edit_category.click()
    category.setCurrentText("   ")
    panel.rule_save.click()
    assert "Could not save" in panel.rule_feedback.text()
    assert table.item(0, 1).text() == "Development"
    category.setCurrentText("Private custom")

    def fail(*args):
        raise SQLAlchemyError("sensitive storage information")

    with monkeypatch.context() as patch:
        patch.setattr(hub.settings_repository, "set", fail)
        panel.rule_save.click()
    assert "Could not save" in panel.rule_feedback.text()
    assert "sensitive" not in panel.rule_feedback.text()
    assert table.item(0, 1).text() == "Development"
    before = dict(panel.settings.rules)
    window.set_privacy_masked(True)
    assert not target.text() and not alias.text() and not category.currentText()
    assert not panel.rule_feedback.text()
    assert category.count() > 1  # Masking clears the value, preserving preset choices.
    assert not panel.edit_category.isEnabled() and not panel.rule_reset.isEnabled()
    panel.save_rule()
    panel.reset_rule_category()
    assert panel.settings.rules == before
    window.set_privacy_masked(False)
    window.set_locked(True)
    assert not panel.edit_category.isEnabled() and not panel.rule_reset.isEnabled()
    panel.save_rule()
    panel.reset_rule_category()
    assert panel.settings.rules == before
