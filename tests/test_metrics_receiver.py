import errno
import json
import socket
import ssl
import urllib.error
import urllib.request
from datetime import UTC, date, datetime

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import Measurement, MeasurementBatch, MetricSource
from personal_hub.metrics.receiver import ReceiverStartError
from personal_hub.storage.secrets import DeterministicTestCipher, HubSecretVault


@pytest.fixture
def root(tmp_path):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "root"))
    receiver = container.controller.metrics_receiver
    receiver.vault = HubSecretVault(container.settings, cipher=DeterministicTestCipher())
    container.controller.metrics_repository.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps",))
    )
    receiver.start("127.0.0.1", 0)
    yield container, receiver
    container.close()


def request(receiver, path, data=None, *, credential=None, source="phone"):
    headers = {"X-Hub-Source": source}
    if credential:
        headers["Authorization"] = "Bearer " + credential
    raw = json.dumps(data).encode() if data is not None else None
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        f"https://127.0.0.1:{receiver.port}{path}", data=raw, headers=headers
    )
    # Production sender pins the fingerprint; this isolated test exercises the
    # receiver against its generated self-signed identity on loopback only.
    with urllib.request.urlopen(req, context=ssl._create_unverified_context(), timeout=5) as result:
        return json.load(result)


def pair(receiver):
    enrollment = json.loads(receiver.enrollment("phone"))
    return request(receiver, "/v1/pair", {k: enrollment[k] for k in ("token", "source_id")})[
        "credential"
    ]


def test_v2_buckets_survive_pinned_receiver_import_and_duplicate_retry(root):
    from datetime import timedelta

    from personal_hub.metrics.contracts import StepBucket

    container, receiver = root
    credential = pair(receiver)
    start = datetime(2026, 11, 1, tzinfo=UTC)
    record = Measurement(
        record_id="steps:UTC:2026-11-01",
        metric_id="steps",
        revision=1,
        value=100,
        unit="count",
        start=start,
        end=start + timedelta(days=1),
        timezone="UTC",
        reporting_date=start.date(),
        step_buckets=(StepBucket(start=start, end=start + timedelta(minutes=15), count=70),),
    )
    batch = MeasurementBatch(format="personal-hub-metrics-v2", source_id="phone", records=(record,))
    data = batch.model_dump(mode="json")
    assert (
        request(receiver, "/v1/measurements/batches", data, credential=credential)["accepted"] == 1
    )
    assert (
        request(receiver, "/v1/measurements/batches", data, credential=credential)["unchanged"] == 1
    )
    assert container.controller.metrics_repository.records()[0][1] == record
    receiver.revoke("phone")
    with pytest.raises(urllib.error.HTTPError):
        request(receiver, "/v1/measurements/batches", data, credential=credential)


def test_pairing_identity_and_credentials_survive_container_restart(root):
    container, receiver = root
    credential = pair(receiver)
    fingerprint = receiver.fingerprint
    settings = container.settings
    container.close()
    with build_hub_container(settings) as reopened:
        restored = reopened.controller.metrics_receiver
        restored.vault = HubSecretVault(settings, cipher=DeterministicTestCipher())
        restored.start("127.0.0.1", 0)
        assert restored.fingerprint == fingerprint
        assert request(restored, "/v1/status", credential=credential)


def test_location_receiver_requires_separate_approval_and_deduplicates_files(root):
    from datetime import UTC, datetime
    from uuid import uuid4

    from personal_hub.location_history.contracts import LocationBatch, LocationSample
    from personal_hub.location_history.files import decrypt_batch, encrypt_batch

    container, receiver = root
    credential = pair(receiver)
    record = LocationSample(
        record_id=uuid4(),
        session_id=uuid4(),
        recorded_at=datetime.now(UTC),
        latitude=41.881,
        longitude=-87.627,
        accuracy_m=12,
        timezone="America/Chicago",
    )
    batch = LocationBatch(source_id="phone", records=(record,))
    data = batch.model_dump(mode="json")
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/locations/batches", data, credential=credential)
    assert error.value.code == 403
    repo = container.controller.location_repository
    repo.configure("phone", enabled=True)
    assert request(receiver, "/v1/locations/batches", data, credential=credential)["accepted"] == 1
    restored = decrypt_batch(
        encrypt_batch(batch, "private travel passphrase"), "private travel passphrase"
    )
    assert repo.ingest(restored)["unchanged"] == 1
    data["source_id"] = "another-device"
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/locations/batches", data, credential=credential)
    assert error.value.code == 403
    data["source_id"] = "phone"
    data["records"][0]["latitude"] = 999
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/locations/batches", data, credential=credential)
    assert error.value.code == 400
    repo.configure("phone", enabled=False)
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            receiver, "/v1/locations/batches", batch.model_dump(mode="json"), credential=credential
        )
    assert error.value.code == 403
    receiver.revoke("phone")
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            receiver, "/v1/locations/batches", batch.model_dump(mode="json"), credential=credential
        )
    assert error.value.code == 401


