"""Bounded, lossless gzip archives for verified SQLite backups."""

from __future__ import annotations

import gzip
import os
import tempfile
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MAX_EXPANDED_BACKUP_BYTES = 4 * 1024**3
_CHUNK_BYTES = 1024**2


def compress_backup_file(source: Path, destination: Path) -> None:
    """Write a deterministic archive without including the original path."""
    if source.stat().st_size > MAX_EXPANDED_BACKUP_BYTES:
        raise ValueError("Backup exceeds the 4 GiB compressed restore limit")
    with source.open("rb") as original, destination.open("wb") as output:
        with gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as archive:
            while chunk := original.read(_CHUNK_BYTES):
                archive.write(chunk)
        # Flush the complete stream, including its checksum, before an old
        # recovery copy can be replaced or removed.
        output.flush()
        os.fsync(output.fileno())


def files_equal(first: Path, second: Path) -> bool:
    with first.open("rb") as left, second.open("rb") as right:
        while True:
            a, b = left.read(_CHUNK_BYTES), right.read(_CHUNK_BYTES)
            if a != b:
                return False
            if not a:
                return True


@contextmanager
def expanded_backup(source: Path, parent: Path) -> Iterator[Path]:
    """Accept raw SQLite or gzip, bounding expanded bytes and checking gzip CRC."""
    with source.open("rb") as stream:
        compressed = stream.read(2) == b"\x1f\x8b"
    if not compressed:
        # Older versions allowed any backup filename, including .gz for raw
        # SQLite. Detect bytes rather than trusting the filename extension.
        yield source
        return
    with tempfile.TemporaryDirectory(prefix=".personal-hub-expand-", dir=parent) as directory:
        target = Path(directory) / "backup.sqlite"
        try:
            with gzip.open(source, "rb") as archive, target.open("wb") as output:
                size = 0
                while chunk := archive.read(
                    min(_CHUNK_BYTES, MAX_EXPANDED_BACKUP_BYTES - size + 1)
                ):
                    size += len(chunk)
                    if size > MAX_EXPANDED_BACKUP_BYTES:
                        raise ValueError("Expanded backup exceeds the 4 GiB restore limit")
                    output.write(chunk)
        except (OSError, EOFError, zlib.error) as error:
            raise ValueError("Backup archive is damaged or incomplete") from error
        yield target
