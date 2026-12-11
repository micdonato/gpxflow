from __future__ import annotations

import itertools
from urllib.parse import parse_qs

import httpx
import pytest
from conftest import FIXTURES, load_fixture

from gpxflow import brouter, geo, graph, overpass
from gpxflow.config import Config
from gpxflow.graph import Route
from gpxflow.http import HttpClient
from gpxflow.match import parse_trail_name

TRAILHEAD = (37.50434, -121.90866)
SUMMIT = (37.51255, -121.88091)
LOOP = ("Mission Peak Loop from Stanford Avenue Staging Area", "loop", 9817)
OAB = ("Mission Peak via Hidden Valley Trail", "out-and-back", 10139)


@pytest.fixture(scope="module")
def routes() -> dict[str, Route]:
    data = overpass.parse(load_fixture("mission-peak", "overpass.json"))
    out = {}
    for name, kind, target in (LOOP, OAB):
        g = graph.main_component(graph.build_graph(data, parse_trail_name(name).all_names))
        start, _ = graph.snap(g, TRAILHEAD)
        anchor, _ = graph.snap(g, SUMMIT)
        out[kind] = graph.rank(graph.candidates(g, start, target, kind, anchors=[anchor]))[0]
    return out


def _raw(kind: str) -> bytes:
    return (FIXTURES / "mission-peak" / f"brouter_{kind}.json").read_bytes()


def _client(config: Config, handler) -> HttpClient:
    return HttpClient(config, transport=httpx.MockTransport(handler), sleep=lambda s: None)


def test_resample_spacing_and_ends() -> None:
    straight = [(37.5, -121.9), (37.5, -121.895), (37.5, -121.89)]  # ~883 m, two segments
    gaps = [geo.haversine(p, q) for p, q in itertools.pairwise(geo.resample(straight, 100))]
    assert all(g == pytest.approx(100, abs=0.5) for g in gaps[:-1]) and gaps[-1] <= 100.5
    bent = [(37.5, -121.9), (37.5, -121.89), (37.51, -121.89)]
    pts = geo.resample(bent, 100)
    assert pts[0] == bent[0] and pts[-1] == bent[-1]
    # resampling cuts the corner slightly
    assert geo.path_length(pts) == pytest.approx(geo.path_length(bent), rel=0.01)


def test_waypoints_spacing_capped(routes: dict[str, Route]) -> None:
    pts = routes["loop"].points
    wps = brouter.waypoints(pts)
    assert wps[0] == pts[0] and wps[-1] == pts[-1]
    assert 20 <= len(wps) <= 30  # ~9.7 km at 400 m
    interior = wps[1:-1]
    mids = {geo.interpolate(p, q, 0.5) for p, q in itertools.pairwise(pts)}
    assert all(w in mids for w in interior)  # loop has no turnaround: never on a node
    long = brouter.waypoints(pts, spacing=10)  # would be ~970; capped
    assert len(long) <= brouter.MAX_WAYPOINTS


def test_waypoints_keep_turnaround(routes: dict[str, Route]) -> None:
    wps = brouter.waypoints(routes["out-and-back"].points)
    assert min(geo.haversine(w, SUMMIT) for w in wps) < 20


def test_request_params(routes: dict[str, Route]) -> None:
    p = brouter.request_params(routes["out-and-back"].points, "hiking-mountain")
    assert p["profile"] == "hiking-mountain" and p["format"] == "geojson"
    lon, lat = (float(x) for x in p["lonlats"].split("|")[0].split(","))
    assert geo.haversine((lat, lon), TRAILHEAD) < 50


def test_parse_fixture() -> None:
    t = brouter.parse(_raw("loop"))
    assert t.source == "brouter" and t.has_elevation
    assert t.ascend == pytest.approx(654, rel=0.05)  # AllTrails gain
    assert t.length == pytest.approx(9817, rel=0.03)


@pytest.mark.parametrize("kind", ["loop", "out-and-back"])
def test_render_uses_brouter(config: Config, routes: dict[str, Route], kind: str) -> None:
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(parse_qs(req.url.query.decode()))
        return httpx.Response(200, content=_raw(kind))

    with _client(config, handler) as client:
        track = brouter.render(client, routes[kind])
    assert seen["profile"] == [config.brouter_profile]
    assert track.source == "brouter" and not track.warnings
    assert track.deviation is not None and track.deviation < brouter.MAX_DEVIATION_M


def test_render_falls_back_when_brouter_down(config: Config, routes: dict[str, Route]) -> None:
    with _client(config, lambda req: httpx.Response(503)) as client:
        track = brouter.render(client, routes["loop"])
    assert track.source == "graph" and not track.has_elevation and track.ascend is None
    assert track.points == routes["loop"].points
    assert "BRouter failed" in track.warnings[0] and "gain unvalidated" in track.warnings[0]


def test_render_falls_back_on_garbage(config: Config, routes: dict[str, Route]) -> None:
    with _client(config, lambda req: httpx.Response(200, text="<html>")) as client:
        track = brouter.render(client, routes["loop"])
    assert track.source == "graph" and "unexpected response" in track.warnings[0]


def test_render_falls_back_when_track_strays(config: Config, routes: dict[str, Route]) -> None:
    # The loop descends Horse Heaven; the out-and-back route never goes there.
    with _client(config, lambda req: httpx.Response(200, content=_raw("loop"))) as client:
        track = brouter.render(client, routes["out-and-back"])
    assert track.source == "graph" and track.deviation > brouter.MAX_DEVIATION_M
    assert "strays" in track.warnings[0]


def test_smooth_to_gain_removes_jitter_keeps_climb() -> None:
    from gpxflow.geo import elevation_gain, smooth_to_gain

    pts = [(37.0 + i * 0.0003, -122.0) for i in range(200)]  # ~33 m apart
    climb = [100 + i for i in range(200)]  # 199 m steady climb
    noisy = [e + (8 if i % 2 else -8) for i, e in enumerate(climb)]
    out = smooth_to_gain(pts, noisy, 210)
    assert elevation_gain(noisy, 0) > 1000
    assert 190 <= elevation_gain(out, 0) <= 210
    assert max(out) > 280 and min(out) < 115


def test_smooth_to_gain_leaves_clean_profile() -> None:
    from gpxflow.geo import smooth_to_gain

    pts = [(37.0 + i * 0.0003, -122.0) for i in range(5)]
    assert smooth_to_gain(pts, [1, 2, 3, 4, 5], 10) == [1, 2, 3, 4, 5]
