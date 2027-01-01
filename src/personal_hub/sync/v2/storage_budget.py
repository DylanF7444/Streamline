"""Device-local warnings/stops, independent of individual wire or history counts."""

import re
import shutil

from sqlalchemy import func, select

from personal_hub.storage.database import (
    HubSyncV2CheckpointItemRow,
    HubSyncV2CheckpointPageRow,
    HubSyncV2CheckpointRow,
    HubSyncV2ReplicaObjectRow,
)
from personal_hub.sync.v2.publication import PublicationError


def inspect_storage(hub):
    limit = hub.settings_repository.get("sync.v2.storage_limit_mib", 16_384)
    if type(limit) is not int or not 256 <= limit <= 65_536:
        raise PublicationError("Choose a valid device-local sync storage limit.")
    used = sum(
        path.stat().st_size
        for path in (
            hub.database.path,
            hub.database.path.with_name(hub.database.path.name + "-wal"),
        )
        if path.is_file()
    )
    free = shutil.disk_usage(hub.database.path.parent).free
    staging = hub.database.path.parent / "sync-v2-private-staging"
    if staging.is_symlink() or staging.is_junction():
        raise PublicationError("Private sync staging needs path repair.")
    if staging.exists():
        for index, path in enumerate(staging.iterdir()):
            if index >= 256 or path.is_symlink() or path.is_junction():
                raise PublicationError(
                    "Private sync staging exceeds its bounded catalog or needs repair."
                )
            if re.fullmatch(r"[a-f0-9]{32}\.db", path.name) and path.is_file():
                used += path.stat().st_size
    recovery = hub.settings.data_dir / "sync-v2-rejoin"
    if recovery.is_symlink() or recovery.is_junction():
        raise PublicationError("Private recovery storage needs path repair.")
    if recovery.exists():
        for index, directory in enumerate(recovery.iterdir()):
            if index >= 32 or directory.is_symlink() or directory.is_junction():
                raise PublicationError("Private recovery candidates need storage review.")
            if not re.fullmatch(r"[a-f0-9]{32}", directory.name) or not directory.is_dir():
                continue
            candidate = directory / "candidate"
            if candidate.is_symlink() or candidate.is_junction():
                raise PublicationError("Private recovery storage needs path repair.")
            for path in (
                directory / "original.sqlite",
                candidate / hub.settings.database_name,
                candidate / (hub.settings.database_name + "-wal"),
            ):
                if path.is_symlink() or path.is_junction():
                    raise PublicationError("Private recovery storage needs path repair.")
                if path.is_file():
                    used += path.stat().st_size
    with hub.database.session() as session:
        # Several checkpoints can reference one archived file; count each file once.
        files = (
            select(
                HubSyncV2CheckpointItemRow.cache_id,
                func.coalesce(
                    HubSyncV2CheckpointItemRow.archive_checkpoint_id,
                    HubSyncV2CheckpointItemRow.checkpoint_id,
                ).label("archive"),
            )
            .where(HubSyncV2CheckpointItemRow.copied.is_(True))
            .distinct()
            .subquery()
        )
        originals = session.scalar(
            select(func.coalesce(func.sum(func.length(HubSyncV2ReplicaObjectRow.content)), 0)).join(
                files, files.c.cache_id == HubSyncV2ReplicaObjectRow.id
            )
        )
        catalog_bytes = session.scalar(
            select(
                func.coalesce(func.sum(func.length(HubSyncV2CheckpointPageRow.content)), 0)
            ).where(HubSyncV2CheckpointPageRow.copied.is_(True))
        )
        root_bytes = session.scalar(
            select(func.coalesce(func.sum(func.length(HubSyncV2CheckpointRow.manifest_bytes)), 0))
        )
    replica_bytes = originals + catalog_bytes + root_bytes
    used += replica_bytes
    if free < 256 * 1024 * 1024 or used >= limit * 1024 * 1024:
        raise PublicationError(
            "Sync storage needs attention. Native history and all pending changes are retained."
        )
    return {
        "storage_used_mib": (used + 1024 * 1024 - 1) // (1024 * 1024),
        "storage_limit_mib": limit,
        "recovery_replica_mib": (replica_bytes + 1024 * 1024 - 1) // (1024 * 1024),
        "storage_warning": used >= limit * 1024 * 1024 * 0.75,
    }
