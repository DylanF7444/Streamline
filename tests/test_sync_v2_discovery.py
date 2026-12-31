from datetime import UTC, datetime

import pytest

from personal_hub.storage.database import HubDatabase
from personal_hub.sync.v2.contracts import (
    ReceiveCursor,
    StreamIdentity,
    WriterRegistration,
    canonical_json,
)
from personal_hub.sync.v2.discovery import (
    list_registrations,
    publish_registration,
    read_next,
    read_registration,
)
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.journal import SyncJournal
from personal_hub.sync.v2.transport import SharedFolderObjectTransport, TransportError

IDENTITY = StreamIdentity(
    profile_id="synthetic", device_id="a" * 32, incarnation_id="b" * 32, collection="tasks"
)


@pytest.mark.parametrize("passphrase", [None, "synthetic fixture password"])
def test_protected_registration_and_constant_work_next_discovery(tmp_path, passphrase):
    db = HubDatabase(tmp_path / "native.db")
    db.migrate()
    try:
        journal = SyncJournal(db)
        transport = SharedFolderObjectTransport(tmp_path / "objects", allowed=lambda: True)
        registry = SharedFolderObjectTransport(tmp_path / "registry", allowed=lambda: True)
        codec = ObjectCodec(passphrase)
        registration = WriterRegistration(
            **IDENTITY.model_dump(exclude={"collection"}), receives=("tasks",)
        )
        encoded = codec.encode(canonical_json(registration))
        publish_registration(registration, registry, codec, encoded=encoded)
        identifiers = list_registrations(registry.root, allowed=lambda: True)
        assert len(identifiers) == 1
        bucket = registry.root / identifiers[0][:2]
        (bucket / (identifiers[0] + " (conflicted copy).object")).write_bytes(b"incomplete")
        assert list_registrations(registry.root, allowed=lambda: True) == identifiers
        assert (
            read_registration(identifiers[0], registry, codec, profile_id="synthetic")
            == registration
        )
        cursor = ReceiveCursor(**IDENTITY.model_dump())
        assert read_next(cursor, transport, codec) is None
        with db.session() as session:
            journal.append_in_session(
                session,
                IDENTITY,
                record_id="synthetic",
                kind="upsert",
                updated_at=datetime(2026, 12, 30, tzinfo=UTC),
                payload={"title": "Synthetic"},
            )
        identifier = journal.prepare_next(IDENTITY, codec)
        assert journal.publish_next(IDENTITY, transport, codec, allowed=lambda: True) == identifier
        announcement = read_next(cursor, transport, codec)
        assert announcement.commit_id == identifier
        after = ReceiveCursor(**IDENTITY.model_dump(), last_sequence=1, commit_id=identifier)
        assert read_next(after, transport, codec) is None
    finally:
        db.close()


def test_registration_metadata_is_bounded_and_does_not_follow_links(tmp_path):
    root = tmp_path / "registry"
    (root / "invalid-directory").mkdir(parents=True)
    with pytest.raises(TransportError):
        list_registrations(root, allowed=lambda: True)
