"""Fixed recovery metadata boundary and resumable encryption outside native locks."""

import hashlib
import json
from uuid import uuid4

from sqlalchemy import String, func, insert, literal, select

from personal_hub.storage.database import (
    HubSyncV2CheckpointItemRow,
    HubSyncV2CheckpointPageRow,
    HubSyncV2CheckpointRow,
    HubSyncV2ReplicaObjectRow,
    HubSyncV2StreamRow,
)
from personal_hub.sync.v2.contracts import ReceiveCursor, StreamIdentity, canonical_json
from personal_hub.sync.v2.publication import PublicationError
from personal_hub.sync.v2.recovery import (
    CatalogEntry,
    CatalogPage,
    CatalogRange,
    CoveragePage,
    ObjectReference,
    RecoveryAnnouncement,
    RecoveryManifest,
    _encode,
    announcement_id,
)

MAX_CHECKPOINT_OBJECTS = 1_048_576


def _shared_archive(session, checkpoint_id):
    """The archive that already holds most of the latest checkpoint's originals.

    Each archive can spread over 256 bucket folders. Folder sync tools check every
    folder on every run, so later checkpoints add files to this one.
    """
    archive = func.coalesce(
        HubSyncV2CheckpointItemRow.archive_checkpoint_id, HubSyncV2CheckpointItemRow.checkpoint_id
    )
    return session.scalar(
        select(archive)
        .where(
            HubSyncV2CheckpointItemRow.checkpoint_id == checkpoint_id,
            HubSyncV2CheckpointItemRow.copied.is_(True),
        )
        .group_by(archive)
        .order_by(func.count().desc(), archive)
        .limit(1)
    )


