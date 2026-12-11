"""Explicitly approved companion display queries and append-only mobile capture.

This boundary never refreshes a provider or exports credentials/configuration. Capture
receipts and their local records commit together; retries cannot resurrect deleted logs.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator
from sqlalchemy import func, select, text

from personal_hub.browser_time.contracts import BrowserTimeSettings
from personal_hub.logging.contracts import ActivityEntry, LogFilter, ReflectionEntry
from personal_hub.logging.repository import ReflectionRepository, save_activity
from personal_hub.metrics.contracts import Contract
from personal_hub.metrics.repository import mobile_permission_key
from personal_hub.screen_time.categories import usage_label
from personal_hub.screen_time.contracts import ScreenTimeSettings
from personal_hub.storage.database import HubSettingRow
from personal_hub.tasks.contracts import HubTask, TaskFilter

Section = Literal[
    "daily",
    "weekly",
    "tasks",
    "calendar",
    "inbox",
    "watches",
    "news",
    "messages",
    "sources",
    "activity",
    "reflections",
    "screen_time",
    "metrics",
    "places",
    "travel",
]
SECTIONS = tuple(Section.__args__)


class MobileQuery(Contract):
    section: Section
    start: date
    end: date
    search: str = Field(default="", max_length=240)
    offset: int = Field(default=0, ge=0, le=1_000_000)
    limit: int = Field(default=30, ge=1, le=50)

    @model_validator(mode="after")
    def bounds(self):
        if not 0 <= (self.end - self.start).days <= 30:
            raise ValueError("select at most 31 days")
        # All projections need an exclusive following day.
        try:
            self.end + timedelta(days=1)
        except OverflowError as error:
            raise ValueError("choose a date before the final supported day") from error
        return self


class MobileCapture(Contract):
    capture_id: UUID
    kind: Literal["task", "progress", "reflection"]
    title: str = Field(min_length=1, max_length=240)
    body: str = Field(default="", max_length=20_000)
    day: date
    occurred_at: datetime
    duration_minutes: int | None = Field(default=None, ge=1, le=525_600)

    @model_validator(mode="after")
    def consistent(self):
        if not self.title.strip() or self.occurred_at.utcoffset() is None:
            raise ValueError("a title and timezone are required")
        if self.kind != "progress" and self.duration_minutes is not None:
            raise ValueError("only progress has entered duration")
        return self


class MobileWorkspace:
    MAX_RECEIPTS = 100_000

    def __init__(self, controller):
        self.hub = controller
        self.lock = controller.metrics_repository.lock
        self.hidden = False

    def permissions(self, source_id):
        value = self.hub.settings_repository.get(mobile_permission_key(source_id), {})
        return {
            "read": value.get("read") is True,
            "capture": value.get("capture") is True,
        }

    def configure(self, source_id, *, read=False, capture=False):
        if type(read) is not bool or type(capture) is not bool:
            raise ValueError("choose explicit permissions")
        with self.lock:
            source = self.hub.metrics_repository.source(source_id)
            if source is None or source.revoked:
                raise ValueError("select an active registered source")
            self.hub.settings_repository.set(
                mobile_permission_key(source_id), {"read": read, "capture": capture}
            )

    def disable(self, source_id):
        with self.lock:
            self.hub.settings_repository.delete(mobile_permission_key(source_id))

    def _allowed(self, source_id, capability, allowed):
        source = self.hub.metrics_repository.source(source_id)
        if (
            not allowed()
            or self.hidden
            or self.hub.metrics_locked
            or self.hub.settings.privacy_masking
            or self.hub.network_refresh_paused
            or source is None
            or source.revoked
            or not self.permissions(source_id)[capability]
        ):
            raise PermissionError("companion access is not available")

    def query(self, source_id, query, *, allowed=lambda: True):
        query = MobileQuery.model_validate(query)
        with self.lock:
            self._allowed(source_id, "read", allowed)
            rows, limited = self._rows(query)
            if query.search:
                term = query.search.casefold()
                rows = [r for r in rows if term in (r["title"] + " " + r["detail"]).casefold()]
            page = rows[query.offset : query.offset + query.limit]
            # Worst-case UTF-8 remains bounded below the client's 256 KiB limit.
            while len(json.dumps(page).encode()) > 192 * 1024:
                page.pop()
            self._allowed(source_id, "read", allowed)
            next_offset = query.offset + len(page)
            return {
                "format": "personal-hub-mobile-v1",
                "section": query.section,
                "start": str(query.start),
                "end": str(query.end),
                "timezone": self.hub.settings.default_timezone,
                "fetched_at": datetime.now(UTC).isoformat(),
                "rows": page,
                "next_offset": next_offset,
                "has_more": next_offset < len(rows),
                "limited": limited,
            }

    def _rows(self, q):
        h = self.hub
        zone = h.settings.default_timezone
        start = datetime.combine(q.start, time.min, ZoneInfo(zone))
        end = datetime.combine(q.end + timedelta(days=1), time.min, ZoneInfo(zone))
        options = LogFilter(start=q.start, end=q.end, timezone=zone, limit=10_000)
        rows = []
        limited = False

        def add(identifier, title, detail="", source="Desktop", at=""):
            nonlocal limited
            detail = str(detail)
            parts = [detail[index : index + 6000] for index in range(0, len(detail), 6000)] or [""]
            for number, part in enumerate(parts, 1):
                if len(rows) >= 10_000:
                    limited = True
                    return
                multiple = len(parts) > 1
                rows.append(
                    {
                        "id": f"{identifier}#part{number}" if multiple else str(identifier),
                        "title": f"{str(title)[:200]} (part {number} of {len(parts)})"
                        if multiple
                        else str(title)[:240],
                        "detail": part,
                        "source": str(source)[:160],
                        "at": str(at)[:64],
                    }
                )

        if q.section in {"daily", "weekly"}:
            if q.section == "weekly":
                review = h.weekly_review(q.start)
                options = LogFilter(start=review.start, end=review.end, timezone=zone)
                add("week", f"Week of {review.start}", f"Through {review.end} · {zone}")
            facts = h.activity_summary(options)
            add(
                "facts",
                "Activity totals",
                f"Completed tasks: {facts['task_completion']}\nProgress entries: {facts['manual']}\nEntered minutes: {facts['durations'].get('entered', 0)}\nTimer minutes: {facts['durations'].get('timer', 0)}",
            )
            for day, facts_day in sorted(facts["daily"].items()):
                add(
                    day,
                    day,
                    f"Completed: {facts_day['task_completion']} · Progress: {facts_day['manual']}\nEntered minutes: {facts_day['durations'].get('entered', 0)} · Timer minutes: {facts_day['durations'].get('timer', 0)}",
                )
            first, last = options.start, options.end
            apps = h.screen_time_repository.summary(first, last, zone)
            sites = h.browser_time_repository.summary(first, last, zone)
            add(
                "usage",
                "Foreground time",
                f"Apps: {sum(apps.values()) / 3600:.2f} hours\nWebsites: {sum(sites.values()) / 3600:.2f} hours\nApp and website time overlap; do not add them.",
            )
            for d in h.metrics_repository.definitions():
                s = h.metrics_repository.summary(d.metric_id, first, last)
                add(
                    d.metric_id,
                    d.name,
                    f"{s.value if s.value is not None else 'No data'} {s.unit}\nSource: {s.source_id or 'No primary source'} · {s.count} records",
                )
        elif q.section == "tasks":
            lists = {str(item.list_id): item.name for item in h.list_task_lists()}
            items = h.list_tasks(TaskFilter(limit=10_000))
            limited = len(items) == 10_000
            for t in items:
                add(
                    t.task_id,
                    t.title,
                    f"{t.state} · {t.priority}\nDue: {t.due_at or 'Unscheduled'}\nList: {lists.get(str(t.list_id), 'None')} · Tags: {', '.join(t.tags)}\nTime setting: {t.time_mode} · Target: {t.target_minutes or 'None'} minutes\n{t.notes}",
                    at=t.updated_at,
                )
        elif q.section in {"activity", "reflections"}:
            items = (
                h.list_activity(options) if q.section == "activity" else h.list_reflections(options)
            )
            limited = len(items) == options.limit
            for item in items:
                if q.section == "activity":
                    add(
                        item.entry_id,
                        item.description,
                        f"{item.kind} · {item.duration_minutes or 'No'} minutes ({item.duration_source})\n{item.notes}",
                        at=item.occurred_at,
                    )
                else:
                    add(
                        item.reflection_id,
                        item.title or "Reflection",
                        item.body,
                        at=item.display_date,
                    )
        elif q.section == "calendar":
            for result in h.calendar_results():
                add(
                    "status:" + result.source_id,
                    "Calendar source",
                    f"{result.state} · cached provider data",
                    result.source_id,
                )
                if result.snapshot:
                    for event in result.snapshot.events:
                        if event.starts_at < end and event.ends_at > start:
                            add(
                                event.event_id,
                                event.title,
                                f"{event.starts_at.astimezone(ZoneInfo(zone))} — {event.ends_at.astimezone(ZoneInfo(zone))}\n{'All day' if event.all_day else ''}\n{event.location or ''}",
                                result.source_id,
                                event.starts_at,
                            )
            for event in h.list_imported_calendar_events(starts_at=start, ends_at=end):
                add(
                    event.event_id,
                    event.title,
                    f"{event.starts_at} — {event.ends_at}",
                    "Local calendar",
                    event.starts_at,
                )
            for task in h.list_tasks(TaskFilter(due_after=start, due_before=end, limit=10_000)):
                add(
                    task.task_id,
                    task.title,
                    f"Task · {task.state}\nDue: {task.due_at}",
                    "Local task",
                    task.due_at,
                )
        elif q.section == "inbox":
            items = h.list_inbox(limit=1000)
            limited = len(items) == 1000
            for item in items:
                add(
                    item.item_id,
                    item.title,
                    f"{item.state} · {item.severity}\n{item.safe_summary}\n{item.reason}",
                    at=item.created_at,
                )
        elif q.section == "watches":
            items = h.list_watches(limit=1000)
            limited = len(items) == 1000
            for w in items:
                observations = h.watch_observations(w.watch_id, limit=1)
                latest = observations[0] if observations else None
                add(
                    w.watch_id,
                    w.name,
                    f"{w.kind} · {'Enabled' if w.enabled else 'Paused'}\nCondition: {w.condition.kind}\nLatest: {latest.normalized_value if latest else 'Not checked'}",
                    at=latest.checked_at if latest else "",
                )
        elif q.section == "news":
            items = h.list_feed_entries(limit=1000)
            limited = len(items) == 1000
            for record in items:
                item = record.entry
                add(
                    item.entry_id,
                    item.title,
                    f"{record.state}\n{item.summary_text or ''}",
                    "News",
                    item.published_at or item.first_seen_at,
                )
        elif q.section == "messages":
            items = h.list_message_summaries(limit=1000, include_spam=False)
            limited = len(items) == 1000
            for item in items:
                add(
                    item.message_id,
                    item.title,
                    f"{item.sender}\n{'Unread' if item.unread else 'Read'} · {item.category}\n{item.preview or ''}",
                    item.provider,
                    item.received_at,
                )
        elif q.section == "sources":
            for item in h.list_source_sync_states():
                add(
                    item.connection_id,
                    item.connection_id,
                    f"{item.freshness.state}\nLast success: {item.last_success_at or 'Never'}",
                )
        elif q.section == "screen_time":
            for source, repository in (
                ("Desktop apps", h.screen_time_repository),
                ("Desktop websites", h.browser_time_repository),
            ):
                values = repository.summary(q.start, q.end, zone)
                website = source == "Desktop websites"
                settings_type = BrowserTimeSettings if website else ScreenTimeSettings
                key = "browser_time.settings" if website else "screen_time.settings"
                rules = settings_type.model_validate(h.settings_repository.get(key, {})).rules
                for name, seconds in sorted(values.items(), key=lambda pair: (-pair[1], pair[0])):
                    display, category = usage_label(name, rules, website=website)
                    add(
                        source + ":" + name,
                        display,
                        f"{seconds / 60:.1f} minutes · {category}\n{name}",
                        source,
                    )
        elif q.section == "metrics":
            for d in h.metrics_repository.definitions():
                s = h.metrics_repository.summary(d.metric_id, q.start, q.end)
                add(
                    d.metric_id,
                    d.name,
                    f"{s.value if s.value is not None else 'No data'} {s.unit}\nPrimary: {s.source_id or 'None'} · {s.count} records",
                )
            items = h.metrics_repository.records(start=q.start, end=q.end, limit=10_000)
            limited = len(items) == 10_000
            for source, record in items:
                add(
                    source + ":" + record.record_id,
                    record.metric_id,
                    f"{record.value} {record.unit}\n{record.start} — {record.end or ''}\nReporting day: {record.reporting_date or ''}",
                    source,
                    record.start,
                )
        elif q.section == "places":
            places = h.list_places()
            visits = h.list_visits()
            for p in places:
                days = [
                    str(v.visited_on)
                    for v in visits
                    if v.place_id == p.place_id and q.start <= v.visited_on <= q.end
                ]
                add(
                    p.place_id,
                    p.name,
                    f"{p.category} · {'Favorite' if p.favorite else ''}\n{p.latitude}, {p.longitude}\n{p.notes}\nVisits in range: {', '.join(days)}",
                )
        elif q.section == "travel":
            for source in h.metrics_repository.sources():
                samples = h.location_repository.records(source.source_id, start, end, limit=1000)
                limited |= len(samples) == 1000
                for sample in samples:
                    add(
                        sample.record_id,
                        "Travel sample",
                        f"{sample.latitude}, {sample.longitude}\nAccuracy: {sample.accuracy_m} m",
                        source.name,
                        sample.recorded_at,
                    )
        return rows, limited

    def capture(self, source_id, capture, *, allowed=lambda: True):
        capture = MobileCapture.model_validate(capture)
        identifier = uuid5(NAMESPACE_URL, f"personal-hub-mobile:{source_id}:{capture.capture_id}")
        key = "mobile.receipt." + identifier.hex
        digest = hashlib.sha256(capture.model_dump_json().encode()).hexdigest()
        now = datetime.now(UTC)
        if capture.occurred_at > now + timedelta(minutes=5):
            raise ValueError("phone clock is ahead")
        source = self.hub.metrics_repository.source(source_id)
        source_label = (
            f"Android companion · {source.name} · ID {source_id[:12]}"
            if source is not None
            else "Android companion"
        )
        with self.lock, self.hub.database.session() as session:
            # Serialize against desktop writers as well as other companion requests.
            session.execute(text("BEGIN IMMEDIATE"))
            self._allowed(source_id, "capture", allowed)
            receipt = session.get(HubSettingRow, key)
            if receipt:
                if json.loads(receipt.value_json) != digest:
                    raise ValueError("capture identity conflict")
                return {
                    "capture_id": str(capture.capture_id),
                    "state": "saved",
                    "record_id": str(identifier),
                }
            count = session.scalar(
                select(func.count())
                .select_from(HubSettingRow)
                .where(HubSettingRow.key.startswith("mobile.receipt."))
            )
            if count >= self.MAX_RECEIPTS:
                raise ValueError("capture receipt limit reached")
            if capture.kind == "task":
                task = HubTask(
                    task_id=identifier,
                    title=capture.title,
                    notes=capture.body,
                    source_label=source_label,
                    timezone=self.hub.settings.default_timezone,
                    created_at=now,
                    updated_at=now,
                    due_at=datetime.combine(
                        capture.day, time.min, ZoneInfo(self.hub.settings.default_timezone)
                    ),
                    due_is_all_day=True,
                )
                self.hub.task_repository._save_in_session(
                    session,
                    task,
                    stamp_origin_device=False,
                )
            elif capture.kind == "progress":
                save_activity(
                    session,
                    ActivityEntry(
                        entry_id=identifier,
                        description=capture.title,
                        notes=capture.body,
                        source_label=source_label,
                        duration_minutes=capture.duration_minutes,
                        occurred_at=capture.occurred_at,
                        created_at=now,
                        updated_at=now,
                    ),
                )
            else:
                ReflectionRepository.save_in_session(
                    session,
                    ReflectionEntry(
                        reflection_id=identifier,
                        title=capture.title,
                        body=capture.body,
                        display_date=capture.day,
                        created_at=now,
                        updated_at=now,
                    ),
                )
            session.add(HubSettingRow(key=key, value_json=json.dumps(digest)))
            self._allowed(source_id, "capture", allowed)
        return {
            "capture_id": str(capture.capture_id),
            "state": "saved",
            "record_id": str(identifier),
        }
