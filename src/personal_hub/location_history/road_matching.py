"""Bounded local road matching. Road geometry is untrusted; tracks never leave the PC."""

from __future__ import annotations

import heapq
import math
import time
from collections import defaultdict
from dataclasses import dataclass

HIGHWAYS = frozenset(
    [
        "motorway",
        "motorway_link",
        "trunk",
        "trunk_link",
        "primary",
        "primary_link",
        "secondary",
        "secondary_link",
        "tertiary",
        "tertiary_link",
        "unclassified",
        "residential",
        "living_street",
        "service",
        "pedestrian",
        "footway",
        "path",
        "cycleway",
        "steps",
        "track",
        "road",
    ]
)
MAX_POINTS = 5_000
MAX_NODES = 30_000
MAX_EDGES = 40_000
MAX_ELEMENTS = 6_000


class RoadMatchError(ValueError):
    """Content-free failures suitable for the travel view."""


def road_bounds(records):
    """A padded, outward-rounded 0.01° area, never individual fixes or times."""
    if not records or len(records) > MAX_POINTS:
        raise RoadMatchError("Choose a range with 1–5,000 fixes for road matching.")
    records = [record for record in records if record.accuracy_m <= 50]
    if not records:
        raise RoadMatchError("No fixes accurate to 50 metres are available for road matching.")
    south = math.floor((min(p.latitude for p in records) - 0.002) * 100) / 100
    north = math.ceil((max(p.latitude for p in records) + 0.002) * 100) / 100
    west = math.floor((min(p.longitude for p in records) - 0.002) * 100) / 100
    east = math.ceil((max(p.longitude for p in records) + 0.002) * 100) / 100
    width = (east - west) * 111_320 * math.cos(math.radians((north + south) / 2))
    height = (north - south) * 111_320
    if (
        not (-85 <= south < north <= 85 and -180 <= west < east <= 180)
        or width > 20_000
        or height > 20_000
        or width * height > 100_000_000
    ):
        raise RoadMatchError("Road matching covers up to 100 km². Choose a smaller travel range.")
    return south, west, north, east


@dataclass(frozen=True)
class Candidate:
    edge: int
    fraction: float
    point: tuple[float, float]
    offset: float


