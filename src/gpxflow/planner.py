"""`build` orchestration: OSM fetch → graph → candidates → BRouter → validation → GPX."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any

import networkx as nx

from gpxflow import brouter, gpx, graph, overpass
from gpxflow.brouter import Track
from gpxflow.geo import LatLon, haversine, interpolate, point_line_distance
from gpxflow.graph import Route
from gpxflow.http import HttpClient
from gpxflow.match import closest_names, parse_trail_name
from gpxflow.overpass import OsmData
from gpxflow.resolve import rank_pois
from gpxflow.validate import LENGTH_TOLERANCE, Validation, validate

ROUTE_TYPES = ("loop", "out-and-back", "point-to-point")
NETWORK_RADIUS_FACTOR = 0.6  # of target length: a loop or O&B never strays further than L/2
MIN_NETWORK_RADIUS_M = 1500.0
ANCHOR_NAME_MATCH = 85.0
SUMMITS = ("peak", "volcano")  # what Find a peak may turn at: not a lake or trailhead
PEAK_ELE_TOLERANCE_M = 50.0
SAME_ANCHOR_M = 100.0
TOP_CANDIDATES = 3


class PlanError(RuntimeError):
    """No route could be planned from the inputs."""


@dataclass
class Request:
    name: str
    start: LatLon
    route_type: str
    target_length: float
    target_gain: float | None = None
    # The length is a stand-in (an out and back to a place to pass, no length given): rank
    # by it, but don't report the route as missing it.
    length_guessed: bool = False
    start_name: str | None = None
    end: LatLon | None = None
    vias: list[LatLon] = field(default_factory=list)
    anchors: list[LatLon] = field(default_factory=list)
    anchor_names: list[str] = field(default_factory=list)
    # A summit to pass last (the turnaround, on an out and back): matched against peaks only.
    peak_name: str | None = None
    segment_names: list[str] = field(default_factory=list)
    exclude_names: list[str] = field(default_factory=list)  # trails never routed on
    require_segments: bool = False
    fit_length: bool = False
    max_ele: float | None = None
    use_brouter: bool = True
    reverse: bool = False  # walk it the other way from the planned one
    top: int = TOP_CANDIDATES

    def __post_init__(self) -> None:
        if self.route_type not in ROUTE_TYPES:
            raise PlanError(f"route type must be one of {', '.join(ROUTE_TYPES)}")
        if (self.route_type == "point-to-point") != (self.end is not None):
            raise PlanError("--end is required for point-to-point, and only for it")
        if self.target_length <= 0:
            raise PlanError("target length must be positive")
        if self.require_segments and not self.segment_names:
            raise PlanError("--require-segments needs at least one --segment-name")
        both = {n.casefold() for n in self.segment_names} & {
            n.casefold() for n in self.exclude_names
        }
        if both:
            raise PlanError(f"{', '.join(sorted(both))}: in both --segment-name and --exclude")
        if self.fit_length and not self.require_segments:
            raise PlanError("--fit-length needs --require-segments")
        if self.fit_length and self.route_type == "out-and-back":
            raise PlanError("--fit-length works on a loop or point-to-point, not out-and-back")

    @property
    def names(self) -> list[str]:
        return [*parse_trail_name(self.name).all_names, *self.segment_names]


@dataclass
class Anchor:
    name: str
    point: LatLon
    kind: str = "anchor"
    ele: float | None = None
    node: int | None = None
    implied: bool = False  # guessed from --max-ele, not asked for: dropped quietly if off-trail


@dataclass
class Plan:
    request: Request
    data: OsmData
    graph: nx.Graph
    candidates: list[Route]
    route: Route
    track: Track
    anchors: list[Anchor]
    validation: Validation
    warnings: list[str] = field(default_factory=list)
    coverage: list[graph.SegmentUse] = field(default_factory=list)

    @property
    def direction(self) -> str | None:
        """'clockwise' / 'counter-clockwise' for loops, else None."""
        if self.request.route_type != "loop":
            return None
        return "clockwise" if signed_area(self.track.points) < 0 else "counter-clockwise"

    @property
    def direction_note(self) -> str:
        if self.request.require_segments:
            note = "follows the required segment order"
        else:
            note = "arbitrary: AllTrails doesn't say"
        return f"{note}, then reversed" if self.request.reverse else note

    @property
    def strayed(self) -> bool:
        return not self.validation.ok or any(not (c.used or c.touched) for c in self.coverage)


def stray_warning(req: Request, result: Validation, coverage: list[graph.SegmentUse]) -> str | None:
    """Say how the route differs from AllTrails and what to try, or None if it doesn't."""
    unused = [c for c in coverage if not (c.used or c.touched)]
    length = next((m.relative for m in result.missed if m.name == "length"), None)
    if result.ok and not unused:
        return None
    parts = [f"{m.name} {m.relative:+.0%}" for m in result.missed if m.relative is not None]
    if coverage:
        missing = ", ".join(c.name + ("" if c.found else " (not in OSM)") for c in unused)
        used = len(coverage) - len(unused)
        parts.append(
            f"uses {used} of {len(coverage)} named trails"
            + (f", missing {missing}" if missing else "")
        )
    if req.require_segments and unused:
        fix = "segments were already required, so check the missing names against OSM"
    elif req.require_segments and [m.name for m in result.missed] == ["gain"]:
        fix = "it follows every required trail, so a gain-only miss is likely elevation data"
    elif req.require_segments and length is not None:
        fix = (
            "gpxflow walks only the named trails, joined the shortest way, and leaves the last"
            + (
                " where the length best matches (--fit-length). "
                if req.fit_length
                else " at the point nearest the finish. "
            )
            + (
                "Longer: AllTrails likely uses a trail it doesn't name; a detour here that"
                " AllTrails' map doesn't show can be skipped on the ground"
                if length > 0
                else "Shorter: the route may skip a stretch AllTrails includes"
            )
            + ". Add any trail AllTrails' map shows as --segment-name"
            + (
                ""
                if req.fit_length or req.route_type == "out-and-back"
                else ", or try --fit-length to leave the last trail where the length matches"
            )
        )
    elif req.require_segments:
        fix = "every required trail is on it, so AllTrails' route may use trails not given"
    elif req.segment_names:
        fix = "to follow the named trails in the order given, rerun with --require-segments"
    else:
        fix = "to force it, rerun with its trails as --segment-name (in order) --require-segments"
    return (
        f"route strays from AllTrails ({'; '.join(parts)}). Check it against AllTrails' map: {fix}"
    )


