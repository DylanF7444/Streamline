import copy
import io
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs
from uuid import uuid4

import pytest

from personal_hub.location_history.contracts import LocationSample
from personal_hub.location_history.road_matching import (
    RoadGraph,
    RoadMatchError,
    match_features,
    road_bounds,
)
from personal_hub.location_history.road_network import MAX_ROAD_BYTES, download_roads
from personal_hub.location_history.routes import route_features

BOUNDS = (40.0, -88.01, 40.01, -88.0)
SESSION = uuid4()


def way(ids, coordinates, highway="residential"):
    return {
        "type": "way",
        "nodes": ids,
        "geometry": [{"lon": p[0], "lat": p[1]} for p in coordinates],
        "tags": {"highway": highway},
    }


def points(coordinates, accuracy=10):
    return tuple(
        LocationSample(
            record_id=uuid4(),
            session_id=SESSION,
            recorded_at=datetime(2026, 12, 14, tzinfo=UTC) + timedelta(seconds=i * 10),
            latitude=lat,
            longitude=lon,
            accuracy_m=accuracy,
            timezone="UTC",
        )
        for i, (lon, lat) in enumerate(coordinates)
    )


def line(coordinates, accuracy=10):
    return route_features(points(coordinates, accuracy), "UTC", smooth=True)[0]


def test_match_follows_connected_corner_geometry_and_keeps_observations():
    graph = RoadGraph(
        {
            "elements": [
                way(
                    [1, 2, 3],
                    [(-88.009, 40.002), (-88.005, 40.002), (-88.005, 40.008)],
                )
            ]
        },
        BOUNDS,
    )
    original = line([(-88.008, 40.00205), (-88.006, 40.00202), (-88.00505, 40.006)])
    saved = copy.deepcopy(original)
    matched, count = match_features(original, graph)
    assert count == 3
    assert original == saved
    shape = matched["features"][0]
    assert shape["properties"]["presentation"] == "road_matched"
    coordinates = shape["geometry"]["coordinates"]
    assert any(abs(lon + 88.005) < 1e-7 and abs(lat - 40.002) < 1e-7 for lon, lat in coordinates)
    assert all(abs(lon + 88.005) < 1e-7 or abs(lat - 40.002) < 1e-7 for lon, lat in coordinates)


def test_parallel_equally_likely_roads_are_left_unsnapped():
    graph = RoadGraph(
        {
            "elements": [
                way([1, 2], [(-88.009, 40.0049), (-88.001, 40.0049)]),
                way([3, 4], [(-88.009, 40.0051), (-88.001, 40.0051)]),
            ]
        },
        BOUNDS,
    )
    original = line([(-88.008, 40.005), (-88.006, 40.005), (-88.004, 40.005)])
    matched, count = match_features(original, graph)
    assert count == 0
    assert matched == original


def test_disconnected_crossing_is_not_an_intersection_and_distant_fixes_are_not_forced():
    graph = RoadGraph(
        {
            "elements": [
                way([1, 2], [(-88.009, 40.002), (-88.001, 40.002)]),
                way([3, 4], [(-88.005, 40.001), (-88.005, 40.009)], "footway"),
            ]
        },
        BOUNDS,
    )
    original = line([(-88.008, 40.002), (-88.006, 40.002), (-88.005, 40.006)])
    matched, count = match_features(original, graph)
    assert count == 0
    assert all(f["properties"]["presentation"] != "road_matched" for f in matched["features"])
    distant = line([(-88.008, 40.008), (-88.007, 40.008), (-88.006, 40.008)])
    assert match_features(distant, graph)[1] == 0


def test_no_match_crosses_session_gap_or_poor_accuracy():
    graph = RoadGraph({"elements": [way([1, 2], [(-88.009, 40.002), (-88.001, 40.002)])]}, BOUNDS)
    records = list(points([(-88.008, 40.002), (-88.006, 40.002), (-88.004, 40.002)]))
    records[1] = records[1].model_copy(update={"accuracy_m": 100})
    features, _ = route_features(records, "UTC", smooth=True)
    assert match_features(features, graph) == (features, 0)
    with pytest.raises(RoadMatchError, match="stopped"):
        match_features(line([(-88.008, 40.002)]), graph, cancelled=lambda: True)


def test_smoothing_reduces_jitter_spikes_and_preserves_corners_records_and_distance():
    records = points([(-88.008, 40.002), (-88.007, 40.00205), (-88.006, 40.002)])
    raw, distance = route_features(records, "UTC")
    smooth, same_distance = route_features(records, "UTC", smooth=True)
    assert same_distance == distance
    assert 40.002 < smooth["features"][0]["geometry"]["coordinates"][1][1] < 40.00205
    assert records[1].latitude == 40.00205
    assert raw["features"][0]["geometry"]["coordinates"][1][1] == 40.00205
    corner = points([(-88.008, 40.002), (-88.006, 40.002), (-88.006, 40.004)])
    assert route_features(corner, "UTC", smooth=True)[0]["features"][0]["geometry"]["coordinates"][
        1
    ] == [-88.006, 40.002]
    spike = points([(-88.008, 40.002), (-88.008, 40.003), (-88.008, 40.002)])
    assert route_features(spike, "UTC", smooth=True)[0]["features"][0]["geometry"]["coordinates"][
        1
    ] == [-88.008, 40.002]