def test_pair_retry_revocation_and_source_impersonation(root):
    container, receiver = root
    credential = pair(receiver)
    body = MeasurementBatch(source_id="phone", records=()).model_dump(mode="json")
    assert (
        request(receiver, "/v1/measurements/batches", body, credential=credential)["accepted"] == 0
    )
    body["source_id"] = "someone-else"
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/measurements/batches", body, credential=credential)
    assert error.value.code == 403
    receiver.revoke("phone")
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/status", credential=credential)
    assert error.value.code == 401


def test_device_deletion_removes_credentials_tokens_and_authorization(root):
    container, receiver = root
    credential = pair(receiver)
    enrollment = json.loads(receiver.enrollment("phone"))
    receiver.delete_source("phone")
    assert not receiver.enrollments
    assert receiver.vault.get(receiver._credential_name("phone")) is None
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/status", credential=credential)
    assert error.value.code == 401
    repo = container.controller.metrics_repository
    repo.enroll(
        MetricSource(source_id="phone", name="Phone", metric_ids=("steps",)), replace_deleted=True
    )
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/status", credential=credential)
    assert error.value.code == 401
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/pair", {key: enrollment[key] for key in ("token", "source_id")})
    assert error.value.code == 403
    assert pair(receiver) != credential


def test_enrollment_is_single_use_and_expires(root):
    _, receiver = root
    enrollment = json.loads(receiver.enrollment("phone"))
    data = {k: enrollment[k] for k in ("token", "source_id")}
    request(receiver, "/v1/pair", data)
    with pytest.raises(urllib.error.HTTPError):
        request(receiver, "/v1/pair", data)
    enrollment = json.loads(receiver.enrollment("phone"))
    receiver.enrollments[enrollment["token"]] = ("phone", 0)
    with pytest.raises(urllib.error.HTTPError):
        request(receiver, "/v1/pair", {k: enrollment[k] for k in ("token", "source_id")})


def test_pause_closes_listener_and_clears_pairing(root):
    container, receiver = root
    receiver.enrollment("phone")
    container.controller.set_network_paused(True)
    assert receiver.thread is None and not receiver.enrollments
    with pytest.raises(ValueError):
        receiver.start("127.0.0.1", 0)


def test_snapshot_consumer_receives_phone_data_but_still_honors_pause_and_lock(root):
    container, receiver = root
    controller = container.controller
    controller.set_provider_relay_role("consumer")
    assert controller.network_requests_paused  # Provider access stays disabled.
    assert not controller.network_refresh_paused
    receiver.stop()
    receiver.start("127.0.0.1", 0)
    credential = pair(receiver)
    record = Measurement(
        record_id="steps:UTC:2026-11-01",
        metric_id="steps",
        revision=1,
        value=42,
        unit="count",
        start=datetime(2026, 11, 1, tzinfo=UTC),
        end=datetime(2026, 11, 2, tzinfo=UTC),
        reporting_date=date(2026, 11, 1),
    )
    batch = MeasurementBatch(source_id="phone", records=(record,)).model_dump(mode="json")
    assert (
        request(receiver, "/v1/measurements/batches", batch, credential=credential)["accepted"] == 1
    )
    assert (
        controller.metrics_repository.summary("steps", date(2026, 11, 1), date(2026, 11, 1)).value
        == 42
    )
    assert controller.sync_service.provider_relay_role() == "consumer"
    assert controller.network_requests_paused

    controller.set_network_paused(True)
    assert receiver.thread is None
    with pytest.raises(ReceiverStartError, match="Resume network activity"):
        receiver.start("127.0.0.1", 0)
    controller.set_network_paused(False)
    controller.metrics_locked = True
    with pytest.raises(ReceiverStartError, match="unlock Hub"):
        receiver.start("127.0.0.1", 0)
    controller.metrics_locked = False
    receiver.start("127.0.0.1", 0)
    assert pair(receiver)