def network_area(req: Request) -> tuple[LatLon, float]:
    radius = max(MIN_NETWORK_RADIUS_M, NETWORK_RADIUS_FACTOR * req.target_length)
    if req.end is None:
        return req.start, radius
    # Any point p of a start→end route of length L has d(mid, p) <= L/2.
    half = haversine(req.start, req.end) / 2
    return interpolate(req.start, req.end, 0.5), max(radius, half + MIN_NETWORK_RADIUS_M)


def fetch_network(client: HttpClient, req: Request) -> OsmData:
    center, radius = network_area(req)
    return overpass.network(client, center, radius)


def _snap(g: nx.Graph, point: LatLon, what: str) -> int:
    node, dist = graph.snap(g, point)
    if dist > graph.MAX_SNAP_M:
        raise PlanError(
            f"{what} is {dist:.0f} m from the nearest trail (limit {graph.MAX_SNAP_M:.0f} m)"
        )
    return node


def find_anchors(data: OsmData, req: Request, warnings: list[str]) -> list[Anchor]:
    found: list[Anchor] = []

    def add(a: Anchor) -> None:
        if all(haversine(a.point, b.point) > SAME_ANCHOR_M for b in found):
            found.append(a)

    for i, p in enumerate(req.anchors, 1):
        add(Anchor(f"Anchor {i}" if len(req.anchors) > 1 else "Anchor", p))
    for name in req.anchor_names:
        hits = rank_pois(name, data, min_score=ANCHOR_NAME_MATCH)
        if not hits:
            warnings.append(f"anchor '{name}' not found in the OSM data around the start")
            continue
        c = hits[0]
        add(Anchor(c.name, (c.lat, c.lon), c.kind, c.ele))
    if req.max_ele is not None:
        peaks = [
            p
            for p in data.pois
            if p.kind == "peak"
            and p.ele is not None
            and abs(p.ele - req.max_ele) <= PEAK_ELE_TOLERANCE_M
        ]
        if peaks:
            best = min(peaks, key=lambda p: abs(p.ele - req.max_ele))  # type: ignore[operator]
            add(Anchor(best.name or "Summit", best.latlon, "peak", best.ele, implied=True))
    if req.peak_name:
        hits = [
            c
            for c in rank_pois(req.peak_name, data, kind="peak", min_score=ANCHOR_NAME_MATCH)
            if c.kind in SUMMITS
        ]
        if hits:
            c = hits[0]
            add(Anchor(c.name, (c.lat, c.lon), c.kind, c.ele))
        else:
            warnings.append(f"no peak named '{req.peak_name}' in the OSM data around the start")
    return found


