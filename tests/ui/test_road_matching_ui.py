from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import uuid4

import pytest
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QMessageBox

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.location_history.road_matching import RoadMatchError
from personal_hub.metrics.contracts import MetricSource
from personal_hub.ui.desktop import travel_panel
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import create_main_window


@pytest.fixture
def travel(qapp, qtbot, tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        window = create_main_window(close_to_tray=False)
        qtbot.addWidget(window)
        coordinator = HubDesktopCoordinator(container, window, qapp)
        hub = container.controller
        now, session = datetime(2026, 12, 14, 12, tzinfo=UTC), uuid4()
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        hub.location_repository.clock = lambda: now
        hub.location_repository.configure("phone", enabled=True)
        records = tuple(
            LocationSample(
                record_id=uuid4(),
                session_id=session,
                recorded_at=now - timedelta(seconds=(2 - index) * 10),
                latitude=40.002 + (0.00004 if index == 1 else 0),
                longitude=-88.008 + index * 0.001,
                accuracy_m=10,
                timezone="UTC",
            )
            for index in range(3)
        )
        hub.location_repository.ingest(LocationBatch(source_id="phone", records=records))
        window.show()
        window.show_destination("Metrics")
        owner = window.metrics_page
        panel = owner.travel
        owner.tabs.setCurrentWidget(panel)
        panel.day.setDate(QDate(2026, 12, 14))
        panel.refresh()
        monkeypatch.setattr(owner, "confirm", lambda *_: QMessageBox.StandardButton.Yes)
        try:
            yield panel, hub, window, records
        finally:
            coordinator.shutdown()


def test_road_matching_is_explicit_and_can_compare_originals(travel, qtbot, monkeypatch):
    panel, hub, _window, records = travel
    calls = []

    def download(bounds, *, allowed):
        assert allowed()
        calls.append(bounds)
        return object()

    def match(features, _graph, *, cancelled):
        assert not cancelled()
        shaped = {
            "type": "FeatureCollection",
            "features": [
                {**feature, "properties": {**feature["properties"], "presentation": "road_matched"}}
                for feature in features["features"]
            ],
        }
        return shaped, 3

    monkeypatch.setattr(travel_panel, "download_roads", download)
    monkeypatch.setattr(travel_panel, "match_features", match)
    hub.sync_service.set_provider_relay_role("consumer")
    assert hub.network_requests_paused
    assert not calls
    assert panel.route_view.currentData() == "smoothed"
    panel.snap_roads()
    qtbot.waitUntil(lambda: panel._road_features is not None, timeout=5000)
    assert len(calls) == 1
    assert panel.route_view.currentData() == "roads"
    assert "3 fixes matched locally" in panel.route_status.text()
    assert panel.features["features"][0]["properties"]["presentation"] == "road_matched"
    panel.route_view.setCurrentIndex(panel.route_view.findData("recorded"))
    assert panel.features["features"][0]["geometry"]["coordinates"][1][1] == records[1].latitude
    assert hub.location_repository.records("phone") == records
    hub.set_network_paused(True)
    panel.snap_roads()
    assert len(calls) == 1
    panel.refresh()
    assert not panel.snap_button.isEnabled()


def test_default_and_road_views_prefer_gps_but_exact_table_retains_network(
    travel, qtbot, monkeypatch
):
    panel, hub, _window, records = travel
    network = records[0].model_copy(
        update={
            "record_id": uuid4(),
            "recorded_at": records[0].recorded_at + timedelta(seconds=5),
            "latitude": records[0].latitude + 0.0004,
            "provider": "network",
            "accuracy_m": 12,
        }
    )
    hub.location_repository.ingest(LocationBatch(source_id="phone", records=(network,)))
    panel.refresh()
    assert panel.details.rowCount() == 4
    assert len(panel.features["features"][0]["geometry"]["coordinates"]) == 3
    assert "GPS-preferred connected distance" in panel.summary.text()
    panel.route_view.setCurrentIndex(panel.route_view.findData("recorded"))
    assert len(panel.features["features"][0]["geometry"]["coordinates"]) == 4
    assert panel.features["features"][0]["geometry"]["coordinates"][1][1] == network.latitude
    inputs = []
    monkeypatch.setattr(travel_panel, "download_roads", lambda *_a, **_k: object())

    def match(features, *_args, **_kwargs):
        inputs.append(features)
        return features, 3

    monkeypatch.setattr(travel_panel, "match_features", match)
    panel.snap_roads()
    qtbot.waitUntil(lambda: panel._road_features is not None, timeout=5000)
    assert len(inputs[0]["features"][0]["geometry"]["coordinates"]) == 3
    assert hub.location_repository.count("phone") == 4


@pytest.mark.parametrize("change", ["mask", "selection", "hide", "pause"])
def test_inflight_results_cannot_restore_private_or_stale_routes(
    travel, qtbot, monkeypatch, change
):
    panel, hub, window, _records = travel
    entered, release = Event(), Event()

    def download(_bounds, *, allowed):
        entered.set()
        assert release.wait(5)
        if not allowed():
            raise RoadMatchError("Road download stopped.")
        return object()

    monkeypatch.setattr(travel_panel, "download_roads", download)
    monkeypatch.setattr(travel_panel, "match_features", lambda features, *_a, **_k: (features, 3))
    panel.snap_roads()
    future = panel._road_future
    qtbot.waitUntil(entered.is_set, timeout=5000)
    if change == "mask":
        window.set_privacy_masked(True)
        assert not panel.records
        assert not panel.recorded_features["features"]
        assert not panel.smoothed_features["features"]
    elif change == "selection":
        panel.day.setDate(panel.day.date().addDays(-1))
    elif change == "hide":
        window.show_destination("Tasks")
    else:
        hub.set_network_paused(True)
        panel.refresh()
    release.set()
    future.result(timeout=5)
    qtbot.wait(20)
    assert panel._road_features is None
    assert panel.route_view.findData("roads") < 0
    assert panel._road_job is None
