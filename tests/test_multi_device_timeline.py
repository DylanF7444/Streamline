"""Source attribution, concurrency, fair bounds and daily-only precision."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.screen_time.repository import bounds
from personal_hub.screen_time.timeline import device_timeline
from personal_hub.storage.database import HubHistorySyncRow
from personal_hub.sync.history import identity

PEER = "a" * 32


@pytest.fixture
def hub(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        yield container.controller


def save_pc(hub, *, source=None, website=False, start=None, minutes=30, name=None):
    start = start or datetime(2026, 11, 1, 12, tzinfo=UTC)
    values = {"start": start, "end": start + timedelta(minutes=minutes)}
    record = (
        BrowserTimeSession(browser="brave", domain=name or "github.com", **values)
        if website
        else ScreenTimeSession(app=name or "code.exe", **values)
    )
    (hub.browser_time_repository if website else hub.screen_time_repository).save(record)
    if source:
        collection = "site_usage" if website else "app_usage"
        with hub.database.session() as session:
            session.get(
                HubHistorySyncRow, (collection, identity(collection, [str(record.session_id)]))
            ).origin = source
    return record


def test_simultaneous_identical_apps_keep_both_devices_and_filter(hub):
    local = hub.sync_service.device_id()
    save_pc(hub)
    save_pc(hub, source=PEER)
    save_pc(hub, source=PEER, website=True)
    projection = device_timeline(hub, date(2026, 11, 1), "UTC")
    assert set(projection.devices) == {local, PEER}
    assert len(projection.intervals) == 3
    assert {record.device_id for record in projection.intervals if record.kind == "Apps"} == {
        local,
        PEER,
    }
    assert len({record.key for record in projection.intervals}) == 3
    assert all(record.start == projection.intervals[0].start for record in projection.intervals)
    selected = device_timeline(hub, date(2026, 11, 1), "UTC", device_id=PEER)
    assert len(selected.intervals) == 2
    assert all(record.device_id == PEER for record in selected.intervals)
    assert set(selected.devices) == {local, PEER}  # Complete selector discovery.


def test_deleted_records_are_omitted_and_legacy_ownership_is_local(hub):
    legacy = save_pc(hub, name="legacy.exe")
    removed = save_pc(hub, name="deleted.exe", source=PEER)
    with hub.database.session() as session:
        session.delete(
            session.get(
                HubHistorySyncRow, ("app_usage", identity("app_usage", [str(legacy.session_id)]))
            )
        )
        session.get(
            HubHistorySyncRow, ("app_usage", identity("app_usage", [str(removed.session_id)]))
        ).deleted = True
    projection = device_timeline(hub, date(2026, 11, 1), "UTC")
    assert [record.identity for record in projection.intervals] == ["legacy.exe"]
    assert projection.intervals[0].device_id == hub.sync_service.device_id()
    assert PEER not in projection.devices


def test_per_device_paging_and_global_cap_are_fair(hub, monkeypatch):
    from personal_hub.screen_time import timeline

    for index in range(5):
        save_pc(hub, start=datetime(2026, 11, 1, 12, index, tzinfo=UTC))
        save_pc(hub, source=PEER, start=datetime(2026, 11, 1, 12, index, tzinfo=UTC))
    first = device_timeline(hub, date(2026, 11, 1), "UTC", limit=1)
    assert len(first.intervals) == 2 and first.partial
    assert first.can_load_more
    assert len({record.device_id for record in first.intervals}) == 2
    assert len(device_timeline(hub, date(2026, 11, 1), "UTC", limit=10).intervals) == 10
    monkeypatch.setattr(timeline, "MAX_TIMELINE_RECORDS", 3)
    capped = device_timeline(hub, date(2026, 11, 1), "UTC", limit=2)
    assert len(capped.intervals) == 3 and capped.partial
    assert not capped.can_load_more
    assert len({record.device_id for record in capped.intervals}) == 2


@pytest.mark.parametrize("day,hours", [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)])
def test_device_intervals_clip_to_same_dst_day(hub, day, hours):
    lower, upper = bounds(day, day, "America/New_York")
    save_pc(hub, start=lower - timedelta(minutes=10), minutes=20)
    save_pc(hub, source=PEER, start=upper - timedelta(minutes=10), minutes=20)
    projection = device_timeline(hub, day, "America/New_York")
    assert projection.upper - projection.lower == timedelta(hours=hours)
    assert projection.intervals[0].start == lower
    assert projection.intervals[1].end == upper


def test_phone_daily_totals_remain_unpositioned_in_original_timezone(hub):
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
    )
    hub.phone_usage_repository.configure("phone", True)
    hub.phone_usage_repository.ingest(
        PhoneUsageBatch(
            source_id="phone",
            records=(
                PhoneUsage(
                    record_id=uuid4(),
                    day=date(2026, 11, 1),
                    timezone="Asia/Tokyo",
                    app="org.reader",
                    duration_millis=600_000,
                    revision=1,
                ),
            ),
        )
    )
    projection = device_timeline(hub, date(2026, 11, 1), "America/Chicago")
    assert not projection.intervals
    assert projection.daily_totals == (("phone", "Asia/Tokyo", 600, 1),)
    assert "phone" not in projection.devices


@pytest.mark.parametrize("limit", [0, 10_001])
def test_timeline_rejects_unbounded_page_sizes(hub, limit):
    with pytest.raises(ValueError):
        device_timeline(hub, date(2026, 11, 1), "UTC", limit=limit)
