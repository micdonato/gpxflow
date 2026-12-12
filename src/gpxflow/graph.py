"""Walkable graph over OSM ways and route-candidate generation.

Every OSM node is a graph node (simple, exact snapping; fine at trail-network scale).
Edges carry real length and a routing weight that favours ways whose name or route
relation matches the trail being reproduced.
"""

from __future__ import annotations

import itertools
import math
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import networkx as nx

from gpxflow.geo import LatLon, haversine
from gpxflow.match import closest_names
from gpxflow.overpass import ROAD_HIGHWAYS, OsmData

NAME_MATCH = 85.0
MATCH_FACTOR = 0.5
HIGHWAY_FACTOR = {"path": 1.0, "footway": 1.0, "bridleway": 1.0, "steps": 1.1, "track": 1.1,
                  "cycleway": 1.3, "pedestrian": 1.3}  # fmt: skip
ROAD_FACTOR = 2.5
LOOP_PENALTIES = (3.0, 10.0, 1000.0)
MAX_SNAP_M = 300.0
MIN_SEGMENT_USE_M = 100.0  # less than this on a named trail is a crossing, not a use

Edge = tuple[int, int]


@dataclass
class Route:
    nodes: list[int]
    points: list[LatLon]
    length: float
    matched_length: float
    reused_length: float
    strategy: str
    score: float = math.inf
    warnings: list[str] = field(default_factory=list)

    @property
    def match_fraction(self) -> float:
        return self.matched_length / self.length if self.length else 0.0

    @property
    def reuse_fraction(self) -> float:
        return self.reused_length / self.length if self.length else 0.0


def build_graph(data: OsmData, names: Sequence[str]) -> nx.Graph:
    """Undirected graph; `names` are the trail/segment names to favour."""
    names = [n for n in names if n]
    rel_names: dict[int, list[str]] = {}
    for rel in data.relations.values():
        for wid in rel.way_ids:
            rel_names.setdefault(wid, []).append(rel.name)

    labels_of = {
        way.id: tuple(lbl for lbl in [way.name, *rel_names.get(way.id, [])] if lbl)
        for way in data.ways.values()
    }
    every = {lbl for labels in labels_of.values() for lbl in labels}
    favoured = set().union(*(closest_names(n, every, NAME_MATCH) for n in names))
    g = nx.Graph()
    for way in data.ways.values():
        labels = labels_of[way.id]
        matched = any(lbl in favoured for lbl in labels)
        hw = way.tags.get("highway", "")
        factor = ROAD_FACTOR if hw in ROAD_HIGHWAYS else HIGHWAY_FACTOR.get(hw, 1.5)
        if matched:
            factor *= MATCH_FACTOR
        for (u, pu), (v, pv) in itertools.pairwise(zip(way.nodes, way.geometry, strict=True)):
            if u == v:
                continue
            g.add_node(u, pos=pu)
            g.add_node(v, pos=pv)
            length = haversine(pu, pv)
            weight = length * factor
            if g.has_edge(u, v) and g[u][v]["weight"] <= weight:
                continue
            g.add_edge(u, v, length=length, weight=weight, way=way.id, name=way.name,
                       highway=hw, matched=matched, labels=labels)  # fmt: skip
    return g


def main_component(g: nx.Graph) -> nx.Graph:
    """Largest component by matched length, falling back to total length."""
    best, best_key = None, (-1.0, -1.0)
    for comp in nx.connected_components(g):
        sub = g.subgraph(comp)
        lengths = [d["length"] for _, _, d in sub.edges(data=True)]
        matched = sum(d["length"] for _, _, d in sub.edges(data=True) if d["matched"])
        key = (matched, sum(lengths))
        if key > best_key:
            best, best_key = sub, key
    return g.subgraph(best.nodes).copy() if best is not None else g


def component_at(g: nx.Graph, point: LatLon) -> nx.Graph:
    """The connected network the point snaps onto (not the largest one: a road that shares
    the trail's name can outweigh the trailhead's own network)."""
    if g.number_of_nodes() == 0:
        return g
    node, dist = snap(g, point)
    if dist > MAX_SNAP_M:
        return main_component(g)
    return g.subgraph(nx.node_connected_component(g, node)).copy()


