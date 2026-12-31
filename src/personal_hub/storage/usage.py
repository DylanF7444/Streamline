"""Approximate local file sizes for the Personal Hub data directory."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LocalStorageUsage:
    """Logical sizes of the Hub database, backups, and other local files."""

    database_bytes: int
    backups_bytes: int
    other_bytes: int

    @property
    def total_bytes(self) -> int:
        return self.database_bytes + self.backups_bytes + self.other_bytes


@dataclass(frozen=True)
class StorageOptimizationResult:
    before_bytes: int
    after_bytes: int
    archived_backups: int
    retained_backups: int

    @property
    def bytes_saved(self) -> int:
        return max(0, self.before_bytes - self.after_bytes)


def measure_local_storage(data_dir: Path | str, database_path: Path | str) -> LocalStorageUsage:
    """Sum regular file sizes under the Hub data root without following symlinks."""

    root = Path(data_dir).resolve(strict=False)
    database = Path(database_path).resolve(strict=False)
    backups = (root / "backups").resolve(strict=False)
    if not root.is_dir():
        raise OSError("Personal Hub data directory is unavailable")

    sizes = {"database": 0, "backups": 0, "other": 0}
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        size = entry.stat(follow_symlinks=False).st_size
                    except FileNotFoundError:
                        # A temporary SQLite sidecar or rotating log disappeared while
                        # its directory was being measured.
                        continue

                    file_path = Path(entry.path)
                    if file_path == database or file_path in {
                        Path(f"{database}-wal"),
                        Path(f"{database}-shm"),
                    }:
                        category = "database"
                    elif file_path.is_relative_to(backups):
                        category = "backups"
                    else:
                        category = "other"
                    sizes[category] += size
        except FileNotFoundError:
            # A directory can disappear during a backup rotation or cleanup.
            continue

    return LocalStorageUsage(
        database_bytes=sizes["database"],
        backups_bytes=sizes["backups"],
        other_bytes=sizes["other"],
    )


def format_storage_size(size_bytes: int) -> str:
    """Format a byte count in compact binary units."""

    if size_bytes < 0:
        raise ValueError("size_bytes must not be negative")
    if size_bytes < 1024:
        return f"{size_bytes} byte" if size_bytes == 1 else f"{size_bytes} bytes"

    size = float(size_bytes)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        size /= 1024
        if size < 1024 or unit == "PB":
            return f"{size:.1f} {unit}"
    return f"{size:.1f} PB"
