"""Render a graph route through BRouter for road-accurate geometry and elevation.

BRouter (https://brouter.de) is asked to route through waypoints laid along the chosen
graph route, so it follows the same trails while adding SRTM elevation. If BRouter is
unreachable, or its track strays from the graph route, the graph geometry is kept and
elevation is left unset: the caller must then treat the gain as unvalidated.
"""

from __future__ import annotations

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
    """Start, end, and points every `spacing` metres between (spacing grows to cap the count)."""
    length = geo.path_length(points)
    spacing = max(spacing, length / (max_points - 1))
    n = max(1, math.ceil(length / spacing))
    return [geo.point_along(points, length * i / n) for i in range(n + 1)]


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
    ascend = props.get("filtered ascend")
    return Track(
        points=points,
        elevations=elevations,
        length=geo.path_length(points),
        ascend=float(ascend) if ascend not in (None, "") else None,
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
