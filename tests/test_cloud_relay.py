"""Offline protocol, hostile server, storage, ingestion and retry acceptance."""

import json
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from aiohttp.test_utils import TestClient, TestServer
from cryptography.exceptions import InvalidTag

from personal_hub.bootstrap import build_hub_container
from personal_hub.cloud_relay.protocol import (
    Envelope,
    b64,
    encode_payload,
    message_id,
    open_envelope,
    relay_origin,
    seal,
    unb64,
)
from personal_hub.cloud_relay.server import RETENTION, MailboxStore, create_app
from personal_hub.cloud_relay.service import CloudRelayService
from personal_hub.cloud_relay.transport import RelayError, request
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.metrics.contracts import Measurement, MeasurementBatch, MetricSource
from personal_hub.storage.secrets import DeterministicTestCipher, HubSecretVault

ADMIN = "a" * 43
KEY = bytes(range(32))
BOX = "ab" * 16


def steps(source="cloud-phone", *, revision=1, value=123):
    return MeasurementBatch(
        source_id=source,
        records=(
            Measurement(
                record_id="steps:UTC:2026-11-25",
                metric_id="steps",
                revision=revision,
                value=value,
                unit="count",
                start=datetime(2026, 11, 25, tzinfo=UTC),
                end=datetime(2026, 11, 26, tzinfo=UTC),
                timezone="UTC",
                reporting_date=date(2026, 11, 25),
            ),
        ),
    )


def envelope(config, batch=None, *, kind="metrics"):
    raw = encode_payload(kind, (batch or steps()).model_dump(mode="json"))
    key = unb64(config["key"])
    return seal(key, config["mailbox"], message_id(key, raw), "batch", raw)


@pytest.fixture
async def relay(tmp_path):
    now = [1_800_000_000.0]
    store = MailboxStore(tmp_path / "relay.db", clock=lambda: now[0])
    client = TestClient(TestServer(create_app(store, ADMIN)))
    await client.start_server()
    yield client, store, now
    await client.close()


async def http(client, method, path, token=ADMIN, data=None, *, status=200):
    async with client.request(
        method, path, headers={"Authorization": "Bearer " + token}, json=data
    ) as response:
        assert response.status == status, await response.text()
        assert response.headers["Cache-Control"] == "no-store"
        return await response.json()


@pytest.fixture
async def pc(tmp_path, relay):
    client, _, _ = relay
    container = build_hub_container(HubSettings(data_dir=tmp_path / "pc"))
    controller = container.controller
    controller.metrics_repository.enroll(
        MetricSource(source_id="cloud-phone", name="Synthetic phone", metric_ids=("steps",))
    )
    vault = HubSecretVault(container.settings, cipher=DeterministicTestCipher())

    async def local_transport(origin, method, path, token, payload=None, *, blocked):
        assert origin == "https://relay.example.com"
        if blocked():
            raise RelayError("paused")
        return await http(
            client, method, path, token, payload, status=201 if path == "/v1/mailboxes" else 200
        )

    service = CloudRelayService(
        controller.metrics_repository,
        controller.location_repository,
        vault,
        container.settings_repository,
        blocked=lambda: controller.network_refresh_paused or controller.metrics_locked,
        transport=local_transport,
    )
    await service.provision("cloud-phone", "https://relay.example.com", ADMIN)
    yield container, service, service._load("cloud-phone")
    service.close()
    container.close()


def test_cross_language_fixture_and_authenticated_context():
    from pathlib import Path

    fixture = json.loads(
        (Path(__file__).parents[1] / "contracts/cloud-relay-v1.fixture.json").read_text()
    )
    plain = fixture["plaintext"].encode()
    value = seal(KEY, BOX, message_id(KEY, plain), "batch", plain, nonce=bytes(range(12)))
    assert value == fixture["envelope"]
    assert open_envelope(KEY, BOX, value, "batch") == plain
    for key, box, kind in (
        (bytes(32), BOX, "batch"),
        (KEY, "cd" * 16, "batch"),
        (KEY, BOX, "receipt"),
    ):
        with pytest.raises(InvalidTag):
            open_envelope(key, box, value, kind)
    with pytest.raises(InvalidTag):
        open_envelope(KEY, BOX, {**value, "id": "0" * 64}, "batch")
    with pytest.raises(ValueError):
        Envelope.model_validate({**value, "unexpected": "private"})


