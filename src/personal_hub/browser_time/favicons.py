"""Bounded local cache of browser-supplied 32 x 32 RGBA pixels, never remote URLs."""

import base64
import hashlib
import os
import time
from pathlib import Path
from uuid import uuid4

from personal_hub.browser_time.contracts import hostname

ICON_BYTES = 32 * 32 * 4
ICON_LIMIT = 512
ICON_MAX_AGE = 7 * 86400


def decode_favicon(value: str) -> bytes:
    if len(value) != 5464:
        raise ValueError("Invalid favicon size")
    pixels = base64.b64decode(value, validate=True)
    if len(pixels) != ICON_BYTES:
        raise ValueError("Invalid favicon pixels")
    return pixels


class FaviconStore:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir) / "browser-time-icons"

    def path(self, domain: str) -> Path:
        key = hashlib.sha256(hostname(domain).encode("ascii")).hexdigest()
        return self.root / f"{key}.rgba"

    def signature(self, domain: str) -> int | None:
        try:
            info = self.path(domain).stat()
            return info.st_mtime_ns if info.st_size == ICON_BYTES else None
        except OSError:
            return None

    def fresh(self, domain: str, now: float) -> bool:
        stamp = self.signature(domain)
        return stamp is not None and 0 <= now - stamp / 1e9 < ICON_MAX_AGE

    def read(self, domain: str) -> bytes | None:
        try:
            with self.path(domain).open("rb") as stream:
                pixels = stream.read(ICON_BYTES + 1)
            return pixels if len(pixels) == ICON_BYTES else None
        except OSError:
            return None

    def save(self, domain: str, value: str, *, now: float | None = None) -> None:
        pixels = decode_favicon(value)
        target = self.path(domain)
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(f".{uuid4().hex}.tmp")
        try:
            temporary.write_bytes(pixels)
            stamp = time.time() if now is None else now
            os.utime(temporary, (stamp, stamp))
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        files = sorted(self.root.glob("*.rgba"), key=lambda path: path.stat().st_mtime_ns)
        for path in files[:-ICON_LIMIT]:
            path.unlink(missing_ok=True)

    def clear(self) -> None:
        for path in self.root.glob("*.rgba"):
            path.unlink(missing_ok=True)
