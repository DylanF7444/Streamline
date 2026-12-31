"""Offline replay export, with real decoding and explicit time/privacy boundaries."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from personal_hub.location_history.contracts import LocationSample
from personal_hub.location_history.replay_gif import ExportCancelled, export_day_gif, frame_cursors
from personal_hub.logging.replay import (
    BucketStatProvider,
    DayReplay,
    DayValue,
    IntervalStatProvider,
    ReplayItem,
    ReplayRoute,
    StatDefinition,
)
from personal_hub.screen_time.repository import bounds


def projection():
    lower, upper = bounds(date(2026, 12, 26), date(2026, 12, 26), "Asia/Taipei")
    session = uuid4()
    records = tuple(
        LocationSample(
            record_id=uuid4(),
            session_id=session,
            recorded_at=datetime(2026, 12, 26, 1, tzinfo=UTC) + timedelta(seconds=seconds),
            latitude=25.04 + index * 0.0001,
            longitude=121.53,
            accuracy_m=8,
            timezone="America/Chicago",
            provider=provider,
        )
        for index, (seconds, provider) in enumerate(
            ((0, "gps"), (5, "network"), (10, "gps"), (600, "gps"))
        )
    )
    return DayReplay(
        date(2026, 12, 26),
        "Asia/Taipei",
        lower,
        upper,
        (),
        4,
        (),
        (),
        (),
        (ReplayRoute("phone", "Phone", records, 4),),
    )


def test_gif_is_animated_decodable_and_preserves_day_timezone_and_observed_gaps(tmp_path):
    image_module = pytest.importorskip("PIL.Image")
    view = projection()
    path = export_day_gif(view, tmp_path / "day.gif", frame_count=8)
    with image_module.open(path) as gif:
        assert gif.format == "GIF" and gif.is_animated and gif.n_frames == 8
        assert gif.size == (800, 520) and gif.info["loop"] == 0
        first = gif.convert("RGB").tobytes()
        gif.seek(7)
        assert gif.convert("RGB").tobytes() != first
    features, latest = view.routes_through(view.routes[0].records[1].recorded_at)
    assert latest[1].provider == "gps"  # The marker cannot use a network estimate.
    assert latest[1] == view.routes[0].records[0]
    features, _ = view.routes_through(view.upper)
    assert [f["geometry"]["type"] for f in features["features"]] == ["LineString", "Point"]


def test_cancelled_export_preserves_existing_file_and_removes_partial_output(tmp_path):
    pytest.importorskip("PIL.Image")
    path = tmp_path / "day.gif"
    path.write_bytes(b"existing export")
    calls = 0

    def allowed():
        nonlocal calls
        calls += 1
        return calls <= 4  # Cancel after rendering, before atomic publication.

    with pytest.raises(ExportCancelled):
        export_day_gif(projection(), path, frame_count=4, allowed=allowed)
    assert path.read_bytes() == b"existing export"
    assert list(tmp_path.iterdir()) == [path]


def test_export_rejects_truncation_and_wrong_day(tmp_path):
    pytest.importorskip("PIL.Image")
    view = projection()
    with pytest.raises(ValueError, match="truncated"):
        export_day_gif(
            replace(view, routes=(replace(view.routes[0], total=100),)), tmp_path / "day.gif"
        )
    with pytest.raises(ValueError, match="selected local day"):
        export_day_gif(replace(view, upper=view.lower), tmp_path / "day.gif")


@pytest.mark.parametrize("provider,accuracy", [("gps", 250), ("network", 1000)])
def test_approximate_only_day_exports_without_waiting_for_precise_gps(tmp_path, provider, accuracy):
    image_module = pytest.importorskip("PIL.Image")
    view = projection()
    route = view.routes[0]
    records = tuple(
        r.model_copy(update={"provider": provider, "accuracy_m": accuracy}) for r in route.records
    )
    view = replace(view, routes=(replace(route, records=records),))
    path = export_day_gif(view, tmp_path / "approximate.gif", frame_count=8)
    with image_module.open(path) as gif:
        assert gif.is_animated and gif.n_frames == 8
    features, latest = view.routes_through(view.upper)
    assert latest is not None and latest[1].accuracy_m == accuracy
    assert all(
        f["geometry"]["type"] == "Point" and f["properties"]["approximate"]
        for f in features["features"]
    )


def test_stats_only_export_has_full_day_lanes_steps_devices_and_media(tmp_path, monkeypatch):
    image_module = pytest.importorskip("PIL.Image")
    draw_module = pytest.importorskip("PIL.ImageDraw")
    view = replace(projection(), routes=())
    start = view.lower + timedelta(hours=8)
    records = tuple(
        ReplayItem(
            str(i),
            kind,
            kind,
            "Test history",
            device,
            label,
            start,
            start + timedelta(minutes=1),
            "Observed interval",
            "Screen time",
            str(i),
        )
        for i, (kind, device, label) in enumerate(
            (
                ("app_usage", "pc", "editor.exe"),
                ("site_usage", "pc", "example.com"),
                ("phone_usage", "phone", "org.reader"),
                ("playback", "phone", "Synthetic episode"),
            )
        )
    )
    step = ReplayItem(
        "steps",
        "steps",
        "steps",
        "Phone",
        "phone",
        "42 steps",
        start,
        start + timedelta(minutes=15),
        "Source bucket",
        "Metrics",
        "step-report",
    )

    def definition(kind, device, label, aggregation="interval_overlap", unit="seconds"):
        return StatDefinition(
            kind + device,
            label,
            unit,
            kind,
            "Test history",
            device,
            "Recorded test intervals",
            aggregation,
            "Test consent",
            "Recorded",
        )

    providers = tuple(
        IntervalStatProvider(definition(r.kind, r.device_id, r.kind), (r,)) for r in records
    )
    counter = BucketStatProvider(
        definition("steps", "phone", "Timestamped steps", "elapsed_buckets", "count"),
        (step,),
        ((step.end, 42),),
    )
    daily = DayValue(
        "steps",
        "Phone",
        "phone",
        "Steps daily total",
        100,
        "count",
        view.day,
        view.timezone,
        "Metrics",
    )
    view = replace(
        view,
        timeline_items=records + (step,),
        providers=providers + (counter,),
        day_values=(daily,),
        device_names=(("pc", "Work PC"), ("phone", "Test phone")),
    )
    cursors = frame_cursors(view, 8)
    assert cursors[0] == view.lower and cursors[-1] == view.upper
    assert start + timedelta(seconds=30) in cursors and step.end in cursors
    assert view.stats_through(step.end - timedelta(seconds=1))[-1][1] == 0
    assert view.stats_through(step.end)[-1][1] == 42
    texts = []
    original = draw_module.ImageDraw.text

    def capture(self, xy, text, *args, **kwargs):
        texts.append(text)
        return original(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(draw_module.ImageDraw, "text", capture)
    path = export_day_gif(view, tmp_path / "stats.gif", frame_count=8)
    with image_module.open(path) as gif:
        assert gif.size == (1280, 980) and gif.n_frames == 8
        gif.seek(7)
        gif.load()
    rendered = "\n".join(texts)
    for expected in (
        "editor.exe",
        "example.com",
        "org.reader",
        "Synthetic episode",
        "Work PC",
        "Test phone",
        "42 count",
        "100 count",
        "0h 1m 0s",
    ):
        assert expected in rendered
    assert "sources stay separate" in rendered and "audibility" in rendered
    target = tmp_path / "partial.gif"
    target.write_bytes(b"previous export")
    with pytest.raises(ValueError, match="truncated"):
        export_day_gif(replace(view, timeline_partial=True), target, frame_count=8)
    assert target.read_bytes() == b"previous export"