def snap(g: nx.Graph, point: LatLon) -> tuple[int, float]:
    node = min(g.nodes, key=lambda n: haversine(g.nodes[n]["pos"], point))
    return node, haversine(g.nodes[node]["pos"], point)


def _weight(penalised: set[frozenset[int]], penalty: float) -> Callable[[int, int, dict], float]:
    def fn(u: int, v: int, d: dict) -> float:
        return d["weight"] * (penalty if frozenset((u, v)) in penalised else 1.0)

    return fn


def shortest(g: nx.Graph, a: int, b: int, weight: Callable | str = "weight") -> list[int]:
    return nx.shortest_path(g, a, b, weight=weight)


def route_from_nodes(g: nx.Graph, nodes: list[int], strategy: str) -> Route:
    # Drop immediate duplicates where legs join.
    clean = [n for i, n in enumerate(nodes) if i == 0 or n != nodes[i - 1]]
    seen: Counter[frozenset[int]] = Counter()
    length = matched = reused = 0.0
    for u, v in itertools.pairwise(clean):
        d = g[u][v]
        key = frozenset((u, v))
        length += d["length"]
        matched += d["length"] if d["matched"] else 0.0
        if seen[key]:
            reused += d["length"]
        seen[key] += 1
    points = [g.nodes[n]["pos"] for n in clean]
    return Route(clean, points, length, matched, reused, strategy)


def score(route: Route, target_length: float, route_type: str) -> float:
    err = abs(route.length - target_length) / target_length
    s = err + 0.3 * (1 - route.match_fraction)
    if route_type == "loop":
        s += 0.5 * route.reuse_fraction
    return s


def _chain(g: nx.Graph, stops: list[int], weight: Callable | str = "weight") -> list[int]:
    nodes: list[int] = []
    for a, b in itertools.pairwise(stops):
        nodes += shortest(g, a, b, weight)[0 if not nodes else 1 :]
    return nodes


def sample_anchors(g: nx.Graph, start: int, target: float, k: int = 8) -> list[int]:
    """Nodes 30-45% of the target length away, one per compass sector, favouring matched ways."""
    dist = nx.single_source_dijkstra_path_length(g, start, cutoff=0.5 * target, weight="length")
    origin = g.nodes[start]["pos"]
    best: dict[int, tuple[tuple[bool, float], int]] = {}
    for node, d in dist.items():
        if not 0.3 * target <= d <= 0.45 * target:
            continue
        pos = g.nodes[node]["pos"]
        bearing = math.atan2(pos[1] - origin[1], pos[0] - origin[0])
        sector = int((bearing + math.pi) / (2 * math.pi) * k) % k
        on_match = any(g[node][nbr]["matched"] for nbr in g[node])
        key = (on_match, d)
        if sector not in best or key > best[sector][0]:
            best[sector] = (key, node)
    return [node for _, node in best.values()]


def candidates(
    g: nx.Graph,
    start: int,
    target_length: float,
    route_type: str,
    anchors: Sequence[int] = (),
    vias: Sequence[int] = (),
    end: int | None = None,
) -> list[Route]:
    """Candidate routes (unranked). route_type: loop, out-and-back or point-to-point."""
    out: list[Route] = []
    vias = list(vias)

    def add(nodes: list[int], strategy: str) -> None:
        if len(nodes) > 1:
            r = route_from_nodes(g, nodes, strategy)
            r.score = score(r, target_length, route_type)
            out.append(r)

    if route_type == "point-to-point":
        if end is None:
            raise ValueError("point-to-point needs an end point")
        add(_chain(g, [start, *vias, end]), "start→vias→end")
        return out

    anchor_list = list(dict.fromkeys(anchors)) or sample_anchors(g, start, target_length)
    for a in anchor_list:
        try:
            outbound = _chain(g, [start, *vias, a])
        except nx.NetworkXNoPath:
            continue
        if route_type == "out-and-back":
            add(outbound + outbound[-2::-1], f"out-and-back to node {a}")
            continue
        used = {frozenset(e) for e in itertools.pairwise(outbound)}
        for pen in LOOP_PENALTIES:
            back = shortest(g, a, start, _weight(used, pen))
            add(outbound + back[1:], f"loop via node {a} (reuse penalty x{pen:g})")
    if route_type == "loop" and len(anchor_list) >= 2:
        for a, b in itertools.permutations(anchor_list[:4], 2):
            try:
                add(_chain(g, [start, *vias, a, b, start]), f"loop via nodes {a},{b}")
            except nx.NetworkXNoPath:
                continue
    return out


