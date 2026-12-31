"""Bounded conversion of transaction-captured native changes to durable operations."""

import json
from collections import defaultdict
from contextlib import nullcontext
from types import SimpleNamespace

from sqlalchemy import LargeBinary, cast, delete, func, select

from personal_hub.storage.database import (
    HubHistorySyncRow,
    HubSyncV2BackfillRow,
    HubSyncV2ChangeRow,
    HubSyncV2ControlRow,
    HubSyncV2FamilyRow,
    HubSyncV2PermissionRow,
    HubSyncV2RawReceiptRow,
    HubSyncV2StreamRow,
)
from personal_hub.sync.history import HISTORY_COLLECTIONS
from personal_hub.sync.history import identity as history_identity
from personal_hub.sync.v2.contracts import (
    MAX_FAMILY_BYTES,
    MAX_FAMILY_OPERATIONS,
    AtomicFamily,
    FamilyMember,
    RecordVersion,
    StreamIdentity,
    canonical_json,
)
from personal_hub.sync.v2.journal import SyncJournal, stream_key
from personal_hub.sync.v2.projection import project

ATOMIC_COLLECTIONS = frozenset(
    {"tasks", "activity", "calendar_imports", "calendar_events", "task_lists"}
)


def drain_one(
    journal: SyncJournal, *, apply=None, excluded_transactions=frozenset(), session=None
) -> int:
    """Commit a whole native transaction or leave it completely queued on failure.

    Independent observed history transactions are sliced at 512 raw images. Task/
    Activity/recurrence and calendar families require a bounded complete transaction.
    No raw image is discarded before the validated operation is durable.
    """
    context = (
        nullcontext(session)
        if session is not None
        else journal.database.atomic_session(suppress_sync_capture=True)
    )
    with context as session:
        control = session.get(HubSyncV2ControlRow, 1)
        if control is None or not control.enabled:
            return 0
        pending_collections = select(HubSyncV2BackfillRow.collection).where(
            HubSyncV2BackfillRow.completed.is_(False)
        )
        held_transactions = select(HubSyncV2ChangeRow.transaction_id).where(
            HubSyncV2ChangeRow.collection.in_(pending_collections)
        )
        first = session.scalar(
            select(HubSyncV2ChangeRow)
            .where(
                HubSyncV2ChangeRow.transaction_id.not_in(held_transactions),
                HubSyncV2ChangeRow.transaction_id.not_in(excluded_transactions),
            )
            .order_by(HubSyncV2ChangeRow.id)
            .limit(1)
        )
        if first is None:
            return 0
        transaction = select(HubSyncV2ChangeRow).where(
            HubSyncV2ChangeRow.transaction_id == first.transaction_id
        )
        atomic = (
            session.scalar(
                transaction.where(HubSyncV2ChangeRow.collection.in_(ATOMIC_COLLECTIONS)).limit(1)
            )
            is not None
        )
        bounded = (
            transaction.order_by(HubSyncV2ChangeRow.id)
            .limit(MAX_FAMILY_OPERATIONS + 1 if atomic else 512)
            .subquery()
        )
        count, byte_count = session.execute(
            select(
                func.count(),
                func.coalesce(
                    func.sum(
                        func.length(cast(bounded.c.row_json, LargeBinary))
                        + func.length(cast(bounded.c.parents_json, LargeBinary))
                        + func.length(cast(bounded.c.key_json, LargeBinary))
                        + 256
                    ),
                    0,
                ),
            ).select_from(bounded)
        ).one()
        if atomic and count > MAX_FAMILY_OPERATIONS:
            raise ValueError("A native sync transaction exceeds its atomic staging budget.")
        if byte_count > MAX_FAMILY_BYTES:
            raise ValueError("A native sync transaction exceeds its byte budget.")
        rows = list(session.scalars(transaction.order_by(HubSyncV2ChangeRow.id).limit(count)))
        # Preserve the final image for each identity *within this transaction*.
        # Different transactions stay separate, including intermediate revisions.
        grouped = defaultdict(list)
        for row in rows:
            permission = session.get(HubSyncV2PermissionRow, row.collection)
            if permission is None or not permission.enabled:
                raise ValueError("Sync capture permission changed before projection.")
            key = json.loads(row.key_json)
            identifier = (
                json.loads(row.row_json)["metadata"]["record_id"]
                if row.action == "metadata"
                else history_identity(row.collection, key)
                if row.collection in HISTORY_COLLECTIONS
                else str(key[-1])
            )
            grouped[(row.collection, identifier)].append(row)
        ranges = defaultdict(list)
        appended = []
        for (collection, identifier), group in grouped.items():
            change = group[-1]
            native = next((r for r in reversed(group) if r.action != "metadata"), None)
            metadata = next((r for r in reversed(group) if r.action == "metadata"), None)
            if metadata:
                image = json.loads(metadata.row_json)
                if not image["metadata"]["deleted"] and native:
                    image["native"] = json.loads(native.row_json)
                if not image["metadata"]["deleted"] and image["native"] is None:
                    # Restoration intent remains durable in history metadata until
                    # original content is available. It is not an empty restore.
                    for row in group:
                        session.add(HubSyncV2RawReceiptRow(change_id=row.id))
                    continue
                change = SimpleNamespace(
                    row_json=json.dumps(image),
                    collection=collection,
                    key_json=metadata.key_json,
                    changed_at=metadata.changed_at,
                    table_name=metadata.table_name,
                    action="metadata",
                )
            projected = project(
                session, change, control.device_id, data_root=journal.database.path.parent
            )
            identity = StreamIdentity(
                profile_id=control.profile_id,
                device_id=control.device_id,
                incarnation_id=control.incarnation_id,
                collection=collection,
            )
            from personal_hub.sync.v2.native import record_heads

            heads = record_heads(session, identity.profile_id, collection, projected["record_id"])
            parent_versions = set()
            group_ids = {row.id for row in group}
            for row in group:
                parent_versions.update(
                    RecordVersion.model_validate_json(json.dumps(parent))
                    for parent in json.loads(row.parents_json)
                )
                if row.previous_change_id and row.previous_change_id not in group_ids:
                    receipt = session.get(HubSyncV2RawReceiptRow, row.previous_change_id)
                    if receipt and receipt.stream_key:
                        stream = session.get(HubSyncV2StreamRow, receipt.stream_key)
                        parent_versions.add(
                            RecordVersion(
                                device_id=stream.device_id,
                                incarnation_id=stream.incarnation_id,
                                sequence=receipt.sequence,
                            )
                        )
                    elif receipt is None:
                        boundary = session.get(HubSyncV2BackfillRow, collection)
                        if (
                            boundary is None
                            or not boundary.completed
                            or row.previous_change_id > boundary.boundary_id
                        ):
                            raise ValueError("A preceding native change must be projected first.")
                        from personal_hub.storage.database import HubSyncV2OperationRow

                        baseline = session.scalar(
                            select(HubSyncV2OperationRow)
                            .where(
                                HubSyncV2OperationRow.stream_key == stream_key(identity),
                                HubSyncV2OperationRow.record_id == identifier,
                                HubSyncV2OperationRow.sequence <= boundary.last_sequence,
                            )
                            .order_by(HubSyncV2OperationRow.sequence.desc())
                            .limit(1)
                        )
                        if baseline:
                            parent_versions.add(
                                RecordVersion(
                                    device_id=identity.device_id,
                                    incarnation_id=identity.incarnation_id,
                                    sequence=baseline.sequence,
                                )
                            )
            if len(heads) == 1 and all(
                (
                    heads[0].kind == projected["kind"],
                    heads[0].payload == projected["payload"],
                    heads[0].source_revision == projected["source_revision"],
                )
            ):
                # Runtime-only native changes (for example last_received_at in a
                # metric source) do not create a new portable observation.
                chosen = heads[0]
            else:
                chosen = journal.append_in_session(
                    session,
                    identity,
                    **projected,
                    parents=tuple(
                        sorted(
                            parent_versions,
                            key=lambda p: (p.device_id, p.incarnation_id, p.sequence),
                        )
                    ),
                    family_id=first.transaction_id if atomic else None,
                )
                ranges[identity].append(chosen.sequence)
                appended.append(chosen)
            for row in group:
                session.add(
                    HubSyncV2RawReceiptRow(
                        change_id=row.id,
                        stream_key=stream_key(chosen.stream),
                        sequence=chosen.sequence,
                    )
                )
            if (
                collection in HISTORY_COLLECTIONS
                and session.get(HubHistorySyncRow, (collection, identifier)) is None
            ):
                from personal_hub.sync.v2.projection import utc

                session.add(
                    HubHistorySyncRow(
                        collection=collection,
                        record_id=identifier,
                        origin=projected["payload"]["origin"] if projected["payload"] else "shared",
                        digest="",
                        key_json=change.key_json,
                        updated_at=utc(projected["updated_at"]).replace(tzinfo=None),
                        deleted=projected["kind"] == "delete",
                    )
                )
        if atomic and ranges:
            family = AtomicFamily(
                family_id=first.transaction_id,
                members=tuple(
                    FamilyMember(
                        **identity.model_dump(),
                        first_sequence=min(sequences),
                        last_sequence=max(sequences),
                    )
                    for identity, sequences in ranges.items()
                ),
            )
            session.add(
                HubSyncV2FamilyRow(
                    family_id=family.family_id, manifest_json=canonical_json(family).decode()
                )
            )
        session.flush()
        if apply and appended:
            apply(session, tuple(appended))
        for offset in range(0, len(rows), 400):
            session.execute(
                delete(HubSyncV2ChangeRow).where(
                    HubSyncV2ChangeRow.id.in_([r.id for r in rows[offset : offset + 400]])
                )
            )
        return len(rows)
