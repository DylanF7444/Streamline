"""Exercise native repositories, transaction grouping and the capture privacy boundary."""

import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, select

from personal_hub.storage.database import (
    HubDatabase,
    HubSettingRow,
    HubSyncV2ChangeRow,
    HubSyncV2ControlRow,
    HubTaskRow,
)
from personal_hub.sync.v2.capture import configure_capture
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.tasks.contracts import HubTask
from personal_hub.tasks.repository import TaskRepository

IDENTITY = StreamIdentity(
    profile_id="synthetic", device_id="a" * 32, incarnation_id="b" * 32, collection="tasks"
)
STAMP = datetime(2026, 12, 30, tzinfo=UTC)


@pytest.fixture
def database(tmp_path):
    db = HubDatabase(tmp_path / "native.db")
    db.migrate()
    yield db
    db.close()


def changes(database):
    with database.session() as session:
        return list(session.scalars(select(HubSyncV2ChangeRow).order_by(HubSyncV2ChangeRow.id)))


def test_capture_is_disabled_for_existing_v1_databases(database):
    TaskRepository(database).add(HubTask(title="Synthetic", created_at=STAMP, updated_at=STAMP))
    assert changes(database) == []


def test_real_completion_and_activity_have_one_transaction_family(database):
    configure_capture(database, IDENTITY, frozenset({"tasks", "activity"}))
    repo = TaskRepository(database)
    task = repo.add(HubTask(title="Synthetic", created_at=STAMP, updated_at=STAMP))
    before = len(changes(database))
    repo.complete(task.task_id, completed_at=STAMP)
    captured = changes(database)[before:]
    assert {r.collection for r in captured} == {"tasks", "activity"}
    assert len({r.transaction_id for r in captured}) == 1
    assert changes(database)[0].transaction_id != captured[0].transaction_id
    with database.session() as session:
        assert session.get(HubSyncV2ControlRow, 1).transaction_id is None


def test_native_and_capture_rollback_together(database):
    configure_capture(database, IDENTITY, frozenset({"tasks"}))
    with pytest.raises(RuntimeError), database.atomic_session():
        TaskRepository(database).add(HubTask(title="Synthetic", created_at=STAMP, updated_at=STAMP))
        raise RuntimeError("synthetic crash")
    assert changes(database) == []
    with database.session() as session:
        assert list(session.scalars(select(HubTaskRow))) == []


def test_import_suppression_is_atomic_and_does_not_suppress_later_local_edits(database):
    configure_capture(database, IDENTITY, frozenset({"tasks"}))
    repo = TaskRepository(database)
    with database.atomic_session(suppress_sync_capture=True):
        repo.add(HubTask(title="Imported", created_at=STAMP, updated_at=STAMP))
    assert changes(database) == []
    repo.add(HubTask(title="Local", created_at=STAMP, updated_at=STAMP))
    assert len(changes(database)) == 1
    with pytest.raises(RuntimeError), database.atomic_session(suppress_sync_capture=True):
        repo.add(HubTask(title="Failed import", created_at=STAMP, updated_at=STAMP))
        raise RuntimeError("synthetic failure")
    repo.add(HubTask(title="Local again", created_at=STAMP, updated_at=STAMP))
    assert len(changes(database)) == 2


def test_only_allowlisted_settings_are_captured(database):
    configure_capture(database, IDENTITY, frozenset({"settings"}))
    with database.session() as session:
        for key in ("ui_theme", "sync.passphrase", "calendar.private_url", "sync.device_id"):
            session.add(HubSettingRow(key=key, value_json='"synthetic"'))
    captured = changes(database)
    assert len(captured) == 1
    assert json.loads(captured[0].key_json) == ["ui_theme"]
    assert all("private" not in r.row_json for r in captured)


def test_revoke_removes_pending_images_and_stops_new_capture(database):
    configure_capture(database, IDENTITY, frozenset({"tasks"}))
    repo = TaskRepository(database)
    repo.add(HubTask(title="Before revoke", created_at=STAMP, updated_at=STAMP))
    configure_capture(database, IDENTITY, frozenset())
    repo.add(HubTask(title="After revoke", created_at=STAMP, updated_at=STAMP))
    assert changes(database) == []


def test_bulk_delete_captures_explicit_tombstone_image(database):
    configure_capture(database, IDENTITY, frozenset({"tasks"}))
    repo = TaskRepository(database)
    task = repo.add(HubTask(title="Delete", created_at=STAMP, updated_at=STAMP))
    with database.session() as session:
        session.execute(delete(HubTaskRow).where(HubTaskRow.task_id == str(task.task_id)))
    assert [r.action for r in changes(database)] == ["insert", "delete"]
    assert json.loads(changes(database)[-1].row_json)["title"] == "Delete"


def test_reopen_preserves_capture_and_new_transaction_family(database):
    configure_capture(database, IDENTITY, frozenset({"tasks"}))
    TaskRepository(database).add(HubTask(title="Before", created_at=STAMP, updated_at=STAMP))
    other = HubDatabase(database.path)
    try:
        other.migrate()
        TaskRepository(other).add(HubTask(title="After", created_at=STAMP, updated_at=STAMP))
        assert len({r.transaction_id for r in changes(database)}) == 2
    finally:
        other.close()