@pytest.mark.parametrize(
    "origin",
    [
        "http://relay.example.com",
        "https://127.0.0.1",
        "https://[::1]",
        "https://169.254.169.254",
        "https://relay.local",
        "https://relay.internal",
        "https://user:secret@relay.example.com",
        "https://relay.example.com:8443",
        "https://relay.example.com/path",
        "https://relay.example.com?secret=x",
        "https://relay.example.com#fragment",
        "https://localhost",
        "file:///etc/passwd",
    ],
)
def test_origin_rejects_unsafe_destinations(origin):
    with pytest.raises(ValueError):
        relay_origin(origin)


async def test_pause_precedes_network_resolution_and_credentials(pc, monkeypatch):
    container, service, _ = pc
    container.controller.set_network_paused(True)
    monkeypatch.setattr(
        service.vault, "get", lambda *args: pytest.fail("vault accessed during pause")
    )
    await service.poll()
    with pytest.raises(RelayError):
        await service.provision("cloud-phone", "https://relay.example.com", ADMIN)
    with pytest.raises(RelayError):
        await request(
            "https://relay.example.com", "GET", "/v1/mailboxes", ADMIN, blocked=lambda: True
        )


async def test_transport_dns_rebinding_and_redirects_blocked(monkeypatch):
    from aiohttp.resolver import ThreadedResolver

    async def local_resolve(self, host, port=0, family=0):
        return [
            {
                "hostname": host,
                "host": "127.0.0.1",
                "port": port,
                "family": 2,
                "proto": 0,
                "flags": 0,
            }
        ]

    monkeypatch.setattr(ThreadedResolver, "resolve", local_resolve)
    with pytest.raises(RelayError, match="securely reach|public internet"):
        await request("https://relay.example.com", "GET", "/v1/mailboxes", ADMIN)


async def test_server_authority_separation_and_ciphertext_only(relay):
    import gzip

    client, store, _ = relay
    config = await http(client, "POST", "/v1/mailboxes", data={}, status=201)
    config["key"] = b64(KEY)
    box, upload, reader = config["mailbox"], config["upload_token"], config["read_token"]
    value = envelope(config)
    path = f"/v1/mailboxes/{box}"
    await http(client, "PUT", path + "/batches/" + value["id"], upload, value)
    async with client.put(
        path + "/batches/" + value["id"],
        data=gzip.compress(json.dumps(value).encode()),
        headers={"Authorization": "Bearer " + upload, "Content-Encoding": "gzip"},
    ) as response:
        assert response.status == 415
    assert (await http(client, "GET", path + "/receipts/" + value["id"], upload))["receipt"] is None
    await http(client, "GET", path + "/batches", upload, status=401)
    await http(client, "DELETE", path, upload, status=401)
    await http(client, "PUT", path + "/receipts/" + value["id"], upload, value, status=401)
    await http(client, "PUT", path + "/batches/" + value["id"], reader, value, status=401)
    await http(client, "POST", "/v1/mailboxes", upload, {}, status=401)
    assert len((await http(client, "GET", path + "/batches", reader))["batches"]) == 1
    raw = __import__("pathlib").Path(store.path).read_bytes()
    for private in (b"cloud-phone", b"steps:UTC", KEY, upload.encode(), reader.encode()):
        assert private not in raw


async def test_cloud_upload_is_not_delivery_pc_commit_creates_receipt(pc, relay):
    container, service, config = pc
    client, _, _ = relay
    value = envelope(config)
    path = "/v1/mailboxes/" + config["mailbox"]
    await http(client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value)
    assert container.controller.metrics_repository.records() == []
    await service.poll()
    assert len(container.controller.metrics_repository.records()) == 1
    receipt = (
        await http(client, "GET", path + "/receipts/" + value["id"], config["upload_token"])
    )["receipt"]
    assert open_envelope(unb64(config["key"]), config["mailbox"], receipt, "receipt") == b"imported"
    # A repeated upload cannot replace the receipt with stale ciphertext.
    await http(client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value)
    assert (await http(client, "GET", path + "/batches", config["read_token"]))["batches"] == []