def rank(routes: list[Route]) -> list[Route]:
    unique: dict[tuple[int, ...], Route] = {}
    for r in routes:
        key = tuple(r.nodes)
        if key not in unique or r.score < unique[key].score:
            unique[key] = r
    return sorted(unique.values(), key=lambda r: r.score)


def segment_edges(g: nx.Graph, name: str) -> list[Edge]:
    """Edges whose way (or a relation it belongs to) is called `name`."""
    every = {lbl for _, _, d in g.edges(data=True) for lbl in d.get("labels", ())}
    named = closest_names(name, every, NAME_MATCH)
    return [(u, v) for u, v, d in g.edges(data=True) if named & set(d.get("labels", ()))]


@dataclass
class SegmentUse:
    name: str
    used_m: float  # metres walked on this trail, counting each pass
    network_m: float  # length of this trail in the graph
    touched: bool = False  # the route passes one of its nodes (e.g. a junction at its end)

    @property
    def found(self) -> bool:
        return self.network_m > 0

    @property
    def used(self) -> bool:
        return self.used_m >= MIN_SEGMENT_USE_M

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "used_m": round(self.used_m), "network_m": round(self.network_m),
                "found": self.found, "used": self.used, "touched": self.touched}  # fmt: skip


def segment_coverage(g: nx.Graph, route: Route, names: Sequence[str]) -> list[SegmentUse]:
    passes = Counter(frozenset(e) for e in itertools.pairwise(route.nodes))  # walked twice → 2
    route_nodes = set(route.nodes)
    out = []
    for name in names:
        edges = segment_edges(g, name)
        network = sum(g[u][v]["length"] for u, v in edges)
        used = sum(g[u][v]["length"] * passes[frozenset((u, v))] for u, v in edges)
        touched = any(u in route_nodes or v in route_nodes for u, v in edges)
        out.append(SegmentUse(name, used, network, touched))
    return out


def drop_spurs(nodes: list[int]) -> list[int]:
    """Remove every stretch that goes out and comes straight back the same way (A→B→A)."""
    out: list[int] = []
    for n in nodes:
        if len(out) >= 2 and out[-2] == n:
            out.pop()
        elif not out or out[-1] != n:
            out.append(n)
    return out


def _walks(nodes: list[int], piece: nx.Graph) -> bool:
    return any(piece.has_edge(u, v) for u, v in itertools.pairwise(nodes))


def _shared_stem(g: nx.Graph, nodes: list[int], reached: list[nx.Graph]) -> list[int]:
    """Leave and come home the same way where the two legs of a loop meet near the start.

    The way out enters the first trail at its point nearest the start; the way home can reach the
    same junction more directly. Walk the shorter of the two stems both ways (a lollipop), as long
    as every named trail is still walked. Changes nothing if the legs never meet.
    """
    along = [0.0]
    for u, v in itertools.pairwise(nodes):
        along.append(along[-1] + g[u][v]["length"])
    half = along[-1] / 2
    last = {n: j for j, n in enumerate(nodes) if along[j] > half}
    best: tuple[float, list[int]] | None = None
    for i, n in enumerate(nodes):
        if along[i] > half:
            break
        j = last.get(n)
        if j is None:
            continue
        out, home = along[i], along[-1] - along[j]
        stem = nodes[: i + 1] if out <= home else nodes[j:][::-1]
        candidate = stem + nodes[i + 1 : j] + stem[::-1]
        saving = abs(out - home)
        better = saving > 0 and (best is None or saving > best[0])
        if better and all(_walks(candidate, p) for p in reached):
            best = (saving, candidate)
    return best[1] if best else nodes


def _dist(g: nx.Graph, a: int, b: int) -> float:
    return haversine(g.nodes[a]["pos"], g.nodes[b]["pos"])


def _nearest_pair(g: nx.Graph, a: Iterable[int], b: Iterable[int]) -> tuple[int, int]:
    pairs = itertools.product(a, b)
    return min(pairs, key=lambda p: _dist(g, *p))


