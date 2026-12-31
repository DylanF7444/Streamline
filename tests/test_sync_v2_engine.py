from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.storage.database import HubSyncV2ChangeRow, HubSyncV2InboxRow, HubSyncV2ReceiptRow
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.tasks.contracts import HubTask, Recurrence

STAMP = datetime(2026, 12, 30, tzinfo=UTC)


@pytest.fixture
def peers(tmp_path):
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "one")) as one,
        build_hub_container(HubSettings(data_dir=tmp_path / "two")) as two,
    ):
        yield one.controller, two.controller, tmp_path / "shared-v2"


def engine(hub, root, *, collections=frozenset({"tasks", "activity"}), allowed=lambda: True):
    identity = StreamIdentity(
        profile_id="synthetic",
        device_id=hub.sync_service.device_id(),
        incarnation_id=("a" if hub.settings.data_dir.name == "one" else "b") * 32,
        collection="tasks",
    )
    return IncrementalSyncEngine(
        hub, root, identity, ObjectCodec(None), collections=collections, allowed=allowed
    )


def test_scope_checks_are_constant_work_until_committed_permission_changes(peers, monkeypatch):
    one, _, root = peers
    one.history_sync.configure("travel", True)
    sender = engine(one, root, collections=frozenset({"locations"}))
    original = one.history_sync.selected
    calls = []

    def selected():
        calls.append(True)
        return original()

    monkeypatch.setattr(one.history_sync, "selected", selected)
    assert all(sender.allowed() for _ in range(1000))
    assert len(calls) == 1
    # Even a direct committed SQLite settings update invalidates the guard.
    with one.database.session() as session:
        session.connection().exec_driver_sql(
            "UPDATE hub_settings SET value_json='false' WHERE key='sync.history.travel'"
        )
    assert not sender.allowed()
    one.history_sync.configure("travel", True)
    assert sender.allowed()
    with pytest.raises(RuntimeError), one.database.session() as session:
        session.connection().exec_driver_sql(
            "UPDATE hub_settings SET value_json='false' WHERE key='sync.history.travel'"
        )
        raise RuntimeError("synthetic rollback")
    assert sender.allowed()


def test_two_native_databases_incremental_completion_and_no_echo(peers):
    one, two, root = peers
    first, second = engine(one, root), engine(two, root)
    task = one.task_repository.add(
        HubTask(
            title="Synthetic recurring",
            due_at=STAMP,
            recurrence=Recurrence(frequency="daily"),
            created_at=STAMP,
            updated_at=STAMP,
        )
    )
    assert not first.run().waiting
    received = second.run()
    assert received.applied == 1 and not received.waiting
    assert two.task_repository.get(task.task_id).title == task.title
    one.task_repository.complete(task.task_id, completed_at=STAMP)
    assert not first.run().waiting
    received = second.run()
    assert received.applied == 3 and not received.waiting
    assert two.task_repository.get(task.task_id).state == "completed"
    assert len(two.activity_repository.all()) == 1
    assert len(two.task_repository.list()) == 2
    unchanged = second.run()
    assert unchanged.applied == unchanged.published == 0
    assert unchanged.transferred_bytes < 20_000
    with two.database.session() as session:
        assert list(session.scalars(select(HubSyncV2ChangeRow))) == []
        assert list(session.scalars(select(HubSyncV2InboxRow))) == []
        assert len(list(session.scalars(select(HubSyncV2ReceiptRow)))) == 3


def test_preexisting_completed_baseline_waits_for_its_activity_and_successor(peers, monkeypatch):
    from personal_hub.sync.v2.contracts import ReceiveCursor
    from personal_hub.sync.v2.discovery import next_id
    from personal_hub.sync.v2.transport import ObjectMissing, SharedFolderObjectTransport

    one, two, root = peers
    first, second = engine(one, root), engine(two, root)
    task = one.task_repository.add(
        HubTask(
            title="Already completed recurring baseline",
            due_at=STAMP,
            recurrence=Recurrence(frequency="daily"),
            created_at=STAMP,
            updated_at=STAMP,
        )
    )
    one.task_repository.complete(task.task_id, completed_at=STAMP)
    first.run()
    missing = next_id(ReceiveCursor(**first._identity("activity").model_dump()))
    original = SharedFolderObjectTransport.read

    def read(adapter, identifier, *, limit):
        if identifier == missing:
            raise ObjectMissing("Synthetic delayed Activity publication")
        return original(adapter, identifier, limit=limit)

    with monkeypatch.context() as patch:
        patch.setattr(SharedFolderObjectTransport, "read", read)
        second.run()
        assert two.task_repository.get(task.task_id) is None
        assert two.activity_repository.all() == []
    result = second.run()
    assert not result.waiting
    assert two.task_repository.get(task.task_id).state == "completed"
    assert len(two.task_repository.list()) == 2
    assert len(two.activity_repository.all()) == 1


