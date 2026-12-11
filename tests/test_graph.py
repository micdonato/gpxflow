from __future__ import annotations

from collections import Counter
from itertools import pairwise

import networkx as nx
import pytest
from conftest import load_fixture

from gpxflow import graph, overpass
from gpxflow.match import parse_trail_name
from gpxflow.overpass import OsmData, Way

TRAILHEAD = (37.50434, -121.90866)  # Stanford Avenue Staging Area parking (OSM)
SUMMIT = (37.51255, -121.88091)  # Mission Peak (OSM node 358770877)


@pytest.fixture(scope="module")
def mission_peak() -> OsmData:
    return overpass.parse(load_fixture("mission-peak", "overpass.json"))


def _plan(data: OsmData, name: str, route_type: str, target: float) -> tuple[nx.Graph, list]:
    g = graph.main_component(graph.build_graph(data, parse_trail_name(name).all_names))
    start, d_start = graph.snap(g, TRAILHEAD)
    anchor, d_anchor = graph.snap(g, SUMMIT)
    assert d_start < 50 and d_anchor < 50
    return g, graph.rank(graph.candidates(g, start, target, route_type, anchors=[anchor]))


def _names(g: nx.Graph, route: graph.Route) -> Counter[str]:
    c: Counter[str] = Counter()
    for u, v in pairwise(route.nodes):
        c[g[u][v]["name"]] += g[u][v]["length"]
    return c


def test_out_and_back_follows_named_trail(mission_peak: OsmData) -> None:
    # AllTrails: "Mission Peak via Hidden Valley Trail", out & back, 10,139 m.
    g, routes = _plan(mission_peak, "Mission Peak via Hidden Valley Trail", "out-and-back", 10139)
    best = routes[0]
    assert best.length == pytest.approx(10139, rel=0.10)
    assert best.nodes[0] == best.nodes[-1]
    assert best.reuse_fraction == pytest.approx(0.5, abs=0.01)
    assert _names(g, best).most_common(1)[0][0] == "Hidden Valley Trail"


def test_loop_does_not_retrace(mission_peak: OsmData) -> None:
    # AllTrails: "Mission Peak Loop from Stanford Avenue Staging Area", loop, 9,817 m.
    name = "Mission Peak Loop from Stanford Avenue Staging Area"
    g, routes = _plan(mission_peak, name, "loop", 9817)
    best = routes[0]
    assert best.length == pytest.approx(9817, rel=0.10)
    assert best.nodes[0] == best.nodes[-1]
    assert best.reuse_fraction < 0.1
    names = _names(g, best)
    assert names["Hidden Valley Trail"] > 2000
    assert names["Horse Heaven Trail"] > 1000


def test_anchorless_loop_samples_anchors(mission_peak: OsmData) -> None:
    g = graph.main_component(graph.build_graph(mission_peak, []))
    start, _ = graph.snap(g, TRAILHEAD)
    routes = graph.rank(graph.candidates(g, start, 8000, "loop"))
    assert routes
    assert routes[0].length == pytest.approx(8000, rel=0.25)


def _toy() -> OsmData:
    # Square A-B-C-D with a diagonal; side ~111 m.
    pos = {1: (0.0, 0.0), 2: (0.0, 0.001), 3: (0.001, 0.001), 4: (0.001, 0.0)}

    def way(i: int, nodes: list[int], name: str = "") -> Way:
        tags = {"highway": "path", **({"name": name} if name else {})}
        return Way(i, nodes, [pos[n] for n in nodes], tags)

    ways = [way(10, [1, 2, 3], "Ridge Trail"), way(11, [3, 4, 1]), way(12, [1, 3])]
    return OsmData(ways={w.id: w for w in ways})


def test_name_match_lowers_weight() -> None:
    g = graph.build_graph(_toy(), ["Ridge Trail"])
    assert g[1][2]["matched"] and not g[3][4]["matched"]
    assert g[1][2]["weight"] < g[3][4]["weight"]
    # Named trail: 222 m x 0.5 = 111 weighted, beats the 157 m unnamed diagonal.
    assert graph.shortest(g, 1, 3) == [1, 2, 3]


