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


def moving_average(
    points: Sequence[LatLon], values: Sequence[float], window_m: float
) -> list[float]:
    """Mean of the values within `window_m / 2` metres along the path of each point."""
    cum = [0.0]
    for a, b in itertools.pairwise(points):
        cum.append(cum[-1] + haversine(a, b))
    out: list[float] = []
    lo = hi = 0
    total = values[0]
    for i in range(len(values)):
        while hi + 1 < len(values) and cum[hi + 1] - cum[i] <= window_m / 2:
            hi += 1
            total += values[hi]
        while cum[i] - cum[lo] > window_m / 2:
            total -= values[lo]
            lo += 1
        out.append(total / (hi - lo + 1))
    return out


def smooth_to_gain(
    points: Sequence[LatLon],
    elevations: Sequence[float],
    target_gain: float,
    max_window_m: float = 1000.0,
) -> list[float]:
    """Smooth elevations along the path until their plain climb sum is no more than `target_gain`.

    SRTM jitters 10-20 m from point to point; an app that sums the climb in a GPX counts
    every wobble. The narrowest moving average that brings the sum down to the target
    (BRouter's filtered ascend) keeps the profile's shape and its high and low points.
    """
    vals = list(elevations)
    if len(vals) < 3 or elevation_gain(vals, 0.0) <= target_gain:
        return vals
    lo, hi = 0.0, max_window_m
    best = moving_average(points, vals, hi)
    for _ in range(12):
        mid = (lo + hi) / 2
        cand = moving_average(points, vals, mid)
        if elevation_gain(cand, 0.0) <= target_gain:
            hi, best = mid, cand
        else:
            lo = mid
    return best