def test_missing_family_member_exposes_none_of_the_completion(peers):
    one, two, root = peers
    first, second = engine(one, root), engine(two, root)
    task = one.task_repository.add(HubTask(title="Synthetic", created_at=STAMP, updated_at=STAMP))
    first.run()
    second.run()
    one.task_repository.complete(task.task_id, completed_at=STAMP)
    first.run()
    # Omit the Activity next-index from the receiver's transport view.
    from personal_hub.sync.v2.contracts import ReceiveCursor
    from personal_hub.sync.v2.discovery import next_id

    activity = first.identity.model_copy(update={"collection": "activity"})
    identifier = next_id(ReceiveCursor(**activity.model_dump()))
    index = root / "objects" / identifier[:2] / (identifier + ".object")
    original = index.read_bytes()
    index.unlink()
    waiting = second.run()
    assert waiting.applied == 0
    assert two.task_repository.get(task.task_id).state == "open"
    assert two.activity_repository.all() == []
    index.write_bytes(original)
    assert second.run().applied == 2
    assert two.task_repository.get(task.task_id).state == "completed"


def test_explicit_delete_does_not_depend_on_cloud_file_deletion(peers):
    one, two, root = peers
    first, second = engine(one, root), engine(two, root)
    task = one.task_repository.add(HubTask(title="Synthetic", created_at=STAMP, updated_at=STAMP))
    first.run()
    second.run()
    one.task_repository.delete(task.task_id)
    first.run()
    assert second.run().applied == 1
    assert two.task_repository.get(task.task_id) is None
    assert second.run().applied == 0


def test_concurrent_edits_retain_both_versions_and_explicit_resolution_converges(peers):
    from personal_hub.sync.v2.conflicts import list_conflicts, resolve_conflict

    one, two, root = peers
    first, second = engine(one, root), engine(two, root)
    task = one.task_repository.add(
        HubTask(title="Synthetic", notes="Original", created_at=STAMP, updated_at=STAMP)
    )
    first.run()
    second.run()
    one.task_repository.update(task.task_id, notes="Offline first")
    two.task_repository.update(task.task_id, notes="Offline second")
    first.run()
    second.run()
    first.run()
    conflicts = list_conflicts(one.database, "synthetic")
    assert len(conflicts) == 1
    _, identifier, heads = conflicts[0]
    assert {head.payload["notes"] for head in heads} == {"Offline first", "Offline second"}
    chosen = next(head for head in heads if head.payload["notes"] == "Offline first")
    resolve_conflict(
        one,
        first.identity,
        identifier,
        (chosen.device_id, chosen.incarnation_id, chosen.sequence),
        allowed=lambda: True,
    )
    assert list_conflicts(one.database, "synthetic") == ()
    first.run()
    second.run()
    assert list_conflicts(two.database, "synthetic") == ()
    assert two.task_repository.get(task.task_id).notes == "Offline first"


def test_source_history_is_received_without_granting_collection_and_revision_updates(peers):
    from datetime import timedelta

    from personal_hub.metrics.contracts import Measurement, MeasurementBatch, MetricSource

    one, two, root = peers
    for hub in (one, two):
        hub.history_sync.configure("metrics", True)
    selected = frozenset({"metric_definitions", "metric_sources", "measurements"})
    first, second = engine(one, root, collections=selected), engine(two, root, collections=selected)
    one.metrics_repository.enroll(
        MetricSource(source_id="synthetic-phone", name="Synthetic phone", metric_ids=("steps",))
    )
    reading = Measurement(
        record_id="steps:UTC:2026-12-30",
        metric_id="steps",
        revision=1,
        value=10,
        unit="count",
        start=STAMP,
        end=STAMP + timedelta(days=1),
        timezone="UTC",
        reporting_date=STAMP.date(),
    )
    one.metrics_repository.ingest(MeasurementBatch(source_id="synthetic-phone", records=(reading,)))
    first.run()
    received = second.run()
    assert not received.waiting and received.applied > 0
    source = two.metrics_repository.source("synthetic-phone")
    assert source.history_only is True
    assert source.last_received_at is None
    revised = reading.model_copy(update={"revision": 2, "value": 20})
    one.metrics_repository.ingest(MeasurementBatch(source_id="synthetic-phone", records=(revised,)))
    assert not first.run().waiting
    assert second.run().applied == 1


