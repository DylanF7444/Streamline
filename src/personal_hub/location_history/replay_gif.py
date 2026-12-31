"""Bounded offline day timeline, statistics and GPS replay export."""

import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from personal_hub.location_history.routes import precise_gps


class ExportCancelled(Exception):
    """The view closed, changed, or became private before publication."""


def frame_cursors(projection, count):
    """Include short observed sessions and bucket completions when the frame budget allows."""
    moments = {projection.lower, projection.upper}
    for record in projection.timed_items:
        if record.kind == "steps":
            moments.add(record.end or record.start)
        elif record.end is not None:
            moments.add(record.start + (record.end - record.start) / 2)
        else:
            moments.add(record.start)
    moments = sorted(t for t in moments if projection.lower <= t <= projection.upper)
    if len(moments) > count:
        return tuple(moments[round(i * (len(moments) - 1) / (count - 1))] for i in range(count))
    while len(moments) < count:
        index = max(range(len(moments) - 1), key=lambda i: moments[i + 1] - moments[i])
        midpoint = moments[index] + (moments[index + 1] - moments[index]) / 2
        moments.insert(index + 1, midpoint)
    return tuple(moments)


def _toward_background(color, share=0.62):
    parts = zip(bytes.fromhex(color[1:]), bytes.fromhex("111827"), strict=True)
    return tuple(round(front + (back - front) * share) for front, back in parts)


