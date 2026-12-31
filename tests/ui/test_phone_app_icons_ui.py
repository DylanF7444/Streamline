"""Real Qt rows display source-specific phone pixels and refresh after cache changes."""

import base64
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate
from PySide6.QtGui import QImage
from test_screen_time_ui import ui  # noqa: F401

from personal_hub.metrics.contracts import MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch, PhoneUsageInterval

pytestmark = pytest.mark.ui


def seed(hub, source, color):
    hub.metrics_repository.enroll(
        MetricSource(source_id=source, name=source, metric_ids=("steps",))
    )
    hub.phone_usage_repository.configure(source, True)
    start = datetime(2026, 12, 16, 12, tzinfo=UTC)
    value = PhoneUsage(
        record_id=uuid4(),
        day=date(2026, 12, 16),
        timezone="UTC",
        app="org.reader",
        duration_millis=60_000,
        revision=1,
        intervals=(PhoneUsageInterval(start=start, end=start + timedelta(minutes=1)),),
    )
    hub.phone_usage_repository.ingest(PhoneUsageBatch(source_id=source, records=(value,)))
    pixels = base64.b64encode(bytes(color) * 1024).decode("ascii")
    icons = hub.phone_usage_repository.icons
    icons.save(icons.key(source, value.app), pixels)
    icons.save_label(
        icons.key(source, value.app), "Reader" if source == "phone" else "Other Reader"
    )
    return value


def color(item):
    return item.icon().pixmap(32, 32).toImage().pixelColor(0, 0).getRgb()


@pytest.mark.parametrize("locked", [False, True])
def test_phone_icons_follow_source_in_totals_history_and_timeline(ui, tmp_path, locked):  # noqa: F811
    hub, window, page = ui
    blue, red = (20, 120, 240, 255), (240, 70, 20, 255)
    seed(hub, "phone", blue)
    seed(hub, "other-phone", red)
    page.start_date.setDate(QDate(2026, 12, 16))
    page.end_date.setDate(QDate(2026, 12, 16))
    window.show_destination("Screen time")
    page.refresh()
    workspace = page.workspace
    for source, expected in (("phone", blue), ("other-phone", red)):
        workspace.device_source.setCurrentIndex(workspace.device_source.findData(source))
        assert color(page.apps.item(0, 0)) == expected
        label = "Reader" if source == "phone" else "Other Reader"
        assert page.apps.item(0, 0).text() == label
        rendered = page.apps.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        assert bytes(rendered.constBits()).count(bytes(expected)) >= 100
        workspace.open_history(page)
        assert color(page.sessions.item(0, 2)) == expected
        assert page.sessions.item(0, 2).text() == label
        workspace.back()
        workspace.tabs.setCurrentIndex(2)
        assert color(workspace.timeline_table.item(0, 4)) == expected
        assert workspace.timeline_table.item(0, 4).text() == label
        workspace.tabs.setCurrentIndex(0)
    # Native render verifies the real review layout in addition to item metadata.
    page.apps.grab().save(str(tmp_path / "phone-icons.png"))
    if locked:
        window.set_locked(True)
    else:
        window.set_privacy_masked(True)
    assert not page.apps.rowCount() and not page.icon_cache._phones
    assert not workspace.app_icon_sources
    if locked:
        window.set_locked(False)
    else:
        window.set_privacy_masked(False)
    assert color(page.apps.item(0, 0)) in (blue, red)


def test_phone_labels_are_searchable_and_user_alias_wins(ui):  # noqa: F811
    from personal_hub.screen_time.contracts import AppRule

    hub, window, page = ui
    seed(hub, "phone", (20, 120, 240, 255))
    page.start_date.setDate(QDate(2026, 12, 16))
    page.end_date.setDate(QDate(2026, 12, 16))
    window.show_destination("Screen time")
    page.filter.setText("Reader")
    page.refresh()
    assert page.apps.rowCount() == 1
    page.settings = page.settings.model_copy(
        update={"rules": {"org.reader": AppRule(name="My books")}}
    )
    hub.settings_repository.set("screen_time.settings", page.settings.model_dump(mode="json"))
    page.filter.setText("My books")
    page.refresh()
    assert page.apps.item(0, 0).text() == "My books"


def test_phone_fallback_updates_when_pixels_arrive_change_or_are_deleted(ui, tmp_path):  # noqa: F811
    hub, _window, page = ui
    red, blue = (240, 70, 20, 255), (20, 120, 240, 255)
    value = seed(hub, "phone", red)
    icons = hub.phone_usage_repository.icons
    key = icons.key("phone", value.app)
    icons.clear()
    fallback = page.icon_cache.application_icon(value.app, source_ids=("phone",)).cacheKey()
    for i, expected in enumerate((red, blue)):
        icons.save(key, base64.b64encode(bytes(expected) * 1024).decode("ascii"), now=i + 1)
        icon = page.icon_cache.application_icon(value.app, source_ids=("phone",))
        assert icon.cacheKey() != fallback
        assert icon.pixmap(32, 32).toImage().pixelColor(0, 0).getRgb() == expected
    backup = hub.backup_database(tmp_path / "backup.db")
    hub.restore_database(backup)
    assert icons.read(key) is None
    assert page.icon_cache.application_icon(value.app, source_ids=("phone",)).cacheKey() == fallback
