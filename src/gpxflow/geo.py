"""Small geodesy helpers (no shapely)."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

EARTH_RADIUS_M = 6_371_008.8

LatLon = tuple[float, float]


def haversine(a: LatLon, b: LatLon) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def path_length(points: Sequence[LatLon]) -> float:
    return sum(haversine(p, q) for p, q in itertools.pairwise(points))


def _to_xy(p: LatLon, lat0: float) -> tuple[float, float]:
    k = math.pi / 180 * EARTH_RADIUS_M
    return (p[1] * k * math.cos(math.radians(lat0)), p[0] * k)


def point_segment_distance(p: LatLon, a: LatLon, b: LatLon) -> float:
    """Distance in metres from p to segment ab (local equirectangular projection)."""
    lat0 = p[0]
    px, py = _to_xy(p, lat0)
    ax, ay = _to_xy(a, lat0)
    bx, by = _to_xy(b, lat0)
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    t = 0.0 if seg2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def point_line_distance(p: LatLon, line: Sequence[LatLon]) -> float:
    if len(line) == 1:
        return haversine(p, line[0])
    return min(point_segment_distance(p, a, b) for a, b in itertools.pairwise(line))


def directed_hausdorff(a: Sequence[LatLon], b: Sequence[LatLon]) -> float:
    """Max over points of a of the distance to polyline b."""
    return max((point_line_distance(p, b) for p in a), default=0.0)


def hausdorff(a: Sequence[LatLon], b: Sequence[LatLon]) -> float:
    return max(directed_hausdorff(a, b), directed_hausdorff(b, a))


def interpolate(a: LatLon, b: LatLon, t: float) -> LatLon:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def point_along(points: Sequence[LatLon], distance: float) -> LatLon:
    """Point at `distance` metres along the polyline (clamped to its ends)."""
    if distance <= 0:
        return points[0]
    run = 0.0
    for p, q in itertools.pairwise(points):
        seg = haversine(p, q)
        if run + seg >= distance and seg > 0:
            return interpolate(p, q, (distance - run) / seg)
        run += seg
    return points[-1]


def resample(points: Sequence[LatLon], spacing: float) -> list[LatLon]:
    """Points every `spacing` metres along the polyline, always keeping both ends."""
    if len(points) < 2:
        return list(points)
    out = [points[0]]
    need = spacing  # distance still to travel before the next sample
    for p, q in itertools.pairwise(points):
        seg = haversine(p, q)
        pos = 0.0
        while seg - pos >= need:
            pos += need
            out.append(interpolate(p, q, pos / seg))
            need = spacing
        need -= seg - pos
    if out[-1] != points[-1]:
        out.append(points[-1])
    return out


def bbox_around(center: LatLon, radius_m: float) -> tuple[float, float, float, float]:
    """(south, west, north, east) box of half-size radius_m around center."""
    dlat = radius_m / EARTH_RADIUS_M * 180 / math.pi
    dlon = dlat / max(math.cos(math.radians(center[0])), 1e-6)
    return (center[0] - dlat, center[1] - dlon, center[0] + dlat, center[1] + dlon)


def elevation_gain(elevations: Sequence[float | None], threshold: float = 5.0) -> float:
    """Cumulative ascent with hysteresis: climbs count once they exceed `threshold` metres."""
    vals = [e for e in elevations if e is not None]
    if not vals:
        return 0.0
    gain = 0.0
    ref = vals[0]
    for e in vals[1:]:
        if e - ref >= threshold:
            gain += e - ref
            ref = e
        elif e < ref:
            ref = e
    return gain
