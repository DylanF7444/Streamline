"""Preserve connected native task/calendar baselines across paged bootstrap."""

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import select

from personal_hub.storage.database import (
    HubSyncV2BackfillRow,
    HubSyncV2FamilyRow,
    HubSyncV2OperationRow,
)
from personal_hub.sync.v2.capture import SPECS
from personal_hub.sync.v2.contracts import (
    MAX_FAMILY_BYTES,
    MAX_FAMILY_OPERATIONS,
    AtomicFamily,
    FamilyMember,
    canonical_json,
)
from personal_hub.sync.v2.journal import stream_key
from personal_hub.sync.v2.projection import project


def seeded(session, frozen, identity, record_id):
    baseline = frozen.execute(
        "SELECT local_sequence FROM hub_sync_v2_streams WHERE stream_key=?", (stream_key(identity),)
    ).fetchone()
    return (
        session.scalar(
            select(HubSyncV2OperationRow.sequence)
            .where(
                HubSyncV2OperationRow.stream_key == stream_key(identity),
                HubSyncV2OperationRow.record_id == record_id,
                HubSyncV2OperationRow.sequence > (baseline[0] if baseline else 0),
            )
            .limit(1)
        )
        is not None
    )


def seed_group(journal, session, frozen, state, identity, image, metadata):
    """None means ordinary row; otherwise all members are durable or none are."""
    if state.collection not in {"tasks", "calendar_imports", "calendar_events", "activity"}:
        return None
    spec = next(spec for spec in SPECS if spec.collection == state.collection)
    if seeded(session, frozen, identity, str(image[spec.keys[-1]])):
        return 0
    available = set(
        session.scalars(
            select(HubSyncV2BackfillRow.collection).where(
                HubSyncV2BackfillRow.snapshot_id == state.snapshot_id,
                HubSyncV2BackfillRow.completed.is_(False),
            )
        )
    )
    queries = []
    if state.collection in {"calendar_imports", "calendar_events"}:
        if not {"calendar_imports", "calendar_events"}.issubset(available):
            return None
        identifier = image["import_id"]
        group_key = "calendar:" + identifier
        queries = [
            (
                "calendar_imports",
                "SELECT * FROM hub_calendar_imports WHERE import_id=?",
                [identifier],
            ),
            (
                "calendar_events",
                "SELECT * FROM hub_imported_calendar_events WHERE import_id=? ORDER BY event_id",
                [identifier],
            ),
        ]
    else:
        if not {"tasks", "activity"}.issubset(available):
            return None
        task_id = image.get("task_id")
        if not task_id:
            return None
        task = (
            image
            if state.collection == "tasks"
            else frozen.execute("SELECT * FROM hub_tasks WHERE task_id=?", (task_id,)).fetchone()
        )
        if task is None:
            return None
        series = task["series_id"]
        group_key = "tasks:" + (series or task_id)
        predicate, argument = ("series_id=?", series) if series else ("task_id=?", task_id)
        queries = [
            (
                "tasks",
                "SELECT * FROM hub_tasks WHERE " + predicate + " ORDER BY task_id",
                [argument],
            ),
            (
                "activity",
                "SELECT a.* FROM hub_activity a JOIN hub_tasks t ON a.task_id=t.task_id WHERE t."
                + predicate
                + " ORDER BY a.entry_id",
                [argument],
            ),
        ]
    family_id = hashlib.sha256((state.snapshot_id + "/" + group_key).encode()).hexdigest()[:32]
    images, size = [], 0
    for collection, query, parameters in queries:
        if collection not in available:
            continue
        for row in frozen.execute(query, parameters):
            value = dict(row)
            size += len(json.dumps(value).encode())
            if size > MAX_FAMILY_BYTES or len(images) >= MAX_FAMILY_OPERATIONS:
                raise ValueError("A connected bootstrap family exceeds its atomic staging budget.")
            images.append((collection, value))
    if len(images) < 2:
        return None
    ranges = defaultdict(list)
    for collection, value in images:
        spec = next(spec for spec in SPECS if spec.collection == collection)
        member = identity.model_copy(update={"collection": collection})
        identifier = str(value[spec.keys[-1]])
        if seeded(session, frozen, member, identifier):
            raise ValueError(
                "A connected baseline was already partially seeded; review bootstrap recovery."
            )
        raw = SimpleNamespace(
            collection=collection,
            table_name=spec.table,
            action="insert",
            key_json=json.dumps([value[key] for key in spec.keys]),
            row_json=json.dumps({column: value[column] for column in spec.columns}),
            changed_at=datetime.now(UTC).isoformat(),
        )
        projected = project(metadata, raw, identity.device_id, bootstrap=True)
        operation = journal.append_in_session(
            session,
            member,
            **projected,
            parents=metadata.parents(member, projected["record_id"]),
            family_id=family_id,
        )
        ranges[member].append(operation.sequence)
    family = AtomicFamily(
        family_id=family_id,
        members=tuple(
            FamilyMember(
                **member.model_dump(), first_sequence=min(sequences), last_sequence=max(sequences)
            )
            for member, sequences in ranges.items()
        ),
    )
    session.add(
        HubSyncV2FamilyRow(family_id=family_id, manifest_json=canonical_json(family).decode())
    )
    return len(images)
