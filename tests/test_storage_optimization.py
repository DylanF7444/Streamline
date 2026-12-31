"""Storage changes preserve records, recovery copies and sync deletion semantics."""

from __future__ import annotations

import gzip
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select

from personal_hub.config import HubSettings
from personal_hub.contracts import AuditEvent
from personal_hub.controller import HubController
from personal_hub.messages import MessageQuery, MessageSourceConfig
from personal_hub.storage import archives
from personal_hub.storage.database import HubDatabase, HubHistorySyncRow
from personal_hub.storage.repositories import AuditRepository, SettingsRepository

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


@pytest.fixture
def hub(tmp_path):
    settings = HubSettings(profile="testing", data_dir=tmp_path / "hub")
    database = HubDatabase(settings.database_path)
    database.migrate()
    controller = HubController(settings=settings, database=database)
    try:
        yield controller
    finally:
        controller.close()
        database.close()


def table_contents(path):
    with closing(sqlite3.connect(path)) as connection:
        names = connection.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()
        return {
            name: sorted(connection.execute(f'SELECT * FROM "{name}"').fetchall(), key=repr)
            for (name,) in names
        }


def make_legacy_history(database):
    """Build the actual schema-24 rowid layout, with active and deleted metadata."""
    with database.session() as session:
        for deleted in (False, True):
            session.add(
                HubHistorySyncRow(
                    collection="app_usage",
                    record_id=("a" if deleted else "b") * 64,
                    origin="original-device",
                    digest="c" * 64,
                    key_json='["original-session"]' if not deleted else '["deleted-session"]',
                    declared_json='["steps"]',
                    updated_at=NOW.replace(tzinfo=None),
                    restored_at=(NOW - timedelta(days=1)).replace(tzinfo=None),
                    deleted=deleted,
                )
            )
    database.engine.dispose()
    with closing(sqlite3.connect(database.path)) as connection, connection:
        ddl = connection.execute(
            "SELECT sql FROM sqlite_schema WHERE name='hub_history_sync'"
        ).fetchone()[0]
        connection.execute("ALTER TABLE hub_history_sync RENAME TO old_history")
        connection.execute(ddl.replace("WITHOUT ROWID", ""))
        connection.execute("INSERT INTO hub_history_sync SELECT * FROM old_history")
        connection.execute("DROP TABLE old_history")
        connection.execute("UPDATE hub_schema_migrations SET version=24")


@pytest.mark.parametrize("suffix", [".db", ".sqlite", ".db.gz", ".sqlite.gz"])
def test_raw_and_compressed_online_backup_restore_all_rows(hub, tmp_path, suffix):
    hub.create_task(title="Keep me through restore")
    hub.settings_repository.set("test_preference", True)
    backup = hub.backup_database(tmp_path / ("backup" + suffix))
    expected = table_contents(hub.database.path)
    if suffix.endswith(".gz"):
        assert backup.read_bytes()[:2] == b"\x1f\x8b"
        with archives.expanded_backup(backup, tmp_path) as expanded:
            assert table_contents(expanded) == expected
    hub.create_task(title="Only after backup")
    hub.settings_repository.set("test_preference", False)
    # Database restore preserves all stored rows; controller restore deliberately
    # adjusts recorder/device settings, tested separately by existing regressions.
    hub.database.restore(backup)
    assert table_contents(hub.database.path) == expected
    assert hub.database.integrity_check()


def test_default_backup_is_compressed_and_unique(hub):
    first, second = hub.backup_database(), hub.backup_database()
    assert first != second
    assert first.name.endswith(".sqlite.gz")
    assert second.name.endswith(".sqlite.gz")
    hub.restore_database(first)
    assert hub.database.integrity_check()


def test_legacy_raw_sqlite_with_gzip_filename_remains_restorable(hub, tmp_path):
    hub.settings_repository.set("test_legacy_backup", True)
    raw = hub.backup_database(tmp_path / "raw.db")
    legacy = tmp_path / "legacy-name.db.gz"
    legacy.write_bytes(raw.read_bytes())
    hub.settings_repository.set("test_legacy_backup", False)
    hub.database.restore(legacy)
    assert hub.settings_repository.get("test_legacy_backup") is True


