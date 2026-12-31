"""Permission-scoped native change capture, in the native SQLite transaction.

This is deliberately disabled until an explicit v2 profile is configured. SQL
triggers cover bulk writes and cascades as well as ordinary repository methods.
Only approved columns are copied; credentials, caches and running timers have no
capture specification. Raw images stay local until validated/projected to wire data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import get_args

from sqlalchemy import delete
from sqlalchemy.orm import Session

from personal_hub.storage.database import (
    HubBase,
    HubDatabase,
    HubSyncV2ControlRow,
    HubSyncV2PermissionRow,
)
from personal_hub.sync.contracts import SyncCollection
from personal_hub.sync.settings_scope import SYNCABLE_DYNAMIC_SETTINGS, SYNCABLE_HUB_SETTINGS
from personal_hub.sync.v2.contracts import StreamIdentity


@dataclass(frozen=True)
class CaptureSpec:
    collection: str
    table: str
    keys: tuple[str, ...]
    columns: tuple[str, ...]
    predicate: str = "1"


def _spec(collection, table, keys, columns=None, predicate="1"):
    native = HubBase.metadata.tables[table]
    return CaptureSpec(
        collection,
        table,
        tuple(keys),
        tuple(columns) if columns else tuple(column.name for column in native.columns),
        predicate,
    )


SPECS = (
    _spec(
        "settings",
        "hub_settings",
        ("key",),
        predicate="{row}.key IN ("
        + ",".join(
            "'" + key + "'" for key in sorted(SYNCABLE_HUB_SETTINGS | SYNCABLE_DYNAMIC_SETTINGS)
        )
        + ")",
    ),
    _spec("task_lists", "hub_task_lists", ("list_id",)),
    _spec("tasks", "hub_tasks", ("task_id",)),
    _spec("calendar_imports", "hub_calendar_imports", ("import_id",)),
    _spec("calendar_events", "hub_imported_calendar_events", ("import_id", "event_id")),
    _spec("activity", "hub_activity", ("entry_id",)),
    _spec("reflections", "hub_reflections", ("reflection_id",)),
    _spec(
        "feed_subscriptions",
        "hub_feed_subscriptions",
        ("subscription_id",),
        (
            "subscription_id",
            "title",
            "feed_url",
            "site_url",
            "enabled",
            "refresh_minutes",
            "include_terms_json",
            "exclude_terms_json",
            "digest_only",
            "allow_http",
            "reviewed_origin",
            "created_at",
            "updated_at",
        ),
    ),
    _spec(
        "watches",
        "hub_watch_definitions",
        ("watch_id",),
        (
            "watch_id",
            "name",
            "kind",
            "source_url",
            "condition_json",
            "refresh_minutes",
            "enabled",
            "notification_policy",
            "cooldown_minutes",
            "allow_http",
            "reviewed_origin",
            "approved_redirect_origins_json",
            "created_at",
            "updated_at",
        ),
    ),
    _spec("metric_definitions", "hub_metric_definitions", ("metric_id",), ("metric_id", "payload")),
    _spec(
        "metric_sources", "hub_metric_sources", ("source_id",), ("source_id", "payload", "deleted")
    ),
    _spec("measurements", "hub_measurements", ("source_id", "record_id")),
    _spec("locations", "hub_location_samples", ("source_id", "record_id")),
    _spec("app_usage", "hub_screen_time_sessions", ("session_id",)),
    _spec("site_usage", "hub_browser_time_sessions", ("session_id",)),
    _spec("phone_usage", "hub_phone_usage", ("source_id", "record_id")),
    _spec("media_usage", "hub_playback_intervals", ("session_id",)),
    _spec("places", "hub_places", ("place_id",)),
    _spec("visits", "hub_visits", ("visit_id",)),
    _spec("usage_events", "hub_usage_events", ("record_id",)),
)


def _quoted(name: str) -> str:
    # Names come exclusively from the static catalog above, never remote input.
    if not name.replace("_", "").isalnum():
        raise ValueError("Invalid capture catalog identifier.")
    return '"' + name + '"'


def _json_object(prefix: str, columns: tuple[str, ...]) -> str:
    return (
        "json_object("
        + ",".join("'" + column + "'," + prefix + "." + _quoted(column) for column in columns)
        + ")"
    )


def _lineage(spec, prefix, key, *, metadata=False):
    from personal_hub.sync.history import HISTORY_COLLECTIONS

    if metadata:
        identifier = "NEW.record_id"
    elif spec.collection in HISTORY_COLLECTIONS:
        match = " AND ".join(
            f"json_extract(m.key_json,'$[{i}]')={prefix}.{_quoted(column)}"
            for i, column in enumerate(spec.keys)
        )
        if len(spec.keys) == 1:
            match += " AND json_extract(m.key_json,'$[1]') IS NULL"
        identifier = (
            "(SELECT m.record_id FROM hub_history_sync m WHERE m.collection='"
            + spec.collection
            + "' AND "
            + match
            + " LIMIT 1)"
        )
    else:
        identifier = prefix + "." + _quoted(spec.keys[-1])
    parents = (
        "(SELECT json_group_array(json_object('device_id',s.device_id,'incarnation_id',s.incarnation_id,'sequence',h.sequence)) FROM hub_sync_v2_heads h JOIN hub_sync_v2_streams s ON s.stream_key=h.stream_key WHERE h.profile_id=(SELECT profile_id FROM hub_sync_v2_control WHERE id=1) AND h.collection='"
        + spec.collection
        + "' AND h.record_id="
        + identifier
        + ")"
    )
    previous = (
        "(SELECT max(id) FROM hub_sync_v2_changes WHERE collection='"
        + spec.collection
        + "' AND key_json="
        + key
        + ")"
    )
    return parents, previous


def drop_capture_triggers(session: Session) -> None:
    connection = session.connection()
    present = connection.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='trigger' AND (name LIKE 'hub_v2_capture_%' OR name LIKE 'hub_v2_metadata_%') LIMIT 1"
    ).first()
    if present is None:
        return
    for spec in SPECS:
        for action in ("insert", "update", "delete"):
            connection.exec_driver_sql(
                "DROP TRIGGER IF EXISTS " + _quoted("hub_v2_capture_" + spec.table + "_" + action)
            )
        for action in ("insert", "update"):
            connection.exec_driver_sql(
                "DROP TRIGGER IF EXISTS "
                + _quoted("hub_v2_metadata_" + spec.collection + "_" + action)
            )


def install_capture_triggers(session: Session) -> None:
    """Install only static-schema triggers; no network or user-data scan."""
    connection = session.connection()
    for spec in SPECS:
        table = HubBase.metadata.tables[spec.table]
        if not set((*spec.keys, *spec.columns)).issubset(table.columns.keys()):
            raise RuntimeError("The native capture catalog does not match the schema.")
        for action in ("INSERT", "UPDATE", "DELETE"):
            name = _quoted("hub_v2_capture_" + spec.table + "_" + action.lower())
            connection.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name}")
            # Evicting a native history row is local retention. Shared erasure is
            # captured from suppression or persistent history metadata below.
            from personal_hub.sync.history import HISTORY_COLLECTIONS

            if action == "DELETE" and spec.collection in HISTORY_COLLECTIONS:
                continue
            prefix = "OLD" if action == "DELETE" else "NEW"
            row = _json_object(prefix, spec.columns)
            key = "json_array(" + ",".join(prefix + "." + _quoted(k) for k in spec.keys) + ")"
            changed = (
                " AND (" + _json_object("OLD", spec.columns) + " IS NOT " + row + ")"
                if action == "UPDATE"
                else ""
            )
            parents, previous = _lineage(spec, prefix, key)
            connection.exec_driver_sql(
                f"CREATE TRIGGER {name} AFTER {action} ON {_quoted(spec.table)} "
                "WHEN EXISTS(SELECT 1 FROM hub_sync_v2_control WHERE id=1 "
                "AND enabled=1 AND importing=0) "
                "AND EXISTS(SELECT 1 FROM hub_sync_v2_permissions WHERE collection='"
                + spec.collection
                + "' AND enabled=1) AND ("
                + spec.predicate.format(row=prefix)
                + ")"
                + changed
                + " BEGIN UPDATE hub_sync_v2_control SET transaction_id=lower(hex(randomblob(16))) "
                "WHERE id=1 AND transaction_id IS NULL; "
                "INSERT INTO hub_sync_v2_changes(transaction_id,collection,table_name,action,"
                "key_json,row_json,parents_json,previous_change_id,changed_at) SELECT transaction_id,'"
                + spec.collection
                + "','"
                + spec.table
                + "','"
                + action.lower()
                + "',"
                + key
                + ","
                + row
                + ","
                + parents
                + ","
                + previous
                + ","
                "strftime('%Y-%m-%dT%H:%M:%fZ','now') FROM hub_sync_v2_control WHERE id=1; END"
            )
        if spec.collection in HISTORY_COLLECTIONS:
            _install_history_metadata_trigger(connection, spec)


def _install_history_metadata_trigger(connection, spec: CaptureSpec) -> None:
    """Freeze restoration content as well as durable suppression in its transaction."""
    for action in ("INSERT", "UPDATE"):
        name = _quoted("hub_v2_metadata_" + spec.collection + "_" + action.lower())
        connection.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name}")
        native = _json_object("n", spec.columns)
        match = " AND ".join(
            f"n.{_quoted(key)}=json_extract(NEW.key_json,'$[{i}]')"
            for i, key in enumerate(spec.keys)
        )
        image = (
            "json_object('metadata',"
            + _json_object(
                "NEW", ("record_id", "origin", "deleted", "restored_at", "updated_at", "key_json")
            )
            + ",'native',json((SELECT "
            + native
            + " FROM "
            + _quoted(spec.table)
            + " n WHERE "
            + match
            + ")))"
        )
        changed = (
            "AND (NEW.deleted IS NOT OLD.deleted OR NEW.restored_at IS NOT OLD.restored_at) "
            if action == "UPDATE"
            else ""
        )
        parents, previous = _lineage(spec, "NEW", "json(NEW.key_json)", metadata=True)
        connection.exec_driver_sql(
            f"CREATE TRIGGER {name} AFTER {action} ON hub_history_sync "
            "WHEN NEW.collection='"
            + spec.collection
            + "' AND (NEW.deleted=1 OR NEW.restored_at IS NOT NULL) "
            + changed
            + "AND EXISTS(SELECT 1 FROM hub_sync_v2_control WHERE id=1 AND enabled=1 AND importing=0) "
            "AND EXISTS(SELECT 1 FROM hub_sync_v2_permissions WHERE collection='"
            + spec.collection
            + "' AND enabled=1) "
            "BEGIN UPDATE hub_sync_v2_control SET transaction_id=lower(hex(randomblob(16))) WHERE id=1 AND transaction_id IS NULL; "
            "INSERT INTO hub_sync_v2_changes(transaction_id,collection,table_name,action,key_json,row_json,parents_json,previous_change_id,changed_at) "
            "SELECT transaction_id,'"
            + spec.collection
            + "','"
            + spec.table
            + "','metadata',json(NEW.key_json),"
            + image
            + ","
            + parents
            + ","
            + previous
            + ","
            "strftime('%Y-%m-%dT%H:%M:%fZ','now') FROM hub_sync_v2_control WHERE id=1; END"
        )


def configure_capture(
    database: HubDatabase, identity: StreamIdentity, collections: frozenset[str]
) -> None:
    """Enable an explicit writer with an explicit sharing allowlist.

    Reconfiguration cannot silently transfer an existing writer identity. Permission
    revocation removes pending *raw* images for that collection; published history
    remains subject to the separate logical deletion and retention protocol.
    """
    if not collections.issubset(get_args(SyncCollection)):
        raise ValueError("Unsupported capture collection.")
    with database.session() as session:
        if not getattr(database, "_capture_triggers_installed", False):
            install_capture_triggers(session)
        session.connection().exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_hub_history_sync_lineage_key ON hub_history_sync "
            "(collection,json_extract(key_json,'$[0]'),json_extract(key_json,'$[1]'))"
        )
        control = session.get(HubSyncV2ControlRow, 1)
        identity_fields = {
            name: getattr(identity, name) for name in ("profile_id", "device_id", "incarnation_id")
        }
        if control and any(
            getattr(control, key) != value for key, value in identity_fields.items()
        ):
            raise ValueError("An existing sync writer requires an explicit migration.")
        if control is None:
            control = HubSyncV2ControlRow(id=1, **identity_fields)
            session.add(control)
        control.enabled = True
        for collection in get_args(SyncCollection):
            permission = session.get(HubSyncV2PermissionRow, collection)
            if permission is None:
                permission = HubSyncV2PermissionRow(collection=collection)
                session.add(permission)
            permission.enabled = collection in collections
        from personal_hub.storage.database import HubSyncV2BackfillRow, HubSyncV2ChangeRow

        session.execute(
            delete(HubSyncV2ChangeRow).where(HubSyncV2ChangeRow.collection.not_in(collections))
        )
        session.execute(
            delete(HubSyncV2BackfillRow).where(HubSyncV2BackfillRow.collection.not_in(collections))
        )
    database._sync_capture_enabled = True
    database._capture_triggers_installed = True