def freeze(database, identity, *, collections, fresh=False):
    with database.atomic_session(suppress_sync_capture=True) as session:
        pending = session.scalar(
            select(HubSyncV2CheckpointRow)
            .where(
                HubSyncV2CheckpointRow.profile_id == identity.profile_id,
                HubSyncV2CheckpointRow.device_id == identity.device_id,
                HubSyncV2CheckpointRow.incarnation_id == identity.incarnation_id,
                HubSyncV2CheckpointRow.published.is_(False),
            )
            .limit(1)
        )
        if pending:
            if set(json.loads(pending.collections_json)) != set(collections):
                raise PublicationError(
                    "Review the unfinished recovery checkpoint after changing sharing choices."
                )
            return pending.checkpoint_id
        eligible = select(HubSyncV2ReplicaObjectRow.id).where(
            HubSyncV2ReplicaObjectRow.profile_id == identity.profile_id,
            HubSyncV2ReplicaObjectRow.verified.is_(True),
            (HubSyncV2ReplicaObjectRow.collection.in_(collections))
            | (HubSyncV2ReplicaObjectRow.kind == "registry"),
        )
        count = session.scalar(select(func.count()).select_from(eligible.subquery()))
        if not 1 <= count <= MAX_CHECKPOINT_OBJECTS:
            raise PublicationError(
                "The recovery catalog is empty or exceeds its supported object count; originals remain intact."
            )
        latest = session.scalar(
            select(HubSyncV2CheckpointRow)
            .where(
                HubSyncV2CheckpointRow.profile_id == identity.profile_id,
                HubSyncV2CheckpointRow.device_id == identity.device_id,
                HubSyncV2CheckpointRow.incarnation_id == identity.incarnation_id,
                HubSyncV2CheckpointRow.published.is_(True),
            )
            .order_by(HubSyncV2CheckpointRow.created_at.desc())
            .limit(1)
        )
        if (
            not fresh
            and latest
            and set(json.loads(latest.collections_json)) == set(collections)
            and RecoveryManifest.model_validate_json(latest.manifest_json).object_count == count
        ):
            return latest.checkpoint_id
        checkpoint_id = uuid4().hex
        previous_archive = (
            select(
                func.coalesce(
                    HubSyncV2CheckpointItemRow.archive_checkpoint_id,
                    HubSyncV2CheckpointItemRow.checkpoint_id,
                )
            )
            .join(
                HubSyncV2CheckpointRow,
                HubSyncV2CheckpointRow.checkpoint_id == HubSyncV2CheckpointItemRow.checkpoint_id,
            )
            .where(
                HubSyncV2CheckpointItemRow.cache_id == HubSyncV2ReplicaObjectRow.id,
                HubSyncV2CheckpointItemRow.copied.is_(True),
                HubSyncV2CheckpointRow.published.is_(True),
                HubSyncV2CheckpointRow.profile_id == identity.profile_id,
                HubSyncV2CheckpointRow.device_id == identity.device_id,
                HubSyncV2CheckpointRow.incarnation_id == identity.incarnation_id,
            )
            .order_by(HubSyncV2CheckpointRow.created_at.desc())
            .limit(1)
            .correlate(HubSyncV2ReplicaObjectRow)
            .scalar_subquery()
        )
        shared_archive = _shared_archive(session, latest.checkpoint_id) if latest else None
        session.execute(
            insert(HubSyncV2CheckpointItemRow).from_select(
                ["checkpoint_id", "cache_id", "copied", "archive_checkpoint_id"],
                eligible.with_only_columns(
                    literal(checkpoint_id),
                    HubSyncV2ReplicaObjectRow.id,
                    literal(False),
                    func.coalesce(previous_archive, literal(shared_archive, String)),
                ),
            )
        )
        cursors = []
        for stream in session.scalars(
            select(HubSyncV2StreamRow)
            .where(
                HubSyncV2StreamRow.profile_id == identity.profile_id,
                HubSyncV2StreamRow.collection.in_(collections),
            )
            .order_by(HubSyncV2StreamRow.stream_key)
        ):
            own = (stream.device_id, stream.incarnation_id) == (
                identity.device_id,
                identity.incarnation_id,
            )
            sequence = stream.published_sequence if own else stream.received_sequence
            commit = stream.published_commit_id if own else stream.received_commit_id
            if not sequence:
                continue
            original = session.scalar(
                eligible.where(
                    HubSyncV2ReplicaObjectRow.kind == "objects",
                    HubSyncV2ReplicaObjectRow.object_id == commit,
                ).limit(1)
            )
            if original is None:
                raise PublicationError(
                    "A covered prefix is missing original verified files; repair the replica first."
                )
            cursors.append(
                ReceiveCursor(
                    **StreamIdentity.model_validate_json(stream.identity_json).model_dump(),
                    last_sequence=sequence,
                    commit_id=commit,
                ).model_dump(mode="json")
            )
            if len(cursors) > 2048:
                raise PublicationError("The recovery coverage exceeds its supported stream count.")
        previous = session.scalar(
            select(HubSyncV2CheckpointRow.checkpoint_id)
            .where(
                HubSyncV2CheckpointRow.profile_id == identity.profile_id,
                HubSyncV2CheckpointRow.device_id == identity.device_id,
                HubSyncV2CheckpointRow.incarnation_id == identity.incarnation_id,
                HubSyncV2CheckpointRow.published.is_(True),
            )
            .order_by(HubSyncV2CheckpointRow.created_at.desc())
            .limit(1)
        )
        state = {
            "phase": "leaves",
            "after_kind": "",
            "after_id": "",
            "ranges": [],
            "next_ranges": [],
            "offset": 0,
            "coverage": cursors,
            "coverage_references": [],
            "object_count": count,
            "level": 0,
        }
        state["registrations"] = list(
            session.scalars(
                eligible.with_only_columns(HubSyncV2ReplicaObjectRow.object_id).where(
                    HubSyncV2ReplicaObjectRow.kind == "registry"
                )
            )
        )
        if len(state["registrations"]) > 64:
            raise PublicationError("The recovery writer catalog exceeds its metadata budget.")
        session.add(
            HubSyncV2CheckpointRow(
                checkpoint_id=checkpoint_id,
                profile_id=identity.profile_id,
                device_id=identity.device_id,
                incarnation_id=identity.incarnation_id,
                collections_json=json.dumps(sorted(collections)),
                manifest_json=json.dumps(state),
                manifest_bytes=b"",
                previous_checkpoint_id=previous,
                announcement_id=announcement_id(
                    identity.profile_id, identity.device_id, identity.incarnation_id, previous
                ),
                announcement_bytes=b"",
            )
        )
        return checkpoint_id


