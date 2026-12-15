"""Local route projections. Gaps, dates, sessions and poor fixes never imply travel."""

import math
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


def period_bounds(day, weekly, timezone):
    zone = ZoneInfo(timezone)
    start = day - timedelta(days=day.weekday()) if weekly else day
    end = start + timedelta(days=7 if weekly else 1)
    return datetime.combine(start, time(), zone), datetime.combine(end, time(), zone)


def distance_m(first, second):
    lat1, lat2 = math.radians(first.latitude), math.radians(second.latitude)
    dlat = lat2 - lat1
    dlon = math.radians(second.longitude - first.longitude)
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(min(1, max(0, value))))


def _display_coordinates(points):
    """Bounded, accuracy-weighted denoising; never edits observations or sharp turns."""
    coordinates = [[p.longitude, p.latitude] for p in points]
    for index in range(1, len(points) - 1):
        before, current, after = points[index - 1 : index + 2]
        elapsed = (after.recorded_at - before.recorded_at).total_seconds()
        fraction = (current.recorded_at - before.recorded_at).total_seconds() / elapsed
        target = [
            before.longitude + (after.longitude - before.longitude) * fraction,
            before.latitude + (after.latitude - before.latitude) * fraction,
        ]
        estimate = current.model_copy(update={"longitude": target[0], "latitude": target[1]})
        deviation = distance_m(current, estimate)
        direct = distance_m(before, after)
        left, right = distance_m(before, current), distance_m(current, after)
        speed = min(
            left / (current.recorded_at - before.recorded_at).total_seconds(),
            right / (after.recorded_at - current.recorded_at).total_seconds(),
        )
        # An isolated fast excursion followed by an immediate return is likely a spike.
        if (
            deviation > max(30, current.accuracy_m * 3)
            and left + right > max(80, direct * 4)
            and speed > max(6, direct / elapsed * 4 + 2)
        ):
            coordinates[index] = target
        elif deviation <= min(12, max(3, current.accuracy_m)) and (
            left + right <= max(8, direct * 1.15) or max(left, right) <= min(12, current.accuracy_m)
        ):
            # Leave genuine corners alone; uncertainty-sized stationary wobble can shrink.
            weight = min(
                0.65,
                current.accuracy_m**2
                / max(1, current.accuracy_m**2 + (before.accuracy_m**2 + after.accuracy_m**2) / 2),
            )
            coordinates[index] = [
                current.longitude + (target[0] - current.longitude) * weight,
                current.latitude + (target[1] - current.latitude) * weight,
            ]
    return coordinates


def route_features(records, timezone, *, smooth=False, max_gap_seconds=60):
    """At most 20,000 points, split at minute gaps, coarse fixes, dates and pauses."""
    if len(records) > 20_000:
        raise ValueError("select a smaller location range")
    if max_gap_seconds not in {60, 180} or (smooth and max_gap_seconds != 60):
        raise ValueError("smoothing uses observed minute gaps; road candidates allow three minutes")
    zone = ZoneInfo(timezone)
    segments, segment, previous = [], [], None
    distance = 0.0
    for record in records:
        join = False
        if previous:
            seconds = (record.recorded_at - previous.recorded_at).total_seconds()
            meters = distance_m(previous, record)
            join = (
                record.session_id == previous.session_id
                and record.recorded_at.astimezone(zone).date()
                == previous.recorded_at.astimezone(zone).date()
                and 0 < seconds <= max_gap_seconds
                and record.accuracy_m <= 50
                and previous.accuracy_m <= 50
                and abs(record.longitude - previous.longitude) <= 180
                and meters <= 350 * seconds + record.accuracy_m + previous.accuracy_m
            )
            if join and meters > max(previous.accuracy_m, record.accuracy_m):
                distance += meters
        if not join and segment:
            segments.append(segment)
            segment = []
        segment.append(record)
        previous = record
    if segment:
        segments.append(segment)
    features = []
    for index, points in enumerate(segments):
        day = points[0].recorded_at.astimezone(zone).date()
        coordinates = (
            _display_coordinates(points) if smooth else [[p.longitude, p.latitude] for p in points]
        )
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "day": str(day),
                    "color": day.weekday(),
                    "segment": index,
                    "presentation": "gps_smoothed" if smooth else "recorded",
                    "accuracy_m": max(p.accuracy_m for p in points),
                    "sample_accuracy_m": [p.accuracy_m for p in points],
                    "sample_gap_s": [
                        (b.recorded_at - a.recorded_at).total_seconds()
                        for a, b in zip(points, points[1:], strict=False)
                    ],
                },
                "geometry": {"type": "LineString", "coordinates": coordinates}
                if len(points) > 1
                else {"type": "Point", "coordinates": coordinates[0]},
            }
        )
    return {"type": "FeatureCollection", "features": features}, distance
