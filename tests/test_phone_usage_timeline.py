"""Exact phone usage stays bounded, source attributed and independent of totals."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch, PhoneUsageInterval
from personal_hub.screen_time.timeline import device_timeline


@pytest.fixture
def hub(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        hub.phone_usage_repository.configure("phone", True)
        yield hub


def record(**updates):
    start = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    return PhoneUsage.model_validate(
        dict(
            record_id=uuid4(),
            day=date(2026, 11, 1),
            timezone="America/New_York",
            app="org.reader",
            duration_millis=3_600_000,
            revision=1,
            intervals=[dict(start=start, end=start + timedelta(hours=1))],
            **updates,
        )
    )


def ingest(hub, value):
    return hub.phone_usage_repository.ingest(PhoneUsageBatch(source_id="phone", records=(value,)))


def test_phone_exact_sessions_clip_and_leave_legacy_remainder(hub):
    value = record()
    ingest(hub, value)
    # Repeated 01:30 on a fall-back day represents one real elapsed hour.
    result = device_timeline(hub, value.day, "America/New_York", device_id="phone")
    assert len(result.intervals) == 1
    interval = result.intervals[0]
    assert interval.device_id == "phone" and interval.identity == "org.reader"
    assert (interval.end - interval.start).total_seconds() == 3600
    assert result.daily_totals == ()
    assert "phone" in result.devices
    # A different reporting day clips exact timestamps, regardless of source date.
    clipped = device_timeline(hub, date(2026, 10, 31), "America/Denver")
    assert len(clipped.intervals) == 1
    assert (clipped.intervals[0].end - clipped.intervals[0].start).total_seconds() == 1800
    legacy = value.model_copy(update={"record_id": uuid4(), "app": "org.old", "intervals": ()})
    ingest(hub, legacy)
    assert device_timeline(hub, value.day, "UTC").daily_totals == (
        ("phone", "America/New_York", 3600, 2),
    )
    assert hub.phone_usage_repository.daily_totals(value.day)[0][2] == 7_200_000


def test_phone_pages_retries_filter_and_suppression(hub):
    value = record()
    start = value.intervals[0].start
    spans = tuple(
        PhoneUsageInterval(
            start=start + timedelta(minutes=i * 2), end=start + timedelta(minutes=i * 2 + 1)
        )
        for i in range(5)
    )
    value = value.model_copy(update={"intervals": spans})
    assert ingest(hub, value)["accepted"] == 1
    assert ingest(hub, value)["unchanged"] == 1
    first = device_timeline(hub, value.day, "UTC", limit=2)
    assert len(first.intervals) == 2 and first.partial and first.can_load_more
    assert len(device_timeline(hub, value.day, "UTC", limit=10).intervals) == 5
    assert not device_timeline(hub, value.day, "UTC", device_id="other").intervals
    assert not device_timeline(hub, value.day, "UTC", kind="Websites").intervals
    hub.phone_usage_repository.delete(value.day, value.day, source_id="phone", apply=True)
    assert not device_timeline(hub, value.day, "UTC").intervals
    assert ingest(hub, value)["suppressed"] == 1


@pytest.mark.parametrize("change", ["reverse", "overlap", "outside", "too_long", "too_many"])
def test_invalid_phone_intervals_rejected(change):
    value = record().model_dump()
    span = value["intervals"][0]
    if change == "reverse":
        span["end"] = span["start"]
    elif change == "overlap":
        value["intervals"] = [span, span]
    elif change == "outside":
        value["day"] = date(2026, 11, 2)
    elif change == "too_long":
        value["duration_millis"] = 1
    else:
        value["intervals"] = [span] * 1501
    with pytest.raises(ValidationError):
        PhoneUsage.model_validate(value)


def test_phone_home_screens_stay_in_totals_but_not_in_sessions(hub):
    value = record()
    ingest(hub, value)
    home = value.model_copy(update={"record_id": uuid4(), "app": "com.sec.android.app.launcher"})
    ingest(hub, home)
    result = device_timeline(hub, value.day, "America/New_York")
    assert [item.identity for item in result.intervals] == ["org.reader"]
    assert result.daily_totals == () and not result.partial
    assert hub.phone_usage_repository.daily_totals(value.day)[0][2] == 7_200_000
