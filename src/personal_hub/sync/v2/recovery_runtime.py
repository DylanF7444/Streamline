"""Bounded user-requested recovery publication on the existing sync worker lane."""

from sqlalchemy import select

from personal_hub.storage.database import (
    HubSyncV2FamilyRow,
    HubSyncV2OutboxRow,
    HubSyncV2ReplicaObjectRow,
    HubSyncV2StreamRow,
)
from personal_hub.sync.v2.contracts import ReceiveCursor, StreamIdentity
from personal_hub.sync.v2.discovery import next_id
from personal_hub.sync.v2.engine import SliceComplete, _Budget, _Metered
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.journal import SyncJournal
from personal_hub.sync.v2.publication import validate_prepared
from personal_hub.sync.v2.recovery import create_checkpoint, publish_checkpoint
from personal_hub.sync.v2.replica import retain
from personal_hub.sync.v2.runtime import (
    V2_DIRECTORY,
    allowed_now,
    context_guard,
    selected_collections,
    writer_identity,
)
from personal_hub.sync.v2.transport import SyncPaused


def hydrate_owned(database, codec, profile, collections, *, check):
    """Recover the narrow crash window after publication and before cache retention."""
    journal = SyncJournal(database)
    for _ in range(256):
        check()
        with database.session() as session:
            known = select(HubSyncV2ReplicaObjectRow.object_id).where(
                HubSyncV2ReplicaObjectRow.kind == "objects",
                HubSyncV2ReplicaObjectRow.verified.is_(True),
            )
            row = session.scalar(
                select(HubSyncV2OutboxRow)
                .join(
                    HubSyncV2StreamRow,
                    HubSyncV2StreamRow.stream_key == HubSyncV2OutboxRow.stream_key,
                )
                .where(
                    HubSyncV2OutboxRow.published.is_(True),
                    HubSyncV2StreamRow.profile_id == profile,
                    HubSyncV2StreamRow.collection.in_(collections),
                    HubSyncV2OutboxRow.commit_id.not_in(known),
                )
                .limit(1)
            )
            if row is None:
                return
            identifier = row.commit_id
        prepared = journal.prepared(identifier)
        commit = validate_prepared(prepared, codec)
        identity = StreamIdentity.model_validate(
            commit.model_dump(include=set(StreamIdentity.model_fields))
        )
        previous = ReceiveCursor(
            **identity.model_dump(),
            last_sequence=commit.previous_sequence,
            commit_id=commit.previous_commit_id,
        )
        with database.session() as session:
            row = session.get(HubSyncV2OutboxRow, identifier)
            objects = dict(prepared.objects) | {
                identifier: prepared.commit_bytes,
                next_id(previous): row.index_bytes,
            }
            for operation in journal._prepared_operations(prepared, codec):
                if operation.family_id:
                    family = session.get(HubSyncV2FamilyRow, operation.family_id)
                    objects[operation.family_id] = family.encoded
            retain(
                session,
                objects,
                kind="objects",
                profile_id=profile,
                collection=identity.collection,
                commit_id=identifier,
                verified=True,
            )
    raise SliceComplete()


def run(hub, passphrase, *, allowed, fresh=False):
    if not allowed_now(hub, allowed):
        raise SyncPaused("Synchronization is paused.")
    from personal_hub.sync.v2.storage_budget import inspect_storage

    inspect_storage(hub)
    identity = writer_identity(hub)
    collections = selected_collections(hub)
    codec = ObjectCodec(passphrase)
    import time

    budget = _Budget(
        context_guard(hub, allowed, identity, collections),
        byte_limit=32 * 1024 * 1024,
        seconds=30,
        clock=time.monotonic,
    )

    def checked_allowed():
        budget.check()
        return True

    checkpoint = None
    try:
        hydrate_owned(hub.database, codec, identity.profile_id, collections, check=budget.check)
        checkpoint = create_checkpoint(
            hub.database, identity, codec, collections=collections, fresh=fresh
        )
        budget.check()
        complete = publish_checkpoint(
            hub.database,
            checkpoint,
            hub.sync_service.endpoint() / V2_DIRECTORY,
            codec,
            allowed=checked_allowed,
            meter=lambda adapter: _Metered(adapter, budget),
        )
        message = (
            "Recovery checkpoint verified and published."
            if complete
            else "The recovery checkpoint is already published."
        )
    except SliceComplete:
        message = "Recovery copying is saved and will resume in the next slice."
    hub.settings_repository.set("sync.v2.recovery_status", message)
    hub.settings_repository.set("sync.v2.recovery_pending", message.startswith("Recovery copying"))
    if message in {
        "Recovery checkpoint verified and published.",
        "The recovery checkpoint is already published.",
    }:
        from datetime import UTC, datetime

        hub.settings_repository.set("sync.v2.recovery_completed_at", datetime.now(UTC).isoformat())
    return message
