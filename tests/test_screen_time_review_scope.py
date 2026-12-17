"""Native local-device review excludes shared/suppressed usage before limiting."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from personal_hub.bootstrap import build_hub_container
from personal_hub.browser_time.contracts import BrowserTimeSession
from personal_hub.config import HubSettings
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.storage.database import HubHistorySyncRow


@pytest.mark.parametrize("website", [False, True])
def test_local_summary_and_bounded_records_honor_origin_and_legacy(tmp_path, website):
    container = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    try:
        hub = container.controller
        repo = hub.browser_time_repository if website else hub.screen_time_repository
        device = hub.sync_service.device_id()
        stamp = datetime(2026, 11, 1, 12, tzinfo=UTC)
        for index in range(4):
            args = {
                "start": stamp + timedelta(minutes=index * 10),
                "end": stamp + timedelta(minutes=index * 10 + 5),
            }
            repo.save(
                BrowserTimeSession(browser="brave", domain=f"site{index}.org", **args)
                if website
                else ScreenTimeSession(app=f"app{index}.exe", **args)
            )
        collection = "site_usage" if website else "app_usage"
        with hub.database.session() as session:
            rows = session.scalars(
                select(HubHistorySyncRow)
                .where(HubHistorySyncRow.collection == collection)
                .order_by(HubHistorySyncRow.key_json)
            ).all()
            # Use identity-independent mutation, then compare against native records.
            rows[0].origin = "other-pc"
            rows[1].deleted = True
            session.delete(rows[2])  # Legacy local interval without metadata.
        summary = repo.summary(stamp.date(), stamp.date(), "UTC", local_device_id=device)
        assert sum(summary.values()) == 600
        records = repo.records(stamp.date(), stamp.date(), "UTC", limit=1, local_device_id=device)
        assert len(records) == 1
        assert (records[0].domain if website else records[0].app) in summary
        # Existing unscoped consumers keep their original aggregate behavior.
        assert sum(repo.summary(stamp.date(), stamp.date(), "UTC").values()) == 1200
    finally:
        container.close()
