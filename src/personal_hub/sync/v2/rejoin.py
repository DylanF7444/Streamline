"""Private checkpoint rejoin with a verified local quarantine and stale-review guard.

Preparing and inspecting a candidate never changes the active native database or
publishes a writer. Activation is an explicit local restore; publication remains
off until the user resumes it. Old writer envelopes and local drafts stay in the
verified original backup, rather than becoming fresh observations automatically.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from personal_hub.bootstrap import build_hub_container
from personal_hub.storage.database import HubBase, HubDatabase, HubSyncV2BackfillRow
from personal_hub.sync.v2.capture import SPECS, _quoted, configure_capture
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.publication import PublicationError
from personal_hub.sync.v2.recovery import RecoveryManifest, RecoveryReader
from personal_hub.sync.v2.runtime import (
    V2_DIRECTORY,
    allowed_now,
    selected_collections,
    writer_identity,
)
from personal_hub.sync.v2.transport import SyncPaused, validate_object_id


def _check(hub, allowed):
    if not allowed_now(hub, allowed):
        raise SyncPaused("Resume sync and unlock Hub before checkpoint recovery.")


def _context(hub):
    return {
        "endpoint": str(hub.sync_service.endpoint()),
        "identity": writer_identity(hub).model_dump(),
        "collections": sorted(selected_collections(hub)),
        "protected": hub.sync_service.passphrase_required(),
    }


def _directory(hub, identifier):
    validate_object_id(identifier)
    root = hub.settings.data_dir / "sync-v2-rejoin"
    path = root / identifier
    if root.is_symlink() or root.is_junction() or path.is_symlink() or path.is_junction():
        raise PublicationError("Repair the private rejoin path before continuing.")
    return path


def _save(path, value):
    temporary = path / "state.pending.json"
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path / "state.json")


def _load(hub, identifier):
    path = _directory(hub, identifier)
    state_path = path / "state.json"
    if state_path.is_symlink() or state_path.stat().st_size > 128 * 1024:
        raise PublicationError("The private rejoin metadata needs repair.")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state.get("context") != _context(hub):
        raise PublicationError(
            "The folder, profile or sharing choices changed; prepare recovery again."
        )
    return path, state


def available(hub, passphrase, *, allowed):
    _check(hub, allowed)
    reader = RecoveryReader(
        hub.sync_service.endpoint() / V2_DIRECTORY,
        writer_identity(hub).profile_id,
        ObjectCodec(passphrase),
        allowed=lambda: allowed_now(hub, allowed),
    )
    return tuple(reader.manifests())


def prepare(hub, manifest, *, allowed):
    """Freeze all local data before constructing a separate, resumable candidate."""
    _check(hub, allowed)
    from personal_hub.sync.v2.storage_budget import inspect_storage

    storage = inspect_storage(hub)
    identity = writer_identity(hub)
    manifest = RecoveryManifest.model_validate(manifest)
    if manifest.profile_id != identity.profile_id or not selected_collections(hub).issubset(
        manifest.collections
    ):
        raise PublicationError(
            "Choose a checkpoint covering this profile and its current collections."
        )
    estimate = sum(
        p.stat().st_size
        for p in (hub.database.path, Path(str(hub.database.path) + "-wal"))
        if p.is_file()
    )
    if shutil.disk_usage(hub.settings.data_dir).free < estimate * 3 + 256 * 1024 * 1024:
        raise PublicationError("Free space for the local quarantine and recovery candidate first.")
    if (
        estimate * 2 + storage["storage_used_mib"] * 1024 * 1024
        >= storage["storage_limit_mib"] * 1024 * 1024
    ):
        raise PublicationError(
            "Increase the reviewed local storage limit or free private recovery space before preparing another candidate."
        )
    identifier = uuid4().hex
    path = _directory(hub, identifier)
    path.mkdir(parents=True, exist_ok=False)
    with hub.database.operation_lock:
        with hub.database.session() as session:
            if (
                session.connection()
                .exec_driver_sql("SELECT 1 FROM hub_focus_sessions WHERE running=1 LIMIT 1")
                .first()
            ):
                raise PublicationError(
                    "Pause the running focus timer before preparing a recovery candidate."
                )
        hub.database.backup(path / "original.sqlite")
        revision = hub.database.commit_revision
    candidate = path / "candidate"
    candidate.mkdir()
    settings = hub.settings.model_copy(update={"data_dir": candidate})
    staged_db = HubDatabase(settings.database_path)
    try:
        staged_db.restore(path / "original.sqlite")
        tables = {
            spec.table
            for spec in SPECS
            if spec.collection in selected_collections(hub) and spec.collection != "settings"
        }
        with staged_db.session() as session:
            session.connection().exec_driver_sql("UPDATE hub_sync_v2_control SET importing=1")
            # Only this private clone is cleared. Cascaded caches and task metadata
            # remain in the original quarantine, never in the transport folder.
            for table in reversed(HubBase.metadata.sorted_tables):
                if table.name.startswith("hub_sync_v2_") or table.name in tables:
                    session.execute(table.delete())
            session.connection().exec_driver_sql(
                "DELETE FROM hub_history_sync WHERE collection IN ("
                + ",".join("?" for _ in selected_collections(hub))
                + ")",
                tuple(sorted(selected_collections(hub))),
            )
            from personal_hub.sync.settings_scope import (
                SYNCABLE_DYNAMIC_SETTINGS,
                SYNCABLE_HUB_SETTINGS,
            )

            keys = sorted(SYNCABLE_DYNAMIC_SETTINGS | SYNCABLE_HUB_SETTINGS)
            session.connection().exec_driver_sql(
                "DELETE FROM hub_settings WHERE key IN (" + ",".join("?" for _ in keys) + ")",
                tuple(keys),
            )
    finally:
        staged_db.close()
    state = {
        "format": "personal-hub-private-rejoin-v1",
        "context": _context(hub),
        "checkpoint": manifest.model_dump(mode="json"),
        "incarnation": uuid4().hex,
        "revision": revision,
        "process": str(id(hub.database)),
        "ready": False,
        "created_at": datetime.now(UTC).isoformat(),
        "activated": False,
    }
    _save(path, state)
    return identifier


def resume(hub, identifier, passphrase, *, allowed):
    _check(hub, allowed)
    path, state = _load(hub, identifier)
    if state["activated"]:
        raise PublicationError("This recovery candidate was already activated.")
    with build_hub_container(
        hub.settings.model_copy(update={"data_dir": path / "candidate"})
    ) as container:
        staged = container.controller
        identity = writer_identity(hub).model_copy(update={"incarnation_id": state["incarnation"]})
        configure_capture(staged.database, identity, selected_collections(hub))
        engine = IncrementalSyncEngine(
            staged,
            hub.sync_service.endpoint() / V2_DIRECTORY,
            identity,
            ObjectCodec(passphrase),
            collections=selected_collections(hub),
            allowed=lambda: allowed_now(hub, allowed),
        )
        result = engine.run_checkpoint(
            RecoveryManifest.model_validate_json(json.dumps(state["checkpoint"]))
        )
        state["ready"] = not result.pending and not result.waiting
        if state["ready"]:
            # A checkpoint is the baseline. Never backfill old native drafts under
            # the new writer, or turn remote originals into new observations.
            with staged.database.session() as session:
                for collection in selected_collections(hub):
                    if session.get(HubSyncV2BackfillRow, collection) is None:
                        session.add(
                            HubSyncV2BackfillRow(
                                collection=collection,
                                snapshot_id=identifier,
                                boundary_id=0,
                                completed=True,
                                phase="complete",
                            )
                        )
            staged.settings_repository.set("sync.v2.incarnation", state["incarnation"])
            staged.settings_repository.set("sync.v2.writer_retired", False)
            staged.settings_repository.set("sync.automatic", False)
            staged.settings_repository.set(
                "sync.v2.rejoin_quarantine", str(path / "original.sqlite")
            )
            staged.settings_repository.set(
                "sync.v2.membership_status",
                "Rejoined from a sealed checkpoint. Old local versions remain in the private quarantine backup.",
            )
        _check(hub, allowed)
        _save(path, state)
    return result


def review(hub, identifier, collection, *, after=None, limit=50):
    """Bounded native differences. Original queued versions also remain in backup."""
    if (
        type(limit) is not int
        or not 1 <= limit <= 100
        or collection not in selected_collections(hub)
    ):
        raise ValueError("Choose an approved collection and bounded review page.")
    path, state = _load(hub, identifier)
    if not state["ready"]:
        raise PublicationError("Finish checkpoint verification before reviewing local differences.")
    spec = next(spec for spec in SPECS if spec.collection == collection)
    with closing(
        HubDatabase._readonly_connection(path / "original.sqlite", immutable=True)
    ) as original:
        original.row_factory = sqlite3.Row
        candidate = path / "candidate" / hub.settings.database_name
        original.execute(
            "ATTACH DATABASE ? AS candidate", (candidate.resolve().as_uri() + "?mode=ro",)
        )
        keys = ",".join("n." + _quoted(key) for key in spec.keys)
        match = " AND ".join("n." + _quoted(key) + "=c." + _quoted(key) for key in spec.keys)
        columns = spec.columns
        from personal_hub.sync.history import SPECS as HISTORY_SPECS

        if collection in HISTORY_SPECS:
            columns = (HISTORY_SPECS[collection][2],)
        difference = " OR ".join(
            "n." + _quoted(column) + " IS NOT c." + _quoted(column) for column in columns
        )
        query = f"SELECT n.* FROM {_quoted(spec.table)} n LEFT JOIN candidate.{_quoted(spec.table)} c ON {match} WHERE ({spec.predicate.format(row='n')}) AND ({difference} OR c.{_quoted(spec.keys[0])} IS NULL)"
        params = []
        if after is not None:
            if len(after) != len(spec.keys):
                raise ValueError("Invalid review cursor.")
            query += f" AND ({keys}) > ({','.join('?' for _ in after)})"
            params.extend(after)
        rows = original.execute(query + f" ORDER BY {keys} LIMIT ?", (*params, limit)).fetchall()
        result, used = [], 0
        for row in rows:
            value = dict(row)
            size = len(json.dumps(value).encode())
            if size > 256 * 1024:
                value = {"retained": "Oversized original remains in the private backup."}
            if used + min(size, 256 * 1024) > 2 * 1024 * 1024:
                break
            result.append({"key": [row[key] for key in spec.keys], "native": value})
            used += min(size, 256 * 1024)
        return result


def activate(hub, identifier, *, allowed):
    """Explicitly choose the checkpoint, retaining every old version privately."""
    _check(hub, allowed)
    path, state = _load(hub, identifier)
    if not state["ready"] or state["activated"]:
        raise PublicationError("Finish and review a fresh recovery candidate first.")
    if (
        state["process"] != str(id(hub.database))
        or state["revision"] != hub.database.commit_revision
    ):
        raise PublicationError(
            "Local data changed since preparation. Keep this quarantine and prepare a fresh review before activation."
        )
    source = path / "candidate" / hub.settings.database_name
    HubDatabase._validate_database_file(source)

    def check_before_install():
        _check(hub, allowed)
        if state["revision"] != hub.database.commit_revision:
            raise PublicationError("Local data changed; prepare a fresh review.")

    # Stop runtimes before taking the native operation lock: their last flush
    # may need that lock. A resulting local write invalidates this candidate.
    # The callback runs again after the private copy, immediately before install.
    hub.restore_database(source, check_before_install=check_before_install)
    state["activated"] = True
    _save(path, state)
    return path / "original.sqlite"
