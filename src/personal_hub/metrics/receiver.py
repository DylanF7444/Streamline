"""Opt-in pinned-TLS LAN receiver with source-scoped, revocable credentials."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import ipaddress
import json
import secrets
import ssl
import tempfile
import threading
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from personal_hub.metrics.contracts import DeviceEnrollment, MeasurementBatch
from personal_hub.metrics.repository import receiver_revocation_key


class ReceiverStartError(ValueError):
    """A fixed, safe explanation of a receiver startup failure."""


def _listen_error(error):
    code = getattr(error, "winerror", None) or getattr(error, "errno", None)
    if code in (errno.EADDRINUSE, 10048):
        return (
            "The receiving port is already in use. Stop the other receiver or choose another port."
        )
    if code in (errno.EADDRNOTAVAIL, 10049):
        return "That address is not available on this PC. Choose its current Wi-Fi or Ethernet address."
    if code in (errno.EACCES, errno.EPERM, 10013):
        return "Windows denied access to the receiving port. Choose another port and try again."
    if isinstance(error, ImportError):
        return "A required receiver component is unavailable. Repair the Personal Hub installation."
    return "The LAN receiver could not start. Check the receiving address and port, then try again."


class MetricsReceiver:
    def __init__(
        self,
        repository,
        vault,
        settings_repository,
        *,
        blocked=lambda: False,
        locations=None,
        mobile=None,
        phone_usage=None,
    ):
        self.repository, self.vault = repository, vault
        self.settings = settings_repository
        self.blocked = blocked
        self.locations = locations
        self.mobile = mobile
        self.phone_usage = phone_usage
        self.host, self.port = "127.0.0.1", 0
        self.thread = self.loop = self.runner = None
        self.enrollments = {}
        self.guard = threading.RLock()
        self.status = "Disabled"
        self.accepting = False
        self.fingerprint = ""
        self._tls = None
        self._rates = {}

    def _identity(self):
        stored = self.vault.get("metrics-tls")
        if stored:
            identity = json.loads(stored)
            cert_pem, key_pem = identity["cert"].encode(), identity["key"].encode()
        else:
            key = ec.generate_private_key(ec.SECP256R1())
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Personal Hub Metrics")])
            now = datetime.now(UTC)
            cert = (
                x509.CertificateBuilder()
                .subject_name(name)
                .issuer_name(name)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(now + timedelta(days=3650))
                .sign(key, hashes.SHA256())
            )
            cert_pem = cert.public_bytes(serialization.Encoding.PEM)
            key_pem = key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            self.vault.set(
                "metrics-tls", json.dumps({"cert": cert_pem.decode(), "key": key_pem.decode()})
            )
        cert = x509.load_pem_x509_certificate(cert_pem)
        self.fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        # SSLContext requires files; keep plaintext key material only in a
        # short-lived directory and delete it immediately after loading.
        with tempfile.TemporaryDirectory(prefix="personal-hub-tls-") as directory:
            cert_path, key_path = Path(directory) / "cert.pem", Path(directory) / "key.pem"
            cert_path.write_bytes(cert_pem)
            key_path.write_bytes(key_pem)
            context.load_cert_chain(cert_path, key_path)
        return context

    def start(self, host, port=8765):
        if self.blocked():
            raise ReceiverStartError(
                "Resume network activity and unlock Hub before starting the receiver."
            )
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            raise ReceiverStartError(
                "Enter this PC's Wi-Fi or Ethernet IP address, not a hostname or URL."
            ) from None
        if (
            not (address.is_private or address.is_loopback)
            or address.is_unspecified
            or address.is_multicast
        ):
            raise ReceiverStartError(
                "Choose a specific private IP address on this PC, not a public or wildcard address."
            )
        if not 0 <= port <= 65535:
            raise ReceiverStartError("Choose a receiving port between 1 and 65535.")
        self.stop()
        self.host, self.port = host, port
        try:
            self._tls = self._identity()
        except (ValueError, KeyError, TypeError, OSError, RuntimeError):
            self.status = "Receiver could not start"
            raise ReceiverStartError(
                "Hub could not load its secure receiver identity. Check access to the Hub credential vault and temporary folder."
            ) from None
        ready = threading.Event()
        errors = []

        def run():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            try:
                try:
                    self.loop.run_until_complete(self._start())
                except Exception as error:
                    # Preserve only a safe classification. Finish failed-start
                    # cleanup before stop() can try to use this closing loop.
                    errors.append(_listen_error(error))
                    if self.runner:
                        self.loop.run_until_complete(self.runner.cleanup())
                    return
                # Report success only after the loop can accept stop/cleanup.
                self.loop.call_soon(ready.set)
                self.loop.run_forever()
            finally:
                self.loop.close()
                ready.set()

        self.thread = threading.Thread(target=run, name="hub-metrics", daemon=True)
        self.thread.start()
        if not ready.wait(10) or errors:
            self.stop()
            self.status = "Receiver could not start"
            raise ReceiverStartError(
                errors[0] if errors else "The LAN receiver took too long to start. Try again."
            )
        self.status = "Receiving"
        self.accepting = True

    async def _start(self):
        from aiohttp import web

        if self.blocked():
            raise ValueError("network activity is paused")
        slots = asyncio.Semaphore(4)

        @web.middleware
        async def boundary(request, handler):
            if self.blocked():
                return web.json_response({"error": "paused"}, status=503)
            remote = request.remote or "unknown"
            with self.guard:
                now = time.monotonic()
                if len(self._rates) > 256 and remote not in self._rates:
                    return web.json_response({"error": "busy"}, status=429)
                history = self._rates.setdefault(remote, deque())
                while history and history[0] < now - 60:
                    history.popleft()
                if len(history) >= 60:
                    return web.json_response({"error": "rate_limited"}, status=429)
                history.append(now)
            try:
                async with asyncio.timeout(10):
                    async with slots:
                        return await handler(request)
            except (ValueError, KeyError, TypeError):
                return web.json_response({"error": "invalid_request"}, status=400)
            except TimeoutError:
                return web.json_response({"error": "timeout"}, status=408)
            except web.HTTPException:
                raise
            except Exception:
                # Exception messages can contain private database parameters.
                # Never pass them to aiohttp's default exception logger.
                return web.json_response({"error": "operation_failed"}, status=500)

        app = web.Application(client_max_size=1024 * 1024, middlewares=[boundary])
        app.router.add_post("/v1/pair", self._pair)
        app.router.add_post("/v1/measurements/batches", self._ingest)
        app.router.add_post("/v1/locations/batches", self._ingest_locations)
        app.router.add_post("/v1/phone-usage/batches", self._ingest_phone_usage)
        app.router.add_get("/v1/status", self._status)
        app.router.add_post("/v1/mobile/query", self._mobile_query)
        app.router.add_post("/v1/mobile/capture", self._mobile_capture)
        self.runner = web.AppRunner(
            app, access_log=None, shutdown_timeout=2, handler_cancellation=True
        )
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.host, self.port, ssl_context=self._tls, backlog=16)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    def enrollment(self, source_id):
        if self.blocked() or self.status != "Receiving":
            raise ValueError("start the receiver first")
        source = self.repository.source(source_id)
        if source is None or source.revoked or source.history_only:
            raise ValueError("approve the source and permitted metrics first")
        token = secrets.token_urlsafe(32)
        with self.guard:
            self.enrollments.clear()
            self.enrollments[token] = (
                source_id,
                time.monotonic() + 300,
                self.settings.get(receiver_revocation_key(source_id), False),
            )
        host = f"[{self.host}]" if ":" in self.host else self.host
        return json.dumps(
            {
                "url": f"https://{host}:{self.port}",
                "fingerprint": self.fingerprint,
                "token": token,
                "source_id": source_id,
            },
            separators=(",", ":"),
        )

    def _credential_name(self, source_id):
        return "metrics-" + hashlib.sha256(source_id.encode()).hexdigest()[:40]

    async def _pair(self, request):
        from aiohttp import web

        claim = DeviceEnrollment.model_validate(await request.json())
        with self.guard, self.repository.lock:
            entry = self.enrollments.pop(claim.token, None)
            if (
                not entry
                or len(entry) != 3
                or entry[0] != claim.source_id
                or entry[1] < time.monotonic()
                or entry[2] != self.settings.get(receiver_revocation_key(claim.source_id), False)
            ):
                return web.json_response({"error": "enrollment_expired"}, status=403)
            source = self.repository.source(claim.source_id)
            if source is None or source.revoked or source.history_only or self.blocked():
                return web.json_response({"error": "source_unavailable"}, status=403)
            credential = secrets.token_urlsafe(32)
            if self.mobile:
                self.mobile.disable(claim.source_id)
            self.vault.set(self._credential_name(claim.source_id), credential)
            self.settings.set(receiver_revocation_key(claim.source_id), False)
        return web.json_response({"source_id": claim.source_id, "credential": credential})

    def _authorize(self, request):
        source_id = request.headers.get("X-Hub-Source", "")
        if len(source_id) > 128:
            return None
        source = self.repository.source(source_id)
        if (
            source is None
            or source.revoked
            or source.history_only
            or self.settings.get(receiver_revocation_key(source_id), False)
        ):
            return None
        expected = self.vault.get(self._credential_name(source_id))
        given = request.headers.get("Authorization", "").removeprefix("Bearer ")
        return source_id if expected and secrets.compare_digest(expected, given) else None

    async def _ingest(self, request):
        from aiohttp import web

        source_id = self._authorize(request)
        if source_id is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        batch = MeasurementBatch.model_validate(await request.json())
        if batch.source_id != source_id:
            return web.json_response({"error": "source_mismatch"}, status=403)
        # Serialized bounded transactions cannot outlive the pause/stop boundary.
        if self.blocked():
            return web.json_response({"error": "paused"}, status=503)
        return web.json_response(
            self.repository.ingest(batch, allowed=lambda: self.accepting and not self.blocked())
        )

    async def _ingest_locations(self, request):
        from aiohttp import web

        from personal_hub.location_history.contracts import LocationBatch

        source_id = self._authorize(request)
        if source_id is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        batch = LocationBatch.model_validate(await request.json())
        if batch.source_id != source_id:
            return web.json_response({"error": "source_mismatch"}, status=403)
        if self.locations is None or not self.locations.permission(source_id)[0]:
            return web.json_response({"error": "location_not_approved"}, status=403)
        try:
            result = self.locations.ingest(
                batch, allowed=lambda: self.accepting and not self.blocked()
            )
        except PermissionError:
            return web.json_response({"error": "location_not_approved"}, status=403)
        return web.json_response(result)

    async def _ingest_phone_usage(self, request):
        from aiohttp import web

        from personal_hub.phone_usage import PhoneUsageBatch

        source_id = self._authorize(request)
        if source_id is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        batch = PhoneUsageBatch.model_validate(await request.json())
        if batch.source_id != source_id:
            return web.json_response({"error": "source_mismatch"}, status=403)
        if self.phone_usage is None:
            return web.json_response({"error": "unavailable"}, status=404)
        try:
            result = self.phone_usage.ingest(
                batch, allowed=lambda: self.accepting and not self.blocked()
            )
        except PermissionError:
            return web.json_response({"error": "phone_usage_not_approved"}, status=403)
        return web.json_response(result)

    async def _status(self, request):
        from aiohttp import web

        if self._authorize(request) is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        return web.json_response({"format": "personal-hub-metrics-v1", "state": "ready"})

    async def _mobile_request(self, request, operation):
        from aiohttp import web

        source = self._authorize(request)
        if source is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        if self.mobile is None:
            return web.json_response({"error": "unavailable"}, status=404)
        payload = await request.json()
        try:
            result = getattr(self.mobile, operation)(
                source, payload, allowed=lambda: self.accepting and not self.blocked()
            )
        except PermissionError:
            return web.json_response({"error": "mobile_not_approved"}, status=403)
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    async def _mobile_query(self, request):
        return await self._mobile_request(request, "query")

    async def _mobile_capture(self, request):
        return await self._mobile_request(request, "capture")

    def revoke(self, source_id):
        with self.guard:
            if self.mobile:
                self.mobile.disable(source_id)
            self.repository.revoke(source_id)
            self.vault.delete(self._credential_name(source_id))
            self.enrollments.clear()

    def delete_source(self, source_id):
        with self.guard:
            if self.mobile:
                self.mobile.disable(source_id)
            # Block ingestion durably before removing the device's local credential.
            result = self.repository.delete_source(source_id, apply=True)
            self.enrollments.clear()
            self.vault.delete(self._credential_name(source_id))
            return result

    def stop(self):
        self.accepting = False
        with self.guard:
            self.enrollments.clear()
        loop, thread = self.loop, self.thread
        if loop and loop.is_running():
            future = asyncio.run_coroutine_threadsafe(self.runner.cleanup(), loop)
            try:
                future.result(timeout=5)
            finally:
                loop.call_soon_threadsafe(loop.stop)
        if thread and thread is not threading.current_thread():
            thread.join(timeout=6)
        self.loop = self.thread = self.runner = None
        self.status = "Disabled"
