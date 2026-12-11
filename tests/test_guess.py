from __future__ import annotations

import json

import httpx
import pytest
from conftest import FIXTURES

from gpxflow import guess, overpass
from gpxflow.config import Config
from gpxflow.http import HttpClient
from gpxflow.planner import PlanError

BB = FIXTURES / "big-basin"
VIEW = (37.160, -122.240, 37.185, -122.200)


def _client(config: Config, nominatim_finds: bool = True) -> HttpClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if "nominatim" in str(request.url):
            return httpx.Response(
                200, content=(BB / "nominatim.json").read_bytes() if nominatim_finds else b"[]"
            )
        fixture = "network.json" if b"around" in request.content else "named_trails.json"
        return httpx.Response(200, content=(BB / fixture).read_bytes())

    return HttpClient(config, transport=httpx.MockTransport(handle), sleep=lambda s: None)


def test_a_name_split_in_osm_is_one_trail() -> None:
    ways = list(overpass.parse(json.loads((BB / "named_trails.json").read_bytes())).ways.values())
    trail = guess.match_trail("Redwood Trail", ways)
    assert trail is not None
    # AllTrails' "Redwood Trail" is OSM's Redwood Loop Trail plus its short Redwood Trail spur.
    assert trail.names == ["Redwood Loop Trail", "Redwood Trail"]
    assert trail.closed and 1000 < trail.length < 1050
    assert guess.match_trail("Skyline to the Sea Trail", ways) is None


@pytest.mark.parametrize("nominatim_finds", [True, False])
def test_name_and_view_fill_start_type_and_length(config: Config, nominatim_finds: bool) -> None:
    # Nominatim places the trail; when it can't, Overpass's slower name search does.
    with _client(config, nominatim_finds) as client:
        f, data = guess.fill(client, "Redwood Trail", VIEW, None, "auto", None)
    assert data.ways  # handed on to the planner: no second download
    assert f.start_name == "Day Use Parking" and f.route_type == "loop"
    assert f.segment_names == ["Redwood Loop Trail", "Redwood Trail"] and f.fit_length
    assert f.trail_m <= f.length < f.trail_m + 100  # the parking is a short walk away


def test_given_values_are_kept(config: Config) -> None:
    with _client(config) as client:
        f, _ = guess.fill(client, "Redwood Trail", VIEW, (37.17, -122.22), "out-and-back", 2000)
    assert f.start is None and f.route_type is None and f.length is None
    assert not f.segment_names


def test_a_place_to_pass_turns_an_out_and_back_there(config: Config) -> None:
    # Clouds Rest: OSM's trail runs on past the summit to the valley; the hike turns at the top.
    with _client(config) as client:
        f, _ = guess.fill(
            client, "Redwood Trail", VIEW, None, "out-and-back", None, turnaround=True
        )
    assert f.turnaround and not f.segment_names and not f.fit_length  # not walked end to end
    assert f.length < 2 * f.trail_m


def test_unknown_trail_says_move_the_map(config: Config) -> None:
    with _client(config, False) as client, pytest.raises(PlanError, match="Move the map"):
        guess.fill(client, "Half Dome Trail", VIEW, None, "auto", None)


def test_start_goes_by_the_first_trail_the_name_lists() -> None:
    def way(i: int, name: str, lon: float) -> overpass.Way:
        return overpass.Way(i, [i * 10, i * 10 + 1], [(37.17, lon), (37.18, lon)], {"name": name})

    ways = [way(1, "Dool Trail", -122.22), way(2, "Johansen Road", -122.25),
            way(3, "Gazos Creek Road", -122.33)]  # fmt: skip
    name = "Dool Trail and Johansen Road and Gazos Creek Road Loop"
    trail = guess.match_trail(name, ways)
    assert trail is not None and len(trail.names) == 3
    first = guess.lead(trail, name)
    assert first.names == ["Dool Trail"]
    # A lot at Gazos Creek Road's far end touches the trail, but not where AllTrails starts.
    assert first.distance((37.175, -122.33)) > 5000 > first.distance((37.175, -122.221))
    assert guess.lead(trail, "Redwood Trail") is trail


def test_a_rerun_reuses_the_download_that_covers_it(config: Config) -> None:
    calls = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=(BB / "network.json").read_bytes())

    with HttpClient(config, transport=httpx.MockTransport(handle), sleep=lambda s: None) as c:
        wide = overpass.network(c, (37.172, -122.222), 5000)
        assert overpass.network(c, (37.175, -122.222), 3000) is wide  # inside: no call
        overpass.network(c, (37.30, -122.222), 3000)  # elsewhere: asks
    assert len(calls) == 2
    assert overpass.networks_holding((37.173, -122.222))[0] is wide


