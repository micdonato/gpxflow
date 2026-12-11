from __future__ import annotations

import json
from pathlib import Path

import gpxpy
import httpx
import pytest
from conftest import FIXTURES

from gpxflow import cli, planner
from gpxflow.config import Config
from gpxflow.graph import SegmentUse
from gpxflow.http import HttpClient
from gpxflow.validate import Metric, Validation

MP = FIXTURES / "mission-peak"
TRAILHEAD = "37.50434,-121.90866"
LOOP = ["--name", "Mission Peak Loop from Stanford Avenue Staging Area", "--type", "loop",
        "--length", "9817", "--gain", "654", "--max-ele", "767"]  # fmt: skip
OAB = ["--name", "Mission Peak via Hidden Valley Trail", "--type", "out-and-back",
       "--length", "10139", "--gain", "648", "--anchor-name", "Mission Peak"]  # fmt: skip


def _handler(brouter: str | None):
    def handle(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "interpreter" in url:
            return httpx.Response(200, content=(MP / "overpass.json").read_bytes())
        if "brouter" in url and brouter:
            return httpx.Response(200, content=(MP / f"brouter_{brouter}.json").read_bytes())
        return httpx.Response(500)

    return handle


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, config: Config, tmp_path: Path, capsys):
    def go(args: list[str], brouter: str | None) -> tuple[int, str]:
        def client(_cfg: Config) -> HttpClient:
            transport = httpx.MockTransport(_handler(brouter))
            return HttpClient(config, transport=transport, sleep=lambda s: None)

        monkeypatch.setattr(cli, "HttpClient", client)
        code = cli.main(["build", "--start", TRAILHEAD, "-o", str(tmp_path), *args])
        return code, capsys.readouterr().out

    return go


@pytest.mark.parametrize(("args", "kind"), [(LOOP, "loop"), (OAB, "out-and-back")])
def test_build_end_to_end(run, tmp_path: Path, args: list[str], kind: str) -> None:
    code, out = run([*args, "--json", "--strict"], kind)
    s = json.loads(out)
    assert code == 0 and s["source"] == "brouter" and s["validation"]["ok"]
    assert abs(s["validation"]["length"]["relative"]) < 0.03
    assert abs(s["validation"]["gain"]["relative"]) < 0.10
    assert any(a["kind"] == "peak" for a in s["anchors"])
    assert (s["direction"] is not None) == (kind == "loop")
    doc = gpxpy.parse(Path(s["gpx"]).read_text())
    assert len(doc.tracks[0].segments[0].points) > 100
    assert doc.waypoints[0].name == "Trailhead"
    assert all(p.elevation is not None for p in doc.tracks[0].segments[0].points)


def test_build_falls_back_without_brouter(run) -> None:
    code, out = run([*LOOP, "--strict"], None)
    assert code == 0  # gain unvalidated is a warning, not a miss
    assert "geometry: graph" in out and "gain: n/a" in out
    assert "gain not validated" in out


def test_strict_exits_2_on_miss(run) -> None:
    args = [a if a != "9817" else "14000" for a in LOOP]
    code, out = run([*args, "--strict", "--no-brouter"], None)
    assert code == cli.EXIT_MISS and "MISS" in out


def test_debug_layers(run, tmp_path: Path) -> None:
    code, _ = run([*OAB, "--debug", str(tmp_path / "dbg")], "out-and-back")
    assert code == 0
    names = sorted(p.name for p in (tmp_path / "dbg").iterdir())
    assert names == ["brouter.geojson", "candidates.geojson", "graph.geojson", "ways.geojson"]
    cands = json.loads((tmp_path / "dbg" / "candidates.geojson").read_text())
    assert sum(f["properties"]["chosen"] for f in cands["features"]) == 1


def test_point_to_point_needs_end(run, capsys) -> None:
    code, _ = run(["--name", "X", "--type", "point-to-point", "--length", "5000"], None)
    assert code == cli.EXIT_ERROR