async def test_v2_bucket_revision_survives_encrypted_cloud_delivery(pc, relay):
    from datetime import timedelta

    from personal_hub.metrics.contracts import StepBucket

    container, service, config = pc
    record = steps().records[0]
    record = record.model_copy(
        update={
            "step_buckets": (
                StepBucket(start=record.start, end=record.start + timedelta(minutes=15), count=50),
            )
        }
    )
    batch = MeasurementBatch(
        format="personal-hub-metrics-v2", source_id="cloud-phone", records=(record,)
    )
    client, _, _ = relay
    value = envelope(config, batch)
    path = "/v1/mailboxes/" + config["mailbox"]
    await http(client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value)
    await service.import_envelope(config, value)
    assert container.controller.metrics_repository.records()[0][1] == record
    await service.import_envelope(config, value)
    assert len(container.controller.metrics_repository.records()) == 1


async def test_lost_receipt_retry_revisions_deletion_and_restart(pc):
    container, service, config = pc
    repo = container.controller.metrics_repository
    original = service.transport

    async def failing_receipt(*args, **kwargs):
        if args[1] == "PUT":
            raise RelayError("synthetic interrupted acknowledgement")
        return await original(*args, **kwargs)

    service.transport = failing_receipt
    with pytest.raises(RelayError):
        await service.import_envelope(config, envelope(config))
    assert len(repo.records()) == 1
    # Crash recovery reuses vault-protected configuration; repositories deduplicate.
    restarted = CloudRelayService(
        repo, service.locations, service.vault, service.settings, transport=original
    )
    assert restarted._load("cloud-phone") == config
    # Retry after a committed import is harmless even if receipt delivery fails again.
    with pytest.raises(RelayError):
        await service.import_envelope(config, envelope(config))
    assert len(repo.records()) == 1
    repo.ingest(steps(revision=2, value=456))
    with pytest.raises(RelayError):
        await service.import_envelope(config, envelope(config))
    assert repo.records()[0][1].value == 456
    repo.delete_history(source_id="cloud-phone", apply=True)
    with pytest.raises(RelayError):
        await service.import_envelope(config, envelope(config))
    assert repo.records() == []


async def test_tampering_source_impersonation_and_separate_travel_permission(pc, relay):
    container, service, config = pc
    client, _, _ = relay
    value = envelope(config)
    with pytest.raises(InvalidTag):
        await service.import_envelope(config, {**value, "body": b64(bytes(100))})
    with pytest.raises(ValueError):
        await service.import_envelope(config, envelope(config, steps(source="other")))
    batch = LocationBatch(
        source_id="cloud-phone",
        records=(
            LocationSample(
                record_id=uuid4(),
                session_id=uuid4(),
                recorded_at=datetime.now(UTC),
                latitude=41.8,
                longitude=-87.6,
                accuracy_m=12,
                timezone="UTC",
            ),
        ),
    )
    travel = envelope(config, batch, kind="locations")
    with pytest.raises(PermissionError):
        await service.import_envelope(config, travel)
    path = "/v1/mailboxes/" + config["mailbox"]
    await http(client, "PUT", path + "/batches/" + travel["id"], config["upload_token"], travel)
    container.controller.location_repository.configure("cloud-phone", enabled=True)
    await service.poll()
    assert len(container.controller.location_repository.records("cloud-phone")) == 1
    container.controller.location_repository.configure("cloud-phone", enabled=False)
    with pytest.raises(PermissionError):
        await service.import_envelope(config, travel)


async def test_revoke_disconnect_and_idempotent_remote_deletion(pc, relay):
    container, service, config = pc
    client, _, _ = relay
    path = "/v1/mailboxes/" + config["mailbox"]
    value = envelope(config)
    await http(client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value)
    container.controller.metrics_repository.revoke("cloud-phone")
    await service.poll()
    assert not service.sources() and service.vault.get(service.secret_name("cloud-phone")) is None
    assert not service.pairing_text()
    await http(
        client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value, status=401
    )
    await http(client, "DELETE", path, config["read_token"])
    assert (await http(client, "GET", path + "/batches", config["read_token"]))["batches"] == []
    assert not container.controller.metrics_repository.records()


async def test_reregistering_deleted_source_never_reactivates_cloud_credentials(pc):
    container, service, config = pc
    repo = container.controller.metrics_repository
    repo.delete_source("cloud-phone", apply=True)
    repo.enroll(
        MetricSource(source_id="cloud-phone", name="New registration", metric_ids=("steps",)),
        replace_deleted=True,
    )
    assert not repo.source("cloud-phone").revoked
    with pytest.raises(PermissionError, match="pairing was revoked"):
        await service.import_envelope(config, envelope(config))
    await service.poll()
    assert service._load("cloud-phone") is None
    assert not repo.records()


