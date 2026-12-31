"""Private consistent bootstrap images with bounded resumable projection pages.

Only validated operations enter the shared folder. The temporary SQLite image is
private and is never a transport object. Native changes continue to accumulate in
the trigger journal after this fixed boundary; draining starts after bootstrap.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import case, delete, select
from sqlalchemy.dialects.sqlite import insert

from personal_hub.storage.database import (
    HubDatabase,
    HubHistorySyncRow,
    HubSyncV2BackfillRow,
    HubSyncV2ChangeRow,
    HubSyncV2ControlRow,
    HubSyncV2OperationRow,
    HubSyncV2StreamRow,
)
from personal_hub.sync.history import HISTORY_COLLECTIONS
from personal_hub.sync.v2.capture import SPECS, _quoted
from personal_hub.sync.v2.contracts import RecordVersion, StreamIdentity
from personal_hub.sync.v2.journal import SyncJournal, stream_key
from personal_hub.sync.v2.projection import project, utc
from personal_hub.sync.v2.transport import validate_object_id


def snapshot_path(database: HubDatabase, snapshot_id: str):
    validate_object_id(snapshot_id)
    root = database.path.parent / "sync-v2-private-staging"
    target = root / (snapshot_id + ".db")
    if root.is_symlink() or root.is_junction() or target.is_symlink():
        raise ValueError("Private sync staging path is invalid.")
    return target


def start_backfill(database: HubDatabase, collections: frozenset[str]) -> None:
    supported = {spec.collection for spec in SPECS}
    if not collections.issubset(supported):
        raise ValueError("Unsupported bootstrap collection.")
    with database.operation_lock:
        with database.session() as session:
            control = session.get(HubSyncV2ControlRow, 1)
            if control is None or not control.enabled:
                raise ValueError("Configure an explicit writer before bootstrap.")
            existing = set(session.scalars(select(HubSyncV2BackfillRow.collection)))
        pending = collections - existing
        if not pending:
            return
        snapshot_id = uuid4().hex
        target = snapshot_path(database, snapshot_id)
        estimate = sum(
            path.stat().st_size
            for path in (database.path, database.path.with_name(database.path.name + "-wal"))
            if path.is_file()
        )
        if shutil.disk_usage(database.path.parent).free < estimate + 256 * 1024 * 1024:
            raise ValueError(
                "Free space for a private bootstrap copy before retrying; native history is retained."
            )
        database.backup(target)
        with closing(database._readonly_connection(target, immutable=True)) as frozen:
            boundary = frozen.execute(
                "SELECT coalesce(max(id),0) FROM hub_sync_v2_changes"
            ).fetchone()[0]
        with database.session() as session:
            for collection in sorted(pending):
                session.add(
                    HubSyncV2BackfillRow(
                        collection=collection,
                        snapshot_id=snapshot_id,
                        boundary_id=boundary,
                        phase="native",
                        completed=False,
                    )
                )


class _FrozenMetadata:
    def __init__(self, connection):
        self.connection = connection

    def get(self, _model, key):
        row = self.connection.execute(
            "SELECT * FROM hub_history_sync WHERE collection=? AND record_id=?", key
        ).fetchone()
        return SimpleNamespace(**dict(row)) if row else None

    def parents(self, identity, identifier):
        rows = self.connection.execute(
            "SELECT s.device_id,s.incarnation_id,h.sequence FROM hub_sync_v2_heads h "
            "JOIN hub_sync_v2_streams s ON s.stream_key=h.stream_key "
            "WHERE h.profile_id=? AND h.collection=? AND h.record_id=? LIMIT 33",
            (identity.profile_id, identity.collection, identifier),
        ).fetchall()
        if len(rows) > 32:
            raise ValueError("The bootstrap record has too many causal branches.")
        return tuple(
            RecordVersion(device_id=row[0], incarnation_id=row[1], sequence=row[2]) for row in rows
        )


class BootstrapError(ValueError):
    def __init__(self, collection):
        self.collection = collection
        super().__init__("A bootstrap collection needs validation or staging repair.")


def _seed_initial_history_page(journal, session, frozen, state, identity, spec, rows):
    if state.phase != "native" or state.collection != "locations" or not rows:
        return None
    projected, metadata, keys = [], [], []
    used = 0
    stamp = datetime.now(UTC).isoformat()
    for row in rows:
        image = {column: row[column] for column in spec.columns}
        key = [row[column] for column in spec.keys]
        serialized = json.dumps(image)
        size = len(serialized.encode())
        if size > 512 * 1024 or used + size > 4 * 1024 * 1024:
            return None
        change = HubSyncV2ChangeRow(
            collection=state.collection,
            table_name=spec.table,
            action="insert",
            key_json=json.dumps(key),
            row_json=serialized,
            changed_at=stamp,
        )
        value = project(_FrozenMetadata(frozen), change, identity.device_id, bootstrap=True)
        if value["kind"] != "upsert":
            return None
        # The optimized path may not consume an earlier remote or local version,
        # even if a damaged current head index happens to be empty.
        if _FrozenMetadata(frozen).parents(identity, value["record_id"]):
            return None
        projected.append(value)
        keys.append(key)
        used += size
        metadata.append(
            dict(
                collection=state.collection,
                record_id=value["record_id"],
                key_json=json.dumps(key),
                digest="",
                origin=value["payload"]["origin"],
                updated_at=utc(value["updated_at"]).replace(tzinfo=None),
                deleted=False,
            )
        )
    operations = journal.append_initial_history_page(session, identity, projected)
    if operations is None:
        return None
    session.execute(
        insert(HubHistorySyncRow).on_conflict_do_nothing(
            index_elements=["collection", "record_id"]
        ),
        metadata,
    )
    state.after_key_json = json.dumps(keys[-1])
    return len(operations)


def backfill_one(journal, *, limit=256, excluded_collections=frozenset(), apply=None):
    current = []
    try:
        return _backfill_one(
            journal,
            limit=limit,
            excluded_collections=excluded_collections,
            apply=apply,
            current=current,
        )
    except (ValueError, OSError, sqlite3.Error) as error:
        if current:
            raise BootstrapError(current[0]) from error
        raise


def _backfill_one(
    journal: SyncJournal, *, limit: int = 256, excluded_collections=frozenset(), apply=None, current
) -> int:
    if type(limit) is not int or not 1 <= limit <= 512:
        raise ValueError("Choose a bounded bootstrap page.")
    database = journal.database
    cleanup = None
    with database.operation_lock, database.atomic_session(suppress_sync_capture=True) as session:
        state = session.scalar(
            select(HubSyncV2BackfillRow)
            .where(HubSyncV2BackfillRow.completed.is_(False))
            .where(HubSyncV2BackfillRow.collection.not_in(excluded_collections))
            .order_by(
                case(
                    {
                        "metric_definitions": 0,
                        "metric_sources": 1,
                        "task_lists": 2,
                        "calendar_imports": 3,
                        "places": 4,
                    },
                    value=HubSyncV2BackfillRow.collection,
                    else_=5,
                ),
                HubSyncV2BackfillRow.collection,
            )
            .limit(1)
        )
        if state is None:
            return 0
        current.append(state.collection)
        control = session.get(HubSyncV2ControlRow, 1)
        identity = StreamIdentity(
            profile_id=control.profile_id,
            device_id=control.device_id,
            incarnation_id=control.incarnation_id,
            collection=state.collection,
        )
        spec = next(s for s in SPECS if s.collection == state.collection)
        target = snapshot_path(database, state.snapshot_id)
        after = json.loads(state.after_key_json) if state.after_key_json else None
        deleted_operations = []
        with closing(database._readonly_connection(target, immutable=True)) as frozen:
            frozen.row_factory = sqlite3.Row
            if state.phase == "native":
                predicate = spec.predicate.format(row="n")
                keys = ",".join("n." + _quoted(k) for k in spec.keys)
                query = f"SELECT * FROM {_quoted(spec.table)} n WHERE ({predicate})"
                params = []
                if after:
                    query += f" AND ({keys}) > ({','.join('?' for _ in after)})"
                    params.extend(after)
                query += f" ORDER BY {keys} LIMIT ?"
                params.append(limit)
                rows = frozen.execute(query, params).fetchall()
            elif state.phase == "metadata":
                query = "SELECT * FROM hub_history_sync WHERE collection=? AND (deleted=1 OR restored_at IS NOT NULL)"
                params = [state.collection]
                if after:
                    query += " AND record_id>?"
                    params.append(after[0])
                query += " ORDER BY record_id LIMIT ?"
                params.append(limit)
                rows = frozen.execute(query, params).fetchall()
            else:
                query = (
                    "SELECT * FROM hub_sync_v2_legacy_deletions WHERE profile_id=? AND collection=?"
                )
                params = [identity.profile_id, state.collection]
                if after:
                    query += " AND record_id>?"
                    params.append(after[0])
                query += " ORDER BY record_id LIMIT ?"
                params.append(limit)
                rows = frozen.execute(query, params).fetchall()
            fast_count = _seed_initial_history_page(
                journal, session, frozen, state, identity, spec, rows
            )
            byte_count, processed = 0, fast_count or 0
            for native in rows if fast_count is None else ():
                image = dict(native)
                if state.phase == "native":
                    key = [image[k] for k in spec.keys]
                    from personal_hub.sync.v2.bootstrap_family import seed_group

                    seeded_count = seed_group(
                        journal, session, frozen, state, identity, image, _FrozenMetadata(frozen)
                    )
                    if seeded_count is not None:
                        state.after_key_json = json.dumps(key)
                        processed += 1
                        # A connected group is the page's complete work unit.
                        # Subsequent calls skip its already seeded member rows.
                        if seeded_count:
                            break
                        continue
                    action = "insert"
                    image = {column: image[column] for column in spec.columns}
                elif state.phase == "metadata":
                    key = json.loads(image["key_json"])
                    # Native images are already seeded; only durable suppression
                    # must be added independently, including unknown identities.
                    if not image["deleted"]:
                        state.after_key_json = json.dumps([image["record_id"]])
                        processed += 1
                        continue
                    image = {"metadata": image, "native": None}
                    action = "metadata"
                else:
                    key = [image["record_id"]]
                    # The final reconciled deletion clock is frozen along with
                    # native data. A later user edit remains in the raw journal.
                    action = "legacy_delete"
                serialized = json.dumps(image)
                size = len(serialized.encode())
                if byte_count + size > 4 * 1024 * 1024 and processed:
                    break
                if size > 512 * 1024:
                    raise ValueError("A bootstrap record exceeds its staging budget.")
                change = HubSyncV2ChangeRow(
                    collection=state.collection,
                    table_name=spec.table,
                    action=action,
                    key_json=json.dumps(key),
                    row_json=serialized,
                    changed_at=datetime.now(UTC).isoformat(),
                )
                projected = (
                    dict(
                        record_id=image["record_id"],
                        kind="delete",
                        updated_at=utc(image["deleted_at"]),
                        payload=None,
                        source_revision=None,
                    )
                    if action == "legacy_delete"
                    else project(
                        _FrozenMetadata(frozen),
                        change,
                        identity.device_id,
                        bootstrap=True,
                        data_root=database.path.parent,
                    )
                )
                parents = set(_FrozenMetadata(frozen).parents(identity, projected["record_id"]))
                initial_stream = frozen.execute(
                    "SELECT local_sequence FROM hub_sync_v2_streams WHERE stream_key=?",
                    (stream_key(identity),),
                ).fetchone()
                preceding = session.scalar(
                    select(HubSyncV2OperationRow)
                    .where(
                        HubSyncV2OperationRow.stream_key == stream_key(identity),
                        HubSyncV2OperationRow.record_id == projected["record_id"],
                        HubSyncV2OperationRow.sequence
                        > (initial_stream[0] if initial_stream else 0),
                    )
                    .order_by(HubSyncV2OperationRow.sequence.desc())
                    .limit(1)
                )
                if preceding:
                    parents.add(
                        RecordVersion(
                            device_id=identity.device_id,
                            incarnation_id=identity.incarnation_id,
                            sequence=preceding.sequence,
                        )
                    )
                operation = journal.append_in_session(
                    session,
                    identity,
                    **projected,
                    parents=tuple(
                        sorted(parents, key=lambda p: (p.device_id, p.incarnation_id, p.sequence))
                    ),
                )
                if operation.kind == "delete":
                    deleted_operations.append(operation)
                existing_metadata = (
                    session.get(HubHistorySyncRow, (state.collection, projected["record_id"]))
                    if state.collection in HISTORY_COLLECTIONS
                    else None
                )
                if (
                    existing_metadata is not None
                    and action == "insert"
                    and not json.loads(existing_metadata.key_json)
                ):
                    existing_metadata.key_json = json.dumps(key)
                    if existing_metadata.deleted:
                        from personal_hub.sync.v2.native import record_heads

                        deleted_operations.extend(
                            head
                            for head in record_heads(
                                session,
                                identity.profile_id,
                                state.collection,
                                projected["record_id"],
                            )
                            if head.kind == "delete"
                        )
                if (
                    state.collection in HISTORY_COLLECTIONS
                    and action != "legacy_delete"
                    and session.get(HubHistorySyncRow, (state.collection, projected["record_id"]))
                    is None
                ):
                    session.add(
                        HubHistorySyncRow(
                            collection=state.collection,
                            record_id=projected["record_id"],
                            key_json=json.dumps(key),
                            digest="",
                            origin=projected["payload"]["origin"]
                            if projected["payload"]
                            else "shared",
                            updated_at=utc(projected["updated_at"]).replace(tzinfo=None),
                            deleted=projected["kind"] == "delete",
                        )
                    )
                state.after_key_json = json.dumps(
                    key if state.phase != "metadata" else [image["metadata"]["record_id"]]
                )
                processed += 1
                byte_count += size
        if apply and deleted_operations:
            session.flush()
            apply(session, tuple(deleted_operations))
        if not rows:
            if state.phase == "native" and state.collection in HISTORY_COLLECTIONS:
                state.phase, state.after_key_json = "metadata", None
            elif state.phase != "legacy_deletions":
                state.phase, state.after_key_json = "legacy_deletions", None
            else:
                state.completed = True
                stream = session.get(
                    HubSyncV2StreamRow, stream_key(identity), populate_existing=True
                )
                state.last_sequence = stream.local_sequence if stream else 0
                session.execute(
                    delete(HubSyncV2ChangeRow).where(
                        HubSyncV2ChangeRow.collection == state.collection,
                        HubSyncV2ChangeRow.id <= state.boundary_id,
                        HubSyncV2ChangeRow.action != "delete",
                    )
                )
                session.flush()
                remaining = session.scalar(
                    select(HubSyncV2BackfillRow.collection)
                    .where(
                        HubSyncV2BackfillRow.snapshot_id == state.snapshot_id,
                        HubSyncV2BackfillRow.completed.is_(False),
                    )
                    .limit(1)
                )
                if remaining is None:
                    cleanup = target
    # A crash before cleanup leaves only an unreferenced private staging copy.
    if cleanup:
        cleanup.unlink(missing_ok=True)
    return processed or 1
