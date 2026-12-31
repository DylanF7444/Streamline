"""Phone icon decoration follows approved usage without changing native revisions."""

import base64
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from uuid import uuid4

import pytest
from pydantic import ValidationError
from test_device_sync import DAY, PASSWORD, peers, phone, share  # noqa: F401

from personal_hub.browser_time import favicons
from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.browser_time.favicons import FaviconStore
from personal_hub.phone_app_icons import PhoneAppIconStore
from personal_hub.sync.contracts import SyncRecord, SyncSnapshot, SyncTombstone
from personal_hub.sync.history import HistoryPayload, identity
from personal_hub.sync.service import merge_snapshots

PIXELS = bytes([20, 120, 240, 255]) * 1024
ENCODED = base64.b64encode(PIXELS).decode("ascii")


def snapshot(hub, batch, *, pixels=ENCODED, label=None):
    value = batch.records[0]
    return SyncSnapshot(
        device_id="a" * 32,
        generated_at=datetime.now(UTC),
        records=(
            SyncRecord(
                collection="phone_usage",
                record_id=identity("phone_usage", [batch.source_id, str(value.record_id)]),
                updated_at=datetime.now(UTC),
                payload={
                    "origin": batch.source_id,
                    "source_id": batch.source_id,
                    "data": value.model_dump(mode="json"),
                    "icon_rgba": pixels,
                    **({"app_label": label} if label is not None else {}),
                },
            ),
        ),
    )


def apply(hub, value):
    hub.history_sync.apply(value, hub.history_sync.validate(value))


def test_incremental_upgrade_preserves_approved_phone_labels_and_icons_without_resurrecting_cleared_cache(
    peers,  # noqa: F811
):
    import json

    from sqlalchemy import select

    from personal_hub.storage.database import HubSyncV2OperationRow, HubSyncV2StreamRow

    a, b = (peer.controller for peer in peers)
    batch = phone(a)
    share(a, b, categories=("usage",))
    apply(a, snapshot(a, batch, label="Reader"))
    a.upgrade_incremental_sync(PASSWORD)
    with a.database.session() as session:
        row = session.scalar(
            select(HubSyncV2OperationRow)
            .join(
                HubSyncV2StreamRow,
                HubSyncV2StreamRow.stream_key == HubSyncV2OperationRow.stream_key,
            )
            .where(HubSyncV2StreamRow.collection == "phone_usage")
            .order_by(HubSyncV2OperationRow.sequence.desc())
        )
        payload = json.loads(row.operation_json)["payload"]
        assert payload["icon_rgba"] == ENCODED and payload["app_label"] == "Reader"
    icons = a.phone_usage_repository.icons
    key = icons.key(batch.source_id, batch.records[0].app)
    icons.clear()
    a.phone_usage_repository.configure(batch.source_id, True)
    revised = batch.records[0].model_copy(
        update={
            "duration_millis": batch.records[0].duration_millis + 1000,
            "revision": batch.records[0].revision + 1,
        }
    )
    a.phone_usage_repository.ingest(batch.model_copy(update={"records": (revised,)}))
    a.sync_now(PASSWORD)
    with a.database.session() as session:
        row = session.scalar(
            select(HubSyncV2OperationRow)
            .join(
                HubSyncV2StreamRow,
                HubSyncV2StreamRow.stream_key == HubSyncV2OperationRow.stream_key,
            )
            .where(HubSyncV2StreamRow.collection == "phone_usage")
            .order_by(HubSyncV2OperationRow.sequence.desc())
        )
        assert "icon_rgba" not in json.loads(row.operation_json)["payload"]
    assert icons.read(key) is None and icons.read_label(key) is None


def test_phone_pixels_are_bounded_private_and_source_specific(tmp_path, monkeypatch):
    monkeypatch.setattr(favicons, "ICON_LIMIT", 2)
    icons = PhoneAppIconStore(tmp_path)
    key = icons.key("phone", "org.reader")
    icons.save(key, ENCODED, now=1)
    icons.save(icons.key("other", "org.reader"), ENCODED, now=2)
    assert PhoneAppIconStore(tmp_path).read(key) == PIXELS
    assert "org.reader" not in str(icons.path(key))
    icons.clear_source("phone")
    assert icons.read(key) is None
    assert icons.read(icons.key("other", "org.reader")) == PIXELS
    for app in ("../escape", "https://icon.org", "org/app"):
        with pytest.raises(ValueError):
            icons.key("phone", app)
    icons.save(key, ENCODED, now=3)
    icons.save(icons.key("third", "org.reader"), ENCODED, now=4)
    assert len(list(icons.root.iterdir())) == 2
    assert icons.read(icons.key("other", "org.reader")) is None