def test_signed_area_orientation() -> None:
    square = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0)]  # (lat, lon): E, N, W = ccw
    assert planner.signed_area(square) > 0
    assert planner.signed_area(square[::-1]) < 0


def test_unused_segment_warns_and_names_the_fix(run) -> None:
    args = [*LOOP, "--segment-name", "Sabercat Creek Trail", "--no-brouter", "--json"]
    code, out = run(args, None)
    assert code == 0
    s = json.loads(out)
    assert s["strayed"] and s["segments"][0]["name"] == "Sabercat Creek Trail"
    assert not s["segments"][0]["used"]
    assert "missing Sabercat Creek Trail" in s["warnings"][0]
    assert "--require-segments" in s["warnings"][0]


def test_max_ele_peak_off_trail_is_dropped_quietly(run) -> None:
    # Monument Peak (776 m) is the closest peak to --max-ele 776 but 526 m from any trail.
    args = [*LOOP[:-1], "776", "--no-brouter", "--json"]
    code, out = run(args, None)
    assert code == 0
    assert not any("off-trail" in w for w in json.loads(out)["warnings"])


def test_require_segments_routes_through_them(run) -> None:
    args = [*OAB, "--segment-name", "Hidden Valley Trail", "--require-segments", "--no-brouter"]
    code, out = run([*args, "--json"], None)
    assert code == 0
    s = json.loads(out)
    assert s["strategy"] == "required segments" and s["require_segments"]
    assert s["segments"][0]["used"]


def test_require_segments_needs_names(run) -> None:
    code, _ = run([*OAB, "--require-segments", "--no-brouter"], None)
    assert code == cli.EXIT_ERROR


def test_fit_length_needs_required_segments_on_a_loop(run) -> None:
    assert run([*LOOP, "--fit-length", "--no-brouter"], None)[0] == cli.EXIT_ERROR
    args = [*OAB, "--segment-name", "Hidden Valley Trail", "--require-segments", "--fit-length"]
    assert run([*args, "--no-brouter"], None)[0] == cli.EXIT_ERROR


def test_required_length_miss_explains_and_offers_fit_length() -> None:
    def stray(actual: float, **kw: object) -> str:
        req = planner.Request(name="T", start=(0.0, 0.0), route_type="loop", target_length=7725,
                              segment_names=["A"], require_segments=True, **kw)  # fmt: skip
        result = Validation(
            Metric("length", actual, 7725, 0.1), Metric("gain", None, None, 0.2), None
        )
        warning = planner.stray_warning(req, result, [SegmentUse("A", 900, 1000)])
        assert warning is not None
        return warning

    assert "Longer" in stray(9171) and "--fit-length" in stray(9171)
    assert "Shorter" in stray(5000)
    assert "try --fit-length" not in stray(9171, fit_length=True)


def test_reverse_flips_the_loop_and_keeps_the_trailhead(run, tmp_path: Path) -> None:
    _, out = run([*LOOP, "--json", "-o", str(tmp_path / "f.gpx")], "loop")
    _, back = run([*LOOP, "--json", "--reverse", "-o", str(tmp_path / "r.gpx")], "loop")
    s, r = json.loads(out), json.loads(back)
    assert r["reverse"] and {s["direction"], r["direction"]} == {"clockwise", "counter-clockwise"}
    assert r["validation"] == s["validation"]  # still compared in AllTrails' direction
    fwd = gpxpy.parse((tmp_path / "f.gpx").read_text())
    rev = gpxpy.parse((tmp_path / "r.gpx").read_text())
    pts = [(p.latitude, p.longitude) for p in fwd.tracks[0].segments[0].points]
    assert [(p.latitude, p.longitude) for p in rev.tracks[0].segments[0].points] == pts[::-1]
    assert rev.waypoints[0].name == fwd.waypoints[0].name
    assert (rev.waypoints[0].latitude, rev.waypoints[0].longitude) == pts[0]


def test_build_without_start_needs_area(capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["build", "--name", "Some Loop", "--type", "loop", "--length", "1000"]
    assert cli.main(argv) == cli.EXIT_ERROR
    assert "--area" in capsys.readouterr().err
