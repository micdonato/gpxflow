from __future__ import annotations

import http.client
import json
import socket
from collections.abc import Iterator

import httpx
import pytest
from conftest import FIXTURES

from gpxflow import planner, server
from gpxflow.config import Config
from gpxflow.http import HttpClient

MP = FIXTURES / "mission-peak"
MW = FIXTURES / "muir-woods"
# Taken before conftest's offline guard replaces them; the tests reopen loopback only.
_connect = socket.socket.connect
_create_connection = socket.create_connection
LOOP = {
    "name": "Mission Peak Loop from Stanford Avenue Staging Area",
    "start": [37.50434, -121.90866],
    "route_type": "loop",
    "length": 9817,
    "gain": 654,
    "max_ele": 767,
}


def _handle(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "interpreter" in url and b"lots" in request.content:
        return httpx.Response(200, content=(MW / "trailheads.json").read_bytes())
    if "photon" in url:
        return httpx.Response(200, content=(MW / "photon.json").read_bytes())
    if "interpreter" in url:
        return httpx.Response(200, content=(MP / "overpass.json").read_bytes())
    if "brouter" in url:
        return httpx.Response(200, content=(MP / "brouter_loop.json").read_bytes())
    return httpx.Response(500)


@pytest.fixture
def srv(monkeypatch: pytest.MonkeyPatch, config: Config) -> Iterator[server.GpxflowServer]:
    def loopback_only(sock: socket.socket, address: object) -> None:
        assert isinstance(address, tuple) and address[0] == server.HOST
        _connect(sock, address)

    def create_loopback(address: tuple[str, int], *args: object, **kwargs: object) -> socket.socket:
        assert address[0] == server.HOST
        return _create_connection(address, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    monkeypatch.setattr(socket, "create_connection", create_loopback)
    monkeypatch.setattr(
        server,
        "HttpClient",
        lambda cfg: HttpClient(cfg, transport=httpx.MockTransport(_handle), sleep=lambda s: None),
    )
    s = server.start(config, port=0)
    yield s
    s.shutdown()
    s.server_close()


def _call(
    s: server.GpxflowServer, method: str, path: str, body: object = None, **headers: str
) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection(server.HOST, s.server_address[1], timeout=30)
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        headers.setdefault("Content-Type", "application/json")
    conn.request(method, path, body=data, headers=headers)
    r = conn.getresponse()
    out = r.status, r.read()
    conn.close()
    return out


def test_page_and_leaflet_are_served(srv: server.GpxflowServer) -> None:
    status, body = _call(srv, "GET", "/")
    assert status == 200 and b"/api/build" in body
    assert _call(srv, "GET", "/leaflet.js")[0] == 200
    assert _call(srv, "GET", "/nope")[0] == 404


def test_build_returns_track_summary_and_gpx(srv: server.GpxflowServer) -> None:
    body = {**LOOP, "segment_names": ["Peak Trail"]}
    status, raw = _call(srv, "POST", "/api/build", body)
    assert status == 200, raw
    doc = json.loads(raw)
    assert doc["summary"]["validation"]["ok"] and doc["summary"]["source"] == "brouter"
    assert len(doc["track"]) > 100 and len(doc["track"][0]) == 3
    assert doc["named"]["Peak Trail"] and doc["gpx"].startswith("<?xml")
    assert doc["filename"].endswith(".gpx")
    assert doc["gpx_reversed"] != doc["gpx"] and doc["reverse_warnings"] == []


def test_foreign_host_is_refused(srv: server.GpxflowServer) -> None:
    assert _call(srv, "GET", "/", Host="evil.example:80")[0] == 403
    assert _call(srv, "POST", "/api/build", LOOP, Host="evil.example:80")[0] == 403


def test_build_needs_json(srv: server.GpxflowServer) -> None:
    assert _call(srv, "POST", "/api/build", LOOP, **{"Content-Type": "text/plain"})[0] == 415


def test_bad_request_says_what_is_wrong(srv: server.GpxflowServer) -> None:
    status, raw = _call(srv, "POST", "/api/build", {**LOOP, "start": "here"})
    assert status == 400 and "start" in json.loads(raw)["error"]
    assert _call(srv, "GET", "/api/places?q=")[0] == 400
    no_start = {k: v for k, v in LOOP.items() if k != "start"}
    status, raw = _call(srv, "POST", "/api/build", no_start)
    assert status == 400 and "Move the map" in json.loads(raw)["error"]
    assert _call(srv, "GET", "/api/trailheads?bbox=1,2,3")[0] == 400
    status, raw = _call(srv, "GET", "/api/trailheads?bbox=37,-123,38,-122")
    assert status == 400 and "Zoom in" in json.loads(raw)["error"]


def test_places_move_the_map(srv: server.GpxflowServer) -> None:
    status, raw = _call(srv, "GET", "/api/places?q=Muir+Woods&near=37.8,-122.4")
    found = json.loads(raw)
    park = found[0]
    assert status == 200 and park["name"] == "Muir Woods National Monument"
    assert park["where"].endswith("California, United States")
    s, w, n, e = park["bbox"]
    assert s < 37.8928 < n and w < -122.57248 < e  # the visitor centre is in view
    # Mapped twice (national park and nature reserve): listed once.
    assert [p["name"] for p in found].count("Muir Woods National Monument") == 1
    # A place without an extent still gets a box to zoom to.
    assert all(p["bbox"][0] < p["lat"] < p["bbox"][2] for p in found)


def test_trailheads_in_view_named_first(srv: server.GpxflowServer) -> None:
    status, raw = _call(srv, "GET", "/api/trailheads?bbox=37.88,-122.60,37.91,-122.56")
    found = json.loads(raw)
    assert status == 200
    assert found[0]["name"] == "Muir Woods National Monument Visitor Center"
    assert found[0]["kind"] == "Visitor centre"
    kinds = [c["kind"] for c in found]
    # The unnamed ranger station sits inside the visitor centre: one place, listed once.
    assert "Ranger station" not in kinds and kinds.count("Trail parking") == 6


def test_request_from_json() -> None:
    req = server.request_from_json(
        {**LOOP, "gain": "", "segment_names": [" A ", ""], "require_segments": True}
    )
    assert req.target_gain is None and req.segment_names == ["A"] and req.require_segments
    with pytest.raises(server.BadRequest, match="name"):
        server.request_from_json({**LOOP, "name": " "})
    with pytest.raises(server.BadRequest, match="length"):
        server.request_from_json({**LOOP, "length": None})
    with pytest.raises(planner.PlanError):
        server.request_from_json({**LOOP, "route_type": "point-to-point"})


def test_busy_port_falls_back_to_a_free_one(srv: server.GpxflowServer, config: Config) -> None:
    other = server.GpxflowServer(config, srv.server_address[1])
    assert other.server_address[1] != srv.server_address[1]
    other.server_close()


def test_warnings_name_the_pages_controls_not_cli_flags() -> None:
    cli = (
        "the named trails don't make a loop on their own, so the route comes back along them "
        "the way it went. AllTrails' route likely uses a trail it doesn't name: check its map "
        "and add that trail with --segment-name"
    )
    assert server.page_text(cli).endswith("add that trail to Named trails")
    forced = server.page_text("to force it, rerun with its trails as --segment-name (in order) "
                              "--require-segments")  # fmt: skip
    assert "--" not in forced and '"Walk every named trail"' in forced
    assert "--" not in server.page_text("--fit-length needs --require-segments and a loop")


def test_a_name_listing_several_trails_needs_the_alltrails_length() -> None:
    body = {"name": "Dool Trail and Johansen Road and Gazos Creek Road Loop",
            "route_type": "auto", "view": [37.16, -122.24, 37.185, -122.2]}  # fmt: skip
    with pytest.raises(server.BadRequest, match="length"):
        server.build(None, body)  # type: ignore[arg-type]  # refused before any call


def test_prefill_fragment_carries_the_options_in_metres() -> None:
    from urllib.parse import parse_qs

    frag = server.prefill_fragment(
        "Dool Trail, Johansen Road and Gazos Creek Road Loop", place="Big Basin",
        route_type="loop", length=18396.0, gain=570.0, start=(37.1, -122.2),
        segments=["Dool Trail", "Johansen Road"], require=True,
    )  # fmt: skip
    q = parse_qs(frag)
    assert q["name"] == ["Dool Trail, Johansen Road and Gazos Creek Road Loop"]
    assert q["length"] == ["18396"] and q["gain"] == ["570"] and q["type"] == ["loop"]
    assert q["start"] == ["37.100000,-122.200000"] and q["place"] == ["Big Basin"]
    assert q["segment"] == ["Dool Trail", "Johansen Road"]
    assert q["require"] == ["1"] and "fit" not in q and "max_ele" not in q


def test_open_reuses_a_running_page(
    srv: server.GpxflowServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_spawn(*args: object, **kwargs: object) -> None:
        raise AssertionError("started a second server")

    monkeypatch.setattr(server.subprocess, "Popen", no_spawn)
    port = srv.server_address[1]
    assert server.running(port)
    assert server.ensure_running(port) == f"http://{server.HOST}:{port}/"


def test_running_is_false_where_nothing_listens(srv: server.GpxflowServer) -> None:
    assert not server.running(server._free_port(0))


def test_open_prints_the_filled_link(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    from gpxflow import cli

    monkeypatch.setattr(server, "ensure_running", lambda port, config: "http://127.0.0.1:9/")
    args = ["open", "--name", "Redwood Trail", "--area", "Big Basin", "--length", "1046",
            "--type", "loop", "--no-browser"]  # fmt: skip
    assert cli.main(args) == 0
    assert capsys.readouterr().out.strip() == (
        "http://127.0.0.1:9/#name=Redwood+Trail&place=Big+Basin&type=loop&length=1046"
    )


def test_a_length_the_page_left_out_is_never_matched(monkeypatch: pytest.MonkeyPatch) -> None:
    # Upper Rogue Valley Trail, no length: the whole-trail stand-in only ranks candidates,
    # so a route 13% longer than it must not warn that it strays.
    from gpxflow import guess

    seen: list[planner.Request] = []
    filled = guess.Filled(start=(37.33, -122.09), route_type="out-and-back", length=4820.0)
    monkeypatch.setattr(guess, "fill", lambda *a, **k: (filled, None))
    monkeypatch.setattr(server, "run_build", lambda c, req, d: seen.append(req) or {})
    body = {
        "name": "Upper Rogue Valley Trail",
        "route_type": "auto",
        "view": [37.3, -122.1, 37.4, -122.0],
    }
    server.build(None, dict(body))  # type: ignore[arg-type]
    server.build(None, {**body, "length": 5000})  # type: ignore[arg-type]
    assert [r.length_guessed for r in seen] == [True, False]


def test_excluded_trails_are_never_routed_on() -> None:
    # Upper Rogue Valley Trail meets Rogue Valley Trail; excluding the second drops its ways,
    # and of a route relation, its members. The shared download is left alone.
    from gpxflow.overpass import OsmData, Relation, Way

    def way(i: int, name: str) -> Way:
        return Way(i, [i, i + 100], [(37.3, -122.1), (37.31, -122.1)], {"name": name})

    data = OsmData(
        ways={
            1: way(1, "Upper Rogue Valley Trail"),
            2: way(2, "Rogue Valley Trail"),
            3: way(3, ""),
        },
        relations={9: Relation(9, [3], {"name": "Bay Area Ridge Trail"})},
    )
    warnings: list[str] = []
    kept = planner.exclude(
        data, ["Rogue Valley Trail", "Bay Area Ridge Trail", "Nowhere Trail"], warnings
    )
    assert set(kept.ways) == {1} and set(data.ways) == {1, 2, 3}
    assert warnings == ["no trail called Nowhere Trail here to exclude; ignored"]
    assert server.request_from_json({**LOOP, "exclude_names": ["X"]}).exclude_names == ["X"]
    assert "exclude=X" in server.prefill_fragment("Y", exclude=["X"])


def test_a_trail_both_named_and_excluded_is_refused() -> None:
    with pytest.raises(planner.PlanError, match="both"):
        server.request_from_json(
            {**LOOP, "segment_names": ["A Trail"], "exclude_names": ["a trail"]}
        )
    assert "Named trails and Exclude these trails" in server.page_text(
        "a trail: in both --segment-name and --exclude"
    )
