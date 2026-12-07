from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import gpxpy
import pytest
from conftest import FIXTURES

from gpxflow import brouter, gpx
from gpxflow.brouter import Track

NS = {"g": "http://www.topografix.com/GPX/1/1"}
TRAILHEAD = gpx.Waypoint((37.50434, -121.90866), "Stanford Avenue Staging Area", "trailhead")
SUMMIT = gpx.Waypoint((37.51255, -121.88091), "Mission Peak", "peak", 761.0)
NAME = "Mission Peak Loop from Stanford Avenue Staging Area"


@pytest.fixture(scope="module")
def track() -> Track:
    return brouter.parse((FIXTURES / "mission-peak" / "brouter_loop.json").read_bytes())


def test_slugify() -> None:
    assert gpx.slugify(NAME) == "mission-peak-loop-from-stanford-avenue-staging-area"
    assert gpx.slugify("Mönchsjoch / Hütte") == "monchsjoch-hutte"
    assert gpx.slugify("!!!") == "route"


def test_xml_shape(track: Track) -> None:
    root = ET.fromstring(gpx.build(NAME, track, [TRAILHEAD, SUMMIT], "loop, clockwise"))
    assert root.tag == f"{{{NS['g']}}}gpx" and root.get("version") == "1.1"
    assert root.get("creator") == "gpxflow"
    meta = root.find("g:metadata", NS)
    assert meta.findtext("g:name", namespaces=NS) == NAME
    assert meta.findtext("g:desc", namespaces=NS) == "loop, clockwise"
    assert meta.find("g:link", NS).get("href") == gpx.OSM_COPYRIGHT_URL
    copyright_ = meta.find("g:copyright", NS)
    assert copyright_.get("author") == "OpenStreetMap contributors"
    assert copyright_.findtext("g:license", namespaces=NS) == gpx.ODBL_URL
    assert [w.findtext("g:name", namespaces=NS) for w in root.findall("g:wpt", NS)] == [
        TRAILHEAD.name,
        SUMMIT.name,
    ]
    assert len(root.findall("g:trk", NS)) == 1
    pts = root.findall("g:trk/g:trkseg/g:trkpt", NS)
    assert len(pts) == len(track.points) and all(p.find("g:ele", NS) is not None for p in pts)


def test_round_trip(track: Track) -> None:
    parsed = gpxpy.parse(gpx.build(NAME, track, [TRAILHEAD, SUMMIT]))
    seg = parsed.tracks[0].segments[0]
    assert len(seg.points) == len(track.points)
    assert seg.length_2d() == pytest.approx(track.length, rel=2e-3)  # gpxpy's own distance
    assert seg.points[10].elevation == track.elevations[10]
    assert parsed.waypoints[1].type == "peak" and parsed.waypoints[1].elevation == 761.0


def test_graph_track_has_no_ele() -> None:
    t = Track([(37.5, -121.9), (37.51, -121.9)], [None, None], 1112.0, None, "graph")
    root = ET.fromstring(gpx.build("x", t, []))
    assert root.find("g:trk/g:trkseg/g:trkpt/g:ele", NS) is None


def test_write(tmp_path: Path, track: Track) -> None:
    path = gpx.write(tmp_path, NAME, gpx.build(NAME, track, []))
    assert path.name == "mission-peak-loop-from-stanford-avenue-staging-area.gpx"
    assert gpxpy.parse(path.read_text()).tracks
