"""Real Qt website icons update from cache and clear with masking/deletion."""

import base64
from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import QDate
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QMessageBox
from test_screen_time_ui import ui as screen_ui  # noqa: F401

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.ui.desktop.usage_icons import UsageIconCache

pytestmark = pytest.mark.ui

PIXELS = bytes([255, 80, 40, 255]) * 1024
ENCODED = base64.b64encode(PIXELS).decode("ascii")


def test_website_rows_replace_initials_and_reuse_disk_icons(screen_ui, monkeypatch, tmp_path):  # noqa: F811
    hub, window, page = screen_ui
    start = datetime(2026, 12, 16, 12, tzinfo=UTC)
    hub.browser_time_repository.save(
        BrowserTimeSession(
            browser="chrome", domain="example.com", start=start, end=start + timedelta(minutes=1)
        )
    )
    page.start_date.setDate(QDate(2026, 12, 16))
    page.end_date.setDate(QDate(2026, 12, 16))
    page.workspace.tabs.setCurrentIndex(1)
    page.browser.refresh()
    fallback = page.browser.sites.item(0, 0).icon().cacheKey()
    page.browser.runtime.icons.save("example.com", ENCODED)
    page.browser.refresh()
    icon = page.browser.sites.item(0, 0).icon()
    assert icon.cacheKey() != fallback
    assert icon.pixmap(32, 32).toImage().pixelColor(0, 0).getRgb() == (255, 80, 40, 255)
    rendered = page.browser.sites.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    assert bytes(rendered.constBits()).count(bytes([255, 80, 40, 255])) >= 100
    page.browser.sites.grab().save(str(tmp_path / "website-icons.png"))
    cache = UsageIconCache()
    cache.site_store = page.browser.runtime.icons
    assert cache.website_icon("example.com").pixmap(32, 32).toImage().pixelColor(0, 0).red() == 255
    page.workspace.open_history(page.browser)
    assert (
        page.browser.sessions.item(0, 3).icon().pixmap(32, 32).toImage().pixelColor(0, 0).red()
        == 255
    )
    page.workspace.back()
    page.workspace.tabs.setCurrentIndex(2)
    assert (
        page.workspace.timeline_table.item(0, 4)
        .icon()
        .pixmap(32, 32)
        .toImage()
        .pixelColor(0, 0)
        .red()
        == 255
    )
    page.workspace.tabs.setCurrentIndex(1)
    window.set_privacy_masked(True)
    assert page.browser.sites.rowCount() == 0
    assert not page.icon_cache._sites
    window.set_privacy_masked(False)
    assert page.browser.sites.rowCount() == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    page.browser.delete.click()
    assert page.browser.runtime.icons.read("example.com") is None
    assert page.browser.sites.rowCount() == 0


def test_restore_clears_derived_favicon_cache(screen_ui, tmp_path):  # noqa: F811
    hub, _window, page = screen_ui
    backup = hub.backup_database(tmp_path / "backup.db")
    page.browser.runtime.icons.save("example.com", ENCODED)
    hub.restore_database(backup)
    assert page.browser.runtime.icons.read("example.com") is None
