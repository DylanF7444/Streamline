"""Synthetic native deletion acceptance beyond the legacy suppression limit.

Retains only generated zero-coordinate data in an explicitly marked benchmark
directory. Runs normal bootstrap first, then deletes through LocationRepository
and verifies durable native suppression/metadata through publication and reopen.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from benchmark_sync_v2_native import run as baseline
from sqlalchemy import func, select

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.storage.database import HubHistorySyncRow, HubLocationSampleRow
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec


def suppressed(hub):
    with hub.database.session() as session:
        return session.scalar(
            select(func.count())
            .select_from(HubLocationSampleRow)
            .where(HubLocationSampleRow.suppressed.is_(True))
        )


def markers(hub):
    with hub.database.session() as session:
        return session.scalar(
            select(func.count())
            .select_from(HubHistorySyncRow)
            .where(
                HubHistorySyncRow.collection == "locations",
                HubHistorySyncRow.deleted.is_(True),
            )
        )


def run(directory, total):
    baseline(directory, total, False, parallel=True)
    started = time.perf_counter()
    totals = {"published": 0, "applied": 0, "transferred_bytes": 0, "slices": 0}
    with (
        build_hub_container(HubSettings(data_dir=directory / "sender")) as sender,
        build_hub_container(HubSettings(data_dir=directory / "receiver")) as receiver,
    ):
        engines = []
        for container, incarnation in ((sender, "a"), (receiver, "b")):
            hub = container.controller
            engines.append(
                IncrementalSyncEngine(
                    hub,
                    directory / "shared",
                    StreamIdentity(
                        profile_id="synthetic-native-scale",
                        device_id=hub.sync_service.device_id(),
                        incarnation_id=incarnation * 32,
                        collection="locations",
                    ),
                    ObjectCodec(None),
                    collections=frozenset({"metric_definitions", "metric_sources", "locations"}),
                    allowed=lambda: True,
                )
            )
        # Real domain deletion, in separate bounded native transactions. A delete
        # does not shorten retention or erase the durable replay-suppression key.
        origin = datetime(2026, 12, 1, tzinfo=UTC)
        for offset in range(0, total, 1000):
            sender.controller.location_repository.delete(
                "synthetic-scale-phone",
                # Put boundaries between observations. The original synthetic
                # SQL seed used millisecond strings, while ORM bounds serialize
                # microseconds; equal-boundary text comparison is not this test.
                origin + timedelta(seconds=offset, milliseconds=500),
                origin + timedelta(seconds=min(total, offset + 1000), milliseconds=500),
                apply=True,
            )
        assert suppressed(sender.controller) == total
        stalled = 0
        for _ in range(4096):
            results = [engine.run() for engine in engines]
            for result in results:
                for key in ("published", "applied", "transferred_bytes"):
                    totals[key] += getattr(result, key)
            totals["slices"] += 1
            stalled = stalled + 1 if not any(r.published or r.applied for r in results) else 0
            print(
                json.dumps(
                    {
                        "phase": "native-deletion",
                        **totals,
                        "suppressed_receiver": suppressed(receiver.controller),
                    }
                ),
                flush=True,
            )
            if all(not result.pending and not result.waiting for result in results):
                break
            if stalled >= 32:
                raise RuntimeError("Synthetic deletion exchange stalled; retained state is safe.")
        else:
            raise RuntimeError("Synthetic deletion exceeded its slice bound.")
        for container in (sender, receiver):
            assert suppressed(container.controller) == markers(container.controller) == total
        warm = [engine.run() for engine in engines]
        assert all(r.published == r.applied == 0 and not r.waiting for r in warm)
    # Reopen both actual databases, rather than trusting only in-memory receipts.
    for label in ("sender", "receiver"):
        with build_hub_container(HubSettings(data_dir=directory / label)) as reopened:
            assert suppressed(reopened.controller) == markers(reopened.controller) == total
    report = {
        "format": "personal-hub-synthetic-native-deletions-v1",
        "records": total,
        **totals,
        "seconds_after_baseline": round(time.perf_counter() - started, 2),
        "suppressed_sender": total,
        "suppressed_receiver": total,
        "persistent_suppression_markers_each": total,
        "reopen_verified": True,
        "warm_metadata_bytes": sum(r.transferred_bytes for r in warm),
        "scope": "generated native domain deletions; local folder, not cloud/phone/soak",
    }
    (directory / "deletion-report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--records", type=int, default=50_001)
    arguments = parser.parse_args()
    if not 50_001 <= arguments.records <= 100_000:
        parser.error("Choose 50,001–100,000 synthetic deletion identities.")
    run(arguments.directory.resolve(), arguments.records)