async def test_expiry_quotas_and_persistent_mailboxes(relay, tmp_path):
    client, store, now = relay
    config = await http(client, "POST", "/v1/mailboxes", data={}, status=201)
    config["key"] = b64(KEY)
    value = envelope(config)
    path = "/v1/mailboxes/" + config["mailbox"]
    await http(client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value)
    reopened = MailboxStore(store.path, clock=store.clock)
    with reopened.connection() as db:
        assert db.execute("SELECT count(*) FROM messages").fetchone()[0] == 1
    now[0] += RETENTION + 1
    assert (await http(client, "GET", path + "/batches", config["read_token"]))["batches"] == []
    store.max_bytes = 10
    await http(
        client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value, status=429
    )
    await http(
        client,
        "PUT",
        path + "/batches/" + value["id"],
        config["upload_token"],
        {**value, "extra": "bad"},
        status=400,
    )
    with pytest.raises(ValueError):
        create_app(store, "weak")


async def test_poison_pages_do_not_starve_later_valid_batches(pc, relay):
    container, service, config = pc
    client, _, _ = relay
    path = "/v1/mailboxes/" + config["mailbox"]
    for index in range(12):
        value = seal(KEY, config["mailbox"], f"{index:064x}", "batch", b"invalid-key")
        await http(client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value)
    value = envelope(config)
    await http(client, "PUT", path + "/batches/" + value["id"], config["upload_token"], value)
    await service.poll()
    assert len(container.controller.metrics_repository.records()) == 1
    assert "remain queued" in service.status


async def test_masking_pairing_expiry_and_secrets_excluded_from_export(pc, tmp_path):
    container, service, config = pc
    assert "read_token" not in json.loads(service.pairing_text())
    service.pairing_until = 0
    assert service.pairing_text() == ""
    exported = container.controller.export_local_data(tmp_path / "export.json").read_text()
    for secret in (config["key"], config["upload_token"], config["read_token"], config["mailbox"]):
        assert secret not in exported


async def test_lost_provision_response_retains_cleanup_authority(pc, relay):
    container, service, _ = pc
    container.controller.metrics_repository.enroll(
        MetricSource(source_id="second", name="Second phone", metric_ids=("steps",))
    )
    original = service.transport

    async def lost_response(*args, **kwargs):
        await original(*args, **kwargs)
        raise RelayError("synthetic lost provisioning response")

    service.transport = lost_response
    with pytest.raises(RelayError):
        await service.provision("second", "https://relay.example.com", ADMIN)
    config = service._load("second")
    assert config and "second" in service.sources()
    service.transport = original
    await service.disconnect("second")
    assert service._load("second") is None
    client, _, _ = relay
    await http(
        client,
        "GET",
        "/v1/mailboxes/" + config["mailbox"] + "/batches",
        config["upload_token"],
        status=401,
    )


@pytest.mark.parametrize("scenario", ["redirect", "oversized", "malformed", "array"])
async def test_transport_rejects_redirects_oversized_and_invalid_responses(monkeypatch, scenario):
    import aiohttp

    class Content:
        async def iter_chunked(self, size):
            if scenario == "oversized":
                for _ in range(130):
                    yield b"x" * 65536
            elif scenario == "array":
                yield b"[]"
            else:
                yield b"bad JSON"

    class Response:
        status = 302 if scenario == "redirect" else 200
        content = Content()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    class Session:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            self.connector = kwargs["connector"]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            await self.connector.close()

        def request(self, *args, **kwargs):
            assert kwargs["allow_redirects"] is False
            return Response()

    monkeypatch.setattr(aiohttp, "ClientSession", Session)
    with pytest.raises(RelayError):
        await request("https://relay.example.com", "GET", "/v1/mailboxes", ADMIN)


def test_worker_close_cancels_inflight_and_clears_queued_admin_credentials(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "pc")) as container:
        service = container.controller.metrics_cloud_relay
        service.submit("poll")
        service.close()
        assert service._thread is None
        assert not service._jobs
        assert service.pairing == ""
        container.settings_repository.set("cloud_relay.automatic", False)
        service.submit("poll")
        service.close()
        assert service._thread is None
