"""Automatic sync pacing: collectors cannot keep slices running, and idle slices stay quiet."""

import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from personal_hub.sync.automation import (
    CHANGE_SYNC_DEBOUNCE_SECONDS,
    CHANGE_SYNC_MIN_SPACING_SECONDS,
    SyncAutomation,
)
from personal_hub.sync.contracts import SyncResult


class _Settings(dict):
    def get(self, key, default=None):
        return super().get(key, default)

    def set(self, key, value):
        self[key] = value


class _Hub:
    def __init__(self, *, incremental=True, applied=0):
        self.settings_repository = _Settings(
            {
                "sync.automatic": True,
                "sync.automatic_interval": 1,
                "sync.v2.enabled": incremental,
                "sync.profile_id": "profile",
                "sync.automatic_context": ["folder", False, "profile"],
            }
        )
        self.database = SimpleNamespace(
            sync_change_revision=0, settings_revision=0, operation_lock=threading.RLock()
        )
        self.settings = SimpleNamespace(privacy_masking=False)
        self.sync_service = SimpleNamespace(device_id=lambda: "device")
        self.is_closed = self.metrics_locked = self.network_refresh_paused = False
        self.applied = applied
        self.calls = []

    def sync_status(self, inspect_folder=True):
        return SimpleNamespace(enabled=True, endpoint="folder", passphrase_required=False)

    def sync_now(self, passphrase, **_):
        self.calls.append(passphrase)
        return SyncResult(
            profile_id="profile", completed_at=datetime.now(UTC), record_count=self.applied
        )

    def save_sync_recovery_checkpoint(self, passphrase, **_):
        raise AssertionError("no recovery checkpoint is pending")


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _finish(automation):
    automation.thread.join(5)
    assert not automation.thread.is_alive()


def test_collector_writes_cannot_start_slices_more_often_than_the_spacing():
    hub, clock = _Hub(), _Clock()
    automation = SyncAutomation(hub, vault=None, clock=clock)
    automation.tick()
    _finish(automation)
    assert len(hub.calls) == 1
    started = clock.now

    # A collector checkpoints every few seconds; each one is a native change.
    while clock.now + 5 < started + CHANGE_SYNC_MIN_SPACING_SECONDS:
        clock.now += 5
        hub.database.sync_change_revision += 1
        automation.tick()
        assert automation.thread is None or not automation.thread.is_alive()
    assert len(hub.calls) == 1

    clock.now = started + CHANGE_SYNC_MIN_SPACING_SECONDS
    automation.tick()
    _finish(automation)
    assert len(hub.calls) == 2


def test_an_isolated_edit_still_publishes_after_the_short_debounce():
    hub, clock = _Hub(), _Clock()
    automation = SyncAutomation(hub, vault=None, clock=clock)
    automation.tick()
    _finish(automation)
    clock.now += CHANGE_SYNC_MIN_SPACING_SECONDS + 10
    hub.database.sync_change_revision += 1
    automation.tick()
    assert len(hub.calls) == 1
    clock.now += CHANGE_SYNC_DEBOUNCE_SECONDS
    automation.tick()
    _finish(automation)
    assert len(hub.calls) == 2


@pytest.mark.parametrize(
    ("incremental", "applied", "render"),
    [(True, 0, False), (True, 3, True), (False, 0, True)],
)
def test_only_slices_that_bring_peer_data_ask_the_desktop_to_rerender(incremental, applied, render):
    hub = _Hub(incremental=incremental, applied=applied)
    automation = SyncAutomation(hub, vault=None, clock=_Clock())
    automation.tick()
    _finish(automation)
    assert automation.completed
    assert automation.render_needed is render


def test_explicit_requests_always_rerender_after_an_idle_slice():
    hub = _Hub(applied=0)
    automation = SyncAutomation(hub, vault=None, clock=_Clock())
    automation.tick()
    _finish(automation)
    assert automation.render_needed is False
    automation.request_sync("")
    assert automation.render_needed is True
    automation.close()
