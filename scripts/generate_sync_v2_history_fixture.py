"""Public synthetic Python publications/recovery tree for Android provider tests."""

import base64
import hashlib
import itertools
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from personal_hub.metrics.contracts import STEPS, Measurement
from personal_hub.sync.history import HistoryPayload, HistorySource, identity
from personal_hub.sync.v2.contracts import (
    MAX_COMMIT_BUNDLE_BYTES,
    MAX_COMMIT_BYTES,
    Operation,
    ReceiveCursor,
    StreamIdentity,
    WriterRegistration,
    canonical_json,
)
from personal_hub.sync.v2.discovery import make_next, next_id, registration_id
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.publication import prepare_publications, validate_prepared
from personal_hub.sync.v2.recovery import (
    CatalogEntry,
    CatalogPage,
    CatalogRange,
    CoveragePage,
    ObjectReference,
    RecoveryAnnouncement,
    RecoveryManifest,
    announcement_id,
)
from personal_hub.tasks.contracts import HubTask


def generate(root: Path):
    stamp = datetime(2026, 12, 30, tzinfo=UTC)
    base = dict(
        profile_id="synthetic-history-provider", device_id="a" * 32, incarnation_id="b" * 32
    )
    source = HistorySource(
        source_id="synthetic-phone",
        name="Synthetic phone",
        metric_ids=("steps",),
        reporting_timezone="UTC",
    )
    reading = Measurement(
        record_id="steps:UTC:2026-12-30",
        metric_id="steps",
        revision=2,
        value=20,
        unit="count",
        start=stamp,
        end=stamp + timedelta(days=1),
        timezone="UTC",
        reporting_date=stamp.date(),
    )
    task = HubTask(
        task_id=UUID(int=100), title="Unsupported desktop task", created_at=stamp, updated_at=stamp
    )
    originals, cursors, streams = {}, [], []
    codec = ObjectCodec(None)
    counter = itertools.count(1)
    with patch(
        "personal_hub.sync.v2.publication.uuid4", side_effect=lambda: UUID(int=next(counter))
    ):
        for collection, key, content, origin, source_id in (
            ("metric_definitions", ["steps"], STEPS.model_dump(mode="json"), "shared", None),
            (
                "metric_sources",
                [source.source_id],
                source.model_dump(mode="json"),
                source.source_id,
                None,
            ),
            (
                "measurements",
                [source.source_id, reading.record_id],
                reading.model_dump(mode="json"),
                source.source_id,
                source.source_id,
            ),
            ("tasks", [str(task.task_id)], task.model_dump(mode="json"), None, None),
        ):
            stream = StreamIdentity(**base, collection=collection)
            payload = (
                content
                if collection == "tasks"
                else HistoryPayload(origin=origin, source_id=source_id, data=content).model_dump(
                    mode="json"
                )
            )
            operation = Operation(
                **stream.model_dump(),
                sequence=1,
                kind="upsert",
                record_id=key[0] if collection == "tasks" else identity(collection, key),
                updated_at=stamp,
                payload=payload,
                source_revision=2 if collection == "measurements" else None,
            )
            before = ReceiveCursor(**stream.model_dump())
            prepared = next(prepare_publications((operation,), before, codec))
            commit = validate_prepared(prepared, codec)
            originals.update(prepared.objects)
            originals[prepared.commit_id] = prepared.commit_bytes
            originals[next_id(before)] = codec.encode(
                canonical_json(make_next(prepared.commit_id, commit)),
                plaintext_limit=MAX_COMMIT_BYTES,
                bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
            )
            streams.append(stream.model_dump(mode="json"))
            cursors.append(
                ReceiveCursor(**stream.model_dump(), last_sequence=1, commit_id=prepared.commit_id)
            )
    registration = WriterRegistration(
        **base, receives=("tasks", "metric_definitions", "metric_sources", "measurements")
    )
    rid = registration_id(registration)
    registration_bytes = codec.encode(
        canonical_json(registration),
        plaintext_limit=MAX_COMMIT_BYTES,
        bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
    )
    files = []

    def add(path, identifier, content):
        files.append(
            dict(path=path, object_id=identifier, content=base64.b64encode(content).decode())
        )

    entries = [
        CatalogEntry(
            kind="registry",
            object_id=rid,
            byte_count=len(registration_bytes),
            sha256=hashlib.sha256(registration_bytes).hexdigest(),
            archive_checkpoint_id="f" * 32,
        )
    ]
    for identifier, content in originals.items():
        entries.append(
            CatalogEntry(
                kind="objects",
                object_id=identifier,
                byte_count=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
                archive_checkpoint_id="f" * 32,
            )
        )
    entries.sort(key=lambda entry: entry.key)
    checkpoint, catalog_id, coverage_id = ("c" * 32, "d" * 32, "e" * 32)

    def encode(value):
        return codec.encode(
            canonical_json(value),
            plaintext_limit=MAX_COMMIT_BYTES,
            bundle_limit=MAX_COMMIT_BUNDLE_BYTES,
        )

    catalog = encode(CatalogPage(items=tuple(entries)))
    coverage = encode(CoveragePage(cursors=tuple(cursors)))
    manifest = RecoveryManifest(
        checkpoint_id=checkpoint,
        profile_id=base["profile_id"],
        replica_device_id=base["device_id"],
        replica_incarnation_id=base["incarnation_id"],
        catalog=CatalogRange(
            object_id=catalog_id,
            byte_count=len(catalog),
            sha256=hashlib.sha256(catalog).hexdigest(),
            first_key=entries[0].key,
            last_key=entries[-1].key,
        ),
        coverage=(
            ObjectReference(
                object_id=coverage_id,
                byte_count=len(coverage),
                sha256=hashlib.sha256(coverage).hexdigest(),
            ),
        ),
        registrations=(rid,),
        collections=tuple(stream["collection"] for stream in streams),
        object_count=len(entries),
    )
    announcement = RecoveryAnnouncement(
        profile_id=base["profile_id"],
        replica_device_id=base["device_id"],
        replica_incarnation_id=base["incarnation_id"],
        checkpoint_id=checkpoint,
    )
    add(["recovery-registry"], rid, registration_bytes)
    add(
        ["recovery-index"],
        announcement_id(base["profile_id"], base["device_id"], base["incarnation_id"], None),
        encode(announcement),
    )
    add(["recovery-heads"], rid, encode(announcement))
    add(["recovery", checkpoint, "catalog"], catalog_id, catalog)
    add(["recovery", checkpoint, "catalog"], coverage_id, coverage)
    add(["recovery", checkpoint, "catalog"], checkpoint, encode(manifest))
    add(["recovery", "f" * 32, "archive-registry"], rid, registration_bytes)
    for identifier, content in originals.items():
        add(["recovery", "f" * 32, "archive-objects"], identifier, content)
    fixture = dict(
        description="Synthetic Python-origin publications and sealed recovery; no user data.",
        profile_id=base["profile_id"],
        streams=streams,
        files=files,
    )
    (root / "sync-v2-history.fixture.json").write_text(
        json.dumps(fixture, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    generate(Path(__file__).resolve().parents[1] / "contracts")
