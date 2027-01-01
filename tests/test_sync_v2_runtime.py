from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.storage.database import HubSyncV2OperationRow
from personal_hub.sync.v2.contracts import Operation
from personal_hub.tasks.contracts import HubTask


def test_backed_up_upgrade_preserves_legacy_deletion_and_isolates_new_files(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "desktop")) as container:
        hub = container.controller
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        task = hub.task_repository.add(
            HubTask(title="Synthetic", created_at=datetime(2026, 12, 30, tzinfo=UTC))
        )
        hub.sync_now()
        hub.task_repository.delete(task.task_id)
        hub.sync_now()
        hub.upgrade_incremental_sync()
        for _ in range(32):
            if not hub.settings_repository.get("sync.v2.progress")["catch_up_pending"]:
                break
            hub.sync_now()
        assert hub.settings_repository.get("sync.v2.enabled") is True
        assert list(hub.settings.backups_dir.glob("before-sync-v2-*.sqlite.gz"))
        assert (tmp_path / "shared/.personal-hub-sync").is_dir()
        assert (tmp_path / "shared/.personal-hub-sync-v2/registry").is_dir()
        with hub.database.session() as session:
            operations = [
                Operation.model_validate_json(row.operation_json)
                for row in session.scalars(select(HubSyncV2OperationRow))
            ]
        assert any(
            op.collection == "tasks" and op.record_id == str(task.task_id) and op.kind == "delete"
            for op in operations
        )
        assert hub.task_repository.get(task.task_id) is None

        # Version 2 uses paged native capture, never legacy full-history export.
        def forbidden(*_args, **_kwargs):
            raise AssertionError("Legacy full archive export ran after upgrade")

        hub.history_sync.export = forbidden
        hub.sync_now()


def test_dense_native_upgrade_never_requires_a_legacy_full_export(tmp_path, monkeypatch):
    from uuid import UUID

    from sqlalchemy import func, insert

    from personal_hub.storage.database import HubTaskRow
    from personal_hub.sync.v2.backfill import backfill_one, start_backfill
    from personal_hub.sync.v2.engine import IncrementalSyncEngine, SliceResult
    from personal_hub.sync.v2.journal import SyncJournal

    with build_hub_container(HubSettings(data_dir=tmp_path / "dense")) as container:
        hub = container.controller
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        hub.task_repository.add(HubTask(title="Synthetic dense baseline"))
        with hub.database.session() as session:
            template = dict(session.execute(select(HubTaskRow.__table__)).mappings().one())
            for offset in range(0, 50_000, 1000):
                session.execute(
                    insert(HubTaskRow.__table__),
                    [
                        template | {"task_id": str(UUID(int=n + 1))}
                        for n in range(offset, offset + 1000)
                    ],
                )

        def forbidden(*_args, **_kwargs):
            raise AssertionError("Dense upgrade attempted a full native snapshot")

        monkeypatch.setattr(hub, "_build_sync_snapshot", forbidden)
        # Transport slicing has separate integration coverage; exercise migration
        # against the actual 50,001-row native database before its first slice.
        monkeypatch.setattr(
            IncrementalSyncEngine, "run", lambda _self, **_: SliceResult(pending=True)
        )
        hub.upgrade_incremental_sync()
        assert hub.settings_repository.get("sync.v2.enabled") is True
        start_backfill(hub.database, frozenset({"tasks"}))
        assert backfill_one(SyncJournal(hub.database), limit=2) == 2
        with hub.database.session() as session:
            assert session.scalar(select(func.count()).select_from(HubTaskRow)) == 50_001
            assert session.scalar(select(func.count()).select_from(HubSyncV2OperationRow)) == 2
        assert list(hub.settings.backups_dir.glob("before-paged-sync-migration-*.sqlite.gz"))


def test_automatic_recovery_checkpoints_are_due_once_a_day(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "desktop")) as container:
        hub = container.controller
        settings = hub.settings_repository
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        hub.sync_now()
        hub.upgrade_incremental_sync()
        for _ in range(32):
            if not settings.get("sync.v2.progress")["catch_up_pending"]:
                break
            hub.sync_now()
        for hours, due in ((23, False), (25, True)):
            settings.set("sync.v2.recovery_pending", False)
            settings.set(
                "sync.v2.recovery_completed_at",
                (datetime.now(UTC) - timedelta(hours=hours)).isoformat(),
            )
            hub.task_repository.add(HubTask(title=f"Synthetic {hours}"))
            hub.sync_now()
            assert settings.get("sync.v2.progress")["published_batches"]
            assert settings.get("sync.v2.recovery_pending") is due
