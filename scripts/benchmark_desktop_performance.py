"""Measure local desktop work with synthetic data, without contacting providers."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QDate, QSignalBlocker, QTimer
from PySide6.QtWidgets import QApplication, QListWidgetItem, QStyleOptionViewItem
from sqlalchemy import event

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.location_history.contracts import LocationBatch, LocationSample
from personal_hub.metrics.combined import SCREEN_TIME, CombinedMetric, CombinedMetrics
from personal_hub.metrics.contracts import MetricSource
from personal_hub.screen_time.collector import Observation, WindowsObserver
from personal_hub.screen_time.contracts import ScreenTimeSession
from personal_hub.storage.database import HubHistorySyncRow, HubScreenTimeRow
from personal_hub.sync.history import identity
from personal_hub.ui.desktop.application import HubDesktopCoordinator
from personal_hub.ui.desktop.main_window import TaskView, create_main_window
from personal_hub.ui.desktop.readable import ReadableList, present_item


def seed_usage(container, count):
    """Populate synthetic native rows and the same ownership shape as real saves."""
    origin = container.controller.sync_service.device_id()
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with container.database.session() as session:
        for index in range(count):
            record = ScreenTimeSession(
                app="editor.exe",
                start=start + timedelta(seconds=index * 6),
                end=start + timedelta(seconds=index * 6 + 5),
            )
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
                    record_id=identity("app_usage", (identifier,)),
                    origin=origin,
                    digest="0" * 64,
                    key_json=json.dumps([identifier]),
                    updated_at=start.replace(tzinfo=None),
                )
            )


def seed_travel(container, count):
    hub = container.controller
    source = "benchmark-phone"
    hub.metrics_repository.enroll(
        MetricSource(source_id=source, name="Synthetic phone", metric_ids=("steps",))
    )
    hub.location_repository.configure(source, enabled=True)
    now = datetime.now(UTC)
    start = (now - timedelta(days=now.weekday() + 7)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    session = uuid4()
    records = tuple(
        LocationSample(
            record_id=uuid4(),
            session_id=session,
            recorded_at=start + timedelta(seconds=index),
            latitude=41 + (index % 20) * 0.0001,
            longitude=-87 + (index % 15) * 0.0001,
            accuracy_m=10,
            timezone="UTC",
        )
        for index in range(count)
    )
    for offset in range(0, count, 1000):
        hub.location_repository.ingest(
            LocationBatch(source_id=source, records=records[offset : offset + 1000])
        )
    return start.date()


def run(
    task_count: int, *, usage_intervals=0, online_map=False, travel_fixes=0, shared_sync=False
) -> dict[str, object]:
    application = QApplication.instance() or QApplication([])
    results: dict[str, object] = {"synthetic_tasks": task_count, "platform": "offscreen"}

    def measure(name, action):
        start = perf_counter()
        action()
        results[f"{name}_ms"] = round((perf_counter() - start) * 1000, 2)

    with (
        TemporaryDirectory(prefix="hub-ui-benchmark-") as root,
        patch.object(WindowsObserver, "sample", return_value=Observation(None)),
        patch("personal_hub.places.network.MapResourceClient.get", side_effect=OSError("Offline")),
    ):
        start = perf_counter()
        container = build_hub_container(HubSettings(data_dir=Path(root)))
        results["container_startup_ms"] = round((perf_counter() - start) * 1000, 2)
        seed_usage(container, usage_intervals)
        if travel_fixes:
            travel_day = seed_travel(container, travel_fixes)
            if usage_intervals:
                CombinedMetrics(container.controller).save(
                    CombinedMetric(name="Synthetic usage", metric_id=SCREEN_TIME, daily_card=True)
                )
        start = perf_counter()
        window = create_main_window(close_to_tray=False)
        results["window_construction_ms"] = round((perf_counter() - start) * 1000, 2)
        start = perf_counter()
        coordinator = HubDesktopCoordinator(container, window, application)
        results["coordinator_startup_ms"] = round((perf_counter() - start) * 1000, 2)
        window.set_reduced_motion(True)
        for timer in window.findChildren(QTimer) + coordinator.findChildren(QTimer):
            timer.stop()
        try:
            measure("first_show", lambda: (window.show(), application.processEvents()))
            query_count = 0

            def count_query(*_):
                nonlocal query_count
                query_count += 1

            event.listen(container.database.engine, "before_cursor_execute", count_query)

            def ticks():
                for _ in range(3):
                    window.screen_time_page.tick()
                    window.metrics_page.tick()

            measure("three_hidden_history_ticks", ticks)
            results["hidden_tick_queries"] = query_count
            query_count = 0
            measure(
                "logging_navigation",
                lambda: [
                    window.show_destination(name) for name in ("Summary", "Activity", "Reflection")
                ],
            )
            results["logging_navigation_queries"] = query_count
            if shared_sync:
                hub = container.controller
                hub.history_sync.configure("usage", True)
                with hub.metrics_repository.lock, hub.database.operation_lock:
                    start = perf_counter()
                    snapshot = hub._build_sync_snapshot(now=datetime.now(UTC))
                    results["sync_snapshot_ms"] = round((perf_counter() - start) * 1000, 2)
                query_count = 0
                measure(
                    "unchanged_sync_rebase",
                    lambda: hub._apply_sync_rebased(
                        snapshot, original=snapshot, allowed=lambda: True
                    ),
                )
                results["unchanged_sync_rebase_queries"] = query_count
            if usage_intervals:
                results["synthetic_usage_intervals"] = usage_intervals
                window.show_destination("Home")
                measure("daily_review_navigation", lambda: window.show_destination("Summary"))
                measure(
                    "weekly_review_navigation", lambda: window.show_destination("Weekly review")
                )
                measure(
                    "screen_time_navigation",
                    lambda: (window.show_destination("Screen time"), application.processEvents()),
                )
                measure(
                    "screen_time_refresh",
                    lambda: (window.screen_time_page.refresh(), application.processEvents()),
                )
            if travel_fixes:
                results["synthetic_travel_fixes"] = travel_fixes
                travel = window.metrics_page.travel
                travel.day.setDate(QDate(travel_day))
                travel.period.setCurrentIndex(1)
                measure(
                    "metrics_navigation_with_history",
                    lambda: (window.show_destination("Metrics"), application.processEvents()),
                )
                measure(
                    "travel_navigation",
                    lambda: (
                        window.metrics_page.tabs.setCurrentWidget(travel),
                        application.processEvents(),
                    ),
                )
                measure("travel_refresh", lambda: (travel.refresh(), application.processEvents()))
                results["rendered_travel_details"] = travel.details.rowCount()
                window.show_destination("Home")
            if online_map:
                # Exercise real Chromium construction, while all map resource
                # fetches are replaced with failures before DNS or transport.
                from PySide6.QtTest import QTest

                container.controller.set_network_paused(False)
                with QSignalBlocker(window):
                    window.set_network_refresh_paused(False)
                measure("places_first_navigation", lambda: window.show_destination("Places"))

                def initialize_map():
                    deadline = perf_counter() + 3
                    while window.places_page.browser is None and perf_counter() < deadline:
                        QTest.qWait(10)

                measure("places_map_initialization", initialize_map)
                results["places_map_created"] = window.places_page.browser is not None
                if not results["places_map_created"]:
                    raise RuntimeError("The benchmark did not initialize its offline map renderer")
                window.show_destination("Home")
                measure("places_repeat_navigation", lambda: window.show_destination("Places"))
                window.show_destination("Home")
                container.controller.set_network_paused(True)
                with QSignalBlocker(window):
                    window.set_network_refresh_paused(True)
            tasks = tuple(
                TaskView(task_id=str(index), title=f"Synthetic task {index:05d}")
                for index in range(task_count)
            )
            measure("task_initial", lambda: window.render_tasks(tasks))
            measure(
                "task_navigation",
                lambda: [window.show_destination(name) for name in ("Tasks", "Home", "Tasks")],
            )
            measure(
                "task_unchanged_refresh", lambda: window.render_tasks(tasks, preserve_undo=True)
            )
            results["rendered_task_rows"] = window.tasks_list.count()
            view = ReadableList()
            view.resize(600, 400)
            for index in range(200):
                item = QListWidgetItem(str(index))
                present_item(item, f"Synthetic title {index}", "Wrapping context " * 4)
                view.addItem(item)
            option = QStyleOptionViewItem()
            option.font = view.font()

            def layout():
                for _ in range(5):
                    for index in range(200):
                        view.itemDelegate().sizeHint(option, view.model().index(index, 0))

            measure("readable_five_layout_passes", layout)
            for index in range(200, 1000):
                item = QListWidgetItem(str(index))
                present_item(item, f"Synthetic title {index}", "Wrapping context " * 4)
                view.addItem(item)
            view.show()
            application.processEvents()

            def scroll():
                bar = view.verticalScrollBar()
                for _ in range(3):
                    for fraction in range(40):
                        bar.setValue(bar.maximum() * fraction // 39)
                        application.processEvents()

            measure("readable_120_scrolls_1000_rows", scroll)
            view.close()
        finally:
            coordinator.shutdown()
            window.close()
            container.close()
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=int, default=300)
    parser.add_argument("--usage-intervals", type=int, default=0)
    parser.add_argument("--travel-fixes", type=int, default=0)
    parser.add_argument("--online-map", action="store_true", help="Use offline fake map responses")
    parser.add_argument(
        "--shared-sync", action="store_true", help="Measure local shared-history locks"
    )
    parser.add_argument(
        "--output", type=Path, default=Path(".benchmark-data/desktop-performance.json")
    )
    args = parser.parse_args()
    if not 1 <= args.tasks <= 10_000:
        parser.error("--tasks must be between 1 and 10000")
    if not 0 <= args.usage_intervals <= 10_000:
        parser.error("--usage-intervals must be between 0 and 10000")
    if not 0 <= args.travel_fixes <= 20_000:
        parser.error("--travel-fixes must be between 0 and 20000")
    results = run(
        args.tasks,
        usage_intervals=args.usage_intervals,
        online_map=args.online_map,
        travel_fixes=args.travel_fixes,
        shared_sync=args.shared_sync,
    )
    report = json.dumps(results, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    main()
