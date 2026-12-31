"""Count deliberate foreground-app changes without reading any window content."""

import time
from datetime import UTC, datetime

from personal_hub.screen_time.contracts import ScreenTimeSettings
from personal_hub.screen_time.events import CAPTURE_TOOLS, ObservedSwitch

# An app must stay in front this long, so Alt+Tab passes and brief popups are skipped.
MIN_STAY_SECONDS = 1.0
SAVE_INTERVAL_SECONDS = 60.0
# Windows surfaces that can own the foreground without being an app the user chose.
SYSTEM_SURFACES = CAPTURE_TOOLS | frozenset(
    {
        "lockapp.exe",
        "logonui.exe",
        "searchhost.exe",
        "shellexperiencehost.exe",
        "startmenuexperiencehost.exe",
    }
)


class SwitchRecorder:
    """Turn foreground observations into switches, saved in small batches.

    The first app after recording starts is only a starting point. Locking, idling and
    system surfaces keep the last app, so returning to the same app is not a switch.
    """

    def __init__(self, repository, device_id, settings=None):
        self.repository, self.device_id = repository, device_id
        self.settings = settings or ScreenTimeSettings()
        self.last = None
        self.candidate = None
        self.pending = []
        self.pending_since = None

    def interrupt(self):
        """Drop an unconfirmed stay without forgetting the last app."""
        self.candidate = None

    def stop(self):
        self.last = self.candidate = None

    def observe(self, observation, *, now=None, monotonic=None):
        """Return seconds until an unconfirmed stay should be checked, or None."""
        now = now or datetime.now(UTC)
        monotonic = time.monotonic() if monotonic is None else monotonic
        app = observation.app
        if (
            not app
            or app in SYSTEM_SURFACES
            or app in self.settings.excluded_apps
            or observation.idle_seconds >= self.settings.idle_seconds
            or app == self.last
        ):
            self.candidate = None
            return None
        if self.last is None:
            self.last = app
            return None
        if self.candidate is None or self.candidate[0] != app:
            self.candidate = (app, now, monotonic)
            return MIN_STAY_SECONDS
        remaining = MIN_STAY_SECONDS - (monotonic - self.candidate[2])
        if remaining > 0:
            return remaining
        if self.pending_since is None:
            self.pending_since = monotonic
        self.pending.append(ObservedSwitch(self.candidate[1], app))
        self.last, self.candidate = app, None
        return None

    def due(self, *, monotonic=None):
        monotonic = time.monotonic() if monotonic is None else monotonic
        return bool(self.pending) and monotonic - self.pending_since >= SAVE_INTERVAL_SECONDS

    def flush(self):
        if not self.pending:
            return
        batch, self.pending, self.pending_since = self.pending, [], None
        self.repository.record_switches(self.device_id, batch)
