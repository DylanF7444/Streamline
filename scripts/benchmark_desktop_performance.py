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

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import QApplication, QListWidgetItem, QStyleOptionViewItem
from sqlalchemy import event

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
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


def run(task_count: int, *, usage_intervals=0, online_map=False) -> dict[str, object]:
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
        container = build_hub_container(HubSettings(data_dir=Path(root)))
        seed_usage(container, usage_intervals)
        window = create_main_window(close_to_tray=False)
        coordinator = HubDesktopCoordinator(container, window, application)
        window.set_reduced_motion(True)
        for timer in window.findChildren(QTimer) + coordinator.findChildren(QTimer):
            timer.stop()
        try:
            window.show()
            application.processEvents()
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
            if usage_intervals:
                results["synthetic_usage_intervals"] = usage_intervals
                window.show_destination("Home")
                measure("daily_review_navigation", lambda: window.show_destination("Summary"))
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
    parser.add_argument("--online-map", action="store_true", help="Use offline fake map responses")
    parser.add_argument(
        "--output", type=Path, default=Path(".benchmark-data/desktop-performance.json")
    )
    args = parser.parse_args()
    if not 1 <= args.tasks <= 10_000:
        parser.error("--tasks must be between 1 and 10000")
    if not 0 <= args.usage_intervals <= 10_000:
        parser.error("--usage-intervals must be between 0 and 10000")
    results = run(args.tasks, usage_intervals=args.usage_intervals, online_map=args.online_map)
    report = json.dumps(results, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    main()
