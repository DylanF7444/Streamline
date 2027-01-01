"""Application integration and explicit, backed-up migration from legacy sync."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from personal_hub.sync.contracts import SyncResult
from personal_hub.sync.history import HISTORY_COLLECTIONS
from personal_hub.sync.v2.capture import configure_capture
from personal_hub.sync.v2.conflict_index import count_conflicts
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.transport import SyncPaused
from personal_hub.sync.v2.uploads import UPLOAD_DIRECTORY

V2_DIRECTORY = ".personal-hub-sync-v2"
# Every checkpoint adds folders that nothing removes. The originals stay in the
# objects folder and in this device's database between checkpoints.
RECOVERY_INTERVAL = timedelta(days=1)
# This PC records these all day. Every publication is at least three files that
# nothing removes, so automatic slices publish them together instead of each minute.
BATCHED_COLLECTIONS = frozenset({"app_usage", "site_usage", "media_usage", "usage_events"})
BATCH_INTERVAL = timedelta(minutes=15)


def allowed_now(hub, allowed):
    return (
        allowed()
        and not hub.is_closed
        and not hub.metrics_locked
        and not hub.network_refresh_paused
        and not hub.settings.privacy_masking
    )


def selected_collections(hub):
    from typing import get_args

    from personal_hub.sync.contracts import SyncCollection

    selected = (
        frozenset(get_args(SyncCollection)) - HISTORY_COLLECTIONS - {"reflections"}
    ) | hub.history_sync.selected()
    if hub.settings_repository.get("logging.sync_reflections", False) is True:
        selected |= {"reflections"}
    return frozenset(selected)


def writer_identity(hub, collection="tasks"):
    settings = hub.settings_repository
    profile, incarnation = settings.get("sync.profile_id"), settings.get("sync.v2.incarnation")
    if not isinstance(profile, str) or not isinstance(incarnation, str):
        raise ValueError("Upgrade this sync profile before running version 2.")
    return StreamIdentity(
        profile_id=profile,
        device_id=hub.sync_service.device_id(),
        incarnation_id=incarnation,
        collection=collection,
    )


def context_guard(hub, allowed, identity, collections):
    """Recheck committed setup changes without a SQL read for every I/O chunk."""
    seen, permitted = None, False
    expected = hub.settings_repository.get("sync.v2.context")

    def check():
        nonlocal seen, permitted
        if not allowed_now(hub, allowed):
            return False
        if hub.database.settings_revision != seen:
            with hub.database.operation_lock:
                status = hub.sync_service.status(inspect_folder=False)
                current = {
                    "endpoint": status.endpoint,
                    "protected": status.passphrase_required,
                    "profile": hub.settings_repository.get("sync.profile_id"),
                }
                permitted = (
                    status.enabled
                    and current == expected
                    and writer_identity(hub) == identity
                    and selected_collections(hub) == collections
                )
                seen = hub.database.settings_revision
        return permitted

    return check


def _batch_position(hub, identity, collections):
    """Published and queued operation totals, and collections with an unfinished file set."""
    from sqlalchemy import func, select

    from personal_hub.storage.database import HubSyncV2OutboxRow, HubSyncV2StreamRow

    own = (
        HubSyncV2StreamRow.profile_id == identity.profile_id,
        HubSyncV2StreamRow.device_id == identity.device_id,
        HubSyncV2StreamRow.incarnation_id == identity.incarnation_id,
        HubSyncV2StreamRow.collection.in_(collections),
    )
    with hub.database.session() as session:
        local, published = session.execute(
            select(
                func.coalesce(func.sum(HubSyncV2StreamRow.local_sequence), 0),
                func.coalesce(func.sum(HubSyncV2StreamRow.published_sequence), 0),
            ).where(*own)
        ).one()
        unfinished = frozenset(
            session.scalars(
                select(HubSyncV2StreamRow.collection)
                .join(
                    HubSyncV2OutboxRow,
                    HubSyncV2OutboxRow.stream_key == HubSyncV2StreamRow.stream_key,
                )
                .where(*own, HubSyncV2OutboxRow.published.is_(False))
                .distinct()
            )
        )
    return published, local - published, unfinished


def _batch_due(hub, now):
    saved = hub.settings_repository.get("sync.v2.batch_published_at")
    try:
        elapsed = now - datetime.fromisoformat(saved)
    except (TypeError, ValueError):
        return True
    # A clock that moved back must not hold the queue.
    return not timedelta(0) <= elapsed < BATCH_INTERVAL


def run(hub, passphrase, *, now, allowed, automatic=False):
    if not allowed_now(hub, allowed):
        raise SyncPaused("Synchronization is paused.")
    from personal_hub.sync.v2.storage_budget import inspect_storage

    storage = inspect_storage(hub)
    status = hub.sync_service.status(inspect_folder=False)
    if not status.enabled or status.endpoint is None:
        raise ValueError("Enable the configured sync folder first.")
    context = {
        "endpoint": status.endpoint,
        "protected": status.passphrase_required,
        "profile": hub.settings_repository.get("sync.profile_id"),
    }
    if hub.settings_repository.get("sync.v2.context") != context:
        raise ValueError("The incremental profile context changed; use the recovery workflow.")
    collections = selected_collections(hub)
    identity = writer_identity(hub)
    engine = IncrementalSyncEngine(
        hub,
        hub.sync_service.endpoint() / V2_DIRECTORY,
        identity,
        ObjectCodec(passphrase),
        collections=collections,
        allowed=context_guard(hub, allowed, identity, collections),
        uploads=hub.sync_service.endpoint() / UPLOAD_DIRECTORY,
    )
    batched = collections & BATCHED_COLLECTIONS
    published_before, _, unfinished = _batch_position(hub, identity, batched)
    held = frozenset() if not automatic or _batch_due(hub, now) else batched - unfinished
    result = engine.run(held=held)
    published_after, waiting_batch, _ = _batch_position(hub, identity, batched)
    if published_after > published_before and not waiting_batch:
        hub.settings_repository.set("sync.v2.batch_published_at", now.isoformat())
    conflicts = count_conflicts(hub.database, context["profile"])
    from sqlalchemy import func, select

    from personal_hub.storage.database import (
        HubSyncV2BackfillRow,
        HubSyncV2ChangeRow,
        HubSyncV2OutboxObjectRow,
        HubSyncV2OutboxRow,
        HubSyncV2StreamRow,
    )

    with hub.database.session() as session:
        own = select(HubSyncV2StreamRow.stream_key).where(
            HubSyncV2StreamRow.profile_id == identity.profile_id,
            HubSyncV2StreamRow.device_id == identity.device_id,
            HubSyncV2StreamRow.incarnation_id == identity.incarnation_id,
            HubSyncV2StreamRow.collection.in_(collections),
        )
        queued = session.scalar(
            own.with_only_columns(
                func.coalesce(
                    func.sum(
                        func.max(
                            HubSyncV2StreamRow.local_sequence
                            - HubSyncV2StreamRow.published_sequence,
                            0,
                        )
                    ),
                    0,
                )
            )
        )
        publications = session.scalar(
            select(func.count())
            .select_from(HubSyncV2OutboxRow)
            .where(HubSyncV2OutboxRow.published.is_(False), HubSyncV2OutboxRow.stream_key.in_(own))
        )
        queued_commits = select(HubSyncV2OutboxRow.commit_id).where(
            HubSyncV2OutboxRow.published.is_(False), HubSyncV2OutboxRow.stream_key.in_(own)
        )
        ready_bytes = session.scalar(
            select(func.coalesce(func.sum(func.length(HubSyncV2OutboxObjectRow.content)), 0)).where(
                HubSyncV2OutboxObjectRow.commit_id.in_(queued_commits)
            )
        )
        ready_bytes += session.scalar(
            select(
                func.coalesce(
                    func.sum(
                        func.length(HubSyncV2OutboxRow.commit_bytes)
                        + func.length(HubSyncV2OutboxRow.index_bytes)
                    ),
                    0,
                )
            ).where(HubSyncV2OutboxRow.commit_id.in_(queued_commits))
        )
        native_changes = session.scalar(
            select(func.count())
            .select_from(HubSyncV2ChangeRow)
            .where(HubSyncV2ChangeRow.collection.in_(collections))
        )
        baseline = list(
            session.scalars(
                select(HubSyncV2BackfillRow.collection).where(
                    HubSyncV2BackfillRow.completed.is_(False),
                    HubSyncV2BackfillRow.collection.in_(collections),
                )
            )
        )
    progress = {
        **storage,
        "published_batches": result.published,
        "applied_operations": result.applied,
        "transferred_bytes": result.transferred_bytes,
        "catch_up_pending": result.pending,
        "waiting_channels": len(result.waiting),
        "writer_retired": result.retired,
        "conflicts": conflicts,
        "queued_operations": queued,
        "queued_publications": publications,
        "prepared_outbound_bytes": ready_bytes,
        "native_changes": native_changes,
        "bootstrap_collections": baseline,
        "peer_count": result.peers,
        "confirmed_peer_sequences": result.confirmed_peer_sequences,
        # A slice that ran out of time keeps the last complete answer.
        "phone_uploads": result.phone_uploads
        or (hub.settings_repository.get("sync.v2.progress", {}) or {}).get("phone_uploads"),
        "message": (
            "This writer is retired. Local edits are retained; use explicit checkpoint rejoin."
            if result.retired
            else "Catch-up is queued for the next slice."
            if result.pending
            else "This sync slice completed."
        )
        + (
            " Some channels are waiting for complete valid files or dependencies."
            if result.waiting
            else ""
        )
        + (
            " Screen time is queued and sent about every 15 minutes."
            if held and waiting_batch
            else ""
        )
        + " Folder publication is separate from peer application.",
    }
    with hub.database.atomic_session():
        hub.settings_repository.set("sync.v2.progress", progress)
        hub.settings_repository.set("sync.last_sync_at", now.isoformat())
        hub.settings_repository.set("sync.remote_device_count", result.peers)
        hub.settings_repository.delete("sync.last_error")
        if result.published or result.applied:
            from sqlalchemy import select

            from personal_hub.storage.database import HubSyncV2BackfillRow, HubSyncV2StreamRow

            with hub.database.session() as session:
                ready = not session.scalar(
                    select(HubSyncV2BackfillRow.collection)
                    .where(HubSyncV2BackfillRow.completed.is_(False))
                    .limit(1)
                ) and not session.scalar(
                    select(HubSyncV2StreamRow.stream_key)
                    .where(
                        HubSyncV2StreamRow.profile_id == context["profile"],
                        HubSyncV2StreamRow.device_id == engine.identity.device_id,
                        HubSyncV2StreamRow.incarnation_id == engine.identity.incarnation_id,
                        HubSyncV2StreamRow.collection.in_(collections),
                        HubSyncV2StreamRow.local_sequence > HubSyncV2StreamRow.published_sequence,
                    )
                    .limit(1)
                )
            completed = hub.settings_repository.get("sync.v2.recovery_completed_at")
            try:
                last = datetime.fromisoformat(completed) if isinstance(completed, str) else None
                due = last is None or now - last >= RECOVERY_INTERVAL
            except (TypeError, ValueError):
                due = True
            if due and ready:
                hub.settings_repository.set("sync.v2.recovery_pending", True)
    return SyncResult(
        profile_id=context["profile"],
        completed_at=now,
        remote_device_count=result.peers,
        record_count=result.applied,
        conflict_count=conflicts,
    )


def activate(hub, passphrase, *, allowed):
    """Call under the controller's sync guard, after the legacy reconciliation."""
    if not allowed_now(hub, allowed):
        raise SyncPaused("Synchronization is paused.")
    codec = ObjectCodec(passphrase)
    del codec
    settings = hub.settings_repository
    if settings.get("sync.v2.enabled", False) is True:
        return
    status = hub.sync_service.status(inspect_folder=False)
    if not status.enabled or not status.endpoint:
        raise ValueError("Configure shared-folder sync first.")
    backup = hub.settings.backups_dir / (
        "before-sync-v2-"
        + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid4().hex[:8]
        + ".sqlite.gz"
    )
    hub.database.backup(backup)
    if not allowed_now(hub, allowed):
        raise SyncPaused("Synchronization is paused.")
    from personal_hub.sync.crypto import SYNC_BUNDLE_MAX_BYTES, decrypt_snapshot
    from personal_hub.sync.service import FileSyncEngine

    engine = FileSyncEngine(hub.sync_service.endpoint(), device_id=hub.sync_service.device_id())
    path = engine.shard_path
    staged = settings.get("sync.v2.legacy_staged")
    paged = isinstance(staged, dict) and all(
        staged.get(key) == value
        for key, value in {
            "profile": settings.get("sync.profile_id"),
            "device": engine.device_id,
            "endpoint": str(hub.sync_service.endpoint()),
        }.items()
    )
    if path.is_symlink() or path.is_junction() or (not paged and not path.is_file()):
        raise ValueError("A verified legacy reconciliation must precede the upgrade.")
    legacy = None
    if not paged:
        with path.open("rb") as source:
            encoded = source.read(SYNC_BUNDLE_MAX_BYTES + 1)
        legacy = decrypt_snapshot(encoded, passphrase)
        if (
            legacy.profile_id != settings.get("sync.profile_id")
            or legacy.device_id != engine.device_id
        ):
            raise ValueError("The reconciled legacy identity does not match this profile.")
    from sqlalchemy import delete

    from personal_hub.storage.database import HubSyncV2LegacyDeletionRow

    with hub.database.atomic_session() as session:
        settings.set("sync.v2.incarnation", uuid4().hex)
        settings.set(
            "sync.v2.context",
            {
                "endpoint": status.endpoint,
                "protected": status.passphrase_required,
                "profile": settings.get("sync.profile_id"),
            },
        )
        settings.set("sync.v2.enabled", True)
        settings.set("sync.v2.legacy_upgrade_pending", True)
        configure_capture(hub.database, writer_identity(hub), selected_collections(hub))
        selected = selected_collections(hub)
        if legacy is not None:
            session.execute(
                delete(HubSyncV2LegacyDeletionRow).where(
                    HubSyncV2LegacyDeletionRow.profile_id == legacy.profile_id
                )
            )
            for tombstone in legacy.tombstones:
                if tombstone.collection in selected:
                    session.add(
                        HubSyncV2LegacyDeletionRow(
                            profile_id=legacy.profile_id,
                            collection=tombstone.collection,
                            record_id=tombstone.record_id,
                            deleted_at=tombstone.deleted_at.replace(tzinfo=None),
                        )
                    )
        settings.delete("sync.v2.legacy_staged")