def build_step(database, checkpoint_id, codec):
    """At most one 256-entry leaf/128-child index/256-cursor page per step."""
    with database.session() as session:
        row = session.get(HubSyncV2CheckpointRow, checkpoint_id)
        if row is None:
            raise PublicationError("The recovery checkpoint is not in this device's queue.")
        if row.manifest_bytes:
            return False
        original = row.manifest_json
        state = json.loads(original)
        header = (
            row.profile_id,
            row.device_id,
            row.incarnation_id,
            row.previous_checkpoint_id,
            json.loads(row.collections_json),
        )
        metadata = []
        if state["phase"] == "leaves":
            cached = HubSyncV2ReplicaObjectRow
            metadata = session.execute(
                select(
                    cached.kind,
                    cached.object_id,
                    cached.collection,
                    cached.sha256,
                    func.length(cached.content),
                    HubSyncV2CheckpointItemRow.archive_checkpoint_id,
                )
                .join(HubSyncV2CheckpointItemRow, HubSyncV2CheckpointItemRow.cache_id == cached.id)
                .where(
                    HubSyncV2CheckpointItemRow.checkpoint_id == checkpoint_id,
                    (cached.kind > state["after_kind"])
                    | (
                        (cached.kind == state["after_kind"])
                        & (cached.object_id > state["after_id"])
                    ),
                )
                .order_by(cached.kind, cached.object_id)
                .limit(256)
            ).all()
    page, reference, manifest, announcement = None, None, None, None
    if state["phase"] == "leaves":
        if metadata:
            entries = tuple(
                CatalogEntry(
                    kind=kind,
                    object_id=identifier,
                    collection=collection,
                    sha256=digest,
                    byte_count=size,
                    archive_checkpoint_id=archive,
                )
                for kind, identifier, collection, digest, size, archive in metadata
            )
            page = CatalogPage(items=entries)
            first, last = entries[0].key, entries[-1].key
            state["after_kind"], state["after_id"] = metadata[-1][0], metadata[-1][1]
        else:
            state["phase"], state["offset"] = "indexes", 0
    elif state["phase"] == "indexes":
        if len(state["ranges"]) == 1:
            state["phase"], state["offset"] = "coverage", 0
        else:
            offset = state["offset"]
            children = tuple(
                CatalogRange.model_validate_json(json.dumps(value))
                for value in state["ranges"][offset : offset + 128]
            )
            page = CatalogPage(children=children)
            first, last = children[0].first_key, children[-1].last_key
            state["offset"] += len(children)
    elif state["phase"] == "coverage":
        offset = state["offset"]
        if offset < len(state["coverage"]):
            cursors = tuple(
                ReceiveCursor.model_validate_json(json.dumps(value))
                for value in state["coverage"][offset : offset + 256]
            )
            page = CoveragePage(cursors=cursors)
            state["offset"] += len(cursors)
        else:
            profile, device, incarnation, previous, collections = header
            manifest = RecoveryManifest(
                checkpoint_id=checkpoint_id,
                previous_checkpoint_id=previous,
                profile_id=profile,
                replica_device_id=device,
                replica_incarnation_id=incarnation,
                catalog=CatalogRange.model_validate_json(json.dumps(state["ranges"][0])),
                coverage=tuple(
                    ObjectReference.model_validate_json(json.dumps(value))
                    for value in state["coverage_references"]
                ),
                collections=tuple(collections),
                object_count=state["object_count"],
                registrations=tuple(state["registrations"]),
            )
            announcement = RecoveryAnnouncement(
                profile_id=profile,
                replica_device_id=device,
                replica_incarnation_id=incarnation,
                previous_checkpoint_id=previous,
                checkpoint_id=checkpoint_id,
            )
    else:
        raise PublicationError("The recovery builder position is invalid.")
    # Slow protection work never holds the native database operation lock.
    content = _encode(codec, page) if page else None
    if page:
        # Same first two characters as the root: one bucket folder per catalog.
        identifier = checkpoint_id[:2] + uuid4().hex[2:]
        fields = dict(
            object_id=identifier,
            byte_count=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )
        if isinstance(page, CatalogPage):
            reference = CatalogRange(**fields, first_key=first, last_key=last).model_dump(
                mode="json"
            )
            if page.items:
                state["ranges"].append(reference)
            else:
                state["next_ranges"].append(reference)
                if state["offset"] == len(state["ranges"]):
                    state["ranges"], state["next_ranges"], state["offset"] = (
                        state["next_ranges"],
                        [],
                        0,
                    )
                    state["level"] += 1
                    if state["level"] > 3:
                        raise PublicationError("The recovery catalog exceeds its supported depth.")
        else:
            state["coverage_references"].append(ObjectReference(**fields).model_dump(mode="json"))
    manifest_bytes = _encode(codec, manifest) if manifest else None
    announcement_bytes = _encode(codec, announcement) if announcement else None
    with database.session() as session:
        row = session.get(HubSyncV2CheckpointRow, checkpoint_id)
        if row.manifest_json != original or row.manifest_bytes:
            raise PublicationError(
                "Another worker changed recovery preparation; retry the saved queue."
            )
        if page:
            session.add(
                HubSyncV2CheckpointPageRow(
                    object_id=identifier, checkpoint_id=checkpoint_id, content=content
                )
            )
        if manifest:
            row.manifest_json, row.manifest_bytes = (
                canonical_json(manifest).decode(),
                manifest_bytes,
            )
            row.announcement_bytes = announcement_bytes
        else:
            row.manifest_json = json.dumps(state, separators=(",", ":"))
    return True
