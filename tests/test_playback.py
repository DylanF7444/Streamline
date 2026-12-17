"""Offline media-session observation, persistence, retention, sync and replay."""

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from threading import Event, Thread
from uuid import uuid4

import pytest
from pydantic import ValidationError

from personal_hub.config import HubSettings
from personal_hub.controller import HubController
from personal_hub.playback.collector import MediaSample, PlaybackRecorder, PlaybackRuntime
from personal_hub.playback.contracts import PlaybackInterval, PlaybackSettings
from personal_hub.screen_time.repository import bounds
from personal_hub.sync.contracts import SyncRecord, SyncSnapshot
from personal_hub.sync.history import identity


@pytest.fixture
def hub(tmp_path):
    controller = HubController(
        settings=HubSettings(data_dir=tmp_path / "hub", default_timezone="America/Chicago")
    )
    yield controller
    controller.close()


def interval(hub, **changes):
    start = datetime(2026, 11, 1, 6, tzinfo=UTC)
    return PlaybackInterval(
        device_id=hub.sync_service.device_id(),
        platform="windows",
        app="player.exe",
        title="A track",
        artist="An artist",
        start=start,
        end=start + timedelta(minutes=5),
        **changes,
    )


def test_opt_in_and_validation(hub):
    assert not PlaybackSettings().enabled
    record = interval(hub)
    assert hub.playback_repository.save(record)
    assert hub.playback_repository.save(record)
    assert len(hub.playback_repository.records()) == 1
    for changes in (
        {"title": "\n"},
        {"app": "C:\\private\\player.exe"},
        {"end": record.start},
        {"end": record.start + timedelta(minutes=11)},
        {"start": datetime(2026, 1, 1)},
        {"extra": "secret"},
    ):
        with pytest.raises(ValidationError):
            PlaybackInterval.model_validate(record.model_dump() | changes)
    with pytest.raises(ValueError):
        hub.playback_repository.save(record.model_copy(update={"artist": "Changed identity"}))


def test_adjacent_samples_pause_seek_gap_and_clock_discontinuity(hub):
    recorder = PlaybackRecorder(hub.playback_repository, hub.sync_service.device_id())
    stamp = datetime(2026, 11, 1, 6, tzinfo=UTC)
    sample = MediaSample("player.exe", "A track", "Artist", position=20)
    recorder.observe((sample,), stamp, 0)
    recorder.observe((sample,), stamp + timedelta(seconds=5), 5)
    recorder.observe((), stamp + timedelta(seconds=10), 10)
    recorder.observe((sample,), stamp + timedelta(seconds=15), 15)
    recorder.observe((sample,), stamp + timedelta(seconds=20), 20)
    # Rewind, a missed heartbeat, and clock jumps start new intervals without bridging.
    rewind = MediaSample("player.exe", "A track", "Artist", position=0)
    recorder.observe((rewind,), stamp + timedelta(seconds=25), 25)
    recorder.observe((rewind,), stamp + timedelta(seconds=60), 60)
    recorder.observe((rewind,), stamp + timedelta(seconds=65), 65)
    recorder.observe((rewind,), stamp + timedelta(seconds=100), 70)
    rows = hub.playback_repository.records()
    assert not rows


def test_minimum_play_includes_first_minute_and_updates_same_interval(hub):
    recorder = PlaybackRecorder(hub.playback_repository, hub.sync_service.device_id())
    stamp = datetime(2026, 11, 1, 6, tzinfo=UTC)
    sample = MediaSample("player.exe", "Track")
    for second in range(60):
        recorder.observe((sample,), stamp + timedelta(seconds=second), second)
    assert not hub.playback_repository.records()
    recorder.observe((sample,), stamp + timedelta(seconds=60), 60)
    first = hub.playback_repository.records()[0]
    assert first.start == stamp and first.end == stamp + timedelta(seconds=60)
    recorder.observe((sample,), stamp + timedelta(seconds=65), 65)
    updated = hub.playback_repository.records()[0]
    assert updated.session_id == first.session_id and updated.end == stamp + timedelta(seconds=65)


