"""Cross-device totals retain provenance, reporting boundaries and deletion behavior."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from personal_hub.bootstrap import build_hub_container
from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.config import HubSettings
from personal_hub.metrics.combined import SCREEN_TIME, CombinedMetric, CombinedMetrics
from personal_hub.metrics.contracts import (
    Measurement,
    MeasurementBatch,
    MetricDefinition,
    MetricSource,
)
from personal_hub.phone_usage import PhoneUsage, PhoneUsageBatch
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.storage.database import HubHistorySyncRow
from personal_hub.sync.history import identity


@pytest.fixture
def hub(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path, default_timezone="UTC")) as container:
        yield container.controller


def add_pc(hub, start, seconds, *, origin=None):
    record = ScreenTimeSession(
        app="reader.exe", start=start, end=start + timedelta(seconds=seconds)
    )
    hub.screen_time_repository.save(record)
    if origin:
        with hub.database.session() as session:
            meta = session.get(
                HubHistorySyncRow, ("app_usage", identity("app_usage", [str(record.session_id)]))
            )
            meta.origin = origin
    return record


def add_phone(hub, day, millis=3_600_000, revision=1, record_id=None, timezone="UTC"):
    repo = hub.metrics_repository
    if repo.source("phone") is None:
        repo.enroll(MetricSource(source_id="phone", name="Same name", metric_ids=("steps",)))
        hub.phone_usage_repository.configure("phone", True)
    record = PhoneUsage(
        record_id=record_id or uuid4(),
        day=day,
        timezone=timezone,
        app="org.example.reader",
        duration_millis=millis,
        revision=revision,
    )
    batch = PhoneUsageBatch(source_id="phone", records=(record,))
    hub.phone_usage_repository.ingest(batch)
    return batch


def test_screen_time_complete_total_breakdown_subset_and_no_website_double_count(hub):
    stamp = datetime(2026, 12, 10, 12, tzinfo=UTC)
    local = hub.sync_service.device_id()
    peer = "a" * 32
    add_pc(hub, stamp, 3600)
    add_pc(hub, stamp, 7200, origin=peer)  # simultaneous use counts on both devices
    batch = add_phone(hub, stamp.date())
    hub.phone_usage_repository.ingest(batch)  # repeated transfer is counted only once
    hub.browser_time_repository.save(
        BrowserTimeSession(
            domain="example.org",
            browser="chrome",
            start=stamp,
            end=stamp + timedelta(hours=1),
        )
    )
    service = CombinedMetrics(hub)
    metric = CombinedMetric(name="All screen time", metric_id=SCREEN_TIME)
    result = service.summary(metric, stamp.date(), stamp.date())
    assert result.value == 14_400
    assert {c.device: c.value for c in result.contributions} == {
        "pc:" + local: 3600,
        "pc:" + peer: 7200,
        "source:phone": 3600,
    }
    subset = metric.model_copy(update={"devices": ("pc:" + peer, "source:phone")})
    assert service.summary(subset, stamp.date(), stamp.date()).value == 10_800
    hub.phone_usage_repository.delete(stamp.date(), stamp.date(), source_id="phone", apply=True)
    result = service.summary(subset, stamp.date(), stamp.date())
    assert result.value == 7200
    assert next(c for c in result.contributions if c.device == "source:phone").value is None


def test_phone_revisions_reporting_timezone_zero_and_missing(hub):
    day = date(2026, 12, 10)
    batch = add_phone(hub, day, timezone="Pacific/Auckland")
    add_phone(
        hub,
        day,
        millis=0,
        revision=2,
        record_id=batch.records[0].record_id,
        timezone="Pacific/Auckland",
    )
    metric = CombinedMetric(name="Phone", metric_id=SCREEN_TIME, devices=("source:phone",))
    service = CombinedMetrics(hub)
    result = service.summary(metric, day, day)
    assert result.value == 0
    assert result.contributions[0].timezones == ("Pacific/Auckland",)
    missing = service.summary(metric, day + timedelta(days=1), day + timedelta(days=1))
    assert missing.value is None and missing.contributions[0].value is None


@pytest.mark.parametrize("day,hours", [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)])
def test_pc_interval_clips_to_hub_local_day_across_dst(tmp_path, day, hours):
    from personal_hub.screen_time.repository import bounds

    with build_hub_container(
        HubSettings(data_dir=tmp_path, default_timezone="America/Chicago")
    ) as c:
        lower, upper = bounds(day, day, "America/Chicago")
        add_pc(c.controller, lower - timedelta(hours=1), 7200)
        add_pc(c.controller, upper - timedelta(hours=1), 7200)
        add_pc(c.controller, lower + timedelta(hours=1), (upper - lower).total_seconds() - 7200)
        result = CombinedMetrics(c.controller).summary(
            CombinedMetric(name="Screen", metric_id=SCREEN_TIME), day, day
        )
        assert result.value == hours * 3600


def test_additive_metrics_keep_source_identity_and_exclude_nonadditive(hub):
    repo = hub.metrics_repository
    repo.define(MetricDefinition(metric_id="pages", name="Pages", unit="count", aggregation="sum"))
    repo.define(MetricDefinition(metric_id="temperature", name="Temperature", unit="celsius"))
    stamp = datetime(2026, 12, 10, 12, tzinfo=UTC)
    for source, value in (("phone", 20), ("tablet", 30)):
        repo.enroll(MetricSource(source_id=source, name="Same name", metric_ids=("pages",)))
        repo.ingest(
            MeasurementBatch(
                source_id=source,
                records=(
                    Measurement(
                        record_id="pages:day",
                        revision=1,
                        metric_id="pages",
                        value=value,
                        unit="count",
                        start=stamp,
                    ),
                ),
            )
        )
    service = CombinedMetrics(hub)
    assert "temperature" not in service.definitions()
    metric = CombinedMetric(name="Pages read", metric_id="pages")
    result = service.summary(metric, stamp.date(), stamp.date())
    assert result.value == 50
    assert [r.device for r in result.contributions] == ["source:phone", "source:tablet"]
    assert repo.summary("pages", stamp.date(), stamp.date()).value == 20
    with pytest.raises(ValueError, match="additive"):
        service.save(CombinedMetric(name="Invalid", metric_id="temperature"))
    repo.delete_source("phone", apply=True)
    assert service.summary(metric, stamp.date(), stamp.date()).value == 30


def test_saved_metric_persists_and_all_devices_follows_new_sources(hub):
    service = CombinedMetrics(hub)
    day = date(2026, 12, 10)
    metric = CombinedMetric(name="My total", metric_id=SCREEN_TIME, daily_card=True)
    service.save(metric)
    assert CombinedMetrics(hub).saved() == (metric,)
    assert service.summary(metric, day, day).value is None
    add_pc(hub, datetime(2026, 12, 10, 12, tzinfo=UTC), 60, origin="b" * 32)
    assert service.summary(metric, day, day).value == 60
    service.save(metric.model_copy(update={"name": "Renamed"}))
    assert [m.name for m in service.saved()] == ["Renamed"]
    service.remove(metric.combined_id)
    assert not service.saved()
    assert sum(hub.screen_time_repository.summary(day, day, "UTC").values()) == 60


def test_selection_and_range_validation(hub):
    with pytest.raises(ValidationError):
        CombinedMetric(name=" ", metric_id=SCREEN_TIME)
    with pytest.raises(ValidationError):
        CombinedMetric(name="Empty selection", metric_id=SCREEN_TIME, devices=())
    with pytest.raises(ValidationError):
        CombinedMetric(name="Duplicate", metric_id=SCREEN_TIME, devices=("source:a", "source:a"))
    service = CombinedMetrics(hub)
    metric = CombinedMetric(name="Total", metric_id=SCREEN_TIME)
    for end in (date(2026, 1, 1), date(2028, 1, 1)):
        with pytest.raises(ValueError):
            service.summary(metric, date(2026, 12, 1), end)


def test_additive_total_uses_all_pages_and_does_not_shadow_custom_screen_time(hub):
    repo = hub.metrics_repository
    repo.define(
        MetricDefinition(
            metric_id="screen_time", name="Custom screen counter", unit="count", aggregation="sum"
        )
    )
    repo.enroll(MetricSource(source_id="counter", name="Counter", metric_ids=("screen_time",)))
    stamp = datetime(2026, 12, 10, 12, tzinfo=UTC)
    for first, last in ((0, 1000), (1000, 1005)):
        repo.ingest(
            MeasurementBatch(
                source_id="counter",
                records=tuple(
                    Measurement(
                        record_id=str(index),
                        metric_id="screen_time",
                        revision=1,
                        value=1,
                        unit="count",
                        start=stamp,
                    )
                    for index in range(first, last)
                ),
            )
        )
    service = CombinedMetrics(hub)
    result = service.summary(
        CombinedMetric(name="Counter", metric_id="screen_time"), stamp.date(), stamp.date()
    )
    assert result.value == 1005 and result.contributions[0].count == 1005
    assert SCREEN_TIME in service.definitions() and "screen_time" in service.definitions()


def test_duration_metric_adds_record_durations_and_suppressed_pc_is_not_local(hub):
    repo = hub.metrics_repository
    repo.define(
        MetricDefinition(
            metric_id="reading",
            name="Reading",
            kind="session",
            unit="seconds",
            aggregation="duration",
        )
    )
    repo.enroll(MetricSource(source_id="timer", name="Timer", metric_ids=("reading",)))
    stamp = datetime(2026, 12, 10, 12, tzinfo=UTC)
    repo.ingest(
        MeasurementBatch(
            source_id="timer",
            records=(
                Measurement(
                    record_id="session",
                    metric_id="reading",
                    revision=1,
                    unit="seconds",
                    start=stamp,
                    end=stamp + timedelta(minutes=5),
                ),
            ),
        )
    )
    service = CombinedMetrics(hub)
    result = service.summary(
        CombinedMetric(name="Reading", metric_id="reading"), stamp.date(), stamp.date()
    )
    assert result.value == 300
    record = add_pc(hub, stamp, 60, origin="a" * 32)
    with hub.database.session() as session:
        session.get(
            HubHistorySyncRow, ("app_usage", identity("app_usage", [str(record.session_id)]))
        ).deleted = True
    result = service.summary(
        CombinedMetric(name="Apps", metric_id=SCREEN_TIME), stamp.date(), stamp.date()
    )
    assert result.value is None
