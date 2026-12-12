"""Saved aggregate editing, device contributions, cards and privacy use the real UI."""

from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import QDate, Qt

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.combined import CombinedMetrics
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window


def test_combined_metric_save_breakdown_daily_card_privacy_and_delete(qapp, qtbot, tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path, default_timezone="UTC")) as container:
        hub = container.controller
        stamp = datetime(2026, 12, 10, 12, tzinfo=UTC)
        hub.screen_time_repository.save(
            ScreenTimeSession(
                app="reader.exe",
                start=stamp,
                end=stamp + timedelta(minutes=30),
            )
        )
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            page = window.metrics_page
            view = page.combined
            window.screen_time_page.combined_button.click()
            assert page.tabs.currentWidget() is page.combined_tab
            view.start.setDate(QDate(stamp.date()))
            view.end.setDate(QDate(stamp.date()))
            view.name.setText("My device total")
            view.card.setChecked(True)
            view.save()
            assert view.table.rowCount() == 1
            assert view.table.item(0, 0).text() == "This PC"
            assert view.table.item(0, 1).text() == "pc:" + hub.sync_service.device_id()
            assert view.table.item(0, 2).text() == "0h 30m 00s"
            assert view.table.item(0, 3).text() == "100.0%"
            assert "My device total: 0h 30m 00s" in view.summary.text()
            saved = CombinedMetrics(hub).saved()
            assert len(saved) == 1 and saved[0].daily_card
            cards = view.daily_cards(stamp.date())
            assert cards[0][0:2] == ("My device total", "0h 30m 00s")
            page.daily.day = stamp.date()
            page.refresh()
            assert "My device total" in page.daily_label.toPlainText()

            window.set_privacy_masked(True)
            assert view.table.rowCount() == 0
            assert view.devices.count() == 0
            assert not view.summary.text() and not view.name.text()
            assert view.saved.count() == 0
            assert not page.daily_label.toPlainText()
            view.refresh_choices()
            assert view.devices.count() == 0 and not view.daily_cards(stamp.date())
            window.set_privacy_masked(False)
            assert view.saved.count() == 2
            view.saved.setCurrentIndex(1)
            assert view.name.text() == "My device total"
            view.remove()
            assert not CombinedMetrics(hub).saved()
            assert hub.screen_time_repository.summary(stamp.date(), stamp.date(), "UTC")
        finally:
            coordinator.shutdown()


def test_subset_edit_is_preserved_and_invalid_range_clears_old_results(qapp, qtbot, tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path, default_timezone="UTC")) as container:
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            page = window.metrics_page
            page.tabs.setCurrentWidget(page.combined_tab)
            view = page.combined
            view.all_devices.setChecked(False)
            view.devices.item(0).setCheckState(Qt.CheckState.Unchecked)
            with pytest.raises(ValueError):
                view.save()
            assert not CombinedMetrics(container.controller).saved()
            view.devices.item(0).setCheckState(Qt.CheckState.Checked)
            view.name.setText("Only my PC")
            view.save()
            view.name.setText("Unsaved name")
            page.set_state(private=False, locked=False)
            page.refresh()
            assert view.name.text() == "Unsaved name"
            view.name.setText("Only my PC")
            page.tabs.setCurrentIndex(0)
            page.tabs.setCurrentWidget(page.combined_tab)
            assert view.name.text() == "Only my PC"
            assert not view.all_devices.isChecked()
            assert view.devices.item(0).checkState() == Qt.CheckState.Checked
            view.end.setDate(view.start.date().addDays(-1))
            assert view.table.rowCount() == 0
            assert "up to 366 days" in view.summary.text()
        finally:
            coordinator.shutdown()
