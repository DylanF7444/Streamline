"""Batched first locations keep native validation, receipts and deletion semantics."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationSample
from personal_hub.metrics.contracts import MetricSource
from personal_hub.storage.database import (
    HubLocationSampleRow,
    HubSyncV2ChangeRow,
    HubSyncV2OperationRow,
)
from personal_hub.sync.history import identity
from personal_hub.sync.v2.contracts import Operation, ReceiveCursor, RecordVersion, StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.journal import SyncJournal
from personal_hub.sync.v2.native import NativeApply
from personal_hub.sync.v2.publication import LoadedPublication


def test_remote_opaque_deletion_waits_for_native_baseline_mapping_before_receipt(
    tmp_path, monkeypatch
):
    root = tmp_path / "shared"
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "writer")) as writer,
        build_hub_container(HubSettings(data_dir=tmp_path / "receiver")) as receiver,
    ):
        engines = []
        for container, incarnation in ((writer, "a"), (receiver, "b")):
            hub = container.controller
            hub.history_sync.configure("travel", True)
            hub.metrics_repository.enroll(
                MetricSource(source_id="synthetic-phone", name="Synthetic", metric_ids=("steps",))
            )
            stream = StreamIdentity(
                profile_id="synthetic-early-delete",
                device_id=hub.sync_service.device_id(),
                incarnation_id=incarnation * 32,
                collection="locations",
            )
            engines.append(
                IncrementalSyncEngine(
                    hub,
                    root,
                    stream,
                    ObjectCodec(None),
                    collections=frozenset({"locations"}),
                    allowed=lambda: True,
                )
            )
        source, target = engines
        stamp = datetime(2026, 12, 30, tzinfo=UTC)
        sample = LocationSample(
            record_id=UUID(int=1),
            session_id=UUID(int=1),
            recorded_at=stamp,
            latitude=0.0,
            longitude=0.0,
            accuracy_m=5.0,
            timezone="UTC",
        )
        with receiver.database.session() as session:
            session.add(
                HubLocationSampleRow(
                    source_id="synthetic-phone",
                    record_id=str(sample.record_id),
                    recorded_at=stamp.replace(tzinfo=None),
                    payload=sample.model_dump_json(),
                    suppressed=False,
                )
            )
        with writer.database.session() as session:
            source.journal.append_in_session(
                session,
                source.identity,
                record_id=identity("locations", ["synthetic-phone", str(sample.record_id)]),
                kind="delete",
                updated_at=stamp,
            )
        source.run()
        with monkeypatch.context() as patch:
            patch.setattr("personal_hub.sync.v2.engine.backfill_one", lambda *args, **kwargs: 0)
            waiting = target.run()
            assert waiting.applied == 0 and waiting.pending
            assert target.journal.cursor(source.identity).last_sequence == 0
        applied = target.run()
        assert applied.applied == 1 and not applied.waiting
        assert target.journal.cursor(source.identity).last_sequence == 1
        with receiver.database.session() as session:
            assert session.get(
                HubLocationSampleRow, ("synthetic-phone", str(sample.record_id))
            ).suppressed


def test_first_native_location_page_rolls_back_invalid_input_and_retains_deletion_on_replay(
    tmp_path,
):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.history_sync.configure("travel", True)
        hub.metrics_repository.enroll(
            MetricSource(source_id="synthetic-phone", name="Synthetic", metric_ids=("steps",))
        )
        stream = StreamIdentity(
            profile_id="synthetic-bulk",
            device_id="a" * 32,
            incarnation_id="b" * 32,
            collection="locations",
        )
        stamp = datetime(2026, 12, 30, tzinfo=UTC)
        operations = []
        for n in range(1, 1001):
            sample = LocationSample(
                record_id=UUID(int=n),
                session_id=UUID(int=1),
                recorded_at=stamp + timedelta(seconds=n),
                latitude=0.0,
                longitude=0.0,
                accuracy_m=5.0,
                timezone="UTC",
            )
            operations.append(
                Operation(
                    **stream.model_dump(),
                    sequence=n,
                    kind="upsert",
                    record_id=identity("locations", ["synthetic-phone", str(sample.record_id)]),
                    updated_at=stamp,
                    payload={
                        "origin": "synthetic-phone",
                        "source_id": "synthetic-phone",
                        "data": sample.model_dump(mode="json"),
                        "restored_at": None,
                    },
                )
            )
        journal, native = SyncJournal(hub.database), NativeApply(hub)

        def apply(ops, commit, target=stream):
            loaded = LoadedPublication(
                tuple(ops),
                ReceiveCursor(
                    **target.model_dump(), last_sequence=ops[-1].sequence, commit_id=commit
                ),
            )
            with (
                hub.metrics_repository.lock,
                hub.database.atomic_session(suppress_sync_capture=True) as session,
            ):
                return journal.apply_in_session(session, loaded, native.apply)

        assert apply(operations, "c" * 32) == 1000
        with hub.database.session() as session:
            assert session.scalar(select(func.count()).select_from(HubLocationSampleRow)) == 1000
            assert session.scalar(select(HubSyncV2ChangeRow.id).limit(1)) is None
        bad_payload = dict(operations[-1].payload)
        bad_payload["data"] = dict(
            bad_payload["data"], record_id=str(UUID(int=1001)), latitude=91.0
        )
        invalid = Operation(
            **stream.model_dump(),
            sequence=1001,
            kind="upsert",
            record_id=identity("locations", ["synthetic-phone", str(UUID(int=1001))]),
            updated_at=stamp,
            payload=bad_payload,
        )
        with pytest.raises(ValueError):
            apply([invalid], "d" * 32)
        assert journal.cursor(stream).last_sequence == 1000
        with hub.database.session() as session:
            assert session.scalar(select(func.count()).select_from(HubSyncV2OperationRow)) == 1000
        deletion = Operation(
            **stream.model_dump(),
            sequence=1001,
            kind="delete",
            record_id=operations[0].record_id,
            updated_at=stamp + timedelta(days=1),
            parents=(
                RecordVersion(
                    device_id=stream.device_id, incarnation_id=stream.incarnation_id, sequence=1
                ),
            ),
        )
        assert apply([deletion], "e" * 32) == 1
        returning = stream.model_copy(update={"device_id": "f" * 32})
        stale = operations[0].model_copy(update={"device_id": returning.device_id})
        assert apply([stale], "a" * 32, returning) == 1
        with hub.database.session() as session:
            assert session.get(
                HubLocationSampleRow, ("synthetic-phone", str(UUID(int=1)))
            ).suppressed
