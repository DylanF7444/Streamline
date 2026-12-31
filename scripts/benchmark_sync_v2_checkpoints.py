"""Seal, reuse and replay a completed synthetic native deletion workload.

Accepts only the marked directory produced by benchmark_sync_v2_deletions.py.
No original objects are removed: pinned replay deliberately uses recovery files
alone. The retained report includes native counts and actual archive disk sizes.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from benchmark_sync_v2_deletions import markers, suppressed

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.storage.database import HubSyncV2CheckpointRow
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.recovery import (
    RecoveryManifest,
    create_checkpoint,
    publish_checkpoint,
)
from personal_hub.sync.v2.storage_budget import inspect_storage


def archive_bytes(root):
    return sum(path.stat().st_size for path in root.glob("*/archive-*/*/*.object"))


def run(directory):
    specification = json.loads((directory / "synthetic-native-scale.json").read_text())
    previous = json.loads((directory / "deletion-report.json").read_text())
    if (
        specification.get("format") != "personal-hub-synthetic-native-scale-v1"
        or specification.get("encrypted") is not False
        or previous.get("format") != "personal-hub-synthetic-native-deletions-v1"
        or previous.get("persistent_suppression_markers_each") != specification.get("records")
    ):
        raise ValueError("Choose a completed synthetic native deletion benchmark directory.")
    report_path = directory / "checkpoint-report.json"
    if report_path.exists():
        raise ValueError("This acceptance report already exists; preserve its original evidence.")
    total = specification["records"]
    started = time.perf_counter()
    collections = frozenset({"metric_definitions", "metric_sources", "locations"})
    codec = ObjectCodec(None)
    root = directory / "shared"
    with build_hub_container(HubSettings(data_dir=directory / "receiver")) as replica:
        hub = replica.controller
        assert suppressed(hub) == markers(hub) == total
        identity = StreamIdentity(
            profile_id="synthetic-native-scale",
            device_id=hub.sync_service.device_id(),
            incarnation_id="b" * 32,
            collection="locations",
        )
        before = archive_bytes(root / "recovery")
        checkpoint = create_checkpoint(hub.database, identity, codec, collections=collections)
        publish_checkpoint(hub.database, checkpoint, root, codec, allowed=lambda: True)
        first_size = archive_bytes(root / "recovery")
        latest = create_checkpoint(
            hub.database, identity, codec, collections=collections, fresh=True
        )
        assert latest != checkpoint
        publish_checkpoint(hub.database, latest, root, codec, allowed=lambda: True)
        final_size = archive_bytes(root / "recovery")
        assert final_size == first_size
        with hub.database.session() as session:
            manifest = RecoveryManifest.model_validate_json(
                session.get(HubSyncV2CheckpointRow, latest).manifest_json
            )
        storage = inspect_storage(hub)
    published_bytes = 0
    slices = 0
    applied = 0
    with build_hub_container(HubSettings(data_dir=directory / "checkpoint-replay")) as replay:
        hub = replay.controller
        hub.history_sync.configure("travel", True)
        engine = IncrementalSyncEngine(
            hub,
            root,
            identity.model_copy(
                update={"device_id": hub.sync_service.device_id(), "incarnation_id": "c" * 32}
            ),
            codec,
            collections=collections,
            allowed=lambda: True,
        )
        resumed = suppressed(hub)
        for _ in range(4096):
            result = engine.run_checkpoint(manifest)
            slices += 1
            applied += result.applied
            published_bytes += result.transferred_bytes
            print(
                json.dumps(
                    {
                        "phase": "pinned-replay",
                        "slice": slices,
                        "applied": applied,
                        "suppressed_native": suppressed(hub),
                    }
                ),
                flush=True,
            )
            if result.waiting:
                raise RuntimeError("Synthetic pinned checkpoint replay needs repair.")
            if not result.pending:
                break
        else:
            raise RuntimeError("Synthetic checkpoint replay exceeded its slice bound.")
        assert suppressed(hub) == markers(hub) == total
    report = {
        "format": "personal-hub-synthetic-native-checkpoints-v1",
        "native_deletions_recovered": total,
        "checkpoint_objects": manifest.object_count,
        "first_checkpoint_new_original_bytes": first_size - before,
        "unchanged_fresh_checkpoint_new_original_bytes": final_size - first_size,
        "replayed_operations_this_invocation": applied,
        "replay_actual_transfer_bytes": published_bytes,
        "replay_slices": slices,
        "resumed_suppressed_native_records": resumed,
        "storage_after_checkpoint": storage,
        "seconds_this_invocation": round(time.perf_counter() - started, 2),
        "scope": "synthetic native data, sealed pinned recovery and local transport; not cloud/soak",
    }
    report_path.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    run(parser.parse_args().directory.resolve())