def test_headless_maintenance_uses_instance_lock_and_closes_container(hub, monkeypatch, capsys):
    from personal_hub import app

    calls = []

    def build(settings, *, acquire_instance_lock):
        calls.append((settings.data_dir, acquire_instance_lock))
        return SimpleNamespace(controller=hub, close=lambda: calls.append("closed"))

    monkeypatch.setattr(app, "build_hub_container", build)
    monkeypatch.setattr(app, "_run_desktop", lambda *_: pytest.fail("headless mode opened Qt"))
    assert app.main(["--data-dir", str(hub.settings.data_dir), "--optimize-storage"]) == 0
    assert calls == [(hub.settings.data_dir, True), "closed"]
    assert '"bytes_saved"' in capsys.readouterr().out


def test_compression_flush_failure_keeps_old_backup(hub, tmp_path, monkeypatch):
    target = hub.backup_database(tmp_path / "existing.db.gz")
    before = target.read_bytes()

    def fail(_descriptor):
        raise OSError("synthetic durable-write failure")

    monkeypatch.setattr(archives.os, "fsync", fail)
    with pytest.raises(OSError):
        hub.backup_database(target)
    assert target.read_bytes() == before
    assert not list(tmp_path.glob(".personal-hub-*"))


@pytest.mark.parametrize(
    "kind", ["truncated", "checksum", "deflate", "not_sqlite", "not_gzip", "oversized"]
)
def test_bad_archives_leave_active_records_and_destination_untouched(
    hub, tmp_path, monkeypatch, kind
):
    task = hub.create_task(title="Must survive failed restore")
    expected = table_contents(hub.database.path)
    good = hub.backup_database(tmp_path / "good.db.gz").read_bytes()
    if kind == "truncated":
        content = good[:-6]
    elif kind == "checksum":
        content = good[:-8] + bytes([good[-8] ^ 255]) + good[-7:]
    elif kind == "deflate":
        content = good[:10] + b"\xff" * 20 + good[-8:]
    elif kind == "not_sqlite":
        content = gzip.compress(b"not a database")
    elif kind == "not_gzip":
        content = b"not gzip"
    else:
        content = good
        monkeypatch.setattr(archives, "MAX_EXPANDED_BACKUP_BYTES", 1024)
    bad = tmp_path / "bad.db.gz"
    bad.write_bytes(content)
    with pytest.raises(ValueError):
        hub.database.restore(bad)
    assert table_contents(hub.database.path) == expected
    assert hub.get_task(task.task_id) == task
    assert not list(hub.database.path.parent.glob(".personal-hub-expand-*"))
    assert hub.database.integrity_check()


def test_archive_publication_failure_keeps_existing_backup_and_cleans_temporary_files(
    hub, tmp_path, monkeypatch
):
    original = hub.backup_database(tmp_path / "original.db")
    before = original.read_bytes()

    def fail(*_args):
        raise OSError("synthetic full disk")

    monkeypatch.setattr("personal_hub.storage.database.os.link", fail)
    with pytest.raises(OSError):
        hub.database.archive_backup(original)
    assert original.read_bytes() == before
    assert not original.with_name(original.name + ".gz").exists()
    assert not list(tmp_path.glob(".personal-hub-*"))


def test_archive_never_replaces_different_recovery_copy(hub, tmp_path):
    original = hub.backup_database(tmp_path / "original.db")
    archive = original.with_name(original.name + ".gz")
    archive.write_bytes(gzip.compress(b"different recovery copy"))
    previous = original.read_bytes(), archive.read_bytes()
    with pytest.raises(ValueError):
        hub.database.archive_backup(original)
    assert (original.read_bytes(), archive.read_bytes()) == previous


