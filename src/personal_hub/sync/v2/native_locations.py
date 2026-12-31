"""Batched first native location observations; updates/deletions use normal merge."""

import json

from sqlalchemy import insert, select, tuple_

from personal_hub.location_history.contracts import LocationSample
from personal_hub.storage.database import (
    HubHistorySyncRow,
    HubLocationSampleRow,
    HubMetricSourceRow,
    HubSyncV2HeadRow,
)
from personal_hub.sync.history import HistoryPayload, digest, identity
from personal_hub.sync.v2.journal import stream_key


def apply_new_locations(session, operations):
    if (
        not operations
        or len(operations) > 4096
        or any(
            op.collection != "locations" or op.kind != "upsert" or op.parents or op.family_id
            for op in operations
        )
    ):
        return False
    parsed, identifiers, keys = [], [], []
    for operation in operations:
        wrapper = HistoryPayload.model_validate(operation.payload)
        sample = LocationSample.model_validate_json(json.dumps(wrapper.data))
        key = (wrapper.source_id, str(sample.record_id))
        if (
            not wrapper.source_id
            or wrapper.origin != wrapper.source_id
            or operation.source_revision is not None
            or wrapper.restored_at is not None
            or identity("locations", key) != operation.record_id
        ):
            # A typed restore or any special case stays on the ordinary path.
            return False
        parsed.append((operation, wrapper, sample))
        identifiers.append(operation.record_id)
        keys.append(key)
    if len(set(identifiers)) != len(identifiers) or len({op.profile_id for op in operations}) != 1:
        return False
    sources = {key[0] for key in keys}
    known = dict(
        session.execute(
            select(HubMetricSourceRow.source_id, HubMetricSourceRow.deleted).where(
                HubMetricSourceRow.source_id.in_(sources)
            )
        ).all()
    )
    if sources - known.keys():
        raise ValueError("shared history requires source metadata")
    if any(known.values()):
        return False
    for offset in range(0, len(identifiers), 400):
        page, native_keys = identifiers[offset : offset + 400], keys[offset : offset + 400]
        if (
            session.scalar(
                select(HubHistorySyncRow.record_id)
                .where(
                    HubHistorySyncRow.collection == "locations",
                    HubHistorySyncRow.record_id.in_(page),
                )
                .limit(1)
            )
            is not None
        ):
            return False
        if (
            session.scalar(
                select(HubLocationSampleRow.record_id)
                .where(
                    tuple_(HubLocationSampleRow.source_id, HubLocationSampleRow.record_id).in_(
                        native_keys
                    )
                )
                .limit(1)
            )
            is not None
        ):
            return False
        actual = set(
            session.execute(
                select(
                    HubSyncV2HeadRow.record_id,
                    HubSyncV2HeadRow.stream_key,
                    HubSyncV2HeadRow.sequence,
                ).where(
                    HubSyncV2HeadRow.profile_id == operations[0].profile_id,
                    HubSyncV2HeadRow.collection == "locations",
                    HubSyncV2HeadRow.record_id.in_(page),
                )
            ).all()
        )
        expected = {
            (op.record_id, stream_key(op.stream), op.sequence)
            for op in operations[offset : offset + 400]
        }
        if actual != expected:
            return False
    rows, metadata = [], []
    for operation, wrapper, sample in parsed:
        rows.append(
            dict(
                source_id=wrapper.source_id,
                record_id=str(sample.record_id),
                recorded_at=sample.recorded_at.replace(tzinfo=None),
                payload=sample.model_dump_json(),
                suppressed=False,
            )
        )
        metadata.append(
            dict(
                collection="locations",
                record_id=operation.record_id,
                key_json=json.dumps([wrapper.source_id, str(sample.record_id)]),
                origin=wrapper.origin,
                digest=digest(operation.payload),
                updated_at=operation.updated_at.replace(tzinfo=None),
                deleted=False,
            )
        )
    session.execute(insert(HubLocationSampleRow), rows)
    session.execute(insert(HubHistorySyncRow), metadata)
    return True
