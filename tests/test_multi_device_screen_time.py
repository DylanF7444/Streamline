"""Complete cross-device totals stay consistent with bounded, attributed history."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from test_multi_device_timeline import PEER, hub, save_pc  # noqa: F401

from personal_hub.metrics.contracts import MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch
from personal_hub.screen_time.repository import bounds
from personal_hub.screen_time.review import device_usage_summary, usage_devices
from personal_hub.screen_time.timeline import device_timeline
from personal_hub.storage.database import HubHistorySyncRow
from personal_hub.sync.history import identity


@pytest.mark.parametrize("website", [False, True])
def test_complete_totals_match_device_history_and_keep_concurrent_time(hub, website):  # noqa: F811
    local = hub.sync_service.device_id()
    for source in (local, PEER):
        for offset in range(3):
            save_pc(
                hub,
                source=source,
                website=website,
                start=datetime(2026, 11, 1, 12, offset, tzinfo=UTC),
                minutes=1,
            )
    day = date(2026, 11, 1)
    totals = device_usage_summary(hub, day, day, "UTC", website=website)
    assert {total.device_id: total.seconds for total in totals} == {local: 180, PEER: 180}
    assert sum(total.seconds for total in totals) == 360
    selected = device_usage_summary(hub, day, day, "UTC", website=website, device_id=PEER)
    assert len(selected) == 1 and selected[0].seconds == 180
    projection = device_timeline(
        hub, day, "UTC", start_day=day, limit=1, kind="Websites" if website else "Apps"
    )
    assert len(projection.intervals) == 2 and projection.partial
    assert {record.device_id for record in projection.intervals} == {local, PEER}


@pytest.mark.parametrize("website", [False, True])
def test_deleted_and_legacy_records_have_consistent_source_discovery(hub, website):  # noqa: F811
    collection = "site_usage" if website else "app_usage"
    legacy = save_pc(hub, website=website)
    removed = save_pc(hub, website=website, source=PEER)
    with hub.database.session() as session:
        session.delete(
            session.get(
                HubHistorySyncRow, (collection, identity(collection, [str(legacy.session_id)]))
            )
        )
        session.get(
            HubHistorySyncRow, (collection, identity(collection, [str(removed.session_id)]))
        ).deleted = True
    day = date(2026, 11, 1)
    totals = device_usage_summary(hub, day, day, "UTC", website=website)
    assert len(totals) == 1 and totals[0].seconds == 1800
    assert totals[0].device_id == hub.sync_service.device_id()
    assert usage_devices(hub) == (hub.sync_service.device_id(),)


@pytest.mark.parametrize("day", [date(2026, 3, 8), date(2026, 11, 1)])
def test_cross_midnight_dst_range_clipping_matches_timeline(hub, day):  # noqa: F811
    lower, upper = bounds(day, day, "America/Chicago")
    save_pc(hub, start=lower - timedelta(minutes=10), minutes=20)
    save_pc(hub, source=PEER, start=upper - timedelta(minutes=10), minutes=20)
    totals = device_usage_summary(hub, day, day, "America/Chicago")
    assert [total.seconds for total in totals] == [600, 600]
    projection = device_timeline(hub, day, "America/Chicago", start_day=day, kind="Apps")
    assert (
        sum((record.end - record.start).total_seconds() for record in projection.intervals) == 1200
    )


def test_phone_daily_summary_is_complete_source_dated_and_suppression_aware(hub):  # noqa: F811
    hub.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
    )
    hub.phone_usage_repository.configure("phone", True)
    day = date(2026, 11, 1)
    hub.phone_usage_repository.ingest(
        PhoneUsageBatch(
            source_id="phone",
            records=tuple(
                PhoneUsage(
                    record_id=uuid4(),
                    day=stamp,
                    timezone=zone,
                    app="org.reader",
                    duration_millis=600_000,
                    revision=1,
                )
                for stamp, zone in ((day, "Asia/Tokyo"), (day + timedelta(days=1), "UTC"))
            ),
        )
    )
    totals = device_usage_summary(hub, day, day + timedelta(days=1), "America/Chicago")
    assert len(totals) == 2 and sum(total.seconds for total in totals) == 1200
    assert {total.timezone for total in totals} == {"Asia/Tokyo", "UTC"}
    assert all(total.daily_only for total in totals)
    assert device_usage_summary(hub, day, day, "UTC")[0].seconds == 600
    assert not device_usage_summary(hub, day, day, "UTC", website=True, device_id="phone")
    assert not device_timeline(hub, day, "UTC", start_day=day, kind="Apps").intervals
    hub.phone_usage_repository.delete(day, day + timedelta(days=1), apply=True)
    assert not device_usage_summary(hub, day, day + timedelta(days=1), "UTC")
    assert "phone" not in usage_devices(hub)


def test_range_history_includes_both_days_and_filters_kind_and_source(hub):  # noqa: F811
    first = date(2026, 11, 1)
    last = first + timedelta(days=1)
    for day in (first, last):
        for website in (False, True):
            save_pc(
                hub,
                start=datetime(day.year, day.month, day.day, 12, tzinfo=UTC),
                source=PEER,
                website=website,
            )
    result = device_timeline(hub, last, "UTC", start_day=first, kind="Websites", device_id=PEER)
    assert len(result.intervals) == 2
    assert {record.kind for record in result.intervals} == {"Websites"}
    assert all(record.device_id == PEER for record in result.intervals)