class RoadGraph:
    """Connected OSM nodes, not geometric crossings, define traversable connections."""

    def __init__(self, payload, bounds):
        self.bounds = bounds
        south, west, north, east = bounds
        self.origin = ((west + east) / 2, (south + north) / 2)
        self.scale = 111_320 * math.cos(math.radians(self.origin[1]))
        self.nodes, self.edges = {}, []
        self.adjacency, self.cells = defaultdict(list), defaultdict(set)
        elements = payload.get("elements") if isinstance(payload, dict) else None
        if not isinstance(elements, list) or len(elements) > MAX_ELEMENTS or payload.get("remark"):
            raise RoadMatchError("Road data is incomplete or exceeds its limits.")
        virtual, geometry_points = -1, 0
        seen_edges = set()
        for way in elements:
            if not isinstance(way, dict) or way.get("type") != "way":
                raise RoadMatchError("Road data has an invalid shape.")
            tags, ids, geometry = way.get("tags", {}), way.get("nodes"), way.get("geometry")
            if not isinstance(tags, dict) or not isinstance(tags.get("highway"), str):
                raise RoadMatchError("Road tags are invalid.")
            if tags["highway"] not in HIGHWAYS:
                continue
            if (
                not isinstance(ids, list)
                or not isinstance(geometry, list)
                or len(ids) != len(geometry)
                or not 2 <= len(ids) <= MAX_NODES
            ):
                raise RoadMatchError("Road geometry is invalid or exceeds its limits.")
            geometry_points += len(ids)
            if geometry_points > 120_000:
                raise RoadMatchError("Road geometry exceeds its size limit.")
            points = []
            for identifier, location in zip(ids, geometry, strict=True):
                if (
                    type(identifier) is not int
                    or not 0 < identifier < 2**63
                    or not isinstance(location, dict)
                ):
                    raise RoadMatchError("Road geometry is invalid.")
                lon, lat = location.get("lon"), location.get("lat")
                if (
                    type(lon) not in {int, float}
                    or type(lat) not in {int, float}
                    or not (-180 <= lon <= 180 and -85 <= lat <= 85)
                    or not math.isfinite(lon)
                    or not math.isfinite(lat)
                ):
                    raise RoadMatchError("Road coordinates are invalid.")
                point = self.xy((lon, lat))
                points.append((identifier, point))
            for (first, a), (last, b) in zip(points, points[1:], strict=False):
                # Complete ways can extend far outside the requested area.
                if any(
                    not (west <= lon <= east and south <= lat <= north)
                    for lon, lat in (self.lonlat(a), self.lonlat(b))
                ):
                    continue
                length = math.dist(a, b)
                if length < 0.1 or first == last:
                    continue
                edge_key = tuple(sorted((first, last)))
                if edge_key in seen_edges:
                    continue
                seen_edges.add(edge_key)
                pieces = math.ceil(length / 100)
                prior, prior_point = first, a
                for step in range(1, pieces + 1):
                    node = last if step == pieces else virtual
                    if node == virtual:
                        virtual -= 1
                    point = tuple(a[i] + (b[i] - a[i]) * step / pieces for i in (0, 1))
                    self._add_edge(prior, prior_point, node, point)
                    prior, prior_point = node, point
        if not self.edges:
            raise RoadMatchError("No usable roads or paths were found in this area.")

    def xy(self, point):
        return ((point[0] - self.origin[0]) * self.scale, (point[1] - self.origin[1]) * 111_320)

    def lonlat(self, point):
        return (point[0] / self.scale + self.origin[0], point[1] / 111_320 + self.origin[1])

    def _add_edge(self, first, a, last, b):
        for identifier, point in ((first, a), (last, b)):
            if identifier in self.nodes and math.dist(self.nodes[identifier], point) > 0.5:
                raise RoadMatchError("Road junction coordinates conflict.")
            self.nodes[identifier] = point
        if len(self.nodes) > MAX_NODES or len(self.edges) >= MAX_EDGES:
            raise RoadMatchError("Road data exceeds its size limit. Choose a smaller range.")
        length = math.dist(a, b)
        index = len(self.edges)
        self.edges.append((first, last, length))
        self.adjacency[first].append((last, length))
        self.adjacency[last].append((first, length))
        for x in range(math.floor(min(a[0], b[0]) / 100), math.floor(max(a[0], b[0]) / 100) + 1):
            for y in range(
                math.floor(min(a[1], b[1]) / 100), math.floor(max(a[1], b[1]) / 100) + 1
            ):
                self.cells[x, y].add(index)

    def candidates(self, coordinate, radius, check=lambda: None):
        point = self.xy(coordinate)
        x, y = (math.floor(value / 100) for value in point)
        edges = set().union(
            *(self.cells.get((x + dx, y + dy), ()) for dx in (-1, 0, 1) for dy in (-1, 0, 1))
        )
        candidates = []
        for index in sorted(edges):
            check()
            first, last, length = self.edges[index]
            a, b = self.nodes[first], self.nodes[last]
            fraction = max(
                0, min(1, sum((point[i] - a[i]) * (b[i] - a[i]) for i in (0, 1)) / length**2)
            )
            snapped = tuple(a[i] + fraction * (b[i] - a[i]) for i in (0, 1))
            offset = math.dist(point, snapped)
            if offset <= radius:
                candidates.append(Candidate(index, fraction, snapped, offset))
        result = []
        for candidate in sorted(candidates, key=lambda c: (c.offset, c.edge)):
            if all(math.dist(candidate.point, other.point) > 1 for other in result):
                result.append(candidate)
            if len(result) == 4:
                break
        return result

    def paths(self, start, limit, check):
        distances, parents, heap = {start: 0.0}, {}, [(0.0, start)]
        while heap:
            check()
            distance, node = heapq.heappop(heap)
            if distance != distances[node] or distance > limit:
                continue
            for neighbor, length in self.adjacency[node]:
                total = distance + length
                if total <= limit and total < distances.get(neighbor, math.inf):
                    distances[neighbor], parents[neighbor] = total, node
                    heapq.heappush(heap, (total, neighbor))
        return distances, parents

    def connection(self, before, after, limit, trees):
        first, last, length = self.edges[before.edge]
        target_first, target_last, target_length = self.edges[after.edge]
        choices = []
        if before.edge == after.edge:
            choices.append(
                (abs(before.fraction - after.fraction) * length, (before.point, after.point))
            )
        for source, departure in (
            (first, before.fraction * length),
            (last, (1 - before.fraction) * length),
        ):
            distances, parents = trees[source]
            for target, arrival in (
                (target_first, after.fraction * target_length),
                (target_last, (1 - after.fraction) * target_length),
            ):
                total = departure + distances.get(target, math.inf) + arrival
                if total <= limit:
                    nodes = [target]
                    while nodes[-1] != source:
                        nodes.append(parents[nodes[-1]])
                    path = (before.point, *(self.nodes[n] for n in reversed(nodes)), after.point)
                    choices.append((total, path))
        return min(choices, key=lambda p: p[0]) if choices else None


