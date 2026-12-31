"""Native incremental projection with causal conflict retention and no absence deletes."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from personal_hub.storage.database import HubHistorySyncRow, HubSyncV2HeadRow, HubSyncV2OperationRow
from personal_hub.sync.contracts import SyncRecord, SyncSnapshot, SyncTombstone
from personal_hub.sync.history import HISTORY_COLLECTIONS
from personal_hub.sync.v2.contracts import Operation

EDITABLE = frozenset(
    {
        "tasks",
        "activity",
        "task_lists",
        "calendar_imports",
        "calendar_events",
        "reflections",
        "places",
        "visits",
        "settings",
        "watches",
        "feed_subscriptions",
    }
)


def record_heads(session, profile_id, collection, record_id):
    rows = session.scalars(
        select(HubSyncV2OperationRow)
        .join(
            HubSyncV2HeadRow,
            (HubSyncV2HeadRow.stream_key == HubSyncV2OperationRow.stream_key)
            & (HubSyncV2HeadRow.sequence == HubSyncV2OperationRow.sequence),
        )
        .where(
            HubSyncV2HeadRow.profile_id == profile_id,
            HubSyncV2HeadRow.collection == collection,
            HubSyncV2HeadRow.record_id == record_id,
        )
        .limit(33)
    )
    result = tuple(Operation.model_validate_json(r.operation_json) for r in rows)
    if len(result) > 32:
        raise ValueError("This record requires sync branch recovery.")
    return result


def choose_head(operations):
    """Deletes dominate concurrent branches; clocks never decide new causality.

    A deterministic provisional view is not user conflict resolution: all causal
    branches remain durable and editable conflicts remain visible until resolved.
    """
    return max(
        operations,
        key=lambda op: (
            op.kind == "delete",
            op.source_revision or 0,
            op.device_id,
            op.incarnation_id,
            op.sequence,
        ),
    )


class NativeApply:
    def __init__(self, controller):
        self.hub = controller
        self.derive_corrections = True

    def apply(self, session, operations):
        if not operations:
            return
        from personal_hub.sync.v2.native_locations import apply_new_locations

        if "locations" in self.hub.history_sync.selected() and apply_new_locations(
            session, operations
        ):
            return
        profile = operations[0].profile_id
        touched = {(op.collection, op.record_id) for op in operations}
        # Validate every received candidate, including a provisional losing branch.
        # Controller domain validation is offline and imports do not start providers.
        from personal_hub.calendar.local import CalendarImport, ImportedCalendarEvent
        from personal_hub.feeds.contracts import FeedSubscription
        from personal_hub.logging.contracts import ActivityEntry, ReflectionEntry
        from personal_hub.sync.history import (
            DEVICE_OWNED,
            SOURCED,
            SPECS,
            HistoryPayload,
            identity,
        )
        from personal_hub.tasks.contracts import HubTask, HubTaskList, TaskOccurrenceIdentity
        from personal_hub.watches.contracts import WatchDefinition

        models = {
            "tasks": HubTask,
            "task_lists": HubTaskList,
            "calendar_imports": CalendarImport,
            "calendar_events": ImportedCalendarEvent,
            "feed_subscriptions": FeedSubscription,
            "watches": WatchDefinition,
            "activity": ActivityEntry,
            "reflections": ReflectionEntry,
        }
        for operation in operations:
            if operation.kind == "delete":
                continue
            payload = dict(operation.payload)
            if operation.collection in HISTORY_COLLECTIONS:
                wrapper = HistoryPayload.model_validate(payload)
                value = SPECS[operation.collection][1].model_validate_json(json.dumps(wrapper.data))
                key = ([wrapper.source_id] if operation.collection in SOURCED else []) + [
                    str(getattr(value, SPECS[operation.collection][3]))
                ]
                if identity(operation.collection, key) != operation.record_id:
                    raise ValueError("History operation has a different native identity.")
                if operation.collection in SOURCED and (
                    not wrapper.source_id or wrapper.origin != wrapper.source_id
                ):
                    raise ValueError("History operation changed its source ownership.")
                if operation.collection in DEVICE_OWNED and wrapper.origin != value.device_id:
                    raise ValueError("History operation changed its original device.")
                if operation.source_revision != getattr(value, "revision", None):
                    raise ValueError("History operation revision does not match its native record.")
                if operation.kind == "restore" and wrapper.restored_at is None:
                    raise ValueError(
                        "History restoration requires its explicit restoration marker."
                    )
            elif operation.collection in models:
                occurrence = (
                    payload.pop("occurrence", None) if operation.collection == "tasks" else None
                )
                if occurrence:
                    TaskOccurrenceIdentity.model_validate_json(json.dumps(occurrence))
                model = models[operation.collection].model_validate_json(json.dumps(payload))
                identifier_field = {
                    "tasks": "task_id",
                    "task_lists": "list_id",
                    "calendar_imports": "import_id",
                    "calendar_events": "event_id",
                    "feed_subscriptions": "subscription_id",
                    "watches": "watch_id",
                    "activity": "entry_id",
                    "reflections": "reflection_id",
                }[operation.collection]
                if str(getattr(model, identifier_field)) != operation.record_id:
                    raise ValueError("Operation has a different native identity.")
                if (
                    operation.collection in {"activity", "reflections"}
                    and model.updated_at != operation.updated_at
                ):
                    raise ValueError("Logging operation has a different saved timestamp.")
            elif operation.collection == "settings":
                from personal_hub.sync.settings_scope import (
                    SYNCABLE_DYNAMIC_SETTINGS,
                    SYNCABLE_HUB_SETTINGS,
                )

                if (
                    set(payload) != {"key", "value"}
                    or payload["key"] != operation.record_id
                    or payload["key"] not in (SYNCABLE_DYNAMIC_SETTINGS | SYNCABLE_HUB_SETTINGS)
                ):
                    raise ValueError("Setting operation is not allowlisted.")
                if payload["key"] in SYNCABLE_HUB_SETTINGS:
                    from personal_hub.config import HubSettings

                    HubSettings.model_validate(
                        self.hub.settings.model_dump() | {payload["key"]: payload["value"]}
                    )
            elif operation.collection != "settings":
                raise ValueError("This device has no native adapter for the collection.")
        from personal_hub.sync.v2.activity import (
            correct_duplicates,
            validate_fact,
            validate_recurrence,
            view,
        )
        from personal_hub.sync.v2.journal import SyncJournal

        for operation in operations:
            validate_fact(session, operation)
            validate_recurrence(session, operation)
        if self.derive_corrections:
            touched |= correct_duplicates(session, SyncJournal(self.hub.database), profile, touched)
        records, tombstones = [], []
        for collection, identifier in sorted(touched):
            heads = record_heads(session, profile, collection, identifier)
            winner = choose_head(heads)
            stamp = winner.updated_at
            payload = winner.payload
            if collection == "activity" and winner.kind != "delete":
                entry = view(session, identifier, heads)
                payload, stamp = entry.model_dump(mode="json"), entry.updated_at
            if collection in HISTORY_COLLECTIONS:
                metadata = session.get(HubHistorySyncRow, (collection, identifier))
                # The native legacy suppression clock is a compatibility projection.
                # Causal authority remains in the original operation/head ledger.
                if metadata:
                    stamp = max(
                        stamp, metadata.updated_at.replace(tzinfo=UTC) + timedelta(microseconds=1)
                    )
                if winner.kind == "restore":
                    payload = dict(payload)
                    payload["restored_at"] = stamp.isoformat()
            if winner.kind == "delete":
                tombstones.append(
                    SyncTombstone(collection=collection, record_id=identifier, deleted_at=stamp)
                )
            else:
                records.append(
                    SyncRecord(
                        collection=collection,
                        record_id=identifier,
                        updated_at=stamp,
                        payload=payload,
                    )
                )
        snapshot = SyncSnapshot(
            profile_id=profile,
            device_id=self.hub.sync_service.device_id(),
            generated_at=datetime.now(UTC),
            records=tuple(records),
            tombstones=tuple(tombstones),
        )
        empty = snapshot.model_copy(update={"records": (), "tombstones": ()})
        self.hub._apply_sync_snapshot(snapshot, current=empty, incremental=True)

    def after_commit(self):
        # Persisted values are already authoritative. This refresh performs no
        # provider fetches and cannot roll back committed operation receipts.
        revised = self.hub.settings_repository.load_settings(defaults=self.hub.settings)
        self.hub._apply_runtime_settings(revised)
        if self.hub.container is not None and hasattr(self.hub.container, "settings"):
            self.hub.container.settings = revised
        self.hub._restore_feed_service(reset=True)