@pytest.mark.parametrize("boundary", ["skip", "pause", "rewind", "gap", "clock", "reset"])
def test_pending_play_cannot_qualify_across_discontinuities(hub, boundary):
    recorder = PlaybackRecorder(hub.playback_repository, hub.sync_service.device_id())
    stamp = datetime(2026, 11, 1, 6, tzinfo=UTC)
    sample = MediaSample("player.exe", "Track", position=100)
    for second in range(0, 60, 5):
        recorder.observe((sample,), stamp + timedelta(seconds=second), second)
    tick, wall = 60, 60
    if boundary == "skip":
        sample = MediaSample("player.exe", "Next track", position=100)
    elif boundary == "pause":
        recorder.observe((), stamp + timedelta(seconds=60), 60)
        tick = wall = 65
    elif boundary == "rewind":
        sample = MediaSample("player.exe", "Track", position=0)
    elif boundary == "gap":
        tick = wall = 80
    elif boundary == "clock":
        wall = 100
    else:
        recorder.reset()
    for second in range(0, 60, 5):
        recorder.observe((sample,), stamp + timedelta(seconds=wall + second), tick + second)
    assert not hub.playback_repository.records()
    recorder.observe((sample,), stamp + timedelta(seconds=wall + 60), tick + 60)
    assert len(hub.playback_repository.records()) == 1


def test_qualified_long_play_keeps_short_continuation_chunk(hub):
    recorder = PlaybackRecorder(hub.playback_repository, hub.sync_service.device_id())
    stamp = datetime(2026, 11, 1, 6, tzinfo=UTC)
    for second in range(0, 616, 5):
        recorder.observe(
            (MediaSample("player.exe", "Long video"),), stamp + timedelta(seconds=second), second
        )
    assert sorted(
        (row.end - row.start).total_seconds() for row in hub.playback_repository.records()
    ) == [10, 600]


async def test_no_access_before_opt_in_exclusions_and_privacy_reject_late_results(hub):
    class Observer:
        calls = 0

        async def sample(self):
            self.calls += 1
            return (MediaSample("excluded.exe", "Private title"),)

    observer = Observer()
    blocked = [False]
    runtime = PlaybackRuntime(
        hub.playback_repository,
        hub.settings_repository,
        hub.sync_service.device_id(),
        observer=observer,
        blocked=lambda: blocked[0],
    )
    await runtime.poll()
    assert observer.calls == 0
    runtime.settings = PlaybackSettings(enabled=True, excluded_apps=("excluded.exe",))
    await runtime.poll()
    assert not runtime.current and observer.calls == 1
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed():
        entered.set()
        await release.wait()
        return (MediaSample("player.exe", "Private title"),)

    observer.sample = delayed
    task = asyncio.create_task(runtime.poll())
    await entered.wait()
    blocked[0] = True
    release.set()
    await task
    assert not runtime.current and not hub.playback_repository.records()


def test_dst_complete_summaries_search_and_replay(hub):
    day = date(2026, 11, 1)
    lower, upper = bounds(day, day, "America/Chicago")
    assert upper - lower == timedelta(hours=25)
    record = interval(hub).model_copy(
        update={
            "start": lower - timedelta(minutes=1),
            "end": lower + timedelta(minutes=2),
            "title": "100%_Track",
        }
    )
    hub.playback_repository.save(record)
    summary = hub.playback_repository.summary(day, day, "America/Chicago", search="%_")
    assert summary[0][4] == 120
    replay = hub.day_replay(day, visible_sources=("playback",), limit=1)
    assert replay.total_items == 1 and replay.items[0].start == lower
    assert replay.stats_through(lower)[0][1] == 0
    assert replay.stats_through(lower + timedelta(minutes=1))[0][1] == 60
    assert replay.stats_through(upper)[0][1] == 120


def snapshot(hub, record, *, origin=None):
    return SyncSnapshot(
        profile_id=None,
        device_id="a" * 32,
        generated_at=datetime.now(UTC),
        records=(
            SyncRecord(
                collection="media_usage",
                record_id=identity("media_usage", [str(record.session_id)]),
                updated_at=datetime.now(UTC),
                payload={
                    "origin": origin or record.device_id,
                    "source_id": None,
                    "data": record.model_dump(mode="json"),
                    "restored_at": None,
                },
            ),
        ),
    )


def test_phone_sync_requires_separate_category_and_preserves_identity(hub):
    record = PlaybackInterval(
        session_id=uuid4(),
        device_id="b" * 32,
        platform="android",
        app="org.example.player",
        title="Phone track",
        start=datetime(2026, 11, 1, 6, tzinfo=UTC),
        end=datetime(2026, 11, 1, 6, 0, 5, tzinfo=UTC),
    )
    incoming = snapshot(hub, record)
    with pytest.raises(ValueError):
        hub.history_sync.validate(incoming)
    hub.history_sync.configure("playback", True)
    parsed = hub.history_sync.validate(incoming)
    hub.history_sync.apply(incoming, parsed)
    assert hub.playback_repository.records()[0] == record
    with pytest.raises(ValueError):
        hub.history_sync.validate(snapshot(hub, record, origin="c" * 32))
    with pytest.raises(ValueError):
        hub.history_sync.validate(snapshot(hub, record.model_copy(update={"title": "Changed"})))
    assert hub.settings_repository.get("playback.settings", {}) == {}


