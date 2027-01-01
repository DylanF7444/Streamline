import shutil
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine, SliceComplete
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.recovery import RecoveryReader, create_checkpoint, publish_checkpoint
from personal_hub.tasks.contracts import HubTask, Recurrence


def engine(hub, root):
    identity = StreamIdentity(
        profile_id="synthetic-recovery",
        device_id=hub.sync_service.device_id(),
        incarnation_id=("a" if hub.settings.data_dir.name == "one" else "b") * 32,
        collection="tasks",
    )
    return IncrementalSyncEngine(
        hub,
        root,
        identity,
        ObjectCodec(None),
        collections=frozenset({"tasks", "activity"}),
        allowed=lambda: True,
    )


@pytest.mark.parametrize("damage_old_copy", [False, True])
def test_new_checkpoints_reuse_verified_originals_and_repair_damaged_copies_without_overwrite(
    tmp_path, damage_old_copy
):
    root = tmp_path / "shared"
    with build_hub_container(HubSettings(data_dir=tmp_path / "one")) as container:
        hub = container.controller
        first = hub.task_repository.add(HubTask(title="First original"))
        sender = engine(hub, root)
        sender.run()
        original = create_checkpoint(
            hub.database, sender.identity, sender.codec, collections=sender.collections
        )
        publish_checkpoint(hub.database, original, root, sender.codec, allowed=lambda: True)
        old_files = {
            path: path.read_bytes()
            for path in (root / "recovery" / original).glob("archive-*/*/*.object")
        }
        if damage_old_copy:
            damaged = next(iter(old_files))
            damaged.write_bytes(b"synthetic corrupt immutable original")
        second = hub.task_repository.add(HubTask(title="Later original"))
        sender.run()
        latest = create_checkpoint(
            hub.database, sender.identity, sender.codec, collections=sender.collections
        )
        assert latest != original
        assert publish_checkpoint(hub.database, latest, root, sender.codec, allowed=lambda: True)
        from sqlalchemy import select

        from personal_hub.storage.database import HubSyncV2CheckpointItemRow, HubSyncV2CheckpointRow
        from personal_hub.sync.v2.recovery import RecoveryManifest

        with hub.database.session() as session:
            reused = list(
                session.scalars(
                    select(HubSyncV2CheckpointItemRow.archive_checkpoint_id).where(
                        HubSyncV2CheckpointItemRow.checkpoint_id == latest
                    )
                )
            )
            assert original in reused
            manifest = RecoveryManifest.model_validate_json(
                session.get(HubSyncV2CheckpointRow, latest).manifest_json
            )
        new_files = list((root / "recovery" / latest).glob("archive-*/*/*.object"))
        assert len(new_files) < len(old_files) + 3 + int(damage_old_copy)
        for path, content in old_files.items():
            assert path.read_bytes() == (
                b"synthetic corrupt immutable original"
                if damage_old_copy and path == damaged
                else content
            )
        # Replay is pinned to the newest sealed root. Its hash-checked original
        # references can reuse older archive directories without older catalogs.
        for target in (root / "objects").glob("*/*.object"):
            target.unlink()
        with build_hub_container(HubSettings(data_dir=tmp_path / "staging")) as staged:
            receiving = engine(staged.controller, root)
            result = receiving.run_checkpoint(manifest)
            assert not result.waiting and not result.pending
            assert staged.task_repository.get(first.task_id).title == first.title
            assert staged.task_repository.get(second.task_id).title == second.title


