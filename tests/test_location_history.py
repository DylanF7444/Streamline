import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.location_history.files import decrypt_batch, encrypt_batch
from personal_hub.location_history.repository import LocationRepository
from personal_hub.location_history.routes import period_bounds, route_features
from personal_hub.metrics.contracts import MetricSource
from personal_hub.metrics.repository import MetricsRepository
from personal_hub.storage.database import HubDatabase, HubLocationSampleRow

NOW = datetime(2026, 11, 24, 18, tzinfo=UTC)
SESSION = uuid4()


def point(**changes):
    return LocationSample.model_validate(
        dict(
            record_id=uuid4(),
            session_id=SESSION,
            recorded_at=NOW - timedelta(hours=1),
            latitude=41.88,
            longitude=-87.63,
            accuracy_m=10,
            timezone="America/Chicago",
        )
        | changes
    )


@pytest.fixture
def repo(tmp_path):
    database = HubDatabase(tmp_path / "locations.db")
    database.migrate()
    metrics = MetricsRepository(database)
    metrics.enroll(MetricSource(source_id="phone", name="Phone", metric_ids=("steps",)))
    repo = LocationRepository(database, metrics, clock=lambda: NOW)
    yield repo
    database.close()


@pytest.mark.parametrize(
    "changes",
    [
        {"latitude": float("nan")},
        {"longitude": float("inf")},
        {"latitude": 91},
        {"longitude": -181},
        {"accuracy_m": -1},
        {"accuracy_m": 10001},
        {"recorded_at": datetime(2026, 11, 24)},
        {"timezone": "invalid/zone"},
        {"provider": "https://evil.test"},
        {"extra": "unexpected"},
        {"record_id": "not-a-uuid"},
    ],
)
def test_untrusted_location_validation(changes):
    with pytest.raises(ValidationError):
        point(**changes)


def test_separate_permission_retries_conflicts_and_revocation(repo):
    record = point()
    batch = LocationBatch(source_id="phone", records=(record,))
    assert repo.permission("phone") == (False, 90)
    with pytest.raises(PermissionError):
        repo.ingest(batch)
    repo.configure("phone", enabled=True)
    assert repo.ingest(batch)["accepted"] == 1
    assert repo.ingest(batch)["unchanged"] == 1
    conflict = point(record_id=record.record_id, latitude=42)
    with pytest.raises(ValueError, match="conflicting"):
        repo.ingest(LocationBatch(source_id="phone", records=(point(), conflict)))
    assert repo.count("phone") == 1
    repo.metrics.revoke("phone")
    with pytest.raises(PermissionError):
        repo.ingest(batch)
    assert repo.records("phone") == (record,)


def test_pause_rolls_back_all_records_and_future_clocks_are_rejected(repo):
    repo.configure("phone", enabled=True)
    calls = 0

    def allowed():
        nonlocal calls
        calls += 1
        return calls < 2

    with pytest.raises(ValueError, match="paused"):
        repo.ingest(LocationBatch(source_id="phone", records=(point(), point())), allowed=allowed)
    assert repo.count("phone") == 0
    with pytest.raises(ValueError, match="clock"):
        repo.ingest(
            LocationBatch(source_id="phone", records=(point(recorded_at=NOW + timedelta(hours=1)),))
        )


def test_delete_removes_payload_and_timestamp_and_prevents_replay(repo):
    repo.configure("phone", enabled=True)
    record = point()
    batch = LocationBatch(source_id="phone", records=(record,))
    repo.ingest(batch)
    start, end = period_bounds(NOW.date(), False, "UTC")
    assert repo.delete("phone", start, end) == 1
    assert repo.delete("phone", start, end, apply=True) == 1
    assert repo.records("phone") == ()
    with repo.database.session() as session:
        marker = session.get(HubLocationSampleRow, ("phone", str(record.record_id)))
        assert marker.payload is None and marker.recorded_at is None
    assert repo.ingest(batch)["suppressed"] == 1
    assert (
        repo.ingest(
            LocationBatch(
                source_id="phone", records=(point(record_id=record.record_id, latitude=0),)
            )
        )["suppressed"]
        == 1
    )


def test_retention_cannot_be_undone_by_reimport_or_later_increase(repo):
    repo.configure("phone", enabled=True, retention_days=90)
    record = point(recorded_at=NOW - timedelta(days=20))
    repo.ingest(LocationBatch(source_id="phone", records=(record,)))
    repo.configure("phone", enabled=True, retention_days=7)
    assert repo.records("phone") == ()
    repo.configure("phone", enabled=True, retention_days=365)
    assert (
        repo.ingest(
            LocationBatch(
                source_id="phone", records=(record, point(recorded_at=record.recorded_at))
            )
        )["suppressed"]
        == 2
    )
    repo.configure("phone", enabled=False)
    with pytest.raises(PermissionError):
        repo.ingest(LocationBatch(source_id="phone", records=()))


def test_storage_and_page_bounds(repo):
    repo.configure("phone", enabled=True)
    repo.MAX_IDENTITIES = 1
    with pytest.raises(ValueError, match="limit"):
        repo.ingest(LocationBatch(source_id="phone", records=(point(), point())))
    assert repo.count("phone") == 0
    with pytest.raises(ValueError):
        repo.records("phone", limit=20001)
    with pytest.raises(ValidationError):
        LocationBatch(source_id="phone", records=(point(),) * 1001)