def test_download_bounds_are_rounded_and_large_ranges_are_rejected():
    records = points([(-88.00555, 40.00444), (-88.00444, 40.00555)])
    assert road_bounds(records) == BOUNDS
    with pytest.raises(RoadMatchError, match="100 km"):
        road_bounds(points([(-88, 40), (-87, 41)]))
    with pytest.raises(RoadMatchError, match="5,000"):
        road_bounds(records * 2501)


def test_coarse_outlier_does_not_expand_download_area_and_pause_after_read_discards_data():
    records = points([(-88.00555, 40.00444), (-88.00444, 40.00555)])
    coarse = records[0].model_copy(update={"accuracy_m": 3000, "latitude": 50.0})
    assert road_bounds(records + (coarse,)) == BOUNDS
    with pytest.raises(RoadMatchError, match="No fixes"):
        road_bounds((coarse,))
    online = True
    payload = {"elements": [way([1, 2], [(-88.009, 40.002), (-88.001, 40.002)])]}

    class PauseDuringRead(Response):
        def read(self, size):
            nonlocal online
            body = super().read(size)
            online = False
            return body

    with pytest.raises(RoadMatchError, match="stopped"):
        download_roads(
            BOUNDS,
            allowed=lambda: online,
            resolver=lambda *_: ["1.1.1.1"],
            opener=lambda *_args, **_kwargs: PauseDuringRead(json.dumps(payload).encode()),
        )


def test_sparse_legacy_history_can_follow_roads_but_failed_matches_keep_observed_gaps():
    graph = RoadGraph({"elements": [way([1, 2], [(-88.009, 40.002), (-88.001, 40.002)])]}, BOUNDS)
    records = tuple(
        record.model_copy(update={"recorded_at": records_start + timedelta(seconds=index * 120)})
        for records_start in [datetime(2026, 12, 14, tzinfo=UTC)]
        for index, record in enumerate(
            points([(-88.008, 40.002), (-88.006, 40.002), (-88.004, 40.002)])
        )
    )
    observed, _ = route_features(records, "UTC", smooth=True)
    assert all(f["geometry"]["type"] == "Point" for f in observed["features"])
    candidates, _ = route_features(records, "UTC", max_gap_seconds=180)
    assert match_features(candidates, graph)[1] == 3
    distant = tuple(record.model_copy(update={"latitude": 40.008}) for record in records)
    unmatched, count = match_features(route_features(distant, "UTC", max_gap_seconds=180)[0], graph)
    assert count == 0
    assert all(f["geometry"]["type"] == "Point" for f in unmatched["features"])
    with pytest.raises(ValueError):
        route_features(records, "UTC", smooth=True, max_gap_seconds=180)


class Response(io.BytesIO):
    status = 200

    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = headers or {}


def test_area_only_download_pause_gates_dns_transport_and_response_commit():
    online = False
    calls = []
    payload = {"elements": [way([1, 2], [(-88.009, 40.002), (-88.001, 40.002)])]}

    def resolve(*_):
        calls.append("dns")
        return ["1.1.1.1"]

    def open_response(request, **_):
        calls.append(request)
        return Response(json.dumps(payload).encode())

    options = dict(allowed=lambda: online, resolver=resolve, opener=open_response)
    with pytest.raises(RoadMatchError, match="stopped"):
        download_roads(BOUNDS, **options)
    assert not calls
    online = True
    assert download_roads(BOUNDS, **options).edges
    request = calls[1]
    assert request.full_url == "https://overpass-api.de/api/interpreter"
    query = parse_qs(request.data.decode())["data"][0]
    assert "(40.00,-88.01,40.01,-88.00)" in query
    assert "recorded_at" not in query and "40.00444" not in query

    def pause_after_dns(*_):
        nonlocal online
        online = False
        return ["1.1.1.1"]

    with pytest.raises(RoadMatchError, match="stopped"):
        download_roads(BOUNDS, **(options | {"resolver": pause_after_dns}))
    assert len(calls) == 2


@pytest.mark.parametrize(
    "body,headers",
    [
        (b"", {"Content-Length": str(MAX_ROAD_BYTES + 1)}),
        (b"x" * (MAX_ROAD_BYTES + 1), {}),
        (b"not json", {}),
        (b'{"elements":[],"remark":"partial"}', {}),
    ],
    ids=["oversize-header", "oversize-body", "invalid-json", "incomplete-data"],
)
def test_invalid_and_oversized_road_responses_fail_safely(body, headers):
    with pytest.raises(RoadMatchError):
        download_roads(
            BOUNDS,
            allowed=lambda: True,
            resolver=lambda *_: ["1.1.1.1"],
            opener=lambda *_args, **_kwargs: Response(body, headers),
        )


def test_private_dns_and_bad_geometry_are_rejected_before_matching():
    calls = []
    with pytest.raises(RoadMatchError):
        download_roads(
            BOUNDS,
            allowed=lambda: True,
            resolver=lambda *_: ["127.0.0.1"],
            opener=lambda *_args, **_kwargs: calls.append(1),
        )
    assert not calls
    invalid = way([1, 2], [(-88.009, 40.002), (-88.001, 40.002)])
    invalid["geometry"][0]["lat"] = float("nan")
    with pytest.raises(RoadMatchError):
        RoadGraph({"elements": [invalid]}, BOUNDS)
