"""Bounded local cache of installed Windows app icons, keyed by hashed executable name."""

import hashlib
import ntpath
import os
import re
from pathlib import Path

from personal_hub.browser_time.favicons import FaviconStore

_EXECUTABLE = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]{1,156}\.exe\Z", re.IGNORECASE)


class AppIconStore(FaviconStore):
    """Reuse fixed RGBA validation, atomic writes and the 512-icon disk limit."""

    def __init__(self, data_dir: Path):
        self.root = Path(data_dir) / "app-icons"

    def path(self, app: str) -> Path:
        key = hashlib.sha256(app.casefold().encode("utf-8")).hexdigest()
        return self.root / f"{key}.rgba"


def registered_executable(app: str) -> str | None:
    """Find an installed app through Windows' App Paths list or its own folder; never searches the disk."""

    if not _EXECUTABLE.fullmatch(app):
        return None
    try:
        import winreg
    except ImportError:
        return None
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = winreg.QueryValue(
                root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{app}"
            )
        except OSError:
            continue
        path = ntpath.expandvars(path.strip().strip('"'))
        # A network location could block the interface, so only a drive path is used.
        if re.match(r"[A-Za-z]:\\", path) and ntpath.basename(path).casefold() == app.casefold():
            return path
    # Windows' own programs, such as File Explorer, are not in that list.
    windows = os.environ.get("SYSTEMROOT", "")
    for folder in (windows, ntpath.join(windows, "System32")):
        path = ntpath.join(folder, app)
        if re.match(r"[A-Za-z]:\\", path) and os.path.isfile(path):
            return path
    return None