@pytest.mark.parametrize(
    ("name", "said"),
    [("Dool Trail and Johansen Road and Gazos Creek Road Loop", "loop"),
     ("Mission Peak Out and Back", "out-and-back"), ("Redwood Trail", None)],
)  # fmt: skip
def test_the_name_says_the_route_type(name: str, said: str | None) -> None:
    from gpxflow.match import parse_trail_name

    assert parse_trail_name(name).route_type == said


def _via_park(falls_closed: bool = False) -> overpass.OsmData:
    """Ridge Trail runs 9 km east; Falls Trail leaves it 1 km from its west end, north.
    West and East trailheads sit on Ridge Trail; Upper sits near Falls Trail's top only."""
    ridge = [(37.0, -122.0 + 0.01 * i) for i in range(11)]
    falls = [(37.0 + 0.004 * i, -121.99) for i in range(6)]
    data = overpass.OsmData()
    data.ways[1] = overpass.Way(
        1, list(range(1, 12)), ridge, {"highway": "path", "name": "Ridge Trail"}
    )
    tags = {"highway": "path", "name": "Falls Trail"}
    falls_way = overpass.Way(2, [2, 21, 22, 23, 24, 25], falls, tags)
    (data.closed if falls_closed else data.ways)[2] = falls_way
    for i, (name, lat, lon) in enumerate(
        [("West", 37.0005, -122.0), ("East", 37.0005, -121.9), ("Upper", 37.02, -121.985)]
    ):
        data.pois.append(
            overpass.Poi("node", 100 + i, lat, lon, {"highway": "trailhead", "name": name})
        )
    return data


@pytest.mark.parametrize(
    ("side", "length", "start"),
    [("via", None, "West"), ("first", None, "Upper"), ("auto", None, "West"),
     ("auto", 4000, "West"), ("auto", 2000, "Upper")],
)  # fmt: skip
def test_x_via_y_start(side: str, length: float | None, start: str) -> None:
    (_, name), note = guess.via_start(_via_park(), "Falls Trail via Ridge Trail", side, length)
    assert name == start and note.startswith(f"Start: {start}, ")


def test_via_start_finds_a_closed_trail_and_says_it_is_closed() -> None:
    data = _via_park(falls_closed=True)
    (_, name), _ = guess.via_start(data, "Falls Trail via Ridge Trail", "via", None)
    assert name == "West"
    assert guess.closed_notes("Falls Trail via Ridge Trail", data) == [
        "Falls Trail is closed in OpenStreetMap (no access): routed without it."
    ]


def test_names_without_via_start_as_usual() -> None:
    assert guess.via_start(_via_park(), "Ridge Trail", "auto", None) is None


def test_closed_named_ways_are_kept_aside() -> None:
    shut = {"highway": "path", "name": "Shut", "access": "no"}
    payload = {"elements": [
        {"type": "way", "id": 1, "nodes": [1, 2], "tags": {"highway": "path", "name": "Open"},
         "geometry": [{"lat": 0, "lon": 0}, {"lat": 0, "lon": 1}]},
        {"type": "way", "id": 2, "nodes": [2, 3], "tags": shut,
         "geometry": [{"lat": 0, "lon": 1}, {"lat": 0, "lon": 2}]},
        {"type": "way", "id": 3, "nodes": [3, 4], "tags": {"highway": "path", "access": "no"},
         "geometry": [{"lat": 0, "lon": 2}, {"lat": 0, "lon": 3}]},
    ]}  # fmt: skip
    data = overpass.parse(payload)
    assert list(data.ways) == [1] and list(data.closed) == [2]


def test_an_anchor_behind_closed_trails_says_so() -> None:
    from gpxflow import graph, planner

    data = _via_park(falls_closed=True)
    full = graph.build_graph(data, [])
    top = (37.02, -121.99)
    assert "closed in OpenStreetMap" in planner._unreachable(full, data, top, 1500)
    assert "1500 m off-trail" in planner._unreachable(full, data, (37.2, -121.5), 1500)


def test_find_a_peak_turns_at_the_summit_not_a_lake_of_the_same_name() -> None:
    from gpxflow import planner

    data = _via_park()
    data.pois.append(
        overpass.Poi("node", 200, 37.0, -121.95, {"natural": "water", "name": "Ridge"})
    )
    data.pois.append(overpass.Poi("node", 201, 37.0, -121.91, {"natural": "peak", "name": "Ridge"}))
    req = planner.Request(
        name="Ridge Trail",
        start=(37.0, -122.0),
        route_type="out-and-back",
        target_length=10_000,
        peak_name="Ridge",
    )
    warnings: list[str] = []
    [summit] = planner.find_anchors(data, req, warnings)
    assert (summit.point, summit.kind, warnings) == ((37.0, -121.91), "peak", [])

    req.peak_name = "Falls"
    assert planner.find_anchors(data, req, warnings) == []
    assert warnings == ["no peak named 'Falls' in the OSM data around the start"]
