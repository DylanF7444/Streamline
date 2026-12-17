"""Offline favicon validation, lease gates, retention and timing integration."""

import base64
import io
import json
import struct
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from personal_hub.browser_time import favicons
from personal_hub.browser_time.bridge import BrowserTimeRuntime, read_json, receive, write_json
from personal_hub.browser_time.contracts import BrowserSample, BrowserTimeSettings
from personal_hub.browser_time.favicons import FaviconStore
from personal_hub.browser_time.native_host import read_message
from personal_hub.screen_time.collector import Observation

PIXELS = bytes([255, 80, 40, 255]) * 1024
ENCODED = base64.b64encode(PIXELS).decode("ascii")


def test_pixels_are_strict_and_framing_remains_bounded():
    payload = dict(browser="chrome", domain="example.com", favicon=ENCODED, favicon_lease="a" * 32)
    assert BrowserSample(**payload).favicon == ENCODED
    for change in (
        {"favicon": "https://example.com/favicon.ico"},
        {"favicon": "!" * 5464},
        {"favicon": base64.b64encode(b"x" * 4097).decode()},
        {"favicon": 123},
        {"domain": None},
        {"favicon_lease": None},
        {"favicon_lease": "../escape"},
    ):
        with pytest.raises(ValidationError):
            BrowserSample(**(payload | change))
    encoded = json.dumps(payload).encode()
    assert read_message(io.BytesIO(struct.pack("<I", len(encoded)) + encoded)) == payload
    with pytest.raises(ValueError):
        read_message(io.BytesIO(struct.pack("<I", 8193)))


def test_cache_is_private_bounded_atomic_and_reusable_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(favicons, "ICON_LIMIT", 2)
    store = FaviconStore(tmp_path)
    store.save("one.org", ENCODED, now=100)
    store.save("two.org", ENCODED, now=101)
    store.save("three.org", ENCODED, now=102)
    assert store.read("one.org") is None
    assert store.read("two.org") == PIXELS
    assert len(list(store.root.iterdir())) == 2
    assert "two.org" not in str(store.path("two.org"))
    assert store.fresh("two.org", 102)
    assert not store.fresh("two.org", 102 + favicons.ICON_MAX_AGE)
    assert FaviconStore(tmp_path).read("two.org") == PIXELS
    store.path("two.org").write_bytes(b"invalid")
    assert store.read("two.org") is None
    assert store.signature("two.org") is None
    with pytest.raises(ValueError):
        store.save("../../escape", ENCODED)
    store.clear()
    assert not list(store.root.iterdir())


class FakeRepository:
    def __init__(self):
        self.records = []

    def save(self, record):
        self.records.append(record)
        return record

    def summary(self, *_args):
        return {}


def runtime_at(tmp_path):
    runtime = BrowserTimeRuntime(
        tmp_path, FakeRepository(), BrowserTimeSettings(excluded_domains=("blocked.org",))
    )
    base = datetime(2026, 12, 16, tzinfo=UTC).timestamp()
    runtime.start()
    runtime.tick(Observation("chrome.exe"), now=base, monotonic=0)
    return runtime, base


def test_only_fresh_eligible_foreground_samples_persist_icons(tmp_path):
    runtime, base = runtime_at(tmp_path)
    sample = dict(browser="chrome", domain="example.com")
    response = receive(runtime.root, sample, now=base + 1)
    assert response["favicon_request"] == {"domain": "example.com", "lease": runtime.generation}
    payload = sample | {"favicon": ENCODED, "favicon_lease": runtime.generation}
    receive(runtime.root, payload, now=base + 2)
    runtime.tick(Observation("chrome.exe"), now=base + 2, monotonic=2)
    assert runtime.icons.read("example.com") == PIXELS
    assert "favicon_request" not in receive(runtime.root, sample, now=base + 3)
    assert FaviconStore(tmp_path).read("example.com") == PIXELS
    runtime.icons.clear()
    receive(runtime.root, payload, now=base + 4)
    runtime.tick(Observation("chrome.exe", 180), now=base + 4, monotonic=4)
    assert runtime.icons.read("example.com") is None
    runtime.tick(Observation("chrome.exe"), now=base + 5, monotonic=5)
    receive(runtime.root, payload, now=base + 6)
    runtime.tick(Observation("editor.exe"), now=base + 6, monotonic=6)
    assert runtime.icons.read("example.com") is None


def test_private_excluded_expired_and_rotated_leases_cannot_persist_icons(tmp_path):
    runtime, base = runtime_at(tmp_path)
    sample = dict(
        browser="chrome", domain="example.com", favicon=ENCODED, favicon_lease=runtime.generation
    )
    runtime.set_private(True)
    assert "favicon_request" not in receive(runtime.root, sample, now=base + 1)
    assert read_json(runtime.root / "chrome.json")["sample"]["favicon"] is None
    runtime.tick(Observation("chrome.exe"), now=base + 1, monotonic=1)
    assert runtime.icons.read("example.com") is None
    runtime.set_private(False)
    runtime.tick(Observation("chrome.exe"), now=base + 2, monotonic=2)
    assert "favicon_request" not in receive(
        runtime.root, sample | {"domain": "sub.blocked.org"}, now=base + 3
    )
    runtime.tick(Observation("chrome.exe"), now=base + 3, monotonic=3)
    assert runtime.icons.read("sub.blocked.org") is None
    assert receive(runtime.root, sample, now=base + 100) == {"recording": False}
    runtime.pause()
    runtime.start()
    runtime.tick(Observation("chrome.exe"), now=base + 4, monotonic=4)
    receive(runtime.root, sample, now=base + 5)
    assert read_json(runtime.root / "chrome.json")["sample"]["favicon"] is None
    runtime.tick(Observation("chrome.exe"), now=base + 5, monotonic=5)
    assert runtime.icons.read("example.com") is None
    runtime.tick(Observation("chrome.exe"), locked=True, now=base + 6, monotonic=6)
    assert not runtime.running


def test_replayed_mailbox_and_icon_storage_failure_do_not_break_timing(tmp_path, monkeypatch):
    runtime, base = runtime_at(tmp_path)
    payload = dict(
        browser="chrome", domain="example.com", favicon=ENCODED, favicon_lease=runtime.generation
    )
    receive(runtime.root, payload, now=base + 1)
    old = read_json(runtime.root / "chrome.json")
    runtime.pause()
    runtime.start()
    write_json(runtime.root / "chrome.json", old)
    runtime.tick(Observation("chrome.exe"), now=base + 2, monotonic=2)
    assert runtime.icons.read("example.com") is None
    payload["favicon_lease"] = runtime.generation

    def fail(*_args, **_kwargs):
        raise OSError("unavailable")

    monkeypatch.setattr(runtime.icons, "save", fail)
    for second in (3, 8, 13):
        receive(runtime.root, payload, now=base + second)
        runtime.tick(Observation("chrome.exe"), now=base + second, monotonic=second)
    assert runtime.running
    assert runtime.recorder.repository.records