def test_delete_suppresses_remote_retry_and_active_collector(hub):
    record = interval(hub)
    hub.playback_repository.save(record)
    assert (
        hub.playback_repository.delete_range(
            date(2026, 11, 1), date(2026, 11, 1), "UTC", preview=True
        )
        == 1
    )
    hub.playback_repository.delete_range(date(2026, 11, 1), date(2026, 11, 1), "UTC")
    assert not hub.playback_repository.save(record)
    hub.history_sync.configure("playback", True)
    incoming = snapshot(hub, record)
    hub.history_sync.apply(incoming, hub.history_sync.validate(incoming))
    assert not hub.playback_repository.records()


def test_export_backup_retention_and_media_not_ordinary_usage(hub, tmp_path):
    record = interval(hub)
    hub.playback_repository.save(record)
    path = hub.export_local_data(tmp_path / "history.json")
    assert len(json.loads(path.read_text("utf-8"))["listening_history"]) == 1
    backup = hub.backup_database(tmp_path / "backup.db")
    assert backup.is_file()
    assert hub.screen_time_repository.summary(date(2026, 11, 1), date(2026, 11, 1), "UTC") == {}
    assert hub.playback_repository.cleanup(30, datetime(2027, 1, 1, tzinfo=UTC)) == 1


async def test_busy_storage_skips_without_holding_privacy_guard(hub):
    class Observer:
        async def sample(self):
            return (MediaSample("player.exe", "Track"),)

    runtime = PlaybackRuntime(
        hub.playback_repository,
        hub.settings_repository,
        hub.sync_service.device_id(),
        observer=Observer(),
    )
    runtime.settings = PlaybackSettings(enabled=True)
    entered, release = Event(), Event()

    def busy():
        with hub.database.operation_lock:
            entered.set()
            release.wait(10)

    thread = Thread(target=busy)
    thread.start()
    try:
        assert entered.wait(5)
        await asyncio.wait_for(runtime.poll(), timeout=1)
        runtime.clear_transient()
        assert not runtime.recorder.previous and not runtime.current
        assert "storage" in runtime.state
    finally:
        release.set()
        thread.join(5)


def test_restore_disables_recording_and_preserves_local_device(hub, tmp_path):
    original_device = hub.sync_service.device_id()
    hub.settings_repository.set(
        "playback.settings", PlaybackSettings(enabled=True).model_dump(mode="json")
    )
    record = interval(hub)
    hub.playback_repository.save(record)
    backup = hub.backup_database(tmp_path / "listening-backup.db")
    hub.playback_repository.cleanup(1, datetime(2027, 1, 1, tzinfo=UTC))
    hub.restore_database(backup)
    assert not hub.settings_repository.get("playback.settings")["enabled"]
    assert hub.playback_repository.records() == (record,)
    assert hub.sync_service.device_id() == original_device


def test_encrypted_folder_round_trip_device_separation_and_no_regression(hub, tmp_path):
    peer = HubController(settings=HubSettings(data_dir=tmp_path / "peer"))
    try:
        for controller in (hub, peer):
            controller.configure_sync(tmp_path / "shared")
            controller.history_sync.configure("playback", True)
        record = interval(hub)
        hub.playback_repository.save(record)
        peer_record = PlaybackInterval.model_validate(
            record.model_dump()
            | {"session_id": uuid4(), "device_id": peer.sync_service.device_id(), "title": "Peer"}
        )
        peer.playback_repository.save(peer_record)
        password = "offline media history test passphrase"
        hub.sync_now(password)
        peer.sync_now(password)
        hub.sync_now(password)
        assert set(hub.playback_repository.records()) == {record, peer_record}
        assert set(peer.playback_repository.records()) == {record, peer_record}
        assert not hub.settings_repository.get("playback.settings", {}).get("enabled", False)
        smaller = record.model_copy(update={"end": record.start + timedelta(seconds=30)})
        incoming = snapshot(peer, smaller)
        peer.history_sync.apply(incoming, peer.history_sync.validate(incoming))
        assert record in peer.playback_repository.records()
        peer.playback_repository.delete_range(
            record.start.date(), record.end.date(), "UTC", device=record.device_id
        )
        peer.sync_now(password)
        hub.sync_now(password)
        assert hub.playback_repository.records() == (peer_record,)
    finally:
        peer.close()
