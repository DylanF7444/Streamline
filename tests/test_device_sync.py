"""Offline multi-PC history, independent collection authority and background delivery."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from personal_hub.bootstrap import build_hub_container
from personal_hub.browser_time.bridge import _BrowserRecorder
from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.metrics.contracts import Measurement, MeasurementBatch, MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch
from personal_hub.places.contracts import Place, Visit
from personal_hub.screen_time.collector import Observation, ScreenTimeRecorder
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.storage.database import HubHistorySyncRow, HubPhoneUsageRow
from personal_hub.storage.secrets import DeterministicTestCipher, HubSecretVault
from personal_hub.sync.automation import SyncAutomation
from personal_hub.sync.crypto import decrypt_snapshot, encrypt_snapshot
from personal_hub.sync.history import identity
from personal_hub.sync.service import FileSyncEngine, SyncError, merge_snapshots

STAMP = datetime(2026, 11, 30, 12, tzinfo=UTC)
DAY = STAMP.date()
PASSWORD = "private shared history passphrase"


@pytest.fixture
def peers(tmp_path):
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "desktop")) as desktop,
        build_hub_container(HubSettings(data_dir=tmp_path / "laptop")) as laptop,
    ):
        for hub in (desktop.controller, laptop.controller):
            hub.configure_sync(tmp_path / "shared")
        yield desktop, laptop


def share(*hubs, categories=("usage", "metrics", "travel", "places")):
    for hub in hubs:
        for category in categories:
            hub.history_sync.configure(category, True)


def phone(hub):
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="My phone", metric_ids=("steps",))
    )
    usage = PhoneUsage(
        record_id=uuid4(),
        day=DAY,
        timezone="America/Chicago",
        app="org.example.reader",
        duration_millis=120_000,
        revision=1,
    )
    return PhoneUsageBatch(source_id="phone", records=(usage,))


def measurement(value=100, revision=1):
    return MeasurementBatch(
        source_id="phone",
        records=(
            Measurement(
                record_id=f"steps:UTC:{DAY}",
                metric_id="steps",
                revision=revision,
                value=value,
                unit="count",
                start=STAMP.replace(hour=0),
                end=STAMP.replace(hour=0) + timedelta(days=1),
                timezone="UTC",
                reporting_date=DAY,
            ),
        ),
    )


def exchange(a, b):
    a.sync_now(PASSWORD)
    b.sync_now(PASSWORD)
    a.sync_now(PASSWORD)


def test_equal_revision_phone_intervals_accept_equivalent_utc_formats():
    from personal_hub.sync.contracts import SyncRecord, SyncSnapshot

    usage = PhoneUsage(
        record_id=uuid4(),
        day=DAY,
        timezone="UTC",
        app="org.example.reader",
        duration_millis=60_000,
        revision=1,
        intervals=({"start": "2026-11-30T12:00:00Z", "end": "2026-11-30T12:01:00Z"},),
    )
    first = usage.model_dump(mode="json")
    second = json.loads(json.dumps(first).replace("Z", "+00:00"))
    key = identity("phone_usage", ("phone", str(usage.record_id)))
    records = (
        SyncRecord(
            collection="phone_usage",
            record_id=key,
            updated_at=STAMP,
            payload={"origin": "phone", "source_id": "phone", "data": data},
        )
        for data in (first, second)
    )
    left, right = (
        SyncSnapshot(profile_id="profile", device_id=device, generated_at=STAMP, records=(record,))
        for device, record in zip(("a" * 32, "b" * 32), records, strict=True)
    )
    merged, _ = merge_snapshots((left, right), profile_id="profile", device_id="a" * 32)
    assert len(merged.records) == 1
    assert PhoneUsage.model_validate(merged.records[0].payload["data"]) == usage
    changed = right.records[0].model_copy(
        update={
            "payload": {
                **right.records[0].payload,
                "data": {**second, "duration_millis": 120_000},
            }
        }
    )
    conflicting = right.model_copy(update={"records": (changed,)})
    with pytest.raises(ValueError, match="revision conflict"):
        merge_snapshots((left, conflicting), profile_id="profile", device_id="a" * 32)


def test_step_source_timezone_change_syncs_without_erasing_earlier_reports(peers):
    a, b = (peer.controller for peer in peers)
    share(a, b)
    phone(a)
    a.metrics_repository.ingest(measurement())
    exchange(a, b)

    chicago_day = DAY + timedelta(days=1)
    chicago_start = datetime(2026, 12, 1, 0, tzinfo=ZoneInfo("America/Chicago"))
    chicago_report = Measurement(
        record_id=f"steps:America/Chicago:{chicago_day}",
        metric_id="steps",
        revision=1,
        value=200,
        unit="count",
        start=chicago_start,
        end=chicago_start + timedelta(days=1),
        timezone="America/Chicago",
        reporting_date=chicago_day,
    )
    a.metrics_repository.ingest(MeasurementBatch(source_id="phone", records=(chicago_report,)))
    exchange(a, b)

    assert b.metrics_repository.source("phone").reporting_timezone == "America/Chicago"
    assert {
        (record.reporting_date, record.timezone) for _, record in b.metrics_repository.records()
    } == {
        (DAY, "UTC"),
        (chicago_day, "America/Chicago"),
    }


def test_replay_keeps_peer_usage_origins_and_revisioned_buckets(peers):
    from personal_hub.metrics.contracts import StepBucket

    a, b = (peer.controller for peer in peers)
    share(a, b)
    phone(a)
    report = measurement().records[0]
    report = report.model_copy(
        update={
            "step_buckets": (
                StepBucket(start=report.start, end=report.start + timedelta(minutes=15), count=60),
            )
        }
    )
    a.metrics_repository.ingest(
        MeasurementBatch(format="personal-hub-metrics-v2", source_id="phone", records=(report,))
    )
    a.screen_time_repository.save(
        ScreenTimeSession(app="reader.exe", start=STAMP, end=STAMP + timedelta(minutes=1))
    )
    exchange(a, b)
    replay = b.day_replay(DAY)
    app = next(item for item in replay.items if item.kind == "app_usage")
    assert app.device_id == a.sync_service.device_id()
    assert app.device_id != b.sync_service.device_id()
    assert any(
        p.through(replay.upper) == 60
        for p in replay.providers
        if p.definition.aggregation == "elapsed_buckets"
    )
    assert not b.location_repository.permission("phone")[0]
    assert not b.phone_usage_repository.permission("phone")


def test_two_full_hubs_share_native_history_and_preserve_source_authority(peers):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b)
    batch = phone(a)
    a.phone_usage_repository.configure("phone", True)
    a.phone_usage_repository.ingest(batch)
    a.metrics_repository.ingest(measurement())
    a.location_repository.configure("phone", enabled=True)
    location = LocationSample(
        record_id=uuid4(),
        session_id=uuid4(),
        recorded_at=STAMP,
        latitude=40,
        longitude=-88,
        accuracy_m=5,
        timezone="UTC",
    )
    a.location_repository.ingest(LocationBatch(source_id="phone", records=(location,)))
    for hub, app in ((a, "reader.exe"), (b, "editor.exe")):
        hub.screen_time_repository.save(
            ScreenTimeSession(app=app, start=STAMP, end=STAMP + timedelta(minutes=5))
        )
    a.browser_time_repository.save(
        BrowserTimeSession(
            domain="example.org",
            browser="chrome",
            start=STAMP,
            end=STAMP + timedelta(minutes=2),
        )
    )
    place = a.places_repository.save(Place(name="Library", latitude=40, longitude=-88))
    a.places_repository.add_visit(Visit(place_id=place.place_id, visited_on=DAY))
    exchange(a, b)
    for hub in (a, b):
        assert hub.screen_time_repository.summary(DAY, DAY, "UTC") == {
            "reader.exe": 300,
            "editor.exe": 300,
        }
        assert hub.metrics_repository.summary("steps", DAY, DAY).value == 100
        assert len(hub.location_repository.records("phone")) == 1
        assert len(hub.places_repository.visits()) == 1
        assert hub.phone_usage_repository.records(DAY, DAY) == (("phone", batch.records[0]),)
        values = hub.history_sync.usage_summary(DAY, DAY, "UTC")
        assert len({source for (source, kind, _), _ in values.items() if kind == "app_usage"}) == 2
    assert b.metrics_repository.source("phone").history_only
    assert b.metrics_repository.source("phone").reporting_timezone == "UTC"
    assert not b.phone_usage_repository.permission("phone")
    assert not b.location_repository.permission("phone")[0]
    with pytest.raises(ValueError):
        b.metrics_repository.ingest(measurement(200, 2))
    with pytest.raises(ValueError):
        b.metrics_receiver.enrollment("phone")
    # Explicit local approval promotes the copied source without changing its identity.
    b.metrics_repository.update_permissions("phone", ("steps",))
    assert not b.metrics_repository.source("phone").history_only
    assert not b.phone_usage_repository.permission("phone")


def test_history_is_separately_opted_in_and_optout_is_not_deletion(peers):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    a.screen_time_repository.save(
        ScreenTimeSession(app="private.exe", start=STAMP, end=STAMP + timedelta(minutes=1))
    )
    a.sync_now(PASSWORD)
    b.sync_now(PASSWORD)
    assert not b.screen_time_repository.summary(DAY, DAY, "UTC")
    share(a, b, categories=("usage",))
    exchange(a, b)
    b.history_sync.configure("usage", False)
    b.sync_now(PASSWORD)
    a.sync_now(PASSWORD)
    assert a.screen_time_repository.summary(DAY, DAY, "UTC")["private.exe"] == 60
    b.history_sync.configure("usage", True)
    exchange(a, b)
    assert b.screen_time_repository.summary(DAY, DAY, "UTC")["private.exe"] == 60


def test_deletion_propagates_and_blocks_newer_phone_revisions_and_stale_shards(peers):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b)
    batch = phone(a)
    a.phone_usage_repository.configure("phone", True)
    a.phone_usage_repository.ingest(batch)
    a.metrics_repository.ingest(measurement())
    a.screen_time_repository.save(
        ScreenTimeSession(app="private.exe", start=STAMP, end=STAMP + timedelta(seconds=45))
    )
    exchange(a, b)
    b.phone_usage_repository.delete(DAY, DAY, apply=True)
    b.metrics_repository.delete_history(source_id="phone", apply=True)
    b.screen_time_repository.delete_range(DAY, DAY, "UTC")
    b.sync_now(PASSWORD)
    a.sync_now(PASSWORD)
    assert not a.phone_usage_repository.records(DAY, DAY)
    with a.database.session() as session:
        row = session.get(HubPhoneUsageRow, ("phone", str(batch.records[0].record_id)))
        assert row.payload is None and row.day == "" and row.suppressed
    assert not a.metrics_repository.records()
    assert not a.screen_time_repository.summary(DAY, DAY, "UTC")
    newer = batch.model_copy(
        update={
            "records": (
                batch.records[0].model_copy(update={"revision": 2, "duration_millis": 180_000}),
            )
        }
    )
    assert a.phone_usage_repository.ingest(newer)["suppressed"] == 1
    assert a.metrics_repository.ingest(measurement(300, 2))["suppressed"] == 1
    exchange(a, b)
    assert not b.phone_usage_repository.records(DAY, DAY)


@pytest.mark.parametrize("browser", (False, True))
def test_peer_deletion_restarts_active_recording_without_restoring_deleted_usage(peers, browser):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b, categories=("usage",))
    repository_name = "browser_time_repository" if browser else "screen_time_repository"
    repository = getattr(a, repository_name)
    recorder = (_BrowserRecorder if browser else ScreenTimeRecorder)(repository)
    recorder.running = True
    app = "chrome|example.com" if browser else "editor.exe"

    def sample(seconds):
        recorder.observe(
            Observation(app), now=STAMP + timedelta(seconds=seconds), monotonic=seconds
        )

    sample(0)
    sample(5)
    old_id = recorder.session_id
    exchange(a, b)
    getattr(b, repository_name).delete_range(DAY, DAY, "UTC")
    exchange(b, a)
    sample(10)
    assert recorder.session_id != old_id
    assert recorder.state == "waiting" and recorder.last_saved_at is None
    assert not repository.records()
    sample(15)
    records = repository.records()
    assert len(records) == 1 and records[0].session_id != old_id
    assert records[0].start == STAMP + timedelta(seconds=10)
    assert records[0].end == STAMP + timedelta(seconds=15)
    assert recorder.state == "recording"
    exchange(a, b)
    assert getattr(b, repository_name).records() == records


def test_highest_metric_revision_wins_even_if_old_pc_has_newer_wall_clock(peers):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b, categories=("metrics",))
    phone(a)
    a.metrics_repository.ingest(measurement())
    a.sync_now(PASSWORD, now=STAMP)
    b.sync_now(PASSWORD, now=STAMP + timedelta(days=3))
    a.metrics_repository.ingest(measurement(200, 2))
    a.sync_now(PASSWORD, now=STAMP + timedelta(days=1))
    b.sync_now(PASSWORD, now=STAMP + timedelta(days=4))
    assert b.metrics_repository.summary("steps", DAY, DAY).value == 200


def test_native_edits_and_deletes_during_folder_read_are_rebased(peers, monkeypatch):
    desktop, _ = peers
    hub = desktop.controller
    task = hub.create_task(title="Before")
    removed = hub.create_task(title="Delete while reading")
    hub.sync_now(PASSWORD)
    original = FileSyncEngine._read_shards

    def read(engine, passphrase):
        result = original(engine, passphrase)
        hub.update_task(task.task_id, title="During sync")
        hub.task_repository.delete(removed.task_id)
        return result

    monkeypatch.setattr(FileSyncEngine, "_read_shards", read)
    hub.sync_now(PASSWORD)
    assert hub.get_task(task.task_id).title == "During sync"
    assert hub.get_task(removed.task_id) is None
    shard = FileSyncEngine(
        hub.sync_service.endpoint(), device_id=hub.sync_service.device_id()
    ).shard_path
    data = decrypt_snapshot(shard.read_bytes(), PASSWORD)
    assert any(r.payload.get("title") == "During sync" for r in data.records)
    assert any(t.record_id == str(removed.task_id) for t in data.tombstones)


def test_background_sync_keys_are_vault_only_and_pause_precedes_vault_access(peers, monkeypatch):
    desktop, _ = peers
    hub = desktop.controller
    vault = HubSecretVault(desktop.settings, cipher=DeterministicTestCipher())
    auto = SyncAutomation(hub, vault, clock=lambda: 1000)
    auto.configure(True, 5, PASSWORD)
    assert vault.get(auto.secret_name(auto.context())) == PASSWORD
    assert PASSWORD not in str(hub.settings_repository.all())
    hub.set_network_paused(True)
    reads = []
    monkeypatch.setattr(vault, "get", lambda *_: reads.append(True))
    monkeypatch.setattr(
        hub.sync_service,
        "endpoint",
        lambda: pytest.fail("paused background sync touched the folder"),
    )
    auto.tick()
    assert not reads and auto.thread is None
    hub.set_network_paused(False)
    hub.metrics_locked = True
    auto.tick()
    assert not reads
    hub.metrics_locked = False
    auto.configure(False)
    assert hub.settings_repository.get("sync.automatic") is False


def test_background_sync_folder_preflight_never_blocks_the_calling_thread(peers, monkeypatch):
    import threading
    from types import SimpleNamespace

    desktop, _ = peers
    hub = desktop.controller
    hub.settings_repository.set("sync.automatic", True)
    auto = SyncAutomation(hub, desktop.secret_vault, clock=lambda: 1000)
    entered, release = threading.Event(), threading.Event()
    threads = []

    def blocked_folder_status():
        threads.append(threading.current_thread())
        entered.set()
        assert release.wait(5)
        return SimpleNamespace(enabled=False)

    monkeypatch.setattr(hub, "sync_status", blocked_folder_status)
    try:
        auto.tick()
        assert entered.wait(2)
        assert threads == [auto.thread]
        assert auto.thread is not threading.current_thread()
        first = auto.thread
        auto.tick()
        assert auto.thread is first
    finally:
        release.set()
        auto.close()
    assert not auto.thread.is_alive()
    assert auto.status == "Automatic sync is waiting for shared-folder sync to be enabled."
    # Waiting for the scheduled interval must not probe the folder again.
    auto.stopping.clear()
    auto.tick()
    assert threads == [first]


def test_disable_mid_sync_prevents_publication(peers, monkeypatch):
    desktop, _ = peers
    hub = desktop.controller
    hub.sync_now(PASSWORD)
    engine = FileSyncEngine(hub.sync_service.endpoint(), device_id=hub.sync_service.device_id())
    before = engine.shard_path.read_bytes()
    enabled = True
    original = FileSyncEngine._read_shards

    def read(instance, passphrase):
        nonlocal enabled
        value = original(instance, passphrase)
        enabled = False
        return value

    monkeypatch.setattr(FileSyncEngine, "_read_shards", read)
    with pytest.raises(SyncError):
        hub.sync_now(PASSWORD, allowed=lambda: enabled)
    assert engine.shard_path.read_bytes() == before


@pytest.mark.parametrize("private_collection", ("usage", "reflections"))
def test_category_optout_during_folder_read_never_publishes_deletion(
    peers, monkeypatch, private_collection
):
    from personal_hub.logging.contracts import ReflectionEntry

    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b, categories=("usage",))
    a.screen_time_repository.save(
        ScreenTimeSession(app="private.exe", start=STAMP, end=STAMP + timedelta(minutes=1))
    )
    if private_collection == "reflections":
        for hub in (a, b):
            hub.set_reflection_sync(True)
        a.save_reflection(ReflectionEntry(display_date=DAY, body="Private reflection"))
    exchange(a, b)
    path = FileSyncEngine(
        a.sync_service.endpoint(), device_id=a.sync_service.device_id()
    ).shard_path
    before = path.read_bytes()
    original = FileSyncEngine._read_shards

    def read(instance, passphrase):
        value = original(instance, passphrase)
        if private_collection == "usage":
            a.history_sync.configure("usage", False)
        else:
            a.set_reflection_sync(False)
        return value

    monkeypatch.setattr(FileSyncEngine, "_read_shards", read)
    with pytest.raises(SyncError, match="Sharing permissions changed"):
        a.sync_now(PASSWORD)
    assert path.read_bytes() == before
    monkeypatch.setattr(FileSyncEngine, "_read_shards", original)
    exchange(a, b)
    assert a.screen_time_repository.summary(DAY, DAY, "UTC")["private.exe"] == 60
    assert b.screen_time_repository.summary(DAY, DAY, "UTC")["private.exe"] == 60
    if private_collection == "reflections":
        assert len(a.list_reflections()) == len(b.list_reflections()) == 1


def test_phone_usage_permission_revision_conflict_and_transaction_rollback(peers):
    desktop, _ = peers
    hub = desktop.controller
    batch = phone(hub)
    with pytest.raises(PermissionError):
        hub.phone_usage_repository.ingest(batch)
    hub.phone_usage_repository.configure("phone", True)
    assert hub.phone_usage_repository.ingest(batch)["accepted"] == 1
    assert hub.phone_usage_repository.ingest(batch)["unchanged"] == 1
    bad = batch.records[0].model_copy(update={"duration_millis": 150_000})
    with pytest.raises(ValueError):
        hub.phone_usage_repository.ingest(batch.model_copy(update={"records": (bad,)}))
    allowed = iter((True, False))
    newer = batch.records[0].model_copy(update={"revision": 2, "duration_millis": 160_000})
    with pytest.raises(PermissionError):
        hub.phone_usage_repository.ingest(
            batch.model_copy(update={"records": (newer,)}), allowed=lambda: next(allowed)
        )
    assert hub.phone_usage_repository.records(DAY, DAY)[0][1] == batch.records[0]
    hub.metrics_repository.revoke("phone")
    assert not hub.phone_usage_repository.permission("phone")


def test_unknown_shared_tombstone_blocks_first_direct_phone_upload(peers):
    desktop, _ = peers
    hub = desktop.controller
    batch = phone(hub)
    hub.phone_usage_repository.configure("phone", True)
    with hub.database.session() as session:
        session.add(
            HubHistorySyncRow(
                collection="phone_usage",
                record_id=identity("phone_usage", ("phone", str(batch.records[0].record_id))),
                origin="shared",
                digest="",
                key_json="[]",
                deleted=True,
                updated_at=STAMP,
            )
        )
    assert hub.phone_usage_repository.ingest(batch)["suppressed"] == 1
    assert not hub.phone_usage_repository.records(date.min, date.max)


def test_usage_metadata_and_phone_history_survive_backup_restore(peers, tmp_path):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b, categories=("usage",))
    batch = phone(a)
    a.phone_usage_repository.configure("phone", True)
    a.phone_usage_repository.ingest(batch)
    exchange(a, b)
    path = b.backup_database(tmp_path / "history.db")
    b.phone_usage_repository.delete(DAY, DAY, apply=True)
    b.restore_database(path)
    assert b.phone_usage_repository.records(DAY, DAY)[0][1] == batch.records[0]
    with b.database.session() as session:
        assert session.scalars(select(HubHistorySyncRow)).first()
    export = b.export_local_data(tmp_path / "export.json")
    assert json.loads(export.read_text(encoding="utf-8"))["phone_screen_time"]


def test_explicit_metric_restore_can_cross_previous_shared_deletion(peers):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b, categories=("metrics",))
    phone(a)
    a.metrics_repository.ingest(measurement(100, 5))
    exchange(a, b)
    b.metrics_repository.delete_history(source_id="phone", apply=True)
    exchange(b, a)
    assert not a.metrics_repository.records()
    a.metrics_repository.restore_identity("phone", f"steps:UTC:{DAY}")
    assert a.metrics_repository.ingest(measurement(200, 1))["accepted"] == 1
    exchange(a, b)
    assert b.metrics_repository.summary("steps", DAY, DAY).value == 200


def test_restoring_another_pcs_backup_preserves_this_pcs_identity(peers, tmp_path):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    first, second = a.sync_service.device_id(), b.sync_service.device_id()
    a.screen_time_repository.save(
        ScreenTimeSession(app="first.exe", start=STAMP, end=STAMP + timedelta(minutes=1))
    )
    backup = a.backup_database(tmp_path / "desktop.db")
    b.restore_database(backup)
    assert b.sync_service.device_id() == second != first
    b.screen_time_repository.save(
        ScreenTimeSession(app="second.exe", start=STAMP, end=STAMP + timedelta(minutes=1))
    )
    share(a, b, categories=("usage",))
    exchange(a, b)
    values = b.history_sync.usage_summary(DAY, DAY, "UTC")
    assert values[(first, "app_usage", "first.exe")] == 60
    assert values[(second, "app_usage", "second.exe")] == 60


def test_local_collection_permissions_do_not_fight_shared_source_metadata(peers):
    from personal_hub.metrics.contracts import MetricDefinition

    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b, categories=("metrics",))
    a.metrics_repository.define(
        MetricDefinition(metric_id="temperature", name="Temperature", unit="celsius")
    )
    a.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps", "temperature"))
    )
    a.metrics_repository.ingest(measurement())
    exchange(a, b)
    b.metrics_repository.update_permissions("phone", ("steps",))
    exchange(b, a)
    assert a.metrics_repository.source("phone").metric_ids == ("steps", "temperature")
    assert b.metrics_repository.source("phone").metric_ids == ("steps",)
    key = ("metric_sources", identity("metric_sources", ("phone",)))
    with b.database.session() as session:
        before = session.get(HubHistorySyncRow, key).updated_at
    exchange(a, b)
    with b.database.session() as session:
        assert session.get(HubHistorySyncRow, key).updated_at == before


def test_invalid_history_payload_does_not_apply_other_peer_records(peers):
    from personal_hub.sync.crypto import encrypt_snapshot

    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b, categories=("usage",))
    batch = phone(a)
    a.phone_usage_repository.configure("phone", True)
    a.phone_usage_repository.ingest(batch)
    task = a.create_task(title="Must not partially import")
    a.sync_now(PASSWORD)
    path = FileSyncEngine(
        a.sync_service.endpoint(), device_id=a.sync_service.device_id()
    ).shard_path
    snapshot = decrypt_snapshot(path.read_bytes(), PASSWORD)
    broken = []
    for record in snapshot.records:
        if record.collection == "phone_usage":
            record = record.model_copy(
                update={
                    "payload": {
                        **record.payload,
                        "data": {**record.payload["data"], "duration_millis": -1},
                    }
                }
            )
        broken.append(record)
    path.write_bytes(
        encrypt_snapshot(snapshot.model_copy(update={"records": tuple(broken)}), PASSWORD)
    )
    with pytest.raises(SyncError):
        b.sync_now(PASSWORD)
    assert b.get_task(str(task.task_id)) is None
    assert not b.phone_usage_repository.records(DAY, DAY)


async def test_cloud_phone_usage_requires_consent_before_authenticated_receipt(peers):
    from personal_hub.cloud_relay.protocol import (
        b64,
        encode_payload,
        message_id,
        open_envelope,
        seal,
    )
    from personal_hub.cloud_relay.service import CloudRelayService

    desktop, _ = peers
    hub = desktop.controller
    batch = phone(hub)
    sent = []

    async def transport(origin, method, path, token, payload=None, *, blocked):
        assert not blocked()
        sent.append((method, path, payload))
        return {}

    service = CloudRelayService(
        hub.metrics_repository,
        hub.location_repository,
        desktop.secret_vault,
        hub.settings_repository,
        phone_usage=hub.phone_usage_repository,
        transport=transport,
    )
    key, mailbox = bytes(range(32)), "ab" * 16
    config = {
        "key": b64(key),
        "mailbox": mailbox,
        "source_id": "phone",
        "url": "https://relay.example.com",
        "read_token": "a" * 43,
    }
    payload = encode_payload("phone_usage", batch.model_dump(mode="json"))
    envelope = seal(key, mailbox, message_id(key, payload), "batch", payload)
    with pytest.raises(PermissionError):
        await service.import_envelope(config, envelope)
    assert not sent
    hub.phone_usage_repository.configure("phone", True)
    await service.import_envelope(config, envelope)
    await service.import_envelope(config, envelope)
    assert len(hub.phone_usage_repository.records(DAY, DAY)) == 1
    assert len(sent) == 2
    assert open_envelope(key, mailbox, sent[0][2], "receipt") == b"imported"


def test_phone_usage_real_tls_authorization_and_pause(peers):
    import ssl
    import urllib.error
    import urllib.request

    desktop, _ = peers
    hub = desktop.controller
    batch = phone(hub)
    receiver = hub.metrics_receiver
    receiver.vault = HubSecretVault(desktop.settings, cipher=DeterministicTestCipher())
    receiver.start("127.0.0.1", 0)

    def post(path, value, credential=""):
        request = urllib.request.Request(
            f"https://127.0.0.1:{receiver.port}{path}",
            data=json.dumps(value).encode(),
            headers={
                "Content-Type": "application/json",
                "X-Hub-Source": "phone",
                "Authorization": "Bearer " + credential,
            },
        )
        with urllib.request.urlopen(
            request, context=ssl._create_unverified_context(), timeout=5
        ) as response:
            return json.load(response)

    enrollment = json.loads(receiver.enrollment("phone"))
    credential = post("/v1/pair", {k: enrollment[k] for k in ("token", "source_id")})["credential"]
    with pytest.raises(urllib.error.HTTPError) as error:
        post("/v1/phone-usage/batches", batch.model_dump(mode="json"), credential)
    assert error.value.code == 403
    hub.phone_usage_repository.configure("phone", True)
    assert (
        post("/v1/phone-usage/batches", batch.model_dump(mode="json"), credential)["accepted"] == 1
    )
    assert (
        post("/v1/phone-usage/batches", batch.model_dump(mode="json"), credential)["unchanged"] == 1
    )
    stale_enrollment = json.loads(receiver.enrollment("phone"))
    hub.metrics_repository.delete_source("phone", apply=True)
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps",)), replace_deleted=True
    )
    with pytest.raises(urllib.error.HTTPError) as error:
        post("/v1/phone-usage/batches", batch.model_dump(mode="json"), credential)
    assert error.value.code == 401
    with pytest.raises(urllib.error.HTTPError) as error:
        post("/v1/pair", {k: stale_enrollment[k] for k in ("token", "source_id")})
    assert error.value.code == 403
    fresh_enrollment = json.loads(receiver.enrollment("phone"))
    credential = post("/v1/pair", {k: fresh_enrollment[k] for k in ("token", "source_id")})[
        "credential"
    ]
    receiver.blocked = lambda: True
    with pytest.raises(urllib.error.HTTPError) as error:
        post("/v1/phone-usage/batches", batch.model_dump(mode="json"), credential)
    assert error.value.code == 503


@pytest.mark.parametrize("legacy", [False, True])
def test_android_shared_folder_shard_reaches_both_pc_peers(peers, tmp_path, legacy):
    desktop, laptop = peers
    a, b = desktop.controller, laptop.controller
    share(a, b)
    fixture = json.loads(Path("contracts/phone-folder-sync.fixture.json").read_text())
    fixture_day = date.fromisoformat("2026-12-11")
    sync_directory = tmp_path / "shared" / ".personal-hub-sync"
    sync_directory.mkdir(parents=True)
    shard = sync_directory / ("device-" + "b" * 32 + ".sync")
    snapshot = json.loads(fixture["plaintext"])
    for record in snapshot["records"]:
        data = record["payload"]["data"]
        if record["collection"] == "metric_sources":
            data["reporting_timezone"] = "America/Chicago"
        elif record["collection"] == "measurements":
            data.update(
                record_id="steps:America/Chicago:2026-12-11",
                timezone="America/Chicago",
                start="2026-12-11T06:00:00Z",
                end="2026-12-12T06:00:00Z",
            )
            key = ["measurements", "fixture-phone", data["record_id"]]
            encoded = json.dumps(key, separators=(",", ":"))
            if legacy:
                encoded = encoded.replace("/", "\\/")
            record["record_id"] = hashlib.sha256(encoded.encode()).hexdigest()
    from personal_hub.sync.contracts import SyncSnapshot

    shard.write_bytes(
        encrypt_snapshot(SyncSnapshot.model_validate_json(json.dumps(snapshot)), PASSWORD)
    )

    exchange(a, b)

    for hub in (a, b):
        assert hub.metrics_repository.summary("steps", fixture_day, fixture_day).value == 8123
        assert len(hub.location_repository.records("fixture-phone")) == 1
        assert (
            hub.phone_usage_repository.records(fixture_day, fixture_day)[0][1].app
            == "org.example.reader"
        )
        source = hub.metrics_repository.source("fixture-phone")
        assert source is not None and source.history_only
        assert not hub.phone_usage_repository.permission("fixture-phone")
        assert not hub.location_repository.permission("fixture-phone")[0]

    # The legacy file remains present: repeated imports must not duplicate or
    # resurrect a canonical record after deletion on either PC.
    exchange(a, b)
    assert (
        len(a.metrics_repository.records("steps", "fixture-phone", fixture_day, fixture_day)) == 1
    )
    a.metrics_repository.delete_history(
        metric_id="steps",
        source_id="fixture-phone",
        start=fixture_day,
        end=fixture_day,
        apply=True,
    )
    exchange(a, b)
    for hub in (a, b):
        assert hub.metrics_repository.summary("steps", fixture_day, fixture_day).value is None


def test_legacy_phone_identity_repair_rejects_arbitrary_hashes(peers, tmp_path):
    a, b = (peer.controller for peer in peers)
    share(a, b)
    fixture = json.loads(Path("contracts/phone-folder-sync.fixture.json").read_text())
    snapshot = json.loads(fixture["plaintext"])
    record = next(r for r in snapshot["records"] if r["collection"] == "measurements")
    record["record_id"] = "f" * 64
    from personal_hub.sync.contracts import SyncSnapshot

    folder = tmp_path / "shared" / ".personal-hub-sync"
    folder.mkdir(parents=True)
    (folder / ("device-" + "b" * 32 + ".sync")).write_bytes(
        encrypt_snapshot(SyncSnapshot.model_validate_json(json.dumps(snapshot)), PASSWORD)
    )
    with pytest.raises(SyncError, match="validation"):
        a.sync_now(PASSWORD)
    assert not a.metrics_repository.sources()
    assert not a.phone_usage_repository.records(date(2026, 12, 11), date(2026, 12, 11))


def test_phone_identity_normalization_keeps_disabled_metrics_excluded(peers, tmp_path):
    a, b = (peer.controller for peer in peers)
    share(a, b, categories=("usage",))
    fixture = json.loads(Path("contracts/phone-folder-sync.fixture.json").read_text())
    snapshot = json.loads(fixture["plaintext"])
    measurement = next(r for r in snapshot["records"] if r["collection"] == "measurements")
    measurement["payload"]["data"]["timezone"] = "not-a-timezone"
    from personal_hub.sync.contracts import SyncSnapshot

    folder = tmp_path / "shared" / ".personal-hub-sync"
    folder.mkdir(parents=True)
    (folder / ("device-" + "b" * 32 + ".sync")).write_bytes(
        encrypt_snapshot(SyncSnapshot.model_validate_json(json.dumps(snapshot)), PASSWORD)
    )
    exchange(a, b)
    for hub in (a, b):
        assert (
            hub.metrics_repository.summary("steps", date(2026, 12, 11), date(2026, 12, 11)).value
            is None
        )
        assert len(hub.phone_usage_repository.records(date(2026, 12, 11), date(2026, 12, 11))) == 1


def test_phone_timeline_sessions_forward_without_double_counting_or_collection_authority(peers):
    from personal_hub.phone_usage import PhoneUsageInterval
    from personal_hub.screen_time.timeline import device_timeline

    a, b = (peer.controller for peer in peers)
    share(a, b)
    batch = phone(a)
    value = batch.records[0]
    span = PhoneUsageInterval(
        start=STAMP, end=STAMP + timedelta(milliseconds=value.duration_millis)
    )
    batch = batch.model_copy(update={"records": (value.model_copy(update={"intervals": (span,)}),)})
    a.phone_usage_repository.configure("phone", True)
    a.phone_usage_repository.ingest(batch)
    exchange(a, b)
    exchange(a, b)
    timeline = device_timeline(b, DAY, "UTC", device_id="phone")
    assert len(timeline.intervals) == 1
    assert timeline.intervals[0].device_id == "phone"
    assert not timeline.daily_totals
    assert not b.phone_usage_repository.permission("phone")
    b.phone_usage_repository.delete(DAY, DAY, apply=True)
    exchange(a, b)
    assert not device_timeline(a, DAY, "UTC", device_id="phone").intervals
