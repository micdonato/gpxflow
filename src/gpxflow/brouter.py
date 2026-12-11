"""Render a graph route through BRouter for road-accurate geometry and elevation.

BRouter (https://brouter.de) is asked to route through waypoints laid along the chosen
graph route, so it follows the same trails while adding SRTM elevation. If BRouter is
unreachable, or its track strays from the graph route, the graph geometry is kept and
elevation is left unset: the caller must then treat the gain as unvalidated.
"""

from __future__ import annotations

import bisect
import itertools
import json
import math
from dataclasses import dataclass, field

from gpxflow import geo
from gpxflow.geo import LatLon
from gpxflow.graph import Route
from gpxflow.http import HttpClient, ServiceError

WAYPOINT_SPACING_M = 400.0
MAX_WAYPOINTS = 60
MAX_DEVIATION_M = 50.0
COMPARE_SPACING_M = 25.0


@dataclass
class Track:
    points: list[LatLon]
    elevations: list[float | None]
    length: float
    ascend: float | None  # BRouter's "filtered ascend"; None when not from BRouter
    source: str  # "brouter" or "graph"
    deviation: float | None = None  # Hausdorff distance to the graph route, metres
    warnings: list[str] = field(default_factory=list)

    @property
    def has_elevation(self) -> bool:
        return any(e is not None for e in self.elevations)


def waypoints(
    points: list[LatLon], spacing: float = WAYPOINT_SPACING_M, max_points: int = MAX_WAYPOINTS
) -> list[LatLon]:
    """Start, end, and one waypoint every `spacing` metres between (spacing grows to cap the count).

    Interior waypoints sit at the midpoint of the OSM segment they fall in, never on a node:
    a waypoint on a junction would let BRouter snap to a sibling way. Turnarounds (where the
    route doubles back, e.g. an out-and-back's summit) are kept exactly, or BRouter would turn
    at the last midpoint before them.
    """
    cum = [0.0, *itertools.accumulate(geo.haversine(p, q) for p, q in itertools.pairwise(points))]
    length = cum[-1]
    spacing = max(spacing, length / (max_points - 1))
    n = max(1, math.ceil(length / spacing))
    picks: dict[float, LatLon] = {}
    for i in range(1, len(points) - 1):
        if points[i - 1] == points[i + 1]:
            picks[cum[i]] = points[i]
    for i in range(1, n):
        seg = min(bisect.bisect_right(cum, length * i / n), len(points) - 1) - 1
        if cum[seg + 1] > cum[seg]:
            mid = geo.interpolate(points[seg], points[seg + 1], 0.5)
            picks.setdefault((cum[seg] + cum[seg + 1]) / 2, mid)
    return [points[0], *(picks[d] for d in sorted(picks)), points[-1]]


def request_params(points: list[LatLon], profile: str) -> dict[str, str]:
    lonlats = "|".join(f"{lon:.6f},{lat:.6f}" for lat, lon in waypoints(points))
    return {"lonlats": lonlats, "profile": profile, "alternativeidx": "0", "format": "geojson"}


def parse(raw: bytes) -> Track:
    try:
        feature = json.loads(raw)["features"][0]
        coords = feature["geometry"]["coordinates"]
        props = feature["properties"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ServiceError(f"BRouter: unexpected response ({exc}): {raw[:200]!r}") from exc
    points = [(c[1], c[0]) for c in coords]
    elevations = [float(c[2]) if len(c) > 2 else None for c in coords]
    raw_ascend = props.get("filtered ascend")
    ascend = float(raw_ascend) if raw_ascend not in (None, "") else None
    if ascend is not None and all(e is not None for e in elevations):
        # Apps that read the GPX sum its climb themselves: write a profile whose sum is
        # BRouter's filtered ascend, not the SRTM jitter (Dool loop: 868 m raw vs 570).
        elevations = list(
            geo.smooth_to_gain(points, [e for e in elevations if e is not None], ascend)
        )
    return Track(
        points=points,
        elevations=elevations,
        length=geo.path_length(points),
        ascend=ascend,
        source="brouter",
    )


def deviation(a: list[LatLon], b: list[LatLon], spacing: float = COMPARE_SPACING_M) -> float:
    """Hausdorff distance between two polylines, both resampled to `spacing` metres."""
    return geo.hausdorff(geo.resample(a, spacing), geo.resample(b, spacing))


def graph_track(route: Route, reason: str) -> Track:
    return Track(
        points=list(route.points),
        elevations=[None] * len(route.points),
        length=route.length,
        ascend=None,
        source="graph",
        warnings=[f"{reason}; using graph geometry without elevation (gain unvalidated)"],
    )


def render(client: HttpClient, route: Route, max_deviation: float = MAX_DEVIATION_M) -> Track:
    cfg = client.config
    params = request_params(route.points, cfg.brouter_profile)
    try:
        track = parse(client.get(cfg.brouter_url, params=params))
    except ServiceError as exc:
        return graph_track(route, f"BRouter failed ({exc})")
    track.deviation = deviation(track.points, route.points)
    if track.deviation > max_deviation:
        fallback = graph_track(
            route,
            f"BRouter track strays {track.deviation:.0f} m from the graph route "
            f"(limit {max_deviation:.0f} m)",
        )
        fallback.deviation = track.deviation
        return fallback
    return track
