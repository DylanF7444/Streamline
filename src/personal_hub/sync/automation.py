"""Opt-in bounded background sync; secrets stay in the device's Hub vault."""

import hashlib
import threading
import time

from personal_hub.sync.contracts import SyncResult
from personal_hub.sync.crypto import validate_sync_passphrase

# Native edits publish soon, but a collector that writes every few seconds
# (screen time, browser time) must not keep a full sync slice running nonstop.
CHANGE_SYNC_MIN_SPACING_SECONDS = 30
CHANGE_SYNC_DEBOUNCE_SECONDS = 3


class SyncAutomation:
    def __init__(self, controller, vault, *, clock=time.monotonic):
        self.hub, self.vault, self.clock = controller, vault, clock
        self.thread = None
        self.next_attempt = 0
        self.status = "Automatic sync is off."
        self.completed = False
        self.manual_result = None
        self.stopping = threading.Event()
        self.seen_revision = getattr(controller.database, "sync_change_revision", 0)
        self.coalesced_at = None
        self.last_started = None
        # Whether the last automatic slice changed data the desktop displays.
        self.render_needed = True
        self.retry_after = 0
        self.failures = 0
        self.rejoin_id = None
        self.rejoin_options = ()
        self.rejoin_review = []
        self.rejoin_ready = False
        self.rejoin_updated = 0
        self.rejoin_cancelled = threading.Event()
        self._context_revision, self._context_value = None, None
        self._automatic_allowed = False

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
        revision = self.hub.database.settings_revision
        if revision != self._context_revision:
            with self.hub.database.operation_lock:
                status = self.hub.sync_status(inspect_folder=False)
                self._context_value = (
                    status.endpoint,
                    status.passphrase_required,
                    self.hub.settings_repository.get("sync.profile_id"),
                )
                self._automatic_allowed = (
                    status.enabled
                    and self.hub.settings_repository.get("sync.automatic", False) is True
                )
                self._context_revision = self.hub.database.settings_revision
        return self._context_value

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
        self.retry_after, self.failures = 0, 0
        self.status = "Automatic sync enabled." if enabled else "Automatic sync is off."

    def tick(self):
        if self.thread and self.thread.is_alive():
            return
        if self.rejoin_id:
            return
        settings = self.hub.settings_repository
        if self.blocked():
            self.status = (
                "Automatic sync is paused while Hub is locked, masked or network refresh is paused."
            )
            return
        if settings.get("sync.automatic", False) is not True:
            return
        now = self.clock()
        if settings.get("sync.v2.enabled", False) is True:
            revision = self.hub.database.sync_change_revision
            if revision != self.seen_revision:
                self.seen_revision = revision
                # A busy collector cannot postpone publication indefinitely,
                # nor can it start a new slice more than twice a minute.
                if self.coalesced_at is None:
                    self.coalesced_at = now + CHANGE_SYNC_DEBOUNCE_SECONDS
                    if self.last_started is not None:
                        self.coalesced_at = max(
                            self.coalesced_at,
                            self.last_started + CHANGE_SYNC_MIN_SPACING_SECONDS,
                        )
        if now < self.retry_after:
            return
        if now < self.next_attempt and (self.coalesced_at is None or now < self.coalesced_at):
            return
        interval = settings.get("sync.automatic_interval", 5)
        self.next_attempt = self.clock() + (interval if interval in {1, 5, 15, 30, 60} else 5) * 60
        self.status = "Automatic sync is running…"
        self.coalesced_at = None
        self.last_started = now
        self.render_needed = False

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
                sync_action = self.hub.sync_now
                if (
                    settings.get("sync.v2.recovery_pending", False) is True
                    and settings.get("sync.v2.recovery_turn", False) is True
                ):
                    sync_action = self.hub.save_sync_recovery_checkpoint
                arguments = dict(
                    allowed=lambda: (
                        not self.blocked() and context == self.context() and self._automatic_allowed
                    )
                )
                if sync_action == self.hub.sync_now:
                    arguments["automatic"] = True
                incremental = settings.get("sync.v2.enabled", False) is True
                result = sync_action(
                    passphrase,
                    **arguments,
                )
                # An incremental slice reports the peer operations it applied;
                # one that only published local edits leaves the desktop as is.
                # Snapshot sync merges whole collections, so it always re-renders.
                self.render_needed = sync_action == self.hub.sync_now and (
                    not incremental or not isinstance(result, SyncResult) or result.record_count > 0
                )
                self.failures, self.retry_after = 0, 0
                progress = settings.get("sync.v2.progress", {})
                if (
                    isinstance(progress, dict)
                    and (
                        progress.get("catch_up_pending")
                        or settings.get("sync.v2.recovery_pending", False) is True
                    )
                    and not progress.get("waiting_channels")
                ):
                    self.next_attempt = min(self.next_attempt, self.clock() + 5)
                settings.set(
                    "sync.v2.recovery_turn", not settings.get("sync.v2.recovery_turn", False)
                )
                self.status = "Automatic sync completed."
            except Exception:
                self.failures += 1
                # Stable per-device jitter spreads independent peers without
                # changing the user's periodic reconciliation fallback.
                seed = hashlib.sha256(
                    (self.hub.sync_service.device_id() + str(self.failures)).encode()
                ).digest()
                jitter = 0.9 + int.from_bytes(seed[:2], "big") / 65535 * 0.2
                self.retry_after = (
                    self.clock() + min(3600, 30 * 2 ** min(self.failures - 1, 7)) * jitter
                )
                self.next_attempt = self.retry_after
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
        self.render_needed = True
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
        self.render_needed = True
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

    def request_upgrade(self, passphrase=""):
        self.render_needed = True
        if self.blocked():
            raise ValueError("Resume network refresh and unlock Hub before upgrading sync.")
        if self.thread and self.thread.is_alive():
            raise ValueError("Wait for the current sync to finish.")
        self.completed = False
        self.manual_result = None
        self.status = "Reconciling legacy sync, verifying a backup and preparing incremental sync…"

        def run():
            try:
                context = self.context()
                self.manual_result = self.hub.upgrade_incremental_sync(
                    passphrase,
                    allowed=lambda: not self.blocked() and self.context()[:2] == context[:2],
                )
                self.status = (
                    "Incremental sync enabled. Upgrade other devices before their next exchange."
                )
            except Exception:
                self.status = "Sync upgrade could not finish. Existing data and legacy files are retained; check sync status."
            finally:
                self.completed = True

        self.thread = threading.Thread(target=run, name="hub-sync-upgrade", daemon=True)
        self.thread.start()

    def request_recovery_checkpoint(self, passphrase=""):
        self.render_needed = True
        if self.blocked():
            raise ValueError("Resume network refresh and unlock Hub first.")
        if self.thread and self.thread.is_alive():
            raise ValueError("Wait for the current sync to finish.")
        self.completed = False
        self.status = "Preparing or resuming the verified recovery checkpoint…"

        def run():
            try:
                context = self.context()
                self.status = self.hub.save_sync_recovery_checkpoint(
                    passphrase,
                    allowed=lambda: not self.blocked() and self.context() == context,
                    fresh=True,
                )
            except Exception:
                self.status = "Recovery copying could not finish. Original data, saved progress and prior checkpoints are retained."
            finally:
                self.completed = True

        self.thread = threading.Thread(target=run, name="hub-sync-recovery", daemon=True)
        self.thread.start()

    def request_retirement(self, device_id, incarnation_id, passphrase=""):
        self.render_needed = True
        if self.blocked():
            raise ValueError("Resume network refresh and unlock Hub first.")
        if self.thread and self.thread.is_alive():
            raise ValueError("Wait for the active sync to finish.")
        self.completed = False
        self.status = "Verifying checkpoint coverage and retiring the selected writer…"

        def run():
            from personal_hub.sync.service import SyncError
            from personal_hub.sync.v2.publication import PublicationError

            try:
                context = self.context()
                self.status = self.hub.retire_sync_writer(
                    device_id,
                    incarnation_id,
                    passphrase,
                    allowed=lambda: not self.blocked() and self.context() == context,
                )
            except (PublicationError, SyncError) as error:
                self.status = str(error)
            except Exception:
                self.status = "Retirement could not finish. Existing data, local queues and the recovery checkpoint remain intact."
            finally:
                self.completed = True

        self.thread = threading.Thread(target=run, name="hub-sync-retirement", daemon=True)
        self.thread.start()

    def request_rejoin(
        self, action, passphrase="", *, checkpoint=None, collection=None, after=None
    ):
        self.render_needed = True
        if self.blocked():
            raise ValueError("Resume network refresh and unlock Hub first.")
        if self.thread and self.thread.is_alive():
            raise ValueError("Wait for the active sync to finish.")
        if action not in {"discover", "prepare", "resume", "review", "activate"}:
            raise ValueError("Choose a recovery action.")
        self.completed = False
        self.rejoin_cancelled.clear()
        self.status = "Verifying the private checkpoint recovery candidate…"

        def run():
            from personal_hub.sync.v2 import rejoin
            from personal_hub.sync.v2.publication import PublicationError

            try:
                context = self.context()

                def allowed():
                    return (
                        not self.blocked()
                        and not self.rejoin_cancelled.is_set()
                        and self.context() == context
                    )

                secret = passphrase if self.hub.sync_service.passphrase_required() else None
                if action == "activate":
                    retained = rejoin.activate(self.hub, self.rejoin_id, allowed=allowed)
                    self.rejoin_id = None
                    self.status = f"Checkpoint activated. Original local versions remain in {retained.name} in the private recovery folder. Automatic sync is off; restart Hub before resuming collection and delivery."
                    return
                if not self.hub._sync_guard.acquire(blocking=False):
                    raise PublicationError("Wait for the active sync to finish.")
                try:
                    if action == "discover":
                        self.rejoin_options = rejoin.available(self.hub, secret, allowed=allowed)
                        self.status = (
                            "Choose a verified checkpoint, then prepare a private candidate."
                        )
                    elif action in {"prepare", "resume"}:
                        if action == "prepare":
                            self.rejoin_ready = False
                            self.rejoin_review = []
                            self.rejoin_id = rejoin.prepare(self.hub, checkpoint, allowed=allowed)
                        result = rejoin.resume(self.hub, self.rejoin_id, secret, allowed=allowed)
                        self.rejoin_ready = not result.pending and not result.waiting
                        self.status = (
                            "Checkpoint verified. Review local differences; activation keeps all old local versions private."
                            if self.rejoin_ready
                            else "Recovery progress is saved. Resume copying to finish missing prefixes and dependencies."
                        )
                    elif action == "review":
                        self.rejoin_review = rejoin.review(
                            self.hub, self.rejoin_id, collection, after=after
                        )
                        self.status = "Local differences remain in the private quarantine; none are republished automatically."
                finally:
                    self.hub._sync_guard.release()
            except PublicationError as error:
                self.status = str(error)
            except Exception:
                self.status = "Recovery could not finish. Active data and the original private backup remain intact; check the selected checkpoint and sharing choices."
            finally:
                self.rejoin_updated += 1
                if self.rejoin_cancelled.is_set():
                    self.rejoin_id = None
                    self.rejoin_ready = False
                    self.rejoin_review = []
                self.completed = True

        self.thread = threading.Thread(target=run, name="hub-sync-rejoin", daemon=True)
        self.thread.start()

    def close(self):
        self.stopping.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(5)
