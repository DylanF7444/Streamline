"""Offline S0 experiment using generated locations and disposable local folders.

Measures wire preparation/validation, not native repository apply, real cloud
propagation, total process RAM or Android scheduling. No user data is opened.
"""

from __future__ import annotations

import argparse
import json
import platform
import tempfile
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from personal_hub.location_history.contracts import LocationSample
from personal_hub.sync.contracts import SyncRecord, SyncSnapshot
from personal_hub.sync.history import identity
from personal_hub.sync.service import FileSyncEngine
from personal_hub.sync.v2.contracts import Operation, ReceiveCursor
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.publication import load, prepare_publications, publish
from personal_hub.sync.v2.transport import LocalObjectTransport

STAMP = datetime(2026, 1, 1, tzinfo=UTC)
STREAM = dict(
    profile_id="synthetic-benchmark",
    device_id="a" * 32,
    incarnation_id="b" * 32,
    collection="locations",
)


def sample(index):
    record = LocationSample(
        record_id=UUID(int=index),
        session_id=UUID(int=1),
        recorded_at=STAMP + timedelta(seconds=index * 5),
        latitude=0.0,
        longitude=0.0,
        accuracy_m=5.0,
        timezone="UTC",
    )
    payload = dict(
        origin="synthetic-phone",
        source_id="synthetic-phone",
        data=record.model_dump(mode="json"),
        restored_at=None,
    )
    return (
        identity("locations", ["synthetic-phone", str(record.record_id)]),
        record.recorded_at,
        payload,
    )


class MeteredLocalTransport(LocalObjectTransport):
    def __init__(self, root):
        super().__init__(root, allowed=lambda: True)
        self.read_bytes = self.write_bytes = self.read_count = self.write_count = 0

    def read(self, object_id, *, limit):
        data = super().read(object_id, limit=limit)
        self.read_bytes += len(data)
        self.read_count += 1
        return data

    def create(self, object_id, content):
        super().create(object_id, content)
        self.write_bytes += len(content)
        self.write_count += 1

    def counters(self):
        return dict(
            read_bytes=self.read_bytes,
            write_bytes=self.write_bytes,
            read_count=self.read_count,
            write_count=self.write_count,
        )


class MeteredSnapshots(FileSyncEngine):
    def __init__(self, endpoint, *, device_id):
        super().__init__(endpoint, device_id=device_id)
        self.read_bytes = self.write_bytes = self.read_count = self.write_count = 0

    def _read_shards(self, passphrase):
        values = super()._read_shards(passphrase)
        for snapshot in (*values[1], *((values[0],) if values[0] else ())):
            path = self.shard_path.parent / f"device-{snapshot.device_id}.sync"
            self.read_bytes += path.stat().st_size
            self.read_count += 1
        return values

    def _publish(self, snapshot, passphrase, *, allowed=lambda: True):
        super()._publish(snapshot, passphrase, allowed=allowed)
        self.write_bytes += self.shard_path.stat().st_size
        self.write_count += 1

    counters = MeteredLocalTransport.counters


def measure(action, meters):
    before = [meter.counters() for meter in meters]
    tracemalloc.start()
    start = time.perf_counter()
    try:
        action()
        seconds = time.perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    counts = {
        key: sum(
            meter.counters()[key] - previous[key]
            for meter, previous in zip(meters, before, strict=True)
        )
        for key in before[0]
    }
    return dict(seconds=round(seconds, 4), python_peak_allocated_bytes=peak, **counts)


def run_v1(root, count, passphrase):
    sender = MeteredSnapshots(root, device_id="a" * 32)
    receiver = MeteredSnapshots(root, device_id="c" * 32)
    state = {}

    def snapshot(device, records=()):
        return SyncSnapshot(
            profile_id=STREAM["profile_id"], device_id=device, generated_at=STAMP, records=records
        )

    def initial():
        records = []
        for index in range(1, count + 1):
            record_id, timestamp, payload = sample(index)
            records.append(
                SyncRecord(
                    collection="locations",
                    record_id=record_id,
                    updated_at=timestamp,
                    payload=payload,
                )
            )
        state["sender"] = snapshot("a" * 32, tuple(records))
        sender.synchronize(state["sender"], passphrase, now=STAMP)
        receiver.synchronize(
            snapshot("c" * 32),
            passphrase,
            apply=lambda value: state.update(receiver=value),
            now=STAMP,
        )

    results = {"initial": measure(initial, [sender, receiver])}
    results["no_change"] = measure(
        lambda: receiver.synchronize(state["receiver"], passphrase, now=STAMP), [receiver]
    )

    def change():
        record_id, timestamp, payload = sample(count + 1)
        latest = snapshot(
            "a" * 32,
            (
                *state["sender"].records,
                SyncRecord(
                    collection="locations",
                    record_id=record_id,
                    updated_at=timestamp,
                    payload=payload,
                ),
            ),
        )
        sender.synchronize(latest, passphrase, now=STAMP)
        receiver.synchronize(state["receiver"], passphrase, now=STAMP)

    results["one_new_record"] = measure(change, [sender, receiver])
    return results


def run_v2(root, count, passphrase):
    transport, codec = MeteredLocalTransport(root), ObjectCodec(passphrase)
    state = {"cursor": ReceiveCursor(**STREAM), "last": None, "largest_unit_bytes": 0}

    def exchange(start, number):
        def source():
            for index in range(start, start + number):
                record_id, timestamp, payload = sample(index)
                yield Operation(
                    **STREAM,
                    sequence=index,
                    kind="upsert",
                    record_id=record_id,
                    updated_at=timestamp,
                    payload=payload,
                )

        for unit in prepare_publications(source(), state["cursor"], codec):
            state["largest_unit_bytes"] = max(
                state["largest_unit_bytes"],
                len(unit.commit_bytes) + sum(len(data) for _, data in unit.objects),
            )
            publish(unit, transport, codec)
            loaded = load(unit.commit_id, transport, codec, state["cursor"])
            state.update(cursor=loaded.next_cursor, last=unit.commit_id)

    results = {"initial": measure(lambda: exchange(1, count), [transport])}
    results["no_change"] = measure(
        lambda: load(state["last"], transport, codec, state["cursor"]), [transport]
    )
    results["one_new_record"] = measure(lambda: exchange(count + 1, 1), [transport])
    results["largest_prepared_unit_bytes"] = state["largest_unit_bytes"]
    results["verified_sequence"] = state["cursor"].last_sequence
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, default=10_000)
    parser.add_argument("--encrypted", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.records <= 2_000_000:
        parser.error("records must be between 1 and 2000000")
    passphrase = "synthetic-benchmark-password" if args.encrypted else None
    report = dict(
        records=args.records,
        encrypted=args.encrypted,
        python=platform.python_version(),
        platform=platform.system(),
        scope="synthetic local wire preparation/validation; no native apply or cloud",
    )
    with tempfile.TemporaryDirectory(prefix="hub-sync-s0-") as directory:
        root = Path(directory)
        # A one-record update would cross the v1 count ceiling at 50000.
        report["v1"] = (
            run_v1(root / "v1", args.records, passphrase)
            if args.records < 50_000
            else {"skipped": "one-record update exceeds v1 record ceiling"}
        )
        report["v2"] = run_v2(root / "v2", args.records, passphrase)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
