"""Native transaction atomicity, exact-byte restart/retry and independent progress."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from personal_hub.storage.database import (
    HubDatabase,
    HubSettingRow,
    HubSyncV2HeadRow,
    HubSyncV2OperationRow,
    HubSyncV2ReceiptRow,
    HubSyncV2StreamRow,
)
from personal_hub.sync.v2.contracts import MAX_SEQUENCE, RecordVersion, StreamIdentity
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.journal import JournalConflict, SyncJournal, stream_key
from personal_hub.sync.v2.publication import PublicationGap, load
from personal_hub.sync.v2.transport import LocalObjectTransport, SyncPaused

STAMP = datetime(2026, 12, 30, tzinfo=UTC)
IDENTITY = StreamIdentity(
    profile_id="synthetic", device_id="a" * 32, incarnation_id="b" * 32, collection="tasks"
)


@pytest.fixture
def database(tmp_path):
    db = HubDatabase(tmp_path / "native.db")
    db.migrate()
    yield db
    db.close()


def append(journal, session, n=1, identity=IDENTITY, **changes):
    args = dict(
        record_id=f"task-{n}", kind="upsert", updated_at=STAMP, payload={"title": f"Synthetic {n}"}
    )
    args.update(changes)
    return journal.append_in_session(session, identity, **args)


def native(session, operations):
    for op in operations:
        row = session.get(HubSettingRow, "synthetic.native." + op.record_id)
        if row is None:
            session.add(HubSettingRow(key="synthetic.native." + op.record_id, value_json='"saved"'))
        else:
            row.value_json = '"updated"'


def test_native_mutation_sequence_and_journal_roll_back_together(database):
    journal = SyncJournal(database)
    with pytest.raises(RuntimeError), database.session() as session:
        session.add(HubSettingRow(key="synthetic.native", value_json="true"))
        append(journal, session)
        raise RuntimeError("synthetic power loss before commit")
    with database.session() as session:
        assert session.get(HubSettingRow, "synthetic.native") is None
        assert session.scalar(select(func.count()).select_from(HubSyncV2OperationRow)) == 0
        assert session.get(HubSyncV2StreamRow, stream_key(IDENTITY)) is None
        assert append(journal, session).sequence == 1


def test_invalid_operation_does_not_consume_a_committed_sequence(database):
    journal = SyncJournal(database)
    with pytest.raises(ValueError), database.session() as session:
        append(journal, session, payload={"title": "x" * 20001})
    with database.session() as session:
        assert append(journal, session).sequence == 1


def test_counter_allocation_is_atomic_across_connections(database):
    other = HubDatabase(database.path)
    try:

        def create(n):
            db = database if n % 2 else other
            with db.session() as session:
                return append(SyncJournal(db), session, n).sequence

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(create, range(1, 21))) == list(range(1, 21))
    finally:
        other.close()


def test_exact_prepared_bytes_survive_close_reopen_and_do_not_wait_for_receipts(database, tmp_path):
    journal = SyncJournal(database)
    codec = ObjectCodec("synthetic journal password")
    with database.session() as session:
        append(journal, session)
    commit = journal.prepare_next(IDENTITY, codec)
    before = journal.prepared(commit)
    assert journal.cursor(IDENTITY, kind="prepared").last_sequence == 1
    assert journal.cursor(IDENTITY, kind="published").last_sequence == 0
    assert journal.cursor(IDENTITY).last_sequence == 0
    other = HubDatabase(database.path)
    try:
        reopened = SyncJournal(other)
        assert reopened.prepared(commit) == before
        transport = LocalObjectTransport(tmp_path / "folder", allowed=lambda: True)
        assert reopened.publish_next(IDENTITY, transport, codec, allowed=lambda: True) == commit
        assert reopened.cursor(IDENTITY, kind="published").last_sequence == 1
        assert reopened.cursor(IDENTITY).last_sequence == 0
        with other.session() as session:
            append(reopened, session, 2)
        assert reopened.prepare_next(IDENTITY, codec) is not None
    finally:
        other.close()


def test_failed_publication_retries_exact_outbox_without_advancing_progress(database, tmp_path):
    journal = SyncJournal(database)
    codec = ObjectCodec(None)
    with database.session() as session:
        append(journal, session)
    commit = journal.prepare_next(IDENTITY, codec)
    prepared = journal.prepared(commit)

    class Interrupted(LocalObjectTransport):
        def create(self, object_id, content):
            if object_id == commit:
                raise RuntimeError("synthetic interruption")
            return super().create(object_id, content)

    with pytest.raises(RuntimeError):
        journal.publish_next(
            IDENTITY,
            Interrupted(tmp_path / "folder", allowed=lambda: True),
            codec,
            allowed=lambda: True,
        )
    assert journal.cursor(IDENTITY, kind="published").last_sequence == 0
    assert journal.prepared(commit) == prepared
    assert (
        journal.publish_next(
            IDENTITY,
            LocalObjectTransport(tmp_path / "folder", allowed=lambda: True),
            codec,
            allowed=lambda: True,
        )
        == commit
    )


def test_pause_after_commit_publication_retries_without_reencrypting(database, tmp_path):
    journal = SyncJournal(database)
    codec = ObjectCodec("synthetic journal password")
    gate = [True]
    with database.session() as session:
        append(journal, session)
    commit = journal.prepare_next(IDENTITY, codec)
    prepared = journal.prepared(commit)

    class Paused(LocalObjectTransport):
        def read(self, object_id, *, limit):
            data = super().read(object_id, limit=limit)
            if object_id == commit:
                gate[0] = False
            return data

    with pytest.raises(SyncPaused):
        journal.publish_next(
            IDENTITY,
            Paused(tmp_path / "folder", allowed=lambda: True),
            codec,
            allowed=lambda: gate[0],
        )
    assert journal.cursor(IDENTITY, kind="published").last_sequence == 0
    gate[0] = True
    assert (
        journal.publish_next(
            IDENTITY,
            LocalObjectTransport(tmp_path / "folder", allowed=lambda: True),
            codec,
            allowed=lambda: True,
        )
        == commit
    )
    assert journal.prepared(commit) == prepared


def test_receive_native_state_receipts_and_cursor_commit_atomically(database, tmp_path):
    sender = SyncJournal(database)
    codec = ObjectCodec(None)
    with database.session() as session:
        append(sender, session)
        append(sender, session, 2)
    commit = sender.prepare_next(IDENTITY, codec)
    transport = LocalObjectTransport(tmp_path / "folder", allowed=lambda: True)
    sender.publish_next(IDENTITY, transport, codec, allowed=lambda: True)
    receiver_db = HubDatabase(tmp_path / "receiver.db")
    receiver_db.migrate()
    receiver = SyncJournal(receiver_db)
    try:
        received = load(commit, transport, codec, receiver.cursor(IDENTITY))

        def failure(session, operations):
            native(session, operations)
            raise RuntimeError("synthetic failed domain apply")

        with pytest.raises(RuntimeError), receiver_db.session() as session:
            receiver.apply_in_session(session, received, failure)
        assert receiver.cursor(IDENTITY).last_sequence == 0
        with receiver_db.session() as session:
            assert session.get(HubSettingRow, "synthetic.native.task-1") is None
            assert session.get(HubSyncV2ReceiptRow, commit) is None
        with receiver_db.session() as session:
            assert receiver.apply_in_session(session, received, native) == 2
        with receiver_db.session() as session:
            assert (
                receiver.apply_in_session(
                    session, received, lambda *_: pytest.fail("duplicate native apply")
                )
                == 0
            )
            assert session.get(HubSettingRow, "synthetic.native.task-1") is not None
        assert receiver.cursor(IDENTITY).last_sequence == 2
        assert receiver.pending_operations(IDENTITY) == ()
        assert receiver.cursor(IDENTITY, kind="published").last_sequence == 0
    finally:
        receiver_db.close()


def test_new_edit_parents_received_version_without_reoriginating_observation(database, tmp_path):
    journal = SyncJournal(database)
    with database.session() as session:
        first = append(journal, session)
        second = append(journal, session, payload={"title": "second"})
    assert second.parents == (
        RecordVersion(
            device_id=IDENTITY.device_id,
            incarnation_id=IDENTITY.incarnation_id,
            sequence=first.sequence,
        ),
    )
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(HubSyncV2HeadRow)) == 1


def test_missing_parent_is_not_applied_or_acknowledged(database, tmp_path):
    journal = SyncJournal(database)
    codec = ObjectCodec(None)
    parent = RecordVersion(device_id="c" * 32, incarnation_id="d" * 32, sequence=1)
    with database.session() as session:
        append(journal, session, parents=(parent,))
    commit = journal.prepare_next(IDENTITY, codec)
    transport = LocalObjectTransport(tmp_path / "folder", allowed=lambda: True)
    journal.publish_next(IDENTITY, transport, codec, allowed=lambda: True)
    receiver_db = HubDatabase(tmp_path / "receiver.db")
    receiver_db.migrate()
    receiver = SyncJournal(receiver_db)
    try:
        received = load(commit, transport, codec, receiver.cursor(IDENTITY))
        with pytest.raises(PublicationGap), receiver_db.session() as session:
            receiver.apply_in_session(session, received, lambda *_: pytest.fail("must not apply"))
        assert receiver.cursor(IDENTITY).last_sequence == 0
    finally:
        receiver_db.close()


def test_known_receipt_rejects_changed_content(database, tmp_path):
    sender = SyncJournal(database)
    codec = ObjectCodec(None)
    with database.session() as session:
        append(sender, session)
    commit = sender.prepare_next(IDENTITY, codec)
    transport = LocalObjectTransport(tmp_path / "folder", allowed=lambda: True)
    sender.publish_next(IDENTITY, transport, codec, allowed=lambda: True)
    other = HubDatabase(tmp_path / "receiver.db")
    other.migrate()
    journal = SyncJournal(other)
    try:
        loaded = load(commit, transport, codec, journal.cursor(IDENTITY))
        with other.session() as session:
            journal.apply_in_session(session, loaded, native)
        forged = replace(
            loaded,
            operations=(loaded.operations[0].model_copy(update={"payload": {"title": "changed"}}),),
        )
        with pytest.raises(JournalConflict), other.session() as session:
            journal.apply_in_session(session, forged, native)
    finally:
        other.close()


def test_writer_sequence_exhaustion_does_not_wrap_or_replace(database):
    journal = SyncJournal(database)
    with database.session() as session:
        append(journal, session)
        session.get(HubSyncV2StreamRow, stream_key(IDENTITY)).local_sequence = MAX_SEQUENCE
    with pytest.raises(JournalConflict), database.session() as session:
        append(journal, session, 2)


def test_backup_restore_preserves_pending_outbox_bytes(database, tmp_path):
    journal = SyncJournal(database)
    codec = ObjectCodec("synthetic journal password")
    with database.session() as session:
        append(journal, session)
    commit = journal.prepare_next(IDENTITY, codec)
    expected = journal.prepared(commit)
    backup = database.backup(tmp_path / "backup.db.gz")
    with database.session() as session:
        append(journal, session, 2)
    database.restore(backup)
    assert SyncJournal(database).prepared(commit) == expected
    assert database.integrity_check()
