"""Offline companion integration, privacy and durable retry regression coverage."""

import json
import ssl
import urllib.error
import urllib.request
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.calendar.contracts import CalendarEvent, CalendarSnapshot
from personal_hub.config import HubSettings
from personal_hub.contracts import (
    Freshness,
    InboxItem,
    SourceConnection,
    SourceRef,
    SourceSyncState,
)
from personal_hub.feeds.contracts import FeedEntry
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.logging.contracts import ReflectionEntry
from personal_hub.messages.contracts import MessageQuery, MessageSourceConfig, MessageSummary
from personal_hub.metrics.contracts import Measurement, MeasurementBatch, MetricSource
from personal_hub.mobile import SECTIONS, MobileCapture, MobileQuery
from personal_hub.places.contracts import Place, Visit
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.storage.secrets import DeterministicTestCipher, HubSecretVault


@pytest.fixture
def mobile(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        hub.metrics_receiver.vault = HubSecretVault(
            container.settings, cipher=DeterministicTestCipher()
        )
        yield hub, hub.mobile_workspace


def query(section="daily", **fields):
    return {"section": section, "start": "2026-11-30", "end": "2026-11-30", **fields}


def capture(kind="progress", **fields):
    return {
        "capture_id": str(uuid4()),
        "kind": kind,
        "title": "Phone work",
        "body": "Private writing",
        "day": "2026-11-30",
        "occurred_at": "2026-11-29T12:00:00Z",
        **fields,
    }


@pytest.mark.parametrize("section", SECTIONS)
def test_every_section_is_valid_offline_and_bounded(mobile, section):
    hub, workspace = mobile
    workspace.configure("phone", read=True)
    result = workspace.query("phone", query(section))
    assert result["section"] == section
    assert result["next_offset"] == len(result["rows"])
    assert len(json.dumps(result).encode()) < 256 * 1024
    assert "credential" not in json.dumps(result)


def test_populated_domain_contracts_are_projected_without_provider_calls(mobile):
    hub, workspace = mobile
    workspace.configure("phone", read=True)
    at = datetime(2026, 11, 30, 12, tzinfo=UTC)
    source = SourceRef(provider_id="google", display_name="Test calendar")

    class CachedCalendar:
        source_id = "test-cal"
        provider_id = "google"

        async def list_events(self, query):
            raise AssertionError("mobile review must not call providers")

    hub.calendar_service.register(CachedCalendar())
    hub.calendar_service.seed_relay_snapshot(
        CalendarSnapshot(
            source_id="test-cal",
            provider_id="google",
            collected_at=at,
            events=(
                CalendarEvent(
                    event_id="event",
                    calendar_id="cal",
                    title="Provider event",
                    starts_at=at,
                    ends_at=at + timedelta(hours=1),
                    source=source,
                ),
            ),
        )
    )
    hub.create_calendar_item(title="Local event", starts_at=at, ends_at=at + timedelta(hours=1))
    sub = hub.create_feed_subscription(title="Synthetic news", feed_url="https://example.test/feed")
    hub.feed_entry_repository.add(
        FeedEntry(
            entry_id="news",
            subscription_id=sub.subscription_id,
            title="News entry",
            url="https://example.test/item",
            summary_text="News text",
            first_seen_at=at,
        ),
        seen_at=at,
    )
    hub.inbox_repository.add(
        InboxItem(
            title="Alert entry",
            kind="alert",
            safe_summary="Alert text",
            reason="Synthetic reason",
            navigation_target="Inbox",
        )
    )
    hub.source_repository.save(
        SourceConnection(connection_id="test-source", provider_id="rss", account_label="Synthetic")
    )
    hub.source_repository.save_sync_state(
        SourceSyncState(
            connection_id="test-source", freshness=Freshness(state="ready"), last_success_at=at
        )
    )
    message_source = MessageSourceConfig(
        source_id="test-messages",
        provider="gmail",
        account_id="test-account",
        query=MessageQuery(folders=("INBOX",)),
    )
    hub.message_repository.add_source(message_source)
    hub.message_repository.upsert_summaries(
        message_source,
        (
            MessageSummary(
                source_id=message_source.source_id,
                message_id="message-1",
                provider="gmail",
                account_id="test-account",
                sender="Synthetic sender",
                title="Message entry",
                preview="Preview only",
                received_at=at,
                unread=True,
            ),
        ),
        retained_at=at,
    )
    hub.screen_time_repository.save(
        ScreenTimeSession(app="editor.exe", start=at, end=at + timedelta(minutes=10))
    )
    hub.metrics_repository.ingest(
        MeasurementBatch(
            source_id="phone",
            records=(
                Measurement(
                    record_id="steps:UTC:2026-11-30",
                    metric_id="steps",
                    revision=1,
                    value=123,
                    unit="count",
                    start=at.replace(hour=0),
                    end=at.replace(hour=0) + timedelta(days=1),
                    timezone="UTC",
                    reporting_date=at.date(),
                ),
            ),
        )
    )
    place = hub.save_place(Place(name="Library", latitude=41, longitude=-87))
    hub.log_visit(Visit(place_id=place.place_id, visited_on=at.date()))
    hub.location_repository.configure("phone", enabled=True)
    hub.location_repository.ingest(
        LocationBatch(
            source_id="phone",
            records=(
                LocationSample(
                    record_id=uuid4(),
                    session_id=uuid4(),
                    recorded_at=at - timedelta(days=1),
                    latitude=41,
                    longitude=-87,
                    accuracy_m=10,
                    timezone="UTC",
                ),
            ),
        )
    )
    expected = {
        "calendar": "Provider event",
        "news": "News entry",
        "inbox": "Alert entry",
        "sources": "test-source",
        "messages": "Message entry",
        "screen_time": "editor.exe",
        "metrics": "steps",
        "places": "Library",
    }
    for section, title in expected.items():
        result = workspace.query("phone", query(section))
        assert title in {row["title"] for row in result["rows"]}, section
    travel = workspace.query("phone", query("travel", start="2026-11-29"))
    assert travel["rows"][0]["title"] == "Travel sample"
    assert (
        "Visits in range: 2026-11-30"
        in workspace.query("phone", query("places"))["rows"][0]["detail"]
    )


def test_permissions_are_separate_and_lock_privacy_pause_gate_every_operation(mobile):
    hub, workspace = mobile
    with pytest.raises(PermissionError):
        workspace.query("phone", query())
    workspace.configure("phone", read=True)
    with pytest.raises(PermissionError):
        workspace.capture("phone", capture())
    workspace.configure("phone", read=True, capture=True)
    for field in ("metrics_locked", "network_refresh_paused", "privacy_masking"):
        if field == "privacy_masking":
            hub.update_settings(privacy_masking=True)
        elif field == "network_refresh_paused":
            hub.set_network_paused(True)
        else:
            hub.metrics_locked = True
        with pytest.raises(PermissionError):
            workspace.query("phone", query())
        with pytest.raises(PermissionError):
            workspace.capture("phone", capture())
        if field == "privacy_masking":
            hub.update_settings(privacy_masking=False)
        elif field == "network_refresh_paused":
            hub.set_network_paused(False)
        else:
            hub.metrics_locked = False


@pytest.mark.parametrize("kind", ["task", "progress", "reflection"])
def test_capture_receipt_survives_deletion_and_restart(mobile, kind):
    hub, workspace = mobile
    workspace.configure("phone", capture=True)
    payload = capture(kind)
    result = workspace.capture("phone", payload)
    assert workspace.capture("phone", payload) == result
    record_id = result["record_id"]
    repo = {
        "task": hub.task_repository,
        "progress": hub.activity_repository,
        "reflection": hub.reflection_repository,
    }[kind]
    assert repo.get(record_id)
    repo.delete(record_id)
    assert workspace.capture("phone", payload) == result
    assert repo.get(record_id) is None
    with pytest.raises(ValueError):
        workspace.capture("phone", {**payload, "body": "Changed payload"})
    settings = hub.settings
    hub.close()
    with build_hub_container(settings) as reopened:
        assert reopened.controller.mobile_workspace.capture("phone", payload) == result
        assert reopened.controller.mobile_workspace.permissions("phone")["capture"]


def test_mobile_records_project_on_desktop_and_pagination_search_work(mobile):
    hub, workspace = mobile
    workspace.configure("phone", read=True, capture=True)
    for i in range(5):
        workspace.capture("phone", capture("task", title=f"Mobile {i}"))
    one = workspace.query("phone", query("tasks", limit=2))
    two = workspace.query("phone", query("tasks", limit=2, offset=one["next_offset"]))
    assert len(one["rows"]) == 2 and one["has_more"]
    assert {r["id"] for r in one["rows"]}.isdisjoint(r["id"] for r in two["rows"])
    assert len(workspace.query("phone", query("tasks", search="Mobile 4"))["rows"]) == 1
    workspace.capture("phone", capture("reflection", title="Phone reflection"))
    assert hub.list_reflections()[0].title == "Phone reflection"
    workspace.capture("phone", capture("progress", duration_minutes=25))
    assert hub.list_activity()[0].duration_minutes == 25


def test_pause_during_capture_rolls_back_record_and_receipt(mobile):
    hub, workspace = mobile
    workspace.configure("phone", capture=True)
    calls = 0

    def allowed():
        nonlocal calls
        calls += 1
        return calls < 2

    payload = capture()
    with pytest.raises(PermissionError):
        workspace.capture("phone", payload, allowed=allowed)
    assert hub.list_activity() == []
    assert workspace.capture("phone", payload)["state"] == "saved"


def test_unicode_text_and_full_facts_remain_bounded(mobile):
    hub, workspace = mobile
    workspace.configure("phone", read=True)
    for _ in range(40):
        hub.save_reflection(
            ReflectionEntry(display_date=date(2026, 11, 30), title="Long", body="💚" * 20_000)
        )
    result = workspace.query("phone", query("reflections", limit=50))
    assert len(json.dumps(result).encode()) < 256 * 1024
    assert result["has_more"]
    assert "part 1 of 4" in result["rows"][0]["title"]


def test_long_reflection_is_available_in_full_across_bounded_pages(mobile):
    hub, workspace = mobile
    workspace.configure("phone", read=True)
    body = "💚" * 20_000
    hub.save_reflection(
        ReflectionEntry(display_date=date(2026, 11, 30), title="Long writing", body=body)
    )
    offset = 0
    parts = []
    while True:
        page = workspace.query("phone", query("reflections", offset=offset))
        assert len(json.dumps(page).encode()) < 256 * 1024
        parts.extend(row["detail"] for row in page["rows"])
        if not page["has_more"]:
            break
        assert page["next_offset"] > offset
        offset = page["next_offset"]
    assert "".join(parts) == body


@pytest.mark.parametrize(
    "fields",
    [
        {"section": "secrets"},
        {"end": "2027-12-30"},
        {"start": "2026-12-01"},
        {"limit": 51},
        {"offset": -1},
        {"token": "secret"},
    ],
)
def test_query_schema_rejects_invalid_or_unapproved_fields(fields):
    with pytest.raises(ValueError):
        MobileQuery.model_validate(query(**fields))


def test_capture_schema_clock_limits_and_unknown_fields(mobile):
    _, workspace = mobile
    workspace.configure("phone", capture=True)
    for fields in (
        {"occurred_at": "2026-11-30T00:00:00"},
        {"duration_minutes": 0},
        {"kind": "delete"},
        {"title": " "},
        {"credential": "secret"},
    ):
        with pytest.raises(ValueError):
            MobileCapture.model_validate(capture(**fields))
    with pytest.raises(ValueError):
        workspace.capture(
            "phone", capture(occurred_at=(datetime.now(UTC) + timedelta(days=1)).isoformat())
        )


def test_authenticated_tls_api_repair_resets_approval_and_metrics_still_work(mobile):
    hub, workspace = mobile
    receiver = hub.metrics_receiver
    receiver.start("127.0.0.1", 0)

    def post(path, payload, credential=None):
        headers = {"Content-Type": "application/json", "X-Hub-Source": "phone"}
        if credential:
            headers["Authorization"] = "Bearer " + credential
        req = urllib.request.Request(
            f"https://127.0.0.1:{receiver.port}{path}",
            data=json.dumps(payload).encode(),
            headers=headers,
        )
        with urllib.request.urlopen(
            req, context=ssl._create_unverified_context(), timeout=5
        ) as response:
            return json.load(response)

    def pair():
        value = json.loads(receiver.enrollment("phone"))
        return post("/v1/pair", {key: value[key] for key in ("source_id", "token")})["credential"]

    with pytest.raises(urllib.error.HTTPError) as error:
        post("/v1/mobile/query", query())
    assert error.value.code == 401
    credential = pair()
    with pytest.raises(urllib.error.HTTPError) as error:
        post("/v1/mobile/query", query(), credential)
    assert error.value.code == 403
    workspace.configure("phone", read=True, capture=True)
    assert post("/v1/mobile/query", query(), credential)["format"] == "personal-hub-mobile-v1"
    assert post("/v1/mobile/capture", capture(), credential)["state"] == "saved"
    batch = MeasurementBatch(source_id="phone", records=()).model_dump(mode="json")
    assert post("/v1/measurements/batches", batch, credential)["accepted"] == 0
    credential = pair()
    assert not workspace.permissions("phone")["read"]
    workspace.configure("phone", read=True)
    receiver.revoke("phone")
    assert not workspace.permissions("phone")["read"]
    with pytest.raises(urllib.error.HTTPError) as error:
        post("/v1/mobile/query", query(), credential)
    assert error.value.code == 401