def test_edit_during_download_keeps_its_capture_time_parents(peers, monkeypatch):
    from personal_hub.sync.v2.conflicts import list_conflicts
    from personal_hub.sync.v2.transport import SharedFolderObjectTransport

    one, two, root = peers
    first, second = engine(one, root), engine(two, root)
    task = one.task_repository.add(
        HubTask(title="Synthetic", notes="Original", created_at=STAMP, updated_at=STAMP)
    )
    first.run()
    second.run()
    one.task_repository.update(task.task_id, notes="Remote edit")
    first.run()
    original_read = SharedFolderObjectTransport.read
    edited = False

    def read(adapter, identifier, *, limit):
        nonlocal edited
        content = original_read(adapter, identifier, limit=limit)
        if not edited and adapter.root.name == "objects":
            edited = True
            two.task_repository.update(task.task_id, notes="Edit while downloading")
        return content

    monkeypatch.setattr(SharedFolderObjectTransport, "read", read)
    second.run()
    assert edited
    second.run()
    conflicts = list_conflicts(two.database, "synthetic")
    assert len(conflicts) == 1
    assert {head.payload["notes"] for head in conflicts[0][2]} == {
        "Remote edit",
        "Edit while downloading",
    }


def test_queued_sequential_local_edits_do_not_create_false_concurrent_branches(peers):
    from personal_hub.sync.v2.conflicts import list_conflicts

    one, two, root = peers
    first, second = engine(one, root), engine(two, root)
    task = one.task_repository.add(HubTask(title="Synthetic", created_at=STAMP, updated_at=STAMP))
    first.run()
    second.run()
    one.task_repository.update(task.task_id, notes="First local revision")
    one.task_repository.update(task.task_id, notes="Second local revision")
    first.run()
    second.run()
    assert list_conflicts(one.database, "synthetic") == ()
    assert list_conflicts(two.database, "synthetic") == ()
    assert two.task_repository.get(task.task_id).notes == "Second local revision"


def test_explicit_restore_replays_retained_original_after_shared_suppression(peers):
    from datetime import timedelta

    from personal_hub.metrics.contracts import Measurement, MeasurementBatch, MetricSource
    from personal_hub.sync.history import identity
    from personal_hub.sync.v2.conflicts import restore_retained_history

    one, two, root = peers
    for hub in (one, two):
        hub.history_sync.configure("metrics", True)
    selected = frozenset({"metric_definitions", "metric_sources", "measurements"})
    first, second = engine(one, root, collections=selected), engine(two, root, collections=selected)
    one.metrics_repository.enroll(
        MetricSource(source_id="synthetic-phone", name="Synthetic", metric_ids=("steps",))
    )
    reading = Measurement(
        record_id="steps:UTC:2026-12-30",
        metric_id="steps",
        revision=1,
        value=12,
        unit="count",
        start=STAMP,
        end=STAMP + timedelta(days=1),
        timezone="UTC",
        reporting_date=STAMP.date(),
    )
    one.metrics_repository.ingest(MeasurementBatch(source_id="synthetic-phone", records=(reading,)))
    first.run()
    second.run()
    one.metrics_repository.delete_history(source_id="synthetic-phone", apply=True)
    first.run()
    second.run()
    assert two.metrics_repository.records("steps", "synthetic-phone") == []
    restored = restore_retained_history(
        one,
        first._identity("measurements"),
        identity("measurements", ("synthetic-phone", reading.record_id)),
        allowed=lambda: True,
    )
    assert restored.kind == "restore" and restored.parents
    first.run()
    second.run()
    assert two.metrics_repository.records("steps", "synthetic-phone")[0][1].value == 12


def test_offline_recurring_completions_correct_duplicate_facts_and_remote_undo_can_repeat(peers):
    from datetime import timedelta

    from personal_hub.logging.contracts import LogFilter

    one, two, root = peers
    first, second = engine(one, root), engine(two, root)
    task = one.task_repository.add(
        HubTask(
            title="Concurrent recurring synthetic",
            due_at=STAMP,
            recurrence=Recurrence(frequency="daily"),
            created_at=STAMP,
            updated_at=STAMP,
        )
    )
    first.run()
    second.run()
    one.task_repository.complete(task.task_id, completed_at=STAMP + timedelta(seconds=1))
    two.task_repository.complete(task.task_id, completed_at=STAMP + timedelta(seconds=2))
    assert (
        one.task_repository.next_occurrence(task.task_id).task_id
        == two.task_repository.next_occurrence(task.task_id).task_id
    )
    for _ in range(3):
        assert not first.run().waiting
        assert not second.run().waiting
    for hub in (one, two):
        assert len(hub.task_repository.list()) == 2
        assert len(hub.activity_repository.list()) == 1
        assert len(hub.activity_repository.list(LogFilter(include_undone=True))) == 2
    one.task_repository.undo(task.task_id, at=STAMP + timedelta(seconds=3))
    first.run()
    second.run()
    assert two.task_repository.get(task.task_id).state == "open"
    assert two.task_repository.next_occurrence(task.task_id) is None
    two.task_repository.complete(task.task_id, completed_at=STAMP + timedelta(seconds=4))
    assert two.task_repository.next_occurrence(task.task_id) is not None
    for _ in range(2):
        assert not second.run().waiting
        assert not first.run().waiting
    assert len(one.task_repository.list()) == len(two.task_repository.list()) == 2
    assert len(one.activity_repository.list()) == len(two.activity_repository.list()) == 1
