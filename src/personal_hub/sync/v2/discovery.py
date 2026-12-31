"""Small protected writer catalog and immutable next-publication indexes.

No shared election, rewritten merged head, cloud mtime or directory ordering is
authoritative. Known cursors probe one deterministic index; unchanged archives are
not read. Missing indexes wait or are repaired from a writer's durable outbox.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from personal_hub.sync.v2.contracts import (
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    NextCommit,
    PublicationCommit,
    ReceiveCursor,
    StreamIdentity,
    WriterRegistration,
    canonical_json,
)
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.publication import PublicationError
from personal_hub.sync.v2.transport import (
    ObjectMissing,
    ObjectTransport,
    SharedFolderObjectTransport,
    TransportError,
)

MAX_WRITERS = 64


def registration_id(registration: WriterRegistration) -> str:
    # Capabilities may change only with a new protocol installation incarnation.
    identity = [registration.profile_id, registration.device_id, registration.incarnation_id]
    return hashlib.sha256("/".join(identity).encode()).hexdigest()[:32]


def next_id(cursor: ReceiveCursor) -> str:
    identity = StreamIdentity.model_validate(
        cursor.model_dump(include=set(StreamIdentity.model_fields))
    )
    return hashlib.sha256(
        canonical_json(identity) + b"/next/" + (cursor.commit_id or "first").encode()
    ).hexdigest()[:32]


def publish_registration(
    registration, transport: ObjectTransport, codec: ObjectCodec, *, encoded: bytes
):
    # Encryption is randomized; the caller persists `encoded` before publication.
    decoded = WriterRegistration.model_validate_json(
        codec.decode(
            encoded, plaintext_limit=MAX_COMMIT_BYTES, bundle_limit=MAX_COMMIT_BUNDLE_BYTES
        )
    )
    if decoded != registration:
        raise PublicationError("The durable registration bytes do not match this writer.")
    identifier = registration_id(registration)
    transport.create(identifier, encoded)
    if transport.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES) != encoded:
        raise PublicationError("Writer registration verification failed.")


def list_registrations(root: Path, *, allowed, limit=MAX_WRITERS) -> tuple[str, ...]:
    """Bound metadata enumeration; do not recurse into archive objects."""
    adapter = SharedFolderObjectTransport(root, allowed=allowed)
    if type(limit) is not int or not 1 <= limit <= 4096:
        raise TransportError("Invalid metadata catalog budget.")
    adapter._check()
    if root.is_symlink() or root.is_junction():
        raise TransportError("The writer catalog path is invalid.")
    if not root.exists():
        return ()
    result = []
    count = 0
    entries = 0
    try:
        for bucket in root.iterdir():
            adapter._check()
            count += 1
            if (
                count > 256
                or not re.fullmatch(r"[a-f0-9]{2}", bucket.name)
                or bucket.is_symlink()
                or bucket.is_junction()
                or not bucket.is_dir()
            ):
                raise TransportError(
                    "The writer catalog exceeds its metadata budget or is invalid."
                )
            for target in bucket.iterdir():
                adapter._check()
                entries += 1
                if entries > 8192:
                    raise TransportError("The writer catalog exceeds its bounded entry budget.")
                match = re.fullmatch(r"([a-f0-9]{32})\.object", target.name)
                # Cloud conflict copies and temporary files are not identities.
                # Never read or follow them, and retain a separate enumeration cap.
                if (
                    not match
                    or target.is_symlink()
                    or target.is_junction()
                    or not target.is_file()
                    or not match[1].startswith(bucket.name)
                ):
                    continue
                result.append(match[1])
                if len(result) > limit:
                    raise TransportError("The writer catalog exceeds the supported device limit.")
    except OSError as error:
        raise TransportError("The writer catalog is unavailable.") from error
    return tuple(sorted(result))


def read_registration(identifier, transport: ObjectTransport, codec: ObjectCodec, *, profile_id):
    registration = WriterRegistration.model_validate_json(
        codec.decode(
            transport.read(identifier, limit=MAX_COMMIT_BUNDLE_BYTES),
            plaintext_limit=MAX_COMMIT_BYTES,
            bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
        )
    )
    if registration_id(registration) != identifier or registration.profile_id != profile_id:
        raise PublicationError("The writer catalog identity or profile is invalid.")
    return registration


def make_next(commit_id: str, commit: PublicationCommit) -> NextCommit:
    return NextCommit(
        **commit.model_dump(include=set(StreamIdentity.model_fields)),
        previous_commit_id=commit.previous_commit_id,
        previous_sequence=commit.previous_sequence,
        commit_id=commit_id,
        last_sequence=commit.last_sequence,
    )


def read_next(
    cursor: ReceiveCursor, transport: ObjectTransport, codec: ObjectCodec
) -> NextCommit | None:
    try:
        encoded = transport.read(next_id(cursor), limit=MAX_COMMIT_BUNDLE_BYTES)
    except ObjectMissing:
        return None
    announcement = NextCommit.model_validate_json(
        codec.decode(
            encoded, plaintext_limit=MAX_COMMIT_BYTES, bundle_limit=MAX_COMMIT_BUNDLE_BYTES
        )
    )
    stream = StreamIdentity.model_validate(
        announcement.model_dump(include=set(StreamIdentity.model_fields))
    )
    expected = StreamIdentity.model_validate(
        cursor.model_dump(include=set(StreamIdentity.model_fields))
    )
    if (
        stream != expected
        or announcement.previous_sequence != cursor.last_sequence
        or announcement.previous_commit_id != cursor.commit_id
    ):
        raise PublicationError("The immutable publication index has diverged.")
    return announcement