def render(client: HttpClient, req: Request, routes: list[Route]) -> tuple[Route, Track, list[str]]:
    """First of the top candidates that BRouter renders faithfully, else graph geometry."""
    if not req.use_brouter:
        return routes[0], brouter.graph_track(routes[0], "BRouter disabled (--no-brouter)"), []
    rejected: list[str] = []
    first: Track | None = None
    for i, route in enumerate(routes[: req.top], 1):
        track = brouter.render(client, route)
        if track.source == "brouter":
            notes = [f"candidate {i} used; better-scored ones rejected: {'; '.join(rejected)}"]
            return route, track, notes if rejected else []
        first = first or track
        rejected.append(f"#{i} {track.warnings[0]}" if track.warnings else f"#{i}")
        if track.deviation is None:  # BRouter itself failed: don't hammer it again
            break
    assert first is not None
    return routes[0], first, []


def _length_ok(route: graph.Route, target: float) -> bool:
    return abs(route.length - target) <= LENGTH_TOLERANCE * target


def _unreachable(full: nx.Graph, data: OsmData, point: LatLon, dist: float) -> str:
    """Why an anchor can't be routed to from the start, as the warning's predicate."""
    near = graph.MAX_SNAP_M
    if any(point_line_distance(point, w.geometry) <= near for w in data.closed.values()):
        return "can't be reached from the start: trails to it are closed in OpenStreetMap; ignored"
    if full.number_of_nodes() and graph.snap(full, point)[1] <= near:
        return "is on trails that don't connect to the start's; ignored"
    return f"is {dist:.0f} m off-trail; ignored"


def exclude(data: OsmData, names: list[str], warnings: list[str]) -> OsmData:
    """The data without the trails called `names` (ways, or a route relation's members).
    A copy: the download is shared with other runs."""
    if not names:
        return data
    ways_by_name: dict[str, set[int]] = {}
    for w in data.ways.values():
        if w.name:
            ways_by_name.setdefault(w.name, set()).add(w.id)
    for r in data.relations.values():
        if r.name:
            ways_by_name.setdefault(r.name, set()).update(r.way_ids)
    drop: set[int] = set()
    for n in names:
        hit = closest_names(n, ways_by_name, graph.NAME_MATCH)
        if not hit:
            warnings.append(f"no trail called {n} here to exclude; ignored")
        for h in hit:
            drop |= ways_by_name[h]
    return replace(data, ways={i: w for i, w in data.ways.items() if i not in drop})


def plan(client: HttpClient, req: Request, data: OsmData | None = None) -> Plan:
    if data is None:
        data = fetch_network(client, req)
    warnings: list[str] = []
    data = exclude(data, req.exclude_names, warnings)
    full = graph.build_graph(data, req.names)
    g = graph.component_at(full, req.start)
    if g.number_of_nodes() == 0:
        raise PlanError("no walkable ways found around the start")
    start = _snap(g, req.start, "start")
    end = _snap(g, req.end, "end") if req.end else None
    vias = [_snap(g, v, f"via {i}") for i, v in enumerate(req.vias, 1)]
    anchors = find_anchors(data, req, warnings)
    for a in list(anchors):
        node, dist = graph.snap(g, a.point)
        if dist > graph.MAX_SNAP_M:
            if not a.implied:
                warnings.append(f"anchor '{a.name}' {_unreachable(full, data, a.point, dist)}")
            anchors.remove(a)
        else:
            a.node = node

    if req.require_segments:
        try:
            forced = graph.required_route(
                g,
                start,
                req.segment_names,
                req.route_type,
                end,
            )
            # Fit the length only when the plain route misses it: fitting moves where the last
            # trail is left, and can cut short the trail that walks home (Dool Trail and
            # Johansen Road and Gazos Creek Road Loop came back along Johansen Road).
            if req.fit_length and req.target_length and not _length_ok(forced, req.target_length):
                forced = graph.required_route(
                    g, start, req.segment_names, req.route_type, end, req.target_length
                )
        except ValueError as e:
            raise PlanError(str(e)) from e
        forced.score = graph.score(forced, req.target_length, req.route_type)
        routes = [forced]
    else:
        turns = [a.node for a in anchors if a.node is not None]
        asked = [a.node for a in anchors if a.node is not None and not a.implied]
        if req.route_type == "out-and-back" and asked:
            # Places to pass, in order; the walk turns at the last (a summit, say).
            vias, turns = [*vias, *asked[:-1]], asked[-1:]
        routes = graph.rank(
            graph.candidates(
                g, start, req.target_length, req.route_type, anchors=turns, vias=vias, end=end
            )
        )
    if not routes:
        raise PlanError("no candidate route connects the start to the anchors")
    route, track, notes = render(client, req, routes)
    warnings += notes + route.warnings + track.warnings
    result = validate(track, req.target_length, req.target_gain)
    if req.length_guessed:
        result.length.target = None
    if result.gain.actual is None and req.target_gain is not None:
        warnings.append("no elevation data: gain not validated")
    coverage = graph.segment_coverage(g, route, req.segment_names)
    stray = stray_warning(req, result, coverage)
    if stray:
        warnings.insert(0, stray)
    p = Plan(req, data, g, routes, route, track, anchors, result, warnings, coverage)
    return reverse(p) if req.reverse else p