def test_public_and_wildcard_addresses_rejected(root):
    _, receiver = root
    for host in ("0.0.0.0", "::", "8.8.8.8", "224.0.0.1"):
        with pytest.raises(ValueError):
            receiver.start(host, 0)


def test_occupied_port_reports_actionable_error_and_can_restart(root):
    _, receiver = root
    receiver.enrollment("phone")
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        with pytest.raises(ReceiverStartError, match="port is already in use"):
            receiver.start("127.0.0.1", occupied.getsockname()[1])
    assert receiver.thread is None and receiver.loop is None and receiver.runner is None
    assert not receiver.accepting and not receiver.enrollments
    receiver.start("127.0.0.1", 0)
    assert pair(receiver)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (OSError(errno.EADDRNOTAVAIL, "private details"), "address is not available"),
        (OSError(errno.EACCES, "private details"), "denied access"),
        (ImportError("private details"), "required receiver component"),
        (RuntimeError("private details"), "could not start"),
    ],
)
def test_startup_errors_are_specific_and_do_not_expose_raw_details(
    root, monkeypatch, error, message
):
    _, receiver = root

    async def fail():
        raise error

    monkeypatch.setattr(receiver, "_start", fail)
    with pytest.raises(ReceiverStartError, match=message) as result:
        receiver.start("127.0.0.1", 0)
    assert "private details" not in str(result.value)
    assert receiver.thread is None and receiver.loop is None
    assert not receiver.accepting


def test_identity_failure_does_not_expose_or_replace_credentials(root, monkeypatch):
    _, receiver = root
    fingerprint = receiver.fingerprint
    receiver.enrollment("phone")

    def fail():
        raise ValueError("private credential contents")

    monkeypatch.setattr(receiver, "_identity", fail)
    with pytest.raises(ReceiverStartError, match="secure receiver identity") as result:
        receiver.start("127.0.0.1", 0)
    assert "private credential contents" not in str(result.value)
    assert receiver.fingerprint == fingerprint
    assert receiver.thread is None and not receiver.enrollments


def test_wrong_credential_and_oversized_request(root):
    _, receiver = root
    with pytest.raises(urllib.error.HTTPError) as error:
        request(receiver, "/v1/status", credential="incorrect")
    assert error.value.code == 401
    credential = pair(receiver)
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            receiver,
            "/v1/measurements/batches",
            {"large": "x" * (1024 * 1024 + 1)},
            credential=credential,
        )
    assert error.value.code == 413


def test_production_client_pins_certificate_before_pairing_and_deduplicates_files(root):
    from datetime import UTC, date, datetime

    from personal_hub.metrics.client import post
    from personal_hub.metrics.contracts import STEPS, Measurement, Snapshot
    from personal_hub.metrics.files import decrypt_snapshot, encrypt_snapshot, import_snapshot

    container, receiver = root
    connection = json.loads(receiver.enrollment("phone"))
    claim = {key: connection[key] for key in ("token", "source_id")}
    with pytest.raises(ValueError, match="fingerprint"):
        post(connection | {"fingerprint": "0" * 64}, "/v1/pair", claim)
    connection["credential"] = post(connection, "/v1/pair", claim)["credential"]
    connection.pop("token")
    record = Measurement(
        record_id="steps:UTC:2026-11-01",
        metric_id="steps",
        revision=1,
        value=1234,
        unit="count",
        start=datetime(2026, 11, 1, tzinfo=UTC),
        end=datetime(2026, 11, 2, tzinfo=UTC),
        reporting_date=date(2026, 11, 1),
    )
    batch = MeasurementBatch(source_id="phone", records=(record,))
    assert (
        post(connection, "/v1/measurements/batches", batch.model_dump(mode="json"))["accepted"] == 1
    )
    repo = container.controller.metrics_repository
    snapshot = Snapshot(source=repo.source("phone"), definitions=(STEPS,), batches=(batch,))
    result = import_snapshot(
        repo,
        decrypt_snapshot(
            encrypt_snapshot(snapshot, "long test passphrase"), "long test passphrase"
        ),
    )
    assert result["unchanged"] == 1
    assert repo.summary("steps", date(2026, 11, 1), date(2026, 11, 1)).value == 1234
