"""Exact original object replicas, eligible for recovery only after native commit."""

import hashlib

from sqlalchemy import select

from personal_hub.storage.database import HubSyncV2ReplicaObjectRow
from personal_hub.sync.v2.publication import PublicationError


class RecordingReads:
    def __init__(self, transport):
        self.transport = transport
        self.objects = {}

    def read(self, identifier, *, limit):
        value = self.transport.read(identifier, limit=limit)
        self.objects[identifier] = value
        return value


def retain(session, objects, *, kind, profile_id, collection=None, commit_id=None, verified=False):
    for identifier, content in objects.items():
        digest = hashlib.sha256(content).hexdigest()
        row = session.scalar(
            select(HubSyncV2ReplicaObjectRow).where(
                HubSyncV2ReplicaObjectRow.kind == kind,
                HubSyncV2ReplicaObjectRow.object_id == identifier,
            )
        )
        if row:
            if row.sha256 != digest or row.content != content or row.profile_id != profile_id:
                raise PublicationError("An original replica object has divergent immutable bytes.")
            if verified:
                row.verified = True
        else:
            session.add(
                HubSyncV2ReplicaObjectRow(
                    kind=kind,
                    object_id=identifier,
                    profile_id=profile_id,
                    collection=collection,
                    commit_id=commit_id,
                    content=content,
                    sha256=digest,
                    verified=verified,
                )
            )
