"""Bounded visible branch review and explicit causal resolution."""

from datetime import UTC, datetime

from sqlalchemy import func, select

from personal_hub.storage.database import (
    HubSyncV2BackfillRow,
    HubSyncV2ConflictRow,
    HubSyncV2HeadRow,
    HubSyncV2OperationRow,
)
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.journal import SyncJournal
from personal_hub.sync.v2.native import NativeApply, record_heads
from personal_hub.sync.v2.transport import SyncPaused


def list_conflicts(database, profile_id, *, limit=100, after=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Choose a bounded conflict page.")
    with database.session() as session:
        statement = select(
            HubSyncV2ConflictRow.collection,
            HubSyncV2ConflictRow.record_id,
            HubSyncV2ConflictRow.byte_count,
        )
        if after is not None:
            from sqlalchemy import tuple_

            statement = statement.where(
                tuple_(HubSyncV2ConflictRow.collection, HubSyncV2ConflictRow.record_id) > after
            )
        keys = session.execute(
            statement.where(HubSyncV2ConflictRow.profile_id == profile_id)
            .order_by(HubSyncV2ConflictRow.collection, HubSyncV2ConflictRow.record_id)
            .limit(limit)
        ).all()
        result, used = [], 0
        for collection, identifier, size in keys:
            if used + size > 8 * 1024 * 1024 and result:
                break
            heads = record_heads(session, profile_id, collection, identifier)
            result.append((collection, identifier, heads))
            used += size
        return tuple(result)


def require_bootstrap_ready(session, collection):
    state = session.get(HubSyncV2BackfillRow, collection)
    if state is not None and not state.completed:
        raise ValueError(
            "Finish the initial sync bootstrap before resolving or restoring this collection."
        )


def list_deleted(database, profile_id, collections, *, limit=50, after=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Choose a bounded deleted-history page.")
    from sqlalchemy import tuple_

    with database.session() as session:
        statement = select(HubSyncV2HeadRow.collection, HubSyncV2HeadRow.record_id).where(
            HubSyncV2HeadRow.profile_id == profile_id,
            HubSyncV2HeadRow.kind == "delete",
            HubSyncV2HeadRow.collection.in_(collections),
        )
        if after is not None:
            statement = statement.where(
                tuple_(HubSyncV2HeadRow.collection, HubSyncV2HeadRow.record_id) > after
            )
        return tuple(
            session.execute(
                statement.distinct()
                .order_by(HubSyncV2HeadRow.collection, HubSyncV2HeadRow.record_id)
                .limit(limit)
            ).all()
        )


def retained_original(session, identity, record_id):
    from personal_hub.storage.database import HubSyncV2StreamRow
    from personal_hub.sync.v2.contracts import Operation

    row = session.scalar(
        select(HubSyncV2OperationRow)
        .join(HubSyncV2StreamRow, HubSyncV2StreamRow.stream_key == HubSyncV2OperationRow.stream_key)
        .where(
            HubSyncV2StreamRow.profile_id == identity.profile_id,
            HubSyncV2StreamRow.collection == identity.collection,
            HubSyncV2OperationRow.record_id == record_id,
            func.json_extract(HubSyncV2OperationRow.operation_json, "$.kind") != "delete",
        )
        .order_by(
            func.json_extract(HubSyncV2OperationRow.operation_json, "$.source_revision").desc(),
            func.json_extract(HubSyncV2OperationRow.operation_json, "$.updated_at").desc(),
        )
        .limit(1)
    )
    if row is None:
        raise ValueError("No original content is retained here; recover a verified replica first.")
    return Operation.model_validate_json(row.operation_json)


def resolve_conflict(
    controller, identity: StreamIdentity, record_id: str, chosen_version, *, allowed
):
    if not allowed():
        raise SyncPaused("Synchronization is paused.")
    adapter = NativeApply(controller)
    with (
        controller.metrics_repository.lock,
        controller.database.atomic_session(suppress_sync_capture=True) as session,
    ):
        require_bootstrap_ready(session, identity.collection)
        heads = record_heads(session, identity.profile_id, identity.collection, record_id)
        chosen = next(
            (
                head
                for head in heads
                if (head.device_id, head.incarnation_id, head.sequence) == chosen_version
            ),
            None,
        )
        if chosen is None or len(heads) < 2:
            raise ValueError("The conflict changed; refresh its versions before choosing.")
        journal = SyncJournal(controller.database)
        payload = chosen.payload
        kind = chosen.kind
        stamp = chosen.updated_at
        if identity.collection == "activity" and kind != "delete":
            from personal_hub.sync.v2.activity import view

            current = view(session, record_id, heads)
            if current.undone_at:
                payload = dict(payload)
                payload["undone_at"] = current.undone_at.isoformat()
                stamp = max(chosen.updated_at, current.undone_at)
                payload["updated_at"] = stamp.isoformat()
        from personal_hub.sync.history import HISTORY_COLLECTIONS

        if (
            identity.collection in HISTORY_COLLECTIONS
            and kind != "delete"
            and any(h.kind == "delete" for h in heads)
        ):
            payload = dict(payload)
            payload["restored_at"] = datetime.now(UTC).isoformat()
            kind = "restore"
        operation = journal.append_in_session(
            session,
            identity,
            record_id=record_id,
            kind=kind,
            updated_at=stamp,
            payload=payload,
            source_revision=chosen.source_revision,
        )
        adapter.apply(session, (operation,))
        if not allowed():
            raise SyncPaused("Synchronization is paused.")
    adapter.after_commit()
    return operation


def restore_retained_history(controller, identity, record_id, *, allowed):
    """Explicit restoration carries original validated content and all delete parents."""
    from personal_hub.sync.history import HISTORY_COLLECTIONS
    from personal_hub.sync.v2.runtime import selected_collections

    if not allowed() or identity.collection not in selected_collections(controller):
        raise SyncPaused("Unlock Hub and enable sharing for this history collection first.")
    if identity.collection not in HISTORY_COLLECTIONS:
        raise ValueError("Choose a supported shared history collection.")
    adapter = NativeApply(controller)
    with (
        controller.metrics_repository.lock,
        controller.database.atomic_session(suppress_sync_capture=True) as session,
    ):
        require_bootstrap_ready(session, identity.collection)
        heads = record_heads(session, identity.profile_id, identity.collection, record_id)
        if not heads or not any(head.kind == "delete" for head in heads):
            raise ValueError("This shared identity is no longer deleted; refresh its state.")
        prior = retained_original(session, identity, record_id)
        payload = dict(prior.payload)
        now = datetime.now(UTC)
        payload["restored_at"] = now.isoformat()
        operation = SyncJournal(controller.database).append_in_session(
            session,
            identity,
            record_id=record_id,
            kind="restore",
            updated_at=now,
            payload=payload,
            source_revision=prior.source_revision,
        )
        adapter.apply(session, (operation,))
        if not allowed():
            raise SyncPaused("Synchronization is paused.")
    adapter.after_commit()
    return operation
