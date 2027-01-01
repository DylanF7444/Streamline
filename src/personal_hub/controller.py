"""Typed, non-Qt application boundary for Personal Hub.

The controller is intentionally a small composition layer.  Desktop code can use it to
read and mutate local Hub state without knowing about SQLAlchemy, provider adapters, or
the shape of the process bootstrap.  Remote source data remains in memory only; the
controller persists source identity and safe operational health metadata, never snapshots
or adapter exception text.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Lock, current_thread
from typing import Any, Protocol, cast
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from personal_hub import __version__
from personal_hub.browser_time.repository import BrowserTimeRepository
from personal_hub.calendar.contracts import (
    CalendarQuery,
    CalendarResult,
    CalendarSource,
)
from personal_hub.calendar.ical import (
    IcalCalendarFeed,
    IcalFeedFetcher,
    IcalFeedManager,
)
from personal_hub.calendar.local import (
    LOCAL_IMPORT_PROVIDER_ID,
    LOCAL_IMPORT_SOURCE_ID,
    CalendarImport,
    CalendarImportRepository,
    ImportedCalendarEvent,
)
from personal_hub.calendar.native import LOCAL_CALENDAR_ID, LocalCalendarItems
from personal_hub.calendar.service import CalendarService
from personal_hub.calendar.today import project_calendar_today
from personal_hub.config import HubSettings
from personal_hub.contracts import (
    AuditEvent,
    Freshness,
    InboxItem,
    InboxState,
    SourceConnection,
    SourceRef,
    SourceSyncState,
)
from personal_hub.diagnostics import DiagnosticsAggregator, DiagnosticsReport
from personal_hub.feeds.contracts import (
    FeedEntryRecord,
    FeedResult,
    FeedSnapshot,
    FeedSubscription,
    FeedSyncState,
)
from personal_hub.feeds.fetcher import FeedFetcher
from personal_hub.feeds.parser import matches_filters
from personal_hub.feeds.repository import FeedEntryRepository, FeedSubscriptionRepository
from personal_hub.feeds.security import origin_for_url
from personal_hub.feeds.service import FeedRefreshService
from personal_hub.feeds.today import project_feed_today
from personal_hub.imports import (
    BulkImportResult,
    CalendarImportItem,
    ImportFormat,
    ImportIssue,
    ImportTarget,
    TaskImportItem,
    normalize_import_name,
    normalize_import_target,
    parse_import,
    read_import_file,
)
from personal_hub.location_history.repository import LocationRepository
from personal_hub.logging.contracts import ActivityEntry, LogFilter, ReflectionEntry
from personal_hub.logging.repository import ActivityRepository, ReflectionRepository, save_activity
from personal_hub.messages import (
    MessageAttentionNotice,
    MessageBody,
    MessageQuery,
    MessageRepository,
    MessageResult,
    MessageService,
    MessageSnapshot,
    MessageSource,
    MessageSourceConfig,
    MessageSummary,
    MessageSyncState,
)
from personal_hub.messages.categories import MessageCategory
from personal_hub.metrics.contracts import STEPS
from personal_hub.metrics.repository import MetricsRepository
from personal_hub.places.contracts import Place, Visit
from personal_hub.places.repository import PlacesRepository
from personal_hub.reminders import DurableReminderClaimStore, ReminderService
from personal_hub.screen_time.repository import ScreenTimeRepository
from personal_hub.sources import (
    SourceDefinition,
    SourceRegistry,
    SourceResult,
    SourceService,
    SourceState,
    safe_state_message,
)
from personal_hub.storage.backup import backup_database, restore_database
from personal_hub.storage.database import HubActivityRow, HubDatabase, HubReflectionRow
from personal_hub.storage.repositories import (
    AuditRepository,
    InboxRepository,
    NotificationRepository,
    SettingsRepository,
    SourceRepository,
)
from personal_hub.storage.usage import StorageOptimizationResult, measure_local_storage
from personal_hub.sync import (
    SyncBundleError,
    SyncError,
    SyncRecord,
    SyncResult,
    SyncService,
    SyncSnapshot,
    SyncStatus,
)
from personal_hub.sync.calendar_source import ProviderRelayCalendarSource
from personal_hub.sync.contracts import JSONValue, SyncRole, SyncTombstone
from personal_hub.sync.relay_contracts import (
    PROVIDER_RELAY_MAX_AGE,
    RELAY_CATEGORIES,
    ProviderRelayCalendarSnapshot,
    ProviderRelayFeedSnapshot,
    ProviderRelayMessageSnapshot,
    ProviderRelaySnapshot,
    ProviderRelayWatchSnapshot,
)
from personal_hub.sync.repository import ProviderRelayRepository
from personal_hub.tasks import HubTask, HubTaskList, TaskFilter, TaskRepository
from personal_hub.tasks.contracts import TaskOccurrenceIdentity
from personal_hub.today import (
    DailyDigest,
    DailyDigestBuilder,
    TodayItem,
    TodayProjection,
    TodayProjector,
)
from personal_hub.watches import (
    AlertEvent,
    PageFetcher,
    WatchCondition,
    WatchDefinition,
    WatchObservation,
    WatchRepository,
    WatchResult,
    WatchService,
)

_SYNCABLE_HUB_SETTINGS = frozenset(
    {
        "default_timezone",
        "calendar_refresh_minutes",
        "digest_enabled",
        "digest_time",
        "inbox_retention_days",
        "audit_retention_days",
        "feed_retention_days",
        "feed_max_entries_per_subscription",
        "feed_refresh_minutes",
        "watch_observation_retention_days",
        "watch_max_observations_per_watch",
        "watch_refresh_minutes",
        "message_summary_retention_days",
        "message_max_summaries_per_source",
        "message_refresh_minutes",
        "remove_completed_tasks_after_due_date",
        "canvas_remove_completed_assignments",
        "ui_text_scale",
        "ui_high_contrast",
        "ui_reduced_motion",
        "ui_theme",
        "ui_accent_color",
        "ui_background_color",
        "ui_surface_color",
    }
)
_SYNCABLE_DYNAMIC_SETTINGS = frozenset(
    {
        "today_dashboard_layout",
        "today_section_order",
        "today_section_visibility",
        "calendar_view_mode",
        "calendar_selected_ids",
        "news_view_filters",
        "news_selected_subscription_ids",
        "message_category_filter",
    }
)
_SYNCABLE_COLLECTIONS = frozenset(
    {
        "settings",
        "task_lists",
        "tasks",
        "calendar_imports",
        "calendar_events",
        "feed_subscriptions",
        "watches",
    }
)


class HubContainerLike(Protocol):
    """The small part of the Hub container needed by the controller."""

    settings: HubSettings
    database: HubDatabase


class HubController:
    """Typed bridge between Hub UI composition and Hub-owned services.

    ``HubController(container)`` is the normal desktop construction form.  Explicit
    dependencies are also accepted so tests and headless tools can compose the same
    boundary without importing Qt.  All repositories are Hub-owned and all provider work
    is delegated to :class:`personal_hub.sources.SourceService`.
    """

    _FAILURE_STATES = frozenset(
        {
            SourceState.STALE,
            SourceState.PERMISSION_REQUIRED,
            SourceState.DISCONNECTED,
            SourceState.ERROR,
        }
    )
    _SUCCESS_STATES = frozenset({SourceState.READY, SourceState.EMPTY})

    def __init__(
        self,
        container: HubContainerLike | HubSettings | HubDatabase | None = None,
        *,
        settings: HubSettings | None = None,
        database: HubDatabase | None = None,
        source_service: SourceService | None = None,
        registry: SourceRegistry | None = None,
        settings_repository: SettingsRepository | None = None,
        source_repository: SourceRepository | None = None,
        inbox_repository: InboxRepository | None = None,
        audit_repository: AuditRepository | None = None,
        notification_repository: NotificationRepository | None = None,
        task_repository: TaskRepository | None = None,
        calendar_service: CalendarService | None = None,
        calendar_import_repository: CalendarImportRepository | None = None,
        ical_feed_manager: IcalFeedManager | None = None,
        feed_subscription_repository: FeedSubscriptionRepository | None = None,
        feed_entry_repository: FeedEntryRepository | None = None,
        feed_service: FeedRefreshService | None = None,
        watch_repository: WatchRepository | None = None,
        watch_service: WatchService | None = None,
        message_repository: MessageRepository | None = None,
        message_service: MessageService | None = None,
        diagnostics: DiagnosticsAggregator | None = None,
        sync_service: SyncService | None = None,
        network_paused_getter: Callable[[], bool] | None = None,
        application_version: str = __version__,
    ) -> None:
        """Build a controller around a migrated Hub database and source service.

        A database supplied by a composition container is not owned by the controller.
        When no database is supplied, one is created from ``settings`` and closed by the
        asynchronous shutdown hook.  Construction performs only idempotent Hub migration;
        it never calls a source adapter.
        """

        container_settings, container_database = _container_values(container)
        initial_settings = settings or container_settings
        selected_database = database or container_database

        if selected_database is None:
            if initial_settings is None:
                initial_settings = HubSettings()
            selected_database = HubDatabase(initial_settings.database_path)
            owns_database = True
        else:
            owns_database = False
            if initial_settings is None:
                initial_settings = HubSettings(
                    data_dir=selected_database.path.parent,
                    database_name=selected_database.path.name,
                )

        if initial_settings is None:  # pragma: no cover - defensive type narrowing
            initial_settings = HubSettings()
        if not _same_path(selected_database.path, initial_settings.database_path):
            raise ValueError("Hub controller settings and database paths must match")

        selected_database.migrate()
        self.container = container
        self.database = selected_database
        self.reflection_repository = ReflectionRepository(selected_database)
        self.screen_time_repository = ScreenTimeRepository(selected_database)
        self.screen_time_runtime = None
        from personal_hub.playback.repository import PlaybackRepository
        from personal_hub.screen_time.events import UsageEventRepository

        self.usage_event_repository = UsageEventRepository(selected_database)
        self.playback_repository = PlaybackRepository(selected_database)
        self.playback_runtime = None
        self.browser_time_repository = BrowserTimeRepository(selected_database)
        self.browser_time_runtime = None
        self.metrics_repository = MetricsRepository(selected_database)
        self.location_repository = LocationRepository(selected_database, self.metrics_repository)
        self.metrics_receiver = None
        self.metrics_cloud_relay = None
        self.metrics_locked = False
        self._owns_database = owns_database
        self.settings_repository = settings_repository or SettingsRepository(selected_database)
        self.sync_service = sync_service or SyncService(self.settings_repository)
        if self.reflection_repository.origin_device_id_getter is None:
            self.reflection_repository.origin_device_id_getter = self.sync_service.device_id
        self.activity_repository = ActivityRepository(
            selected_database,
            origin_device_id_getter=self.sync_service.device_id,
        )
        self.places_repository = PlacesRepository(
            selected_database,
            origin_device_id_getter=self.sync_service.device_id,
        )
        from personal_hub.phone_usage import PhoneUsageRepository
        from personal_hub.sync.history import HistorySync

        self.phone_usage_repository = PhoneUsageRepository(
            selected_database, self.metrics_repository, self.settings_repository
        )
        self.history_sync = HistorySync(self)
        self._sync_guard = Lock()
        self._network_paused = False
        self._network_paused_getter = network_paused_getter
        self.source_repository = source_repository or SourceRepository(selected_database)
        self.inbox_repository = inbox_repository or InboxRepository(selected_database)
        self.audit_repository = audit_repository or AuditRepository(selected_database)
        self.notification_repository = notification_repository or NotificationRepository(
            selected_database
        )
        self.task_repository = task_repository or TaskRepository(
            selected_database,
            origin_device_id_getter=self.sync_service.device_id,
        )
        if (
            isinstance(self.task_repository, TaskRepository)
            and self.task_repository.origin_device_id_getter is None
        ):
            self.task_repository.origin_device_id_getter = self.sync_service.device_id
        self.task_list_repository = self.task_repository.lists
        self._settings_defaults = initial_settings
        self._settings = _load_controller_settings(
            self.settings_repository,
            defaults=initial_settings,
            database_path=selected_database.path,
        )
        self.provider_relay_repository = ProviderRelayRepository(selected_database)
        self._provider_relay_calendar_source_ids: set[str] = set()
        self.calendar_service = calendar_service or CalendarService()
        self.calendar_import_repository = calendar_import_repository or CalendarImportRepository(
            selected_database,
            origin_device_id_getter=self.sync_service.device_id,
        )
        if (
            isinstance(self.calendar_import_repository, CalendarImportRepository)
            and self.calendar_import_repository.origin_device_id_getter is None
        ):
            self.calendar_import_repository.origin_device_id_getter = self.sync_service.device_id
        self.local_calendar = LocalCalendarItems(
            self.calendar_import_repository, self.settings_repository
        )
        selected_ical_manager = ical_feed_manager or getattr(container, "ical_feed_manager", None)
        self.ical_feed_manager = selected_ical_manager or IcalFeedManager(
            self.settings_repository,
            self.calendar_service,
            fetcher=IcalFeedFetcher(
                allow_http=self._settings.allow_insecure_feed_http,
            ),
        )
        self.feed_subscription_repository = (
            feed_subscription_repository or FeedSubscriptionRepository(selected_database)
        )
        self.feed_entry_repository = feed_entry_repository or FeedEntryRepository(
            selected_database,
            max_entries=max(5_000, self._settings.feed_max_entries_per_subscription),
            max_entries_per_subscription=self._settings.feed_max_entries_per_subscription,
            retention=timedelta(days=self._settings.feed_retention_days),
        )
        self.feed_service = feed_service or FeedRefreshService(
            FeedFetcher(
                allow_http=self._settings.allow_insecure_feed_http,
            ),
        )
        self._restore_feed_service()
        self.watch_repository = watch_repository or WatchRepository(
            selected_database,
            observation_retention=timedelta(days=self._settings.watch_observation_retention_days),
            max_observations_per_watch=self._settings.watch_max_observations_per_watch,
        )
        self.watch_service = watch_service or WatchService(
            self.watch_repository,
            PageFetcher(
                allow_http=self._settings.allow_insecure_watch_http,
            ),
        )
        self.message_repository = message_repository or MessageRepository(
            selected_database,
            max_summaries_per_source=self._settings.message_max_summaries_per_source,
        )
        self.message_service = message_service or MessageService(
            self.message_repository,
        )

        if source_service is None:
            source_service = cast(
                SourceService | None,
                getattr(container, "source_service", None) or getattr(container, "sources", None),
            )
        service_registry = getattr(source_service, "registry", None)
        selected_registry = (
            registry
            or service_registry
            or cast(SourceRegistry | None, getattr(container, "registry", None))
            or SourceRegistry()
        )
        if source_service is None:
            source_service = SourceService(
                selected_registry,
            )
        elif (
            registry is not None
            and service_registry is not None
            and registry is not service_registry
        ):
            raise ValueError("source_service and registry must refer to the same registry")
        self.source_service = source_service
        self.registry = cast(SourceRegistry, getattr(source_service, "registry", selected_registry))

        def network_paused_getter() -> bool:
            return self.network_requests_paused

        _set_service_network_paused_getter(source_service, network_paused_getter)
        _set_service_network_paused_getter(self.calendar_service, network_paused_getter)
        _set_service_network_paused_getter(self.ical_feed_manager, network_paused_getter)
        _set_service_network_paused_getter(self.feed_service, network_paused_getter)
        _set_service_network_paused_getter(self.watch_service, network_paused_getter)
        _set_service_network_paused_getter(self.message_service, network_paused_getter)

        self._diagnostics = diagnostics or DiagnosticsAggregator(
            application_version=application_version,
        )
        self.today_projector = TodayProjector(
            self.task_repository,
            timezone=self._settings.default_timezone,
        )
        self.digest_builder = DailyDigestBuilder(projector=self.today_projector)
        self.reminder_service = ReminderService(
            DurableReminderClaimStore(self.notification_repository),
            timezone=self._settings.default_timezone,
        )
        self._refresh_tasks: set[asyncio.Task[Any]] = set()
        self._message_attention_notice_keys: list[str] = []
        self._message_attention_notice_lock = Lock()
        self._closed = False
        self._restore_provider_relay_cache()

    @property
    def settings(self) -> HubSettings:
        """Return the current validated Hub settings snapshot."""

        return self._settings

    @property
    def network_refresh_paused(self) -> bool:
        """Return whether local lifecycle state currently pauses network refresh."""

        return self._network_paused or bool(
            self._network_paused_getter and self._network_paused_getter()
        )

    @property
    def network_requests_paused(self) -> bool:
        """Include the relay consumer's independent provider-network restriction."""

        return self.network_refresh_paused or self.sync_service.provider_relay_role() == "consumer"

    def set_network_paused(self, paused: bool) -> None:
        """Set the session-only refresh pause for standalone controller use."""

        self._network_paused = bool(paused)
        if paused and self.metrics_receiver:
            self.metrics_receiver.stop()
        if paused and self.metrics_cloud_relay:
            self.metrics_cloud_relay.pause()

    @property
    def is_closed(self) -> bool:
        return self._closed

    @property
    def closed(self) -> bool:
        return self._closed

    def get_settings(self) -> HubSettings:
        return self._settings

    current_settings = get_settings

    def update_settings(
        self,
        settings: HubSettings | Mapping[str, Any] | None = None,
        **changes: Any,
    ) -> HubSettings:
        """Validate and persist a complete settings snapshot.

        Storage location is fixed after the controller opens its database.  This prevents
        a UI settings edit from silently directing subsequent writes to another database.
        """

        self._ensure_open()
        if settings is None:
            values: dict[str, Any] = self._settings.model_dump()
        elif isinstance(settings, HubSettings):
            values = settings.model_dump()
        elif isinstance(settings, Mapping):
            values = self._settings.model_dump()
            values.update(settings)
        else:
            raise TypeError("settings must be HubSettings, a mapping, or None")
        values.update(changes)
        if "canvas_remove_completed_assignments" in values:
            values["remove_completed_tasks_after_due_date"] = values.pop(
                "canvas_remove_completed_assignments"
            )
        updated = HubSettings.model_validate(values)
        if not _same_path(updated.database_path, self.database.path):
            raise ValueError("Hub controller settings cannot change the active database path")
        self.settings_repository.save_settings(updated)
        self._apply_runtime_settings(updated)
        return updated

    def _apply_runtime_settings(self, updated: HubSettings) -> None:
        """Refresh in-memory policy after its native settings transaction commits."""
        self._settings = updated
        self.ical_feed_manager.set_allow_http(updated.allow_insecure_feed_http)
        if isinstance(self.feed_service.fetcher, FeedFetcher):
            self.feed_service.fetcher.allow_http = updated.allow_insecure_feed_http
        self.feed_entry_repository.retention = timedelta(days=updated.feed_retention_days)
        self.feed_entry_repository.max_entries_per_subscription = (
            updated.feed_max_entries_per_subscription
        )
        self.feed_entry_repository.max_entries = max(
            5_000,
            updated.feed_max_entries_per_subscription,
        )
        self.watch_repository.observation_retention = timedelta(
            days=updated.watch_observation_retention_days
        )
        self.watch_repository.max_observations_per_watch = updated.watch_max_observations_per_watch
        if isinstance(self.watch_service.fetcher, PageFetcher):
            self.watch_service.fetcher.allow_http = updated.allow_insecure_watch_http
        self.message_repository.max_summaries_per_source = updated.message_max_summaries_per_source
        if updated.default_timezone != self.today_projector.timezone.key:
            self.today_projector = TodayProjector(
                self.task_repository,
                timezone=updated.default_timezone,
            )
            self.digest_builder = DailyDigestBuilder(projector=self.today_projector)
            self.reminder_service = ReminderService(
                DurableReminderClaimStore(self.notification_repository),
                timezone=updated.default_timezone,
            )

    save_settings = update_settings

    # ------------------------------------------------------------------
    # Source and Inbox projections used by desktop composition.

    def list_sources(self, *, enabled_only: bool = False) -> tuple[SourceDefinition, ...]:
        entries = sorted(self.registry.all(), key=lambda entry: entry.source_id)
        for entry in entries:
            persisted = self.source_repository.get(entry.source_id)
            if persisted is not None and persisted.enabled != entry.definition.enabled:
                self.registry.set_enabled(entry.source_id, persisted.enabled)
        entries = sorted(self.registry.all(), key=lambda entry: entry.source_id)
        if enabled_only:
            entries = [entry for entry in entries if entry.definition.enabled]
        return tuple(entry.definition for entry in entries)

    source_definitions = list_sources
    source_list = list_sources
    sources = list_sources

    def list_source_connections(self, *, enabled_only: bool = False) -> list[SourceConnection]:
        return self.source_repository.list(enabled_only=enabled_only)

    source_connections = list_source_connections

    def set_source_enabled(self, source_id: str, enabled: bool) -> SourceDefinition:
        self._ensure_open()
        entry = self.registry.set_enabled(source_id, enabled)
        connection = self.source_repository.get(source_id)
        timestamp = datetime.now(UTC)
        if connection is None:
            connection = SourceConnection(
                connection_id=source_id,
                provider_id=entry.provider_id,
                account_label=entry.definition.display_name,
                enabled=enabled,
                created_at=timestamp,
                updated_at=timestamp,
            )
        else:
            connection = connection.model_copy(update={"enabled": enabled, "updated_at": timestamp})
        self.source_repository.save(connection)
        return entry.definition

    def source_result(self, source_id: str) -> SourceResult | None:
        result = self.source_service.last_result(source_id)
        if result is not None:
            return result
        state = self.source_repository.get_sync_state(source_id)
        if state is None:
            return None
        return self._result_from_persisted_state(source_id, state)

    source_status = source_result
    get_source_status = source_result

    def list_source_results(self) -> tuple[SourceResult, ...]:
        source_ids = set(self.registry.source_ids)
        values = [
            result
            for source_id in sorted(source_ids)
            if (result := self.source_result(source_id)) is not None
        ]
        return tuple(values)

    source_results = list_source_results
    source_statuses = list_source_results

    def source_sync_state(self, source_id: str) -> SourceSyncState | None:
        return self.source_repository.get_sync_state(source_id)

    source_health = source_sync_state

    def list_source_sync_states(self) -> list[SourceSyncState]:
        return self.source_repository.list_sync_states()

    source_sync_states = list_source_sync_states

    def list_inbox(
        self,
        *,
        state: InboxState | None = None,
        limit: int = 100,
    ) -> list[InboxItem]:
        return self.inbox_repository.list(state=state, limit=limit)

    inbox_items = list_inbox
    list_inbox_items = list_inbox
    get_inbox = list_inbox
    inbox = list_inbox

    def unread_inbox_count(self) -> int:
        return self.inbox_repository.unread_count()

    unread_count = unread_inbox_count

    def set_inbox_state(
        self,
        item_id: str,
        state: InboxState,
        *,
        at: datetime | None = None,
    ) -> InboxItem | None:
        return self.inbox_repository.set_state(item_id, state, at=at)

    def mark_inbox_read(self, item_id: str, *, at: datetime | None = None) -> InboxItem | None:
        return self.inbox_repository.mark_read(item_id, at=at)

    def mark_inbox_unread(self, item_id: str, *, at: datetime | None = None) -> InboxItem | None:
        return self.inbox_repository.mark_unread(item_id, at=at)

    def dismiss_inbox(self, item_id: str, *, at: datetime | None = None) -> InboxItem | None:
        return self.inbox_repository.dismiss(item_id, at=at)

    def archive_inbox(self, item_id: str, *, at: datetime | None = None) -> InboxItem | None:
        return self.inbox_repository.archive(item_id, at=at)

    read_inbox = mark_inbox_read
    unread_inbox = mark_inbox_unread
    dismiss = dismiss_inbox
    archive = archive_inbox

    def run_retention_cleanup(self, *, now: datetime | None = None) -> dict[str, int]:
        """Apply every Hub-owned retention policy without performing network work."""

        self._ensure_open()
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("retention cleanup timestamp must be timezone-aware")
        timestamp = timestamp.astimezone(UTC)
        removed = {
            "inbox": self.inbox_repository.cleanup(
                timestamp - timedelta(days=self._settings.inbox_retention_days),
                states=("archived", "dismissed"),
            ),
            "audit": self.audit_repository.cleanup(
                timestamp - timedelta(days=self._settings.audit_retention_days)
            ),
            "feeds": self.feed_entry_repository.cleanup(
                timestamp - timedelta(days=self._settings.feed_retention_days)
            ),
            "watches": self.watch_repository.cleanup(now=timestamp),
            "messages": self.message_repository.cleanup(now=timestamp),
            "notifications": self.notification_repository.cleanup(now=timestamp),
            "location_history": self.location_repository.cleanup(now=timestamp),
            "playback": self.playback_repository.cleanup(
                int(
                    self.settings_repository.get("playback.settings", {}).get("retention_days", 30)
                ),
                timestamp,
            ),
        }
        self.audit_repository.add(
            AuditEvent(
                event_type="maintenance.retention",
                source_type="hub",
                source_id=None,
                outcome="succeeded",
                occurred_at=timestamp,
                metadata={
                    "records_removed": sum(removed.values()),
                    "category_count": len(removed),
                },
            )
        )
        return removed

    cleanup_retained_data = run_retention_cleanup

    def cleanup_completed_tasks_after_due_date(self, *, now: datetime | None = None) -> int:
        """Remove completed, past-due local tasks when the opt-in setting is enabled."""

        self._ensure_open()
        if not self._settings.remove_completed_tasks_after_due_date:
            return 0
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("task cleanup timestamp must be timezone-aware")
        timestamp = timestamp.astimezone(UTC)
        removed = 0
        for task in self.task_repository.completed_past_due(now=timestamp, limit=10_000):
            if task.recurrence is not None and self.task_repository.is_active_recurrence_anchor(
                task.task_id
            ):
                # The first occurrence supplies month/year recurrence anchoring while
                # later occurrences remain active. Keep that one local record intact.
                continue
            if "canvas" in task.tags:
                # Keep a provider-scoped marker for Canvas imports so the next feed
                # refresh cannot recreate a task removed from Personal Hub.
                external_key = task.external_url or f"canvas-task:{task.task_id}"
                was_removed = self.task_repository.mark_deleted_on_hub(
                    task.task_id,
                    provider_id="canvas",
                    external_key=external_key,
                    deleted_at=timestamp,
                )
            else:
                was_removed = self.task_repository.delete(task.task_id)
            removed += int(was_removed)
        if removed:
            self.audit_repository.add(
                AuditEvent(
                    event_type="task.due_date_cleanup",
                    source_type="local_tasks",
                    source_id=None,
                    outcome="succeeded",
                    occurred_at=timestamp,
                    metadata={"records_removed": removed},
                )
            )
        return removed

    cleanup_completed_tasks = cleanup_completed_tasks_after_due_date

    # ------------------------------------------------------------------
    # Private Logging: no provider calls, task mutations, or content auditing.

    def list_activity(self, options: LogFilter | None = None) -> list[ActivityEntry]:
        self._ensure_open()
        return self.activity_repository.list(options)

    def log_progress(self, **values: object) -> ActivityEntry:
        self._ensure_open()
        task_id = values.get("task_id")
        if task_id:
            task = self.get_task(str(task_id))
            if task is None:
                raise ValueError("linked task is unavailable")
            values.setdefault("list_id", task.list_id)
            values.setdefault("tags", task.tags)
        list_id = values.get("list_id")
        if list_id:
            task_list = self.task_list_repository.get(list_id)
            if task_list is None:
                raise ValueError("linked list is unavailable")
            values["list_name"] = task_list.name
        return self.activity_repository.add(ActivityEntry(**values))

    def update_activity(self, entry_id: str, **changes: object) -> ActivityEntry:
        self._ensure_open()
        current = self.activity_repository.get(entry_id)
        if current and current.kind == "manual":
            if changes.get("task_id") and changes["task_id"] != current.task_id:
                linked = self.get_task(str(changes["task_id"]))
                if linked is None:
                    raise ValueError("linked task is unavailable")
            if "list_id" in changes:
                identifier = changes["list_id"]
                task_list = self.task_list_repository.get(identifier) if identifier else None
                if identifier and task_list is None and identifier != current.list_id:
                    raise ValueError("linked list is unavailable")
                changes["list_name"] = (
                    task_list.name if task_list else (current.list_name if identifier else None)
                )
        return self.activity_repository.update(entry_id, **changes)

    def delete_activity(self, entry_id: str) -> bool:
        self._ensure_open()
        return self.activity_repository.delete(entry_id)

    def activity_summary(self, options: LogFilter) -> dict[str, object]:
        self._ensure_open()
        return self.activity_repository.summary(options)

    def register_replay_stat_provider(self, source_id: str, label: str, factory):
        """Register local application code, never executable configuration or remote content.

        A factory takes (day, timezone) and returns StatProviders declaring their own
        consent, coverage, precision and privacy behavior. Registration collects nothing.
        """
        self._ensure_open()
        if not source_id or not label or not callable(factory):
            raise ValueError("replay providers require a source ID, label and local factory")
        if source_id in {
            "activity",
            "app_usage",
            "site_usage",
            "steps",
            "travel",
            "phone_usage",
            "calendar",
        }:
            raise ValueError("built-in replay sources cannot be replaced")
        if not hasattr(self, "_replay_stat_factories"):
            self._replay_stat_factories = {}
        self._replay_stat_factories[source_id] = (label, factory)

    def replay_stat_sources(self):
        return {
            key: label for key, (label, _) in getattr(self, "_replay_stat_factories", {}).items()
        }

    def day_replay(
        self,
        day: date,
        *,
        visible_sources=None,
        limit: int = 200,
        extra_providers=(),
        timezone=None,
    ):
        from personal_hub.logging.replay import build_day_replay

        self._ensure_open()
        if self.metrics_locked or self.settings.privacy_masking:
            raise ValueError("Day Replay is hidden for privacy")
        registered = []
        for source_id, (_, factory) in getattr(self, "_replay_stat_factories", {}).items():
            if visible_sources is None or source_id in visible_sources:
                created = tuple(factory(day, timezone or self.settings.default_timezone))
                if any(provider.definition.source_id != source_id for provider in created):
                    raise ValueError("replay provider must retain its registered source identity")
                registered.extend(created)
        return build_day_replay(
            self,
            day,
            visible_sources=visible_sources,
            limit=limit,
            extra_providers=(*registered, *extra_providers),
            timezone=timezone,
        )

    def weekly_review(self, day: date, *, limit: int = 200):
        from personal_hub.logging.weekly_review import build_weekly_review

        self._ensure_open()
        selected = self.settings_repository.get("logging.weekly_metrics", [])
        if not isinstance(selected, list):
            selected = []
        return build_weekly_review(
            self.activity_repository,
            self.reflection_repository,
            self.screen_time_repository,
            self.browser_time_repository,
            self.metrics_repository,
            day=day,
            timezone=self.settings.default_timezone,
            metric_ids=tuple(item for item in selected[:64] if isinstance(item, str)),
            limit=limit,
        )

    def list_reflections(self, options: LogFilter | None = None) -> list[ReflectionEntry]:
        self._ensure_open()
        return self.reflection_repository.list(options)

    def save_reflection(self, entry: ReflectionEntry) -> ReflectionEntry:
        self._ensure_open()
        current = self.reflection_repository.get(entry.reflection_id)
        values = entry.model_dump()
        if current:
            values["created_at"] = current.created_at
        values["updated_at"] = max(datetime.now(UTC), entry.created_at, entry.updated_at)
        return self.reflection_repository.save(ReflectionEntry.model_validate(values))

    def delete_reflection(self, reflection_id: str) -> bool:
        self._ensure_open()
        return self.reflection_repository.delete(reflection_id)

    def set_reflection_sync(self, enabled: bool) -> None:
        self._ensure_open()
        if type(enabled) is not bool:
            raise ValueError("reflection sync requires an explicit choice")
        self.settings_repository.set("logging.sync_reflections", enabled)

    def logging_retention(
        self, *, days: int | None = None, now: datetime | None = None, apply: bool = False
    ) -> dict[str, int]:
        """Explicit preview/apply only; ordinary maintenance never removes Logging."""
        self._ensure_open()
        if days is not None and (type(days) is not int or not 1 <= days <= 36500):
            raise ValueError("Logging retention must be keep forever or 1–36500 days")
        timestamp = _utc_sync_time(now)
        if days is None:
            return {"activity": 0, "reflections": 0}
        cutoff = timestamp - timedelta(days=days)
        with self.database.session() as session:
            from sqlalchemy import select

            activity = session.scalars(
                select(HubActivityRow).where(
                    HubActivityRow.occurred_at < cutoff.replace(tzinfo=None)
                )
            ).all()
            reflections = session.scalars(
                select(HubReflectionRow).where(
                    HubReflectionRow.display_date
                    < cutoff.astimezone(ZoneInfo(self.settings.default_timezone)).date().isoformat()
                )
            ).all()
            result = {"activity": len(activity), "reflections": len(reflections)}
            if apply:
                for row in (*activity, *reflections):
                    session.delete(row)
            return result

    # Local tasks, Today, reminders, and deterministic digests.

    def list_tasks(
        self,
        filters: TaskFilter | None = None,
        **options: Any,
    ) -> list[HubTask]:
        self._ensure_open()
        return self.task_repository.list(filters, **options)

    tasks = list_tasks

    def get_task(self, task_id: str) -> HubTask | None:
        self._ensure_open()
        return self.task_repository.get(task_id)

    def create_task(self, task: HubTask | None = None, **values: object) -> HubTask:
        self._ensure_open()
        created = self.task_repository.create(task, **values)
        self._audit_task_change("task.created", created)
        return created

    add_task = create_task

    def update_task(self, task_id: str, **changes: object) -> HubTask | None:
        self._ensure_open()
        updated = self.task_repository.update(task_id, **changes)
        if updated is not None:
            self._audit_task_change("task.updated", updated)
        return updated

    edit_task = update_task

    def complete_task(
        self,
        task_id: str,
        *,
        completed_at: datetime | None = None,
    ) -> tuple[HubTask | None, HubTask | None]:
        self._ensure_open()
        completed, following = self.task_repository.complete_with_next(
            task_id,
            completed_at=completed_at,
        )
        if completed is not None:
            self._audit_task_change("task.completed", completed)
        return completed, following

    def undo_task(self, task_id: str, *, at: datetime | None = None) -> HubTask | None:
        self._ensure_open()
        current = self.task_repository.get(task_id)
        if current is None:
            return None
        restored = (
            self.task_repository.unarchive(task_id, at=at)
            if current.state == "archived"
            else self.task_repository.undo(task_id, at=at)
        )
        if restored is not None:
            self._audit_task_change("task.restored", restored)
        return restored

    undo_task_action = undo_task

    def archive_task(self, task_id: str, *, at: datetime | None = None) -> HubTask | None:
        self._ensure_open()
        archived = self.task_repository.archive(task_id, at=at)
        if archived is not None:
            self._audit_task_change("task.archived", archived)
        return archived

    def list_task_lists(self, *, limit: int = 1_000) -> list[HubTaskList]:
        self._ensure_open()
        return self.task_list_repository.list(limit=limit)

    def create_task_list(self, name: str) -> HubTaskList:
        self._ensure_open()
        return self.task_list_repository.create(name)

    def today_projection(
        self,
        *,
        now: datetime | None = None,
        limit: int | None = None,
    ) -> TodayProjection:
        self._ensure_open()
        return self.today_projector.project(now=now, limit=limit)

    today = today_projection

    def daily_digest(self, *, now: datetime | None = None) -> DailyDigest:
        self._ensure_open()
        projection = self.today_projection(now=now)
        return self.digest_builder.build(projection)

    async def reconcile_task_reminders(
        self,
        *,
        now: datetime | None = None,
        limit: int = 1_000,
    ) -> tuple[InboxItem, ...]:
        """Claim due reminder identities and persist their safe Inbox projections."""

        self._ensure_open()
        tasks = self.task_repository.list(state="open", limit=10_000)
        items = await self.reminder_service.emit_due(tasks, now=now, limit=limit)
        return tuple(self.inbox_repository.add(item) for item in items)

    # ------------------------------------------------------------------
    # Read-only calendar sources and Today event projection.

    def register_calendar_source(
        self,
        source: CalendarSource,
        *,
        source_id: str | None = None,
    ) -> CalendarSource:
        self._ensure_open()
        return self.calendar_service.register(source, source_id=source_id)

    def calendar_results(self) -> tuple[CalendarResult, ...]:
        self._ensure_open()
        if not self._consumer_relay_enabled("calendar"):
            return ()
        return self.calendar_service.results()

    async def refresh_calendars(
        self,
        query: CalendarQuery,
        source_ids: Iterable[str] | None = None,
        *,
        queries_by_source: Mapping[str, CalendarQuery] | None = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, CalendarResult]:
        self._ensure_open()
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            if queries_by_source is not None:
                selected = tuple(
                    self.calendar_service.source_ids if source_ids is None else source_ids
                )
                unknown = set(queries_by_source).difference(selected)
                if unknown:
                    raise ValueError("calendar query mapping contains an unselected source")
                values = await asyncio.gather(
                    *(
                        self.calendar_service.refresh(
                            source_id,
                            queries_by_source.get(source_id, query),
                            timeout_seconds=timeout_seconds,
                        )
                        for source_id in selected
                    )
                )
                results = dict(zip(selected, values, strict=True))
                return results
            results = await self.calendar_service.refresh_all(
                query,
                source_ids,
                timeout_seconds=timeout_seconds,
            )
            return results
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    def calendar_today_items(
        self,
        *,
        day: date | None = None,
        timezone: str | None = None,
        selected_calendar_keys: Iterable[str] | None = None,
        limit: int = 200,
    ) -> tuple[TodayItem, ...]:
        selected = None if selected_calendar_keys is None else set(selected_calendar_keys)
        linked_google_ids = (
            self.local_calendar.remote_ids()
            if selected is None
            or _calendar_selection_matches(LOCAL_IMPORT_SOURCE_ID, str(LOCAL_CALENDAR_ID), selected)
            else frozenset()
        )
        relay_snapshot = (
            self.provider_relay_repository.get()
            if self.provider_relay_role() == "consumer"
            else None
        )
        relay_device_id = (
            relay_snapshot.collector_device_id
            if relay_snapshot is not None and relay_snapshot.expires_at > datetime.now(UTC)
            else None
        )
        local_device_id = self.sync_service.device_id()
        events_by_identity = {}
        for result in self.calendar_results():
            if result.snapshot is None:
                continue
            source = self.calendar_service.source(result.source_id)
            origin_device_id = (
                relay_device_id
                if isinstance(source, ProviderRelayCalendarSource)
                else local_device_id
            )
            for event in result.snapshot.events:
                if (
                    result.provider_id == "google-calendar"
                    and (event.calendar_id, event.event_id) in linked_google_ids
                ):
                    continue
                if selected is not None and not _calendar_selection_matches(
                    result.source_id,
                    event.calendar_id,
                    selected,
                ):
                    continue
                events_by_identity[(result.source_id, event.calendar_id, event.event_id)] = (
                    event.model_copy(update={"origin_device_id": origin_device_id})
                )
        display_timezone = timezone or self._settings.default_timezone
        zone = ZoneInfo(display_timezone)
        selected_day = day or datetime.now(zone).date()
        day_start = datetime.combine(selected_day, time.min, tzinfo=zone)
        day_end = day_start + timedelta(days=1)
        imported_batches = {
            item.import_id: item for item in self.calendar_import_repository.list_imports()
        }
        for imported in self.calendar_import_repository.list_events(
            starts_at=day_start,
            ends_at=day_end,
            limit=5_000,
        ):
            if selected is not None and not _calendar_selection_matches(
                LOCAL_IMPORT_SOURCE_ID,
                str(imported.import_id),
                selected,
            ):
                continue
            events_by_identity[
                (LOCAL_IMPORT_SOURCE_ID, str(imported.import_id), str(imported.event_id))
            ] = imported.as_calendar_event(
                calendar_name=(
                    imported_batches[imported.import_id].name
                    if imported.import_id in imported_batches
                    else "Imported calendar"
                ),
                origin_device_id=(
                    imported_batches[imported.import_id].origin_device_id
                    if imported.import_id in imported_batches
                    else None
                ),
            )
        return project_calendar_today(
            events_by_identity.values(),
            day=selected_day,
            timezone=display_timezone,
            limit=limit,
        )

    # ------------------------------------------------------------------
    # Explicitly local CSV and text-list imports.

    def list_calendar_imports(self, *, limit: int = 1_000) -> list[CalendarImport]:
        self._ensure_open()
        return self.calendar_import_repository.list_imports(limit=limit)

    def list_imported_calendar_events(
        self,
        import_id: UUID | str | None = None,
        *,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
        limit: int = 5_000,
    ) -> list[ImportedCalendarEvent]:
        self._ensure_open()
        return self.calendar_import_repository.list_events(
            import_id,
            starts_at=starts_at,
            ends_at=ends_at,
            limit=limit,
        )

    def count_imported_calendar_events(self, import_id: UUID | str | None = None) -> int:
        self._ensure_open()
        return self.calendar_import_repository.count(import_id)

    list_local_calendar_events = list_imported_calendar_events

    def create_calendar_item(
        self, *, google_calendar_id: str | None = None, **fields: object
    ) -> ImportedCalendarEvent:
        self._ensure_open()
        event = self.local_calendar.save(google_calendar_id=google_calendar_id, **fields)
        self._audit_calendar_item("created", event.event_id)
        return event

    def update_calendar_item(self, event_id: UUID | str, **fields: object) -> ImportedCalendarEvent:
        self._ensure_open()
        event = self.local_calendar.save(event_id=event_id, **fields)
        self._audit_calendar_item("updated", event.event_id)
        return event

    def delete_calendar_item(self, event_id: UUID | str) -> bool:
        self._ensure_open()
        deleted = self.local_calendar.delete(event_id)
        if deleted:
            self._audit_calendar_item("deleted", event_id)
        return deleted

    def _audit_calendar_item(self, operation: str, event_id: UUID | str) -> None:
        self.audit_repository.add(
            AuditEvent(
                event_type=f"calendar.item_{operation}",
                source_type="local_calendar",
                source_id=str(event_id),
                outcome="succeeded",
                occurred_at=datetime.now(UTC),
                metadata={"provider_id": LOCAL_IMPORT_PROVIDER_ID},
            )
        )

    def delete_calendar_import(self, import_id: UUID | str) -> bool:
        self._ensure_open()
        deleted = self.calendar_import_repository.delete_import(import_id)
        if deleted:
            self.audit_repository.add(
                AuditEvent(
                    event_type="calendar.import_deleted",
                    source_type="local_calendar_import",
                    source_id=str(import_id),
                    outcome="succeeded",
                    occurred_at=datetime.now(UTC),
                    metadata={"provider_id": LOCAL_IMPORT_PROVIDER_ID},
                )
            )
        return deleted

    remove_calendar_import = delete_calendar_import

    def import_items(
        self,
        content_or_path: str | Path,
        *,
        target: ImportTarget | str,
        source_format: ImportFormat | str,
        import_name: str | None = None,
        default_calendar_date: date | None = None,
        default_start_time: time | str | None = None,
        default_duration_minutes: int = 60,
        default_all_day: bool = False,
    ) -> BulkImportResult:
        """Import a bounded CSV or text list into local Hub data."""

        self._ensure_open()
        normalized_target = normalize_import_target(target)
        normalized_format = _normalize_import_format(source_format)
        content, derived_name = _read_import_source(content_or_path)
        source_name = normalize_import_name(
            import_name,
            fallback=(
                derived_name
                or ("Task import" if normalized_target == "tasks" else "Calendar import")
            ),
        )
        parsed = parse_import(
            content,
            target=normalized_target,
            source_format=normalized_format,
            default_timezone=self._settings.default_timezone,
            default_calendar_date=default_calendar_date,
            default_start_time=default_start_time,
            default_duration_minutes=default_duration_minutes,
            default_all_day=default_all_day,
        )
        if normalized_target == "tasks":
            created, updated, _skipped, persistence_issues = self._import_task_items(
                parsed.task_items,
                source_name=source_name,
                source_label="CSV import" if normalized_format == "csv" else "Text import",
            )
            issues = (*parsed.issues, *persistence_issues)
            import_id = None
        else:
            created, updated, _skipped, persistence_issues, import_id = self._import_calendar_items(
                parsed.calendar_items,
                source_name=source_name,
                source_format=normalized_format,
                parser_has_issues=bool(parsed.issues),
            )
            issues = (*parsed.issues, *persistence_issues)
        return BulkImportResult(
            target=normalized_target,
            source_format=normalized_format,
            source_name=source_name,
            imported_count=created,
            updated_count=updated,
            skipped_count=len(issues),
            issues=tuple(issues),
            import_id=import_id,
        )

    import_csv_or_text = import_items

    def import_tasks_from_csv(
        self,
        content_or_path: str | Path,
        *,
        import_name: str | None = None,
    ) -> BulkImportResult:
        return self.import_items(
            content_or_path,
            target="tasks",
            source_format="csv",
            import_name=import_name,
        )

    import_task_csv = import_tasks_from_csv

    def import_tasks_from_text(
        self,
        content: str,
        *,
        import_name: str | None = None,
    ) -> BulkImportResult:
        return self.import_items(
            content,
            target="tasks",
            source_format="text",
            import_name=import_name,
        )

    import_task_list = import_tasks_from_text

    def import_calendar_from_csv(
        self,
        content_or_path: str | Path,
        *,
        import_name: str | None = None,
    ) -> BulkImportResult:
        return self.import_items(
            content_or_path,
            target="calendar",
            source_format="csv",
            import_name=import_name,
        )

    import_calendar_csv = import_calendar_from_csv

    def import_calendar_from_text(
        self,
        content: str,
        *,
        import_name: str | None = None,
        default_calendar_date: date | None = None,
        default_start_time: time | str | None = None,
        default_duration_minutes: int = 60,
        default_all_day: bool = False,
    ) -> BulkImportResult:
        return self.import_items(
            content,
            target="calendar",
            source_format="text",
            import_name=import_name,
            default_calendar_date=default_calendar_date,
            default_start_time=default_start_time,
            default_duration_minutes=default_duration_minutes,
            default_all_day=default_all_day,
        )

    import_calendar_list = import_calendar_from_text

    def _import_task_items(
        self,
        items: Iterable[TaskImportItem],
        *,
        source_name: str,
        source_label: str,
    ) -> tuple[int, int, int, tuple[ImportIssue, ...]]:
        created = 0
        updated = 0
        skipped = 0
        issues: list[ImportIssue] = []
        timestamp = datetime.now(UTC)
        for item in items:
            try:
                identity = item.stable_key
                if not identity.startswith("task:id:"):
                    identity = f"{source_name.casefold()}:{identity}"
                task_id = uuid5(
                    NAMESPACE_URL,
                    f"personal-hub:task-import:{identity}",
                )
                list_id = self._resolve_import_task_list(item.list_name)
                current = self.task_repository.get(task_id)
                if current is None:
                    task = HubTask(
                        task_id=task_id,
                        title=item.title,
                        notes=item.notes,
                        source_label=source_label,
                        state="open",
                        priority=item.priority,
                        due_at=item.due_at,
                        due_is_all_day=item.due_is_all_day,
                        timezone=item.timezone,
                        list_id=list_id,
                        tags=item.tags,
                        reminder_offsets_minutes=item.reminder_offsets_minutes,
                        created_at=timestamp,
                        updated_at=timestamp,
                    )
                    self.task_repository.add(task)
                    self._audit_task_change("task.imported", task)
                    created += 1
                    continue
                payload = current.model_dump()
                payload.update(
                    {
                        "title": item.title,
                        "notes": item.notes,
                        "source_label": source_label,
                        "priority": item.priority,
                        "due_at": item.due_at,
                        "due_is_all_day": item.due_is_all_day,
                        "timezone": item.timezone,
                        "list_id": list_id,
                        "tags": item.tags,
                        "reminder_offsets_minutes": item.reminder_offsets_minutes,
                        "updated_at": timestamp,
                    }
                )
                revised = HubTask.model_validate(payload)
                if revised != current:
                    self.task_repository.add(revised)
                    self._audit_task_change("task.imported", revised)
                    updated += 1
            except (TypeError, ValueError, RuntimeError):
                skipped += 1
                issues.append(_import_issue(item.row_number, "Task row could not be saved safely."))
        return created, updated, skipped, tuple(issues)

    def _resolve_import_task_list(self, value: str) -> UUID | None:
        if not value:
            return None
        normalized = " ".join(value.split())
        for task_list in self.task_list_repository.list(limit=1_000):
            if task_list.name.casefold() == normalized.casefold():
                return task_list.list_id
        return self.task_list_repository.create(normalized).list_id

    def _import_calendar_items(
        self,
        items: Iterable[CalendarImportItem],
        *,
        source_name: str,
        source_format: ImportFormat,
        parser_has_issues: bool,
    ) -> tuple[int, int, int, tuple[ImportIssue, ...], str | None]:
        selected_items = tuple(items)
        if not selected_items:
            return 0, 0, 0, (), None
        existing_batch = self.calendar_import_repository.get_by_name(source_name)
        if existing_batch is not None and existing_batch.source_format == "manual":
            issues = tuple(
                _import_issue(item.row_number, "Choose an import name other than My calendar.")
                for item in selected_items
            )
            return 0, 0, len(issues), issues, None
        import_id = existing_batch.import_id if existing_batch is not None else uuid4()
        existing_events = {
            event.stable_key: event
            for event in self.calendar_import_repository.list_events(import_id)
        }
        timestamp = datetime.now(UTC)
        events: list[ImportedCalendarEvent] = []
        issues: list[ImportIssue] = []
        for item in selected_items:
            try:
                event_id = uuid5(
                    NAMESPACE_URL,
                    f"personal-hub:calendar-import:{import_id}:{item.stable_key}",
                )
                events.append(
                    ImportedCalendarEvent(
                        event_id=event_id,
                        import_id=import_id,
                        stable_key=item.stable_key,
                        title=item.title,
                        starts_at=item.starts_at,
                        ends_at=item.ends_at,
                        all_day=item.all_day,
                        timezone=item.timezone,
                        location=item.location,
                        description=item.description,
                        deep_link=item.deep_link,
                        created_at=(
                            existing_events[item.stable_key].created_at
                            if item.stable_key in existing_events
                            else timestamp
                        ),
                        updated_at=timestamp,
                    )
                )
            except (TypeError, ValueError):
                issues.append(
                    _import_issue(item.row_number, "Calendar row could not be saved safely.")
                )
        if not events:
            return 0, 0, len(issues), tuple(issues), str(import_id)
        batch, _saved = self.calendar_import_repository.replace_import(
            name=source_name,
            source_format=source_format,
            events=events,
            import_id=import_id,
            remove_missing=not parser_has_issues,
            now=timestamp,
        )
        created = sum(event.stable_key not in existing_events for event in events)
        updated = sum(event.stable_key in existing_events for event in events)
        self.audit_repository.add(
            AuditEvent(
                event_type="calendar.imported",
                source_type="local_calendar_import",
                source_id=str(batch.import_id),
                outcome="succeeded",
                occurred_at=timestamp,
                metadata={
                    "created_count": created,
                    "updated_count": updated,
                    "source_format": source_format,
                },
            )
        )
        return created, updated, len(issues), tuple(issues), str(batch.import_id)

    def list_ical_feeds(
        self,
        *,
        enabled: bool | None = None,
    ) -> tuple[IcalCalendarFeed, ...]:
        self._ensure_open()
        return self.ical_feed_manager.list(enabled=enabled)

    list_ical_calendar_feeds = list_ical_feeds

    def create_ical_feed(
        self,
        *,
        title: str,
        feed_url: str,
        feed_id: UUID | None = None,
        enabled: bool = True,
        refresh_minutes: int | None = None,
        allow_http: bool = False,
    ) -> IcalCalendarFeed:
        self._ensure_open()
        return self.ical_feed_manager.create(
            title=title,
            feed_url=feed_url,
            feed_id=feed_id,
            enabled=enabled,
            refresh_minutes=(
                self._settings.feed_refresh_minutes if refresh_minutes is None else refresh_minutes
            ),
            allow_http=allow_http,
        )

    import_ical_feed = create_ical_feed
    create_ical_calendar_feed = create_ical_feed

    def update_ical_feed(
        self,
        feed_id: UUID | str,
        **changes: object,
    ) -> IcalCalendarFeed | None:
        self._ensure_open()
        return self.ical_feed_manager.update(feed_id, **changes)

    update_ical_calendar_feed = update_ical_feed

    def delete_ical_feed(self, feed_id: UUID | str) -> bool:
        self._ensure_open()
        return self.ical_feed_manager.delete(feed_id)

    delete_ical_calendar_feed = delete_ical_feed

    def set_ical_feed_enabled(
        self,
        feed_id: UUID | str,
        enabled: bool,
    ) -> IcalCalendarFeed | None:
        self._ensure_open()
        return self.ical_feed_manager.set_enabled(feed_id, enabled)

    set_ical_calendar_feed_enabled = set_ical_feed_enabled

    # ------------------------------------------------------------------
    # Secure RSS/Atom subscriptions, durable News state, and digest grouping.

    def _restore_feed_service(self, *, reset: bool = False) -> None:
        if reset:
            for subscription_id in tuple(self.feed_service.source_ids):
                self.feed_service.unregister(subscription_id)
        for subscription in self.feed_subscription_repository.list(limit=10_000):
            self.feed_service.upsert(subscription)
            sync_state = self.feed_subscription_repository.sync_state(subscription.subscription_id)
            if sync_state is None:
                continue
            entries = tuple(
                self.feed_entry_repository.list(
                    subscription_id=subscription.subscription_id,
                    limit=1_000,
                )
            )
            snapshot: FeedSnapshot | None = None
            if sync_state.last_success_at is not None or entries:
                collected_at = sync_state.last_success_at or max(
                    entry.first_seen_at for entry in entries
                )
                snapshot = FeedSnapshot(
                    subscription_id=subscription.subscription_id,
                    feed_url=subscription.feed_url,
                    title=subscription.title,
                    site_url=subscription.site_url,
                    entries=entries,
                    collected_at=collected_at,
                    etag=sync_state.etag,
                    last_modified=sync_state.last_modified,
                )
            self.feed_service.restore_state(sync_state, snapshot)

    def list_feed_subscriptions(
        self,
        *,
        enabled: bool | None = None,
        limit: int = 1_000,
    ) -> tuple[FeedSubscription, ...]:
        self._ensure_open()
        return tuple(self.feed_subscription_repository.list(enabled=enabled, limit=limit))

    def create_feed_subscription(
        self,
        *,
        title: str,
        feed_url: str,
        subscription_id: UUID | None = None,
        site_url: str | None = None,
        enabled: bool = True,
        refresh_minutes: int | None = None,
        include_terms: Iterable[str] = (),
        exclude_terms: Iterable[str] = (),
        digest_only: bool = False,
        allow_http: bool = False,
    ) -> FeedSubscription:
        self._ensure_open()
        normalized_url = feed_url.strip()
        reviewed_origin = (
            origin_for_url(normalized_url)
            if urlsplit(normalized_url).scheme.casefold() == "http" and allow_http
            else None
        )
        subscription = self.feed_subscription_repository.create(
            " ".join(title.split()),
            normalized_url,
            subscription_id=subscription_id,
            site_url=site_url,
            enabled=enabled,
            refresh_minutes=(
                self._settings.feed_refresh_minutes if refresh_minutes is None else refresh_minutes
            ),
            include_terms=tuple(include_terms),
            exclude_terms=tuple(exclude_terms),
            digest_only=digest_only,
            allow_http=allow_http,
            reviewed_origin=reviewed_origin,
        )
        self.feed_service.upsert(subscription)
        return subscription

    def update_feed_subscription(
        self,
        subscription_id: UUID | str,
        **changes: object,
    ) -> FeedSubscription | None:
        self._ensure_open()
        current = self.feed_subscription_repository.get(subscription_id)
        if current is None:
            return None
        values = current.model_dump(mode="python")
        values.update(changes)
        values["subscription_id"] = current.subscription_id
        if "include_terms" in values:
            values["include_terms"] = tuple(cast(Iterable[str], values["include_terms"]))
        if "exclude_terms" in values:
            values["exclude_terms"] = tuple(cast(Iterable[str], values["exclude_terms"]))
        feed_url = str(values["feed_url"]).strip()
        allow_http = bool(values.get("allow_http", False))
        values["reviewed_origin"] = (
            origin_for_url(feed_url)
            if urlsplit(feed_url).scheme.casefold() == "http" and allow_http
            else None
        )
        updated = FeedSubscription.model_validate(values)
        origin_changed = (
            str(current.feed_url) != str(updated.feed_url)
            or current.allow_http != updated.allow_http
        )
        if origin_changed:
            with suppress(KeyError):
                self.feed_service.unregister(current.subscription_id)
            self.feed_subscription_repository.delete(current.subscription_id)
            self.feed_subscription_repository.add(updated)
        else:
            self.feed_subscription_repository.add(updated)
        self.feed_service.upsert(updated)
        return updated

    def delete_feed_subscription(self, subscription_id: UUID | str) -> bool:
        self._ensure_open()
        deleted = self.feed_subscription_repository.delete(subscription_id)
        if deleted:
            with suppress(KeyError):
                self.feed_service.unregister(subscription_id)
        return deleted

    def set_feed_subscription_enabled(
        self,
        subscription_id: UUID | str,
        enabled: bool,
    ) -> FeedSubscription | None:
        self._ensure_open()
        updated = self.feed_subscription_repository.set_enabled(subscription_id, enabled)
        if updated is not None:
            self.feed_service.upsert(updated)
        return updated

    def list_feed_entries(
        self,
        *,
        subscription_id: UUID | str | None = None,
        state: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[FeedEntryRecord, ...]:
        self._ensure_open()
        if not self._consumer_relay_enabled("feeds"):
            return ()
        if state not in {None, "read", "unread"}:
            raise ValueError("feed read state must be read or unread")
        records = self.feed_entry_repository.list_records(
            subscription_id=subscription_id,
            state=cast(Any, state),
            limit=limit,
            offset=offset,
        )
        subscriptions = {
            item.subscription_id: item
            for item in self.feed_subscription_repository.list(limit=10_000)
        }
        return tuple(
            record
            for record in records
            if (subscription := subscriptions.get(record.entry.subscription_id)) is not None
            and matches_filters(record.entry, subscription)
        )

    def set_feed_entry_read(
        self,
        entry_id: str,
        read: bool,
        *,
        at: datetime | None = None,
    ) -> FeedEntryRecord | None:
        self._ensure_open()
        try:
            if read:
                self.feed_entry_repository.mark_read(entry_id, at=at)
            else:
                self.feed_entry_repository.mark_unread(entry_id, at=at)
        except KeyError:
            return None
        return self.feed_entry_repository.get_record(entry_id)

    def feed_results(self) -> tuple[FeedResult, ...]:
        if not self._consumer_relay_enabled("feeds"):
            return ()
        return self.feed_service.results()

    async def refresh_feeds(
        self,
        subscription_ids: Iterable[UUID | str] | None = None,
        *,
        force: bool = False,
        now: datetime | None = None,
    ) -> dict[UUID, FeedResult]:
        self._ensure_open()
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            results = await self.feed_service.refresh_all(
                subscription_ids,
                force=force,
                now=now,
            )
            for subscription_id, result in results.items():
                sync_state = self.feed_service.sync_state(subscription_id)
                if sync_state is not None:
                    self.feed_subscription_repository.save_sync_state(sync_state)
                if result.snapshot is not None and result.state in {"ready", "empty"}:
                    self.feed_entry_repository.upsert_many(
                        result.snapshot.entries,
                        seen_at=result.checked_at,
                    )
                self._diagnostics.record_source(_feed_source_result(result))
            return results
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    def news_today_items(
        self,
        *,
        selected_subscription_ids: Iterable[UUID | str] | None = None,
        include_read: bool = False,
        limit: int = 100,
    ) -> tuple[TodayItem, ...]:
        if not self._consumer_relay_enabled("feeds"):
            return ()
        selected = (
            None
            if selected_subscription_ids is None
            else {UUID(str(value)) for value in selected_subscription_ids}
        )
        subscriptions = {
            subscription.subscription_id: subscription
            for subscription in self.feed_subscription_repository.list(enabled=True, limit=10_000)
            if selected is None or subscription.subscription_id in selected
        }
        records = self.feed_entry_repository.list_records(
            state=None if include_read else "unread",
            limit=min(max(limit * 4, limit), 10_000),
        )
        filtered = tuple(
            record
            for record in records
            if (subscription := subscriptions.get(record.entry.subscription_id)) is not None
            and matches_filters(record.entry, subscription)
        )
        return project_feed_today(
            filtered,
            subscriptions,
            include_read=include_read,
            limit=limit,
        )

    def reconcile_news_digest(
        self,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> InboxItem | None:
        requested = now or datetime.now(UTC)
        if requested.tzinfo is None or requested.utcoffset() is None:
            raise ValueError("news digest timestamps must be timezone-aware")
        timestamp = requested.astimezone(UTC)
        local_date = timestamp.astimezone(ZoneInfo(self._settings.default_timezone)).date()
        items = self.news_today_items(limit=limit)
        if not items:
            return None
        deduplication_key = (
            f"news-digest:{self._settings.default_timezone}:{local_date.isoformat()}"
        )
        if not self.notification_repository.claim_key(
            deduplication_key,
            "digest",
            now=timestamp,
            safe_message="Daily news digest was claimed.",
        ):
            return None
        source_count = len({item.source.connection_id for item in items})
        inbox_item = InboxItem(
            item_id=f"news.digest.{local_date.strftime('%Y%m%d')}",
            kind="digest",
            title="News digest",
            safe_summary=(f"{len(items)} unread feed item(s) from {source_count} source(s)."),
            reason="Scheduled news digest",
            source=SourceRef(provider_id="rss", display_name="News feeds"),
            created_at=timestamp,
            severity="info",
            navigation_target="hub://watchlists/news",
            deduplication_key=deduplication_key,
            metadata={"item_count": len(items), "source_count": source_count},
        )
        return self.inbox_repository.add(inbox_item)

    # ------------------------------------------------------------------
    # Typed webpage watches and transactional alerts.

    def list_watches(
        self,
        *,
        enabled: bool | None = None,
        limit: int = 1_000,
    ) -> tuple[WatchDefinition, ...]:
        self._ensure_open()
        return tuple(self.watch_repository.list(enabled=enabled, limit=limit))

    def create_watch(
        self,
        *,
        name: str,
        kind: str,
        source_url: str,
        condition: WatchCondition | Mapping[str, object],
        watch_id: UUID | None = None,
        refresh_minutes: int | None = None,
        enabled: bool = True,
        notification_policy: str = "immediate",
        cooldown_minutes: int = 60,
        allow_http: bool = False,
        approved_redirect_origins: Iterable[str] = (),
        now: datetime | None = None,
    ) -> WatchDefinition:
        self._ensure_open()
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("watch timestamps must be timezone-aware")
        normalized_url = source_url.strip()
        watch = WatchDefinition(
            watch_id=watch_id or UUID(bytes=os.urandom(16), version=4),
            name=" ".join(name.split()),
            kind=kind,
            source_url=normalized_url,
            condition=(
                condition
                if isinstance(condition, WatchCondition)
                else WatchCondition.model_validate(condition)
            ),
            refresh_minutes=(
                self._settings.watch_refresh_minutes if refresh_minutes is None else refresh_minutes
            ),
            enabled=enabled,
            notification_policy=notification_policy,
            cooldown_minutes=cooldown_minutes,
            allow_http=allow_http,
            reviewed_origin=origin_for_url(normalized_url),
            approved_redirect_origins=tuple(approved_redirect_origins),
            created_at=timestamp,
            updated_at=timestamp,
        )
        return self.watch_repository.add(watch)

    def update_watch(
        self,
        watch_id: UUID | str,
        *,
        now: datetime | None = None,
        **changes: object,
    ) -> WatchDefinition | None:
        self._ensure_open()
        current = self.watch_repository.get(watch_id)
        if current is None:
            return None
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("watch timestamps must be timezone-aware")
        values = current.model_dump(mode="python")
        values.update(changes)
        values["watch_id"] = current.watch_id
        values["created_at"] = current.created_at
        values["updated_at"] = timestamp
        values["source_url"] = str(values["source_url"]).strip()
        values["reviewed_origin"] = origin_for_url(str(values["source_url"]))
        if "approved_redirect_origins" in values:
            values["approved_redirect_origins"] = tuple(
                cast(Iterable[str], values["approved_redirect_origins"])
            )
        updated = WatchDefinition.model_validate(values)
        reset_fields = {"kind", "source_url", "condition"}
        reset = any(
            current.model_dump(mode="json")[key] != updated.model_dump(mode="json")[key]
            for key in reset_fields
        )
        self.watch_repository.add(updated)
        if reset:
            self.watch_repository.reset_baseline(updated.watch_id)
        return updated

    def delete_watch(self, watch_id: UUID | str) -> bool:
        self._ensure_open()
        return self.watch_repository.delete(watch_id)

    def set_watch_enabled(
        self,
        watch_id: UUID | str,
        enabled: bool,
        *,
        now: datetime | None = None,
    ) -> WatchDefinition | None:
        if type(enabled) is not bool:
            raise TypeError("watch enabled state must be a bool")
        return self.update_watch(watch_id, enabled=enabled, now=now)

    def watch_observations(
        self,
        watch_id: UUID | str,
        *,
        limit: int = 100,
    ) -> tuple[WatchObservation, ...]:
        self._ensure_open()
        if not self._consumer_relay_enabled("watches"):
            return ()
        return tuple(self.watch_repository.list_observations(watch_id, limit=limit))

    def watch_alerts(
        self,
        *,
        watch_id: UUID | str | None = None,
        limit: int = 100,
    ) -> tuple[AlertEvent, ...]:
        self._ensure_open()
        if not self._consumer_relay_enabled("watches"):
            return ()
        return tuple(self.watch_repository.list_alerts(watch_id=watch_id, limit=limit))

    async def test_watch_now(
        self,
        watch: WatchDefinition | UUID | str,
        *,
        now: datetime | None = None,
    ) -> WatchObservation:
        self._ensure_open()
        selected = watch if isinstance(watch, WatchDefinition) else self.watch_repository.get(watch)
        if selected is None:
            raise KeyError("watch does not exist")
        return await self.watch_service.test_now(selected, now=now)

    async def test_watch_draft(
        self,
        *,
        name: str,
        kind: str,
        source_url: str,
        condition: WatchCondition | Mapping[str, object],
        refresh_minutes: int,
        enabled: bool = True,
        notification_policy: str = "immediate",
        cooldown_minutes: int = 60,
        allow_http: bool = False,
        approved_redirect_origins: Iterable[str] = (),
        now: datetime | None = None,
    ) -> WatchObservation:
        """Validate and test an unsaved authoring draft without durable side effects."""

        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("watch timestamps must be timezone-aware")
        normalized_url = source_url.strip()
        draft = WatchDefinition(
            name=" ".join(name.split()),
            kind=kind,
            source_url=normalized_url,
            condition=(
                condition
                if isinstance(condition, WatchCondition)
                else WatchCondition.model_validate(condition)
            ),
            refresh_minutes=refresh_minutes,
            enabled=enabled,
            notification_policy=notification_policy,
            cooldown_minutes=cooldown_minutes,
            allow_http=allow_http,
            reviewed_origin=origin_for_url(normalized_url),
            approved_redirect_origins=tuple(approved_redirect_origins),
            created_at=timestamp,
            updated_at=timestamp,
        )
        return await self.watch_service.test_now(draft, now=timestamp)

    async def refresh_watches(
        self,
        watch_ids: Iterable[UUID | str] | None = None,
        *,
        force: bool = False,
        now: datetime | None = None,
    ) -> dict[UUID, WatchResult]:
        self._ensure_open()
        timestamp = now or datetime.now(UTC)
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            if watch_ids is None and not force:
                results = await self.watch_service.refresh_due(now=timestamp)
            else:
                selected = (
                    tuple(watch.watch_id for watch in self.list_watches(enabled=True, limit=10_000))
                    if watch_ids is None
                    else tuple(UUID(str(value)) for value in watch_ids)
                )
                values = await asyncio.gather(
                    *(
                        self.watch_service.refresh(
                            identifier,
                            force=force,
                            now=timestamp,
                        )
                        for identifier in selected
                    )
                )
                results = dict(zip(selected, values, strict=True))
            for result in results.values():
                definition = self.watch_repository.get(result.watch_id)
                if (
                    result.alert is not None
                    and definition is not None
                    and self._settings.notifications_enabled
                    and definition.notification_policy == "immediate"
                ):
                    self.notification_repository.claim_key(
                        result.alert.deduplication_key,
                        "windows",
                        now=result.checked_at,
                        safe_message="A watch alert is ready.",
                    )
                self.audit_repository.add(
                    AuditEvent(
                        event_type="watch.refresh",
                        source_type="web_watch",
                        source_id=str(result.watch_id),
                        outcome=("succeeded" if result.state == "ready" else "failed"),
                        occurred_at=result.checked_at,
                        metadata={
                            "state": result.state,
                            "alerted": result.alert is not None,
                        },
                    )
                )
            return results
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    def watch_today_items(
        self,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> tuple[TodayItem, ...]:
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("watch Today timestamp must be timezone-aware")
        if not self._consumer_relay_enabled("watches"):
            return ()
        local_date = timestamp.astimezone(ZoneInfo(self._settings.default_timezone)).date()
        watches = {watch.watch_id: watch for watch in self.list_watches(limit=10_000)}
        items: list[TodayItem] = []
        for alert in self.watch_alerts(limit=min(limit * 4, 1_000)):
            if (
                alert.observed_at.astimezone(ZoneInfo(self._settings.default_timezone)).date()
                != local_date
            ):
                continue
            watch = watches.get(alert.watch_id)
            if watch is None:
                continue
            items.append(
                TodayItem(
                    item_id=f"watch.alert.{alert.alert_id}",
                    kind="alert",
                    title=alert.title,
                    summary=alert.safe_summary,
                    starts_at=alert.observed_at,
                    severity="attention",
                    source=SourceRef(
                        provider_id="web-watch",
                        connection_id=str(alert.watch_id),
                        display_name=watch.name,
                    ),
                    navigation_target=f"hub://watchlists/{alert.watch_id}",
                    sensitive=True,
                )
            )
            if len(items) >= limit:
                break
        return tuple(items)

    # ------------------------------------------------------------------
    # Read-only attention-message summaries and explicit memory-only bodies.

    def register_message_adapter(self, source: MessageSource) -> None:
        self._ensure_open()
        config = self.message_repository.get_source(source.source_id)
        if config is not None and source.provider_id != config.provider:
            raise ValueError("message adapter provider does not match its source configuration")
        self.message_service.register(source)

    def create_message_source(
        self,
        *,
        source_id: str,
        provider: str,
        account_id: str,
        query: MessageQuery | Mapping[str, object],
        refresh_minutes: int | None = None,
        retention_days: int | None = None,
        enabled: bool = True,
        now: datetime | None = None,
    ) -> MessageSourceConfig:
        self._ensure_open()
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("message source timestamps must be timezone-aware")
        config = MessageSourceConfig(
            source_id=source_id,
            provider=provider,
            account_id=account_id,
            query=(
                query if isinstance(query, MessageQuery) else MessageQuery.model_validate(query)
            ),
            refresh_minutes=(
                self._settings.message_refresh_minutes
                if refresh_minutes is None
                else refresh_minutes
            ),
            retention_days=(
                self._settings.message_summary_retention_days
                if retention_days is None
                else retention_days
            ),
            enabled=enabled,
            created_at=timestamp,
            updated_at=timestamp,
        )
        return self.message_repository.add_source(config)

    def update_message_source(
        self,
        source_id: str,
        *,
        now: datetime | None = None,
        **changes: object,
    ) -> MessageSourceConfig | None:
        current = self.message_repository.get_source(source_id)
        if current is None:
            return None
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("message source timestamps must be timezone-aware")
        values = current.model_dump(mode="python")
        values.update(changes)
        values["source_id"] = current.source_id
        values["created_at"] = current.created_at
        values["updated_at"] = timestamp
        config = MessageSourceConfig.model_validate(values)
        if config.provider != current.provider or config.account_id != current.account_id:
            self.message_service.unregister(source_id)
        return self.message_repository.add_source(config)

    def delete_message_source(self, source_id: str) -> bool:
        self._ensure_open()
        self.message_service.unregister(source_id)
        return self.message_repository.delete_source(source_id)

    def list_message_sources(
        self,
        *,
        enabled: bool | None = None,
        limit: int = 1_000,
    ) -> tuple[MessageSourceConfig, ...]:
        self._ensure_open()
        if not self._consumer_relay_enabled("messages"):
            return ()
        return tuple(self.message_repository.list_sources(enabled=enabled, limit=limit))

    def list_message_summaries(
        self,
        *,
        source_id: str | None = None,
        unread: bool | None = None,
        category: MessageCategory | None = None,
        include_spam: bool = True,
        limit: int = 200,
    ) -> tuple[MessageSummary, ...]:
        self._ensure_open()
        if not self._consumer_relay_enabled("messages"):
            return ()
        return self.message_service.summaries(
            source_id=source_id,
            unread=unread,
            category=category,
            include_spam=include_spam,
            limit=limit,
        )

    async def refresh_messages(
        self,
        source_ids: Iterable[str] | None = None,
        *,
        force: bool = False,
        now: datetime | None = None,
    ) -> dict[str, MessageResult]:
        self._ensure_open()
        timestamp = now or datetime.now(UTC)
        selected = None if source_ids is None else tuple(source_ids)
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            results = await self.message_service.refresh_all(
                selected,
                force=force,
                now=timestamp,
            )
            for result in results.values():
                event = AuditEvent(
                    event_type="message.refresh",
                    source_type=result.provider,
                    source_id=result.source_id,
                    outcome=(
                        "skipped"
                        if result.state == "paused"
                        else "succeeded"
                        if result.state in {"ready", "empty"}
                        else "failed"
                    ),
                    occurred_at=result.checked_at,
                    metadata={
                        "state": result.state,
                        "item_count": (
                            0 if result.snapshot is None else len(result.snapshot.summaries)
                        ),
                    },
                )
                if result.state == "paused" and not force:
                    self.audit_repository.append_coalesced(event)
                else:
                    self.audit_repository.add(event)
            return results
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    async def open_message_body(self, source_id: str, message_id: str) -> MessageBody:
        self._ensure_open()
        return await self.message_service.get_body(source_id, message_id)

    def clear_message_bodies(self, *, source_id: str | None = None) -> None:
        self.message_service.clear_bodies(source_id=source_id)

    def clear_message_summaries(self, source_id: str | None = None) -> int:
        self._ensure_open()
        return self.message_service.clear_summaries(source_id)

    def message_today_items(
        self,
        *,
        unread_only: bool = True,
        category: MessageCategory | None = "primary",
        limit: int = 100,
    ) -> tuple[TodayItem, ...]:
        summaries = self.list_message_summaries(
            unread=True if unread_only else None,
            category=category,
            include_spam=False,
            limit=limit,
        )
        return tuple(
            TodayItem(
                item_id=f"message.{summary.source_id}.{sha256(summary.message_id.encode()).hexdigest()[:24]}",
                kind="message",
                title=summary.title,
                summary=f"{summary.sender} — {summary.preview or 'No preview'}",
                starts_at=summary.received_at,
                severity=("attention" if summary.importance == "important" else "info"),
                source=SourceRef(
                    provider_id=summary.provider,
                    connection_id=summary.source_id,
                    resource_id=summary.message_id,
                    display_name=summary.account_id,
                ),
                navigation_target=f"hub://messages/{summary.source_id}/{sha256(summary.message_id.encode()).hexdigest()}",
                sensitive=True,
            )
            for summary in summaries
        )

    def remove_legacy_message_digests(self, *, limit: int = 1_000) -> int:
        """Remove durable message digest rows created by older Hub builds."""

        removed = 0
        for item in self.inbox_repository.list(limit=limit):
            if item.kind != "digest":
                continue
            if not (
                item.item_id.startswith("messages.digest.")
                or (item.deduplication_key or "").startswith("message-digest:")
            ):
                continue
            removed += int(self.inbox_repository.delete(item.item_id))
        return removed

    def reconcile_message_attention_notice(
        self,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> MessageAttentionNotice | None:
        """Build one ephemeral startup notice for the current unread messages.

        Message summaries stay in the bounded Messages surface.  The notice is
        intentionally kept in memory for this controller session so opening or
        refreshing the app does not add another durable Inbox row.
        """

        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("message attention notice timestamp must be timezone-aware")
        self.remove_legacy_message_digests()
        summaries = self.list_message_summaries(
            unread=True,
            include_spam=False,
            limit=limit,
        )
        if not summaries:
            return None
        local_date = timestamp.astimezone(ZoneInfo(self._settings.default_timezone)).date()
        summary_fingerprint = sha256(
            "\0".join(sorted(f"{item.source_id}:{item.message_id}" for item in summaries)).encode(
                "utf-8"
            )
        ).hexdigest()[:24]
        key = (
            f"message-attention:{self._settings.default_timezone}:"
            f"{local_date.isoformat()}:{summary_fingerprint}"
        )
        with self._message_attention_notice_lock:
            if key in self._message_attention_notice_keys:
                return None
            self._message_attention_notice_keys.append(key)
            if len(self._message_attention_notice_keys) > 32:
                del self._message_attention_notice_keys[:-32]
        sources = len({item.source_id for item in summaries})
        return MessageAttentionNotice(
            notice_id=f"messages.attention.{local_date.strftime('%Y%m%d')}.{summary_fingerprint}",
            safe_summary=f"{len(summaries)} unread message(s) from {sources} selected source(s).",
            unread_count=len(summaries),
            source_count=sources,
            created_at=timestamp,
            navigation_target="hub://inbox/messages",
            deduplication_key=key,
        )

    def reconcile_message_digest(
        self,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> MessageAttentionNotice | None:
        """Compatibility alias for callers of the former durable digest API."""

        return self.reconcile_message_attention_notice(now=now, limit=limit)

    # ------------------------------------------------------------------
    # Source operations.

    async def connect_source(
        self,
        source_id: str,
        *,
        timeout_seconds: float | None = None,
    ) -> SourceResult:
        self._ensure_open()
        self.set_source_enabled(source_id, True)
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            result = await self.source_service.connect(
                source_id,
                timeout_seconds=timeout_seconds,
            )
            self._record_source_result(result)
            return result
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    async def disconnect_source(
        self,
        source_id: str,
        *,
        timeout_seconds: float | None = None,
    ) -> SourceResult:
        self._ensure_open()
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            result = await self.source_service.disconnect(
                source_id,
                timeout_seconds=timeout_seconds,
            )
            if result.state is SourceState.DISCONNECTED:
                self.source_repository.delete(source_id)
            else:
                self._record_source_result(result)
            return result
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    async def status_source(
        self,
        source_id: str,
        *,
        timeout_seconds: float | None = None,
    ) -> SourceResult:
        self._ensure_open()
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            result = await self.source_service.status(
                source_id,
                timeout_seconds=timeout_seconds,
            )
            self._record_source_result(result)
            return result
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    async def refresh_source(
        self,
        source_id: str,
        *,
        timeout_seconds: float | None = None,
    ) -> SourceResult:
        self._ensure_open()
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            result = await self.source_service.refresh(
                source_id,
                timeout_seconds=timeout_seconds,
            )
            self._record_source_result(result)
            return result
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    async def refresh_sources(
        self,
        source_ids: Iterable[str] | None = None,
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, SourceResult]:
        """Refresh selected sources independently through the bounded source service."""

        self._ensure_open()
        task = asyncio.current_task()
        if task is not None:
            self._refresh_tasks.add(task)
        try:
            selected = (
                tuple(item.source_id for item in self.list_sources(enabled_only=True))
                if source_ids is None
                else source_ids
            )
            results = await self.source_service.refresh_all(
                source_ids=selected,
                timeout_seconds=timeout_seconds,
            )
            for result in results.values():
                self._record_source_result(result)
            return results
        finally:
            if task is not None:
                self._refresh_tasks.discard(task)

    refresh_all = refresh_sources
    refresh = refresh_source

    # ------------------------------------------------------------------
    # Optional encrypted cross-device synchronization.

    def sync_status(self, *, inspect_folder: bool = True) -> SyncStatus:
        """Return safe local sync configuration and last-run metadata."""

        self._ensure_open()
        return self.sync_service.status(inspect_folder=inspect_folder)

    get_sync_status = sync_status

    def provider_relay_role(self) -> SyncRole:
        self._ensure_open()
        return self.sync_service.provider_relay_role()

    def set_provider_relay_role(self, role: SyncRole) -> SyncStatus:
        """Select this device as local-only, provider collector, or snapshot consumer."""

        self._ensure_open()
        if not self._sync_guard.acquire(blocking=False):
            raise SyncError("A sync is already running. Wait for it to finish.")
        try:
            previous = self.sync_service.provider_relay_role()
            self.sync_service.set_provider_relay_role(role)
            if previous != role:
                self.provider_relay_repository.clear()
                self._clear_provider_relay_calendar_sources()
            return self.sync_service.status(inspect_folder=False)
        finally:
            self._sync_guard.release()

    def set_provider_relay_categories(self, categories: Iterable[str]) -> SyncStatus:
        self._ensure_open()
        status = self.sync_service.set_provider_relay_categories(categories)
        if self.sync_service.provider_relay_role() == "consumer":
            self._restore_provider_relay_cache()
        return status

    def _consumer_relay_enabled(self, category: str) -> bool:
        return self.sync_service.provider_relay_role() != "consumer" or (
            category in self.sync_service.provider_relay_categories()
        )

    def provider_relay_category_enabled(self, category: str) -> bool:
        self._ensure_open()
        return self._consumer_relay_enabled(category)

    def configure_sync(self, endpoint: Path | str, *, enabled: bool = True) -> SyncStatus:
        """Configure a user-selected shared folder without storing a passphrase."""

        self._ensure_open()
        from personal_hub.sync.service import FileSyncEngine

        if self.settings_repository.get(
            "sync.v2.enabled", False
        ) is True and self.sync_service.endpoint() != FileSyncEngine._normalize_endpoint(endpoint):
            raise SyncError(
                "The incremental profile needs an explicit migration before changing its folder."
            )
        status = self.sync_service.configure(endpoint, enabled=enabled)
        self.audit_repository.add(
            AuditEvent(
                event_type="sync.configured",
                source_type="encrypted_shared_folder",
                source_id=None,
                outcome="succeeded",
                occurred_at=datetime.now(UTC),
                metadata={"enabled": enabled},
            )
        )
        return status

    def set_sync_passphrase_required(self, required: bool) -> SyncStatus:
        """Save the device-local, explicit choice of shared-file protection."""
        self._ensure_open()
        if (
            self.settings_repository.get("sync.v2.enabled", False) is True
            and required != self.sync_service.passphrase_required()
        ):
            raise SyncError(
                "The incremental profile needs an explicit migration before changing protection."
            )
        return self.sync_service.set_passphrase_required(required)

    def upgrade_incremental_sync(self, passphrase: str = "", *, allowed=lambda: True) -> SyncResult:
        """Reconcile legacy state once, back up, then isolate the new wire format."""
        from personal_hub.sync.v2.runtime import activate, allowed_now

        if not self._sync_guard.acquire(blocking=False):
            raise SyncError("Wait for the active sync to finish.")
        try:
            if not allowed_now(self, allowed):
                raise SyncError("Resume network refresh and unlock Hub before upgrading sync.")
            if self.settings_repository.get("sync.v2.enabled", False) is not True:
                from personal_hub.sync.v2.legacy import (
                    existing_incremental_profile,
                    needs_paged_migration,
                    reconcile,
                )

                protection = passphrase if self.sync_service.passphrase_required() else None
                existing_incremental_profile(self, protection, allowed=allowed)
                if needs_paged_migration(self):
                    reconcile(self, protection, allowed=allowed)
                else:
                    self._sync_now(passphrase, allowed=allowed)
                    self.settings_repository.delete("sync.v2.legacy_staged")
                activate(
                    self,
                    passphrase if self.sync_service.passphrase_required() else None,
                    allowed=allowed,
                )
            return self._sync_now(passphrase, allowed=allowed)
        finally:
            self._sync_guard.release()

    def save_sync_recovery_checkpoint(
        self, passphrase: str = "", *, allowed=lambda: True, fresh=False
    ) -> str:
        if not self._sync_guard.acquire(blocking=False):
            raise SyncError("Wait for the active sync to finish.")
        try:
            if self.settings_repository.get("sync.v2.enabled", False) is not True:
                raise SyncError("Upgrade to incremental sync first.")
            from personal_hub.sync.v2.recovery_runtime import run

            return run(
                self,
                passphrase if self.sync_service.passphrase_required() else None,
                allowed=allowed,
                fresh=fresh,
            )
        finally:
            self._sync_guard.release()

    def retire_sync_writer(self, device_id, incarnation_id, passphrase="", *, allowed=lambda: True):
        """Explicit profile-wide retirement, separate from local import preferences."""
        if not self._sync_guard.acquire(blocking=False):
            raise SyncError("Wait for the active sync to finish.")
        try:
            from personal_hub.sync.v2.envelope import ObjectCodec
            from personal_hub.sync.v2.membership import prepare_retirement
            from personal_hub.sync.v2.runtime import allowed_now, writer_identity

            if self.settings_repository.get("sync.v2.enabled", False) is not True:
                raise SyncError("Upgrade to incremental sync first.")
            identity = writer_identity(self)
            codec = ObjectCodec(passphrase if self.sync_service.passphrase_required() else None)
            prepare_retirement(
                self,
                identity,
                codec,
                device_id,
                incarnation_id,
                allowed=lambda: allowed_now(self, allowed),
            )
            self._sync_now(passphrase, allowed=allowed)
            return "Retirement is saved. Its checkpoint-backed fence will apply as folder delivery reaches each device. Existing history and private queues remain intact."
        finally:
            self._sync_guard.release()

    def disable_sync(self) -> SyncStatus:
        """Disable future sync runs while leaving the shared shard untouched."""

        self._ensure_open()
        status = self.sync_service.disable()
        self.audit_repository.add(
            AuditEvent(
                event_type="sync.disabled",
                source_type="encrypted_shared_folder",
                source_id=None,
                outcome="succeeded",
                occurred_at=datetime.now(UTC),
                metadata={},
            )
        )
        return status

    def sync_now(
        self,
        passphrase: str = "",
        *,
        now: datetime | None = None,
        allowed=lambda: True,
        automatic: bool = False,
    ) -> SyncResult:
        if not self._sync_guard.acquire(blocking=False):
            raise SyncError("A sync is already running. Wait for it to finish.")
        try:
            if not allowed():
                raise SyncError("Synchronization is paused.")
            return self._sync_now(passphrase, now=now, allowed=allowed, automatic=automatic)
        finally:
            self._sync_guard.release()

    def _sync_now(
        self,
        passphrase: str = "",
        *,
        now: datetime | None = None,
        allowed=lambda: True,
        automatic: bool = False,
    ) -> SyncResult:
        """Sync Hub-owned state and the selected provider snapshots.

        The callback applies only after the selected-mode shards have been read and
        validated. Provider relay data is read or written only for the selected
        collector/consumer role, through a separate shard with the same protection.
        """

        self._ensure_open()
        timestamp = _utc_sync_time(now)
        sync_passphrase = passphrase if self.sync_service.passphrase_required() else None
        try:
            if self.sync_service.passphrase_required() and not isinstance(passphrase, str):
                raise SyncBundleError("Sync passphrase is required.")
            if self.settings_repository.get("sync.v2.enabled", False) is True:
                from personal_hub.sync.v2.runtime import run

                result = run(
                    self, sync_passphrase, now=timestamp, allowed=allowed, automatic=automatic
                )
            else:
                with self.metrics_repository.lock, self.database.operation_lock:
                    local = self._build_sync_snapshot(now=timestamp)
                result = self.sync_service.synchronize(
                    local,
                    sync_passphrase,
                    apply=lambda merged: self._apply_sync_rebased(
                        merged, original=local, allowed=allowed
                    ),
                    now=timestamp,
                    allowed=allowed,
                )
        except SyncError:
            raise
        except SyncBundleError as error:
            self.sync_service.record_error(str(error))
            raise SyncError(str(error)) from error
        except (TypeError, ValueError, KeyError, RuntimeError) as error:
            message = "Synchronized data failed Hub validation safely."
            if isinstance(error, ValidationError) and any(
                item["type"] == "sync_snapshot_size_limit" for item in error.errors()
            ):
                message = "Shared history exceeds the 64 MiB sync limit. No history was discarded."
            self.sync_service.record_error(message)
            raise SyncError(message) from error
        relay_item_count = 0
        if not allowed():
            raise SyncError("Synchronization is paused.")
        previous_role = self.sync_service.provider_relay_role()
        try:
            try:
                role = self.sync_service.reconcile_provider_relay(
                    result.profile_id, sync_passphrase, allowed=allowed
                )
            finally:
                if self.sync_service.provider_relay_role() != previous_role:
                    self.provider_relay_repository.clear()
                    self._clear_provider_relay_calendar_sources()
            if role in {"collector", "consumer"}:
                if role == "collector":
                    relay = self._build_provider_relay_snapshot(
                        profile_id=result.profile_id,
                        now=result.completed_at,
                    )
                    relay = self.sync_service.publish_provider_relay(
                        relay, sync_passphrase, allowed=allowed
                    )
                    relay_item_count = self._provider_relay_item_count(relay)
                    self._cache_provider_relay_calendar_data(relay)
                    self.sync_service.record_provider_relay_sync(
                        at=timestamp,
                        item_count=relay_item_count,
                        collector_device_id=self.sync_service.device_id(),
                    )
                else:
                    relay = self.sync_service.read_provider_relay(
                        sync_passphrase, profile_id=result.profile_id, allowed=allowed
                    )
                    if relay is not None:
                        if relay.profile_id != result.profile_id:
                            raise SyncError(
                                "The provider relay belongs to another Personal Hub profile."
                            )
                        if timestamp >= relay.expires_at:
                            self.provider_relay_repository.clear()
                            self._clear_provider_relay_calendar_sources()
                            self.sync_service.record_provider_relay_sync(
                                at=timestamp,
                                item_count=0,
                                collector_device_id=relay.collector_device_id,
                            )
                        else:
                            relay_item_count = self._apply_provider_relay_snapshot(
                                relay,
                                profile_id=result.profile_id,
                                now=timestamp,
                            )
                            self.sync_service.record_provider_relay_sync(
                                at=timestamp,
                                item_count=relay_item_count,
                                collector_device_id=relay.collector_device_id,
                            )
        except (SyncError, SyncBundleError) as error:
            self.sync_service.record_provider_relay_error(str(error))
        except (OSError, TypeError, ValueError, KeyError, RuntimeError) as error:
            self.sync_service.record_provider_relay_error(
                "The provider relay could not be applied safely."
            )
            if self.settings_repository.get("sync.v2.enabled", False) is not True:
                raise SyncError("The provider relay could not be applied safely.") from error
        result = result.model_copy(update={"relay_item_count": relay_item_count})
        event = AuditEvent(
            event_type="sync.completed",
            source_type="encrypted_shared_folder",
            source_id=None,
            outcome="succeeded",
            occurred_at=result.completed_at,
            metadata={
                "record_count": result.record_count,
                "tombstone_count": result.tombstone_count,
                "conflict_count": result.conflict_count,
                "remote_device_count": result.remote_device_count,
                "relay_item_count": relay_item_count,
            },
        )
        if automatic and not result.conflict_count:
            self.audit_repository.append_coalesced(
                event, metadata_keys=("remote_device_count", "conflict_count")
            )
        else:
            self.audit_repository.add(event)
        return result

    def _build_provider_relay_snapshot(
        self,
        *,
        profile_id: str,
        now: datetime,
    ) -> ProviderRelaySnapshot:
        categories = self.sync_service.provider_relay_categories()
        selected = set(categories)
        calendars: list[ProviderRelayCalendarSnapshot] = []
        messages: list[ProviderRelayMessageSnapshot] = []
        feeds: list[ProviderRelayFeedSnapshot] = []
        watches: list[ProviderRelayWatchSnapshot] = []

        if "calendar" in selected:
            for result in self.calendar_service.results():
                if result.snapshot is None or result.state not in {"ready", "empty", "stale"}:
                    continue
                source = self.calendar_service.source(result.source_id)
                if isinstance(source, ProviderRelayCalendarSource):
                    continue
                calendars.append(
                    ProviderRelayCalendarSnapshot(
                        display_name=(
                            " ".join(
                                str(getattr(source, "display_name", result.source_id)).split()
                            )[:160]
                            or result.source_id
                        ),
                        snapshot=result.snapshot,
                    )
                )

        if "messages" in selected:
            for config in self.message_repository.list_sources(enabled=True, limit=1_000):
                state = self.message_repository.sync_state(config.source_id)
                if state is None or state.last_success_at is None:
                    continue
                summaries = tuple(
                    self.message_repository.list_summaries(
                        source_id=config.source_id,
                        limit=config.query.limit,
                    )
                )
                messages.append(
                    ProviderRelayMessageSnapshot(
                        config=config,
                        snapshot=MessageSnapshot(
                            source_id=config.source_id,
                            provider=config.provider,
                            account_id=config.account_id,
                            collected_at=state.last_success_at,
                            summaries=summaries,
                        ),
                    )
                )

        if "feeds" in selected:
            for subscription in self.feed_subscription_repository.list(
                enabled=True,
                limit=1_000,
            ):
                state = self.feed_subscription_repository.sync_state(subscription.subscription_id)
                if state is None or state.last_success_at is None:
                    continue
                feeds.append(
                    ProviderRelayFeedSnapshot(
                        subscription_id=subscription.subscription_id,
                        collected_at=state.last_success_at,
                        entries=tuple(
                            self.feed_entry_repository.list(
                                subscription_id=subscription.subscription_id,
                                limit=1_000,
                            )
                        ),
                    )
                )

        if "watches" in selected:
            for watch in self.watch_repository.list(limit=1_000):
                state = self.watch_repository.sync_state(watch.watch_id)
                observations = tuple(
                    self.watch_repository.list_observations(watch.watch_id, limit=200)
                )
                alerts = tuple(
                    self.watch_repository.list_alerts(watch_id=watch.watch_id, limit=200)
                )
                checked_at = (
                    state.last_success_at
                    if state is not None and state.last_success_at is not None
                    else max(
                        (
                            *[item.checked_at for item in observations],
                            *[item.observed_at for item in alerts],
                        ),
                        default=now,
                    )
                )
                if observations or alerts:
                    watches.append(
                        ProviderRelayWatchSnapshot(
                            watch_id=watch.watch_id,
                            checked_at=checked_at,
                            observations=observations,
                            alerts=alerts,
                        )
                    )

        return ProviderRelaySnapshot(
            profile_id=profile_id,
            collector_device_id=self.sync_service.device_id(),
            generated_at=now,
            expires_at=now + PROVIDER_RELAY_MAX_AGE,
            categories=categories,
            calendars=tuple(calendars),
            messages=tuple(messages),
            feeds=tuple(feeds),
            watches=tuple(watches),
        )

    @staticmethod
    def _provider_relay_item_count(snapshot: ProviderRelaySnapshot) -> int:
        return (
            sum(len(item.snapshot.events) for item in snapshot.calendars)
            + sum(len(item.snapshot.summaries) for item in snapshot.messages)
            + sum(len(item.entries) for item in snapshot.feeds)
            + sum(len(item.observations) + len(item.alerts) for item in snapshot.watches)
        )

    def _restore_provider_relay_cache(self) -> None:
        self._clear_provider_relay_calendar_sources()
        cached = self.provider_relay_repository.get()
        if cached is None:
            return
        now = datetime.now(UTC)
        if cached.expires_at <= now:
            self.provider_relay_repository.clear()
            return
        profile = self.settings_repository.get("sync.profile_id")
        if not isinstance(profile, str) or cached.profile_id != profile:
            return
        if self.sync_service.provider_relay_role() == "consumer":
            self._apply_provider_relay_snapshot(cached, profile_id=profile, now=now)

    def _clear_provider_relay_calendar_sources(self) -> None:
        for source_id in tuple(self._provider_relay_calendar_source_ids):
            if source_id not in self.calendar_service.source_ids:
                continue
            source = self.calendar_service.source(source_id)
            if isinstance(source, ProviderRelayCalendarSource):
                self.calendar_service.unregister(source_id)
            else:
                self.calendar_service.clear_snapshot(source_id)
        self._provider_relay_calendar_source_ids.clear()

    def _cache_provider_relay_calendar_data(self, snapshot: ProviderRelaySnapshot) -> None:
        if not snapshot.calendars or "calendar" not in snapshot.categories:
            self.provider_relay_repository.clear()
            return
        calendar_cache = ProviderRelaySnapshot(
            profile_id=snapshot.profile_id,
            collector_device_id=snapshot.collector_device_id,
            generated_at=snapshot.generated_at,
            expires_at=snapshot.expires_at,
            categories=("calendar",),
            calendars=snapshot.calendars,
        )
        self.provider_relay_repository.save(calendar_cache)

    def _apply_provider_relay_snapshot(
        self,
        snapshot: ProviderRelaySnapshot,
        *,
        profile_id: str,
        now: datetime,
    ) -> int:
        if snapshot.profile_id != profile_id:
            raise SyncError("The provider relay belongs to another Personal Hub profile.")
        if now >= snapshot.expires_at:
            self.provider_relay_repository.clear()
            return 0
        selected = set(self.sync_service.provider_relay_categories())
        categories = tuple(category for category in RELAY_CATEGORIES if category in selected)
        effective = ProviderRelaySnapshot.model_validate(
            {
                **snapshot.model_dump(mode="python"),
                "categories": categories,
                "calendars": snapshot.calendars if "calendar" in selected else (),
                "messages": snapshot.messages if "messages" in selected else (),
                "feeds": snapshot.feeds if "feeds" in selected else (),
                "watches": snapshot.watches if "watches" in selected else (),
            }
        )

        self._clear_provider_relay_calendar_sources()
        for item in effective.calendars:
            snapshot_value = item.snapshot
            source_id = snapshot_value.source_id
            if source_id not in self.calendar_service.source_ids:
                source = ProviderRelayCalendarSource(
                    snapshot_value,
                    display_name=item.display_name,
                )
                self.calendar_service.register(source, source_id=source_id)
            else:
                source = self.calendar_service.source(source_id)
                if isinstance(source, ProviderRelayCalendarSource):
                    source.snapshot = snapshot_value
                    source.display_name = item.display_name
            self.calendar_service.seed_relay_snapshot(snapshot_value)
            self._provider_relay_calendar_source_ids.add(source_id)

        for item in effective.messages:
            config = item.config
            existing = {
                summary.message_id: summary
                for summary in self.message_repository.list_summaries(
                    source_id=config.source_id,
                    limit=1_000,
                )
            }
            self.message_repository.add_source(config)
            imported = tuple(
                summary.model_copy(update={"category": existing[summary.message_id].category})
                if summary.message_id in existing
                else summary
                for summary in item.snapshot.summaries
            )
            self.message_repository.upsert_summaries(
                config,
                imported,
                retained_at=item.snapshot.collected_at,
            )
            self.message_repository.save_sync_state(
                MessageSyncState(
                    source_id=config.source_id,
                    state="stale",
                    last_checked_at=snapshot.generated_at,
                    last_success_at=item.snapshot.collected_at,
                    failure_count=0,
                    safe_error="Showing the last collector snapshot; refresh on the collector device.",
                )
            )

        for item in effective.feeds:
            if self.feed_subscription_repository.get(item.subscription_id) is None:
                continue
            self.feed_entry_repository.upsert_many(item.entries, seen_at=item.collected_at)
            self.feed_subscription_repository.save_sync_state(
                FeedSyncState(
                    subscription_id=item.subscription_id,
                    state="stale",
                    last_checked_at=snapshot.generated_at,
                    last_success_at=item.collected_at,
                    safe_error="Showing the last collector snapshot; refresh on the collector device.",
                )
            )
        if effective.feeds:
            self._restore_feed_service(reset=True)

        for item in effective.watches:
            self.watch_repository.import_relay_snapshot(item)

        if "calendar" in selected:
            if effective.calendars and "calendar" in snapshot.categories:
                self._cache_provider_relay_calendar_data(effective)
            else:
                self.provider_relay_repository.clear()
        return self._provider_relay_item_count(effective)

    synchronize = sync_now

    def _build_sync_snapshot(self, *, now: datetime) -> SyncSnapshot:
        timestamp = _utc_sync_time(now)
        persisted = self.settings_repository.all_with_timestamps()
        settings_values = self._settings.model_dump(mode="json")
        records: list[SyncRecord] = []

        for key in sorted(_SYNCABLE_HUB_SETTINGS):
            if key not in settings_values:
                continue
            setting_value = cast(JSONValue, settings_values[key])
            setting_timestamp = persisted.get(key, (setting_value, timestamp))[1]
            records.append(
                SyncRecord(
                    collection="settings",
                    record_id=key,
                    updated_at=setting_timestamp,
                    payload={"key": key, "value": setting_value},
                )
            )
        for key in sorted(_SYNCABLE_DYNAMIC_SETTINGS):
            if key not in persisted:
                continue
            setting_value, setting_timestamp = persisted[key]
            records.append(
                SyncRecord(
                    collection="settings",
                    record_id=key,
                    updated_at=setting_timestamp,
                    payload={"key": key, "value": cast(JSONValue, setting_value)},
                )
            )

        for task_list in self.task_list_repository.list(limit=10_000):
            records.append(
                SyncRecord(
                    collection="task_lists",
                    record_id=str(task_list.list_id),
                    updated_at=task_list.updated_at,
                    payload=cast(dict[str, JSONValue], task_list.model_dump(mode="json")),
                )
            )
        for state in ("open", "completed", "archived"):
            for task in self.task_repository.list(state=state, limit=10_000):
                task_payload = task.model_dump(mode="json")
                occurrence = self.task_repository.sync_occurrence(task.task_id)
                if occurrence:
                    task_payload["occurrence"] = occurrence.model_dump(mode="json")
                records.append(
                    SyncRecord(
                        collection="tasks",
                        record_id=str(task.task_id),
                        updated_at=task.updated_at,
                        payload=cast(dict[str, JSONValue], task_payload),
                    )
                )

        imports = self.calendar_import_repository.list_imports(limit=5_000)
        for calendar_import in imports:
            records.append(
                SyncRecord(
                    collection="calendar_imports",
                    record_id=str(calendar_import.import_id),
                    updated_at=calendar_import.updated_at,
                    payload=cast(
                        dict[str, JSONValue],
                        calendar_import.model_dump(mode="json"),
                    ),
                )
            )
        for event in self.calendar_import_repository.list_events(limit=5_000):
            records.append(
                SyncRecord(
                    collection="calendar_events",
                    record_id=str(event.event_id),
                    updated_at=event.updated_at,
                    payload=cast(dict[str, JSONValue], event.model_dump(mode="json")),
                )
            )

        for subscription, updated_at in self.feed_subscription_repository.list_with_timestamps(
            limit=10_000
        ):
            records.append(
                SyncRecord(
                    collection="feed_subscriptions",
                    record_id=str(subscription.subscription_id),
                    updated_at=updated_at,
                    payload=cast(dict[str, JSONValue], subscription.model_dump(mode="json")),
                )
            )
        for watch in self.watch_repository.list(limit=10_000):
            records.append(
                SyncRecord(
                    collection="watches",
                    record_id=str(watch.watch_id),
                    updated_at=watch.updated_at,
                    payload=cast(dict[str, JSONValue], watch.model_dump(mode="json")),
                )
            )

        for collection, entries, id_field in (
            ("activity", self.activity_repository.all(), "entry_id"),
            (
                "reflections",
                self.reflection_repository.all()
                if self.settings_repository.get("logging.sync_reflections", False) is True
                else [],
                "reflection_id",
            ),
        ):
            for entry in entries:
                records.append(
                    SyncRecord(
                        collection=collection,
                        record_id=str(getattr(entry, id_field)),
                        updated_at=entry.updated_at,
                        payload=cast(dict[str, JSONValue], entry.model_dump(mode="json")),
                    )
                )

        history_records, history_tombstones = self.history_sync.export(timestamp)
        records.extend(history_records)
        profile_value = self.settings_repository.get("sync.profile_id")
        profile_id = profile_value if isinstance(profile_value, str) else None
        return SyncSnapshot(
            profile_id=profile_id,
            device_id=self.sync_service.device_id(),
            generated_at=timestamp,
            records=tuple(records),
            tombstones=tuple(history_tombstones),
        )

    def _apply_sync_rebased(self, merged, *, original, allowed):
        from personal_hub.sync.history import HISTORY_COLLECTIONS
        from personal_hub.sync.service import merge_snapshots

        # Folder I/O and encryption run without blocking local editing. Re-read
        # before applying so edits/deletions made during that work are retained.
        with self.metrics_repository.lock, self.database.operation_lock:
            if not allowed():
                raise SyncError("Synchronization is paused.")
            selected_history = self.history_sync.selected()
            private_reflections = (
                self.settings_repository.get("logging.sync_reflections", False) is True
            )
            if any(
                (item.collection in HISTORY_COLLECTIONS and item.collection not in selected_history)
                or (item.collection == "reflections" and not private_reflections)
                for item in (
                    *original.records,
                    *original.tombstones,
                    *merged.records,
                    *merged.tombstones,
                )
            ):
                raise SyncError(
                    "Sharing permissions changed during sync. Sync again with the new choices."
                )
            latest = self._build_sync_snapshot(now=merged.generated_at)
            before = {(r.collection, r.record_id): r for r in original.records}
            after = {(r.collection, r.record_id): r for r in latest.records}
            changed = tuple(r for key, r in after.items() if before.get(key) != r)
            deleted = tuple(
                SyncTombstone(
                    collection=c,
                    record_id=i,
                    deleted_at=max(merged.generated_at, before[(c, i)].updated_at),
                )
                for c, i in before.keys() - after.keys()
            )
            delta = latest.model_copy(
                update={
                    "profile_id": merged.profile_id,
                    "records": changed,
                    "tombstones": (*latest.tombstones, *deleted),
                }
            )
            rebased, _ = merge_snapshots(
                (merged, delta),
                profile_id=merged.profile_id,
                device_id=merged.device_id,
                generated_at=merged.generated_at,
            )
            self._apply_sync_snapshot(rebased, current=latest)
            return rebased

    def _apply_sync_snapshot(
        self, merged: SyncSnapshot, *, current: SyncSnapshot, incremental: bool = False
    ) -> None:
        """Validate and apply a merged snapshot through Hub-owned repositories."""

        from personal_hub.sync.history import HISTORY_COLLECTIONS

        history = self.history_sync.validate(merged)
        current_records = {
            (record.collection, record.record_id): record for record in current.records
        }
        merged_records = {
            (record.collection, record.record_id): record for record in merged.records
        }

        def unchanged(collection, identifier):
            key = (collection, identifier)
            return key in current_records and current_records[key] == merged_records.get(key)

        tombstone_keys = {
            (tombstone.collection, tombstone.record_id) for tombstone in merged.tombstones
        }
        current_keys = {(record.collection, record.record_id) for record in current.records}

        setting_changes: dict[str, object] = {}
        setting_records: dict[str, tuple[JSONValue, datetime]] = {}
        dynamic_settings: dict[str, tuple[JSONValue, datetime]] = {}
        task_lists: dict[str, HubTaskList] = {}
        tasks: dict[str, HubTask] = {}
        task_occurrences: dict[str, TaskOccurrenceIdentity] = {}
        calendar_imports: dict[str, CalendarImport] = {}
        calendar_events: dict[str, list[ImportedCalendarEvent]] = {}
        feed_subscriptions: dict[str, tuple[FeedSubscription, datetime]] = {}
        watches: dict[str, WatchDefinition] = {}
        activity: dict[str, ActivityEntry] = {}
        reflections: dict[str, ReflectionEntry] = {}

        for record in merged.records:
            payload = record.payload
            if record.collection in HISTORY_COLLECTIONS:
                continue
            if record.collection in {"activity", "reflections"}:
                if (
                    record.collection == "reflections"
                    and self.settings_repository.get("logging.sync_reflections", False) is not True
                ):
                    continue
                entry = (
                    ActivityEntry if record.collection == "activity" else ReflectionEntry
                ).model_validate_json(json.dumps(payload))
                identifier = (
                    entry.entry_id if isinstance(entry, ActivityEntry) else entry.reflection_id
                )
                if str(identifier) != record.record_id or entry.updated_at != record.updated_at:
                    raise ValueError("sync Logging identity or timestamp is invalid")
                if isinstance(entry, ActivityEntry):
                    existing = self.activity_repository.get(entry.entry_id)
                    if existing and existing.kind == "task_completion":
                        for field in (
                            "kind",
                            "task_id",
                            "occurrence_key",
                            "title_snapshot",
                            "description",
                            "occurred_at",
                            "created_at",
                            "list_id",
                            "list_name",
                            "tags",
                        ):
                            if getattr(existing, field) != getattr(entry, field):
                                raise ValueError("sync cannot rewrite saved completion facts")
                    activity[record.record_id] = entry
                else:
                    reflections[record.record_id] = entry
            elif record.collection == "settings":
                key = payload.get("key")
                if not isinstance(key, str) or key != record.record_id:
                    raise ValueError("sync setting identity is invalid")
                if "value" not in payload:
                    raise ValueError("sync setting value is missing")
                value = payload["value"]
                if key in _SYNCABLE_HUB_SETTINGS:
                    setting_key = (
                        "remove_completed_tasks_after_due_date"
                        if key == "canvas_remove_completed_assignments"
                        else key
                    )
                    previous = setting_records.get(setting_key)
                    if previous is None or record.updated_at >= previous[1]:
                        setting_changes[setting_key] = value
                        setting_records[setting_key] = (value, record.updated_at)
                elif key in _SYNCABLE_DYNAMIC_SETTINGS:
                    dynamic_settings[key] = (value, record.updated_at)
                else:
                    raise ValueError("sync setting is not allowlisted")
            elif record.collection == "task_lists":
                task_list = HubTaskList.model_validate_json(json.dumps(payload))
                if str(task_list.list_id) != record.record_id:
                    raise ValueError("sync task-list identity is invalid")
                task_lists[record.record_id] = task_list
            elif record.collection == "tasks":
                task_payload = dict(payload)
                occurrence = task_payload.pop("occurrence", None)
                if occurrence is not None:
                    task_occurrences[record.record_id] = TaskOccurrenceIdentity.model_validate_json(
                        json.dumps(occurrence)
                    )
                task = HubTask.model_validate_json(json.dumps(task_payload))
                if str(task.task_id) != record.record_id:
                    raise ValueError("sync task identity is invalid")
                tasks[record.record_id] = task
            elif record.collection == "calendar_imports":
                calendar_import = CalendarImport.model_validate_json(json.dumps(payload))
                if str(calendar_import.import_id) != record.record_id:
                    raise ValueError("sync calendar-import identity is invalid")
                calendar_imports[record.record_id] = calendar_import
            elif record.collection == "calendar_events":
                event = ImportedCalendarEvent.model_validate_json(json.dumps(payload))
                if str(event.event_id) != record.record_id:
                    raise ValueError("sync calendar-event identity is invalid")
                calendar_events.setdefault(str(event.import_id), []).append(event)
            elif record.collection == "feed_subscriptions":
                subscription = FeedSubscription.model_validate_json(json.dumps(payload))
                if str(subscription.subscription_id) != record.record_id:
                    raise ValueError("sync feed identity is invalid")
                feed_subscriptions[record.record_id] = (subscription, record.updated_at)
            elif record.collection == "watches":
                watch = WatchDefinition.model_validate_json(json.dumps(payload))
                if str(watch.watch_id) != record.record_id:
                    raise ValueError("sync watch identity is invalid")
                watches[record.record_id] = watch
            else:  # pragma: no cover - SyncSnapshot already constrains collections.
                raise ValueError("sync collection is not supported")

        for identifier in set(calendar_events).difference(calendar_imports):
            parent = self.calendar_import_repository.get(identifier) if incremental else None
            if parent is None:
                raise ValueError("sync calendar event has no import batch")
            calendar_imports[identifier] = parent
        identities = [(item.series_id, item.occurrence_index) for item in task_occurrences.values()]
        if len(identities) != len(set(identities)):
            raise ValueError("sync contains duplicate recurrence occurrences")
        for identifier, item in task_occurrences.items():
            if item.occurrence_index == 1 and str(item.series_id) != identifier:
                raise ValueError("sync recurrence anchor identity is invalid")
            previous = task_occurrences.get(str(item.generated_from_task_id))
            if previous and (
                previous.series_id != item.series_id
                or previous.occurrence_index + 1 != item.occurrence_index
            ):
                raise ValueError("sync recurrence predecessor is invalid")
        revised_settings = HubSettings.model_validate(
            {**self._settings.model_dump(mode="python"), **setting_changes}
        )

        def deleted(collection: str) -> tuple[str, ...]:
            active = {
                record.record_id for record in merged.records if record.collection == collection
            }
            return tuple(
                record_id
                for item_collection, record_id in (tombstone_keys if incremental else current_keys)
                if item_collection == collection
                and record_id not in active
                and (collection, record_id) in tombstone_keys
            )

        for key in deleted("settings"):
            if key in _SYNCABLE_DYNAMIC_SETTINGS:
                self.settings_repository.delete(key)
        if revised_settings != self._settings and not incremental:
            self.update_settings(revised_settings)
            if self.container is not None and hasattr(self.container, "settings"):
                self.container.settings = revised_settings
        persisted_settings = self.settings_repository.all_with_timestamps()
        for key, (value, updated_at) in setting_records.items():
            if persisted_settings.get(key) != (value, updated_at):
                self.settings_repository.set_at(key, value, updated_at=updated_at)
        for key, (value, updated_at) in dynamic_settings.items():
            if persisted_settings.get(key) != (value, updated_at):
                self.settings_repository.set_at(key, value, updated_at=updated_at)

        for identifier in deleted("task_lists"):
            self.task_list_repository.delete(identifier)
        for task_list in task_lists.values():
            if not unchanged("task_lists", str(task_list.list_id)):
                self.task_list_repository.add(task_list)
        for identifier in deleted("tasks"):
            self.task_repository.delete(identifier)
        for task in tasks.values():
            if unchanged("tasks", str(task.task_id)):
                continue
            self.task_repository.add(
                task,
                record_activity=False,
                sync_occurrence=task_occurrences.get(str(task.task_id)),
                stamp_origin_device=False,
            )
        if deleted("tasks") or any(not unchanged("tasks", identifier) for identifier in tasks):
            self.task_repository.rebuild_recurrence_links(
                task_ids=tuple(tasks) + deleted("tasks") if incremental else None
            )

        for identifier in deleted("calendar_imports"):
            self.calendar_import_repository.delete_import(identifier)
        if incremental:
            from sqlalchemy import delete

            from personal_hub.storage.database import HubImportedCalendarEventRow

            with self.database.session() as session:
                for identifier in deleted("calendar_events"):
                    session.execute(
                        delete(HubImportedCalendarEventRow).where(
                            HubImportedCalendarEventRow.event_id == identifier
                        )
                    )
        for calendar_import in calendar_imports.values():
            self.calendar_import_repository.replace_import(
                name=calendar_import.name,
                source_format=calendar_import.source_format,
                events=tuple(calendar_events.get(str(calendar_import.import_id), ())),
                import_id=calendar_import.import_id,
                remove_missing=not incremental,
                now=calendar_import.updated_at,
                origin_device_id=calendar_import.origin_device_id,
                stamp_origin_device=False,
            )

        for identifier in deleted("feed_subscriptions"):
            if incremental:
                self.feed_subscription_repository.delete(identifier)
            else:
                self.delete_feed_subscription(identifier)
        for subscription, updated_at in feed_subscriptions.values():
            current_subscription = self.feed_subscription_repository.get(
                subscription.subscription_id
            )
            if (
                not incremental
                and current_subscription is not None
                and (
                    str(current_subscription.feed_url) != str(subscription.feed_url)
                    or current_subscription.allow_http != subscription.allow_http
                )
            ):
                with suppress(KeyError):
                    self.feed_service.unregister(subscription.subscription_id)
            self.feed_subscription_repository.add_at(subscription, updated_at=updated_at)
            if not incremental:
                self.feed_service.upsert(subscription)

        for identifier in deleted("watches"):
            if incremental:
                self.watch_repository.delete(identifier)
            else:
                self.delete_watch(identifier)
        for watch in watches.values():
            current_watch = self.watch_repository.get(watch.watch_id)
            should_reset = current_watch is not None and any(
                current_watch.model_dump(mode="json")[key] != watch.model_dump(mode="json")[key]
                for key in ("kind", "source_url", "condition")
            )
            self.watch_repository.add(watch)
            if should_reset:
                self.watch_repository.reset_baseline(watch.watch_id)
        with self.database.session() as session:
            for identifier in deleted("activity"):
                row = session.get(HubActivityRow, identifier)
                if row:
                    session.delete(row)
            for identifier in deleted("reflections"):
                row = session.get(HubReflectionRow, identifier)
                if row:
                    session.delete(row)
            # Release unique active keys before applying a remote correction.
            for identifier in activity:
                row = session.get(HubActivityRow, identifier)
                if row:
                    row.active_completion_key = None
            session.flush()
            for entry in activity.values():
                save_activity(session, entry)
            for entry in reflections.values():
                self.reflection_repository.save_in_session(session, entry)
        # The rebase captured current under the same operation lock. Validate the
        # entire incoming snapshot above, but avoid reloading/flushing every native
        # history row when it is already identical on this PC.
        self.history_sync.apply(
            merged,
            [
                item
                for item in history
                if current_records.get((item[0].collection, item[0].record_id)) != item[0]
            ],
        )
        if not incremental:
            self._restore_feed_service(reset=True)

    # ------------------------------------------------------------------
    # Metadata-only observability.

    def audit_events(self, *, limit: int = 100) -> list[AuditEvent]:
        return self.audit_repository.list(limit=limit)

    audit = audit_events

    def diagnostics_report(self, *, generated_at: datetime | None = None) -> DiagnosticsReport:
        """Return a redacted report from current and persisted source health metadata."""

        for result in self.list_source_results():
            self._diagnostics.record_source(result)
        return self._diagnostics.report(generated_at=generated_at)

    diagnostics = diagnostics_report
    get_diagnostics = diagnostics_report

    def diagnostics_json(self, *, generated_at: datetime | None = None) -> str:
        return self.diagnostics_report(generated_at=generated_at).to_json()

    copyable_diagnostics = diagnostics_json

    # ------------------------------------------------------------------
    # Backup/restore and lifecycle.

    def backup_database(self, destination: Path | str | None = None) -> Path:
        self._ensure_open()
        selected = (
            Path(destination) if destination is not None else _default_backup_path(self.settings)
        )
        return backup_database(self.database, selected)

    backup = backup_database
    create_backup = backup_database

    def optimize_storage(self, *, allowed=lambda: True) -> StorageOptimizationResult:
        """Archive static backups and compact SQLite, retaining every history record."""
        self._ensure_open()
        if not self._sync_guard.acquire(blocking=False):
            raise ValueError("Wait for shared-folder sync before optimizing storage.")
        try:
            before = measure_local_storage(self.settings.data_dir, self.database.path).total_bytes
            archived = retained = 0
            backups = self.settings.backups_dir
            if not backups.resolve().is_relative_to(self.settings.data_dir.resolve()):
                raise ValueError("Backup folder must remain inside the Personal Hub data folder")
            if backups.exists():
                for path in sorted(backups.iterdir()):
                    if not allowed():
                        raise ValueError("Storage optimization stopped safely")
                    if path.is_symlink() or not path.is_file():
                        continue
                    if path.suffix.casefold() not in {".db", ".sqlite", ".sqlite3"}:
                        continue
                    try:
                        self.database.archive_backup(path)
                    except (OSError, RuntimeError, ValueError):
                        # Preserve an invalid, busy or changed backup for manual review.
                        retained += 1
                    else:
                        archived += 1
            # Match sync and UI timer lock ordering; local writers resume after VACUUM.
            if not allowed():
                raise ValueError("Storage optimization stopped safely")
            with self.metrics_repository.lock:
                self.database.compact()
            after = measure_local_storage(self.settings.data_dir, self.database.path).total_bytes
            return StorageOptimizationResult(before, after, archived, retained)
        finally:
            self._sync_guard.release()

    def list_places(self) -> tuple[Place, ...]:
        self._ensure_open()
        return self.places_repository.places()

    def save_place(self, place: Place) -> Place:
        self._ensure_open()
        return self.places_repository.save(place)

    def delete_place(self, place_id: UUID | str) -> None:
        self._ensure_open()
        self.places_repository.delete(place_id)

    def list_visits(self, place_id: UUID | str | None = None) -> tuple[Visit, ...]:
        self._ensure_open()
        return self.places_repository.visits(place_id)

    def log_visit(self, visit: Visit) -> Visit:
        self._ensure_open()
        return self.places_repository.add_visit(visit)

    def delete_visit(self, visit_id: UUID | str) -> None:
        self._ensure_open()
        self.places_repository.delete_visit(visit_id)

    def _export_focus_sessions(self) -> list[dict[str, object]]:
        from sqlalchemy import select

        from personal_hub.storage.database import HubFocusSessionRow

        with self.database.session() as session:
            return [
                {
                    "task_id": row.task_id,
                    "elapsed_seconds": row.elapsed_seconds,
                    "reached": row.reached,
                    "running": False,
                }
                for row in session.scalars(select(HubFocusSessionRow)).all()
            ]

    def export_local_data(
        self,
        destination: Path | str,
        *,
        exported_at: datetime | None = None,
    ) -> Path:
        """Export bounded Hub data as JSON, excluding credentials and message bodies."""

        self._ensure_open()
        timestamp = exported_at or datetime.now(UTC)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("export timestamp must be timezone-aware")
        selected = Path(destination).expanduser().resolve(strict=False)
        if selected.exists() and selected.is_dir():
            raise ValueError("export destination must be a file")
        selected.parent.mkdir(parents=True, exist_ok=True)
        settings = self._settings.model_dump(mode="json", exclude={"data_dir", "database_name"})
        tasks = [
            task
            for state in ("open", "completed", "archived")
            for task in self.task_repository.list(state=state, limit=10_000)
        ]
        calendar_imports = self.list_calendar_imports(limit=1_000)
        imported_calendar_events: list[ImportedCalendarEvent] = []
        for calendar_import in calendar_imports:
            remaining = 10_000 - len(imported_calendar_events)
            if remaining <= 0:
                break
            imported_calendar_events.extend(
                self.list_imported_calendar_events(
                    calendar_import.import_id,
                    limit=min(remaining, 5_000),
                )
            )
        payload = {
            "format": "personal-hub-local-export-v1",
            "exported_at": timestamp.astimezone(UTC).isoformat(),
            "settings": settings,
            "source_connections": [
                item.model_dump(mode="json") for item in self.list_source_connections()
            ],
            "tasks": [item.model_dump(mode="json") for item in tasks],
            "focus_sessions": self._export_focus_sessions(),
            "places": [item.model_dump(mode="json") for item in self.list_places()],
            "visits": [item.model_dump(mode="json") for item in self.list_visits()],
            "screen_time": [
                item.model_dump(mode="json") for item in self.screen_time_repository.all()
            ],
            "usage_events": [
                item.model_dump(mode="json") for item in self.usage_event_repository.all()
            ],
            "browser_time": [
                item.model_dump(mode="json") for item in self.browser_time_repository.all()
            ],
            "browser_time_settings": self.settings_repository.get("browser_time.settings", {}),
            "listening_history": [],
            "playback_settings": self.settings_repository.get("playback.settings", {}),
            "screen_time_settings": self.settings_repository.get("screen_time.settings", {}),
            "activity": [item.model_dump(mode="json") for item in self.activity_repository.all()],
            "reflections": [
                item.model_dump(mode="json") for item in self.reflection_repository.all()
            ],
            "calendar_imports": [item.model_dump(mode="json") for item in calendar_imports],
            "imported_calendar_events": [
                item.model_dump(mode="json") for item in imported_calendar_events
            ],
            "inbox": [item.model_dump(mode="json") for item in self.list_inbox(limit=1_000)],
            "feed_subscriptions": [
                item.model_dump(mode="json") for item in self.list_feed_subscriptions(limit=1_000)
            ],
            "feed_entries": [
                item.model_dump(mode="json") for item in self.list_feed_entries(limit=10_000)
            ],
            "watches": [item.model_dump(mode="json") for item in self.list_watches(limit=1_000)],
            "watch_alerts": [
                item.model_dump(mode="json") for item in self.watch_alerts(limit=1_000)
            ],
            "message_sources": [
                item.model_dump(mode="json") for item in self.list_message_sources(limit=1_000)
            ],
            "message_summaries": [
                item.model_dump(mode="json") for item in self.list_message_summaries(limit=1_000)
            ],
        }
        payload["metrics"] = {
            "definitions": [
                d.model_dump(mode="json") for d in self.metrics_repository.definitions()
            ],
            "sources": [s.model_dump(mode="json") for s in self.metrics_repository.sources()],
            "records": [],
        }
        payload["location_history"] = []
        playback_offset = 0
        while playback_page := self.playback_repository.records(limit=1000, offset=playback_offset):
            payload["listening_history"].extend(
                item.model_dump(mode="json") for item in playback_page
            )
            playback_offset += len(playback_page)
        payload["phone_screen_time"] = [
            {"source_id": source, **record.model_dump(mode="json")}
            for source, record in self.phone_usage_repository.records(date.min, date.max)
        ]
        for source in self.metrics_repository.sources():
            location_offset = 0
            while True:
                locations = self.location_repository.records(
                    source.source_id, limit=1000, offset=location_offset
                )
                if not locations:
                    break
                payload["location_history"].extend(
                    {"source_id": source.source_id, **record.model_dump(mode="json")}
                    for record in locations
                )
                location_offset += len(locations)
        offset = 0
        while True:
            page = self.metrics_repository.records(limit=1000, offset=offset)
            if not page:
                break
            payload["metrics"]["records"].extend(
                {"source_id": source, **record.model_dump(mode="json")} for source, record in page
            )
            offset += len(page)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{selected.name}.",
            suffix=".tmp",
            dir=selected.parent,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(payload, stream, ensure_ascii=False, sort_keys=True, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, selected)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        self.audit_repository.add(
            AuditEvent(
                event_type="data.export",
                source_type="hub",
                source_id=None,
                outcome="succeeded",
                occurred_at=timestamp,
                metadata={
                    "task_count": len(tasks),
                    "inbox_count": len(payload["inbox"]),
                },
            )
        )
        return selected

    export = export_local_data

    def restore_database(
        self,
        source: Path | str,
        *,
        destination: Path | str | None = None,
        check_before_install=None,
    ) -> Path:
        self._ensure_open()
        if self._sync_guard.locked():
            raise ValueError("Wait for shared-folder sync before restoring a backup.")
        local_device_id = self.sync_service.device_id()
        if self.playback_runtime:
            self.playback_runtime.configure(
                self.playback_runtime.settings.model_copy(update={"enabled": False})
            )
        if (
            getattr(self, "sync_automation", None)
            and self.sync_automation.thread is not current_thread()
        ):
            self.sync_automation.close()
        if self.metrics_cloud_relay:
            self.metrics_cloud_relay.close()
        if self.metrics_receiver:
            self.metrics_receiver.stop()
        if self.browser_time_runtime:
            self.browser_time_runtime.pause()
        if self.screen_time_runtime:
            self.screen_time_runtime.pause()
        restored = restore_database(
            self.database,
            source,
            destination=destination,
            check_before_install=check_before_install,
        )
        if _same_path(restored, self.database.path):
            from personal_hub.app_icons import AppIconStore
            from personal_hub.browser_time.favicons import FaviconStore

            FaviconStore(self.settings.data_dir).clear()
            AppIconStore(self.settings.data_dir).clear()
            self.phone_usage_repository.icons.clear()
            from personal_hub.tasks.focus import FocusRepository

            FocusRepository(self.database).recover()
            self.metrics_repository.define(STEPS)
            self._settings = _load_controller_settings(
                self.settings_repository,
                defaults=self._settings_defaults,
                database_path=self.database.path,
            )
            self.ical_feed_manager.set_allow_http(self._settings.allow_insecure_feed_http)
            self.ical_feed_manager.reload()
            self._restore_feed_service(reset=True)
            self._restore_provider_relay_cache()
            self.settings_repository.set("sync.device_id", local_device_id)
            self.settings_repository.set("sync.automatic", False)
            from personal_hub.playback.contracts import PlaybackSettings

            restored_playback = PlaybackSettings.model_validate(
                self.settings_repository.get("playback.settings", {})
            ).model_copy(update={"enabled": False})
            self.settings_repository.set(
                "playback.settings", restored_playback.model_dump(mode="json")
            )
            if self.playback_runtime:
                self.playback_runtime.configure(restored_playback)
        return restored

    restore = restore_database
    restore_from_backup = restore_database

    async def cancel_refreshes(self) -> None:
        """Cancel controller-owned refresh tasks and wait for bounded cleanup."""

        current = asyncio.current_task()
        tasks = tuple(task for task in self._refresh_tasks if task is not current)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    cancel = cancel_refreshes

    async def shutdown(self, *, close_database: bool | None = None) -> None:
        """Stop refresh work and optionally close a database owned by this controller."""

        if self.playback_runtime:
            self.playback_runtime.close()
        if getattr(self, "sync_automation", None):
            self.sync_automation.close()
        if self.metrics_cloud_relay:
            self.metrics_cloud_relay.close()
        if self.browser_time_runtime:
            self.browser_time_runtime.pause()
        if self.screen_time_runtime:
            self.screen_time_runtime.pause()
        if not self._closed or self._refresh_tasks:
            await self.cancel_refreshes()
        if self.metrics_receiver:
            self.metrics_receiver.stop()
        self.message_service.clear_bodies()
        self._closed = True
        if close_database is None:
            close_database = self._owns_database
        if close_database:
            self.database.close()

    async def aclose(self) -> None:
        await self.shutdown()

    def close(self) -> None:
        """Synchronously mark closed and request cancellation.

        Qt shutdown handlers can call this without awaiting.  Async callers should prefer
        :meth:`shutdown`, which waits until cancelled source work has unwound.
        """

        if self.playback_runtime:
            self.playback_runtime.close()
        if getattr(self, "sync_automation", None):
            self.sync_automation.close()
        if self.metrics_cloud_relay:
            self.metrics_cloud_relay.close()
        if self.browser_time_runtime:
            self.browser_time_runtime.pause()
        if self.screen_time_runtime:
            self.screen_time_runtime.pause()
        if self.metrics_receiver:
            self.metrics_receiver.stop()
        self.message_service.clear_bodies()
        self._closed = True
        current = asyncio.current_task() if _has_running_loop() else None
        tasks = tuple(self._refresh_tasks)
        for task in tasks:
            if task is not current:
                task.cancel()
        if self._owns_database and not tasks:
            self.database.close()

    def __enter__(self) -> HubController:
        self._ensure_open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    async def __aenter__(self) -> HubController:
        self._ensure_open()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.shutdown()

    # ------------------------------------------------------------------
    # Internal safe projections.

    def _record_source_result(self, result: SourceResult) -> None:
        """Persist only source health metadata and a grouped safe failure item."""

        with suppress(Exception):
            self._persist_source_health(result)
        with suppress(Exception):
            self._diagnostics.record_source(result)
        if result.state in self._FAILURE_STATES:
            with suppress(Exception):
                self._enqueue_source_failure(result)
        with suppress(Exception):
            self._record_source_audit(result)

    def _persist_source_health(self, result: SourceResult) -> SourceSyncState:
        connection_id = self._ensure_source_connection(result.source_id, result.provider_id)
        previous = self.source_repository.get_sync_state(connection_id)
        success = result.state in self._SUCCESS_STATES
        not_attempted = result.state in {SourceState.OFFLINE, SourceState.PAUSED}
        collected_at = (
            result.snapshot.collected_at
            if result.snapshot is not None and success
            else previous.freshness.collected_at
            if previous is not None
            else None
        )
        if success and collected_at is None:
            collected_at = result.checked_at
        last_success_at = (
            result.last_success_at or collected_at
            if success
            else previous.last_success_at
            if previous is not None
            else result.last_success_at
        )
        if success:
            failure_count = 0
        elif not_attempted:
            failure_count = previous.failure_count if previous is not None else 0
        else:
            failure_count = (previous.failure_count if previous is not None else 0) + 1
        last_attempt_at = (
            previous.last_attempt_at
            if not_attempted and previous is not None
            else None
            if not_attempted
            else result.checked_at
        )
        backoff_until = (
            None if success else previous.backoff_until if previous is not None else None
        )
        state = SourceSyncState(
            connection_id=connection_id,
            freshness=Freshness(
                state=result.state.value,
                collected_at=collected_at,
                safe_message=safe_state_message(result.state),
            ),
            last_attempt_at=last_attempt_at,
            last_success_at=last_success_at,
            failure_count=failure_count,
            backoff_until=backoff_until,
        )
        return self.source_repository.save_sync_state(state)

    def _ensure_source_connection(self, source_id: str, provider_id: str) -> str:
        existing = self.source_repository.get(source_id)
        if existing is not None:
            if existing.provider_id != provider_id:
                raise ValueError("source identity changed for persisted Hub connection")
            return existing.connection_id
        display_name = provider_id
        with suppress(KeyError):
            display_name = self.registry.get(source_id).definition.display_name
        now = datetime.now(UTC)
        connection = SourceConnection(
            connection_id=source_id,
            provider_id=provider_id,
            account_label=display_name,
            created_at=now,
            updated_at=now,
        )
        self.source_repository.save(connection)
        return connection.connection_id

    def _enqueue_source_failure(self, result: SourceResult) -> InboxItem:
        definition = None
        with suppress(KeyError):
            definition = self.registry.get(result.source_id).definition
        display_name = definition.display_name if definition is not None else result.provider_id
        item = InboxItem(
            kind="source_failure",
            title="Source needs attention",
            safe_summary="A source refresh needs attention.",
            reason=safe_state_message(result.state),
            source=SourceRef(
                provider_id=result.provider_id,
                connection_id=result.source_id,
                display_name=display_name,
            ),
            created_at=result.checked_at,
            severity="attention",
            navigation_target=f"hub://sources/{result.source_id}",
            deduplication_key=f"source_failure:{result.source_id}",
            metadata={"state": result.state.value, "provider_id": result.provider_id},
        )
        return self.inbox_repository.add(item)

    def _record_source_audit(self, result: SourceResult) -> AuditEvent:
        if result.state in self._SUCCESS_STATES:
            outcome = "succeeded"
        elif result.state in {SourceState.OFFLINE, SourceState.PAUSED}:
            outcome = "skipped"
        else:
            outcome = "failed"
        event = AuditEvent(
            event_type="source.refresh",
            source_type=result.provider_id,
            source_id=result.source_id,
            outcome=outcome,
            occurred_at=result.checked_at,
            metadata={
                "duration_ms": round(result.duration_ms, 3),
                "item_count": result.item_count,
                "state": result.state.value,
            },
        )
        return self.audit_repository.append(event)

    def _result_from_persisted_state(
        self,
        source_id: str,
        state: SourceSyncState,
    ) -> SourceResult:
        connection = self.source_repository.get(source_id)
        provider_id = connection.provider_id if connection is not None else source_id
        display_name = connection.account_label if connection is not None else provider_id
        try:
            source_state = SourceState(state.freshness.state)
        except ValueError:
            source_state = SourceState.ERROR
        checked_at = state.last_attempt_at or state.last_success_at or state.freshness.collected_at
        checked_at = checked_at or datetime.now(UTC)
        return SourceResult(
            source_id=source_id,
            provider_id=provider_id,
            display_name=display_name,
            state=source_state,
            checked_at=checked_at,
            last_success_at=state.last_success_at,
            safe_message=safe_state_message(source_state),
        )

    def _audit_task_change(self, event_type: str, task: HubTask) -> None:
        with suppress(Exception):
            self.audit_repository.append(
                AuditEvent(
                    event_type=event_type,
                    source_type="local_tasks",
                    source_id=str(task.task_id),
                    outcome="succeeded",
                    metadata={
                        "state": task.state,
                        "priority": task.priority,
                        "has_due": task.due_at is not None,
                        "recurring": task.recurrence is not None,
                    },
                )
            )

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Personal Hub controller is closed")


def _container_values(
    value: HubContainerLike | HubSettings | HubDatabase | None,
) -> tuple[HubSettings | None, HubDatabase | None]:
    if value is None:
        return None, None
    if isinstance(value, HubSettings):
        return value, None
    if isinstance(value, HubDatabase):
        return None, value
    selected_settings = getattr(value, "settings", None)
    selected_database = getattr(value, "database", None)
    if not isinstance(selected_settings, HubSettings) or not isinstance(
        selected_database, HubDatabase
    ):
        raise TypeError("container must expose HubSettings settings and HubDatabase database")
    return selected_settings, selected_database


def _load_controller_settings(
    repository: SettingsRepository,
    *,
    defaults: HubSettings,
    database_path: Path,
) -> HubSettings:
    loaded = repository.load_settings(defaults=defaults)
    if _same_path(loaded.database_path, database_path):
        return loaded
    # A restored/copied database may contain settings from its original directory.  Keep
    # the active database location authoritative while restoring every other safe setting.
    values = cast(dict[str, Any], loaded.model_dump())
    values["data_dir"] = database_path.parent
    values["database_name"] = database_path.name
    return HubSettings.model_validate(values)


def _set_service_network_paused_getter(
    service: object,
    getter: Callable[[], bool],
) -> None:
    setter = getattr(service, "set_network_paused_getter", None)
    if callable(setter):
        setter(getter)


def _default_backup_path(settings: HubSettings) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    destination = settings.backups_dir / f"personal_hub-{stamp}.sqlite.gz"
    suffix = 1
    while destination.exists():
        destination = settings.backups_dir / f"personal_hub-{stamp}-{suffix}.sqlite.gz"
        suffix += 1
    return destination


def _same_path(first: Path | str, second: Path | str) -> bool:
    """Compare paths after normalizing Windows aliases and existing symlinks."""

    try:
        first_resolved = Path(first).expanduser().resolve(strict=False)
        second_resolved = Path(second).expanduser().resolve(strict=False)
    except (OSError, RuntimeError):
        first_resolved = Path(os.path.abspath(os.fspath(first)))
        second_resolved = Path(os.path.abspath(os.fspath(second)))
    return os.path.normcase(os.path.normpath(os.fspath(first_resolved))) == os.path.normcase(
        os.path.normpath(os.fspath(second_resolved))
    )


def _has_running_loop() -> bool:
    with suppress(RuntimeError):
        asyncio.get_running_loop()
        return True
    return False


def _calendar_selection_key(source_id: str, calendar_id: str) -> str:
    """Return the persisted, account-scoped identity used by calendar views."""

    return f"{source_id}/{calendar_id}"


def _calendar_selection_matches(
    source_id: str,
    calendar_id: str,
    selected: set[str],
) -> bool:
    """Honor source-level ``*`` selections as well as exact calendar keys."""

    aliases = (
        (source_id, LOCAL_IMPORT_PROVIDER_ID)
        if source_id == LOCAL_IMPORT_SOURCE_ID
        else (source_id,)
    )
    return any(
        _calendar_selection_key(alias, calendar_id) in selected
        or _calendar_selection_key(alias, "*") in selected
        or alias in selected
        for alias in aliases
    )


def _feed_source_result(result: FeedResult) -> SourceResult:
    return SourceResult(
        source_id=f"feed.{result.subscription_id.hex}",
        provider_id="rss",
        display_name="News feed",
        state=SourceState(result.state),
        checked_at=result.checked_at,
        snapshot=None,
        last_success_at=result.last_success_at,
        item_count=result.item_count,
        duration_ms=result.duration_ms,
        safe_message=safe_state_message(SourceState(result.state)),
    )


def _normalize_import_format(value: ImportFormat | str) -> ImportFormat:
    if not isinstance(value, str):
        raise TypeError("import format must be text")
    normalized = value.strip().casefold()
    if normalized in {"text", "txt", "list"}:
        return "text"
    if normalized == "csv":
        return "csv"
    raise ValueError("import format must be csv or text")


def _read_import_source(source: str | Path) -> tuple[str, str | None]:
    if isinstance(source, Path):
        return read_import_file(source), source.stem
    if not isinstance(source, str):
        raise TypeError("import source must be text or a file path")
    # Accept a path string for headless callers while avoiding filesystem
    # probing for ordinary multi-line CSV/text content.
    if "\n" not in source and "\r" not in source and len(source) <= 4_096:
        with suppress(OSError, ValueError):
            selected = Path(source)
            if selected.is_file():
                return read_import_file(selected), selected.stem
    return source, None


def _import_issue(row_number: int, message: str) -> ImportIssue:
    return ImportIssue(row_number=max(1, int(row_number)), message=message)


def _utc_sync_time(value: datetime | None) -> datetime:
    timestamp = value or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("sync timestamp must be timezone-aware")
    return timestamp.astimezone(UTC)


__all__ = ["HubContainerLike", "HubController"]
