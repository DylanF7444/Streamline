"""Checkpoint rejoin never publishes or silently carries private old drafts."""

import json

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.storage.database import HubDatabase, HubSyncV2CheckpointRow
from personal_hub.sync.v2 import rejoin
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.publication import PublicationError
from personal_hub.sync.v2.recovery import RecoveryManifest, create_checkpoint, publish_checkpoint
from personal_hub.sync.v2.runtime import V2_DIRECTORY, selected_collections, writer_identity
from personal_hub.tasks.contracts import HubTask


def setup(hub, root, incarnation):
    hub.configure_sync(root)
    hub.set_sync_passphrase_required(False)
    hub.settings_repository.set("sync.profile_id", "synthetic-rejoin")
    hub.settings_repository.set("sync.v2.incarnation", incarnation * 32)
    hub.settings_repository.set("sync.v2.enabled", True)
    hub.settings_repository.set(
        "sync.v2.context",
        {"endpoint": str(root), "protected": False, "profile": "synthetic-rejoin"},
    )
    return IncrementalSyncEngine(
        hub,
        root / V2_DIRECTORY,
        writer_identity(hub),
        ObjectCodec(None),
        collections=selected_collections(hub),
        allowed=lambda: True,
    )


def test_rejoin_preserves_private_backup_and_requires_a_fresh_explicit_activation(tmp_path):
    root = tmp_path / "shared"
    with build_hub_container(HubSettings(data_dir=tmp_path / "local")) as container:
        hub = container.controller
        engine = setup(hub, root, "a")
        task = hub.task_repository.add(HubTask(title="Published task"))
        for _ in range(3):
            engine.run()
        checkpoint = create_checkpoint(
            hub.database, engine.identity, engine.codec, collections=engine.collections
        )
        publish_checkpoint(
            hub.database, checkpoint, root / V2_DIRECTORY, engine.codec, allowed=lambda: True
        )
        with hub.database.session() as session:
            manifest = RecoveryManifest.model_validate_json(
                session.get(HubSyncV2CheckpointRow, checkpoint).manifest_json
            )
        hub.task_repository.update(task.task_id, notes="Unsent original draft stays private")
        hub.settings_repository.set("private.synthetic.marker", {"keep": True})
        before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        identifier = rejoin.prepare(hub, manifest, allowed=lambda: True)
        result = rejoin.resume(hub, identifier, None, allowed=lambda: True)
        assert not result.pending and not result.waiting
        assert hub.task_repository.get(task.task_id).notes == "Unsent original draft stays private"
        rows = rejoin.review(hub, identifier, "tasks")
        assert (
            len(rows) == 1 and rows[0]["native"]["notes"] == "Unsent original draft stays private"
        )
        # Any later local transaction makes the reviewed full candidate stale.
        hub.settings_repository.set("private.synthetic.marker", {"keep": "newer"})
        with pytest.raises(PublicationError, match="Local data changed"):
            rejoin.activate(hub, identifier, allowed=lambda: True)
        fresh = rejoin.prepare(hub, manifest, allowed=lambda: True)
        assert not rejoin.resume(hub, fresh, None, allowed=lambda: True).pending
        original = rejoin.activate(hub, fresh, allowed=lambda: True)
        assert hub.task_repository.get(task.task_id).notes == ""
        assert hub.settings_repository.get("private.synthetic.marker") == {"keep": "newer"}
        assert writer_identity(hub).incarnation_id != engine.identity.incarnation_id
        assert hub.settings_repository.get("sync.automatic") is False
        with HubDatabase._readonly_connection(original) as frozen:
            assert (
                frozen.execute(
                    "SELECT notes FROM hub_tasks WHERE task_id=?", (str(task.task_id),)
                ).fetchone()[0]
                == "Unsent original draft stays private"
            )
        assert {
            str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()
        } == before
        state = json.loads((original.parent / "state.json").read_text())
        assert state["activated"]
        # First normal sync publishes only a new registration, never the old draft.
        renewed = IncrementalSyncEngine(
            hub,
            root / V2_DIRECTORY,
            writer_identity(hub),
            engine.codec,
            collections=engine.collections,
            allowed=lambda: True,
        )
        assert renewed.run().published == 0
