"""Fill in what a hiker left out, from the trail's name and the map view they are looking at.

Name + view is enough: the trail is found by name in the view, the start is the trailhead or
trail parking nearest it, a closed trail is walked as a loop and an open one out and back, and
the length is the trail's own as mapped in OSM.

Overpass is the slow, often overloaded service, so it is asked once: Nominatim (fast) says
where the trail is, and one network download around it gives the whole trail, the places to
start and the paths the planner routes on.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

import networkx as nx

from gpxflow import graph, nominatim, overpass
from gpxflow.geo import LatLon, haversine, path_length, point_line_distance
from gpxflow.http import HttpClient
from gpxflow.match import MATCH_THRESHOLD, parse_trail_name, significant, similarity
from gpxflow.planner import MIN_NETWORK_RADIUS_M, NETWORK_RADIUS_FACTOR, PlanError
from gpxflow.resolve import _start_kind

TIE = 5.0  # names scoring within this of the best are the same trail split in OSM
TRAILHEAD_REACH_M = 1000  # beyond this the start goes on the trail itself
APPROACH_DETOUR = 1.3  # walked approach over straight-line distance
# "X via Y" names: start on Y nearest X ("via"), at the start nearest X ("first"), or, with a
# length, whichever's walk to X and back is nearer AllTrails' length ("auto").
START_SIDES = ("auto", "via", "first")
SAME_PLACE_M = 3000  # Nominatim hits this close together are one trail


@dataclass
class Trail:
    names: list[str]
    ways: list[overpass.Way]
    closed: bool
    length: float

    @property
    def lines(self) -> list[list[LatLon]]:
        return [w.geometry for w in self.ways]

    def distance(self, p: LatLon) -> float:
        return min(point_line_distance(p, line) for line in self.lines)

    def nearest_point(self, p: LatLon) -> LatLon:
        return min((q for line in self.lines for q in line), key=lambda q: haversine(p, q))


@dataclass
class Filled:
    start: LatLon | None = None
    start_name: str | None = None
    route_type: str | None = None
    length: float | None = None
    trail_m: float = 0.0  # the matched trail's mapped length; the page formats it in its units
    fit_length: bool = False
    turnaround: bool = False  # out and back to the last place to pass, not the trail's far end
    segment_names: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def named_trails_query(bbox: tuple[float, float, float, float]) -> str:
    s, w, n, e = bbox
    regex = overpass._highway_regex(True)
    return f"""[out:json][timeout:60];
