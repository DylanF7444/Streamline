"""Automatic slices publish continuously recorded history in batches, other edits at once."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.storage.database import HubSyncV2StreamRow
from personal_hub.sync.v2.runtime import BATCH_INTERVAL
from personal_hub.tasks.contracts import HubTask

START = datetime(2027, 1, 1, 9, tzinfo=UTC)


@pytest.fixture
def hub(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "desktop")) as container:
        hub = container.controller
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        hub.history_sync.configure("usage", True)
        hub.sync_now(now=START - timedelta(hours=2))
        hub.upgrade_incremental_sync()
        for _ in range(32):
            if not progress(hub)["catch_up_pending"]:
                break
            hub.sync_now(now=START - timedelta(hours=1))
        yield hub


def progress(hub):
    return hub.settings_repository.get("sync.v2.progress")


def record(hub, minute):
    start = START + timedelta(minutes=minute)
    assert hub.screen_time_repository.save(
        ScreenTimeSession(app=f"app{minute}.exe", start=start, end=start + timedelta(seconds=40))
    )


def automatic(hub, minute):
    """Run automatic slices until the scheduler would wait for its next interval."""
    for count in range(1, 9):
        hub.sync_now(now=START + timedelta(minutes=minute), automatic=True)
        if not progress(hub)["catch_up_pending"]:
            return count
    raise AssertionError("A held batch must not keep the scheduler running.")


def sequences(hub, collection):
    with hub.database.session() as session:
        row = session.scalar(
            select(HubSyncV2StreamRow).where(HubSyncV2StreamRow.collection == collection)
        )
        return row.local_sequence, row.published_sequence


def test_automatic_slices_batch_screen_time_without_delaying_tasks(hub, tmp_path):
    objects = tmp_path / "shared/.personal-hub-sync-v2/objects"

    def files():
        return len(list(objects.glob("*/*.object")))

    record(hub, 0)
    automatic(hub, 0)
    assert sequences(hub, "app_usage") == (1, 1)

    before = files()
    for minute in range(1, 15):
        record(hub, minute)
        assert automatic(hub, minute) == 1
    assert sequences(hub, "app_usage") == (15, 1)
    assert files() == before
    assert "sent about every 15 minutes" in progress(hub)["message"]

    hub.task_repository.add(HubTask(title="Synthetic"))
    automatic(hub, 14)
    assert sequences(hub, "tasks") == (1, 1)
    assert sequences(hub, "app_usage") == (15, 1)

    before = files()
    automatic(hub, 15)
    assert sequences(hub, "app_usage") == (15, 15)
    # Fourteen minutes of history: one data, one commit and one index file.
    assert files() == before + 3


def test_manual_sync_sends_a_held_batch_at_once(hub):
    record(hub, 0)
    automatic(hub, 0)
    record(hub, 1)
    automatic(hub, 1)
    assert sequences(hub, "app_usage") == (2, 1)
    hub.sync_now(now=START + timedelta(minutes=2))
    assert sequences(hub, "app_usage") == (2, 2)


@pytest.mark.parametrize("saved", ["not a time", 5, (START + timedelta(days=3)).isoformat()])
def test_a_damaged_or_future_batch_time_never_holds_the_queue(hub, saved):
    record(hub, 0)
    automatic(hub, 0)
    record(hub, 1)
    hub.settings_repository.set("sync.v2.batch_published_at", saved)
    automatic(hub, 1)
    assert sequences(hub, "app_usage") == (2, 2)
    assert timedelta(minutes=15) == BATCH_INTERVAL


def test_an_interrupted_batch_is_finished_without_waiting(hub, monkeypatch):
    from personal_hub.sync.v2.journal import SyncJournal
    from personal_hub.sync.v2.transport import TransportError

    record(hub, 0)
    automatic(hub, 0)
    record(hub, 1)

    def unavailable(*_args, **_kwargs):
        raise TransportError("synthetic folder failure")

    with monkeypatch.context() as patch:
        patch.setattr(SyncJournal, "publish_next", unavailable)
        hub.sync_now(now=START + timedelta(minutes=2))
    assert sequences(hub, "app_usage") == (2, 1)
    automatic(hub, 3)
    assert sequences(hub, "app_usage") == (2, 2)
