"""Offline history recovery, persistent Metrics navigation and source pause controls."""

from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QScrollArea, QToolButton

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.logging.contracts import ReflectionEntry
from personal_hub.metrics.contracts import (
    Measurement,
    MeasurementBatch,
    MetricDefinition,
    MetricSource,
)
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import SourceView, create_main_window

pytestmark = pytest.mark.ui


@pytest.fixture
def ui(qapp, qtbot, tmp_path):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    container.lifecycle.start()
    window = create_main_window(close_to_tray=False)
    window.set_reduced_motion(True)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    window.show()
    yield container.controller, window
    coordinator.shutdown()
    window.set_text_scale(1.0)
    container.close()


def test_history_recovery_finds_old_records_without_changing_them(ui):
    hub, window = ui
    old = datetime.now(UTC) - timedelta(days=60)
    activity = hub.log_progress(description="Earlier progress", occurred_at=old)
    reflection = hub.save_reflection(
        ReflectionEntry(display_date=old.date(), title="Earlier writing", body="Keep this text")
    )
    workspace = window.logging_workspace
    queries = []
    workspace.requested.connect(lambda action, value: queries.append((action, value)))
    for name in ("Activity", "Reflection"):
        window.show_destination(name)
        filters = workspace.filters[name]
        filters.search.setText("unmatched search")
        if name == "Activity":
            filters.kind.setCurrentIndex(1)
            filters.tag.setText("unmatched-tag")
            filters.undone.setChecked(True)
        assert "No " in workspace.statuses[name].text()
        assert "Clear filters" in workspace.statuses[name].text()
        queries.clear()
        filters.clear_button.click()
        assert queries == [("query", name)]
        assert filters.period.currentText() == "All dates"
        assert not filters.search.text() and not filters.tag.text()
        assert filters.kind.currentIndex() == 0 and not filters.undone.isChecked()
        assert filters.start.isHidden() and filters.end.isHidden()
        # Rendering replaces these mappings, so inspect the current one.
        records = workspace.activity if name == "Activity" else workspace.reflections
        assert len(records) == 1
    assert hub.list_activity()[0] == activity
    assert hub.list_reflections()[0] == reflection


def test_filter_recovery_preserves_invalid_reflection_draft_and_privacy(ui):
    hub, window = ui
    window.show_destination("Reflection")
    workspace = window.logging_workspace
    workspace.new_reflection()
    filters = workspace.filters["Reflection"]
    workspace.body.setPlainText("x" * 20_001)
    before = filters.period.currentIndex()
    filters.clear_button.click()
    assert filters.period.currentIndex() == before
    assert workspace.body.toPlainText() == "x" * 20_001
    assert workspace.dirty and "Not saved" in workspace.saved.text()
    workspace.body.setPlainText("Saved writing")
    filters.clear_button.click()
    assert hub.list_reflections()[0].body == "Saved writing"
    window.set_privacy_masked(True)
    queries = []
    workspace.requested.connect(lambda *args: queries.append(args))
    workspace.clear_filters("Reflection")
    assert not queries and not workspace.body.toPlainText()


def test_metrics_sections_stay_reachable_at_minimum_size_and_large_text(ui, qtbot):
    hub, window = ui
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Long device name " * 6, metric_ids=("steps",))
    )
    window.resize(720, 460)
    window.apply_accessibility_preferences(text_scale=1.75, high_contrast=True, reduced_motion=True)
    window.show_destination("Metrics")
    view = window.metrics_page
    qtbot.waitUntil(view.section_choice.isVisible)
    assert view.tabs.tabBar().isHidden()
    for index in range(view.tabs.count()):
        view.section_choice.setCurrentIndex(index)
        qtbot.wait(1)
        page = view.tabs.currentWidget()
        assert isinstance(page, QScrollArea)
        assert page.horizontalScrollBar().maximum() == 0, view.tabs.tabText(index)
        page.verticalScrollBar().setValue(page.verticalScrollBar().maximum())
        assert view.section_choice.visibleRegion().contains(view.section_choice.rect())
        # Keyboard selection still switches sections after scrolling far down.
        view.section_choice.setFocus()
        qtbot.keyClick(view.section_choice, Qt.Key.Key_Home)
        assert view.tabs.currentIndex() == 0
    view.tabs.setCurrentWidget(view.travel)
    assert view.section_choice.currentText() == "Travel history"
    for button in view.travel.findChildren(QToolButton):
        if button.isCheckable():
            button.setChecked(True)
    qtbot.wait(1)
    assert view.travel.horizontalScrollBar().maximum() == 0
    view.travel.configure_button.setFocus()
    qtbot.waitUntil(
        lambda: view.travel.configure_button.visibleRegion().contains(
            view.travel.configure_button.rect()
        )
    )
    view.status.setText("Nothing was deleted. Choose another date.")
    qtbot.wait(1)
    assert view.status.visibleRegion().contains(view.status.rect())
    view.status.setText("Review the selected source and connection settings. " * 20)
    qtbot.wait(1)
    assert view.status.verticalScrollBar().maximum() > 0
    assert view.status.horizontalScrollBar().maximum() == 0
    assert view.section_choice.visibleRegion().contains(view.section_choice.rect())
    view.status.setFocus()
    qtbot.waitUntil(view.status.hasFocus)
    qtbot.keyClick(view.status, Qt.Key.Key_PageDown)
    assert view.status.verticalScrollBar().value() > 0
    window.resize(1400, 900)
    qtbot.wait(1)
    assert view.section_choice.isHidden() and view.tabs.tabBar().isVisible()
    assert view.tabs.currentWidget() is view.travel


