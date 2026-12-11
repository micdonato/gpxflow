"""Fill in what a hiker left out, from the trail's name and the map view they are looking at.

Name + view is enough: the trail is found by name in the view, the start is the trailhead or
trail parking nearest it, a closed trail is walked as a loop and an open one out and back, and
the length is the trail's own as mapped in OSM.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import networkx as nx

from gpxflow import overpass
from gpxflow.geo import LatLon, haversine, path_length, point_line_distance
from gpxflow.http import HttpClient
from gpxflow.match import MATCH_THRESHOLD, parse_trail_name, similarity
from gpxflow.planner import PlanError
from gpxflow.resolve import trailheads

TIE = 5.0  # names scoring within this of the best are the same trail split in OSM
TRAILHEAD_REACH_M = 1000  # beyond this the start goes on the trail itself
APPROACH_DETOUR = 1.3  # walked approach over straight-line distance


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


def find_trail(client: HttpClient, name: str, view: tuple[float, float, float, float]) -> Trail:
    data = overpass.parse(overpass.fetch(client, named_trails_query(view)))
    trail = match_trail(name, list(data.ways.values()))
    if trail is None:
        raise PlanError(
            f"No trail called {name!r} in the map view. Move the map to it, or check the name."
        )
    return trail


def fill(
    client: HttpClient,
    name: str,
    view: tuple[float, float, float, float],
    start: LatLon | None,
    route_type: str,
    length: float | None,
) -> Filled:
    """Infer start, route type and length, whichever are missing."""
    trail = find_trail(client, name, view)
    out = Filled(trail_m=trail.length)
    out.notes.append(f"Trail: {' + '.join(trail.names)} in OSM.")
    if start is None:
        heads = sorted(trailheads(client, view), key=lambda c: trail.distance((c.lat, c.lon)))
        if heads and trail.distance((heads[0].lat, heads[0].lon)) <= TRAILHEAD_REACH_M:
            out.start, out.start_name = (heads[0].lat, heads[0].lon), heads[0].name
        else:
            s, w, n, e = view
            out.start = trail.nearest_point(((s + n) / 2, (w + e) / 2))
            out.start_name = trail.names[0]
        out.notes.append(f"Start: {out.start_name}, the nearest place to the trail.")
        start = out.start
    if route_type == "auto":
        out.route_type = "loop" if trail.closed else "out-and-back"
        out.notes.append(
            "Loop: the trail closes on itself."
            if trail.closed
            else "Out and back: the trail doesn't close on itself."
        )
        route_type = out.route_type
    if length is None:
        approach = 2 * APPROACH_DETOUR * trail.distance(start)
        out.length = approach + trail.length * (2 if route_type == "out-and-back" else 1)
        out.segment_names = trail.names
        # Walk the whole trail: a closed one all the way round, not in and back out.
        out.fit_length = route_type != "out-and-back"
        out.notes.append("No AllTrails length: it walks the whole trail as OSM maps it.")
    return out
