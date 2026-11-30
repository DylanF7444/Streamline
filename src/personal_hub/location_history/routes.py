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


def route_features(records, timezone):
    """At most 20,000 points, split at 15-minute gaps, midnight, pause and jumps."""
    if len(records) > 20_000:
        raise ValueError("select a smaller location range")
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
                and 0 < seconds <= 900
                and record.accuracy_m <= 200
                and previous.accuracy_m <= 200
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
        coordinates = [[p.longitude, p.latitude] for p in points]
        features.append(
            {
                "type": "Feature",
                "properties": {"day": str(day), "color": day.weekday(), "segment": index},
                "geometry": {"type": "LineString", "coordinates": coordinates}
                if len(points) > 1
                else {"type": "Point", "coordinates": coordinates[0]},
            }
        )
    return {"type": "FeatureCollection", "features": features}, distance