def test_travel_empty_permission_states_and_local_action_feedback(ui, monkeypatch):
    hub, window = ui
    owner = window.metrics_page
    travel = owner.travel
    assert "No shared phone history" in travel.summary.text()
    assert not travel.configure_button.isEnabled()
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
    )
    window.show_destination("Metrics")
    owner.tabs.setCurrentWidget(travel)
    travel.refresh()
    assert "No samples in this period" in travel.summary.text()
    assert travel.configure_button.isEnabled()
    hub.location_repository.configure("phone", enabled=True)
    travel.refresh()
    assert "No samples in this period" in travel.summary.text()
    monkeypatch.setattr(owner, "confirm", lambda *args: pytest.fail("No deletion to confirm"))
    travel.delete()
    assert "No location samples" in owner.status.text()
    hub.metrics_repository.revoke("phone")
    travel.refresh()
    assert "revoked" in travel.summary.text()
    window.set_network_refresh_paused(True)
    travel.load_map()
    assert travel.browser is None and "network refresh enabled" in owner.status.text()
    window.set_privacy_masked(True)
    assert not owner.status.text() and not travel.summary.text()


def test_sources_resume_uses_existing_pause_signal_and_compact_actions(ui, qtbot):
    _, window = ui
    window.resize(720, 460)
    window.apply_accessibility_preferences(text_scale=1.75, high_contrast=True, reduced_motion=True)
    window.show_destination("Sources")
    window.render_sources([SourceView("mail", "Mail", status="stale")])
    refreshes, pauses = [], []
    window.source_refresh_requested.connect(refreshes.append)
    window.network_pause_changed.connect(pauses.append)
    window.set_network_refresh_paused(True)
    assert window.source_resume_button.isVisible()
    assert "Resume network refresh" in window.source_guidance_label.text()
    window.set_locked(True)
    assert not window.source_resume_button.isEnabled()
    window.set_locked(False)
    window.source_resume_button.setFocus()
    qtbot.waitUntil(
        lambda: window.source_resume_button.visibleRegion().contains(
            window.source_resume_button.rect()
        )
    )
    qtbot.keyClick(window.source_resume_button, Qt.Key.Key_Space)
    assert pauses == [True, False] and refreshes == []
    assert window.source_resume_button.isHidden()
    assert "paused" not in window.source_guidance_label.text()
    for name in ("Sources", "Settings"):
        window.show_destination(name)
        page = window.page_widgets[name]
        qtbot.wait(1)
        assert page.horizontalScrollBar().maximum() == 0, name


def test_measurement_import_and_deletion_report_results_without_changing_scope(
    ui, monkeypatch, tmp_path
):
    hub, window = ui
    view = window.metrics_page
    hub.metrics_repository.define(
        MetricDefinition(metric_id="temperature", name="Temperature", unit="celsius")
    )
    hub.metrics_repository.enroll(
        MetricSource(source_id="sensor", name="Sensor", metric_ids=("temperature",))
    )
    batch = MeasurementBatch(
        source_id="sensor",
        records=(
            Measurement(
                record_id="one",
                metric_id="temperature",
                revision=1,
                value=12,
                unit="celsius",
                start=datetime.now(UTC),
            ),
        ),
    )
    path = tmp_path / "readings.json"
    path.write_text(batch.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(view, "choose_file", lambda *args: str(path))
    confirmations = []

    def confirm(*args):
        confirmations.append(args)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(view, "confirm", confirm)
    window.show_destination("Metrics")
    view.refresh()
    view.metric_choice.setCurrentIndex(view.metric_choice.findData("temperature"))
    view.raw_import(False)
    assert "Saved: 1" in view.status.text()
    assert hub.metrics_repository.records(source_id="sensor")[0][1].value == 12
    view.raw_import(False)
    assert "Unchanged: 1" in view.status.text()
    view.source.setCurrentIndex(view.source.findData("sensor"))
    view.delete_history()
    assert "Deleted 1 measurement records" in view.status.text()
    assert not hub.metrics_repository.records(source_id="sensor")
    confirmations.clear()
    view.delete_history()
    assert "No measurement records" in view.status.text()
    assert not confirmations
