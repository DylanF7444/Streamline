"""Work bounds for repeated shared-history exchanges, without wall-time assertions."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import event

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.storage.database import HubHistorySyncRow, HubScreenTimeRow
from personal_hub.sync.history import identity

STAMP = datetime(2026, 12, 15, 12, tzinfo=UTC)


def test_unchanged_shared_history_uses_batches_and_still_validates_origins(tmp_path):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        hub.history_sync.configure("usage", True)
        device = hub.sync_service.device_id()
        records = [
            ScreenTimeSession(
                session_id=uuid4(),
                app="editor.exe",
                start=STAMP + timedelta(seconds=index * 6),
                end=STAMP + timedelta(seconds=index * 6 + 5),
            )
            for index in range(1201)
        ]
        with hub.database.session() as session:
            for record in records:
                identifier = str(record.session_id)
                session.add(
                    HubScreenTimeRow(
                        session_id=identifier,
                        app=record.app,
                        start=record.start.replace(tzinfo=None),
                        end=record.end.replace(tzinfo=None),
                        payload_json=record.model_dump_json(),
                    )
                )
                session.add(
                    HubHistorySyncRow(
                        collection="app_usage",
                        record_id=identity("app_usage", [identifier]),
                        origin=device,
                        key_json='["' + identifier + '"]',
                        digest="",
                        updated_at=STAMP.replace(tzinfo=None),
                    )
                )
        snapshot = hub._build_sync_snapshot(now=STAMP)
        queries = []

        def count(_connection, _cursor, statement, *_):
            queries.append(statement)

        event.listen(hub.database.engine, "before_cursor_execute", count)
        try:
            hub._apply_sync_rebased(snapshot, original=snapshot, allowed=lambda: True)
        finally:
            event.remove(hub.database.engine, "before_cursor_execute", count)
        assert len(queries) < 100
        assert not any(query.startswith(("UPDATE", "INSERT", "DELETE")) for query in queries)
        assert hub.screen_time_repository.summary(STAMP.date(), STAMP.date(), "UTC") == {
            "editor.exe": 1201 * 5
        }

        # Bulk validation must still check an identity beyond the first batch.
        original = next(
            record
            for record in snapshot.records
            if record.record_id == identity("app_usage", [str(records[-1].session_id)])
        )
        malicious = original.model_copy(update={"payload": {**original.payload, "origin": "other"}})
        changed = snapshot.model_copy(
            update={
                "records": tuple(malicious if row == original else row for row in snapshot.records)
            }
        )
        with pytest.raises(ValueError, match="original device"):
            hub._apply_sync_snapshot(changed, current=snapshot)


def test_unchanged_tasks_skip_writes_but_remote_edits_apply(tmp_path, monkeypatch):
    with build_hub_container(HubSettings(data_dir=tmp_path / "hub")) as container:
        hub = container.controller
        task = hub.create_task(title="Original", time_mode="goal", target_minutes=5)
        snapshot = hub._build_sync_snapshot(now=datetime.now(UTC))
        original_add = hub.task_repository.add

        def no_rewrite(*_args, **_kwargs):
            raise AssertionError("Unchanged tasks must not be saved again")

        monkeypatch.setattr(hub.task_repository, "add", no_rewrite)
        hub._apply_sync_snapshot(snapshot, current=snapshot)
        monkeypatch.setattr(hub.task_repository, "add", original_add)
        remote = next(row for row in snapshot.records if row.record_id == str(task.task_id))
        updated_at = task.updated_at + timedelta(seconds=1)
        edited = remote.model_copy(
            update={
                "updated_at": updated_at,
                "payload": {
                    **remote.payload,
                    "title": "Edited remotely",
                    "updated_at": updated_at.isoformat(),
                },
            }
        )
        changed = snapshot.model_copy(
            update={"records": tuple(edited if row == remote else row for row in snapshot.records)}
        )
        hub._apply_sync_snapshot(changed, current=snapshot)
        assert hub.get_task(task.task_id).title == "Edited remotely"
