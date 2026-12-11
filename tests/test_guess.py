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


def _client(config: Config) -> HttpClient:
    def handle(request: httpx.Request) -> httpx.Response:
        fixture = "trailheads.json" if b"lots" in request.content else "named_trails.json"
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


def test_name_and_view_fill_start_type_and_length(config: Config) -> None:
    with _client(config) as client:
        f = guess.fill(client, "Redwood Trail", VIEW, None, "auto", None)
    assert f.start_name == "Day Use Parking" and f.route_type == "loop"
    assert f.segment_names == ["Redwood Loop Trail", "Redwood Trail"] and f.fit_length
    assert f.trail_m <= f.length < f.trail_m + 100  # the parking is a short walk away


def test_given_values_are_kept(config: Config) -> None:
    with _client(config) as client:
        f = guess.fill(client, "Redwood Trail", VIEW, (37.17, -122.22), "out-and-back", 2000)
    assert f.start is None and f.route_type is None and f.length is None
    assert not f.segment_names


def test_unknown_trail_says_move_the_map(config: Config) -> None:
    with _client(config) as client, pytest.raises(PlanError, match="Move the map"):
        guess.fill(client, "Half Dome Trail", VIEW, None, "auto", None)