def test_point_to_point_requires_end() -> None:
    g = graph.build_graph(_toy(), [])
    with pytest.raises(ValueError):
        graph.candidates(g, 1, 300, "point-to-point")
    (r,) = graph.candidates(g, 1, 222, "point-to-point", end=3)
    assert r.nodes[0] == 1 and r.nodes[-1] == 3


def test_component_at_keeps_the_start_network() -> None:
    import networkx as nx

    from gpxflow import graph as gr

    g = nx.Graph()
    g.add_node(1, pos=(0.0, 0.0))
    g.add_node(2, pos=(0.0, 0.001))
    g.add_edge(1, 2, length=111, weight=111, matched=False)
    g.add_node(3, pos=(0.01, 0.0))  # a longer, name-matched network 1 km away
    g.add_node(4, pos=(0.01, 0.01))
    g.add_edge(3, 4, length=1100, weight=550, matched=True)
    assert set(gr.component_at(g, (0.0, 0.0001)).nodes) == {1, 2}
    assert set(gr.main_component(g).nodes) == {3, 4}


def _ladder() -> OsmData:
    """Two named trails from a start (1), joined by unnamed rungs.

    East: 1-2-3-7 (runs on past 3). West: 4-5-6, closest to East at 3-6, to the start at 4.
    """
    pos = {1: (0.0, 0.0), 2: (0.0, 0.001), 3: (0.0, 0.002), 7: (0.0, 0.003),
           4: (0.0012, 0.0), 5: (0.0015, 0.001), 6: (0.001, 0.002)}  # fmt: skip

    def way(i: int, nodes: list[int], name: str = "") -> Way:
        tags = {"highway": "path", **({"name": name} if name else {})}
        return Way(i, nodes, [pos[n] for n in nodes], tags)

    ways = [way(20, [1, 2, 3, 7], "East Trail"), way(21, [4, 5, 6], "West Trail"),
            way(22, [1, 4]), way(23, [2, 5]), way(24, [3, 6])]  # fmt: skip
    return OsmData(ways={w.id: w for w in ways})


def test_required_route_follows_each_trail_to_the_next_in_order() -> None:
    g = graph.build_graph(_ladder(), [])
    r = graph.required_route(g, 1, ["East Trail", "West Trail"], "loop")
    assert r.strategy == "required segments" and not r.warnings
    # East from the start to where West is nearest (3, not on to 7), West back to the start.
    assert r.nodes == [1, 2, 3, 6, 5, 4, 1]
    r = graph.required_route(g, 1, ["West Trail", "East Trail"], "loop")
    assert r.nodes == [1, 4, 5, 6, 3, 2, 1]


def test_required_route_skips_a_missing_name() -> None:
    g = graph.build_graph(_ladder(), [])
    r = graph.required_route(g, 1, ["East Trail", "Nowhere Trail"], "out-and-back")
    assert r.nodes == [1, 2, 3, 7, 3, 2, 1]  # last trail of an out-and-back: to its far end
    assert any("Nowhere Trail" in w for w in r.warnings)


def test_segment_coverage_reports_unused_trails() -> None:
    g = graph.build_graph(_ladder(), [])
    route = graph.route_from_nodes(g, [1, 2, 3], "test")
    east, west, ghost = graph.segment_coverage(g, route, ["East Trail", "West Trail", "Ghost"])
    assert east.used and east.used_m < east.network_m  # 3-7 not walked
    assert west.found and not west.used and west.used_m == 0
    assert not ghost.found and not ghost.used


def test_segment_coverage_counts_each_pass() -> None:
    g = graph.build_graph(_ladder(), [])
    (once,) = graph.segment_coverage(g, graph.route_from_nodes(g, [1, 2, 3], "t"), ["East Trail"])
    back = graph.route_from_nodes(g, [1, 2, 3, 2, 1], "t")
    (twice,) = graph.segment_coverage(g, back, ["East Trail"])
    assert twice.used_m == pytest.approx(2 * once.used_m)


def test_drop_spurs() -> None:
    assert graph.drop_spurs([0, 1, 2, 3, 2, 1, 4]) == [0, 1, 4]
    assert graph.drop_spurs([0, 1, 1, 2, 0]) == [0, 1, 2, 0]  # a loop is not a spur


