"""Exact unlocks and app switches: counting, storage, review, deletion and sharing."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.screen_time.collector import Observation
from personal_hub.screen_time.contracts import ScreenTimeSettings
from personal_hub.screen_time.events import (
    MAX_HOURLY_EVENTS,
    ObservedSwitch,
    UsageEventHour,
)
from personal_hub.screen_time.review import usage_devices
from personal_hub.screen_time.switches import SwitchRecorder
from personal_hub.storage.database import HubDatabase, HubHistorySyncRow
from personal_hub.sync.contracts import SyncRecord, SyncSnapshot
from personal_hub.sync.history import identity
from personal_hub.sync.v2.contracts import REGISTERED_COLLECTIONS, StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec

FIXTURE = json.loads(
    (Path(__file__).parents[1] / "contracts" / "usage-events.fixture.json").read_text("utf-8")
)
STAMP = datetime(2026, 12, 30, 14, tzinfo=UTC)
DAY = date(2026, 12, 30)


@pytest.fixture
def pair(tmp_path):
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "one")) as one,
        build_hub_container(HubSettings(data_dir=tmp_path / "two")) as two,
    ):
        yield one.controller, two.controller


@pytest.fixture
def hub(pair):
    return pair[0]


def switches(*values):
    return [ObservedSwitch(STAMP + timedelta(seconds=at), app) for at, app in values]


def phone_hour(**changes):
    return UsageEventHour.model_validate_json(json.dumps(FIXTURE["payload"]["data"] | changes))


def snapshot(hub, value, *, origin=None, profile="synthetic"):
    key = [str(value.record_id)]
    return SyncSnapshot(
        profile_id=profile,
        device_id="b" * 32,
        generated_at=STAMP + timedelta(hours=1),
        records=(
            SyncRecord(
                collection="usage_events",
                record_id=identity("usage_events", key),
                updated_at=STAMP + timedelta(hours=1),
                payload={
                    "origin": origin or value.device_id,
                    "source_id": None,
                    "data": value.model_dump(mode="json"),
                    "restored_at": None,
                },
            ),
        ),
    )


def receive(hub, value, **options):
    incoming = snapshot(hub, value, **options)
    hub.history_sync.apply(incoming, hub.history_sync.validate(incoming))


# --- Counting PC switches -------------------------------------------------------------


class Steps:
    """Drive the recorder on a synthetic clock."""

    def __init__(self, **settings):
        self.recorder = SwitchRecorder(None, "pc", ScreenTimeSettings(**settings))

    def at(self, seconds, app, idle=0):
        return self.recorder.observe(
            Observation(app, idle), now=STAMP + timedelta(seconds=seconds), monotonic=seconds
        )

    @property
    def switches(self):
        return [
            ((switch.at - STAMP).total_seconds(), switch.app) for switch in self.recorder.pending
        ]


def test_switch_counts_after_one_second_with_its_original_time():
    steps = Steps()
    assert steps.at(0, "editor.exe") is None  # The first app is only a starting point.
    assert steps.at(10, "browser.exe") == 1
    assert steps.at(10.4, "browser.exe") == pytest.approx(0.6)
    assert steps.switches == []
    assert steps.at(11, "browser.exe") is None
    assert steps.at(16, "browser.exe") is None
    assert steps.switches == [(10, "browser.exe")]


def test_brief_visits_and_returning_to_the_same_app_do_not_count():
    steps = Steps()
    steps.at(0, "editor.exe")
    steps.at(10, "popup.exe")
    steps.at(10.5, "editor.exe")
    steps.at(20, "a.exe")
    steps.at(20.8, "b.exe")  # Alt+Tab passes through a.exe.
    steps.at(21.9, "b.exe")
    assert steps.switches == [(20.8, "b.exe")]


@pytest.mark.parametrize(
    "between",
    [
        (None, 0),
        ("lockapp.exe", 0),
        ("searchhost.exe", 0),
        ("snippingtool.exe", 0),
        ("secret.exe", 0),
        ("browser.exe", 600),
    ],
)
def test_lock_system_excluded_and_idle_periods_keep_the_last_app(between):
    steps = Steps(excluded_apps=("secret.exe",), idle_seconds=300)
    steps.at(0, "editor.exe")
    steps.at(10, *between)
    steps.at(20, *between)
    steps.at(30, "editor.exe")
    steps.at(35, "editor.exe")
    assert steps.switches == []
    steps.at(40, "browser.exe")
    steps.at(42, "browser.exe")
    assert steps.switches == [(40, "browser.exe")]


def test_pausing_forgets_the_last_app_and_saving_is_batched(hub):
    recorder = SwitchRecorder(hub.usage_event_repository, hub.sync_service.device_id())
    steps = Steps()
    steps.recorder = recorder
    steps.at(0, "a.exe")
    recorder.stop()
    steps.at(5, "b.exe")
    steps.at(10, "b.exe")
    assert not recorder.pending
    steps.at(15, "c.exe")
    steps.at(17, "c.exe")
    assert not recorder.due(monotonic=70) and recorder.due(monotonic=77)
    recorder.flush()
    recorder.flush()
    assert [event.app for event in hub.usage_event_repository.events(DAY, DAY, "UTC")] == ["c.exe"]
    assert not recorder.pending


# --- Contract and storage -------------------------------------------------------------


def test_shared_fixture_matches_the_contract():
    payload = FIXTURE["payload"]
    value = phone_hour()
    assert value.model_dump(mode="json") == payload["data"]
    assert identity("usage_events", [str(value.record_id)]) == FIXTURE["identity"]
    for changes in FIXTURE["invalid_data"]:
        with pytest.raises(ValidationError):
            phone_hour(**changes)


def test_hourly_records_append_and_stay_bounded(hub):
    device, events = hub.sync_service.device_id(), hub.usage_event_repository
    events.record_switches(device, switches((5, "b.exe"), (3601, "c.exe")))
    events.record_switches(device, switches((2, "a.exe")))
    first, second = events.all()
    assert [(s.at, s.app) for s in first.switches] == [(2000, "a.exe"), (5000, "b.exe")]
    assert (first.revision, first.device_id, first.platform) == (2, device, "windows")
    assert [(s.at, s.app) for s in second.switches] == [(1000, "c.exe")]
    events.record_switches(device, switches(*[(10 + i, "x.exe") for i in range(700)]))
    assert events.all()[0].revision == MAX_HOURLY_EVENTS


def test_largest_hour_fits_one_shared_operation():
    value = phone_hour(
        unlocks=list(range(MAX_HOURLY_EVENTS)),
        switches=[
            {"at": 3_599_000 + i, "app": "\u00e9" * 100 + "a" * 155}
            for i in range(MAX_HOURLY_EVENTS)
        ],
        revision=2 * MAX_HOURLY_EVENTS,
    )
    assert len(json.dumps(value.model_dump(mode="json"), ensure_ascii=False).encode()) < 256 * 1024


def test_summary_uses_local_dates_and_hours_and_device_scope(hub, tmp_path):
    device, events = hub.sync_service.device_id(), hub.usage_event_repository
    hub.history_sync.configure("usage", True)
    receive(hub, phone_hour())
    events.record_switches(device, switches((0, "a.exe"), (1800, "a.exe"), (36000, "b.exe")))
    # 14:00 UTC is 19:45 in Kathmandu (+05:45); the last switch is already the next day.
    summary = events.summary(DAY, DAY, "Asia/Kathmandu")
    assert summary.devices == {device: (0, 2), "phone-7f3a": (2, 2)}
    assert (summary.unlocks, summary.switches) == (2, 4)
    assert summary.unlock_hours[19] == 1 and summary.unlock_hours[20] == 1
    assert summary.switch_hours[19] == 2 and summary.switch_hours[20] == 2
    assert summary.apps == {"a.exe": 2, "org.example.reader": 1, "org.example.maps": 1}
    assert summary.app_devices["a.exe"] == (device,)
    tomorrow = events.summary(DAY + timedelta(days=1), DAY + timedelta(days=1), "Asia/Kathmandu")
    assert tomorrow.apps == {"b.exe": 1} and tomorrow.switch_hours[5] == 1
    scoped = events.summary(DAY, DAY, "UTC", device_id="phone-7f3a")
    assert scoped.devices == {"phone-7f3a": (2, 2)}
    (newest,) = events.events(DAY, DAY, "UTC", limit=1)
    assert (newest.kind, newest.app) == ("switch", "org.example.maps")
    assert newest.at == STAMP + timedelta(milliseconds=1_812_000)
    assert len(events.events(DAY, DAY, "UTC", kind="unlock")) == 2
    assert {device, "phone-7f3a"} <= set(usage_devices(hub))
    path = hub.export_local_data(tmp_path / "export.json")
    exported = json.loads(path.read_text("utf-8"))["usage_events"]
    assert {item["platform"] for item in exported} == {"windows", "android"}


def test_deleting_a_range_is_scoped_by_platform_and_new_events_start_again(hub):
    device, events = hub.sync_service.device_id(), hub.usage_event_repository
    hub.history_sync.configure("usage", True)
    receive(hub, phone_hour())
    events.record_switches(device, switches((0, "a.exe")))
    original = next(r for r in events.all() if r.platform == "windows")
    assert events.delete_range(DAY, DAY, "UTC", platform="windows", preview=True) == 1
    assert len(events.all()) == 2
    events.delete_range(DAY, DAY, "UTC", platform="windows")
    assert [record.platform for record in events.all()] == ["android"]
    events.record_switches(device, switches((60, "b.exe")))
    replacement = next(r for r in events.all() if r.platform == "windows")
    assert replacement.record_id != original.record_id and replacement.revision == 1
    # A peer that still holds the deleted hour cannot bring it back.
    receive(hub, original)
    assert original.record_id not in {record.record_id for record in events.all()}
    events.delete_range(DAY, DAY, "UTC", platform="android")
    receive(hub, phone_hour())
    assert [record.platform for record in events.all()] == ["windows"]


def test_upgrade_from_schema_26_preserves_history_and_adds_events(tmp_path):
    path = tmp_path / "hub.db"
    database = HubDatabase(path)
    database.migrate()
    with database.session() as session:
        connection = session.connection()
        connection.exec_driver_sql("DROP TABLE hub_usage_events")
        connection.exec_driver_sql("UPDATE hub_schema_migrations SET version=26")
        connection.exec_driver_sql(
            "INSERT INTO hub_settings VALUES ('synthetic.kept', 'true', '2026-12-30 00:00:00')"
        )
    database.close()
    upgraded = HubDatabase(path)
    upgraded.migrate()
    with upgraded.session() as session:
        connection = session.connection()
        assert connection.exec_driver_sql(
            "SELECT version FROM hub_schema_migrations"
        ).scalar_one() == (HubDatabase.CURRENT_SCHEMA_VERSION)
        assert connection.exec_driver_sql("SELECT count(*) FROM hub_usage_events").scalar_one() == 0
        assert connection.exec_driver_sql(
            "SELECT value_json FROM hub_settings WHERE key='synthetic.kept'"
        ).scalar_one()
    upgraded.close()


# --- Sharing --------------------------------------------------------------------------


def test_receiving_requires_usage_sharing_and_the_original_device(hub):
    value = phone_hour()
    with pytest.raises(ValueError, match="not approved"):
        hub.history_sync.validate(snapshot(hub, value))
    hub.history_sync.configure("usage", True)
    assert "usage_events" in hub.history_sync.selected()
    with pytest.raises(ValueError, match="original device"):
        hub.history_sync.validate(snapshot(hub, value, origin="c" * 32))
    receive(hub, value)
    grown = phone_hour(unlocks=[61005, 1800000, 1900000], revision=5)
    receive(hub, grown)
    receive(hub, value)  # An older copy never replaces newer events.
    assert hub.usage_event_repository.all() == (grown,)
    with pytest.raises(ValueError, match="revision conflict"):
        hub.history_sync.validate(snapshot(hub, phone_hour(unlocks=[1, 2, 3], revision=5)))
    with pytest.raises(ValueError, match="identity"):
        hub.history_sync.validate(
            snapshot(hub, grown.model_copy(update={"hour": STAMP + timedelta(hours=1)}))
        )


def test_removing_a_phone_erases_its_events_and_blocks_late_records(hub):
    hub.history_sync.configure("usage", True)
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone-7f3a", name="Phone", metric_ids=("steps",))
    )
    receive(hub, phone_hour())
    assert hub.metrics_repository.delete_source("phone-7f3a")["usage_events"] == 1
    hub.metrics_repository.delete_source("phone-7f3a", apply=True)
    assert hub.usage_event_repository.all() == ()
    later = phone_hour(
        record_id="6a1f43b0-7c1d-4d55-9d6b-0a4b7f0c9a11", hour="2026-12-30T15:00:00Z"
    )
    receive(hub, later)
    assert hub.usage_event_repository.all() == ()
    with hub.database.session() as session:
        assert session.scalar(
            select(HubHistorySyncRow.deleted).where(
                HubHistorySyncRow.record_id == FIXTURE["identity"]
            )
        )


def test_folder_snapshots_exchange_pc_switches_and_deletions(pair, tmp_path):
    one, two = pair
    for controller in pair:
        controller.configure_sync(tmp_path / "shared")
        controller.history_sync.configure("usage", True)
    device = one.sync_service.device_id()
    one.usage_event_repository.record_switches(device, switches((0, "a.exe")))
    one.sync_now("synthetic passphrase")
    two.sync_now("synthetic passphrase")
    assert two.usage_event_repository.all() == one.usage_event_repository.all() != ()
    one.usage_event_repository.record_switches(device, switches((9, "b.exe")))
    one.sync_now("synthetic passphrase")
    two.sync_now("synthetic passphrase")
    assert two.usage_event_repository.summary(DAY, DAY, "UTC").devices == {device: (0, 2)}
    two.usage_event_repository.delete_range(DAY, DAY, "UTC", platform="windows")
    two.sync_now("synthetic passphrase")
    one.sync_now("synthetic passphrase")
    assert one.usage_event_repository.all() == ()


def engine(hub, root):
    return IncrementalSyncEngine(
        hub,
        root,
        StreamIdentity(
            profile_id="synthetic",
            device_id=hub.sync_service.device_id(),
            incarnation_id=("a" if hub.settings.data_dir.name == "one" else "b") * 32,
            collection="usage_events",
        ),
        ObjectCodec(None),
        collections=frozenset({"usage_events"}),
        allowed=lambda: True,
    )


def test_incremental_sync_delivers_growth_and_deletion_without_echo(pair, tmp_path):
    one, two = pair
    for controller in pair:
        controller.history_sync.configure("usage", True)
    first, second = engine(one, tmp_path / "v2"), engine(two, tmp_path / "v2")
    device = one.sync_service.device_id()
    # Existing history is included when sharing starts, then grows in place.
    one.usage_event_repository.record_switches(device, switches((0, "a.exe")))
    first.run()
    second.run()
    one.usage_event_repository.record_switches(device, switches((9, "b.exe")))
    first.run()
    second.run()
    assert two.usage_event_repository.all() == one.usage_event_repository.all()
    assert two.usage_event_repository.all()[0].revision == 2
    unchanged = second.run()
    assert unchanged.applied == unchanged.published == 0
    two.usage_event_repository.delete_range(DAY, DAY, "UTC", platform="windows")
    second.run()
    first.run()
    assert one.usage_event_repository.all() == ()


def test_registered_capabilities_stay_identical_for_existing_writers(hub, tmp_path):
    """Registrations are immutable; released readers also reject unknown names."""
    receives = engine(hub, tmp_path / "v2")._registration().receives
    assert receives == REGISTERED_COLLECTIONS
    assert len(receives) == 19 and "usage_events" not in receives


def test_saved_capture_tool_switches_and_the_return_are_hidden(hub):
    start = datetime(2026, 12, 30, 14, tzinfo=UTC)
    apps = ("editor.exe", "snippingtool.exe", "editor.exe", "snippingtool.exe", "chat.exe")
    hub.usage_event_repository.record_switches(
        "pc", [ObservedSwitch(start + timedelta(minutes=i), app) for i, app in enumerate(apps)]
    )
    day = start.date()
    summary = hub.usage_event_repository.summary(day, day, "UTC")
    assert summary.apps == {"editor.exe": 1, "chat.exe": 1} and summary.switches == 2
    events = hub.usage_event_repository.events(day, day, "UTC")
    assert [event.app for event in events] == ["chat.exe", "editor.exe"]
    assert hub.usage_event_repository.all()[0].revision == 5