def draw_day_stats(draw, projection, cursor, font):
    """Render the same selected sources as the native replay, with explicit display bounds."""
    kinds = {
        "app_usage": "Apps",
        "site_usage": "Websites",
        "phone_usage": "Phone apps",
        "steps": "Steps",
        "playback": "Media",
        "activity": "Activity",
        "calendar": "Scheduled",
    }
    colors = {
        "app_usage": "#72c9b5",
        "phone_usage": "#72c9b5",
        "site_usage": "#83b6ed",
        "steps": "#e9ba78",
        "playback": "#d9a2e8",
        "activity": "#a8cb79",
        "calendar": "#98a6ed",
    }

    def line(x, y, text, width=560, color="#e2e8f0"):
        text = " ".join(str(text).split())
        if draw.textlength(text, font=font) > width:
            while text and draw.textlength(text + "…", font=font) > width:
                text = text[:-1]
            text += "…"
        draw.text((x, y), text, fill=color, font=font)

    def seconds(value):
        value = round(value)
        return f"{value // 3600}h {value % 3600 // 60}m {value % 60}s"

    draw.text((28, 100), "Through cursor · sources stay separate", fill="#a7d9f8", font=font)
    stats = [(d, v) for d, v in projection.stats_through(cursor) if d.aggregation != "daily_only"]
    for index, (definition, value) in enumerate(stats[:7]):
        amount = (
            "Timing unavailable"
            if value is None
            else seconds(value)
            if definition.unit == "seconds"
            else f"{value:g} {definition.unit}"
        )
        line(
            28,
            128 + index * 25,
            f"{definition.label}: {amount} · {projection.device_label(definition.device_id)}",
        )
    if len(stats) > 7:
        line(28, 306, f"+{len(stats) - 7} source counters beyond display limit", color="#94a3b8")
    draw.text((650, 100), "At this time · observed devices and media", fill="#a7d9f8", font=font)
    active = tuple(
        dict.fromkeys(
            f"{projection.device_label(r.device_id)} · {kinds.get(r.kind, r.kind)}: {r.label}"
            for r in projection.active_at(cursor)
        )
    )
    for index, text in enumerate(active[:7] or ("No app, website or media observation at cursor",)):
        line(650, 128 + index * 25, text, 600)
    if len(active) > 7:
        line(650, 306, f"+{len(active) - 7} simultaneous observations beyond display limit", 600)
    line(650, 328, "Playing state does not prove interaction or audibility.", 600, "#94a3b8")

    zone = ZoneInfo(projection.timezone)
    left, width, top = 220, 1020, 390
    length = (projection.upper - projection.lower).total_seconds()
    for fraction in (0, 0.25, 0.5, 0.75, 1):
        x = left + fraction * width
        when = projection.lower + (projection.upper - projection.lower) * fraction
        line(x - 22, 363, "24:00" if fraction == 1 else when.astimezone(zone).strftime("%H:%M"), 65)
        draw.line((x, top, x, 624), fill="#29384e")
    now = left + (cursor - projection.lower).total_seconds() / length * width
    ahead = {kind: _toward_background(color) for kind, color in colors.items()}
    lanes = {}
    for record in projection.timed_items:
        if record.kind in kinds:
            lanes.setdefault((record.device_id, record.kind), []).append(record)
    for index, ((device, kind), records) in enumerate(
        sorted(lanes.items(), key=lambda row: (row[0][0] or "", row[0][1]))[:8]
    ):
        y = top + index * 28
        line(28, y, f"{projection.device_label(device)} · {kinds[kind]}", 185)
        for record in records:
            start = record.end if kind == "steps" else record.start
            x = left + (start - projection.lower).total_seconds() / length * width
            end = (
                left
                + ((record.end or record.start) - projection.lower).total_seconds() / length * width
            )
            # Hours still ahead of the cursor step back, as in the app.
            for low, high, color in (
                (x, min(end, now), colors[kind]),
                (max(x, now), end, ahead[kind]),
            ):
                if high > low or (low == x and high == end):
                    draw.rounded_rectangle(
                        (low, y + 3, max(low + 2, high), y + 21), radius=2, fill=color
                    )
    x = now
    draw.line((x, top - 4, x, 624), fill="#f8fafc", width=2)
    label = f"{cursor.astimezone(zone):%H:%M}" if cursor < projection.upper else "24:00"
    draw.rounded_rectangle((x - 28, 362, x + 28, 385), radius=5, fill="#f8fafc")
    draw.text((x, 373), label, fill="#111827", font=font, anchor="mm")
    line(
        28,
        627,
        "Day timeline · gaps are unobserved"
        + (f" · {len(lanes) - 8} additional lanes beyond display limit" if len(lanes) > 8 else ""),
        1200,
        "#94a3b8",
    )
    draw.text((650, 664), "App / website time through cursor", fill="#a7d9f8", font=font)
    usage = projection.usage_through(cursor)
    for index, ((kind, device, name), value) in enumerate(usage[:6]):
        line(
            650,
            692 + index * 25,
            f"{kinds[kind]} · {name}: {seconds(value)} · {projection.device_label(device)}",
            600,
        )
    if len(usage) > 6:
        line(650, 844, f"+{len(usage) - 6} items beyond display limit", 600, "#94a3b8")
    values = projection.day_values
    for index, value in enumerate(values[:2]):
        amount = (
            seconds(value.value) if value.unit == "seconds" else f"{value.value:g} {value.unit}"
        )
        line(
            28,
            890 + index * 24,
            f"Daily only · {value.label}: {amount} · {projection.device_label(value.device_id)} · reporting {value.reporting_date} ({value.timezone})",
            1200,
            "#94a3b8",
        )
    line(
        28,
        940,
        "App and website time overlap; step buckets count at their end. "
        + (
            f"+{len(values) - 2} daily values beyond display limit."
            if len(values) > 2
            else "Daily-only totals have no inferred timing."
        ),
        1200,
        "#94a3b8",
    )


