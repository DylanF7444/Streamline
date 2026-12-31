"""Offline replay precision, complete aggregates, source boundaries and lifecycle."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.config import HubSettings
from personal_hub.controller import HubController
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.logging.replay import BucketStatProvider, StatDefinition
from personal_hub.metrics.contracts import Measurement, MeasurementBatch, MetricSource, StepBucket
from personal_hub.metrics.files import (
    decrypt_snapshot,
    encrypt_snapshot,
    export_snapshots,
    parse_file,
)
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch, PhoneUsageInterval
from personal_hub.playback.contracts import PlaybackInterval
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.screen_time.repository import bounds


@pytest.fixture
def hub(tmp_path):
    controller = HubController(
        settings=HubSettings(data_dir=tmp_path / "hub", default_timezone="America/Chicago")
    )
    yield controller
    controller.close()


def step_report(
    day=date(2026, 11, 1), *, buckets=(), value=100, revision=1, timezone="America/Chicago"
):
    lower, upper = bounds(day, day, timezone)
    return Measurement(
        record_id=f"steps:{timezone}:{day}",
        metric_id="steps",
        revision=revision,
        value=value,
        unit="count",
        start=lower,
        end=upper,
        timezone=timezone,
        reporting_date=day,
        step_buckets=buckets,
    )


def enroll(hub, source="phone"):
    hub.metrics_repository.enroll(
        MetricSource(source_id=source, name=source, metric_ids=("steps",))
    )


def ingest(hub, report, source="phone"):
    return hub.metrics_repository.ingest(
        MeasurementBatch(format="personal-hub-metrics-v2", source_id=source, records=(report,))
    )


def test_sensor_fixture_replays_observed_counts_without_interpolating_batches(hub):
    fixture = json.loads(
        (Path(__file__).parents[1] / "contracts/sensor-steps.fixture.json").read_text()
    )
    report = Measurement.model_validate(fixture["report"])
    enroll(hub)
    ingest(hub, report)
    ingest(hub, report)
    projection = hub.day_replay(report.reporting_date)
    steps = next(p for p in projection.providers if p.definition.aggregation == "elapsed_buckets")
    start = report.step_buckets[0].start
    assert [
        steps.through(start + timedelta(seconds=s)) for s in (0, 10, 39, 40, 69, 70, 489, 490)
    ] == [0, 0, 0, 12, 12, 20, 20, 50]
    assert steps.definition.coverage == "Incomplete"  # 40 legacy steps have no timing.
    assert next(v.value for v in projection.day_values if v.source_id == "steps") == 90
    assert len(steps.items(100)) == 3
    assert steps.items(100)[-1].end - steps.items(100)[-1].start == timedelta(minutes=7)
    assert (
        hub.metrics_repository.summary("steps", report.reporting_date, report.reporting_date).value
        == 90
    )


@pytest.mark.parametrize("day,hours", [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)])
def test_dst_midnight_clipping_cursor_and_overlap(hub, day, hours):
    lower, upper = bounds(day, day, hub.settings.default_timezone)
    intervals = [
        (lower - timedelta(minutes=1), lower + timedelta(minutes=1)),
        (lower + timedelta(hours=1), lower + timedelta(hours=3)),
        (upper - timedelta(minutes=1), upper + timedelta(minutes=1)),
    ]
    for start, end in intervals:
        hub.screen_time_repository.save(ScreenTimeSession(app="browser.exe", start=start, end=end))
        hub.browser_time_repository.save(
            BrowserTimeSession(browser="chrome", domain="example.com", start=start, end=end)
        )
    projection = hub.day_replay(day, limit=1)
    assert projection.upper - projection.lower == timedelta(hours=hours)
    assert len(projection.items) == 1 and projection.total_items == 6
    assert projection.items[0].start == lower
    for cursor, expected in [
        (lower, 0),
        (lower + timedelta(minutes=2), 60),
        (lower + timedelta(hours=2), 3660),
        (upper, 7320),
    ]:
        values = {d.source_id: v for d, v in projection.stats_through(cursor)}
        assert values["app_usage"] == values["site_usage"] == expected
    with pytest.raises(ValueError):
        projection.stats_through(datetime(2026, 11, 1))
    # Detail pagination does not truncate complete aggregates.
    assert hub.day_replay(day, limit=10).stats_through(upper) == projection.stats_through(upper)


def test_usage_ownership_join_has_bounded_work_and_complete_cursor_totals(hub):
    import json

    from sqlalchemy import event

    from personal_hub.logging.replay import UsageStatProvider
    from personal_hub.storage.database import HubHistorySyncRow, HubScreenTimeRow
    from personal_hub.sync.history import identity

    day = date(2026, 11, 1)
    lower, upper = bounds(day, day, hub.settings.default_timezone)
    origin = hub.sync_service.device_id()
    with hub.database.session() as session:
        for index in range(1500):
            record = ScreenTimeSession(
                app="editor.exe",
                start=lower + timedelta(seconds=index * 10),
                end=lower + timedelta(seconds=index * 10 + 5),
            )
            identifier = str(record.session_id)
            session.add(
                HubScreenTimeRow(
                    session_id=identifier,
                    app=record.app,
                    start=record.start.replace(tzinfo=None),
                    end=record.end.replace(tzinfo=None),
                    payload_json=record.model_dump_json(),
                )
            )
            session.add(
                HubHistorySyncRow(
                    collection="app_usage",
                    record_id=identity("app_usage", (identifier,)),
                    origin=origin,
                    digest="0" * 64,
                    key_json=json.dumps([identifier]),
                    updated_at=lower.replace(tzinfo=None),
                )
            )

    # Count SQLite VM work, not wall time. A nested ownership scan takes tens
    # of millions of instructions here; an indexed lookup is comfortably below
    # this budget across SQLite builds. Abort a regressed query deterministically.
    steps = 0

    def progress():
        nonlocal steps
        steps += 1000
        return int(steps > 2_000_000)

    def start_count(connection, *_):
        connection.connection.driver_connection.set_progress_handler(progress, 1000)

    def stop_count(connection, *_):
        connection.connection.driver_connection.set_progress_handler(None, 0)

    event.listen(hub.database.engine, "before_cursor_execute", start_count)
    event.listen(hub.database.engine, "after_cursor_execute", stop_count)
    try:
        provider = UsageStatProvider(
            hub, day, hub.settings.default_timezone, sites=False, device_id=origin
        )
        assert provider.count() == 1500
        assert provider.through(lower) == 0
        assert provider.through(upper) == 7500
        assert len(provider.items(3)) == 3
        # Metrics daily cards must use the same indexed ownership lookup, with
        # complete aggregates rather than a separate quadratic JSON join.
        from personal_hub.metrics.combined import SCREEN_TIME, CombinedMetric, CombinedMetrics

        combined = CombinedMetrics(hub).summary(
            CombinedMetric(name="Usage", metric_id=SCREEN_TIME), day, day
        )
        assert combined.value == 7500 and combined.contributions[0].count == 1500
        assert steps < 2_000_000
    finally:
        event.remove(hub.database.engine, "before_cursor_execute", start_count)
        event.remove(hub.database.engine, "after_cursor_execute", stop_count)


def test_replay_usage_ownership_keeps_legacy_local_and_shared_sources_separate(hub):
    from personal_hub.storage.database import HubHistorySyncRow
    from personal_hub.sync.history import identity

    day = date(2026, 11, 1)
    lower, _ = bounds(day, day, hub.settings.default_timezone)
    origin = hub.sync_service.device_id()
    records = [
        ScreenTimeSession(
            app="editor.exe",
            start=lower + timedelta(seconds=index * 10),
            end=lower + timedelta(seconds=index * 10 + 5),
        )
        for index in range(3)
    ]
    for record in records:
        hub.screen_time_repository.save(record)
    site = BrowserTimeSession(
        session_id=records[0].session_id,
        browser="chrome",
        domain="example.com",
        start=lower,
        end=lower + timedelta(seconds=2),
    )
    hub.browser_time_repository.save(site)
    with hub.database.session() as session:
        for collection, record in (("app_usage", records[1]), ("site_usage", site)):
            session.get(
                HubHistorySyncRow, (collection, identity(collection, (str(record.session_id),)))
            ).origin = "other-device"
        legacy = session.get(
            HubHistorySyncRow,
            ("app_usage", identity("app_usage", (str(records[2].session_id),))),
        )
        session.delete(legacy)
    projection = hub.day_replay(day, visible_sources=("app_usage", "site_usage"), limit=1)
    totals = {
        (definition.source_id, definition.device_id): value
        for definition, value in projection.stats_through(projection.upper)
    }
    assert totals == {
        ("app_usage", origin): 10,
        ("app_usage", "other-device"): 5,
        ("site_usage", origin): None,
        ("site_usage", "other-device"): 2,
    }
    assert projection.total_items == 4 and len(projection.items) == 1


def test_step_buckets_are_revisioned_day_records_and_never_double_counted(hub):
    enroll(hub)
    report = step_report()
    start = report.start
    buckets = (
        StepBucket(start=start, end=start + timedelta(minutes=15), count=20),
        StepBucket(start=start + timedelta(minutes=45), end=start + timedelta(hours=1), count=30),
    )
    report = report.model_copy(update={"step_buckets": buckets})
    assert ingest(hub, report)["accepted"] == 1
    projection = hub.day_replay(date(2026, 11, 1))
    steps = next(p for p in projection.providers if p.definition.aggregation == "elapsed_buckets")
    assert steps.definition.coverage == "Incomplete"
    assert [steps.through(start + timedelta(minutes=m)) for m in (0, 14, 15, 44, 59, 60)] == [
        0,
        0,
        20,
        20,
        20,
        50,
    ]
    assert projection.day_values[0].value == 100
    assert (
        hub.metrics_repository.summary("steps", report.reporting_date, report.reporting_date).value
        == 100
    )
    assert ingest(hub, report)["unchanged"] == 1
    updated = report.model_copy(
        update={
            "revision": 2,
            "value": 110,
            "step_buckets": (buckets[0].model_copy(update={"count": 25}), buckets[1]),
        }
    )
    assert ingest(hub, updated)["accepted"] == 1
    assert ingest(hub, report)["unchanged"] == 1
    with pytest.raises(ValueError, match="conflicting"):
        ingest(hub, updated.model_copy(update={"value": 111}))
    hub.metrics_repository.delete_history(source_id="phone", apply=True)
    assert ingest(hub, updated.model_copy(update={"revision": 3}))["suppressed"] == 1
    assert not hub.day_replay(report.reporting_date).day_values


def test_daily_only_sources_do_not_invent_timing_or_change_reporting_date(hub):
    enroll(hub)
    report = step_report(timezone="Asia/Tokyo")
    ingest(hub, report)
    hub.phone_usage_repository.configure("phone", True)
    hub.phone_usage_repository.ingest(
        PhoneUsageBatch(
            source_id="phone",
            records=(
                PhoneUsage(
                    record_id=uuid4(),
                    day=report.reporting_date,
                    timezone=report.timezone,
                    app="com.example.app",
                    duration_millis=60000,
                    revision=1,
                ),
            ),
        )
    )
    projection = hub.day_replay(report.reporting_date)
    assert len(projection.day_values) == 2
    assert {v.timezone for v in projection.day_values} == {"Asia/Tokyo"}
    assert hub.phone_usage_repository.daily_totals(report.reporting_date) == (
        ("phone", "Asia/Tokyo", 60000, 1),
    )
    assert not [i for i in projection.items if i.kind in {"steps", "phone_usage"}]
    assert all(
        p.through(projection.upper) is None
        for p in projection.providers
        if p.definition.source_id == "steps"
    )
    assert not hub.day_replay(report.reporting_date - timedelta(days=1)).day_values


def test_activity_duration_is_a_fact_not_an_inferred_interval(hub):
    lower, _ = bounds(date(2026, 11, 1), date(2026, 11, 1), "America/Chicago")
    entry = hub.log_progress(description="Timed work", occurred_at=lower, duration_minutes=30)
    projection = hub.day_replay(date(2026, 11, 1))
    item = next(i for i in projection.items if i.kind == "activity")
    assert item.start == lower and item.end is None
    assert item.record_id == str(entry.entry_id)
    assert "30 minutes" in item.detail and "no interval bounds" in item.detail
    hub.delete_activity(str(entry.entry_id))
    assert not hub.day_replay(date(2026, 11, 1), visible_sources=("activity",)).items


def test_routes_reveal_only_reached_samples_and_preserve_sources_sessions_gaps(hub):
    enroll(hub)
    start = datetime(2026, 11, 1, 6, tzinfo=UTC)
    hub.location_repository.clock = lambda: start + timedelta(hours=2)
    hub.location_repository.configure("phone", enabled=True)
    session = uuid4()
    records = tuple(
        LocationSample(
            record_id=uuid4(),
            session_id=session if index < 3 else uuid4(),
            recorded_at=start + timedelta(minutes=minute),
            latitude=41 + index * 0.001,
            longitude=-87,
            accuracy_m=10,
            timezone="America/Chicago",
        )
        for index, minute in enumerate((0, 1, 40, 45))
    )
    hub.location_repository.ingest(LocationBatch(source_id="phone", records=records))
    projection = hub.day_replay(date(2026, 11, 1))
    assert projection.routes_through(start - timedelta(seconds=1)) == (
        {"type": "FeatureCollection", "features": []},
        None,
    )
    features, latest = projection.routes_through(start + timedelta(minutes=5))
    assert len(features["features"]) == 1
    assert features["features"][0]["geometry"]["type"] == "LineString"
    assert latest[1] == records[1]
    features, latest = projection.routes_through(projection.upper)
    assert len(features["features"]) == 3 and latest[1] == records[-1]
    hub.metrics_repository.delete_source("phone", apply=True)
    assert not hub.day_replay(date(2026, 11, 1)).routes


def test_replay_timezone_override_does_not_change_app_or_source_timezone(hub):
    enroll(hub)
    start = datetime(2026, 12, 26, 1, tzinfo=UTC)
    hub.location_repository.clock = lambda: start + timedelta(hours=1)
    hub.location_repository.configure("phone", enabled=True)
    record = LocationSample(
        record_id=uuid4(),
        session_id=uuid4(),
        recorded_at=start,
        latitude=25.04,
        longitude=121.53,
        accuracy_m=8,
        timezone="America/Chicago",
    )
    hub.location_repository.ingest(LocationBatch(source_id="phone", records=(record,)))
    view = hub.day_replay(date(2026, 12, 26), timezone="Asia/Taipei")
    assert view.lower == datetime(2026, 12, 25, 16, tzinfo=UTC)
    assert view.routes[0].records == (record,)
    assert not hub.day_replay(date(2026, 12, 26)).routes
    assert hub.settings.default_timezone == "America/Chicago"


def test_filters_coverage_permissions_and_extensible_stat_contract(hub):
    before = hub.settings_repository.get("sync.history.metrics", False)
    projection = hub.day_replay(date(2026, 11, 1), visible_sources=("steps",))
    assert any(c.state == "Not tracked" and c.label == "Sleep" for c in projection.coverage)
    assert any(c.state == "Not shared to this PC" for c in projection.coverage)
    assert hub.settings_repository.get("sync.history.metrics", False) == before
    definition = StatDefinition(
        "test.future",
        "Future metric",
        "count",
        "future",
        "Test provider",
        None,
        "Timestamped event",
        "elapsed_buckets",
        "Fake consent",
        "Recorded",
    )
    provider = BucketStatProvider(definition, (), ((projection.lower + timedelta(hours=1), 7),))
    result = hub.day_replay(
        projection.day, visible_sources=("future",), extra_providers=(provider,)
    )
    assert result.stats_through(result.lower) == ((definition, 0),)
    assert result.stats_through(result.upper) == ((definition, 7),)
    calls = []

    def factory(day, timezone):
        calls.append((day, timezone))
        return (provider,)

    hub.register_replay_stat_provider("future", "Future metric", factory)
    assert not calls
    assert hub.replay_stat_sources() == {"future": "Future metric"}
    registered = hub.day_replay(projection.day, visible_sources=("future",))
    assert registered.stats_through(registered.upper) == ((definition, 7),)
    assert calls == [(projection.day, "America/Chicago")]
    hub.day_replay(projection.day, visible_sources=())
    assert len(calls) == 1
    hub.metrics_locked = True
    with pytest.raises(ValueError, match="privacy"):
        hub.day_replay(projection.day)


def test_v2_import_encrypted_export_and_v1_compatibility(hub):
    enroll(hub)
    report = step_report()
    bucket = StepBucket(start=report.start, end=report.start + timedelta(minutes=15), count=100)
    report = report.model_copy(update={"step_buckets": (bucket,)})
    with pytest.raises(ValueError, match="v2"):
        MeasurementBatch(source_id="phone", records=(report,))
    batch = MeasurementBatch(format="personal-hub-metrics-v2", source_id="phone", records=(report,))
    assert parse_file(batch.model_dump_json().encode(), source_id="phone") == batch
    hub.metrics_repository.ingest(batch)
    (snapshot,) = export_snapshots(hub.metrics_repository, "phone")
    assert snapshot.format.endswith("v2")
    assert (
        decrypt_snapshot(encrypt_snapshot(snapshot, "test passphrase only"), "test passphrase only")
        == snapshot
    )
    # A source still providing just daily totals remains interoperable with v1.
    assert MeasurementBatch(source_id="phone", records=(step_report(),)).format.endswith("v1")
    assert (
        "step_buckets"
        not in MeasurementBatch(source_id="phone", records=(step_report(),)).model_dump(
            mode="json"
        )["records"][0]
    )


@pytest.mark.parametrize(
    "change",
    [
        {"start": "2026-11-01T05:00:00"},
        {"end": "2026-11-01T04:59:00Z"},
        {"count": -1},
        {"count": 1.5},
    ],
)
def test_invalid_bucket_values(change):
    with pytest.raises(ValueError):
        StepBucket.model_validate(
            {"start": "2026-11-01T05:00:00Z", "end": "2026-11-01T05:15:00Z", "count": 5} | change
        )


def test_invalid_bucket_collections():
    report = step_report()
    bucket = StepBucket(start=report.start, end=report.start + timedelta(minutes=15), count=100)
    for buckets in (
        (bucket, bucket),
        (bucket.model_copy(update={"count": 101}),),
        (bucket.model_copy(update={"start": report.start - timedelta(minutes=1)}),),
        (bucket.model_copy(update={"end": report.end + timedelta(minutes=1)}),),
    ):
        with pytest.raises(ValueError):
            Measurement.model_validate(report.model_dump() | {"step_buckets": buckets})


def test_scheduled_layer_clips_real_calendar_intervals_and_is_optional(hub):
    start = datetime(2026, 11, 1, 4, 30, tzinfo=UTC)
    hub.create_calendar_item(
        title="Planning", starts_at=start, ends_at=start + timedelta(hours=2), timezone="UTC"
    )
    projection = hub.day_replay(date(2026, 11, 1), visible_sources=("calendar",))
    (event,) = projection.items
    assert event.start == projection.lower and event.end == start + timedelta(hours=2)
    assert event.precision == "Scheduled"
    assert not hub.day_replay(projection.day, visible_sources=()).items


def test_full_day_lanes_and_cursor_details_are_independent_of_detail_page(hub):
    day = date(2026, 11, 1)
    lower, upper = bounds(day, day, "America/Chicago")
    local = hub.sync_service.device_id()
    for index in range(220):
        start = lower + timedelta(minutes=index * 2)
        hub.screen_time_repository.save(
            ScreenTimeSession(
                app=f"editor-{index}.exe", start=start, end=start + timedelta(minutes=1)
            )
        )
    late = lower + timedelta(minutes=438)
    hub.browser_time_repository.save(
        BrowserTimeSession(
            browser="chrome", domain="example.com", start=late, end=late + timedelta(minutes=1)
        )
    )
    hub.playback_repository.save(
        PlaybackInterval(
            device_id=local,
            platform="windows",
            app="player.exe",
            title="Synthetic interview",
            artist="Test speaker",
            start=late,
            end=late + timedelta(minutes=1),
            media_kind="video",
        )
    )
    projection = hub.day_replay(day, limit=1)
    assert len(projection.items) == 1 and len(projection.timed_items) == 222
    assert not projection.timeline_partial
    active = projection.active_at(late + timedelta(seconds=30))
    assert {r.label for r in active} == {
        "editor-219.exe",
        "example.com",
        "Synthetic interview · Test speaker",
    }
    assert {r.device_id for r in active} == {local}
    assert not projection.active_at(late + timedelta(minutes=1))
    usage = dict(projection.usage_through(late + timedelta(seconds=30)))
    assert usage[("app_usage", local, "editor-219.exe")] == 30
    assert usage[("site_usage", local, "example.com")] == 30
    frozen = projection.export_snapshot()
    assert frozen.stats_through(upper) == projection.stats_through(upper)
    # Export snapshots do not change while native history is later deleted.
    hub.screen_time_repository.delete_range(day, day, "America/Chicago")
    assert frozen.stats_through(upper) != projection.stats_through(upper)
    assert not hub.day_replay(day, visible_sources=()).timed_items


def test_phone_replay_exact_intervals_keep_daily_remainder_and_source_date(hub):
    enroll(hub)
    hub.phone_usage_repository.configure("phone", True)
    start = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    value = PhoneUsage(
        record_id=uuid4(),
        day=date(2026, 11, 1),
        timezone="America/New_York",
        app="org.reader",
        duration_millis=7_200_000,
        revision=1,
        intervals=(PhoneUsageInterval(start=start, end=start + timedelta(hours=1)),),
    )
    legacy = value.model_copy(update={"record_id": uuid4(), "app": "org.legacy", "intervals": ()})
    hub.phone_usage_repository.ingest(PhoneUsageBatch(source_id="phone", records=(value, legacy)))
    # UTC clipping follows the selected display day even when the source date differs.
    view = hub.day_replay(
        date(2026, 10, 31), timezone="America/Denver", visible_sources=("phone_usage",)
    )
    (item,) = view.timed_items
    assert item.start == start and item.end == view.upper
    assert item.device_id == "phone" and item.label == "org.reader"
    assert not view.day_values
    assert view.stats_through(view.upper)[0][1] == 1800
    assert view.active_at(view.upper - timedelta(seconds=1)) == (item,)
    full = hub.day_replay(value.day, timezone="America/New_York", visible_sources=("phone_usage",))
    assert len(full.day_values) == 2 and len(full.timed_items) == 1
    assert full.stats_through(full.upper)[0][1] == 3600
    assert full.usage_through(full.upper)[0][1] == 3600
    assert full.device_label("phone") == "phone"
    hub.phone_usage_repository.delete(value.day, value.day, source_id="phone", apply=True)
    assert not hub.day_replay(value.day, visible_sources=("phone_usage",)).timed_items


def test_timeline_cap_is_fair_and_refuses_incomplete_export(hub):
    from personal_hub.logging.replay import ReplayItem

    day = date(2026, 11, 1)
    lower, _ = bounds(day, day, "America/Chicago")
    definition = StatDefinition(
        "many",
        "Steps",
        "count",
        "many",
        "Test source",
        "phone",
        "buckets",
        "elapsed_buckets",
        "Test consent",
        "Recorded",
    )
    records = tuple(
        ReplayItem(
            str(i),
            "steps",
            "many",
            "Test source",
            "phone",
            "1 step",
            lower,
            lower + timedelta(seconds=i + 1),
            "Source bucket",
            "Metrics",
            str(i),
        )
        for i in range(10_001)
    )
    provider = BucketStatProvider(definition, records, tuple((r.end, 1) for r in records))
    view = hub.day_replay(day, visible_sources=("many",), extra_providers=(provider,))
    assert len(view.timed_items) == 10_000 and view.timeline_partial
    assert view.stats_through(view.upper)[0][1] == 10_001
    with pytest.raises(ValueError, match="truncated"):
        view.export_snapshot()


def test_replay_lanes_and_totals_preserve_peer_identity_aliases_and_deletion(hub):
    from personal_hub.devices import rename_device
    from personal_hub.storage.database import HubHistorySyncRow
    from personal_hub.sync.history import identity

    peer = "a" * 32
    day = date(2026, 11, 1)
    lower, upper = bounds(day, day, "America/Chicago")
    records = tuple(
        ScreenTimeSession(app="editor.exe", start=lower, end=lower + timedelta(hours=1))
        for _ in range(3)
    )
    for record in records:
        hub.screen_time_repository.save(record)
    with hub.database.session() as session:
        for record in records[1:]:
            meta = session.get(
                HubHistorySyncRow, ("app_usage", identity("app_usage", [str(record.session_id)]))
            )
            meta.origin = peer
        meta.deleted = True
    rename_device(hub.settings_repository, peer, "Laptop")
    view = hub.day_replay(day, visible_sources=("app_usage",))
    assert len(view.timed_items) == 2
    assert {r.device_id for r in view.active_at(lower)} == {peer, hub.sync_service.device_id()}
    assert view.device_label(peer) == "Laptop"
    assert {d.device_id: v for d, v in view.stats_through(upper)} == {
        peer: 3600,
        hub.sync_service.device_id(): 3600,
    }
    rename_device(hub.settings_repository, hub.sync_service.device_id(), "Laptop")
    aliases = hub.day_replay(day, visible_sources=("app_usage",))
    assert len({name for _, name in aliases.device_names}) == 2
    assert all("Laptop · ID " in name for _, name in aliases.device_names)
