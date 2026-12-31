"""Maintain bounded conflict metadata in the same transaction as causal heads."""

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert

from personal_hub.storage.database import HubSyncV2ConflictRow, HubSyncV2HeadRow
from personal_hub.sync.v2.native import EDITABLE


def refresh(session, operation):
    if operation.collection not in EDITABLE:
        return
    key = dict(
        profile_id=operation.profile_id,
        collection=operation.collection,
        record_id=operation.record_id,
    )
    session.flush()
    variants, byte_count = session.execute(
        select(
            func.count(func.distinct(HubSyncV2HeadRow.semantic_digest)),
            func.sum(HubSyncV2HeadRow.byte_count),
        ).filter_by(**key)
    ).one()
    if variants > 1:
        session.execute(
            insert(HubSyncV2ConflictRow)
            .values(**key, byte_count=byte_count)
            .on_conflict_do_update(index_elements=list(key), set_={"byte_count": byte_count})
        )
    else:
        session.execute(delete(HubSyncV2ConflictRow).filter_by(**key))


def count_conflicts(database, profile):
    with database.session() as session:
        return session.scalar(
            select(func.count())
            .select_from(HubSyncV2ConflictRow)
            .where(HubSyncV2ConflictRow.profile_id == profile)
        )
