"""Validate frozen native change images into portable, permission-scoped records."""

from __future__ import annotations

import base64
import json
from contextlib import suppress
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import Boolean, DateTime
from sqlalchemy.orm import Session

from personal_hub.calendar.local import CalendarImportRepository
from personal_hub.feeds.repository import FeedSubscriptionRepository
from personal_hub.storage.database import HubBase, HubHistorySyncRow, HubSyncV2ChangeRow
from personal_hub.sync.history import DEVICE_OWNED, HISTORY_COLLECTIONS, SOURCED, SPECS, identity
from personal_hub.tasks.repository import TaskListRepository, TaskRepository
from personal_hub.watches.repository import WatchRepository


def utc(value: str | datetime) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def project(
    session: Session, change: HubSyncV2ChangeRow, device_id: str, *, bootstrap=False, data_root=None
) -> dict:
    """No scan or current native row lookup: the captured version is authoritative."""
    value = json.loads(change.row_json)
    collection = change.collection
    timestamp = utc(value.get("updated_at", change.changed_at))
    key = json.loads(change.key_json)
    identifier = str(key[-1]) if key else ""
    kind = "delete" if change.action == "delete" else "upsert"
    revision = None
    payload = None
    restoration = None
    if change.action == "metadata":
        metadata_image = value["metadata"]
        identifier = metadata_image["record_id"]
        timestamp = utc(metadata_image["updated_at"])
        if metadata_image["deleted"]:
            return dict(
                record_id=identifier,
                kind="delete",
                updated_at=timestamp,
                payload=None,
                source_revision=None,
            )
        restoration = metadata_image["restored_at"]
        value = value["native"]
        if value is None:
            # A restore request may precede re-entry of an original observation.
            # Preserve it in the raw queue until its native record exists.
            raise ValueError("Restoration is waiting for its original native record.")
    if collection in HISTORY_COLLECTIONS:
        identifier = identity(collection, key)
        metadata = session.get(HubHistorySyncRow, (collection, identifier))
        if bootstrap and metadata and metadata.restored_at:
            restoration = metadata.restored_at
        deleted = (
            (metadata is not None and metadata.deleted)
            or value.get("suppressed", False)
            or (collection == "metric_sources" and value.get("deleted", False))
        )
        if deleted and restoration is None:
            kind = "delete"
        elif restoration:
            kind = "restore"
        if kind != "delete":
            _, model, payload_column, _ = SPECS[collection]
            content = json.loads(value[payload_column])
            if collection == "metric_sources":
                content = {
                    key: content.get(key)
                    for key in ("source_id", "name", "metric_ids", "reporting_timezone")
                }
            content = model.model_validate_json(json.dumps(content)).model_dump(mode="json")
            origin = (
                key[0] if collection in SOURCED else (metadata.origin if metadata else device_id)
            )
            if collection == "metric_sources":
                origin = content["source_id"]
            elif collection == "metric_definitions":
                origin = "shared"
            elif collection in DEVICE_OWNED:
                origin = content["device_id"]
            payload = {
                "origin": origin,
                "source_id": key[0] if collection in SOURCED else None,
                "data": content,
                "restored_at": utc(restoration).isoformat() if restoration else None,
            }
            revision = content.get("revision")
            if data_root is not None and collection in {"phone_usage", "site_usage"}:
                # Decorations come only from the existing approved local cache.
                # Cleared/disposable decorations are never resurrected from a
                # shadow metadata copy or fetched from an external URL.
                with suppress(OSError):
                    if collection == "phone_usage":
                        from personal_hub.phone_app_icons import PhoneAppIconStore

                        icons = PhoneAppIconStore(data_root)
                        icon_key = icons.key(origin, content["app"])
                        pixels, label = icons.read(icon_key), icons.read_label(icon_key)
                        if label is not None:
                            payload["app_label"] = label
                    else:
                        from personal_hub.browser_time.favicons import FaviconStore

                        pixels = FaviconStore(data_root).read(content["domain"])
                    if pixels is not None:
                        payload["icon_rgba"] = base64.b64encode(pixels).decode("ascii")
    elif kind != "delete":
        if collection == "settings":
            payload = {"key": value["key"], "value": json.loads(value["value_json"])}
        elif collection in {"activity", "reflections"}:
            payload = json.loads(value["payload_json"])
            from personal_hub.logging.contracts import ActivityEntry, ReflectionEntry

            model = ActivityEntry if collection == "activity" else ReflectionEntry
            payload = model.model_validate_json(json.dumps(payload)).model_dump(mode="json")
        else:
            for column in HubBase.metadata.tables[change.table_name].columns:
                if isinstance(column.type, DateTime) and value.get(column.name) is not None:
                    value[column.name] = utc(value[column.name])
                elif isinstance(column.type, Boolean) and value.get(column.name) is not None:
                    value[column.name] = bool(value[column.name])
            row = SimpleNamespace(**value)
            factories = {
                "tasks": TaskRepository._contract,
                "task_lists": TaskListRepository._contract,
                "calendar_imports": CalendarImportRepository._import_contract,
                "calendar_events": CalendarImportRepository._event_contract,
                "feed_subscriptions": FeedSubscriptionRepository._contract,
                "watches": WatchRepository._definition,
            }
            payload = factories[collection](row).model_dump(mode="json")
            if collection == "tasks" and row.series_id is not None:
                payload["occurrence"] = {
                    "series_id": row.series_id,
                    "occurrence_index": row.occurrence_index,
                    "generated_from_task_id": row.generated_from_task_id,
                }
    return dict(
        record_id=identifier,
        kind=kind,
        updated_at=timestamp,
        payload=payload,
        source_revision=revision,
    )