def test_location_files_are_authenticated_and_domain_separated(repo):
    batch = LocationBatch(source_id="phone", records=(point(),))
    raw = encrypt_batch(batch, "a private test passphrase")
    assert b"41.88" not in raw and b"phone" not in raw
    assert decrypt_batch(raw, "a private test passphrase") == batch
    for data, password in (
        (raw, "wrong passphrase"),
        (raw[:-8], "a private test passphrase"),
        (raw.replace(b"locations-encrypted", b"metrics-encrypted"), "a private test passphrase"),
    ):
        with pytest.raises(ValueError):
            decrypt_batch(data, password)


def test_public_schema_and_cross_language_encryption_fixture():
    root = Path(__file__).parents[1]
    fixture = json.loads((root / "contracts/locations-v1.fixture.json").read_text())
    data = json.dumps(fixture["envelope"]).encode()
    expected = LocationBatch.model_validate_json(fixture["plaintext"])
    assert decrypt_batch(data, fixture["passphrase"]) == expected
    assert (
        json.loads((root / "docs/locations-v1.schema.json").read_text())
        == LocationBatch.model_json_schema()
    )


@pytest.mark.parametrize("day,hours", [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)])
def test_day_and_week_bounds_follow_dst(day, hours):
    start, end = period_bounds(day, False, "America/Chicago")
    assert (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds() == hours * 3600
    week_start, week_end = period_bounds(day, True, "America/Chicago")
    assert week_start.weekday() == 0 and (week_end.date() - week_start.date()).days == 7


def test_route_projection_breaks_gaps_sessions_bad_accuracy_and_dateline():
    first = point()
    second = point(recorded_at=first.recorded_at + timedelta(seconds=10), longitude=-87.62)
    third = point(recorded_at=second.recorded_at + timedelta(minutes=20), longitude=-87.61)
    fourth = point(recorded_at=third.recorded_at + timedelta(minutes=2), session_id=uuid4())
    bad = point(
        recorded_at=fourth.recorded_at + timedelta(minutes=2),
        session_id=fourth.session_id,
        accuracy_m=3000,
    )
    features, meters = route_features((first, second, third, fourth, bad), "America/Chicago")
    assert len(features["features"]) == 4
    assert features["features"][0]["geometry"]["type"] == "LineString"
    assert 500 < meters < 1200
    dateline, distance = route_features(
        (point(longitude=179.99), point(longitude=-179.99, recorded_at=NOW)), "UTC"
    )
    assert all(f["geometry"]["type"] == "Point" for f in dateline["features"])
    assert distance == 0


@pytest.mark.parametrize(
    "seconds,accuracy,connected", [(60, 50, True), (61, 10, False), (10, 51, False)]
)
def test_route_connections_require_recent_precise_fixes(seconds, accuracy, connected):
    first = point()
    second = point(
        recorded_at=first.recorded_at + timedelta(seconds=seconds),
        longitude=first.longitude + 0.001,
        accuracy_m=accuracy,
    )
    features, distance = route_features((first, second), "UTC")
    assert len(features["features"]) == (1 if connected else 2)
    assert (distance > 0) == connected
    coordinates = [feature["geometry"]["coordinates"] for feature in features["features"]]
    expected = [[first.longitude, first.latitude], [second.longitude, second.latitude]]
    assert (coordinates[0] if connected else coordinates) == expected


def test_coarse_fix_breaks_both_sides_without_bridging_missing_turns():
    first = point()
    records = (
        first,
        point(recorded_at=first.recorded_at + timedelta(seconds=10), accuracy_m=100),
        point(recorded_at=first.recorded_at + timedelta(seconds=20), longitude=-87.629),
        point(recorded_at=first.recorded_at + timedelta(seconds=30), longitude=-87.628),
    )
    features, _ = route_features(records, "UTC")
    assert [f["geometry"]["type"] for f in features["features"]] == [
        "Point",
        "Point",
        "LineString",
    ]


def test_midnight_breaks_weekly_routes_and_jump_does_not_invent_travel():
    midnight = datetime(2026, 11, 24, tzinfo=UTC)
    features, _ = route_features(
        (
            point(recorded_at=midnight - timedelta(minutes=1)),
            point(recorded_at=midnight + timedelta(minutes=1)),
        ),
        "UTC",
    )
    assert len(features["features"]) == 2
    features, distance = route_features(
        (point(), point(recorded_at=NOW - timedelta(minutes=59), latitude=-40)), "UTC"
    )
    assert len(features["features"]) == 2 and distance == 0


def test_migration_backup_export_and_sync_boundary(tmp_path):
    settings = HubSettings(data_dir=tmp_path / "hub")
    with build_hub_container(settings) as container:
        hub = container.controller
        hub.metrics_repository.enroll(
            MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
        )
        repo = hub.location_repository
        repo.clock = lambda: NOW
        repo.configure("phone", enabled=True)
        repo.ingest(LocationBatch(source_id="phone", records=(point(),)))
        hub.export_local_data(tmp_path / "export.json")
        assert len(json.loads((tmp_path / "export.json").read_text())["location_history"]) == 1
        snapshot = hub._build_sync_snapshot(now=NOW)
        assert "41.88" not in snapshot.model_dump_json()
        backup = hub.backup_database(tmp_path / "backup.db")
        repo.delete("phone", *period_bounds(NOW.date(), False, "UTC"), apply=True)
        hub.restore_database(backup)
        assert repo.count("phone") == 1
    database = HubDatabase(tmp_path / "old.db")
    database.migrate()
    with sqlite3.connect(database.path) as connection:
        connection.execute("DROP TABLE hub_location_samples")
        connection.execute("DROP TABLE hub_location_permissions")
        connection.execute("UPDATE hub_schema_migrations SET version=19")
    assert database._validate_database_file(database.path) == 19
    database.migrate()
    assert (
        database.integrity_check()
        and database._validate_database_file(database.path) == database.CURRENT_SCHEMA_VERSION
    )
    database.close()
