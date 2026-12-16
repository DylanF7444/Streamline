"""Opt-in bounded background sync; secrets stay in the device's Hub vault."""

import hashlib
import threading
import time

from personal_hub.sync.crypto import validate_sync_passphrase


class SyncAutomation:
    def __init__(self, controller, vault, *, clock=time.monotonic):
        self.hub, self.vault, self.clock = controller, vault, clock
        self.thread = None
        self.next_attempt = 0
        self.status = "Automatic sync is off."
        self.completed = False
        self.manual_result = None
        self.stopping = threading.Event()

    def blocked(self):
        return (
            self.stopping.is_set()
            or self.hub.is_closed
            or self.hub.metrics_locked
            or self.hub.network_refresh_paused
            or self.hub.settings.privacy_masking
        )

    def context(self):
        # Identity checks also run inside the rebase's database lock. They need
        # saved configuration, never a potentially disconnected folder probe.
        status = self.hub.sync_status(inspect_folder=False)
        return (
            status.endpoint,
            status.passphrase_required,
            self.hub.settings_repository.get("sync.profile_id"),
        )

    def secret_name(self, context):
        return "shared-sync-" + hashlib.sha256(repr(context).encode()).hexdigest()[:40]

    def configure(self, enabled, interval=5, passphrase=""):
        if type(enabled) is not bool or interval not in {1, 5, 15, 30, 60}:
            raise ValueError("choose an automatic sync interval")
        settings = self.hub.settings_repository
        previous = settings.get("sync.automatic_context")
        if enabled:
            if self.blocked() or not self.hub.sync_status().enabled:
                raise ValueError("configure sync, resume network refresh and unlock Hub first")
            if self.hub.sync_service.passphrase_required():
                validate_sync_passphrase(passphrase)
            # Validate the profile and passphrase before storing unattended authority.
            self.hub.sync_now(passphrase, allowed=lambda: not self.blocked())
            context = self.context()
            if context[1]:
                self.vault.set(self.secret_name(context), passphrase)
            settings.set("sync.automatic_context", list(context))
            if isinstance(previous, list) and len(previous) == 3 and previous != list(context):
                self.vault.delete(self.secret_name(tuple(previous)))
        else:
            settings.set("sync.automatic", False)
            if isinstance(previous, list) and len(previous) == 3:
                self.vault.delete(self.secret_name(tuple(previous)))
            settings.delete("sync.automatic_context")
        settings.set("sync.automatic_interval", interval)
        settings.set("sync.automatic", enabled)
        self.next_attempt = 0
        self.status = "Automatic sync enabled." if enabled else "Automatic sync is off."

    def tick(self):
        if self.thread and self.thread.is_alive():
            return
        settings = self.hub.settings_repository
        if self.blocked():
            self.status = (
                "Automatic sync is paused while Hub is locked, masked or network refresh is paused."
            )
            return
        if settings.get("sync.automatic", False) is not True:
            return
        if self.clock() < self.next_attempt:
            return
        interval = settings.get("sync.automatic_interval", 5)
        self.next_attempt = self.clock() + (interval if interval in {1, 5, 15, 30, 60} else 5) * 60
        self.status = "Automatic sync is running…"

        def run():
            try:
                # Folder validation can block on disconnected network drives.
                # Keep the entire preflight off the desktop timer's thread.
                if self.blocked():
                    return
                if not self.hub.sync_status().enabled:
                    self.status = "Automatic sync is waiting for shared-folder sync to be enabled."
                    return
                context = self.context()
                if settings.get("sync.automatic_context") != list(context):
                    self.status = "Sync folder or protection changed. Enable automatic sync again."
                    return
                if self.blocked() or context != self.context():
                    return
                passphrase = self.vault.get(self.secret_name(context)) if context[1] else ""
                if context[1] and not passphrase:
                    raise ValueError("missing sync secret")
                self.hub.sync_now(
                    passphrase,
                    allowed=lambda: (
                        not self.blocked()
                        and context == self.context()
                        and settings.get("sync.automatic", False) is True
                        and self.hub.sync_status(inspect_folder=False).enabled
                    ),
                )
                self.status = "Automatic sync completed."
            except Exception:
                # Neither exception text nor the secret is sent to UI/logging.
                self.status = (
                    "Automatic sync is off."
                    if self.stopping.is_set() or settings.get("sync.automatic", False) is not True
                    else "Automatic sync could not finish. Check the folder and protection; retrying at the next interval."
                )
            finally:
                self.completed = True

        self.thread = threading.Thread(target=run, name="hub-shared-sync", daemon=True)
        self.thread.start()

    def request_configure(self, enabled, interval=5, passphrase=""):
        self.stopping.clear()
        if not enabled:
            self.configure(False, interval)
            return
        if self.thread and self.thread.is_alive():
            raise ValueError("wait for the current sync to finish")
        self.status = "Validating sync folder and saving automatic sync…"

        def run():
            try:
                self.configure(True, interval, passphrase)
            except Exception:
                self.status = (
                    "Automatic sync setup failed. Check the folder and passphrase, then try again."
                )
            finally:
                self.completed = True

        self.thread = threading.Thread(target=run, name="hub-sync-setup", daemon=True)
        self.thread.start()

    def request_sync(self, passphrase=""):
        """Run an explicit exchange on the same worker lane as automatic sync."""
        if self.blocked():
            raise ValueError("Resume network refresh and unlock Hub before syncing.")
        if self.thread and self.thread.is_alive():
            raise ValueError("Wait for the active sync to finish.")
        self.completed = False
        self.manual_result = None
        self.status = "Shared-folder sync is running…"

        def run():
            try:
                if self.blocked():
                    return
                context = self.context()

                def allowed():
                    if self.blocked():
                        return False
                    current = self.context()
                    # A first exchange assigns the profile itself. Folder and
                    # protection changes still cancel it, as does replacing an
                    # already established profile.
                    return (
                        current[:2] == context[:2]
                        and (context[2] is None or current[2] == context[2])
                        and self.hub.sync_status(inspect_folder=False).enabled
                    )

                self.manual_result = self.hub.sync_now(
                    passphrase,
                    allowed=allowed,
                )
                self.status = "Shared-folder sync completed."
            except Exception:
                # Detailed, already-sanitized sync errors remain in sync_status.
                self.status = (
                    "Shared-folder sync could not finish. Check the folder and protection."
                )
            finally:
                self.completed = True

        self.thread = threading.Thread(target=run, name="hub-manual-sync", daemon=True)
        self.thread.start()

    def close(self):
        self.stopping.set()
        if self.thread:
            self.thread.join(5)
