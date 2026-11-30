"""PC mailbox provisioning, background polling and authenticated import receipts."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import threading
import time
from collections import deque
from datetime import UTC, datetime

from personal_hub.cloud_relay.protocol import (
    TOKEN,
    Envelope,
    b64,
    open_envelope,
    relay_origin,
    seal,
    unb64,
)
from personal_hub.cloud_relay.transport import RelayError, request
from personal_hub.location_history.contracts import LocationBatch
from personal_hub.metrics.contracts import MeasurementBatch
from personal_hub.metrics.repository import cloud_revocation_key


class CloudRelayService:
    def __init__(
        self,
        metrics,
        locations,
        vault,
        settings,
        *,
        blocked=lambda: False,
        transport=request,
        phone_usage=None,
    ):
        self.metrics, self.locations = metrics, locations
        self.phone_usage = phone_usage
        self.vault, self.settings = vault, settings
        self.blocked, self.transport = blocked, transport
        self.status = "Cloud relay: Not configured"
        self.pairing = ""
        self.pairing_until = 0
        self.last_success = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._guard = threading.RLock()
        self._jobs = deque()
        self._thread = None
        self._active_task = self._loop = None
        self.presentation_hidden = False
        self._cursors = {}

    def unavailable(self):
        return self._stop.is_set() or self.blocked()

    @staticmethod
    def secret_name(source):
        return "cloud-" + hashlib.sha256(source.encode()).hexdigest()[:48]

    def sources(self):
        value = self.settings.get("cloud_relay.sources", [])
        return value[:64] if isinstance(value, list) else []

    def _load(self, source):
        if self.unavailable():
            raise RelayError("Cloud relay paused.")
        raw = self.vault.get(self.secret_name(source))
        return json.loads(raw) if raw else None

    async def _request(self, config, method, suffix, payload=None):
        if self.unavailable():
            raise RelayError("Cloud relay paused.")
        return await self.transport(
            config["url"],
            method,
            "/v1/mailboxes/" + config["mailbox"] + suffix,
            config["read_token"],
            payload,
            blocked=self.unavailable,
        )

    async def provision(self, source, origin, admin_token):
        if self.unavailable():
            raise RelayError("Resume network refresh and unlock Hub before relay setup.")
        origin = relay_origin(origin)
        active = self.metrics.source(source)
        if active is None or active.revoked or active.history_only:
            raise RelayError("Register and select an active source first.")
        if source in self.sources():
            raise RelayError("Disconnect the existing relay for this source before pairing again.")
        if len(self.sources()) >= 64 or not TOKEN.fullmatch(admin_token):
            raise RelayError("Check the relay admin credential and device limit.")
        value = {
            "mailbox": secrets.token_hex(16),
            "upload_token": secrets.token_urlsafe(32),
            "read_token": secrets.token_urlsafe(32),
        }
        config = {"url": origin, **value, "key": b64(secrets.token_bytes(32)), "source_id": source}
        # Persist cleanup authority BEFORE any request; cancellation/lost responses
        # must not leave an inaccessible live mailbox on the server.
        with self.metrics.lock, self._guard:
            active = self.metrics.source(source)
            if active is None or active.revoked or active.history_only:
                raise RelayError(
                    "Source was revoked during setup. Register an active source first."
                )
            self.vault.set(self.secret_name(source), json.dumps(config))
            self.settings.set("cloud_relay.sources", [*self.sources(), source])
            self.settings.delete(cloud_revocation_key(source))
        response = await self.transport(
            origin, "POST", "/v1/mailboxes", admin_token, value, blocked=self.unavailable
        )
        if response != value:
            raise RelayError(
                "Relay returned invalid setup credentials. Disconnect this source and retry."
            )
        with self._guard:
            self.settings.set("cloud_relay.automatic", True)
            if self.unavailable():
                raise RelayError(
                    "Relay setup paused. Resume and disconnect if setup was interrupted."
                )
            self.pairing_until = time.time() + 300
            self.pairing = (
                ""
                if self.presentation_hidden
                else json.dumps(
                    {
                        "format": "personal-hub-cloud-pair-v1",
                        "url": origin,
                        "mailbox": config["mailbox"],
                        "upload_token": config["upload_token"],
                        "key": config["key"],
                        "source_id": source,
                        "expires_at": int(self.pairing_until),
                    },
                    separators=(",", ":"),
                )
            )
        self.status = (
            "Relay connected. Paste the private pairing string into Android within five minutes."
        )

    def clear_pairing(self):
        with self._guard:
            self.pairing = ""
            self.pairing_until = 0

    def pairing_text(self):
        with self._guard:
            if self.unavailable() or time.time() > self.pairing_until:
                self.clear_pairing()
            return self.pairing

    async def disconnect(self, source):
        config = self._load(source)
        if config:
            try:
                await self._request(config, "DELETE", "")
            except RelayError as error:
                # A gone mailbox no longer holds queued content or usable credentials.
                if "removed or is unavailable" not in str(error):
                    raise
        with self._guard:
            self.vault.delete(self.secret_name(source))
            self.settings.set("cloud_relay.sources", [s for s in self.sources() if s != source])
            self._cursors.pop(source, None)
            self.clear_pairing()
        self.status = (
            "Relay disconnected and its remote mailbox deleted. Local history is retained."
        )

    async def poll(self):
        if self.unavailable():
            return
        imported = 0
        failures = False
        for source in self.sources():
            if self.unavailable():
                return
            try:
                config = self._load(source)
                if not config:
                    raise RelayError("Relay credentials are missing. Reconnect this source.")
                active = self.metrics.source(source)
                if (
                    active is None
                    or active.revoked
                    or self.settings.get(cloud_revocation_key(source), False)
                ):
                    await self.disconnect(source)
                    continue
                cursor = self._cursors.get(source, "")
                for _page in range(10):
                    suffix = "/batches" + ("/after/" + cursor if cursor else "")
                    result = await self._request(config, "GET", suffix)
                    if (
                        set(result) != {"batches"}
                        or not isinstance(result["batches"], list)
                        or len(result["batches"]) > 10
                    ):
                        raise RelayError("Relay returned an invalid batch list.")
                    envelopes = [
                        Envelope.model_validate(item).model_dump() for item in result["batches"]
                    ]
                    identifiers = [item["id"] for item in envelopes]
                    if identifiers != sorted(set(identifiers)) or any(
                        item <= cursor for item in identifiers
                    ):
                        raise RelayError("Relay returned an invalid page order.")
                    for envelope in envelopes:
                        if self.unavailable():
                            return
                        try:
                            await self.import_envelope(config, envelope)
                            imported += 1
                        except Exception:
                            failures = True
                        cursor = envelope["id"]
                        self._cursors[source] = cursor
                    if len(envelopes) < 10:
                        self._cursors.pop(source, None)
                        break
            except RelayError as error:
                failures = True
                self.status = str(error)
            except Exception:
                failures = True
                self.status = "Relay import failed safely. Check source permissions and connection."
        if self.sources():
            if failures:
                self.status = f"Relay checked; {imported} batches confirmed. Some batches remain queued; check permissions, pairing and connection."
            else:
                self.last_success = datetime.now(UTC)
                self.status = f"Relay checked at {self.last_success.isoformat(timespec='seconds')}; {imported} batches confirmed."

    async def import_envelope(self, config, envelope):
        if self.unavailable():
            raise RelayError("Cloud relay paused.")
        key, mailbox = unb64(config["key"], 32), config["mailbox"]
        data = json.loads(open_envelope(key, mailbox, envelope, "batch"))
        if not isinstance(data, dict) or set(data) != {"kind", "batch"}:
            raise ValueError("invalid batch wrapper")
        if data["kind"] == "metrics":
            batch = MeasurementBatch.model_validate(data["batch"])
            repo = self.metrics
        elif data["kind"] == "locations":
            batch = LocationBatch.model_validate(data["batch"])
            repo = self.locations
        elif data["kind"] == "phone_usage" and self.phone_usage is not None:
            from personal_hub.phone_usage import PhoneUsageBatch

            batch = PhoneUsageBatch.model_validate(data["batch"])
            repo = self.phone_usage
        else:
            raise ValueError("unsupported batch type")
        if batch.source_id != config["source_id"]:
            raise ValueError("source mismatch")
        # Existing transactional source, travel-consent, revision and deletion checks
        # commit before the encrypted receipt can be sent. Crash/retry is idempotent.
        with self.metrics.lock:
            if self.settings.get(cloud_revocation_key(config["source_id"]), False):
                raise PermissionError("cloud pairing was revoked")
            repo.ingest(batch, allowed=lambda: not self.unavailable())
        receipt = seal(key, mailbox, envelope["id"], "receipt", b"imported")
        await self._request(config, "PUT", "/receipts/" + envelope["id"], receipt)

    def start(self):
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="hub-cloud-relay", daemon=True)
        self._thread.start()

    def submit(self, action, *args):
        # Database restore stops the worker before replacing data. An explicit
        # action can restart it even when automatic polling is disabled.
        if self.blocked():
            raise RelayError("Resume network refresh and unlock Hub before using cloud relay.")
        with self._guard:
            if len(self._jobs) >= 4:
                raise RelayError("Relay is busy. Wait for the current operation.")
            self._jobs.append((action, args))
        self.status = "Cloud relay: Working…"
        self.start()
        self._wake.set()

    def _run(self):
        self._loop = asyncio.new_event_loop()
        try:
            while not self._stop.is_set():
                try:
                    if not self.unavailable():
                        with self._guard:
                            job = self._jobs.popleft() if self._jobs else None
                        operation = None
                        if job:
                            action, args = job
                            operation = {
                                "provision": self.provision,
                                "disconnect": self.disconnect,
                                "poll": self.poll,
                            }[action](*args)
                        elif self.settings.get("cloud_relay.automatic", False) is True:
                            operation = self.poll()
                        if operation is not None:
                            self._active_task = self._loop.create_task(operation)
                            self._loop.run_until_complete(self._active_task)
                            self._active_task = None
                except asyncio.CancelledError:
                    pass
                except RelayError as error:
                    self.status = str(error)
                except Exception:
                    self.status = (
                        "Cloud relay failed safely. Check setup, source permissions and connection."
                    )
                finally:
                    self._active_task = None
                    job = None
                    args = ()
                if not self._jobs:
                    self._wake.wait(60)
                    self._wake.clear()
        finally:
            self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            self._loop.run_until_complete(self._loop.shutdown_default_executor())
            self._loop.close()

    def pause(self):
        self.clear_pairing()
        with self._guard:
            self._jobs.clear()
        loop, task = self._loop, self._active_task
        if loop and task and not loop.is_closed():
            loop.call_soon_threadsafe(task.cancel)
        self.status = "Cloud relay paused. Queued records are preserved."

    def close(self):
        self._stop.set()
        self.pause()
        self._wake.set()
        if self._thread:
            self._thread.join()
            self._thread = None