def reverse(p: Plan) -> Plan:
    """The same route walked the other way. Validation is kept: it compares the route with
    AllTrails' figures, which are for the planned direction."""
    t = p.track
    track = replace(t, points=t.points[::-1], elevations=t.elevations[::-1])
    warnings = list(p.warnings)
    if p.request.route_type == "point-to-point":
        warnings.append("reversed: start and finish swap; the gain compared with AllTrails is "
                        "for its direction, the climb this way differs")  # fmt: skip
    return replace(p, request=replace(p.request, reverse=True), track=track, warnings=warnings)


def signed_area(points: list[LatLon]) -> float:
    """Shoelace area in degree units, lon as x: positive = counter-clockwise."""
    lat0 = math.radians(points[0][0]) if points else 0.0
    s = 0.0
    for (y1, x1), (y2, x2) in zip(points, points[1:] + points[:1], strict=True):
        s += x1 * math.cos(lat0) * y2 - x2 * math.cos(lat0) * y1
    return s / 2


def waypoints(p: Plan) -> list[gpx.Waypoint]:
    req = p.request
    start, end = p.track.points[0], p.track.points[-1]
    if req.reverse:  # the trailhead is still where the planned route started
        start, end = end, start
    wps = [gpx.Waypoint(start, req.start_name or "Trailhead", "trailhead")]
    wps += [gpx.Waypoint(a.point, a.name, a.kind, a.ele) for a in p.anchors]
    if req.end is not None:
        wps.append(gpx.Waypoint(end, "End", "trailhead"))
    return wps


def _fmt(m: float | None, unit: str = "m") -> str:
    return "n/a" if m is None else f"{m:.0f} {unit}"


def description(p: Plan) -> str:
    v = p.validation
    lines = [
        f"{p.request.route_type}; geometry: {p.track.source} ({p.route.strategy}).",
        f"Length {_fmt(v.length.actual)} vs AllTrails {_fmt(v.length.target)}; "
        f"gain {_fmt(v.gain.actual)} vs {_fmt(v.gain.target)}.",
    ]
    if p.direction:
        lines.append(f"Loop runs {p.direction} ({p.direction_note}).")
    lines += p.warnings
    return "\n".join(lines)


def summary(p: Plan, gpx_path: str | None = None) -> dict[str, Any]:
    return {
        "name": p.request.name,
        "route_type": p.request.route_type,
        "gpx": gpx_path,
        "source": p.track.source,
        "strategy": p.route.strategy,
        "direction": p.direction,
        "deviation_m": p.track.deviation,
        "match_fraction": round(p.route.match_fraction, 3),
        "reuse_fraction": round(p.route.reuse_fraction, 3),
        "anchors": [
            {"name": a.name, "lat": a.point[0], "lon": a.point[1], "kind": a.kind, "ele": a.ele}
            for a in p.anchors
        ],
        "validation": p.validation.as_dict(),
        "segments": [c.as_dict() for c in p.coverage],
        "require_segments": p.request.require_segments,
        "fit_length": p.request.fit_length,
        "reverse": p.request.reverse,
        "strayed": p.strayed,
        "warnings": p.warnings,
    }
