"""Read-only daily phone upload files: one growing file per phone writer and day.

Each file is a series of gzip members. A member holds the same immutable objects a
writer otherwise publishes as separate files, so commit order, hashes and protection
are checked exactly as before. A damaged or unfinished tail is ignored until the
phone uploads the file again. Nothing here writes to the shared folder.
"""

from __future__ import annotations

import gzip
import re
import zlib
from pathlib import Path

from sqlalchemy import select

from personal_hub.storage.database import HubSyncV2ReplicaObjectRow
from personal_hub.sync.v2.contracts import (
    MAX_BUNDLE_BYTES,
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    NextCommit,
    StreamIdentity,
)
from personal_hub.sync.v2.journal import stream_key
from personal_hub.sync.v2.transport import ObjectMissing, SyncPaused, TransportError

UPLOAD_DIRECTORY = "phone-uploads"
UPLOAD_STATE = "sync.v2.phone_uploads"
UPLOAD_HEADER = b"personal-hub-phone-upload-v1"
UPLOAD_NAME = re.compile(r"phone-(\d{4}-\d{2}-\d{2})-([a-f0-9]{32})\.phub")
# A phone closes a member near 1 MiB; one object may be as large as a full bundle.
MAX_MEMBER_BYTES = 2 * MAX_BUNDLE_BYTES + 1024 * 1024
MAX_LOADED_BYTES = 64 * 1024 * 1024
MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_FILES = 10_000
_LINE = re.compile(rb"(registry|objects|next) ([a-f0-9]{32}) (\{.*\})", re.DOTALL)


def encode_member(entries) -> bytes:
    """One member from (kind, object_id, envelope); the phone writes the same text."""
    lines = [UPLOAD_HEADER]
    for kind, identifier, content in entries:
        line = b" ".join((kind.encode(), identifier.encode(), content))
        if b"\n" in line or not _LINE.fullmatch(line):
            raise ValueError("A phone upload entry is invalid.")
        lines.append(line)
    return gzip.compress(b"\n".join(lines) + b"\n", mtime=0)


def parse_member(text: bytes):
    lines = text.split(b"\n")
    if len(lines) < 2 or lines[0] != UPLOAD_HEADER or lines[-1]:
        raise ValueError("A phone upload section is invalid.")
    for line in lines[1:-1]:
        match = _LINE.fullmatch(line)
        if match is None or len(match[3]) > MAX_BUNDLE_BYTES:
            raise ValueError("A phone upload entry is invalid.")
        yield match[1].decode(), match[2].decode(), match[3]


