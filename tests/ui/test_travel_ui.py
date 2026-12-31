from datetime import UTC, datetime, timedelta
from uuid import uuid4

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.metrics.contracts import MetricSource
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window


def test_travel_day_week_deletion_privacy_and_map_lifecycle(qapp, qtbot, tmp_path, monkeypatch):
    from personal_hub.ui.desktop import map_browser

    class FakeMap(QWidget):
        status_changed = Signal(str)

        def __init__(self, parent, **options):
            super().__init__(parent)
            self.allowed = options["allowed"]
            self.stopped = False
            self.features = None

        def set_route(self, features, *, fit=False):
            self.features = features

        def shutdown(self):
            self.stopped = True

    monkeypatch.setattr(map_browser, "MapBrowser", FakeMap)
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        try:
            hub = container.controller
            now = datetime(2026, 11, 24, 18, tzinfo=UTC)
            hub.metrics_repository.enroll(
                MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
            )
            hub.location_repository.clock = lambda: now
            hub.location_repository.configure("phone", enabled=True)
            session = uuid4()
            records = tuple(
                LocationSample(
                    record_id=uuid4(),
                    session_id=session,
                    recorded_at=now - timedelta(seconds=index * 10),
                    latitude=41.88 + index * 0.001,
                    longitude=-87.63,
                    accuracy_m=10,
                    timezone="America/Chicago",
                )
                for index in (2, 1, 0)
            )
            hub.location_repository.ingest(LocationBatch(source_id="phone", records=records))
            window.show()
            window.show_destination("Metrics")
            owner = window.metrics_page
            travel = owner.travel
            owner.tabs.setCurrentWidget(travel)
            travel.day.setDate(QDate(2026, 11, 24))
            travel.refresh()
            assert travel.details.rowCount() == 3
            assert "3 recorded fixes" in travel.summary.text()
            assert "Gaps over 1 minute" in travel.summary.text()
            assert travel.features["features"][0]["geometry"]["type"] == "LineString"
            travel.period.setCurrentIndex(1)
            assert "2026-11-23 through 2026-11-29" in travel.summary.text()
            hub.sync_service.set_provider_relay_role("consumer")
            assert hub.network_requests_paused
            travel.load_map()
            browser = travel.browser
            assert browser and browser.allowed()
            assert browser.features["features"]
            hub.set_network_paused(True)
            assert not browser.allowed()
            travel.refresh()
            assert browser.stopped and travel.browser is None
            hub.set_network_paused(False)
            travel.load_map()
            browser = travel.browser
            window.set_privacy_masked(True)
            assert browser.stopped
            assert not travel.records and not travel.features["features"]
            assert travel.details.rowCount() == 0 and not travel.summary.text()
            assert travel.source.count() == 0
            window.set_privacy_masked(False)
            travel.refresh()
            assert travel.details.rowCount() == 3
            monkeypatch.setattr(owner, "confirm", lambda *args: QMessageBox.StandardButton.Yes)
            travel.delete()
            assert travel.details.rowCount() == 0
            assert (
                hub.location_repository.ingest(LocationBatch(source_id="phone", records=records))[
                    "suppressed"
                ]
                == 3
            )
        finally:
            coordinator.shutdown()
