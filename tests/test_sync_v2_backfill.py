from datetime import UTC, datetime

from personal_hub.storage.database import HubDatabase
from personal_hub.sync.v2.backfill import backfill_one, start_backfill
from personal_hub.sync.v2.capture import configure_capture
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.drain import drain_one
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.journal import SyncJournal
from personal_hub.tasks.contracts import HubTask
from personal_hub.tasks.repository import TaskRepository

IDENTITY = StreamIdentity(
    profile_id="synthetic", device_id="a" * 32, incarnation_id="b" * 32, collection="tasks"
)
STAMP = datetime(2026, 12, 30, tzinfo=UTC)


def test_private_snapshot_fixed_boundary_resume_and_later_edits(tmp_path):
    db = HubDatabase(tmp_path / "native.db")
    db.migrate()
    try:
        repo = TaskRepository(db)
        for n in range(5):
            repo.add(HubTask(title=f"Synthetic {n}", created_at=STAMP, updated_at=STAMP))
        configure_capture(db, IDENTITY, frozenset({"tasks"}))
        start_backfill(db, frozenset({"tasks"}))
        journal = SyncJournal(db)
        assert backfill_one(journal, limit=2) == 2
        repo.add(HubTask(title="After boundary", created_at=STAMP, updated_at=STAMP))
        assert drain_one(journal) == 0
        other = HubDatabase(db.path)
        try:
            other.migrate()
            resumed = SyncJournal(other)
            while backfill_one(resumed, limit=2):
                pass
            assert len(resumed.pending_operations(IDENTITY)) == 5
            assert drain_one(resumed) == 1
            resumed.prepare_next(IDENTITY, ObjectCodec(None))
            assert len(resumed.pending_operations(IDENTITY)) == 1
            assert not list((tmp_path / "sync-v2-private-staging").glob("*.db"))
        finally:
            other.close()
    finally:
        db.close()