class PhoneUploads:
    def __init__(self, root: Path, codec, settings, *, allowed, budget):
        self.root, self.codec, self.settings = Path(root), codec, settings
        self.allowed, self.budget = allowed, budget
        saved = settings.get(UPLOAD_STATE, {})
        self.state = dict(saved) if isinstance(saved, dict) else {}
        self._saved = dict(self.state)
        self.objects, self.registrations = {}, {}
        self._loaded = {}  # file name -> (size, mtime, complete, {next_id: envelope})
        self._files = {}
        self.truncated = False

    def _check(self):
        if not self.allowed():
            raise SyncPaused("Synchronization is paused.")

    def _list(self):
        self._check()
        try:
            if self.root.is_symlink() or self.root.is_junction():
                raise TransportError("The phone upload folder is invalid.")
            if not self.root.is_dir():
                return {}
            files = {}
            for target in self.root.iterdir():
                self._check()
                # Cloud conflict copies and temporary files are not uploads.
                if not UPLOAD_NAME.fullmatch(target.name):
                    continue
                if target.is_symlink() or target.is_junction() or not target.is_file():
                    continue
                details = target.stat()
                files[target.name] = (details.st_size, details.st_mtime_ns)
                if len(files) > MAX_FILES:
                    raise TransportError("The phone upload folder holds too many files.")
            return dict(sorted(files.items()))
        except OSError as error:
            raise TransportError("The phone upload folder is unavailable.") from error

    def _members(self, name):
        """Yield whole valid members; return early at an unfinished or damaged tail."""
        decoder, text = zlib.decompressobj(31), bytearray()
        with (self.root / name).open("rb") as stream:
            pending = b""
            while True:
                if not pending:
                    # Bounded by time and MAX_FILE_BYTES: a first upload can be larger
                    # than one slice may transfer, and its objects are charged when read.
                    self.budget.check()
                    pending = stream.read(64 * 1024)
                    if not pending:
                        # A clean end leaves no started member behind.
                        return not text and not self._started
                self._started = True
                text += decoder.decompress(pending, MAX_MEMBER_BYTES + 1 - len(text))
                if len(text) > MAX_MEMBER_BYTES:
                    return False
                if decoder.eof:
                    yield bytes(text)
                    pending, self._started = decoder.unused_data, False
                    decoder, text = zlib.decompressobj(31), bytearray()
                else:
                    pending = decoder.unconsumed_tail

    def _read(self, name):
        objects, registry, announcements = {}, {}, {}
        self._started = False
        members, complete, total = self._members(name), False, 0
        while True:
            try:
                text = next(members)
                entries = list(parse_member(text))
            except StopIteration as end:
                complete = bool(end.value)
                break
            except (ValueError, zlib.error):
                break
            total += len(text)
            if total > MAX_FILE_BYTES:
                break
            for kind, identifier, content in entries:
                target = registry if kind == "registry" else objects
                target[identifier] = content
                if kind == "next":
                    announcements[identifier] = content
        return objects, registry, announcements, complete, total

    def _continues(self, known, needed):
        return any(needed(key, *span) for key, span in known.get("rest", {}).items())

    def skipped_file_wanted(self, needed):
        """A later day was skipped at the start, and this slice filled the gap before it."""
        return any(
            self._continues(self.state[name], needed)
            for name in self._files
            if name not in self._loaded
        )

    def load(self, needed):
        """Read new or changed files, and old ones whose next part is now wanted.

        `needed(stream_key, first, last)` tells whether that stored range can continue now.
        """
        self._files = self._list()
        self.state = {name: value for name, value in self.state.items() if name in self._files}
        total = 0
        for name, (size, modified) in self._files.items():
            known = self.state.get(name)
            if (
                isinstance(known, dict)
                and known.get("size") == size
                and known.get("mtime") == modified
                and not self._continues(known, needed)
            ):
                continue
            if total >= MAX_LOADED_BYTES:
                self.truncated = True
                break
            try:
                objects, registry, announcements, complete, count = self._read(name)
            except OSError as error:
                raise TransportError("A phone upload could not be read.") from error
            total += count
            self.objects.update(objects)
            self.registrations.update(registry)
            self._loaded[name] = (size, modified, complete, announcements)

    def read(self, kind, identifier, *, limit):
        content = (self.registrations if kind == "registry" else self.objects).get(identifier)
        if content is None:
            raise ObjectMissing("A phone upload does not hold this object.")
        if len(content) > limit:
            raise TransportError("Sync object exceeds its read budget or is empty.")
        return content

    def _remaining(self, session, announcements, position):
        identifiers = list(announcements)
        received = set()
        for start in range(0, len(identifiers), 500):
            received.update(
                session.scalars(
                    select(HubSyncV2ReplicaObjectRow.object_id).where(
                        HubSyncV2ReplicaObjectRow.kind == "objects",
                        HubSyncV2ReplicaObjectRow.object_id.in_(identifiers[start : start + 500]),
                    )
                )
            )
        rest, valid = {}, True
        for identifier in identifiers:
            if identifier in received:
                continue
            self.budget.check()
            try:
                value = NextCommit.model_validate_json(
                    self.codec.decode(
                        announcements[identifier],
                        plaintext_limit=MAX_COMMIT_BYTES,
                        bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
                    )
                )
            except ValueError:
                valid = False
                continue
            identity = StreamIdentity.model_validate(
                value.model_dump(include=set(StreamIdentity.model_fields))
            )
            if position(identity) >= value.last_sequence:
                continue
            key = stream_key(identity)
            first, last = rest.get(key, (value.previous_sequence, value.last_sequence))
            rest[key] = [min(first, value.previous_sequence), max(last, value.last_sequence)]
        return rest, valid

    def finish(self, session, position):
        """Remember what each file still holds, once a slice has received all it can."""
        for name, (size, modified, complete, announcements) in self._loaded.items():
            rest, valid = self._remaining(session, announcements, position)
            self.state[name] = {
                "size": size,
                "mtime": modified,
                "rest": rest,
                "complete": complete and valid,
            }

    def save(self):
        if self.state != self._saved:
            self.settings.set(UPLOAD_STATE, self.state)

    def summary(self, gap):
        """Newest upload and whether an earlier day is missing; `gap(stream_key, first)`."""
        if not self._files:
            return None
        newest = max(self._files, key=lambda name: (UPLOAD_NAME.fullmatch(name)[1], name))
        values = [value for value in self.state.values() if isinstance(value, dict)]
        return {
            "day": UPLOAD_NAME.fullmatch(newest)[1],
            "updated_at": self._files[newest][1] // 1_000_000_000,
            "files": len(self._files),
            "incomplete": any(not value.get("complete") for value in values),
            "missing_earlier": any(
                gap(key, first)
                for value in values
                for key, (first, _last) in value.get("rest", {}).items()
            ),
        }


class WithUploads:
    """Uploaded phone objects first; everything else, and every write, is unchanged."""

    def __init__(self, primary, uploads, kind):
        self.primary, self.uploads, self.kind = primary, uploads, kind

    def read(self, identifier, *, limit):
        try:
            return self.uploads.read(self.kind, identifier, limit=limit)
        except ObjectMissing:
            return self.primary.read(identifier, limit=limit)

    def create(self, identifier, content):
        return self.primary.create(identifier, content)
