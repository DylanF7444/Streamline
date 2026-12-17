"""Read-only Windows media sessions and conservative adjacent-sample accounting."""

from __future__ import annotations

import asyncio
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Event, RLock, Thread
from uuid import uuid4

from personal_hub.playback.contracts import PlaybackInterval, PlaybackSettings, label

MINIMUM_PLAY_SECONDS = 60


@dataclass(frozen=True)
class MediaSample:
    app: str
    title: str
    artist: str = ""
    album: str = ""
    media_kind: str = "unknown"
    position: float | None = None


class WindowsMediaObserver:
    async def sample(self):
        if sys.platform != "win32":
            raise RuntimeError("Windows media sessions are unavailable")
        from winrt.windows.media import MediaPlaybackType
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus,
        )

        result = []
        async with asyncio.timeout(3):
            manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
            sessions = list(manager.get_sessions())
            if len(sessions) > 16:
                raise RuntimeError("Too many media sessions")
            for session in sessions:
                info = session.get_playback_info()
                if (
                    info.playback_status
                    != GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
                ):
                    continue
                properties = await session.try_get_media_properties_async()
                app = session.source_app_user_model_id
                title = label(properties.title or "")[:512]
                if not title or not app or any(c in app for c in "\\/\r\n\x00") or len(app) > 255:
                    continue
                kind = (
                    "music"
                    if properties.playback_type == MediaPlaybackType.MUSIC
                    else "video"
                    if properties.playback_type == MediaPlaybackType.VIDEO
                    else "unknown"
                )
                position = session.get_timeline_properties().position.total_seconds()
                result.append(
                    MediaSample(
                        app,
                        title,
                        label(properties.artist or "")[:512],
                        label(properties.album_title or "")[:512],
                        kind,
                        position,
                    )
                )
        # Several sessions for one app cannot be distinguished reliably without a stable token.
        counts = {s.app: sum(t.app == s.app for t in result) for s in result}
        return tuple(s for s in result if counts[s.app] == 1)


class PlaybackRecorder:
    def __init__(self, repository, device_id):
        self.repository, self.device_id = repository, device_id
        self.previous = {}

    def reset(self):
        self.previous.clear()

    def observe(self, samples, now, monotonic):
        current = {}
        for sample in samples:
            old = self.previous.get(sample.app)
            identity = (sample.app, sample.title, sample.artist, sample.album, sample.media_kind)
            identifier, start = str(uuid4()), now
            played = 0
            if old:
                previous, last, tick, saved_id, first, played_before = old
                elapsed = monotonic - tick
                wall = (now - last).total_seconds()
                repeat = (
                    sample.position is not None
                    and previous.position is not None
                    and sample.position + 2 < previous.position
                )
                if (
                    identity
                    == (
                        previous.app,
                        previous.title,
                        previous.artist,
                        previous.album,
                        previous.media_kind,
                    )
                    and 0 < elapsed <= 15
                    and abs(wall - elapsed) <= 2
                    and not repeat
                ):
                    played = played_before + elapsed
                    if (now - first).total_seconds() > 600:
                        # Keep qualification across bounded chunks of the same play.
                        current[sample.app] = (sample, now, monotonic, identifier, start, played)
                        continue
                    if played < MINIMUM_PLAY_SECONDS:
                        current[sample.app] = (sample, now, monotonic, saved_id, first, played)
                        continue
                    record = PlaybackInterval(
                        session_id=saved_id,
                        device_id=self.device_id,
                        platform="windows",
                        app=sample.app,
                        title=sample.title,
                        artist=sample.artist,
                        album=sample.album,
                        media_kind=sample.media_kind,
                        start=first,
                        end=now,
                    )
                    if self.repository.save(record):
                        identifier, start = saved_id, first
                    else:
                        played = 0
            current[sample.app] = (sample, now, monotonic, identifier, start, played)
        self.previous = current


class PlaybackRuntime:
    def __init__(
        self, repository, settings_repository, device_id, *, blocked=lambda: False, observer=None
    ):
        self.repository, self.settings_repository = repository, settings_repository
        self.blocked, self.observer = blocked, observer or WindowsMediaObserver()
        self.recorder = PlaybackRecorder(repository, device_id)
        self.guard, self.stop_event = RLock(), Event()
        self.thread = None
        self.settings = PlaybackSettings.model_validate(
            settings_repository.get("playback.settings", {})
        )
        self.generation = 0
        self.state = "Paused"
        self.current = ()

    def configure(self, settings):
        # Explicit settings saves may wait for storage; never hold the sampling
        # guard while waiting for the database (privacy clearing must stay quick).
        self.settings_repository.set("playback.settings", settings.model_dump(mode="json"))
        with self.guard:
            self.settings = settings
            self.generation += 1
            self.recorder.reset()
            self.current = ()
        self.start()

    def start(self):
        if self.thread is None:
            self.thread = Thread(target=self.run, name="HubMediaPlayback", daemon=True)
            self.thread.start()

    def run(self):
        loop = asyncio.new_event_loop()
        try:
            while not self.stop_event.is_set():
                loop.run_until_complete(self.poll())
                self.stop_event.wait(5)
        finally:
            loop.close()

    async def poll(self):
        with self.guard:
            generation = self.generation
            if not self.settings.enabled or self.blocked() or self.stop_event.is_set():
                self.current = ()
                self.recorder.reset()
                self.state = "Paused"
                return
        try:
            samples = await self.observer.sample()
            database_lock = self.repository.database.operation_lock
            if not database_lock.acquire(blocking=False):
                with self.guard:
                    self.current = ()
                    self.recorder.reset()
                    self.state = "Waiting for local history storage"
                return
            try:
                with self.guard:
                    if generation != self.generation or self.blocked() or self.stop_event.is_set():
                        self.current = ()
                        self.recorder.reset()
                        return
                    samples = tuple(
                        s for s in samples if s.app.casefold() not in self.settings.excluded_apps
                    )
                    self.recorder.observe(samples, datetime.now(UTC), time.monotonic())
                    self.current = samples
                    self.state = "Recording" if samples else "Waiting for a supported player"
            finally:
                database_lock.release()
        except Exception:
            with self.guard:
                self.current = ()
                self.recorder.reset()
                self.state = "Media sessions unavailable; check Windows support and local storage"

    def clear_transient(self):
        with self.guard:
            self.generation += 1
            self.current = ()
            self.recorder.reset()

    def close(self):
        self.stop_event.set()
        self.clear_transient()
        if self.thread:
            self.thread.join(4)
