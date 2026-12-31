"""Refresh checked-in candidate schemas and synthetic conformance fixture."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from personal_hub.sync.v2.contracts import (
    AppliedAcknowledgement,
    AtomicFamily,
    NextCommit,
    OperationBatch,
    PublicationCommit,
    ReceiveCursor,
    WriterRegistration,
    canonical_json,
)
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.membership import WriterRetirement
from personal_hub.sync.v2.recovery import (
    CatalogPage,
    CoveragePage,
    RecoveryAnnouncement,
    RecoveryManifest,
)


def main():
    root = Path(__file__).resolve().parents[1] / "contracts"
    schemas = {
        "description": "Version 2 wire contracts; native validation and explicit migration are also required."
    }
    for key, model in (
        ("batch", OperationBatch),
        ("commit", PublicationCommit),
        ("cursor", ReceiveCursor),
        ("family", AtomicFamily),
        ("registration", WriterRegistration),
        ("next", NextCommit),
        ("ack", AppliedAcknowledgement),
        ("recovery_catalog", CatalogPage),
        ("recovery_coverage", CoveragePage),
        ("recovery", RecoveryManifest),
        ("recovery_next", RecoveryAnnouncement),
        ("retirement", WriterRetirement),
    ):
        schemas[key] = model.model_json_schema()
    (root / "sync-v2.schema.json").write_text(
        json.dumps(schemas, indent=2) + "\n", encoding="utf-8"
    )
    from personal_hub.sync.history import SPECS, HistoryPayload

    native = {collection: spec[1].model_json_schema() for collection, spec in SPECS.items()}
    native["wrapper"] = HistoryPayload.model_json_schema()
    (root / "sync-v2-native.schema.json").write_text(
        json.dumps(native, indent=2) + "\n", encoding="utf-8"
    )
    path = root / "sync-v2.fixture.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    batch = OperationBatch.model_validate_json(json.dumps(fixture["batch"]))
    fixture["batch"] = batch.model_dump(mode="json")
    fixture["canonical_batch"] = canonical_json(batch).decode()
    envelope = ObjectCodec(None).encode(canonical_json(batch))
    fixture["plain_envelope"] = envelope.decode()
    # Fixed randomness belongs only to this public synthetic conformance vector.
    fixture["synthetic_passphrase"] = "synthetic fixture password"
    with patch(
        "personal_hub.sync.v2.envelope.os.urandom", side_effect=[bytes(range(16)), bytes(range(12))]
    ):
        fixture["protected_envelope"] = (
            ObjectCodec(fixture["synthetic_passphrase"]).encode(canonical_json(batch)).decode()
        )
    fixture["commit"]["batches"][0].update(
        byte_count=len(envelope), sha256=hashlib.sha256(envelope).hexdigest()
    )
    path.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    from generate_sync_v2_history_fixture import generate

    generate(root)


if __name__ == "__main__":
    main()