@pytest.mark.parametrize("pixels", ["https://icon.org", "!" * 5464, 5])
def test_phone_icon_contract_rejects_urls_invalid_pixels_and_types(pixels):
    with pytest.raises(ValidationError):
        HistoryPayload(origin="phone", source_id="phone", data={}, icon_rgba=pixels)


def test_icons_require_usage_permission_and_forward_once_per_app(peers):  # noqa: F811
    a, b = (p.controller for p in peers)
    batch = phone(a)
    incoming = snapshot(a, batch, label="Reader")
    icons = a.phone_usage_repository.icons
    key = icons.key("phone", batch.records[0].app)
    with pytest.raises(ValueError, match="not approved"):
        apply(a, incoming)
    assert icons.read(key) is None
    assert icons.read_label(key) is None
    share(a, b, categories=("usage",))
    apply(a, incoming)
    assert icons.read(key) == PIXELS
    assert icons.read_label(key) == "Reader"
    assert a.phone_usage_repository.records(DAY, DAY) == (("phone", batch.records[0]),)
    # Additional dates for the same package must not repeat the pixels in a shard.
    extra = batch.records[0].model_copy(
        update={"record_id": uuid4(), "day": DAY + timedelta(days=1)}
    )
    a.phone_usage_repository.configure("phone", True)
    a.phone_usage_repository.ingest(batch.model_copy(update={"records": (extra,)}))
    records, _ = a.history_sync.export(datetime.now(UTC))
    assert sum("icon_rgba" in r.payload for r in records) == 1
    assert sum("app_label" in r.payload for r in records) == 1
    a.sync_now(PASSWORD)
    b.sync_now(PASSWORD)
    assert b.phone_usage_repository.icons.read(key) == PIXELS
    assert b.phone_usage_repository.icons.read_label(key) == "Reader"
    assert not b.phone_usage_repository.permission("phone")
    # Native history/export stays independent of disposable decoration.
    assert "icon_rgba" not in b.phone_usage_repository.records(DAY, DAY)[0][1].model_dump()


def test_shared_websites_carry_cached_icons_without_website_requests(peers):  # noqa: F811
    a, b = (p.controller for p in peers)
    share(a, b, categories=("usage",))
    start = datetime(2026, 12, 22, 12, tzinfo=UTC)
    for i in range(2):
        a.browser_time_repository.save(
            BrowserTimeSession(
                browser="chrome",
                domain="example.org",
                start=start + timedelta(minutes=i),
                end=start + timedelta(minutes=i + 1),
            )
        )
    FaviconStore(a.settings.data_dir).save("example.org", ENCODED)
    records, _ = a.history_sync.export(datetime.now(UTC))
    assert sum("icon_rgba" in r.payload for r in records) == 1
    a.sync_now(PASSWORD)
    b.sync_now(PASSWORD)
    assert FaviconStore(b.settings.data_dir).read("example.org") == PIXELS
    b.history_sync.configure("usage", False)
    assert not b.history_sync.export(datetime.now(UTC))[0]


def test_deleted_history_and_sources_clear_icons_and_block_replay(peers):  # noqa: F811
    hub = peers[0].controller
    share(hub, categories=("usage",))
    batch = phone(hub)
    incoming = snapshot(hub, batch, label="Reader")
    apply(hub, incoming)
    icons = hub.phone_usage_repository.icons
    key = icons.key("phone", batch.records[0].app)
    hub.phone_usage_repository.delete(DAY, DAY, source_id="phone", apply=True)
    assert icons.read(key) is None
    assert icons.read_label(key) is None
    apply(hub, incoming)
    assert icons.read(key) is None
    assert not hub.phone_usage_repository.records(DAY, DAY)
    # A source deletion also clears its independent derived pixel cache.
    icons.save(key, ENCODED)
    hub.metrics_repository.delete_source("phone", apply=True)
    assert icons.read(key) is None


@pytest.mark.parametrize("label", ["", " " * 3, "a" * 161, "Bad\nName", "Bad\u202eName", 5])
def test_phone_labels_reject_unsafe_or_unbounded_text(label):
    with pytest.raises(ValidationError):
        HistoryPayload(origin="phone", source_id="phone", data={}, app_label=label)


def test_phone_labels_are_source_specific_and_clear_with_cache(tmp_path):
    icons = PhoneAppIconStore(tmp_path)
    key = icons.key("phone", "org.reader")
    other = icons.key("other", "org.reader")
    icons.save_label(key, "Reader")
    icons.save_label(other, "閱讀器")
    assert icons.read_label(key) == "Reader"
    assert PhoneAppIconStore(tmp_path).read_label(other) == "閱讀器"
    icons.clear_source("phone")
    assert icons.read_label(key) is None
    assert icons.read_label(other) == "閱讀器"
    icons.clear()
    assert icons.read_label(other) is None


