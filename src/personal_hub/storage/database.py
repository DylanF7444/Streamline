"""Hub-owned SQLite schema, migrations, and verified backup/restore.

The database layer is deliberately independent from ``assistant.storage``.  It
owns its metadata, schema-version table, and all state needed by Personal Hub's
local-first foundation.  SQLite online backup is used for both backup and restore;
restore validates a temporary copy before atomically replacing the active file.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock, local
from typing import Any, ClassVar

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    delete,
    event,
)
from sqlalchemy import (
    inspect as sqlalchemy_inspect,
)
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.schema import CreateTable

from personal_hub.storage.archives import compress_backup_file, expanded_backup, files_equal


def _now() -> datetime:
    return datetime.now(UTC)


class HubBase(DeclarativeBase):
    """Declarative metadata owned exclusively by Personal Hub."""


class HubScreenTimeRow(HubBase):
    __tablename__ = "hub_screen_time_sessions"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    app: Mapped[str] = mapped_column(String(160), nullable=False)
    start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (
        Index("ix_hub_screen_time_interval", "start", "end"),
        Index("ix_hub_screen_time_end", "end", "start"),
    )


class HubBrowserTimeRow(HubBase):
    __tablename__ = "hub_browser_time_sessions"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    domain: Mapped[str] = mapped_column(String(253), nullable=False)
    browser: Mapped[str] = mapped_column(String(16), nullable=False)
    start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (Index("ix_hub_browser_time_interval", "start", "end"),)


class HubSchemaVersionRow(HubBase):
    __tablename__ = "hub_schema_migrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    version: Mapped[int] = mapped_column(Integer, nullable=False)


class HubSyncV2StreamRow(HubBase):
    """Independent local sequence, prepared, published and received positions."""

    __tablename__ = "hub_sync_v2_streams"
    stream_key: Mapped[str] = mapped_column(String(512), primary_key=True)
    identity_json: Mapped[str] = mapped_column(Text, nullable=False)
    profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    device_id: Mapped[str] = mapped_column(String(32), nullable=False)
    incarnation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    collection: Mapped[str] = mapped_column(String(32), nullable=False)
    local_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prepared_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prepared_commit_id: Mapped[str | None] = mapped_column(String(32))
    published_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    published_commit_id: Mapped[str | None] = mapped_column(String(32))
    received_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    received_commit_id: Mapped[str | None] = mapped_column(String(32))


class HubSyncV2OperationRow(HubBase):
    __tablename__ = "hub_sync_v2_operations"
    stream_key: Mapped[str] = mapped_column(String(512), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[str] = mapped_column(String(256), nullable=False)
    operation_json: Mapped[str] = mapped_column(Text, nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    local: Mapped[bool] = mapped_column(Boolean, nullable=False)
    __table_args__ = (
        Index("ix_hub_sync_v2_record_versions", "stream_key", "record_id", "sequence"),
        {"sqlite_with_rowid": False},
    )


class HubSyncV2OutboxRow(HubBase):
    __tablename__ = "hub_sync_v2_outbox"
    commit_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    stream_key: Mapped[str] = mapped_column(String(512), nullable=False)
    previous_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_commit_id: Mapped[str | None] = mapped_column(String(32))
    commit_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    index_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = (
        UniqueConstraint("stream_key", "previous_sequence"),
        Index(
            "ix_hub_sync_v2_pending_publications", "published", "stream_key", "previous_sequence"
        ),
    )


class HubSyncV2OutboxObjectRow(HubBase):
    __tablename__ = "hub_sync_v2_outbox_objects"
    object_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    commit_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("hub_sync_v2_outbox.commit_id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    __table_args__ = (UniqueConstraint("commit_id", "position"),)


class HubSyncV2ReceiptRow(HubBase):
    __tablename__ = "hub_sync_v2_receipts"
    commit_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    stream_key: Mapped[str] = mapped_column(String(512), nullable=False)
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)


class HubSyncV2HeadRow(HubBase):
    """Current causal branches for one record, without discarding concurrent writing."""

    __tablename__ = "hub_sync_v2_heads"
    profile_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    collection: Mapped[str] = mapped_column(String(32), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    stream_key: Mapped[str] = mapped_column(String(512), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    semantic_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_count: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    __table_args__ = (
        Index("ix_hub_sync_v2_head_kind", "profile_id", "kind", "collection", "record_id"),
        {"sqlite_with_rowid": False},
    )


class HubSyncV2ConflictRow(HubBase):
    """Small materialized review index; idle status never reads record payloads."""

    __tablename__ = "hub_sync_v2_conflicts"
    profile_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    collection: Mapped[str] = mapped_column(String(32), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    byte_count: Mapped[int] = mapped_column(Integer, nullable=False)
    __table_args__ = {"sqlite_with_rowid": False}


class HubSyncV2ControlRow(HubBase):
    __tablename__ = "hub_sync_v2_control"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    device_id: Mapped[str] = mapped_column(String(32), nullable=False)
    incarnation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    importing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    transaction_id: Mapped[str | None] = mapped_column(String(32))


class HubSyncV2PermissionRow(HubBase):
    __tablename__ = "hub_sync_v2_permissions"
    collection: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class HubSyncV2ChangeRow(HubBase):
    """Original native change image, captured by SQLite in its native transaction."""

    __tablename__ = "hub_sync_v2_changes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(String(32), nullable=False)
    collection: Mapped[str] = mapped_column(String(32), nullable=False)
    table_name: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    key_json: Mapped[str] = mapped_column(Text, nullable=False)
    row_json: Mapped[str] = mapped_column(Text, nullable=False)
    parents_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]", server_default="[]"
    )
    previous_change_id: Mapped[int | None] = mapped_column(Integer)
    changed_at: Mapped[str] = mapped_column(String(40), nullable=False)
    __table_args__ = (
        Index("ix_hub_sync_v2_change_transaction", "transaction_id", "id"),
        Index("ix_hub_sync_v2_change_native_key", "collection", "key_json", "id"),
        {"sqlite_autoincrement": True},
    )


class HubSyncV2RawReceiptRow(HubBase):
    __tablename__ = "hub_sync_v2_raw_receipts"
    change_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stream_key: Mapped[str | None] = mapped_column(String(512))
    sequence: Mapped[int | None] = mapped_column(Integer)


class HubSyncV2FamilyRow(HubBase):
    __tablename__ = "hub_sync_v2_families"
    family_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    encoded: Mapped[bytes | None] = mapped_column(LargeBinary)


class HubSyncV2BackfillRow(HubBase):
    __tablename__ = "hub_sync_v2_backfill"
    collection: Mapped[str] = mapped_column(String(32), primary_key=True)
    after_key_json: Mapped[str | None] = mapped_column(Text)
    boundary_id: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_id: Mapped[str] = mapped_column(String(32), nullable=False)
    phase: Mapped[str] = mapped_column(String(16), nullable=False, default="native")
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class HubSyncV2RegistrationRow(HubBase):
    __tablename__ = "hub_sync_v2_registrations"
    registration_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    encoded: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class HubSyncV2InboxRow(HubBase):
    __tablename__ = "hub_sync_v2_inbox"
    commit_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    stream_key: Mapped[str] = mapped_column(String(512), nullable=False)
    previous_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    cursor_json: Mapped[str] = mapped_column(Text, nullable=False)
    operations_json: Mapped[str] = mapped_column(Text, nullable=False)
    byte_count: Mapped[int] = mapped_column(Integer, nullable=False)
    family_id: Mapped[str | None] = mapped_column(String(32))
    __table_args__ = (UniqueConstraint("stream_key", "previous_sequence"),)


class HubSyncV2AckRow(HubBase):
    __tablename__ = "hub_sync_v2_ack_outbox"
    acknowledgement_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    encoded: Mapped[bytes | None] = mapped_column(LargeBinary)
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class HubSyncV2PeerProgressRow(HubBase):
    __tablename__ = "hub_sync_v2_peer_progress"
    peer_device_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    peer_incarnation_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    stream_key: Mapped[str] = mapped_column(String(512), primary_key=True)
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    commit_id: Mapped[str | None] = mapped_column(String(32))


class HubSyncV2ReplicaObjectRow(HubBase):
    __tablename__ = "hub_sync_v2_replica_objects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    object_id: Mapped[str] = mapped_column(String(32), nullable=False)
    profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    collection: Mapped[str | None] = mapped_column(String(32))
    commit_id: Mapped[str | None] = mapped_column(String(32))
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = (UniqueConstraint("kind", "object_id"),)


class HubSyncV2CheckpointRow(HubBase):
    __tablename__ = "hub_sync_v2_checkpoints"
    checkpoint_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    device_id: Mapped[str] = mapped_column(String(32), nullable=False)
    incarnation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    collections_json: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    announcement_id: Mapped[str] = mapped_column(String(32), nullable=False)
    announcement_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    previous_checkpoint_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_now)
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class HubSyncV2CheckpointItemRow(HubBase):
    __tablename__ = "hub_sync_v2_checkpoint_items"
    checkpoint_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    cache_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    copied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    archive_checkpoint_id: Mapped[str | None] = mapped_column(String(32))
    __table_args__ = {"sqlite_with_rowid": False}


class HubSyncV2CheckpointPageRow(HubBase):
    __tablename__ = "hub_sync_v2_checkpoint_pages"
    object_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    checkpoint_id: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    copied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class HubSyncV2LegacyDeletionRow(HubBase):
    __tablename__ = "hub_sync_v2_legacy_deletions"
    profile_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    collection: Mapped[str] = mapped_column(String(32), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    __table_args__ = {"sqlite_with_rowid": False}


class HubSyncV2RetirementRow(HubBase):
    __tablename__ = "hub_sync_v2_retirements"
    retirement_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    target_device_id: Mapped[str] = mapped_column(String(32), nullable=False)
    target_incarnation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    encoded: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    local: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = (
        Index(
            "ix_hub_sync_v2_retired_writer",
            "profile_id",
            "target_device_id",
            "target_incarnation_id",
        ),
    )


class HubPlaybackRow(HubBase):
    __tablename__ = "hub_playback_intervals"
    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    app: Mapped[str] = mapped_column(String(255), nullable=False)
    start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (Index("ix_hub_playback_day_device", "end", "start", "device_id"),)


class HubUsageEventRow(HubBase):
    """Unlocks and app switches for one device and UTC hour."""

    __tablename__ = "hub_usage_events"
    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    hour_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (Index("ix_hub_usage_events_hour", "hour_ms", "device_id"),)


class HubHistorySyncRow(HubBase):
    """Content-free change clock, ownership and durable deletion for shared history."""

    __tablename__ = "hub_history_sync"
    collection: Mapped[str] = mapped_column(String(32), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    origin: Mapped[str] = mapped_column(String(128), nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    key_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    declared_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    restored_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = {"sqlite_with_rowid": False}


class HubPhoneUsageRow(HubBase):
    __tablename__ = "hub_phone_usage"
    source_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class HubSettingRow(HubBase):
    __tablename__ = "hub_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HubSourceConnectionRow(HubBase):
    __tablename__ = "hub_source_connections"

    connection_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(64), nullable=False)
    account_label: Mapped[str] = mapped_column(String(160), nullable=False)
    capabilities_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    granted_scopes_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HubSourceSyncStateRow(HubBase):
    __tablename__ = "hub_source_sync_state"

    connection_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("hub_source_connections.connection_id", ondelete="CASCADE"),
        primary_key=True,
    )
    freshness_state: Mapped[str] = mapped_column(String(32), nullable=False)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    safe_message: Mapped[str | None] = mapped_column(String(512))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    backoff_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HubInboxItemRow(HubBase):
    __tablename__ = "hub_inbox_items"

    item_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    safe_summary: Mapped[str] = mapped_column(String(1_000), nullable=False)
    reason: Mapped[str] = mapped_column(String(240), nullable=False)
    source_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    navigation_target: Mapped[str] = mapped_column(String(512), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="unread")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deduplication_key: Mapped[str | None] = mapped_column(String(256))
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    __table_args__ = (
        Index("ix_hub_inbox_items_state_created", "state", "created_at"),
        Index("ix_hub_inbox_items_deduplication", "deduplication_key"),
    )


class HubAuditEventRow(HubBase):
    __tablename__ = "hub_audit_events"

    audit_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(96), nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(64))
    source_id: Mapped[str | None] = mapped_column(String(128))
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, default="succeeded")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    __table_args__ = (Index("ix_hub_audit_events_occurred", "occurred_at"),)


class HubNotificationDeliveryRow(HubBase):
    __tablename__ = "hub_notification_deliveries"

    delivery_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    deduplication_key: Mapped[str] = mapped_column(String(256), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    safe_message: Mapped[str | None] = mapped_column(String(512))

    __table_args__ = (
        UniqueConstraint(
            "deduplication_key",
            "channel",
            name="uq_hub_notification_delivery_key_channel",
        ),
        Index("ix_hub_notification_deliveries_expires", "expires_at"),
    )


class HubTaskListRow(HubBase):
    __tablename__ = "hub_task_lists"

    list_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (Index("ix_hub_task_lists_name", "name"),)


class HubTaskRow(HubBase):
    __tablename__ = "hub_tasks"

    task_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    external_url: Mapped[str | None] = mapped_column(String(1_024))
    source_label: Mapped[str] = mapped_column(String(160), nullable=False, default="Personal Hub")
    origin_device_id: Mapped[str | None] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    time_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    target_minutes: Mapped[int | None] = mapped_column(Integer)
    log_focus_duration: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_is_all_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timezone: Mapped[str] = mapped_column(String(128), nullable=False, default="UTC")
    list_id: Mapped[str | None] = mapped_column(String(36))
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    recurrence_json: Mapped[str | None] = mapped_column(Text)
    reminder_offsets_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    series_id: Mapped[str | None] = mapped_column(String(36))
    occurrence_index: Mapped[int | None] = mapped_column(Integer)
    occurrence_key: Mapped[str | None] = mapped_column(String(256), unique=True)
    generated_from_task_id: Mapped[str | None] = mapped_column(String(36))

    __table_args__ = (
        Index("ix_hub_tasks_state_due", "state", "due_at"),
        Index("ix_hub_tasks_state_updated", "state", "updated_at"),
        Index("ix_hub_tasks_list_state_due", "list_id", "state", "due_at"),
        Index("ix_hub_tasks_completed_at", "completed_at"),
        Index("ix_hub_tasks_series_occurrence", "series_id", "occurrence_index"),
    )


class HubFocusSessionRow(HubBase):
    """Device-local focus progress; never starts automatically after recovery."""

    __tablename__ = "hub_focus_sessions"

    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hub_tasks.task_id", ondelete="CASCADE"), primary_key=True
    )
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    elapsed_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    running: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HubTaskDeletionMarkerRow(HubBase):
    """Durable marker for an externally sourced task deleted in Personal Hub."""

    __tablename__ = "hub_task_deletion_markers"

    provider_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    external_key: Mapped[str] = mapped_column(String(1_024), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(36), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_hub_task_deletion_markers_task", "task_id"),
        Index("ix_hub_task_deletion_markers_deleted", "deleted_at"),
    )


class HubTaskTagRow(HubBase):
    __tablename__ = "hub_task_tags"

    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("hub_tasks.task_id", ondelete="CASCADE"),
        primary_key=True,
    )
    tag: Mapped[str] = mapped_column(String(64), primary_key=True)

    __table_args__ = (Index("ix_hub_task_tags_tag_task", "tag", "task_id"),)


class HubTaskOccurrenceRow(HubBase):
    __tablename__ = "hub_task_occurrences"

    occurrence_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    series_id: Mapped[str] = mapped_column(String(36), nullable=False)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("hub_tasks.task_id", ondelete="CASCADE"),
        nullable=False,
    )
    occurrence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_task_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "occurrence_index",
            name="uq_hub_task_occurrences_series_index",
        ),
        Index("ix_hub_task_occurrences_task", "task_id"),
        Index("ix_hub_task_occurrences_series_due", "series_id", "due_at"),
    )


class HubFeedSubscriptionRow(HubBase):
    """Durable RSS/Atom subscription configuration and sync metadata."""

    __tablename__ = "hub_feed_subscriptions"

    subscription_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    feed_url: Mapped[str] = mapped_column(String(2_048), nullable=False)
    site_url: Mapped[str | None] = mapped_column(String(2_048))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    refresh_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    include_terms_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    exclude_terms_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    digest_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_http: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reviewed_origin: Mapped[str | None] = mapped_column(String(512))
    sync_state: Mapped[str] = mapped_column(String(32), nullable=False, default="stale")
    etag: Mapped[str | None] = mapped_column(String(512))
    last_modified: Mapped[str | None] = mapped_column(String(512))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    backoff_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    safe_error: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index("ix_hub_feed_subscriptions_enabled", "enabled"),
        Index("ix_hub_feed_subscriptions_feed_url", "feed_url"),
    )


class HubFeedEntryRow(HubBase):
    """Bounded normalized feed entry content keyed by stable entry identity."""

    __tablename__ = "hub_feed_entries"

    entry_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    subscription_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("hub_feed_subscriptions.subscription_id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    url: Mapped[str] = mapped_column(String(2_048), nullable=False)
    author: Mapped[str | None] = mapped_column(String(240))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary_text: Mapped[str | None] = mapped_column(String(8_000))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index(
            "ix_hub_feed_entries_subscription_published",
            "subscription_id",
            "published_at",
        ),
        Index("ix_hub_feed_entries_first_seen", "first_seen_at"),
    )


class HubFeedReadStateRow(HubBase):
    """Per-entry local read state, separated from provider content."""

    __tablename__ = "hub_feed_read_state"

    entry_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("hub_feed_entries.entry_id", ondelete="CASCADE"),
        primary_key=True,
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="unread")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (Index("ix_hub_feed_read_state_state", "state"),)


class HubWatchDefinitionRow(HubBase):
    """Durable typed webpage watch configuration and last-good scheduler state."""

    __tablename__ = "hub_watch_definitions"

    watch_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source_url: Mapped[str] = mapped_column(String(2_048), nullable=False)
    condition_json: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notification_policy: Mapped[str] = mapped_column(
        String(16), nullable=False, default="immediate"
    )
    cooldown_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    allow_http: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reviewed_origin: Mapped[str] = mapped_column(String(512), nullable=False)
    approved_redirect_origins_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    sync_state: Mapped[str] = mapped_column(String(32), nullable=False, default="stale")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    backoff_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    safe_error: Mapped[str | None] = mapped_column(String(512))
    baseline_fingerprint: Mapped[str | None] = mapped_column(String(64))
    baseline_value_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index("ix_hub_watch_definitions_enabled", "enabled"),
        Index("ix_hub_watch_definitions_origin", "reviewed_origin"),
        Index("ix_hub_watch_definitions_due", "enabled", "last_checked_at"),
    )


class HubWatchObservationRow(HubBase):
    """Bounded normalized observation; raw page bodies are never stored."""

    __tablename__ = "hub_watch_observations"

    observation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    watch_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("hub_watch_definitions.watch_id", ondelete="CASCADE"),
        nullable=False,
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_value_json: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    __table_args__ = (Index("ix_hub_watch_observations_watch_checked", "watch_id", "checked_at"),)


class HubWatchAlertRow(HubBase):
    """Explainable, deduplicated alert created by a typed watch transition."""

    __tablename__ = "hub_watch_alerts"

    alert_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    watch_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("hub_watch_definitions.watch_id", ondelete="CASCADE"),
        nullable=False,
    )
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    safe_summary: Mapped[str] = mapped_column(String(1_000), nullable=False)
    previous_value_json: Mapped[str] = mapped_column(Text, nullable=False)
    current_value_json: Mapped[str] = mapped_column(Text, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deduplication_key: Mapped[str] = mapped_column(String(256), nullable=False, unique=True)
    inbox_item_id: Mapped[str | None] = mapped_column(String(128))

    __table_args__ = (Index("ix_hub_watch_alerts_watch_observed", "watch_id", "observed_at"),)


class HubMessageSourceRow(HubBase):
    """Configured, explicitly bounded message-summary source."""

    __tablename__ = "hub_message_sources"

    source_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    account_id: Mapped[str] = mapped_column(String(160), nullable=False)
    query_json: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sync_state: Mapped[str] = mapped_column(String(32), nullable=False, default="stale")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    backoff_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    safe_error: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index("ix_hub_message_sources_provider", "provider"),
        Index("ix_hub_message_sources_enabled", "enabled"),
    )


class HubMessageSummaryRow(HubBase):
    """Retained bounded summary only; full message bodies have no database table."""

    __tablename__ = "hub_message_summaries"

    summary_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("hub_message_sources.source_id", ondelete="CASCADE"),
        nullable=False,
    )
    message_id: Mapped[str] = mapped_column(String(256), nullable=False)
    thread_id: Mapped[str | None] = mapped_column(String(256))
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    account_id: Mapped[str] = mapped_column(String(160), nullable=False)
    sender: Mapped[str] = mapped_column(String(320), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    preview: Mapped[str | None] = mapped_column(String(1_000))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    unread: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    importance: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    category: Mapped[str] = mapped_column(String(16), nullable=False, default="primary")
    deep_link: Mapped[str | None] = mapped_column(String(2_048))
    sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    retained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        UniqueConstraint("source_id", "message_id", name="uq_hub_message_summary_source_id"),
        Index("ix_hub_message_summaries_source_received", "source_id", "received_at"),
        Index("ix_hub_message_summaries_unread_received", "unread", "received_at"),
    )


class HubCalendarEventStateRow(HubBase):
    """Legacy event-completion rows retained only for safe schema migration."""

    __tablename__ = "hub_calendar_event_states"

    source_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    calendar_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    external_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index("ix_hub_calendar_event_states_state_updated", "state", "updated_at"),
        Index(
            "ix_hub_calendar_event_states_interval",
            "calendar_id",
            "event_starts_at",
            "event_ends_at",
        ),
    )


class HubCalendarImportRow(HubBase):
    """A named batch of explicitly imported, local calendar items."""

    __tablename__ = "hub_calendar_imports"

    import_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_format: Mapped[str] = mapped_column(String(8), nullable=False)
    origin_device_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (Index("ix_hub_calendar_imports_name", "name"),)


class HubImportedCalendarEventRow(HubBase):
    """Bounded local event content owned by one CSV/text import batch."""

    __tablename__ = "hub_imported_calendar_events"

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    import_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("hub_calendar_imports.import_id", ondelete="CASCADE"),
        nullable=False,
    )
    stable_key: Mapped[str] = mapped_column(String(320), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    all_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timezone: Mapped[str] = mapped_column(String(128), nullable=False, default="UTC")
    location: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    deep_link: Mapped[str] = mapped_column(String(1_024), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        UniqueConstraint(
            "import_id",
            "stable_key",
            name="uq_hub_imported_calendar_events_import_key",
        ),
        Index("ix_hub_imported_calendar_events_import_start", "import_id", "starts_at"),
    )


class HubProviderRelayCacheRow(HubBase):
    """Last validated provider relay snapshot cached for snapshot consumer use."""

    __tablename__ = "hub_provider_relay_cache"

    cache_id: Mapped[str] = mapped_column(String(32), primary_key=True, default="active")
    profile_id: Mapped[str] = mapped_column(String(128), nullable=False)
    collector_device_id: Mapped[str] = mapped_column(String(32), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HubActivityRow(HubBase):
    __tablename__ = "hub_activity"

    entry_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(36), index=True)
    active_completion_key: Mapped[str | None] = mapped_column(String(300), unique=True)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class HubReflectionRow(HubBase):
    __tablename__ = "hub_reflections"

    reflection_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    display_date: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class HubPlaceRow(HubBase):
    __tablename__ = "hub_places"

    place_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class HubVisitRow(HubBase):
    __tablename__ = "hub_visits"

    visit_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    place_id: Mapped[str] = mapped_column(
        ForeignKey("hub_places.place_id", ondelete="CASCADE"), nullable=False, index=True
    )
    visited_on: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class HubMetricDefinitionRow(HubBase):
    __tablename__ = "hub_metric_definitions"
    metric_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    primary_source: Mapped[str | None] = mapped_column(String(128), nullable=True)


class HubMetricSourceRow(HubBase):
    __tablename__ = "hub_metric_sources"
    source_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    deleted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )


class HubMeasurementRow(HubBase):
    __tablename__ = "hub_measurements"
    source_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    metric_id: Mapped[str] = mapped_column(String(64), index=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    payload: Mapped[str] = mapped_column(Text)
    suppressed: Mapped[bool] = mapped_column(Boolean, default=False)


class HubLocationPermissionRow(HubBase):
    __tablename__ = "hub_location_permissions"
    source_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    discard_before: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HubLocationSampleRow(HubBase):
    __tablename__ = "hub_location_samples"
    source_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = (Index("ix_hub_location_source_time", "source_id", "recorded_at"),)


class HubDatabase:
    """Small, explicit database boundary used by the Hub composition root."""

    # Version 1 was the Phase 0 migration table. Version 2 adds the foundation
    # tables, version 3 adds local task/recurrence tables, version 4 adds
    # RSS/Atom subscriptions, entries, and local read state, and version 5 adds
    # webpage watch definitions, normalized observations, and alerts. Version 6 adds
    # message-source configuration and retained summaries; bodies intentionally have no
    # table. Version 7 adds identity-only local calendar completion state and
    # external-deletion tombstones. Version 8 adds the local Gmail-style
    # message category. Declarative table
    # Version 9 retires calendar-event completion and deletes those legacy rows.
    # Version 10 adds a safe provider URL to local tasks so imported tasks can
    # open their source platform without storing a private feed URL. Version
    # 11 adds explicitly local CSV/text calendar import batches and events.
    # Version 12 adds durable local deletion markers for external tasks.
    # Version 13 adds the locally cached, validated provider relay snapshot.
    # Declarative table creation remains idempotent so an older backup can be
    # restored and then migrated safely.
    # Version 14 adds Logging; version 15 adds local places and visit history.
    # Version 16 adds personal metric definitions, sources and measurements.
    # Version 17 adds focus sessions; version 18 adds local screen-time intervals.
    # Version 21 adds hidden device deletion markers without changing the wire contract.
    # Version 23 records origin devices for tasks, calendars, Activity, Reflection and place history.
    # Version 25 stores history metadata in its composite primary-key B-tree.
    CURRENT_SCHEMA_VERSION: ClassVar[int] = 27
    REQUIRED_TABLES: ClassVar[frozenset[str]] = frozenset(
        {
            "hub_schema_migrations",
            "hub_settings",
            "hub_source_connections",
            "hub_source_sync_state",
            "hub_inbox_items",
            "hub_audit_events",
            "hub_notification_deliveries",
            "hub_task_lists",
            "hub_tasks",
            "hub_task_tags",
            "hub_task_occurrences",
            "hub_task_deletion_markers",
            "hub_feed_subscriptions",
            "hub_feed_entries",
            "hub_feed_read_state",
            "hub_watch_definitions",
            "hub_watch_observations",
            "hub_watch_alerts",
            "hub_message_sources",
            "hub_message_summaries",
            "hub_calendar_event_states",
            "hub_calendar_imports",
            "hub_imported_calendar_events",
            "hub_provider_relay_cache",
        }
    )
    PHASE0_REQUIRED_TABLES: ClassVar[frozenset[str]] = frozenset({"hub_schema_migrations"})
    PHASE1_REQUIRED_TABLES: ClassVar[frozenset[str]] = frozenset(
        {
            "hub_schema_migrations",
            "hub_settings",
            "hub_source_connections",
            "hub_source_sync_state",
            "hub_inbox_items",
            "hub_audit_events",
            "hub_notification_deliveries",
        }
    )
    PHASE2_REQUIRED_TABLES: ClassVar[frozenset[str]] = frozenset(
        {
            "hub_schema_migrations",
            "hub_settings",
            "hub_source_connections",
            "hub_source_sync_state",
            "hub_inbox_items",
            "hub_audit_events",
            "hub_notification_deliveries",
            "hub_task_lists",
            "hub_tasks",
            "hub_task_tags",
            "hub_task_occurrences",
        }
    )
    PHASE4_REQUIRED_TABLES: ClassVar[frozenset[str]] = frozenset(
        REQUIRED_TABLES.difference(
            {
                "hub_watch_definitions",
                "hub_watch_observations",
                "hub_watch_alerts",
                "hub_message_sources",
                "hub_message_summaries",
                "hub_calendar_event_states",
                "hub_task_deletion_markers",
                "hub_provider_relay_cache",
            }
        )
    )
    PHASE5_REQUIRED_TABLES: ClassVar[frozenset[str]] = frozenset(
        REQUIRED_TABLES.difference(
            {
                "hub_message_sources",
                "hub_message_summaries",
                "hub_calendar_event_states",
                "hub_task_deletion_markers",
                "hub_provider_relay_cache",
            }
        )
    )
    PHASE6_REQUIRED_TABLES: ClassVar[frozenset[str]] = frozenset(
        REQUIRED_TABLES.difference(
            {
                "hub_calendar_event_states",
                "hub_calendar_imports",
                "hub_imported_calendar_events",
                "hub_task_deletion_markers",
                "hub_provider_relay_cache",
            }
        )
    )
    REQUIRED_TABLES_BY_VERSION: ClassVar[dict[int, frozenset[str]]] = {
        1: PHASE0_REQUIRED_TABLES,
        2: PHASE1_REQUIRED_TABLES,
        3: PHASE2_REQUIRED_TABLES,
        4: PHASE4_REQUIRED_TABLES,
        5: PHASE5_REQUIRED_TABLES,
        6: PHASE6_REQUIRED_TABLES,
        7: frozenset(
            REQUIRED_TABLES.difference({"hub_task_deletion_markers", "hub_provider_relay_cache"})
        ),
        8: frozenset(
            REQUIRED_TABLES.difference({"hub_task_deletion_markers", "hub_provider_relay_cache"})
        ),
        9: frozenset(
            REQUIRED_TABLES.difference({"hub_task_deletion_markers", "hub_provider_relay_cache"})
        ),
        10: frozenset(
            REQUIRED_TABLES.difference(
                {
                    "hub_calendar_imports",
                    "hub_imported_calendar_events",
                    "hub_task_deletion_markers",
                    "hub_provider_relay_cache",
                }
            )
        ),
        11: frozenset(
            REQUIRED_TABLES.difference({"hub_task_deletion_markers", "hub_provider_relay_cache"})
        ),
        12: frozenset(REQUIRED_TABLES.difference({"hub_provider_relay_cache"})),
        13: REQUIRED_TABLES,
        14: REQUIRED_TABLES | {"hub_activity", "hub_reflections"},
        15: REQUIRED_TABLES | {"hub_activity", "hub_reflections", "hub_places", "hub_visits"},
    }
    REQUIRED_TABLES_BY_VERSION[16] = REQUIRED_TABLES_BY_VERSION[15] | {
        "hub_metric_definitions",
        "hub_metric_sources",
        "hub_measurements",
    }
    REQUIRED_TABLES_BY_VERSION[17] = REQUIRED_TABLES_BY_VERSION[16] | {"hub_focus_sessions"}
    REQUIRED_TABLES_BY_VERSION[18] = REQUIRED_TABLES_BY_VERSION[17] | {"hub_screen_time_sessions"}
    REQUIRED_TABLES_BY_VERSION[19] = REQUIRED_TABLES_BY_VERSION[18] | {"hub_browser_time_sessions"}
    REQUIRED_TABLES_BY_VERSION[20] = REQUIRED_TABLES_BY_VERSION[19] | {
        "hub_location_permissions",
        "hub_location_samples",
    }
    REQUIRED_TABLES_BY_VERSION[21] = REQUIRED_TABLES_BY_VERSION[20]
    REQUIRED_TABLES_BY_VERSION[22] = REQUIRED_TABLES_BY_VERSION[21] | {
        "hub_history_sync",
        "hub_phone_usage",
    }
    REQUIRED_TABLES_BY_VERSION[23] = REQUIRED_TABLES_BY_VERSION[22]
    REQUIRED_TABLES_BY_VERSION[24] = REQUIRED_TABLES_BY_VERSION[23] | {"hub_playback_intervals"}
    REQUIRED_TABLES_BY_VERSION[25] = REQUIRED_TABLES_BY_VERSION[24]
    REQUIRED_TABLES_BY_VERSION[26] = REQUIRED_TABLES_BY_VERSION[25] | {
        "hub_sync_v2_streams",
        "hub_sync_v2_operations",
        "hub_sync_v2_outbox",
        "hub_sync_v2_outbox_objects",
        "hub_sync_v2_receipts",
        "hub_sync_v2_heads",
        "hub_sync_v2_control",
        "hub_sync_v2_permissions",
        "hub_sync_v2_changes",
        "hub_sync_v2_families",
        "hub_sync_v2_backfill",
        "hub_sync_v2_registrations",
        "hub_sync_v2_inbox",
        "hub_sync_v2_ack_outbox",
        "hub_sync_v2_raw_receipts",
        "hub_sync_v2_peer_progress",
        "hub_sync_v2_replica_objects",
        "hub_sync_v2_checkpoints",
        "hub_sync_v2_checkpoint_items",
        "hub_sync_v2_checkpoint_pages",
        "hub_sync_v2_legacy_deletions",
        "hub_sync_v2_conflicts",
        "hub_sync_v2_retirements",
    }
    REQUIRED_TABLES_BY_VERSION[27] = REQUIRED_TABLES_BY_VERSION[26] | {"hub_usage_events"}
    REQUIRED_TABLES = REQUIRED_TABLES_BY_VERSION[27]

    def __init__(self, path: Path | str) -> None:
        self.operation_lock = RLock()
        self._ambient_transaction = local()
        self._sync_capture_enabled = False
        self._capture_triggers_installed = False
        self.sync_change_revision = 0
        self.commit_revision = 0
        self.settings_revision = 0
        self.path = Path(path).expanduser().resolve(strict=False)
        self._assert_not_assistant_path(self.path)
        self.url = f"sqlite:///{self.path.as_posix()}"
        self.database_path = self.path
        self.database_url = self.url
        self.engine = self._create_engine()
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        self._closed = False

    def _create_engine(self):
        engine = create_engine(
            self.url,
            future=True,
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        event.listen(engine, "connect", self._configure_sqlite)
        event.listen(
            engine,
            "begin",
            lambda connection: connection.info.update(
                v2_wrote=False,
                settings_wrote=False,
                write_baseline=connection.connection.driver_connection.total_changes,
            ),
        )
        event.listen(engine, "commit", self._committed_write)
        event.listen(engine, "before_cursor_execute", self._track_v2_write)
        return engine

    def _track_v2_write(self, connection, _cursor, statement, _parameters, _context, _many):
        words = statement.lstrip().split(None, 1)
        if words and words[0].upper() in {
            "INSERT",
            "UPDATE",
            "DELETE",
            "REPLACE",
            "WITH",
        }:
            connection.info["v2_wrote"] = True
            if "hub_settings" in statement.lower():
                connection.info["settings_wrote"] = True

    def _committed_write(self, connection):
        # Conservative invalidation for a reviewed private recovery candidate.
        # It also covers device-local writes outside the sharing allowlist.
        if connection.connection.driver_connection.total_changes != connection.info.get(
            "write_baseline"
        ):
            self.commit_revision += 1
            if connection.info.get("settings_wrote"):
                self.settings_revision += 1

    @staticmethod
    def _configure_sqlite(dbapi_connection: Any, _: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA synchronous=FULL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Personal Hub database is closed")

    @staticmethod
    def _assert_not_assistant_path(path: Path) -> None:
        components = {component.casefold() for component in path.parts}
        if (
            path.name.casefold().removesuffix(".gz") == "assistant.db"
            or "localassistant" in components
        ):
            raise ValueError("Personal Hub storage cannot target Local Assistant data")

    def migrate(self) -> None:
        """Create or advance the idempotent Hub schema."""

        self._ensure_open()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            HubBase.metadata.create_all(self.engine)
        except OperationalError as error:
            # Concurrent launch can race between SQLite's table check and DDL.
            # Repeating idempotent creation is safe; every other failure remains
            # visible to the composition root.
            if "already exists" not in str(error).casefold():
                raise
            HubBase.metadata.create_all(self.engine)

        # A development database may have been created by an earlier Phase 4
        # build before conditional-request metadata was added.  SQLite cannot
        # express those additions through ``create_all``; add only the known,
        # non-secret columns with safe defaults so the migration stays
        # idempotent and existing feed content remains intact.
        self._ensure_feed_subscription_columns()
        self._ensure_message_summary_columns()
        self._ensure_task_columns()
        self._ensure_calendar_import_columns()
        self._ensure_metric_source_columns()
        checkpoint_columns = {
            column["name"]
            for column in sqlalchemy_inspect(self.engine).get_columns(
                "hub_sync_v2_checkpoint_items"
            )
        }
        if "archive_checkpoint_id" not in checkpoint_columns:
            with self.engine.begin() as connection:
                connection.exec_driver_sql(
                    "ALTER TABLE hub_sync_v2_checkpoint_items ADD COLUMN archive_checkpoint_id VARCHAR(32)"
                )

        with self.session() as session:
            # Explicit BEGIN also makes SQLite DDL transactional on Python's
            # legacy sqlite3 transaction mode, including a table rebuild failure.
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            from personal_hub.sync.v2.capture import drop_capture_triggers, install_capture_triggers

            drop_capture_triggers(session)
            row = session.get(HubSchemaVersionRow, 1)
            if row is None:
                session.add(HubSchemaVersionRow(id=1, version=self.CURRENT_SCHEMA_VERSION))
            elif row.version > self.CURRENT_SCHEMA_VERSION:
                raise RuntimeError("Personal Hub database uses a newer schema version")
            elif row.version < self.CURRENT_SCHEMA_VERSION:
                self._run_migrations(session, row.version)
            control = session.get(HubSyncV2ControlRow, 1)
            self._sync_capture_enabled = bool(control and control.enabled)
            if self._sync_capture_enabled:
                install_capture_triggers(session)
            self._capture_triggers_installed = self._sync_capture_enabled

    def _ensure_feed_subscription_columns(self) -> None:
        inspector = sqlalchemy_inspect(self.engine)
        table_names = set(inspector.get_table_names())
        if "hub_feed_subscriptions" not in table_names:
            return
        existing = {column["name"] for column in inspector.get_columns("hub_feed_subscriptions")}
        additions = {
            "allow_http": "BOOLEAN NOT NULL DEFAULT 0",
            "reviewed_origin": "VARCHAR(512)",
            "sync_state": "VARCHAR(32) NOT NULL DEFAULT 'stale'",
        }
        missing = [
            (name, definition) for name, definition in additions.items() if name not in existing
        ]
        if not missing:
            return
        with self.engine.begin() as connection:
            for name, definition in missing:
                # Names are fixed above, not user input; keeping the whitelist
                # explicit prevents accidental identifier injection in DDL.
                connection.exec_driver_sql(
                    f"ALTER TABLE hub_feed_subscriptions ADD COLUMN {name} {definition}"
                )

    def _ensure_message_summary_columns(self) -> None:
        inspector = sqlalchemy_inspect(self.engine)
        table_names = set(inspector.get_table_names())
        if "hub_message_summaries" not in table_names:
            return
        existing = {column["name"] for column in inspector.get_columns("hub_message_summaries")}
        if "category" in existing:
            return
        with self.engine.begin() as connection:
            # This is a fixed schema identifier and default, never user input.
            connection.exec_driver_sql(
                "ALTER TABLE hub_message_summaries "
                "ADD COLUMN category VARCHAR(16) NOT NULL DEFAULT 'primary'"
            )

    def _ensure_task_columns(self) -> None:
        inspector = sqlalchemy_inspect(self.engine)
        table_names = set(inspector.get_table_names())
        if "hub_tasks" not in table_names:
            return
        existing = {column["name"] for column in inspector.get_columns("hub_tasks")}
        additions = {
            "external_url": "VARCHAR(1024)",
            "source_label": "VARCHAR(160) NOT NULL DEFAULT 'Personal Hub'",
            "origin_device_id": "VARCHAR(32)",
            "time_mode": "VARCHAR(16) NOT NULL DEFAULT 'none'",
            "target_minutes": "INTEGER",
            "log_focus_duration": "BOOLEAN NOT NULL DEFAULT 0",
        }
        with self.engine.begin() as connection:
            for name, definition in additions.items():
                if name not in existing:
                    connection.exec_driver_sql(
                        f"ALTER TABLE hub_tasks ADD COLUMN {name} {definition}"
                    )

    def _ensure_calendar_import_columns(self) -> None:
        inspector = sqlalchemy_inspect(self.engine)
        table_names = set(inspector.get_table_names())
        if "hub_calendar_imports" not in table_names:
            return
        existing = {column["name"] for column in inspector.get_columns("hub_calendar_imports")}
        if "origin_device_id" in existing:
            return
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE hub_calendar_imports ADD COLUMN origin_device_id VARCHAR(32)"
            )

    def _ensure_metric_source_columns(self) -> None:
        inspector = sqlalchemy_inspect(self.engine)
        existing = {column["name"] for column in inspector.get_columns("hub_metric_sources")}
        if "deleted" not in existing:
            with self.engine.begin() as connection:
                connection.exec_driver_sql(
                    "ALTER TABLE hub_metric_sources ADD COLUMN deleted BOOLEAN NOT NULL DEFAULT 0"
                )

    def _run_migrations(self, session: Session, from_version: int) -> None:
        # All Hub tables are declaratively created above. Keeping the version
        # loop explicit makes later migrations additive and idempotent.
        version = from_version
        while version < self.CURRENT_SCHEMA_VERSION:
            version += 1
            if version == 9:
                session.execute(delete(HubCalendarEventStateRow))
            if version == 14:
                from personal_hub.logging.repository import backfill_completions

                backfill_completions(session)
            if version == 25:
                self._compact_history_schema(session)
        row = session.get(HubSchemaVersionRow, 1)
        if row is None:
            raise RuntimeError("Personal Hub schema version record is missing")
        row.version = version

    def _compact_history_schema(self, session: Session) -> None:
        connection = session.connection()
        tables = connection.exec_driver_sql("PRAGMA table_list").fetchall()
        if any(row[1] == "hub_history_sync" and row[4] == 1 for row in tables):
            return
        table = HubHistorySyncRow.__table__
        # Both DDL and identifiers come from our fixed schema, never external data.
        ddl = str(CreateTable(table).compile(dialect=self.engine.dialect))
        connection.exec_driver_sql(
            ddl.replace("CREATE TABLE hub_history_sync", "CREATE TABLE hub_history_sync_compact", 1)
        )
        columns = ", ".join(column.name for column in table.columns)
        connection.exec_driver_sql(
            f"INSERT INTO hub_history_sync_compact ({columns}) "
            f"SELECT {columns} FROM hub_history_sync"
        )
        connection.exec_driver_sql("DROP TABLE hub_history_sync")
        connection.exec_driver_sql(
            "ALTER TABLE hub_history_sync_compact RENAME TO hub_history_sync"
        )

    @contextmanager
    def session(self) -> Iterator[Session]:
        ambient = getattr(self._ambient_transaction, "session", None)
        if ambient is not None:
            yield ambient
            return
        with self.operation_lock, self._session() as session:
            yield session

    @contextmanager
    def atomic_session(self, *, suppress_sync_capture: bool = False) -> Iterator[Session]:
        """Share one native transaction across existing repositories on this thread."""
        if getattr(self._ambient_transaction, "session", None) is not None:
            raise RuntimeError("A native transaction is already active.")
        with self.operation_lock, self._session() as session:
            self._ambient_transaction.session = session
            control = session.get(HubSyncV2ControlRow, 1) if suppress_sync_capture else None
            was_importing = bool(control and control.importing)
            try:
                if control:
                    control.importing = True
                    session.flush()
                yield session
                session.flush()
                if control:
                    control.importing = was_importing
                    session.flush()
            finally:
                self._ambient_transaction.session = None

    @contextmanager
    def _session(self) -> Iterator[Session]:
        self._ensure_open()
        session = self.sessions()
        try:
            yield session
            session.flush()
            native_changed = False
            if self._sync_capture_enabled and session.connection().info.get("v2_wrote"):
                native_changed = bool(
                    session.connection()
                    .exec_driver_sql(
                        "UPDATE hub_sync_v2_control SET transaction_id=NULL WHERE transaction_id IS NOT NULL"
                    )
                    .rowcount
                )
            session.commit()
            if native_changed:
                self.sync_change_revision += 1
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def _readonly_connection(path: Path, *, immutable: bool = False) -> sqlite3.Connection:
        # ``mode=ro`` prevents integrity/restore validation from creating a
        # missing or malformed source file as a side effect.
        uri = (
            path.resolve(strict=False).as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")
        )
        return sqlite3.connect(uri, uri=True, timeout=1)

    @classmethod
    def _validate_database_file(cls, path: Path, *, immutable: bool = False) -> int:
        if not path.is_file():
            raise ValueError(f"Hub database source does not exist: {path}")
        connection: sqlite3.Connection | None = None
        try:
            connection = cls._readonly_connection(path, immutable=immutable)
            result = connection.execute("PRAGMA integrity_check").fetchone()
            if result is None or result[0] != "ok":
                raise ValueError("Hub database integrity check failed")
            version_row = connection.execute(
                "SELECT version FROM hub_schema_migrations WHERE id = 1"
            ).fetchone()
            if version_row is None:
                raise ValueError("Hub database schema version record is missing")
            version = int(version_row[0])
            if version > cls.CURRENT_SCHEMA_VERSION:
                raise ValueError("Hub database uses a newer schema version")
            required_tables = cls.REQUIRED_TABLES_BY_VERSION.get(version)
            if required_tables is None:
                raise ValueError(f"Hub database uses unsupported schema version: {version}")
            rows = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            table_names = {str(row[0]) for row in rows}
            missing = required_tables.difference(table_names)
            if missing:
                raise ValueError(
                    "Hub database is missing required tables: " + ", ".join(sorted(missing))
                )
            if version >= 21:
                columns = connection.execute("PRAGMA table_info(hub_metric_sources)").fetchall()
                if "deleted" not in {column[1] for column in columns}:
                    raise ValueError("Hub database is missing device deletion markers")
            return version
        except (OSError, sqlite3.DatabaseError) as error:
            raise ValueError("Hub database validation failed") from error
        finally:
            if connection is not None:
                connection.close()

    @staticmethod
    def _temporary_path(parent: Path, prefix: str) -> Path:
        descriptor, name = tempfile.mkstemp(prefix=prefix, suffix=".sqlite", dir=parent)
        os.close(descriptor)
        return Path(name)

    @staticmethod
    def _remove_sidecars(path: Path) -> None:
        for suffix in ("-wal", "-shm"):
            sidecar = path.with_name(path.name + suffix)
            with suppress(FileNotFoundError):
                sidecar.unlink()

    @classmethod
    def _online_copy(cls, source: Path, destination: Path) -> None:
        source_connection: sqlite3.Connection | None = None
        destination_connection: sqlite3.Connection | None = None
        try:
            source_connection = cls._readonly_connection(source)
            destination_connection = sqlite3.connect(str(destination), timeout=30)
            source_connection.backup(destination_connection)
            destination_connection.commit()
            # A portable backup must be self-contained, without WAL/SHM files
            # created by subsequent read-only validation or an archive operation.
            destination_connection.execute("PRAGMA journal_mode=DELETE")
        finally:
            if destination_connection is not None:
                destination_connection.close()
            if source_connection is not None:
                source_connection.close()

    def integrity_check(self) -> bool:
        """Return whether the active file passes SQLite integrity validation."""

        if self._closed or not self.path.is_file():
            return False
        try:
            self._validate_database_file(self.path)
        except ValueError:
            return False
        return True

    def backup(self, destination: Path | str) -> Path:
        """Write a verified online backup; a .gz suffix selects lossless compression."""

        with self.operation_lock:
            return self._backup(destination)

    def _backup(self, destination: Path | str) -> Path:

        self._ensure_open()
        self._validate_database_file(self.path)
        resolved = Path(destination).expanduser().resolve(strict=False)
        self._assert_not_assistant_path(resolved)
        if resolved in {self.path, Path(f"{self.path}-wal"), Path(f"{self.path}-shm")}:
            raise ValueError("Backup destination must differ from the active Hub database")
        resolved.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._temporary_path(resolved.parent, ".personal-hub-backup-")
        archive = None
        try:
            self._online_copy(self.path, temporary)
            self._validate_database_file(temporary)
            if resolved.suffix.casefold() == ".gz":
                archive = self._temporary_path(resolved.parent, ".personal-hub-archive-")
                compress_backup_file(temporary, archive)
                self._verify_archive(temporary, archive)
                os.replace(archive, resolved)
            else:
                os.replace(temporary, resolved)
        finally:
            with suppress(FileNotFoundError):
                temporary.unlink()
            self._remove_sidecars(temporary)
            if archive is not None:
                archive.unlink(missing_ok=True)
        return resolved

    def restore(
        self,
        source: Path | str,
        *,
        destination: Path | str | None = None,
        check_before_install=None,
    ) -> Path:
        """Restore a raw or bounded compressed backup under the database operation lock."""
        with self.operation_lock:
            self._ensure_open()
            if check_before_install:
                check_before_install()
            source_path = Path(source).expanduser().resolve(strict=False)
            self._assert_not_assistant_path(source_path)
            target = (
                self.path
                if destination is None
                else Path(destination).expanduser().resolve(strict=False)
            )
            self._assert_not_assistant_path(target)
            if source_path == target:
                raise ValueError("Restore source must differ from the active Hub database")
            target.parent.mkdir(parents=True, exist_ok=True)
            with expanded_backup(source_path, target.parent) as prepared:
                return self._restore(
                    prepared, destination=target, check_before_install=check_before_install
                )

    @classmethod
    def _verify_archive(cls, original: Path, archive: Path) -> None:
        with expanded_backup(archive, archive.parent) as expanded:
            if not files_equal(original, expanded):
                raise ValueError("Compressed backup verification failed")
            cls._validate_database_file(expanded, immutable=True)

    def archive_backup(self, source: Path | str) -> Path:
        """Replace an unchanged, verified historical backup with its gzip archive."""
        with self.operation_lock:
            return self._archive_backup(source)

    def _archive_backup(self, source: Path | str) -> Path:
        self._ensure_open()
        original = Path(source).expanduser().absolute()
        self._assert_not_assistant_path(original.resolve(strict=False))
        if original.is_symlink() or original.resolve() == self.path:
            raise ValueError("Only regular historical backups can be archived")
        if original.suffix.casefold() not in {".db", ".sqlite", ".sqlite3"}:
            raise ValueError("Choose a raw SQLite backup")
        before = original.stat()
        # A backup with active SQLite writers is not a static archive candidate.
        if any(Path(f"{original}{suffix}").exists() for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError("Backup is in use; keep its original files")
        self._validate_database_file(original, immutable=True)
        target = original.with_name(original.name + ".gz")
        if target.is_symlink():
            raise ValueError("Backup archive cannot be a symbolic link")
        temporary = self._temporary_path(original.parent, ".personal-hub-archive-")
        try:
            if target.exists():
                # Never overwrite a different recovery copy at the chosen name.
                self._verify_archive(original, target)
            else:
                compress_backup_file(original, temporary)
                self._verify_archive(original, temporary)
                # Exclusive publication cannot replace an archive created meanwhile.
                os.link(temporary, target)
            after = original.stat()
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (
                after.st_size,
                after.st_mtime_ns,
                after.st_ino,
            ):
                raise ValueError("Backup changed during compression; original retained")
            original.unlink()
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def compact(self) -> tuple[int, int]:
        """Repack SQLite in place, serializing local writers without replacing the file."""
        with self.operation_lock:
            self._ensure_open()
            before = self.path.stat().st_size
            with self.engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as connection:
                busy, *_ = connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)").one()
                if busy:
                    raise ValueError("Database is in use by another reader; retry compaction later")
                connection.exec_driver_sql("VACUUM")
                connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
            return before, self.path.stat().st_size

    def _restore(
        self,
        source: Path | str,
        *,
        destination: Path | str | None = None,
        check_before_install=None,
    ) -> Path:
        """Verify a source backup, then atomically restore it into the active DB."""

        self._ensure_open()
        source_path = Path(source).expanduser().resolve(strict=False)
        target = (
            self.path
            if destination is None
            else Path(destination).expanduser().resolve(strict=False)
        )
        self._assert_not_assistant_path(source_path)
        self._assert_not_assistant_path(target)
        if source_path == target:
            raise ValueError("Restore source must differ from the active Hub database")
        self._validate_database_file(source_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._temporary_path(target.parent, ".personal-hub-restore-")
        try:
            self._online_copy(source_path, temporary)
            self._validate_database_file(temporary)
            if check_before_install:
                check_before_install()
            if target == self.path:
                # Dispose every pooled connection before replacing the file, and
                # recreate the engine regardless of whether replacement fails.
                self.engine.dispose()
                self._remove_sidecars(target)
                try:
                    os.replace(temporary, target)
                    self.settings_revision += 1
                    self.commit_revision += 1
                except BaseException:
                    self.engine = self._create_engine()
                    self.sessions = sessionmaker(self.engine, expire_on_commit=False)
                    raise
                self.engine = self._create_engine()
                self.sessions = sessionmaker(self.engine, expire_on_commit=False)
                # A valid older Hub backup may be restored into a newer
                # application.  Re-run idempotent migrations only after the
                # verified file has been atomically installed.
                self.migrate()
            else:
                os.replace(temporary, target)
        finally:
            with suppress(FileNotFoundError):
                temporary.unlink()
        return target

    restore_from_backup = restore
    restore_backup = restore

    def close(self) -> None:
        with self.operation_lock:
            if self._closed:
                return
            self._closed = True
            self.engine.dispose()

    def __enter__(self) -> HubDatabase:
        self._ensure_open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


__all__ = [
    "HubAuditEventRow",
    "HubBase",
    "HubCalendarImportRow",
    "HubCalendarEventStateRow",
    "HubDatabase",
    "HubInboxItemRow",
    "HubImportedCalendarEventRow",
    "HubNotificationDeliveryRow",
    "HubSchemaVersionRow",
    "HubSettingRow",
    "HubSourceConnectionRow",
    "HubSourceSyncStateRow",
    "HubTaskDeletionMarkerRow",
    "HubTaskListRow",
    "HubTaskOccurrenceRow",
    "HubTaskRow",
    "HubTaskTagRow",
    "HubFeedEntryRow",
    "HubFeedReadStateRow",
    "HubFeedSubscriptionRow",
    "HubWatchDefinitionRow",
    "HubWatchObservationRow",
    "HubWatchAlertRow",
    "HubMessageSourceRow",
    "HubMessageSummaryRow",
]
