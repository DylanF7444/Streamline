"""Bounded phone-supplied pixels, keyed by original source and Android package."""

import hashlib
import os
import re
import unicodedata
from pathlib import Path
from uuid import uuid4

from personal_hub.browser_time.favicons import FaviconStore

_SOURCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_PACKAGE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.]{0,254}\Z")


def validate_app_label(value: str) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 160
        or not value.strip()
        or any(unicodedata.category(char).startswith("C") for char in value)
    ):
        raise ValueError("Invalid phone app label")
    return value


class PhoneAppIconStore(FaviconStore):
    """Reuse fixed RGBA validation, atomic writes and the 512-icon disk limit."""

    def __init__(self, data_dir: Path):
        self.root = Path(data_dir) / "phone-app-icons"

    @staticmethod
    def key(source: str, app: str) -> str:
        if not _SOURCE.fullmatch(source) or not _PACKAGE.fullmatch(app):
            raise ValueError("Invalid phone icon identity")
        return f"{source}/{app}"

    @staticmethod
    def _source_prefix(source: str) -> str:
        if not _SOURCE.fullmatch(source):
            raise ValueError("Invalid phone icon source")
        return hashlib.sha256(source.encode("ascii")).hexdigest()[:32]

    def path(self, key: str) -> Path:
        source, app = key.split("/", 1)
        self.key(source, app)
        package = hashlib.sha256(app.encode("ascii")).hexdigest()[:32]
        return self.root / f"{self._source_prefix(source)}-{package}.rgba"

    def clear_source(self, source: str) -> None:
        for path in self.root.glob(f"{self._source_prefix(source)}-*.*"):
            path.unlink(missing_ok=True)

    def read_label(self, key: str) -> str | None:
        try:
            with self.path(key).with_suffix(".label").open("rb") as stream:
                value = stream.read(641).decode("utf-8")
            return validate_app_label(value)
        except (OSError, ValueError):
            return None

    def save_label(self, key: str, value: str) -> None:
        value = validate_app_label(value)
        target = self.path(key).with_suffix(".label")
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(f".{uuid4().hex}.tmp")
        try:
            temporary.write_text(value, encoding="utf-8")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        files = sorted(self.root.glob("*.label"), key=lambda path: path.stat().st_mtime_ns)
        for path in files[:-512]:
            path.unlink(missing_ok=True)

    def clear(self) -> None:
        super().clear()
        for path in self.root.glob("*.label"):
            path.unlink(missing_ok=True)
