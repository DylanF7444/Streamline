"""Offline native SQLite bootstrap, publication and native-apply scale acceptance.

Uses only generated coordinates and separate disposable Hub data roots. Unlike
the S0 wire benchmark, this exercises actual capture/backfill/journal/native
repositories. The supplied directory is retained for interruption/resume.
"""

from __future__ import annotations

import argparse
import json
import platform
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import func, select

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.metrics.contracts import MetricSource
from personal_hub.storage.database import HubLocationSampleRow
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec


def count(hub):
    with hub.database.session() as session:
        return session.scalar(select(func.count()).select_from(HubLocationSampleRow))


def seed(hub, total):
    current = count(hub)
    if current:
        if current != total:
            raise ValueError("An existing synthetic seed has a different size.")
        return
    hub.metrics_repository.enroll(
        MetricSource(
            source_id="synthetic-scale-phone",
            name="Synthetic scale fixture",
            metric_ids=("steps",),
            reporting_timezone="UTC",
        )
    )
    # Fixed valid images, generated within SQL in bounded native transactions.
    # No all-history Python list, user data, credentials or network is involved.
    for offset in range(0, total, 5000):
        with hub.database.session() as session:
            session.connection().exec_driver_sql(
                "WITH RECURSIVE n(i) AS (VALUES(?) UNION ALL SELECT i+1 FROM n WHERE i<?) "
                "INSERT INTO hub_location_samples(source_id,record_id,recorded_at,payload,suppressed) "
                "SELECT 'synthetic-scale-phone',printf('00000000-0000-0000-0000-%012x',i),"
                "strftime('%Y-%m-%d %H:%M:%f','2026-12-01',printf('+%d seconds',i)),"
                "json_object('record_id',printf('00000000-0000-0000-0000-%012x',i),"
                "'session_id','00000000-0000-0000-0000-000000000001',"
                "'recorded_at',strftime('%Y-%m-%dT%H:%M:%fZ','2026-12-01',printf('+%d seconds',i)),"
                "'latitude',0.0,'longitude',0.0,'accuracy_m',5.0,'timezone','UTC','provider','gps','mocked',json('false')),0 FROM n",
                (offset + 1, min(total, offset + 5000)),
            )
        if offset % 100_000 == 0:
            print(json.dumps({"phase": "seed", "records": min(total, offset + 5000)}), flush=True)


def run(directory, total, encrypted, *, parallel=False):
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / "synthetic-native-scale.json"
    specification = {
        "format": "personal-hub-synthetic-native-scale-v1",
        "records": total,
        "encrypted": encrypted,
    }
    if marker.exists():
        if json.loads(marker.read_text()) != specification:
            raise ValueError("Use a new directory for a different synthetic benchmark.")
    elif any(directory.iterdir()):
        raise ValueError("Choose an empty directory; this benchmark never opens existing Hub data.")
    else:
        marker.write_text(json.dumps(specification))
    started = time.perf_counter()
    with (
        build_hub_container(HubSettings(data_dir=directory / "sender")) as sender,
        build_hub_container(HubSettings(data_dir=directory / "receiver")) as receiver,
    ):
        seed(sender.controller, total)
        resumed_records = count(receiver.controller)
        codec = ObjectCodec("synthetic native scale password" if encrypted else None)
        engines = []
        collections = frozenset({"metric_definitions", "metric_sources", "locations"})
        for container, incarnation in ((sender, "a"), (receiver, "b")):
            hub = container.controller
            hub.history_sync.configure("travel", True)
            identity = StreamIdentity(
                profile_id="synthetic-native-scale",
                device_id=hub.sync_service.device_id(),
                incarnation_id=incarnation * 32,
                collection="locations",
            )
            engines.append(
                IncrementalSyncEngine(
                    hub,
                    directory / "shared",
                    identity,
                    codec,
                    collections=collections,
                    allowed=lambda: True,
                )
            )
        totals = {"published": 0, "applied": 0, "transferred_bytes": 0, "slices": 0}
        pool = ThreadPoolExecutor(max_workers=2) if parallel else None
        stalled = 0
        while True:
            pending = False
            results = (
                list(pool.map(lambda engine: engine.run(), engines))
                if pool
                else [engine.run() for engine in engines]
            )
            waiting = [message for result in results for message in result.waiting]
            if waiting and not any(result.published or result.applied for result in results):
                stalled += 1
                if stalled >= 32:
                    raise RuntimeError(
                        "Synthetic native acceptance is blocked: " + "; ".join(waiting)
                    )
            else:
                stalled = 0
            pending |= bool(waiting)
            for result in results:
                pending |= result.pending
                for key in ("published", "applied", "transferred_bytes"):
                    totals[key] += getattr(result, key)
            totals["slices"] += 1
            print(
                json.dumps(
                    {
                        "phase": "exchange",
                        **totals,
                        "receiver_records": count(receiver.controller),
                        "seconds": round(time.perf_counter() - started, 2),
                    }
                ),
                flush=True,
            )
            if not pending:
                break
        if pool:
            pool.shutdown(wait=True)
        assert count(sender.controller) == count(receiver.controller) == total
        warm = [engine.run() for engine in engines]
        assert all(
            result.applied == result.published == 0 and not result.waiting for result in warm
        )
        report = {
            **specification,
            **totals,
            "native_sender_records": total,
            "native_receiver_records": total,
            "seconds": round(time.perf_counter() - started, 2),
            "python": platform.python_version(),
            "parallel_workers": 2 if parallel else 1,
            "resumed_native_receiver_records": resumed_records,
            "elapsed_scope": "this invocation, including interruption resume when resumed_native_receiver_records is nonzero",
            "warm_metadata_bytes": sum(result.transferred_bytes for result in warm),
            "scope": "actual native SQLite bootstrap/journal/shared-folder/native apply; synthetic local transport, not cloud or phone",
        }
        (directory / "report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--records", type=int, default=2_000_000)
    parser.add_argument("--encrypted", action="store_true")
    parser.add_argument("--parallel", action="store_true")
    arguments = parser.parse_args()
    if not 1 <= arguments.records <= 2_000_000:
        parser.error("Choose 1–2,000,000 synthetic records.")
    run(
        arguments.directory.resolve(),
        arguments.records,
        arguments.encrypted,
        parallel=arguments.parallel,
    )