def export_day_gif(projection, destination, *, frame_count=160, allowed=lambda: True):
    """Export recorded coverage of one day; gaps never gain interpolated positions.

    No basemap or geocoding is requested. Each frame is palette-compressed before
    retention, bounding image memory. A failed/cancelled export preserves its target.
    """
    from PIL import Image, ImageDraw, ImageFont

    if not 2 <= frame_count <= 180:
        raise ValueError("GIF export requires 2–180 frames")
    if projection.upper <= projection.lower:
        raise ValueError("GIF samples must belong to the selected local day")
    if not allowed():
        raise ExportCancelled()
    projection = projection.export_snapshot()
    rich = bool(projection.timed_items or projection.providers or projection.day_values)
    if any(route.total > len(route.records) for route in projection.routes):
        raise ValueError("Day is truncated; choose a smaller source/day before exporting")
    records = [r for route in projection.routes for r in route.records if not r.mocked]
    if (not records and not rich) or len(records) > 20_000:
        raise ValueError("Choose a day with recorded activity and at most 20,000 location samples")
    if any(not projection.lower <= r.recorded_at < projection.upper for r in records):
        raise ValueError("GIF samples must belong to the selected local day")
    start, end = (
        (projection.lower, projection.upper)
        if rich
        else (min(r.recorded_at for r in records), max(r.recorded_at for r in records))
    )
    zone = ZoneInfo(projection.timezone)
    left, right = (
        min((r.longitude for r in records), default=0),
        max((r.longitude for r in records), default=0),
    )
    bottom, top = (
        min((r.latitude for r in records), default=0),
        max((r.latitude for r in records), default=0),
    )
    coslat = max(0.05, math.cos(math.radians((bottom + top) / 2)))
    scale = min(
        (510 if rich else 680) / max((right - left) * coslat, 0.002),
        (155 if rich else 285) / max(top - bottom, 0.002),
    )
    center_x, center_y = (left + right) / 2, (top + bottom) / 2

    def xy(point):
        lon, lat = point
        return (
            (310 if rich else 400) + (lon - center_x) * coslat * scale,
            (765 if rich else 275) - (lat - center_y) * scale,
        )

    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/segoeui.ttf"
    try:
        font = ImageFont.truetype(str(font_path), 17)
        title_font = ImageFont.truetype(str(font_path), 26)
    except OSError:
        font, title_font = ImageFont.load_default(size=17), ImageFont.load_default(size=26)
    frames = []
    cursors = (
        frame_cursors(projection, frame_count)
        if rich
        else tuple(start + (end - start) * (i / (frame_count - 1)) for i in range(frame_count))
    )
    for cursor in cursors:
        if not allowed():
            raise ExportCancelled()
        features, latest = projection.routes_through(cursor)
        image = Image.new("RGB", (1280, 980) if rich else (800, 520), "#111827")
        draw = ImageDraw.Draw(image)
        draw.text(
            (28, 17),
            f"{'Day' if rich else 'Travel'} replay  |  {projection.day}",
            fill="#f1f5f9",
            font=title_font,
        )
        draw.text(
            (28, 55),
            f"{cursor.astimezone(zone):%H:%M:%S %Z %z}  {projection.timezone}",
            fill="#a7d9f8",
            font=font,
        )
        draw.text(
            (28, 664 if rich else 83),
            "GPS lines · Approximate fixes are gray points · North ↑",
            fill="#a5b4c8",
            font=font,
        )
        if rich:
            draw_day_stats(draw, projection, cursor, font)
        else:
            for x in range(40, 780, 80):
                draw.line((x, 120, x, 430), fill="#202e43")
            for y in range(120, 440, 62):
                draw.line((30, y, 770, y), fill="#202e43")
        for feature in features["features"]:
            geometry = feature["geometry"]
            points = (
                [geometry["coordinates"]]
                if geometry["type"] == "Point"
                else geometry["coordinates"]
            )
            mapped = [xy(p) for p in points]
            approximate = feature["properties"].get("approximate", False)
            if len(mapped) > 1:
                draw.line(mapped, fill="#34d4b0", width=3)
            for x, y in mapped:
                draw.ellipse(
                    (x - 2, y - 2, x + 2, y + 2), fill="#94a3b8" if approximate else "#34d4b0"
                )
        if latest:
            _, point, _ = latest
            age = (cursor - point.recorded_at).total_seconds()
            x, y = xy((point.longitude, point.latitude))
            color = "#fbbf24" if age <= 60 and precise_gps(point) else "#94a3b8"
            draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill=color, outline="#f8fafc", width=2)
            quality = "GPS fix" if precise_gps(point) else f"Approximate {point.provider} fix"
            status = (
                f"{quality} {point.recorded_at.astimezone(zone):%H:%M:%S} · ±{point.accuracy_m:.0f} m"
                if age <= 60
                else f"Location gap · no fix for {int(age // 60)}m {int(age % 60)}s · marker is last observation"
            )
        else:
            status = "No location observation reached"
        draw.text((28, 858 if rich else 449), status, fill="#e2e8f0", font=font)
        if not rich:
            draw.text(
                (28, 480),
                "Gaps and session breaks stay open. Missing travel is not reconstructed.",
                fill="#94a3b8",
                font=font,
            )
        frames.append(image.quantize(colors=128))
    destination = Path(destination)
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, suffix=".gif", delete=False) as stream:
            temporary = Path(stream.name)
        frames[0].save(
            temporary,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=[500] + [120] * (frame_count - 2) + [1800],
            loop=0,
            disposal=2,
            optimize=False,
        )
        if not allowed():
            raise ExportCancelled()
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination
