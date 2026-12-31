"""Export one local travel day without starting Hub, migrating, or writing its database."""

import argparse
import json
import sqlite3
from collections import defaultdict
from datetime import UTC, date
from pathlib import Path

from personal_hub.location_history.contracts import LocationSample
from personal_hub.location_history.replay_gif import export_day_gif
from personal_hub.location_history.routes import period_bounds
from personal_hub.logging.replay import DayReplay, ReplayRoute


def read_day(database, day, timezone, sources=()):
    lower, upper = period_bounds(day, False, timezone)
    lower, upper = lower.astimezone(UTC), upper.astimezone(UTC)
    connection = sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        labels = {
            source: json.loads(payload).get("name", source)
            for source, payload in connection.execute(
                "SELECT source_id, payload FROM hub_metric_sources WHERE deleted=0"
            )
        }
        records = defaultdict(list)
        for source, payload in connection.execute(
            "SELECT source_id, payload FROM hub_location_samples "
            "WHERE suppressed=0 AND payload IS NOT NULL AND recorded_at>=? AND recorded_at<? "
            "ORDER BY recorded_at, record_id",
            (lower.replace(tzinfo=None).isoformat(" "), upper.replace(tzinfo=None).isoformat(" ")),
        ):
            if sources and source not in sources:
                continue
            records[source].append(LocationSample.model_validate_json(payload))
            if sum(map(len, records.values())) > 20_000:
                raise ValueError("More than 20,000 observations; select one source")
    finally:
        connection.close()
    routes = tuple(
        ReplayRoute(source, labels.get(source, source), tuple(points), len(points))
        for source, points in sorted(records.items())
    )
    return DayReplay(day, timezone, lower, upper, (), 0, (), (), (), routes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--timezone", required=True)
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--frames", type=int, default=160)
    args = parser.parse_args()
    projection = read_day(args.database, args.date, args.timezone, args.source)
    path = export_day_gif(projection, args.output, frame_count=args.frames)
    print(f"GPS day replay exported: {path.resolve()}")


if __name__ == "__main__":
    main()