way({s:.6f},{w:.6f},{n:.6f},{e:.6f})[highway~"{regex}"][name];
out geom;
"""


def match_trail(name: str, ways: list[overpass.Way]) -> Trail | None:
    by_name: dict[str, list[overpass.Way]] = defaultdict(list)
    for w in ways:
        by_name[w.name].append(w)
    wanted = [name, *parse_trail_name(name).all_names]
    scores = {n: max(similarity(q, n) for q in wanted) for n in by_name}
    best = max(scores.values(), default=0.0)
    if best < MATCH_THRESHOLD:
        return None
    names = sorted(n for n, s in scores.items() if s >= best - TIE)
    chosen = [w for n in names for w in by_name[n]]
    g = nx.Graph()
    for w in chosen:
        g.add_edges_from(zip(w.nodes, w.nodes[1:], strict=False))
    return Trail(
        names=names,
        ways=chosen,
        closed=bool(nx.cycle_basis(g)),
        length=sum(path_length(w.geometry) for w in chosen),
    )


def lead(trail: Trail, name: str) -> Trail:
    """The part of the trail its name lists first: AllTrails names a route's trails in walking
    order ('Dool Trail and Johansen Road and Gazos Creek Road Loop'), so it starts there."""
    parts = parse_trail_name(name).parts
    if len(parts) < 2:
        return trail
    scores = {n: similarity(parts[0], n) for n in trail.names}
    best = max(scores.values(), default=0.0)
    if best < MATCH_THRESHOLD:
        return trail
    names = [n for n in trail.names if scores[n] >= best - TIE]
    ways = [w for w in trail.ways if w.name in names]
    return Trail(names, ways, False, sum(path_length(w.geometry) for w in ways))


def pieces(name: str, ways: Iterable[overpass.Way]) -> list[overpass.Way]:
    """The ways carrying this name (split pieces score alike), or none."""
    ways = [w for w in ways if w.name]
    scores = {n: similarity(name, n) for n in {w.name for w in ways}}
    best = max(scores.values(), default=0.0)
    if best < MATCH_THRESHOLD:
        return []
    return [w for w in ways if scores[w.name] >= best - TIE]


def _away(p: LatLon, ways: list[overpass.Way]) -> float:
    return min(point_line_distance(p, w.geometry) for w in ways)


def closed_notes(name: str, data: overpass.OsmData) -> list[str]:
    """A trail the name lists that OSM maps only as closed is routed without."""
    return [
        f"{n} is closed in OpenStreetMap (no access): routed without it."
        for n in parse_trail_name(name).all_names
        if not pieces(n, data.ways.values()) and pieces(n, data.closed.values())
    ]


def _walk_to(data: overpass.OsmData, start: LatLon, target: list[overpass.Way]) -> float:
    """Metres walked from start to the middle of target on open ways (inf: no way there)."""
    g = graph.build_graph(data, [])
    if g.number_of_nodes() == 0:
        return math.inf
    pts = [q for w in target for q in w.geometry]
    mid = (sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts))
    goal = min(pts, key=lambda q: haversine(q, mid))
    try:
        return nx.shortest_path_length(
            g, graph.snap(g, start)[0], graph.snap(g, goal)[0], weight="length"
        )
    except nx.NetworkXNoPath:
        return math.inf


def via_start(
    data: overpass.OsmData, name: str, side: str, length: float | None
) -> tuple[tuple[LatLon, str], str] | None:
    """For an 'X via Y' name: the start and a note saying why, or None to start as usual."""
    hints = parse_trail_name(name)
    if not (hints.parts and hints.vias):
        return None
    x, y = hints.parts[0], hints.vias[0]
    x_ways = pieces(x, data.ways.values()) or pieces(x, data.closed.values())
    y_ways = pieces(y, data.ways.values())
    if not x_ways or not y_ways:
        return None
    heads = start_points(data)
    on_y = [h for h in heads if _away(h.latlon, y_ways) <= TRAILHEAD_REACH_M]
    near_x = [h for h in heads if _away(h.latlon, x_ways) <= TRAILHEAD_REACH_M]
    found = {
        "via": min(on_y, key=lambda h: _away(h.latlon, x_ways), default=None),
        "first": min(near_x, key=lambda h: _away(h.latlon, x_ways), default=None),
    }
    why = {"via": f"on {y}, nearest {x}", "first": f"the nearest start to {x}"}
    options = {k: h for k, h in found.items() if h is not None}
    if not options:
        return None
    if side in options:
        pick, how = side, "as asked"
    elif side == "auto" and length and len(options) == 2 and found["via"] is not found["first"]:
        walk = {k: 2 * _walk_to(data, h.latlon, x_ways) for k, h in options.items()}
        pick = min(walk, key=lambda k: abs(walk[k] - length))
        how = f"there and back is nearer AllTrails' length ({walk[pick] / 1000:.1f} km)"
    else:
        pick = "via" if "via" in options else "first"
        missing = {"via": f"no start on {y}", "first": f"no start within 1 km of {x}"}
        if len(options) == 1:
            how = missing["first" if pick == "via" else "via"]
        elif found["via"] is found["first"]:
            how = "both readings agree"
        else:
            how = "no AllTrails length to choose by"
    head = options[pick]
    label = head.name or _start_kind(head)
    return (head.latlon, label), f"Start: {label}, {why[pick]} ({how})."


def _no_trail(name: str) -> PlanError:
    return PlanError(
        f"No trail called {name!r} on the map. Move the map to it or zoom out so it is on "
        "screen, or check the name."
    )


def locate(
    client: HttpClient, name: str, view: tuple[float, float, float, float]
) -> tuple[LatLon, float]:
    """Where the trail is: a centre and a radius that holds it. Nominatim first: it is fast,
    but returns only some of a trail's pieces, so it places the trail and no more."""
    hits: list[nominatim.Place] = []
    for q in dict.fromkeys([name, significant(name)]):
        if q:
            hits = [
                p for p in nominatim.search(client, q, limit=20, within=view)
                if p.category == "highway"
                and similarity(name, p.name.split(",")[0]) >= MATCH_THRESHOLD
            ]  # fmt: skip
        if hits:
            break
    if not hits:  # Overpass's name search sees every piece, but is slow
        data = overpass.parse(overpass.fetch(client, named_trails_query(view)))
        trail = match_trail(name, list(data.ways.values()))
        if trail is None:
            raise _no_trail(name)
        points = [q for line in trail.lines for q in line]
    else:
        s, w, n, e = view
        middle = ((s + n) / 2, (w + e) / 2)
        groups = [
            [q for q in hits if haversine((p.lat, p.lon), (q.lat, q.lon)) < SAME_PLACE_M]
            for p in hits
        ]
        best = max(groups, key=lambda g: (len(g), -haversine(middle, (g[0].lat, g[0].lon))))
        points = [c for p in best for c in ((p.bbox[0], p.bbox[1]), (p.bbox[2], p.bbox[3]))]
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    centre = ((min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2)
    return centre, max(haversine(centre, p) for p in points)


def start_points(data: overpass.OsmData) -> list[overpass.Poi]:
    """Trailheads, visitor centres, ranger stations and public parking."""
    return [
        p
        for p in data.pois
        if p.tags.get("highway") == "trailhead"
        or p.tags.get("amenity") in ("parking", "ranger_station")
        or p.tags.get("information") in ("office", "visitor_centre")
    ]


def _remembered(name: str, view: tuple[float, float, float, float]) -> tuple[LatLon, float] | None:
    """Where the trail is, from a download already in memory: a rerun skips locate's calls."""
    s, w, n, e = view
    for data in overpass.networks_holding(((s + n) / 2, (w + e) / 2)):
        trail = match_trail(name, list(data.ways.values()))
        if trail is not None:
            points = [q for line in trail.lines for q in line]
            lats, lons = [p[0] for p in points], [p[1] for p in points]
            centre = ((min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2)
            return centre, max(haversine(centre, p) for p in points)
    return None


def fill(
    client: HttpClient,
    name: str,
    view: tuple[float, float, float, float],
    start: LatLon | None,
    route_type: str,
    length: float | None,
    start_side: str = "auto",
    turnaround: bool = False,
) -> tuple[Filled, overpass.OsmData]:
    """Infer start, route type and length, whichever are missing; also return the network
    downloaded to do it, for the planner to route on."""
    centre, reach = _remembered(name, view) or locate(client, name, view)
    radius = reach + TRAILHEAD_REACH_M + MIN_NETWORK_RADIUS_M
    if length:
        radius = max(radius, NETWORK_RADIUS_FACTOR * length)
    data = overpass.network(client, centre, radius)
    trail = match_trail(name, list(data.ways.values()))
    if trail is None:
        raise _no_trail(name)
    out = Filled(trail_m=trail.length)
    out.notes.append(f"Trail: {' + '.join(trail.names)} in OSM.")
    out.notes += closed_notes(name, data)
    if start is None and (picked := via_start(data, name, start_side, length)):
        (out.start, out.start_name), note = picked
        out.notes.append(note)
        start = out.start
    if start is None:
        first = lead(trail, name)
        heads = sorted(start_points(data), key=lambda p: first.distance(p.latlon))
        if heads and first.distance(heads[0].latlon) <= TRAILHEAD_REACH_M:
            out.start, out.start_name = heads[0].latlon, heads[0].name or _start_kind(heads[0])
        else:
            s, w, n, e = view
            out.start = first.nearest_point(((s + n) / 2, (w + e) / 2))
            out.start_name = first.names[0]
        out.notes.append(f"Start: {out.start_name}, the nearest place to the trail.")
        start = out.start
    if route_type == "auto":
        said = parse_trail_name(name).route_type
        if said:
            out.route_type = said
            kind = "Loop" if said == "loop" else "Out and back"
            out.notes.append(f"{kind}: AllTrails' name says so.")
        else:
            out.route_type = "loop" if trail.closed else "out-and-back"
            out.notes.append(
                "Loop: the trail closes on itself."
                if trail.closed
                else "Out and back: the trail doesn't close on itself."
            )
        route_type = out.route_type
    if length is None and turnaround and route_type == "out-and-back":
        # The places to pass say where to turn (Clouds Rest, not the end of Clouds Rest
        # Trail in the valley). Some way along the trail: the planner's one candidate needs
        # no better guess, and the page shows the length without a target.
        out.length = 2 * APPROACH_DETOUR * trail.distance(start) + trail.length
        out.turnaround = True
        out.notes.append("Out and back: turns at the last place to pass.")
    elif length is None:
        approach = 2 * APPROACH_DETOUR * trail.distance(start)
        out.length = approach + trail.length * (2 if route_type == "out-and-back" else 1)
        out.segment_names = trail.names
        # Walk the whole trail: a closed one all the way round, not in and back out.
        out.fit_length = route_type != "out-and-back"
        out.notes.append("No AllTrails length: it walks the whole trail as OSM maps it.")
    return out, data