def test_app_metadata_survives_daily_deletion_and_repeated_exports(peers):  # noqa: F811
    hub = peers[0].controller
    share(hub, categories=("usage",))
    batch = phone(hub)
    first = batch.records[0]
    retained = first.model_copy(update={"record_id": uuid4(), "day": DAY + timedelta(days=1)})
    hub.phone_usage_repository.configure(batch.source_id, True)
    hub.phone_usage_repository.ingest(batch.model_copy(update={"records": (first, retained)}))
    incoming = snapshot(hub, batch, label="Reader")
    hub.phone_usage_repository.delete(DAY, DAY, source_id=batch.source_id, apply=True)
    records, tombstones = hub.history_sync.export(datetime.now(UTC))
    local = SyncSnapshot(
        device_id="b" * 32,
        generated_at=datetime.now(UTC),
        records=tuple(records),
        tombstones=tuple(tombstones),
    )
    merged, _ = merge_snapshots((local, incoming), profile_id="fixture", device_id=local.device_id)
    active = [r for r in merged.records if r.collection == "phone_usage"]
    assert len(active) == 1 and active[0].payload["data"]["record_id"] == str(retained.record_id)
    assert active[0].payload["app_label"] == "Reader"
    apply(hub, merged)
    icons = hub.phone_usage_repository.icons
    key = icons.key(batch.source_id, first.app)
    for _ in range(2):
        hub.history_sync.export(datetime.now(UTC))
        apply(hub, merged)
        assert icons.read(key) == PIXELS and icons.read_label(key) == "Reader"
    assert not hub.phone_usage_repository.records(DAY, DAY)
    # Once all usage is deleted, metadata has no surviving row to attach to.
    erased = local.model_copy(
        update={
            "records": tuple(r for r in local.records if r.collection != "phone_usage"),
            "tombstones": (
                *local.tombstones,
                SyncTombstone(
                    collection="phone_usage",
                    record_id=active[0].record_id,
                    deleted_at=datetime.now(UTC),
                ),
            ),
        }
    )
    deleted, _ = merge_snapshots(
        (erased, merged, incoming), profile_id="fixture", device_id=local.device_id
    )
    assert not any(r.collection == "phone_usage" for r in deleted.records)


def test_shared_deletion_and_storage_failure_do_not_restore_or_lose_usage(peers, monkeypatch):  # noqa: F811
    hub = peers[0].controller
    share(hub, categories=("usage",))
    batch = phone(hub)
    incoming = snapshot(hub, batch)
    icons = hub.phone_usage_repository.icons

    def fail(*args, **kwargs):
        raise OSError("unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(icons, "save", fail)
        apply(hub, incoming)
    assert hub.phone_usage_repository.records(DAY, DAY)
    apply(hub, incoming)
    key = icons.key("phone", batch.records[0].app)
    assert icons.read(key) == PIXELS
    removed = incoming.model_copy(
        update={
            "records": (),
            "tombstones": (
                SyncTombstone(
                    collection="phone_usage",
                    record_id=incoming.records[0].record_id,
                    deleted_at=datetime.now(UTC),
                ),
            ),
        }
    )
    apply(hub, removed)
    apply(hub, incoming)
    assert icons.read(key) is None
    assert not hub.phone_usage_repository.records(DAY, DAY)


def test_deletion_during_icon_receipt_cannot_leave_pixels_after_erasing_history(peers, monkeypatch):  # noqa: F811
    hub = peers[0].controller
    share(hub, categories=("usage",))
    batch = phone(hub)
    incoming = snapshot(hub, batch)
    parsed = hub.history_sync.validate(incoming)
    icons = hub.phone_usage_repository.icons
    saving, release, deleting, deleted = Event(), Event(), Event(), Event()
    failures = []
    original = icons.save

    def save(*args, **kwargs):
        saving.set()
        assert release.wait(10)
        original(*args, **kwargs)

    def receive():
        try:
            hub.history_sync.apply(incoming, parsed)
        except Exception as error:
            failures.append(error)

    def erase():
        deleting.set()
        try:
            hub.phone_usage_repository.delete(DAY, DAY, source_id="phone", apply=True)
            deleted.set()
        except Exception as error:
            failures.append(error)

    monkeypatch.setattr(icons, "save", save)
    receiving = Thread(target=receive)
    removing = Thread(target=erase)
    receiving.start()
    try:
        assert saving.wait(10)
        removing.start()
        assert deleting.wait(10)
        assert not deleted.wait(0.2)
    finally:
        release.set()
        receiving.join(10)
        if removing.ident is not None:
            removing.join(10)
    assert not failures and not receiving.is_alive() and not removing.is_alive()
    assert deleted.is_set()
    assert icons.read(icons.key("phone", batch.records[0].app)) is None
    assert not hub.phone_usage_repository.records(DAY, DAY)
