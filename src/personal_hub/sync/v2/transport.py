"""Bounded immutable-object transport, separate from merge and domain repositories."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from personal_hub.sync.v2.contracts import MAX_BUNDLE_BYTES, MAX_COMMIT_BUNDLE_BYTES


class TransportError(RuntimeError):
    """Safe transport failure; messages must not contain paths or content."""


class ObjectMissing(TransportError):
    """A referenced object has not arrived; keep the last good publication."""


class ObjectConflict(TransportError):
    """An immutable identity already has different content; never overwrite it."""


class SyncPaused(TransportError):
    """Permission or context changed before an operation completed."""


class ObjectTransport(Protocol):
    def read(self, object_id: str, *, limit: int) -> bytes: ...

    def create(self, object_id: str, content: bytes) -> None: ...


def validate_object_id(object_id: str) -> None:
    if not isinstance(object_id, str) or re.fullmatch(r"[a-f0-9]{32}", object_id) is None:
        raise TransportError("Sync object identity is invalid.")


class LocalObjectTransport:
    """Local filesystem experiment; cloud/SMB/SAF capabilities remain separate gates.

    Stage, fsync, then hard-link without replacement. A filesystem that cannot
    provide that primitive fails safely; it never falls back to truncating a target.
    Construction performs no filesystem I/O, so a paused run does not probe roots.
    """

    def __init__(
        self, root: Path, *, allowed: Callable[[], bool], anchor: Path | None = None
    ) -> None:
        self.root = Path(root)
        self.anchor = Path(anchor) if anchor is not None else self.root
        try:
            relative = self.root.relative_to(self.anchor)
            if ".." in relative.parts:
                raise ValueError("parent traversal")
        except ValueError as error:
            raise TransportError("Sync object root is outside its selected directory.") from error
        self.allowed = allowed
        self.before_io = None
        self.after_io = None

    def _check(self) -> None:
        if not self.allowed():
            raise SyncPaused("Synchronization is paused.")

    def _before(self, count):
        self._check()
        if self.before_io:
            self.before_io(count)

    def _after(self, count):
        if self.after_io:
            self.after_io(count)
        self._check()

    def _read_stream(self, stream, limit):
        data = bytearray()
        while len(data) <= limit:
            count = min(64 * 1024, limit + 1 - len(data))
            self._before(count)
            block = stream.read(count)
            self._after(len(block))
            if not block:
                break
            data.extend(block)
        return bytes(data)

    def _path(self, object_id: str, *, create: bool) -> Path:
        self._check()
        validate_object_id(object_id)
        # The selected root and each descendant must stay ordinary directories.
        bucket = self.root / object_id[:2]
        try:
            ancestors = [self.anchor]
            for part in self.root.relative_to(self.anchor).parts:
                ancestors.append(ancestors[-1] / part)
            for directory in (*ancestors, bucket):
                self._check()
                if directory.is_symlink() or directory.is_junction():
                    raise TransportError("Sync object directory is invalid.")
                if create:
                    directory.mkdir(parents=True, exist_ok=True)
                if directory.exists() and not directory.is_dir():
                    raise TransportError("Sync object directory is invalid.")
            target = bucket / (object_id + ".object")
            if target.is_symlink() or target.is_junction():
                raise TransportError("Sync object path is invalid.")
            return target
        except OSError as error:
            raise TransportError("Sync object directory is unavailable.") from error

    def read(self, object_id: str, *, limit: int) -> bytes:
        self._check()
        if type(limit) is not int or not 1 <= limit <= MAX_BUNDLE_BYTES:
            raise TransportError("Sync object read budget is invalid.")
        target = self._path(object_id, create=False)
        try:
            with target.open("rb") as stream:
                data = self._read_stream(stream, limit)
        except FileNotFoundError as error:
            raise ObjectMissing("A sync object is waiting to arrive.") from error
        except OSError as error:
            raise TransportError("A sync object could not be read.") from error
        self._check()
        if not data or len(data) > limit:
            raise TransportError("Sync object exceeds its read budget or is empty.")
        return data

    def create(self, object_id: str, content: bytes) -> None:
        self._check()
        if not isinstance(content, bytes) or not 1 <= len(content) <= MAX_BUNDLE_BYTES:
            raise TransportError("Sync object write budget is invalid.")
        target = self._path(object_id, create=True)
        temporary = None
        try:
            descriptor, filename = tempfile.mkstemp(prefix=".pending-", dir=target.parent)
            temporary = Path(filename)
            with os.fdopen(descriptor, "wb") as stream:
                self._before(len(content))
                written = stream.write(content)
                self._after(written)
                stream.flush()
                os.fsync(stream.fileno())
            self._check()
            try:
                os.link(temporary, target)
            except FileExistsError:
                if self.read(object_id, limit=MAX_BUNDLE_BYTES) != content:
                    raise ObjectConflict(
                        "An immutable sync object has different content."
                    ) from None
        except OSError as error:
            raise TransportError("A sync object could not be published safely.") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


class SharedFolderObjectTransport(LocalObjectTransport):
    """Cloud-folder writer with resumable exact bytes, without rename assumptions.

    A commit is still the publication boundary. A partial data/commit file cannot
    pass envelope/reference validation. Retry may fill only the verified prefix of
    the caller's already persisted bytes; divergent content is never truncated.
    This does not assert cloud durability or elect a writer across devices.
    """

    def create(self, object_id: str, content: bytes) -> None:
        self._check()
        if not isinstance(content, bytes) or not 1 <= len(content) <= MAX_BUNDLE_BYTES:
            raise TransportError("Sync object write budget is invalid.")
        target = self._path(object_id, create=True)
        try:
            try:
                stream = target.open("x+b")
            except FileExistsError:
                stream = target.open("r+b")
            with stream:
                existing = self._read_stream(stream, len(content))
                self._check()
                if not content.startswith(existing):
                    raise ObjectConflict("An immutable sync object has different content.")
                position = len(existing)
                # Use fixed offsets, not O_APPEND: simultaneous identical retries
                # cannot append a second suffix. Final readback detects interference.
                while position < len(content):
                    self._check()
                    stream.seek(position)
                    self._before(min(64 * 1024, len(content) - position))
                    written = stream.write(content[position : position + 64 * 1024])
                    if not written:
                        raise TransportError("A sync object write made no progress.")
                    position += written
                    self._after(written)
                stream.flush()
                os.fsync(stream.fileno())
            if self.read(object_id, limit=len(content)) != content:
                raise ObjectConflict("Sync object readback did not match its durable bytes.")
        except OSError as error:
            raise TransportError("A sync object could not be published safely.") from error


class AdvisoryHeadTransport(LocalObjectTransport):
    """Replaceable discovery hint only; never a commit, cursor or deletion authority."""

    def create(self, object_id: str, content: bytes) -> None:
        self._check()
        if not isinstance(content, bytes) or not 1 <= len(content) <= MAX_COMMIT_BUNDLE_BYTES:
            raise TransportError("The recovery discovery hint exceeds its byte budget.")
        target = self._path(object_id, create=True)
        temporary = None
        try:
            descriptor, filename = tempfile.mkstemp(prefix=".pending-", dir=target.parent)
            temporary = Path(filename)
            with os.fdopen(descriptor, "wb") as stream:
                self._before(len(content))
                written = stream.write(content)
                self._after(written)
                stream.flush()
                os.fsync(stream.fileno())
            self._check()
            os.replace(temporary, target)
            if self.read(object_id, limit=MAX_COMMIT_BUNDLE_BYTES) != content:
                raise TransportError("The recovery discovery hint failed readback verification.")
        except OSError as error:
            raise TransportError("The recovery discovery hint could not be updated.") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
