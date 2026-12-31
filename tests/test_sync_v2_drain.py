import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from personal_hub.storage.database import (
    HubDatabase,
    HubHistorySyncRow,
    HubSyncV2ChangeRow,
    HubSyncV2FamilyRow,
    HubSyncV2OperationRow,
)
from personal_hub.sync.v2.capture import configure_capture
from personal_hub.sync.v2.contracts import AtomicFamily, Operation, StreamIdentity
from personal_hub.sync.v2.drain import drain_one
from personal_hub.sync.v2.journal import SyncJournal
from personal_hub.tasks.contracts import HubTask, Recurrence
from personal_hub.tasks.repository import TaskRepository

STAMP = datetime(2026, 12, 30, tzinfo=UTC)
IDENTITY = StreamIdentity(
    profile_id="synthetic", device_id="a" * 32, incarnation_id="b" * 32, collection="tasks"
)


@pytest.fixture
def database(tmp_path):
    db = HubDatabase(tmp_path / "native.db")
    db.migrate()
    configure_capture(db, IDENTITY, frozenset({"tasks", "activity", "locations"}))
    yield db
    db.close()


def test_native_task_recurrence_and_activity_become_one_portable_family(database):
    repo = TaskRepository(database)
    task = repo.add(
        HubTask(
            title="Recurring synthetic",
            due_at=STAMP,
            recurrence=Recurrence(frequency="daily"),
            created_at=STAMP,
            updated_at=STAMP,
        )
    )
    journal = SyncJournal(database)
    assert drain_one(journal) == 1
    repo.complete(task.task_id, completed_at=STAMP)
    assert drain_one(journal) == 3
    assert drain_one(journal) == 0
    with database.session() as session:
        ops = [
            Operation.model_validate_json(r.operation_json)
            for r in session.scalars(
                select(HubSyncV2OperationRow).order_by(HubSyncV2OperationRow.sequence)
            )
        ]
        families = [
            AtomicFamily.model_validate_json(r.manifest_json)
            for r in session.scalars(select(HubSyncV2FamilyRow))
        ]
        assert len(families) == 2
        completion = next(f for f in families if len(f.members) == 2)
        completed = [op for op in ops if op.family_id == completion.family_id]
        assert len(completed) == 3
        assert sum(m.last_sequence - m.first_sequence + 1 for m in completion.members) == 3
        assert len({op.family_id for op in completed}) == 1
        assert all("occurrence_key" not in op.payload.get("occurrence", {}) for op in completed)
        assert list(session.scalars(select(HubSyncV2ChangeRow))) == []


def test_failed_projection_leaves_raw_images_and_sequences_unchanged(database):
    TaskRepository(database).add(HubTask(title="Synthetic", created_at=STAMP, updated_at=STAMP))
    with database.session() as session:
        row = session.scalar(select(HubSyncV2ChangeRow))
        value = json.loads(row.row_json)
        value["title"] = "x" * 241
        row.row_json = json.dumps(value)
    with pytest.raises(ValueError):
        drain_one(SyncJournal(database))
    with database.session() as session:
        assert len(list(session.scalars(select(HubSyncV2ChangeRow)))) == 1
        assert list(session.scalars(select(HubSyncV2OperationRow))) == []


def test_unknown_history_suppression_is_preserved_without_native_content(database):
    with database.session() as session:
        session.add(
            HubHistorySyncRow(
                collection="locations",
                record_id="c" * 64,
                origin="synthetic",
                key_json="[]",
                digest="",
                updated_at=STAMP,
                deleted=True,
            )
        )
    journal = SyncJournal(database)
    assert drain_one(journal) == 1
    identity = IDENTITY.model_copy(update={"collection": "locations"})
    operation = journal.pending_operations(identity)[0]
    assert operation.kind == "delete"
    assert operation.record_id == "c" * 64
    assert operation.payload is None


def test_maximum_native_calendar_import_spans_publications_as_one_atomic_family(database):
    from datetime import timedelta
    from uuid import uuid4

    from personal_hub.calendar.local import CalendarImportRepository, ImportedCalendarEvent
    from personal_hub.sync.v2.envelope import ObjectCodec

    configure_capture(database, IDENTITY, frozenset({"calendar_imports", "calendar_events"}))
    identifier = uuid4()
    events = tuple(
        ImportedCalendarEvent(
            import_id=identifier,
            stable_key=f"event-{n}",
            title="Synthetic event",
            starts_at=STAMP,
            ends_at=STAMP + timedelta(hours=1),
        )
        for n in range(5000)
    )
    CalendarImportRepository(database).replace_import(
        name="Synthetic 5,000-event import",
        source_format="csv",
        events=events,
        import_id=identifier,
    )
    journal = SyncJournal(database)
    assert drain_one(journal) == 5001
    with database.session() as session:
        family = AtomicFamily.model_validate_json(
            session.scalar(select(HubSyncV2FamilyRow)).manifest_json
        )
        assert sum(m.last_sequence - m.first_sequence + 1 for m in family.members) == 5001
    identity = IDENTITY.model_copy(update={"collection": "calendar_events"})
    journal.prepare_next(identity, ObjectCodec(None))
    assert journal.pending_operations(identity)
    assert drain_one(journal) == 0