@pytest.mark.parametrize("names", [["Hidden Valley Trail", "Peak Trail"], ["Peak Trail"]])
def test_required_loop_that_only_retraces_keeps_the_retrace(
    mission_peak: OsmData, names: list[str]
) -> None:
    g = graph.component_at(graph.build_graph(mission_peak, names), TRAILHEAD)
    start, _ = graph.snap(g, TRAILHEAD)
    r = graph.required_route(g, start, names, "loop")
    assert r.nodes[0] == r.nodes[-1] == start
    assert r.reuse_fraction == pytest.approx(0.5, abs=0.01)
    assert all(s.used for s in graph.segment_coverage(g, r, names))
    assert "don't make a loop" in r.warnings[-1] and "--segment-name" in r.warnings[-1]


def test_required_loop_leaves_by_the_shorter_stem() -> None:
    # East Trail's nearest point to the start (2) hooks round to 4; the way home 8-4-5-1 reaches 4
    # by a shorter unnamed stem. Walk that stem both ways, as AllTrails draws it.
    pos = {1: (0.0, 0.0), 2: (-0.0005, 0.0), 3: (0.001, -0.002), 4: (0.002, 0.0),
           5: (0.001, 0.0002), 6: (0.004, 0.0), 7: (0.004, 0.002), 8: (0.002, 0.002)}  # fmt: skip

    def way(i: int, nodes: list[int], name: str = "") -> Way:
        tags = {"highway": "path", **({"name": name} if name else {})}
        return Way(i, nodes, [pos[n] for n in nodes], tags)

    ways = [way(30, [2, 3, 4, 6], "East Trail"), way(31, [6, 7, 8], "West Trail"),
            way(32, [1, 2]), way(33, [1, 5, 4]), way(34, [8, 4])]  # fmt: skip
    g = graph.build_graph(OsmData(ways={w.id: w for w in ways}), [])
    r = graph.required_route(g, 1, ["East Trail", "West Trail"], "loop")
    assert r.nodes == [1, 5, 4, 6, 7, 8, 4, 5, 1]


def test_required_route_drops_a_dead_end_spur() -> None:
    data = _ladder()
    data.ways[25] = Way(25, [3, 8], [(0.0, 0.002), (-0.001, 0.002)], {"highway": "path",
                        "name": "Spur Trail"})  # fmt: skip
    g = graph.build_graph(data, [])
    names = ["East Trail", "Spur Trail", "West Trail"]
    r = graph.required_route(g, 1, names, "loop")
    assert r.nodes == [1, 2, 3, 6, 5, 4, 1]  # not up the spur to 8 and back
    _, spur, _ = graph.segment_coverage(g, r, names)
    assert spur.touched and not spur.used


def _ridge() -> OsmData:
    """Up Trail 1-2 to Ridge Road 2-3-4. Ridge Road's end (4) is nearest the start (1) but a long
    way round (4-5-1); the unnamed shortcut 3-1 is the way AllTrails goes home."""
    pos = {1: (0.0, 0.0), 2: (0.002, 0.0), 3: (0.002, 0.002), 4: (0.0, 0.0015),
           5: (-0.001, 0.0008)}  # fmt: skip

    def way(i: int, nodes: list[int], name: str = "") -> Way:
        tags = {"highway": "path", **({"name": name} if name else {})}
        return Way(i, nodes, [pos[n] for n in nodes], tags)

    ways = [way(30, [1, 2], "Up Trail"), way(31, [2, 3, 4], "Ridge Road"),
            way(32, [3, 1]), way(33, [4, 5, 1])]  # fmt: skip
    return OsmData(ways={w.id: w for w in ways})


def test_required_route_fit_length_leaves_the_last_trail_where_the_length_matches() -> None:
    g = graph.build_graph(_ridge(), [])
    names = ["Up Trail", "Ridge Road"]
    assert graph.required_route(g, 1, names, "loop").nodes == [1, 2, 3, 4, 5, 1]
    fit = graph.required_route(g, 1, names, "loop", fit_length=760)
    assert fit.nodes == [1, 2, 3, 1]
    # A target the long way round matches keeps it.
    assert graph.required_route(g, 1, names, "loop", fit_length=950).nodes[-3:] == [4, 5, 1]
