"""Preserve native feature actions and privacy across the reorganized workspaces."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QScrollArea

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import FeedEntryView, NewsView, create_main_window

pytestmark = pytest.mark.ui


def test_news_is_separate_and_its_reader_clears_on_privacy(qtbot):
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    assert window.page_widgets["News"] is not window.page_widgets["Watchlists"]
    window.render_news(
        NewsView(
            entries=(
                FeedEntryView(
                    entry_id="entry",
                    subscription_id="feed",
                    title="Private headline",
                    summary_text="Private saved summary",
                    source_name="A feed",
                    url="https://example.test/",
                ),
            )
        )
    )
    window.set_news_subscription_selection(())
    # Explicitly expose the loaded entry without granting any provider access.
    window._news_selection_explicit = False
    window._render_news_entries()
    window.news_entries_list.setCurrentRow(0)
    assert "Private saved summary" in window.news_reader.toPlainText()
    window.news_manage_button.setChecked(True)
    window.news_subscription_title_input.setText("Private draft")
    window.set_privacy_masked(True)
    assert not window.news_reader.toPlainText()
    assert window.news_management.isHidden()
    assert not window.news_subscription_title_input.text()
    assert not window.news_manage_button.isEnabled()
    window.set_privacy_masked(False)
    window.news_entries_list.setCurrentRow(0)
    window.set_locked(True)
    assert not window.news_reader.toPlainText()


def test_header_pause_and_mask_use_existing_authority(qtbot):
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    pauses, saves = [], []
    window.network_pause_changed.connect(pauses.append)
    window.settings_save_requested.connect(saves.append)
    window.header_network_button.click()
    assert pauses == [True] and window.tray_controller.network_refresh_paused
    window.header_privacy_button.click()
    assert window.privacy_masked and saves[-1] == {"privacy_masking": True}
    window.set_locked(True)
    assert not window.header_privacy_button.isEnabled()
    window.header_privacy_button.click()
    assert window.privacy_masked


def test_section_controls_keep_instances_values_and_settings_signals(qtbot):
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    sections = window.settings_workspace
    expected = {
        "appearance": [
            window.settings_text_scale_combo,
            window.settings_checkboxes["high_contrast"],
        ],
        "privacy": [
            window.settings_inputs["default_timezone"],
            window.settings_checkboxes["privacy_masking"],
        ],
        "notifications": [
            window.settings_inputs["digest_time"],
            window.settings_checkboxes["quiet_hours_enabled"],
        ],
        "retention": [window.settings_inputs["message_retention_days"]],
        "storage": [
            window.settings_backup_button,
            window.settings_restore_button,
            window.settings_storage_optimize_button,
        ],
        "sync": [window.sync_passphrase_input, window.sync_role_combo],
        "diagnostics": [window.diagnostics_list],
    }
    for section, controls in expected.items():
        assert window.show_settings_section(section)
        current = sections.pages.currentWidget()
        assert all(current.isAncestorOf(control) for control in controls)
    window.settings_inputs["message_retention_days"].setText("0")
    changes = []
    window.settings_save_requested.connect(changes.append)
    window.settings_top_save_button.click()
    assert changes[-1]["message_summary_retention_days"] == "0"


def test_management_shortcuts_preserve_coordinator_panels_and_travel(qtbot, qapp, tmp_path):
    container = build_hub_container(HubSettings(data_dir=tmp_path))
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    try:
        window.management_shortcuts["Devices"].click()
        assert window.active_destination == "Settings"
        assert window.settings_workspace.selector.currentData() == "devices"
        device_panel = coordinator.device_sync_coordinator.devices
        assert window.settings_workspace.pages.currentWidget().isAncestorOf(device_panel)
        window.management_shortcuts["Sync"].click()
        assert window.settings_workspace.selector.currentData() == "sync"
        window.travel_shortcut.click()
        assert window.active_destination == "Metrics"
        assert window.metrics_page.tabs.currentWidget() is window.metrics_page.travel
    finally:
        coordinator.shutdown()
        container.close()


def test_failed_reflection_save_keeps_mode_selection_and_does_not_block_masking(
    qtbot, qapp, tmp_path, monkeypatch
):
    container = build_hub_container(HubSettings(data_dir=tmp_path))
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    try:
        window.show_destination("Reflection")
        view = window.logging_workspace
        view.new_reflection()
        view.body.setPlainText("Private unsaved draft")

        def unavailable(_entry):
            raise OSError("Synthetic save failure")

        monkeypatch.setattr(container.controller, "save_reflection", unavailable)
        window.mode_switch.buttons["Tracking"].click()
        assert window.workspace_mode == "Logging"
        assert window.mode_switch.buttons["Logging"].isChecked()
        assert not window.mode_switch.buttons["Tracking"].isChecked()
        window.header_privacy_button.click()
        assert window.privacy_masked
        assert not view.body.toPlainText()
        assert view.private_draft is not None
    finally:
        coordinator.shutdown()
        container.close()


def test_all_pages_and_sections_fit_compact_large_text(qtbot):
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    window.set_network_refresh_paused(True)
    window.apply_accessibility_preferences(text_scale=1.75, high_contrast=True, reduced_motion=True)
    window.resize(720, 460)
    window.show()
    for destination, page in window.page_widgets.items():
        window.show_destination(destination)
        QApplication.processEvents()
        if isinstance(page, QScrollArea):
            assert page.horizontalScrollBar().maximum() == 0, destination
    for section in window.settings_workspace.layouts:
        window.show_settings_section(section)
        QApplication.processEvents()
        page = window.settings_workspace.pages.currentWidget()
        assert page.horizontalScrollBar().maximum() == 0, section


def test_workspace_native_render_evidence(qtbot):
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    window.set_network_refresh_paused(True)
    window.set_reduced_motion(True)
    window.resize(1280, 900)
    window.show()
    evidence = Path(".benchmark-data/ui-refactor")
    evidence.mkdir(parents=True, exist_ok=True)
    for destination in window.page_widgets:
        window.show_destination(destination)
        QApplication.processEvents()
        assert window.grab().save(str(evidence / (destination.lower().replace(" ", "-") + ".png")))
    for section in window.settings_workspace.layouts:
        window.show_settings_section(section)
        QApplication.processEvents()
        assert window.grab().save(str(evidence / f"settings-{section}.png"))
    window.mode_switch.buttons["Logging"].setFocus()
    qtbot.keyClick(window.mode_switch.buttons["Logging"], Qt.Key.Key_Space)
    assert window.workspace_mode == "Logging"
