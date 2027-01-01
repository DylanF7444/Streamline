"""App and site icons with readable names, and explanations that open on request."""

import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QDate
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QLabel, QMessageBox

from personal_hub.app_icons import AppIconStore
from personal_hub.bootstrap import build_hub_container
from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.browser_time.favicons import FaviconStore
from personal_hub.config import HubSettings
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import WebWatchView, create_main_window
from personal_hub.ui.desktop.notes import HelpNote
from personal_hub.ui.desktop.readable import GLYPH_ROLE

pytestmark = pytest.mark.ui

APP_COLOR, SITE_COLOR = (200, 40, 30, 255), (20, 90, 210, 255)


def pixels(color):
    return base64.b64encode(bytes(color) * (32 * 32)).decode("ascii")


def center(icon):
    return icon.pixmap(16, 16).toImage().pixelColor(8, 8).getRgb()


@pytest.fixture
def ui(qtbot, qapp, tmp_path):
    settings = HubSettings(data_dir=tmp_path / "hub")
    container = build_hub_container(settings)
    hub = container.controller
    AppIconStore(settings.data_dir).save("brave.exe", pixels(APP_COLOR))
    FaviconStore(settings.data_dir).save("www.youtube.com", pixels(SITE_COLOR))
    start = datetime(2026, 11, 9, 12, tzinfo=UTC)
    hub.screen_time_repository.save(
        ScreenTimeSession(app="brave.exe", start=start, end=start + timedelta(minutes=160))
    )
    hub.browser_time_repository.save(
        BrowserTimeSession(
            browser="brave",
            domain="www.youtube.com",
            start=start,
            end=start + timedelta(minutes=30),
        )
    )
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    yield hub, window, coordinator
    coordinator.shutdown()
    container.close()


def test_most_used_list_shows_names_and_saved_icons_and_masking_clears_them(ui):
    _hub, window, _coordinator = ui
    window.show()
    window.show_destination("Summary")
    daily = window.logging_workspace.daily
    daily.select_day(QDate(2026, 11, 9))
    rows = {row.label: row for row in daily.replay.top_usage.rows}
    assert set(rows) == {"Brave", "youtube.com"}
    assert center(rows["Brave"].icon) == APP_COLOR
    assert center(rows["youtube.com"].icon) == SITE_COLOR
    shown = [
        label
        for label in daily.replay.top_usage.findChildren(QLabel)
        if isinstance(getattr(label, "icon", None), QIcon)
    ]
    assert len(shown) == 2

    window.set_privacy_masked(True)
    assert not daily.replay.top_usage.rows
    assert not any(
        "Brave" in label.text() or "youtube" in label.text()
        for label in daily.replay.top_usage.findChildren(QLabel)
    )


def test_usage_by_device_shows_icons_and_readable_time(ui):
    _hub, window, coordinator = ui
    page = window.screen_time_page
    page.start_date.setDate(QDate(2026, 11, 9))
    page.end_date.setDate(QDate(2026, 11, 9))
    usage = page.shared_usage
    usage.refresh()
    table = usage.table
    cells = [
        [table.item(row, column).text() for column in range(4)] for row in range(table.rowCount())
    ]
    assert cells == [
        ["Brave", "PC app", "This PC", "2h 40m"],
        ["youtube.com", "PC website", "This PC", "30m"],
    ]
    # The original identity stays one hover away.
    assert table.item(0, 0).toolTip() == "brave.exe"
    assert center(table.item(0, 0).icon()) == APP_COLOR
    assert center(table.item(1, 0).icon()) == SITE_COLOR


def test_timeline_table_keeps_the_recorded_name_on_hover(ui):
    _hub, window, _coordinator = ui
    window.show()
    window.show_destination("Screen time")
    page = window.screen_time_page
    page.start_date.setDate(QDate(2026, 11, 9))
    page.end_date.setDate(QDate(2026, 11, 9))
    page.workspace.tabs.setCurrentIndex(2)
    page.refresh()
    table = page.workspace.timeline_table
    names = {table.item(row, 4).text(): table.item(row, 4) for row in range(table.rowCount())}
    assert names["Brave"].toolTip() == "brave.exe"
    assert names["youtube.com (brave)"].toolTip() == "www.youtube.com"


def test_deleting_app_history_removes_saved_app_icons(ui, monkeypatch):
    hub, window, _coordinator = ui
    page = window.screen_time_page
    page.start_date.setDate(QDate(2026, 11, 9))
    page.end_date.setDate(QDate(2026, 11, 9))
    store = AppIconStore(hub.settings.data_dir)
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: answers.pop(0))
    page.delete_history()
    assert store.read("brave.exe") is not None
    page.delete_history()
    assert store.read("brave.exe") is None


def test_excluded_app_icon_is_never_saved(ui, tmp_path, monkeypatch):
    hub, window, _coordinator = ui
    page = window.screen_time_page
    program = tmp_path / "secret.exe"
    program.write_bytes(b"")
    page.settings = page.settings.model_copy(update={"excluded_apps": ("secret.exe",)})
    page.recorder.settings = page.settings
    page.recorder.running = True
    observation = SimpleNamespace(app="secret.exe", executable_path=str(program), idle_seconds=0)
    monkeypatch.setattr(page.observer, "sample", lambda: observation)
    seen = []
    page.icon_cache.application_icon = lambda app, *args, **kwargs: seen.append(app)
    page.observe_switch = page.save_switches = lambda *args: None
    page.recorder.observe = lambda observation: None
    page._tick()
    assert "secret.exe" not in seen
    assert AppIconStore(hub.settings.data_dir).read("secret.exe") is None


def test_masked_watch_shows_no_site_icon(ui):
    _hub, window, _coordinator = ui
    watch = WebWatchView(
        watch_id="w",
        name="Private product",
        kind="page_change",
        source_url="https://www.youtube.com/item",
        sensitive=True,
    )
    view = window._web_watches_view
    window.render_web_watches(type(view)(watches=(watch,)))
    assert center(window.watch_list.item(0).icon()) == SITE_COLOR
    window.set_privacy_masked(True)
    item = window.watch_list.item(0)
    if item is not None:
        assert item.icon().isNull() and item.data(GLYPH_ROLE) == "Watchlists"


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "192.168.1.20", "nas.local"])
def test_local_watch_addresses_use_initials(ui, host):
    _hub, window, _coordinator = ui
    watch = WebWatchView(
        watch_id="w", name="Shelf", kind="page_change", source_url=f"http://{host}/page"
    )
    window.render_web_watches(type(window._web_watches_view)(watches=(watch,)))
    assert not window.watch_list.item(0).icon().isNull()


def test_help_note_keeps_every_point_and_opens_from_the_keyboard(qtbot):
    note = HelpNote("Short line.", (("Gaps", "Not recorded."), "Plain point"))
    qtbot.addWidget(note)
    note.show()
    assert note.text() == "Short line.\nGaps: Not recorded.\nPlain point"
    assert note.accessibleDescription() == note.text()
    assert note.body.isHidden()
    note.toggle.setFocus()
    qtbot.keyClick(note.toggle, " ")
    assert note.body.isVisible()
    assert {"Gaps", "Not recorded.", "Plain point"} <= {
        label.text() for label in note.body.findChildren(QLabel)
    }
    note.setText("Only a line")
    assert note.toggle.isHidden() and note.body.isHidden()
    note.clear()
    assert note.text() == "" and note.accessibleDescription() == ""