def test_optimize_archives_backups_preserves_every_record_and_is_repeatable(hub):
    hub.create_task(title="Preserved during optimization")
    backup = hub.backup_database(hub.settings.backups_dir / "retained.db")
    before_backup = backup.read_bytes()
    invalid = hub.settings.backups_dir / "unrecognized.db"
    invalid.write_bytes(b"retain this invalid recovery file")
    expected = table_contents(hub.database.path)
    result = hub.optimize_storage()
    assert result.archived_backups == 1 and result.retained_backups == 1
    assert result.bytes_saved > 0
    assert not backup.exists()
    assert gzip.decompress(backup.with_name(backup.name + ".gz").read_bytes()) == before_backup
    assert invalid.read_bytes() == b"retain this invalid recovery file"
    assert table_contents(hub.database.path) == expected
    assert hub.database.integrity_check()
    assert hub.optimize_storage().archived_backups == 0
    hub.create_task(title="Writes still work")
    assert len(hub.list_tasks()) == 2


def test_maintenance_does_not_overlap_sync_or_run_after_cancellation(hub):
    assert hub._sync_guard.acquire(False)
    try:
        with pytest.raises(ValueError, match="sync"):
            hub.optimize_storage()
    finally:
        hub._sync_guard.release()
    with pytest.raises(ValueError, match="stopped"):
        hub.optimize_storage(allowed=lambda: False)
    assert hub._sync_guard.acquire(False)
    hub._sync_guard.release()


def test_schema24_migration_preserves_metadata_and_old_compressed_restore(hub, tmp_path):
    make_legacy_history(hub.database)
    expected = table_contents(hub.database.path)["hub_history_sync"]
    old_backup = hub.backup_database(tmp_path / "schema24.db.gz")
    hub.database.migrate()
    hub.database.migrate()
    assert table_contents(hub.database.path)["hub_history_sync"] == expected
    with hub.database.engine.connect() as connection:
        assert (
            next(
                r
                for r in connection.exec_driver_sql("PRAGMA table_list")
                if r[1] == "hub_history_sync"
            )[4]
            == 1
        )
        assert (
            connection.exec_driver_sql("SELECT version FROM hub_schema_migrations").scalar()
            == hub.database.CURRENT_SCHEMA_VERSION
        )
    hub.database.restore(old_backup)
    assert table_contents(hub.database.path)["hub_history_sync"] == expected
    with hub.database.session() as session:
        assert len(session.scalars(select(HubHistorySyncRow)).all()) == 2
    assert hub.database.integrity_check()


