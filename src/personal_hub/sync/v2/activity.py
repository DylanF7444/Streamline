"""Bounded completion correction; original facts/prose stay in the causal journal."""

import json
from datetime import UTC, timedelta

from sqlalchemy import func, select

from personal_hub.logging.contracts import ActivityEntry
from personal_hub.storage.database import (
    HubActivityRow,
    HubSyncV2ControlRow,
    HubSyncV2OperationRow,
    HubSyncV2StreamRow,
    HubTaskRow,
)
from personal_hub.sync.v2.contracts import MAX_FAMILY_OPERATIONS, RecordVersion, StreamIdentity

IMMUTABLE_FACTS = (
    "kind",
    "task_id",
    "occurrence_key",
    "title_snapshot",
    "description",
    "occurred_at",
    "created_at",
    "list_id",
    "list_name",
    "tags",
)


def validate_fact(session, operation):
    """A deleted native row does not permit rewriting an older completion fact."""
    if operation.collection != "activity" or operation.kind == "delete":
        return
    incoming = ActivityEntry.model_validate_json(json.dumps(operation.payload))
    previous = session.scalar(
        select(HubSyncV2OperationRow)
        .join(HubSyncV2StreamRow, HubSyncV2StreamRow.stream_key == HubSyncV2OperationRow.stream_key)
        .where(
            HubSyncV2StreamRow.profile_id == operation.profile_id,
            HubSyncV2StreamRow.collection == "activity",
            HubSyncV2OperationRow.record_id == operation.record_id,
            func.json_extract(HubSyncV2OperationRow.operation_json, "$.kind") != "delete",
        )
        .order_by(HubSyncV2OperationRow.stream_key, HubSyncV2OperationRow.sequence)
        .limit(1)
    )
    if previous:
        from personal_hub.sync.v2.contracts import Operation

        original = Operation.model_validate_json(previous.operation_json)
        if original.payload is not None:
            saved = ActivityEntry.model_validate_json(json.dumps(original.payload))
            if saved.kind == "task_completion" and any(
                getattr(saved, field) != getattr(incoming, field) for field in IMMUTABLE_FACTS
            ):
                raise ValueError("Sync cannot rewrite a retained completion fact.")


def view(session, identifier, heads):
    from personal_hub.sync.v2.native import choose_head

    chosen = choose_head(heads)
    if chosen.kind == "delete":
        return None
    entry = ActivityEntry.model_validate_json(json.dumps(chosen.payload))
    corrections = [
        ActivityEntry.model_validate_json(json.dumps(head.payload)).undone_at
        for head in heads
        if head.kind != "delete"
    ]
    native = session.get(HubActivityRow, identifier)
    if native and native.undone_at:
        corrections.append(native.undone_at.replace(tzinfo=UTC))
    corrections = [stamp for stamp in corrections if stamp is not None]
    if corrections and entry.kind == "task_completion":
        correction = max(corrections)
        entry = entry.model_copy(
            update={"undone_at": correction, "updated_at": max(entry.updated_at, correction)}
        )
    return entry


def correct_duplicates(session, journal, profile, touched):
    """Derived corrections are real durable operations, retaining the fact's origin.

    They consume only the chosen version, so concurrent notes remain unresolved.
    Replicas/checkpoints carry these corrections rather than depending on one PC's
    transient native projection. Ordinary imports never generate sensor observations.
    """
    from personal_hub.sync.v2.native import choose_head, record_heads

    identifiers = {identifier for collection, identifier in touched if collection == "activity"}
    if not identifiers:
        return set()
    entries, task_ids = {}, set()
    for identifier in identifiers:
        heads = record_heads(session, profile, "activity", identifier)
        entry = view(session, identifier, heads)
        if entry and entry.kind == "task_completion":
            entries[identifier] = entry
            task_ids.add(str(entry.task_id))
    for offset in range(0, len(task_ids), 400):
        chunk = sorted(task_ids)[offset : offset + 400]
        for row in session.scalars(
            select(HubActivityRow)
            .where(
                HubActivityRow.task_id.in_(chunk),
                HubActivityRow.kind == "task_completion",
                HubActivityRow.undone_at.is_(None),
            )
            .limit(MAX_FAMILY_OPERATIONS + 1)
        ):
            if row.entry_id not in entries and row.entry_id not in identifiers:
                heads = record_heads(session, profile, "activity", row.entry_id)
                if heads:
                    entry = view(session, row.entry_id, heads)
                    if entry:
                        entries[row.entry_id] = entry
        if len(entries) > MAX_FAMILY_OPERATIONS:
            raise ValueError("Completion correction exceeds its bounded native unit.")
    groups = {}
    for identifier, entry in entries.items():
        if entry.undone_at is None:
            groups.setdefault((entry.task_id, entry.occurrence_key), []).append((identifier, entry))
    control = session.get(HubSyncV2ControlRow, 1)
    if control is None or not control.enabled:
        raise ValueError("Completion correction requires an active local journal.")
    identity = StreamIdentity(
        profile_id=control.profile_id,
        device_id=control.device_id,
        incarnation_id=control.incarnation_id,
        collection="activity",
    )
    corrected = set()
    for group in groups.values():
        if len(group) < 2:
            continue
        ranked = sorted(group, key=lambda item: (item[1].occurred_at, item[0]), reverse=True)
        winner = ranked[0][1]
        for identifier, entry in ranked[1:]:
            heads = record_heads(session, profile, "activity", identifier)
            chosen = choose_head(heads)
            stamp = max(entry.updated_at + timedelta(microseconds=1), winner.updated_at)
            revised = entry.model_copy(update={"undone_at": stamp, "updated_at": stamp})
            journal.append_in_session(
                session,
                identity,
                record_id=identifier,
                kind="upsert",
                updated_at=stamp,
                payload=revised.model_dump(mode="json"),
                parents=(
                    RecordVersion(
                        device_id=chosen.device_id,
                        incarnation_id=chosen.incarnation_id,
                        sequence=chosen.sequence,
                    ),
                ),
            )
            corrected.add(("activity", identifier))
    return corrected


def validate_recurrence(session, operation):
    if operation.collection != "tasks" or operation.kind == "delete":
        return
    occurrence = operation.payload.get("occurrence")
    if not occurrence:
        return
    existing = session.scalar(
        select(HubTaskRow.task_id)
        .where(
            HubTaskRow.series_id == occurrence["series_id"],
            HubTaskRow.occurrence_index == occurrence["occurrence_index"],
            HubTaskRow.task_id != operation.record_id,
        )
        .limit(1)
    )
    if existing:
        raise ValueError(
            "Legacy recurrence identities require explicit reconciliation; both versions are retained."
        )