def test_later_checkpoints_share_one_archive_and_add_few_folders(tmp_path):
    from sqlalchemy import func, select

    from personal_hub.storage.database import HubSyncV2CheckpointRow, HubSyncV2ReplicaObjectRow
    from personal_hub.sync.v2.recovery import RecoveryManifest
    from personal_hub.sync.v2.storage_budget import inspect_storage

    root = tmp_path / "shared"

    def folders():
        return {path for path in (root / "recovery").rglob("*") if path.is_dir()}

    with build_hub_container(HubSettings(data_dir=tmp_path / "one")) as container:
        hub = container.controller
        sender = engine(hub, root)

        def save(title):
            hub.task_repository.add(HubTask(title=title))
            sender.run()
            checkpoint = create_checkpoint(
                hub.database, sender.identity, sender.codec, collections=sender.collections
            )
            assert publish_checkpoint(
                hub.database, checkpoint, root, sender.codec, allowed=lambda: True
            )
            return checkpoint

        first = save("Original 0")
        archive = root / "recovery" / first
        for number in range(1, 5):
            before = folders()
            latest = save(f"Original {number}")
            added = folders() - before
            # Only the checkpoint, its catalog and one catalog bucket are its own.
            own = {path for path in added if archive not in path.parents}
            catalog = root / "recovery" / latest / "catalog"
            assert own == {catalog.parent, catalog, catalog / latest[:2]}

        # A file missing from the shared archive is restored there.
        missing = next(archive.glob("archive-objects/*/*.object"))
        content = missing.read_bytes()
        missing.unlink()
        latest = save("Original 5")
        assert missing.read_bytes() == content
        assert not list((root / "recovery" / latest).glob("archive-*"))

        with hub.database.session() as session:
            manifest = RecoveryManifest.model_validate_json(
                session.get(HubSyncV2CheckpointRow, latest).manifest_json
            )
            archived = session.scalar(
                select(func.sum(func.length(HubSyncV2ReplicaObjectRow.content))).where(
                    HubSyncV2ReplicaObjectRow.verified.is_(True)
                )
            )
        stored = sum(path.stat().st_size for path in archive.glob("archive-*/*/*.object"))
        assert stored == archived
        assert inspect_storage(hub)["recovery_replica_mib"] == 1

        for target in (root / "objects").glob("*/*.object"):
            target.unlink()
        with build_hub_container(HubSettings(data_dir=tmp_path / "staging")) as staged:
            result = engine(staged.controller, root).run_checkpoint(manifest)
            assert not result.waiting and not result.pending
            assert {task.title for task in staged.task_repository.list()} == {
                f"Original {number}" for number in range(6)
            }


def test_verified_replica_recovers_original_writer_and_atomic_family_when_originals_are_missing(
    tmp_path,
):
    stamp = datetime(2026, 12, 30, tzinfo=UTC)
    root = tmp_path / "shared"
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "one")) as one,
        build_hub_container(HubSettings(data_dir=tmp_path / "two")) as two,
    ):
        first, replica = engine(one.controller, root), engine(two.controller, root)
        task = one.controller.task_repository.add(
            HubTask(
                title="Synthetic recurring",
                due_at=stamp,
                recurrence=Recurrence(frequency="daily"),
                created_at=stamp,
                updated_at=stamp,
            )
        )
        first.run()
        replica.run()
        one.controller.task_repository.complete(task.task_id, completed_at=stamp)
        first.run()
        assert replica.run().applied == 3
        checkpoint = create_checkpoint(
            two.database, replica.identity, replica.codec, collections=replica.collections
        )
        assert publish_checkpoint(
            two.database, checkpoint, root, replica.codec, allowed=lambda: True
        )
        # Delete only this test's generated active transport objects. The original
        # writer/database is then closed; recovery has to use the sealed replica.
        for target in (root / "objects").glob("*/*.object"):
            target.unlink()
        for target in (root / "registry").glob("*/*.object"):
            target.unlink()
    with build_hub_container(HubSettings(data_dir=tmp_path / "newcomer")) as third:
        recovering = engine(third.controller, root)
        result = recovering.run()
        assert not result.waiting
        assert result.applied == 4
        assert third.controller.task_repository.get(task.task_id).state == "completed"
        assert len(third.controller.activity_repository.all()) == 1


def test_checkpoint_retries_saved_metadata_and_bytes_after_interruption(tmp_path):
    root = tmp_path / "shared"
    with build_hub_container(HubSettings(data_dir=tmp_path / "one")) as container:
        hub = container.controller
        hub.task_repository.add(HubTask(title="Synthetic"))
        sender = engine(hub, root)
        sender.run()
        checkpoint = create_checkpoint(
            hub.database, sender.identity, sender.codec, collections=sender.collections
        )
        writes = 0

        class Interrupted:
            def __init__(self, adapter):
                self.adapter = adapter

            def create(self, identifier, content):
                nonlocal writes
                writes += 1
                if writes == 3:
                    raise SliceComplete()
                self.adapter.create(identifier, content)

            def read(self, identifier, *, limit):
                return self.adapter.read(identifier, limit=limit)

        with pytest.raises(SliceComplete):
            publish_checkpoint(
                hub.database,
                checkpoint,
                root,
                sender.codec,
                allowed=lambda: True,
                meter=Interrupted,
            )
        assert (
            create_checkpoint(
                hub.database, sender.identity, sender.codec, collections=sender.collections
            )
            == checkpoint
        )
        assert publish_checkpoint(
            hub.database, checkpoint, root, sender.codec, allowed=lambda: True
        )
        reader = RecoveryReader(
            root, sender.identity.profile_id, sender.codec, allowed=lambda: True
        )
        assert reader.covered_sequence(sender.identity) == 1
        assert not publish_checkpoint(
            hub.database, checkpoint, root, sender.codec, allowed=lambda: True
        )


