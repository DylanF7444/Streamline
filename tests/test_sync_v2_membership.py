"""Explicit retirement preserves accepted prefixes and privately queued edits."""

from datetime import UTC, datetime

from sqlalchemy import select

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.storage.database import HubSyncV2ChangeRow
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.membership import prepare_retirement
from personal_hub.sync.v2.recovery import create_checkpoint, publish_checkpoint
from personal_hub.sync.v2.runtime import selected_collections
from personal_hub.tasks.contracts import HubTask


def folder_bytes(root):
    return {
        str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()
    }


def test_pinned_rejoin_replays_only_the_chosen_boundary_without_publication(tmp_path):
    root = tmp_path / "shared"
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "writer")) as writer,
        build_hub_container(HubSettings(data_dir=tmp_path / "staging")) as staging,
    ):
        original = engine(writer.controller, root, "a")
        task = writer.task_repository.add(HubTask(title="Checkpoint boundary"))
        for _ in range(3):
            original.run()
        checkpoint = create_checkpoint(
            writer.database, original.identity, original.codec, collections=original.collections
        )
        publish_checkpoint(writer.database, checkpoint, root, original.codec, allowed=lambda: True)
        from personal_hub.storage.database import HubSyncV2AckRow, HubSyncV2CheckpointRow
        from personal_hub.sync.v2.recovery import RecoveryManifest

        with writer.database.session() as session:
            manifest = RecoveryManifest.model_validate_json(
                session.get(HubSyncV2CheckpointRow, checkpoint).manifest_json
            )
        writer.task_repository.update(
            task.task_id, notes="Later live edit must stay outside staged boundary"
        )
        original.run()
        before = folder_bytes(root)
        receiver = engine(staging.controller, root, "b")
        result = receiver.run_checkpoint(manifest)
        assert not result.pending and not result.waiting
        assert staging.task_repository.get(task.task_id).notes == ""
        assert folder_bytes(root) == before
        with staging.database.session() as session:
            assert session.scalar(select(HubSyncV2AckRow.acknowledgement_id).limit(1)) is None
        # A retry is idempotent and never registers this private staging writer.
        assert receiver.run_checkpoint(manifest).applied == 0
        assert folder_bytes(root) == before


def engine(hub, root, incarnation):
    return IncrementalSyncEngine(
        hub,
        root,
        StreamIdentity(
            profile_id="synthetic-retirement",
            device_id=hub.sync_service.device_id(),
            incarnation_id=incarnation * 32,
            collection="tasks",
        ),
        ObjectCodec(None),
        collections=selected_collections(hub),
        allowed=lambda: True,
    )


def test_retirement_fences_the_old_writer_without_erasing_published_history_or_local_queue(
    tmp_path,
):
    root = tmp_path / "shared"
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "one")) as first_container,
        build_hub_container(HubSettings(data_dir=tmp_path / "two")) as second_container,
    ):
        one, two = first_container.controller, second_container.controller
        first, second = engine(one, root, "a"), engine(two, root, "b")
        task = one.task_repository.add(
            HubTask(
                title="Published before explicit retirement",
                created_at=datetime(2026, 12, 30, tzinfo=UTC),
            )
        )
        for _ in range(3):
            first.run()
            second.run()
        checkpoint = create_checkpoint(
            two.database, second.identity, second.codec, collections=second.collections
        )
        assert publish_checkpoint(
            two.database, checkpoint, root, second.codec, allowed=lambda: True
        )
        retirement = prepare_retirement(
            two,
            second.identity,
            second.codec,
            first.identity.device_id,
            first.identity.incarnation_id,
            allowed=lambda: True,
        )
        assert retirement.covered
        second.run()
        # A native edit remains useful and durable while delivery is stopped.
        one.task_repository.update(task.task_id, notes="Private queued edit after retirement")
        stopped = first.run()
        assert stopped.retired and stopped.published == 0
        assert one.task_repository.get(task.task_id).notes == "Private queued edit after retirement"
        with one.database.session() as session:
            assert session.scalar(select(HubSyncV2ChangeRow.id).limit(1)) is not None
    # A new peer can still replay the original accepted prefix from the replica.
    with build_hub_container(HubSettings(data_dir=tmp_path / "new")) as third:
        newcomer = engine(third.controller, root, "c")
        for _ in range(3):
            newcomer.run()
        assert third.controller.task_repository.get(task.task_id).title == task.title
        assert third.controller.task_repository.get(task.task_id).notes == ""
