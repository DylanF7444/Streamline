"""Deployable ciphertext mailbox. Run separately from the desktop behind HTTPS."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from personal_hub.cloud_relay.protocol import MAILBOX, MAX_ENVELOPE, TOKEN, Envelope

RETENTION = 30 * 86400


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class MailboxStore:
    """Single process SQLite storage: bounded mailboxes, bytes and receipt history."""

    def __init__(self, path, *, clock=time.time, max_bytes=256_000_000):
        self.path, self.clock, self.max_bytes = str(path), clock, max_bytes
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript(
                "PRAGMA auto_vacuum=INCREMENTAL;"
                "CREATE TABLE IF NOT EXISTS mailboxes ("
                "id TEXT PRIMARY KEY, upload TEXT NOT NULL, reader TEXT NOT NULL, deleted_at REAL);"
                "CREATE TABLE IF NOT EXISTS messages ("
                "mailbox TEXT NOT NULL REFERENCES mailboxes(id) ON DELETE CASCADE,"
                "id TEXT NOT NULL, envelope TEXT NOT NULL, receipt INTEGER NOT NULL,"
                "created REAL NOT NULL, PRIMARY KEY(mailbox,id));"
                "CREATE INDEX IF NOT EXISTS messages_expiry ON messages(created);"
            )

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def cleanup(self):
        with self.connection() as db:
            db.execute("DELETE FROM messages WHERE created < ?", (self.clock() - RETENTION,))
            db.execute("DELETE FROM mailboxes WHERE deleted_at < ?", (self.clock() - RETENTION,))
            db.execute("PRAGMA incremental_vacuum(256)")


def create_app(store: MailboxStore, admin_token: str):
    from aiohttp import web

    if not TOKEN.fullmatch(admin_token):
        raise ValueError("Set a random relay admin token of at least 43 URL-safe characters.")
    rates = {}
    slots = asyncio.Semaphore(8)

    @web.middleware
    async def boundary(request, handler):
        now = time.monotonic()
        for key in tuple(rates):
            if not rates[key] or rates[key][-1] < now - 60:
                del rates[key]
        remote = request.remote or "unknown"
        if remote not in rates and len(rates) >= 1024:
            raise web.HTTPTooManyRequests()
        history = rates.setdefault(remote, deque())
        while history and history[0] < now - 60:
            history.popleft()
        if len(history) >= 600:
            raise web.HTTPTooManyRequests()
        history.append(now)
        try:
            async with asyncio.timeout(25), slots:
                if request.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise web.HTTPUnsupportedMediaType()
                response = await handler(request)
        except web.HTTPException as error:
            response = web.json_response({"error": "request rejected"}, status=error.status)
        except (ValueError, KeyError, TypeError, UnicodeError):
            response = web.json_response({"error": "invalid request"}, status=400)
        except (TimeoutError, sqlite3.Error):
            response = web.json_response({"error": "temporarily unavailable"}, status=503)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def bearer(request):
        value = request.headers.get("Authorization", "")
        if not value.startswith("Bearer ") or not TOKEN.fullmatch(value[7:]):
            raise web.HTTPUnauthorized()
        return value[7:]

    def authorize(request, *, reader=False, upload_only=False):
        token = digest(bearer(request))
        with store.connection() as db:
            row = db.execute(
                "SELECT upload,reader FROM mailboxes WHERE id=?", (request.match_info["box"],)
            ).fetchone()
        if row is None or not (
            (not upload_only and hmac.compare_digest(token, row[1]))
            or (not reader and row[0] and hmac.compare_digest(token, row[0]))
        ):
            raise web.HTTPUnauthorized()

    async def provision(request):
        if not hmac.compare_digest(bearer(request), admin_token):
            raise web.HTTPUnauthorized()
        store.cleanup()
        # PC-generated authority allows recovery after a lost provisioning response.
        # The content key and source metadata are never accepted here.
        data = json.loads(await request.read() or b"{}")
        if data == {}:
            box, upload, reader = (
                secrets.token_hex(16),
                secrets.token_urlsafe(32),
                secrets.token_urlsafe(32),
            )
        else:
            if not isinstance(data, dict) or set(data) != {"mailbox", "upload_token", "read_token"}:
                raise web.HTTPBadRequest()
            box, upload, reader = data["mailbox"], data["upload_token"], data["read_token"]
            if (
                not all(isinstance(value, str) for value in (box, upload, reader))
                or not MAILBOX.fullmatch(box)
                or not TOKEN.fullmatch(upload)
                or not TOKEN.fullmatch(reader)
                or upload == reader
            ):
                raise web.HTTPBadRequest()
        with store.connection() as db:
            previous = db.execute(
                "SELECT upload,reader,deleted_at FROM mailboxes WHERE id=?", (box,)
            ).fetchone()
            if previous:
                if (
                    previous[2] is not None
                    or not hmac.compare_digest(previous[0], digest(upload))
                    or not hmac.compare_digest(previous[1], digest(reader))
                ):
                    raise web.HTTPConflict()
                return web.json_response(
                    {"mailbox": box, "upload_token": upload, "read_token": reader}, status=201
                )
            if (
                db.execute("SELECT count(*) FROM mailboxes WHERE deleted_at IS NULL").fetchone()[0]
                >= 64
                or db.execute("SELECT count(*) FROM mailboxes").fetchone()[0] >= 4096
            ):
                raise web.HTTPTooManyRequests()
            db.execute(
                "INSERT INTO mailboxes VALUES(?,?,?,NULL)", (box, digest(upload), digest(reader))
            )
        return web.json_response(
            {"mailbox": box, "upload_token": upload, "read_token": reader}, status=201
        )

    async def upload(request):
        authorize(request, upload_only=True)
        envelope = Envelope.model_validate_json(await request.read())
        if envelope.id != request.match_info["id"]:
            raise web.HTTPBadRequest()
        store.cleanup()
        box = request.match_info["box"]
        with store.connection() as db:
            previous = db.execute(
                "SELECT 1 FROM messages WHERE mailbox=? AND id=?", (box, envelope.id)
            ).fetchone()
            if previous:
                return web.json_response({"stored": True})
            count, size = db.execute(
                "SELECT count(*),coalesce(sum(length(envelope)),0) FROM messages WHERE mailbox=?",
                (box,),
            ).fetchone()
            total = db.execute("SELECT coalesce(sum(length(envelope)),0) FROM messages").fetchone()[
                0
            ]
            raw = envelope.model_dump_json()
            if count >= 4096 or size + len(raw) > 32_000_000 or total + len(raw) > store.max_bytes:
                raise web.HTTPTooManyRequests()
            db.execute(
                "INSERT INTO messages VALUES(?,?,?,0,?)", (box, envelope.id, raw, store.clock())
            )
        return web.json_response({"stored": True})

    async def pending(request):
        authorize(request, reader=True)
        store.cleanup()
        with store.connection() as db:
            rows = db.execute(
                "SELECT envelope FROM messages WHERE mailbox=? AND receipt=0 AND id>? ORDER BY id LIMIT 10",
                (request.match_info["box"], request.match_info.get("id", "")),
            ).fetchall()
        return web.json_response({"batches": [json.loads(row[0]) for row in rows]})

    async def receipt(request):
        authorize(request, reader=request.method == "PUT")
        box, identifier = request.match_info["box"], request.match_info["id"]
        store.cleanup()
        with store.connection() as db:
            row = db.execute(
                "SELECT envelope,receipt FROM messages WHERE mailbox=? AND id=?", (box, identifier)
            ).fetchone()
            if request.method == "GET":
                return web.json_response(
                    {"receipt": json.loads(row[0]) if row and row[1] else None}
                )
            value = Envelope.model_validate_json(await request.read())
            if value.id != identifier or len(value.body) > 2048:
                raise web.HTTPBadRequest()
            if row is None:
                raise web.HTTPNotFound()
            db.execute(
                "UPDATE messages SET envelope=?,receipt=1,created=? WHERE mailbox=? AND id=?",
                (value.model_dump_json(), store.clock(), box, identifier),
            )
        return web.json_response({"acknowledged": True})

    async def remove(request):
        # Deleting an absent random identity is harmless and permits cleanup after
        # a request failed before the mailbox was ever provisioned.
        bearer(request)
        with store.connection() as db:
            if not db.execute(
                "SELECT 1 FROM mailboxes WHERE id=?", (request.match_info["box"],)
            ).fetchone():
                raise web.HTTPNotFound()
        authorize(request, reader=True)
        with store.connection() as db:
            db.execute("DELETE FROM messages WHERE mailbox=?", (request.match_info["box"],))
            db.execute(
                "UPDATE mailboxes SET upload='',deleted_at=coalesce(deleted_at,?) WHERE id=?",
                (store.clock(), request.match_info["box"]),
            )
        return web.json_response({"deleted": True})

    async def maintenance(app):
        async def sweep():
            while True:
                store.cleanup()
                await asyncio.sleep(3600)

        task = asyncio.create_task(sweep())
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    app = web.Application(
        middlewares=[boundary],
        client_max_size=MAX_ENVELOPE,
        handler_args={"auto_decompress": False},
    )
    app.cleanup_ctx.append(maintenance)
    box = r"{box:[a-f0-9]{32}}"
    identifier = r"{id:[a-f0-9]{64}}"
    app.router.add_post("/v1/mailboxes", provision)
    app.router.add_put(f"/v1/mailboxes/{box}/batches/{identifier}", upload)
    app.router.add_get(f"/v1/mailboxes/{box}/batches", pending)
    app.router.add_get(f"/v1/mailboxes/{box}/batches/after/{identifier}", pending)
    app.router.add_get(f"/v1/mailboxes/{box}/receipts/{identifier}", receipt)
    app.router.add_put(f"/v1/mailboxes/{box}/receipts/{identifier}", receipt)
    app.router.add_delete(f"/v1/mailboxes/{box}", remove)
    return app


def main():
    from aiohttp import web

    parser = argparse.ArgumentParser(
        description="Personal Hub ciphertext relay; place behind HTTPS"
    )
    parser.add_argument("--database", type=Path, default=Path("relay-data/mailboxes.db"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8788)
    options = parser.parse_args()
    token = os.environ.get("PERSONAL_HUB_RELAY_ADMIN_TOKEN", "")
    app = create_app(MailboxStore(options.database), token)
    web.run_app(app, host=options.host, port=options.port, access_log=None, print=None)


if __name__ == "__main__":
    main()