def _unbiased(u: int, v: int, d: dict) -> float:
    """Edge weight without the named-trail bonus: the way home needn't be a named trail."""
    return d["weight"] / MATCH_FACTOR if d["matched"] else d["weight"]


def _fit_exit(
    g: nx.Graph, piece: nx.Graph, entry: int, finish: int, remaining: float
) -> int | None:
    """The node of piece, past entry, where walking on to it and home is closest to remaining."""
    along = nx.single_source_dijkstra_path_length(piece, entry, weight="length")
    _, home = nx.single_source_dijkstra(g, finish, weight=_unbiased)
    back = {n: nx.path_weight(g, home[n], "length") for n in along if n != entry and n in home}
    return min(back, key=lambda n: abs(along[n] + back[n] - remaining), default=None)


def required_route(
    g: nx.Graph,
    start: int,
    names: Sequence[str],
    route_type: str,
    end: int | None = None,
    fit_length: float | None = None,
) -> Route:
    """A route along every named trail, in the order given.

    Each trail is the connected piece of it nearest the previous one (the start, for the first).
    It is entered at its node nearest the previous exit and followed to its node nearest the
    next trail (the finish, for the last); an out-and-back turns at the last trail's far end.
    With fit_length, the last trail is left instead where the whole route comes closest to it.
    """
    if route_type == "point-to-point" and end is None:
        raise ValueError("point-to-point needs an end point")
    warnings: list[str] = []
    pieces: list[tuple[str, nx.Graph]] = []
    prev_nodes: list[int] = [start]
    for name in names:
        edges = segment_edges(g, name)
        if not edges:
            warnings.append(f"required segment '{name}' not found in OSM near the start; skipped")
            continue
        found = [
            g.edge_subgraph([e for e in edges if e[0] in c])
            for c in nx.connected_components(nx.Graph(edges))
        ]
        piece = min(found, key=lambda p: _dist(g, *_nearest_pair(g, prev_nodes, p)))
        pieces.append((name, piece))
        prev_nodes = list(piece)

    finish = start if route_type == "loop" else end
    nodes = [start]
    reached: list[nx.Graph] = []
    for i, (name, piece) in enumerate(pieces):
        entry = min(piece, key=lambda n: _dist(g, nodes[-1], n))
        if i + 1 < len(pieces):
            exit_, _ = _nearest_pair(g, piece, pieces[i + 1][1])
        elif finish is not None:
            exit_ = min(piece, key=lambda n: _dist(g, finish, n))
            if fit_length is not None and nx.has_path(g, nodes[-1], entry):
                so_far = nx.path_weight(g, nodes + shortest(g, nodes[-1], entry)[1:], "length")
                exit_ = _fit_exit(g, piece, entry, finish, fit_length - so_far) or exit_
        else:
            exit_ = entry
        if exit_ == entry:  # out-and-back turnaround, or the next trail joins where this one does
            along = nx.single_source_dijkstra_path_length(piece, entry, weight="length")
            exit_ = max(along, key=lambda n: along[n])
        try:
            nodes += shortest(g, nodes[-1], entry)[1:]
        except nx.NetworkXNoPath:
            warnings.append(f"required segment '{name}' is not connected to the route; skipped")
            continue
        nodes += shortest(piece, entry, exit_, "length")[1:]
        reached.append(piece)
    # Reaching a trail's chosen exit can mean walking up it and back: drop those spurs. If that
    # leaves no named trail walked, the named trails alone don't close the route: keep the retrace.
    if finish is not None:
        home = shortest(g, nodes[-1], finish, "weight" if fit_length is None else _unbiased)
        walked = nodes + home[1:]
        nodes = drop_spurs(walked)
        if reached and not any(_walks(nodes, p) for p in reached):
            nodes = walked
            kind = "loop" if route_type == "loop" else "through route"
            warnings.append(
                f"the named trails don't make a {kind} on their own, so the route comes back "
                "along them the way it went. AllTrails' route likely uses a trail it doesn't "
                "name: check its map and add that trail with --segment-name"
            )
        elif route_type == "loop":
            nodes = _shared_stem(g, nodes, reached)
    else:
        nodes = drop_spurs(nodes)
        nodes += nodes[-2::-1]
    if len(nodes) < 2:
        raise ValueError("none of the required segments could be reached")
    route = route_from_nodes(g, nodes, "required segments")
    route.warnings = warnings
    return route
