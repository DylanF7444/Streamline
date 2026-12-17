"""Indexed, per-query ownership lookup for native usage intervals."""

from sqlalchemy import String, func, select

from personal_hub.storage.database import HubHistorySyncRow


def usage_ownership(collection, *, active_only=False):
    # Materialize once, with text affinity matching the native UUID column.
    # SQLite can then index session_id instead of scanning JSON for every row.
    query = select(
        func.json_extract(HubHistorySyncRow.key_json, "$[0]").cast(String).label("session_id"),
        HubHistorySyncRow.origin,
        HubHistorySyncRow.deleted,
    ).where(HubHistorySyncRow.collection == collection)
    if active_only:
        query = query.where(HubHistorySyncRow.deleted.is_(False))
    return query.cte("usage_ownership").prefix_with("MATERIALIZED")


def local_usage_query(statement, model, collection, device_id):
    """Restrict a review to this PC, retaining legacy records without metadata."""
    if device_id is None:
        return statement
    ownership = usage_ownership(collection)
    return statement.outerjoin(ownership, ownership.c.session_id == model.session_id).where(
        func.coalesce(ownership.c.origin, device_id) == device_id,
        func.coalesce(ownership.c.deleted, False).is_(False),
    )