def test_fresh_recovery_hint_finds_latest_sealed_root_and_corrupt_replica_does_not_block_it(
    tmp_path,
):
    from personal_hub.storage.database import HubSyncV2CheckpointRow
    from personal_hub.sync.v2.contracts import (
        MAX_COMMIT_BUNDLE_BYTES,
        MAX_COMMIT_BYTES,
        canonical_json,
    )
    from personal_hub.sync.v2.discovery import registration_id
    from personal_hub.sync.v2.recovery import RecoveryAnnouncement, RecoveryManifest
    from personal_hub.sync.v2.transport import AdvisoryHeadTransport, SharedFolderObjectTransport

    root = tmp_path / "shared"
    with build_hub_container(HubSettings(data_dir=tmp_path / "one")) as container:
        hub = container.controller
        hub.task_repository.add(HubTask(title="Synthetic recovery hint"))
        sender = engine(hub, root)
        sender.run()
        checkpoint = create_checkpoint(
            hub.database, sender.identity, sender.codec, collections=sender.collections
        )
        publish_checkpoint(hub.database, checkpoint, root, sender.codec, allowed=lambda: True)
        assert (
            create_checkpoint(
                hub.database, sender.identity, sender.codec, collections=sender.collections
            )
            == checkpoint
        )
        with hub.database.session() as session:
            first = RecoveryManifest.model_validate_json(
                session.get(HubSyncV2CheckpointRow, checkpoint).manifest_json
            )
        latest = first.model_copy(
            update={"checkpoint_id": uuid4().hex, "previous_checkpoint_id": checkpoint}
        )
        shutil.copytree(root / "recovery" / checkpoint, root / "recovery" / latest.checkpoint_id)
        catalog = SharedFolderObjectTransport(
            root / "recovery" / latest.checkpoint_id / "catalog", allowed=lambda: True
        )
        catalog.create(
            latest.checkpoint_id,
            sender.codec.encode(
                canonical_json(latest),
                plaintext_limit=MAX_COMMIT_BYTES,
                bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
            ),
        )
        hint = RecoveryAnnouncement(
            profile_id=first.profile_id,
            replica_device_id=first.replica_device_id,
            replica_incarnation_id=first.replica_incarnation_id,
            previous_checkpoint_id=checkpoint,
            checkpoint_id=latest.checkpoint_id,
        )
        AdvisoryHeadTransport(root / "recovery-heads", allowed=lambda: True).create(
            registration_id(sender._registration()),
            sender.codec.encode(
                canonical_json(hint),
                plaintext_limit=MAX_COMMIT_BYTES,
                bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
            ),
        )
        fresh = RecoveryReader(root, first.profile_id, sender.codec, allowed=lambda: True)
        assert fresh.manifests()[0].checkpoint_id == latest.checkpoint_id
        assert fresh.covered_sequence(sender.identity) == 1
        # Only generated fixture files are damaged; normal native replay is
        # covered above. One corrupt replica cannot hide another verified copy.
        primary = SharedFolderObjectTransport(
            root / "recovery" / checkpoint / "archive-objects", allowed=lambda: True
        )
        identifier = first.catalog.object_id
        # Choose an original object from the sealed catalog rather than metadata.
        leaf = fresh._page(latest, latest.catalog)
        original = next(item for item in leaf.items if item.kind == "objects")
        identifier = original.object_id
        before = primary.read(identifier, limit=2 * 1024 * 1024)
        primary._path(identifier, create=False).write_bytes(b"synthetic-corruption")
        fresh._manifests = (first, latest)
        assert fresh.read("objects", identifier, limit=2 * 1024 * 1024) == before
        assert fresh.waiting == 1
