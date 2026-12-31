"""Local route projections. Gaps, dates, sessions and poor fixes never imply travel."""

import math
from bisect import bisect_right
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


def _prefer_gps(points):
    """Omit competing network estimates only near precise GPS in this connected segment."""
    nearby = set()
    for ordered in (points, reversed(points)):
        gps = None
        for point in ordered:
            if point.provider == "gps" and point.accuracy_m <= 50:
                gps = point
            elif (
                point.provider == "network"
                and gps is not None
                and abs((point.recorded_at - gps.recorded_at).total_seconds()) < 120
            ):
                nearby.add(point.record_id)
    return [point for point in points if point.record_id not in nearby]


def _segments(records, zone, max_gap_seconds):
    segments, segment, previous = [], [], None
    for record in records:
        join = False
        if previous:
            seconds = (record.recorded_at - previous.recorded_at).total_seconds()
            join = (
                record.session_id == previous.session_id
                and record.recorded_at.astimezone(zone).date()
                == previous.recorded_at.astimezone(zone).date()
                and 0 < seconds <= max_gap_seconds
                and record.accuracy_m <= 50
                and previous.accuracy_m <= 50
                and abs(record.longitude - previous.longitude) <= 180
                and distance_m(previous, record)
                <= 350 * seconds + record.accuracy_m + previous.accuracy_m
            )
        if not join and segment:
            segments.append(segment)
            segment = []
        segment.append(record)
        previous = record
    if segment:
        segments.append(segment)
    return segments


def precise_gps(record):
    return record.provider == "gps" and record.accuracy_m <= 50 and not record.mocked


def latest_location(records, *, at=None):
    """Prefer fresh precise GPS; otherwise show the best recent approximate observation."""
    observed = [r for r in records if not r.mocked and (at is None or r.recorded_at <= at)]
    if not observed:
        return None
    last = observed[-1]
    recent = [
        r
        for r in observed
        if r.session_id == last.session_id
        and 0 <= (last.recorded_at - r.recorded_at).total_seconds() < 30
    ]
    anchor = at or last.recorded_at
    precise = [
        r for r in recent if precise_gps(r) and 0 <= (anchor - r.recorded_at).total_seconds() < 30
    ]
    if precise:
        return precise[-1]
    if precise_gps(last):
        return last
    approximate = [r for r in recent if not precise_gps(r)]
    return (
        min(approximate, key=lambda r: (r.accuracy_m, -r.recorded_at.timestamp(), str(r.record_id)))
        if approximate
        else last
    )


def review_route_features(records, timezone, *, smooth=True):
    """Precise GPS lines plus isolated approximate observations, never provider spokes."""
    features, distance = route_features(records, timezone, smooth=smooth, gps_only=True)
    zone, recent = ZoneInfo(timezone), None
    for record in records:
        if precise_gps(record):
            recent = record
            continue
        if record.mocked:
            continue
        if (
            record.provider != "gps"
            and recent is not None
            and recent.session_id == record.session_id
            and 0 <= (record.recorded_at - recent.recorded_at).total_seconds() < 30
        ):
            continue
        features["features"].append(
            {
                "type": "Feature",
                "properties": {
                    "day": str(record.recorded_at.astimezone(zone).date()),
                    "color": 0,
                    "approximate": True,
                    "provider": record.provider,
                    "accuracy_m": record.accuracy_m,
                    "presentation": "approximate_observation",
                },
                "geometry": {"type": "Point", "coordinates": [record.longitude, record.latitude]},
            }
        )
    return features, distance


def _route_segments(records, zone, *, prefer_gps, gps_only, max_gap_seconds):
    """Runs of fixes that one line may join."""
    if gps_only:
        # Ignore network centroids entirely, including ones isolated by an impossible
        # provider jump. Poor GPS remains a barrier; omitted fixes never bridge time gaps.
        groups, group = [], []
        for record in records:
            if precise_gps(record):
                group.append(record)
            elif record.provider == "gps" and group:
                groups.append(group)
                group = []
        if group:
            groups.append(group)
        segments = [s for group in groups for s in _segments(group, zone, max_gap_seconds)]
    else:
        segments = _segments(records, zone, max_gap_seconds)
    if prefer_gps:
        # Split first to preserve every existing pause/coarse-fix barrier. Split again
        # after selection so removing network estimates never bridges a longer GPS gap.
        segments = [
            selected
            for points in segments
            for selected in _segments(_prefer_gps(points), zone, max_gap_seconds)
        ]
    return segments


def route_features(
    records, timezone, *, smooth=False, prefer_gps=False, gps_only=False, max_gap_seconds=60
):
    """At most 20,000 points, split at minute gaps, coarse fixes, dates and pauses."""
    if len(records) > 20_000:
        raise ValueError("select a smaller location range")
    if max_gap_seconds not in {60, 180} or (smooth and max_gap_seconds != 60):
        raise ValueError("smoothing uses observed minute gaps; road candidates allow three minutes")
    segments = _route_segments(
        records,
        ZoneInfo(timezone),
        prefer_gps=smooth or prefer_gps,
        gps_only=gps_only,
        max_gap_seconds=max_gap_seconds,
    )
    zone = ZoneInfo(timezone)
    distance = 0.0
    for points in segments:
        for previous, record in zip(points, points[1:], strict=False):
            meters = distance_m(previous, record)
            if meters > max(previous.accuracy_m, record.accuracy_m):
                distance += meters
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


def route_tracks(records, timezone):
    """The joined precise fixes of a day as (times, display coordinates), oldest first."""

    segments = _route_segments(
        records, ZoneInfo(timezone), prefer_gps=True, gps_only=True, max_gap_seconds=60
    )
    return tuple(
        (tuple(p.recorded_at for p in points), _display_coordinates(points))
        for points in segments
        if len(points) > 1
    )


def track_between(tracks, since, moment):
    """The path from the last fix before ``since`` to a position at ``moment``.

    The end lies on the line that joins two recorded fixes. Outside such a line the
    result is empty, so nothing is shown moving through a gap.
    """

    joined = next((t for t in reversed(tracks) if t[0][0] <= moment <= t[0][-1]), None)
    if joined is None:
        return []
    times, coordinates = joined
    index = min(bisect_right(times, moment), len(times) - 1)
    first = min(max(0, bisect_right(times, since) - 1), index - 1)
    fraction = (moment - times[index - 1]) / (times[index] - times[index - 1])
    (left, bottom), (right, top) = coordinates[index - 1], coordinates[index]
    return [
        *coordinates[first:index],
        [left + (right - left) * fraction, bottom + (top - bottom) * fraction],
    ]
