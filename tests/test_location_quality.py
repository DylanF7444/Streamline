"""Synthetic dual-provider tracks reproduce street-level network/GPS alternation."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from personal_hub.location_history.contracts import LocationSample
from personal_hub.location_history.routes import (
    latest_location,
    review_route_features,
    route_features,
)


def track(providers, seconds=None):
    session = uuid4()
    return tuple(
        LocationSample(
            record_id=uuid4(),
            session_id=session,
            recorded_at=datetime(2026, 12, 24, 12, tzinfo=UTC)
            + timedelta(seconds=seconds[index] if seconds else index * 10),
            latitude=40.0 + (0.0004 if provider == "network" else 0),
            longitude=-88.0 + index * 0.00002,
            accuracy_m=12,
            timezone="UTC",
            provider=provider,
        )
        for index, provider in enumerate(providers)
    )


def coordinates(features):
    return [
        coordinate
        for feature in features["features"]
        for coordinate in (
            feature["geometry"]["coordinates"]
            if feature["geometry"]["type"] == "LineString"
            else [feature["geometry"]["coordinates"]]
        )
    ]


@pytest.mark.parametrize(
    "options", [{"smooth": True}, {"prefer_gps": True, "max_gap_seconds": 180}]
)
def test_dual_provider_spokes_are_removed_without_editing_satellite_or_saved_fixes(options):
    records = track(["gps", "network"] * 12 + ["gps"])
    saved = tuple(record.model_dump() for record in records)
    raw, inflated_distance = route_features(records, "UTC")
    selected, distance = route_features(records, "UTC", **options)
    assert coordinates(selected) == [
        [r.longitude, r.latitude] for r in records if r.provider == "gps"
    ]
    assert len(coordinates(raw)) == len(records)
    assert inflated_distance > 900
    assert distance == 0  # Stationary movement remains within GPS uncertainty.
    assert tuple(record.model_dump() for record in records) == saved


def test_network_only_fallback_and_fused_tracks_are_not_discarded():
    for provider in ("network", "fused"):
        records = track([provider] * 4)
        selected, _ = route_features(records, "UTC", smooth=True)
        assert len(coordinates(selected)) == len(records)


def test_selection_cannot_bridge_gps_gap_or_cross_pause_day_or_coarse_barrier():
    records = track(["gps", "network", "network", "gps"], [0, 30, 60, 90])
    selected, distance = route_features(records, "UTC", smooth=True)
    assert [f["geometry"]["type"] for f in selected["features"]] == ["Point", "Point"]
    assert distance == 0
    for changes in (
        {"session_id": uuid4()},
        {"accuracy_m": 100},
        {"recorded_at": records[0].recorded_at + timedelta(days=1)},
    ):
        pair = (records[0], records[1].model_copy(update=changes))
        selected, _ = route_features(pair, "UTC", smooth=True)
        assert len(coordinates(selected)) == 2


def test_network_fallback_after_two_minutes_and_recovery_before_first_gps():
    records = track(["gps", "network", "network", "network"], [0, 60, 120, 180])
    selected, _ = route_features(records, "UTC", smooth=True)
    assert coordinates(selected) == [[r.longitude, r.latitude] for r in (records[0], *records[2:])]
    recovery = track(["network", "gps", "network"], [0, 10, 20])
    selected, _ = route_features(recovery, "UTC", smooth=True)
    assert coordinates(selected) == [[recovery[1].longitude, recovery[1].latitude]]
    # Replay sees only its revealed prefix, so an unseen GPS fix cannot affect it.
    prefix, _ = route_features(recovery[:1], "UTC", smooth=True)
    assert coordinates(prefix) == [[recovery[0].longitude, recovery[0].latitude]]


def test_coarse_fix_barrier_is_retained_when_network_estimate_is_removed():
    records = list(track(["gps", "network", "network", "gps"], [0, 10, 20, 30]))
    records[2] = records[2].model_copy(update={"accuracy_m": 100})
    selected, _ = route_features(records, "UTC", smooth=True)
    assert [f["geometry"]["type"] for f in selected["features"]] == ["Point"] * 3
    assert coordinates(selected) == [[r.longitude, r.latitude] for r in (records[0], *records[2:])]


def test_gps_only_ignores_network_even_when_jump_previously_split_the_segment():
    records = list(track(["gps", "network", "gps"], [0, 5, 10]))
    records[1] = records[1].model_copy(update={"latitude": 41.0})
    selected, _ = route_features(records, "UTC", smooth=True, gps_only=True)
    assert coordinates(selected) == [[r.longitude, r.latitude] for r in (records[0], records[2])]
    assert selected["features"][0]["geometry"]["type"] == "LineString"
    assert not route_features(records[1:2], "UTC", gps_only=True)[0]["features"]


def test_gps_only_keeps_time_session_and_poor_gps_barriers():
    records = track(["gps", "gps", "gps"], [0, 5, 10])
    for update in ({"accuracy_m": 100}, {"mocked": True}):
        selected, _ = route_features(
            (records[0], records[1].model_copy(update=update), records[2]), "UTC", gps_only=True
        )
        assert [f["geometry"]["type"] for f in selected["features"]] == ["Point", "Point"]
    long_gap = track(["gps", "network", "gps"], [0, 30, 90])
    selected, _ = route_features(long_gap, "UTC", gps_only=True)
    assert [f["geometry"]["type"] for f in selected["features"]] == ["Point", "Point"]


def test_weak_gps_history_remains_visible_without_inventing_a_precise_route():
    records = tuple(r.model_copy(update={"accuracy_m": 250}) for r in track(["gps"] * 4))
    features, distance = review_route_features(records, "UTC")
    assert len(features["features"]) == 4 and distance == 0
    assert all(
        f["geometry"]["type"] == "Point"
        and f["properties"]["approximate"]
        and f["properties"]["accuracy_m"] == 250
        for f in features["features"]
    )
    assert latest_location(records) == records[-1]


def test_network_fallback_is_isolated_and_recovery_does_not_draw_provider_spokes():
    records = track(["gps", "network", "network", "gps"], [0, 10, 40, 50])
    features, distance = review_route_features(records, "UTC")
    approximate = [f for f in features["features"] if f["properties"].get("approximate")]
    assert len(approximate) == 1
    assert approximate[0]["geometry"] == {
        "type": "Point",
        "coordinates": [records[2].longitude, records[2].latitude],
    }
    assert distance == 0  # Network offsets cannot inflate distance.
    assert latest_location(records[:3]) == records[2]
    assert latest_location(records) == records[3]


def test_marker_expires_precise_preference_and_never_looks_at_future_observations():
    records = track(["gps", "network", "gps"], [0, 20, 100])
    start = records[0].recorded_at
    assert latest_location(records, at=start + timedelta(seconds=25)) == records[0]
    assert latest_location(records, at=start + timedelta(seconds=31)) == records[1]
    assert latest_location(records, at=start + timedelta(seconds=101)) == records[2]
    assert latest_location([r.model_copy(update={"mocked": True}) for r in records]) is None


def test_position_between_fixes_stays_on_the_recorded_line():
    from personal_hub.location_history.routes import route_tracks, track_between

    # Two joined stretches with a gap that must stay empty.
    records = track(["gps"] * 6, [0, 20, 40, 400, 420, 440])
    begin = records[0].recorded_at
    tracks = route_tracks(records, "UTC")
    assert [len(times) for times, _ in tracks] == [3, 3]
    times, line = tracks[0]
    path = track_between(tracks, begin, begin + timedelta(seconds=30))
    assert path[:2] == [line[0], line[1]]
    assert path[-1] == pytest.approx([(line[1][0] + line[2][0]) / 2, (line[1][1] + line[2][1]) / 2])
    assert track_between(tracks, begin, times[-1])[-1] == pytest.approx(line[-1])
    assert track_between(tracks, begin, begin + timedelta(seconds=200)) == []
    assert track_between(tracks, begin, begin - timedelta(seconds=1)) == []
    assert track_between((), begin, begin) == []