def match_features(features, graph, *, cancelled=lambda: False):
    """Sequence likelihood combines GPS offsets and connected-road travel distance."""
    count = sum(
        len(f["geometry"]["coordinates"]) if f["geometry"]["type"] == "LineString" else 1
        for f in features["features"]
    )
    if count > MAX_POINTS:
        raise RoadMatchError("Choose a range with at most 5,000 fixes for road matching.")
    deadline, work = time.monotonic() + 20, 0

    def check():
        nonlocal work
        work += 1
        if work > 1_000_000 or time.monotonic() > deadline:
            raise RoadMatchError("Road matching reached its work limit. Choose a smaller range.")
        if cancelled():
            raise RoadMatchError("Road matching stopped.")

    output, matched, rendered = [], 0, 0
    for feature in features["features"]:
        check()
        if feature["geometry"]["type"] != "LineString":
            output.append(feature)
            continue
        coordinates = feature["geometry"]["coordinates"]
        accuracies = feature["properties"].get(
            "sample_accuracy_m", [feature["properties"].get("accuracy_m", 15)] * len(coordinates)
        )
        sigmas = [max(5, min(20, value)) for value in accuracies]
        groups = [
            (i, graph.candidates(p, max(15, min(40, sigmas[i] * 2)), check))
            for i, p in enumerate(coordinates)
        ]
        start, states = 0, []

        def finish(end, start, states, coordinates=coordinates, feature=feature):
            nonlocal matched, rendered
            if end <= start:
                return
            points = coordinates[start:end]
            presentation = feature["properties"].get("presentation", "recorded")
            if len(points) >= 3 and states:
                ranked = sorted(states, key=lambda state: state[0])
                best = ranked[0]
                ambiguous = any(
                    (other[0] - best[0]) / len(points) < 0.15
                    and math.dist(other[1].point, best[1].point) > 12
                    for other in ranked[1:]
                )
                if not ambiguous and best[0] / len(points) <= 4:
                    paths, state = [], best
                    while state[2] is not None:
                        paths.append(state[3])
                        state = state[2]
                    if sum(map(len, paths)) > 100_000:
                        raise RoadMatchError("Matched route exceeds its display limit.")
                    points = [graph.lonlat(p) for path in reversed(paths) for p in path]
                    points = [p for i, p in enumerate(points) if not i or p != points[i - 1]]
                    if len(points) >= 2:
                        presentation = "road_matched"
                        matched += end - start
            boundaries = [start]
            if presentation != "road_matched":
                gaps = feature["properties"].get("sample_gap_s", [])
                boundaries.extend(i + 1 for i in range(start, end - 1) if gaps and gaps[i] > 60)
            boundaries.append(end)
            for first, last in zip(boundaries, boundaries[1:], strict=False):
                shown = points if presentation == "road_matched" else coordinates[first:last]
                rendered += len(shown)
                if rendered > 100_000:
                    raise RoadMatchError("Matched route exceeds its display limit.")
                properties = {**feature["properties"], "presentation": presentation}
                if "sample_accuracy_m" in properties:
                    properties["sample_accuracy_m"] = properties["sample_accuracy_m"][first:last]
                if "sample_gap_s" in properties:
                    properties["sample_gap_s"] = properties["sample_gap_s"][first : last - 1]
                output.append(
                    {
                        "type": "Feature",
                        "properties": properties,
                        "geometry": {"type": "LineString", "coordinates": shown}
                        if len(shown) > 1
                        else {"type": "Point", "coordinates": shown[0]},
                    }
                )

        for index, candidates in groups:
            check()
            if not candidates:
                finish(index, start, states)
                start, states = index, []
                finish(index + 1, start, states)
                start = index + 1
                continue
            if not states:
                states = [(c.offset**2 / sigmas[index] ** 2, c, None, ()) for c in candidates]
                start = index
                continue
            observed = math.dist(graph.xy(coordinates[index - 1]), graph.xy(coordinates[index]))
            limit = max(60, observed * 2.5 + 30)
            nodes = {node for state in states for node in graph.edges[state[1].edge][:2]}
            trees = {node: graph.paths(node, limit, check) for node in nodes}
            next_states = []
            for candidate in candidates:
                choices = []
                for previous in states:
                    connection = graph.connection(previous[1], candidate, limit, trees)
                    if connection:
                        distance, path = connection
                        cost = (
                            previous[0]
                            + candidate.offset**2 / sigmas[index] ** 2
                            + ((distance - observed) / max(15, observed * 0.4)) ** 2
                        )
                        choices.append((cost, candidate, previous, path))
                if choices:
                    next_states.append(min(choices, key=lambda state: state[0]))
            if not next_states:
                finish(index, start, states)
                start = index
                states = [(c.offset**2 / sigmas[index] ** 2, c, None, ()) for c in candidates]
            else:
                states = next_states
        finish(len(coordinates), start, states)
    check()
    if (
        sum(
            len(f["geometry"]["coordinates"]) if f["geometry"]["type"] == "LineString" else 1
            for f in output
        )
        > 100_000
    ):
        raise RoadMatchError("Matched route exceeds its display limit. Choose a smaller range.")
    return {"type": "FeatureCollection", "features": output}, matched
