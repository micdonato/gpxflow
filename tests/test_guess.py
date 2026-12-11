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