def test_failed_schema_rebuild_rolls_back_original_table_and_version(hub):
    make_legacy_history(hub.database)
    before = table_contents(hub.database.path)

    def fail(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("ALTER TABLE hub_history_sync_compact RENAME"):
            raise RuntimeError("synthetic failure after original table drop")

    event.listen(hub.database.engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="synthetic"):
            hub.database.migrate()
    finally:
        event.remove(hub.database.engine, "before_cursor_execute", fail)
    assert table_contents(hub.database.path) == before
    assert hub.database.integrity_check()
    hub.database.migrate()


def test_compaction_serializes_writers(hub):
    entered, wrote = threading.Event(), threading.Event()

    def writer():
        entered.set()
        SettingsRepository(hub.database).set("test_concurrent_write", True)
        wrote.set()

    with hub.database.operation_lock:
        worker = threading.Thread(target=writer)
        worker.start()
        assert entered.wait(2)
        assert not wrote.is_set()
        hub.database.compact()
        assert not wrote.is_set()
    worker.join(2)
    assert wrote.is_set()
    assert hub.settings_repository.get("test_concurrent_write") is True
    assert hub.database.integrity_check()


def test_compaction_failure_releases_guards_and_retains_records(hub):
    hub.create_task(title="Retained after failed maintenance")
    before = table_contents(hub.database.path)

    def fail(_connection, _cursor, statement, _parameters, _context, _many):
        if statement == "VACUUM":
            raise RuntimeError("synthetic interrupted compaction")

    event.listen(hub.database.engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="synthetic"):
            hub.optimize_storage()
    finally:
        event.remove(hub.database.engine, "before_cursor_execute", fail)
    assert table_contents(hub.database.path) == before
    hub.optimize_storage()
    assert hub.database.integrity_check()


def test_changed_backup_is_never_removed(hub, tmp_path, monkeypatch):
    hub.settings_repository.set("test_changed_backup", True)
    original = hub.backup_database(tmp_path / "changing.db")
    compress = archives.compress_backup_file

    def change_after_compress(source, destination):
        compress(source, destination)
        with closing(sqlite3.connect(source)) as connection, connection:
            connection.execute("UPDATE hub_settings SET value_json='false'")

    monkeypatch.setattr("personal_hub.storage.database.compress_backup_file", change_after_compress)
    with pytest.raises(ValueError):
        hub.database.archive_backup(original)
    assert original.exists()


def test_automatic_sync_samples_success_but_keeps_explicit_actions(hub, tmp_path):
    hub.configure_sync(tmp_path / "shared")
    passphrase = "offline storage regression passphrase"
    hub.sync_now(passphrase, now=NOW, automatic=True)
    hub.create_task(title="Automatic sync still transfers changed records")
    hub.sync_now(passphrase, now=NOW + timedelta(minutes=1), automatic=True)
    assert len([e for e in hub.audit_events() if e.event_type == "sync.completed"]) == 1
    hub.sync_now(passphrase, now=NOW + timedelta(minutes=2))
    assert len([e for e in hub.audit_events() if e.event_type == "sync.completed"]) == 2
    hub.sync_now(passphrase, now=NOW + timedelta(hours=2), automatic=True)
    assert len([e for e in hub.audit_events() if e.event_type == "sync.completed"]) == 3


def test_audit_sampling_survives_restart_keeps_transitions_and_source_identity(hub):
    repository = AuditRepository(hub.database)
    first = AuditEvent(
        event_type="message.refresh",
        source_type="gmail",
        source_id="first",
        outcome="skipped",
        occurred_at=NOW,
        metadata={"state": "paused"},
    )
    assert repository.append_coalesced(first)
    assert not AuditRepository(hub.database).append_coalesced(
        first.model_copy(update={"audit_id": "repeat", "occurred_at": NOW + timedelta(minutes=59)})
    )
    assert repository.append_coalesced(
        first.model_copy(update={"audit_id": "hour", "occurred_at": NOW + timedelta(hours=1)})
    )
    assert repository.append_coalesced(
        first.model_copy(update={"audit_id": "other", "source_id": "second"})
    )
    assert repository.append_coalesced(
        first.model_copy(
            update={
                "audit_id": "recovery",
                "outcome": "succeeded",
                "metadata": {"state": "ready"},
                "occurred_at": NOW + timedelta(hours=1, minutes=1),
            }
        )
    )
    assert repository.append_coalesced(
        first.model_copy(
            update={"audit_id": "paused-again", "occurred_at": NOW + timedelta(hours=1, minutes=2)}
        )
    )
    assert repository.append_coalesced(
        first.model_copy(
            update={"audit_id": "clock-rollback", "occurred_at": NOW - timedelta(minutes=1)}
        )
    )
    assert len(repository.list()) == 6


@pytest.mark.asyncio
async def test_controller_paused_message_audits_are_skipped_and_explicit_checks_retained(hub):
    for source in ("first", "second"):
        hub.message_repository.add_source(
            MessageSourceConfig(
                source_id=source,
                provider="gmail",
                account_id="test-account",
                query=MessageQuery(folders=("INBOX",)),
                created_at=NOW,
                updated_at=NOW,
            )
        )
    hub.set_network_paused(True)
    await hub.refresh_messages(now=NOW)
    await hub.refresh_messages(now=NOW + timedelta(minutes=10))
    events = [e for e in hub.audit_events() if e.event_type == "message.refresh"]
    assert len(events) == 2
    assert all(e.outcome == "skipped" for e in events)
    await hub.refresh_messages(force=True, now=NOW + timedelta(minutes=11))
    assert len([e for e in hub.audit_events() if e.event_type == "message.refresh"]) == 4
