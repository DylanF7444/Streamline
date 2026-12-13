"""Bound table layout work and prevent hidden Metrics refreshes during travel review."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHeaderView, QPushButton, QStyledItemDelegate, QTableWidget

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.metrics.contracts import MetricSource
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window
from personal_hub.ui.desktop.tables import set_readonly_rows

pytestmark = pytest.mark.ui


def test_visible_table_population_bounds_measurement_and_preserves_unchanged_cells(qapp, qtbot):
    class MeasuredDelegate(QStyledItemDelegate):
        measurements = 0

        def sizeHint(self, option, index):
            self.measurements += 1
            return super().sizeHint(option, index)

    table = QTableWidget(0, 6)
    qtbot.addWidget(table)
    delegate = MeasuredDelegate(table)
    table.setItemDelegate(delegate)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.resize(800, 450)
    table.show()
    qapp.processEvents()
    delegate.measurements = 0
    rows = tuple(
        tuple(f"Private sample {row} · {column}" for column in range(6)) for row in range(200)
    )
    assert set_readonly_rows(table, rows, tooltips=True, resize_rows=True)
    qapp.processEvents()
    # A sizing pass over 1,200 cells is fine; rescanning them per insertion is not.
    assert delegate.measurements < 20_000
    assert table.item(199, 5).text() == rows[199][5]
    table.setCurrentCell(20, 2)
    table.verticalScrollBar().setValue(table.verticalScrollBar().maximum() // 2)
    selected = table.currentItem()
    scroll = table.verticalScrollBar().value()
    assert not set_readonly_rows(table, rows, tooltips=True, resize_rows=True)
    assert table.currentItem() is selected and table.verticalScrollBar().value() == scroll
    updated = (*rows[:-1], (*rows[-1][:-1], "Revised sample"))
    assert set_readonly_rows(table, updated, tooltips=True, resize_rows=True)
    assert table.item(199, 5).text() == "Revised sample"
    assert table.currentItem() is selected
    set_readonly_rows(table, [], tooltips=True, resize_rows=True)
    assert table.rowCount() == 0 and table.currentItem() is None
    # Privacy clearing must not prevent the identical data from reloading later.
    set_readonly_rows(table, rows, tooltips=True, resize_rows=True)
    assert table.item(199, 5).text() == rows[199][5]


def test_travel_with_598_fixes_does_not_rebuild_overview_or_unchanged_table(
    qapp, qtbot, tmp_path, monkeypatch
):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    window = create_main_window(close_to_tray=False)
    window.set_reduced_motion(True)
    qtbot.addWidget(window)
    coordinator = HubDesktopCoordinator(container, window, qapp)
    for timer in window.findChildren(QTimer) + coordinator.findChildren(QTimer):
        timer.stop()
    hub = container.controller
    try:
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Synthetic phone", metric_ids=("steps",))
        )
        hub.location_repository.configure("phone", enabled=True)
        now = datetime.now(UTC).replace(microsecond=0)
        hub.location_repository.clock = lambda: now
        session = uuid4()
        records = tuple(
            LocationSample(
                record_id=uuid4(),
                session_id=session,
                recorded_at=now - timedelta(seconds=index),
                latitude=41 + (index % 20) * 0.0001,
                longitude=-87 + (index % 15) * 0.0001,
                accuracy_m=10,
                timezone="UTC",
            )
            for index in reversed(range(598))
        )
        hub.location_repository.ingest(LocationBatch(source_id="phone", records=records))
        window.show()
        daily_cards = Mock(wraps=window.metrics_page.refresh_daily_cards)
        monkeypatch.setattr(window.metrics_page, "refresh_daily_cards", daily_cards)
        window.show_destination("Metrics")
        daily_cards.assert_not_called()
        page = window.metrics_page
        overview = Mock(side_effect=AssertionError("Hidden Overview refresh"))
        monkeypatch.setattr(page, "refresh", overview)
        page.tabs.setCurrentWidget(page.travel)
        assert len(page.travel.records) == 598
        assert page.travel.details.rowCount() == 200
        assert "598 recorded fixes" in page.travel.summary.text()
        first = page.travel.details.item(0, 0)
        page.tick()
        assert page.travel.details.item(0, 0) is first
        next(
            button
            for button in page.travel.findChildren(QPushButton)
            if button.text() == "Refresh travel history"
        ).click()
        assert page.travel.details.item(0, 0) is first
        window.show_destination("Home")
        window.show_destination("Metrics")  # Restore the selected Travel section.
        assert page.travel.details.item(0, 0) is first
        overview.assert_not_called()
        window.set_privacy_masked(True)
        assert page.travel.details.rowCount() == 0
        assert not page.travel.records and not page.travel.features["features"]
    finally:
        coordinator.shutdown()
        container.close()
