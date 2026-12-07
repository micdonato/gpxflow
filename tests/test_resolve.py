from __future__ import annotations

import pytest
from conftest import load_fixture

from gpxflow import nominatim, overpass
from gpxflow.match import normalize, parse_trail_name, similarity
from gpxflow.resolve import rank_pois


@pytest.mark.parametrize(
    ("name", "parts", "trailhead", "vias"),
    [
        (
            "Mission Peak Loop from Stanford Avenue Staging Area",
            ["Mission Peak"],
            "Stanford Avenue Staging Area",
            [],
        ),
        ("Mission Peak via Hidden Valley Trail", ["Mission Peak"], None, ["Hidden Valley Trail"]),
        ("Eagle Peak, Mount Diablo and Back Creek Loop", ["Eagle Peak", "Mount Diablo",
                                                         "Back Creek"], None, []),
        ("Tony Look Trail to Stevens Creek Reservoir", ["Tony Look Trail",
                                                        "Stevens Creek Reservoir"], None, []),
    ],
)  # fmt: skip
def test_parse_trail_name(name: str, parts: list[str], trailhead: str | None, vias: list[str]):
    hints = parse_trail_name(name)
    assert hints.parts == parts
    assert hints.trailhead == trailhead
    assert hints.vias == vias


def test_similarity() -> None:
    assert normalize("Mt. Diablo Trl") == "mount diablo trail"
    assert similarity("Hidden Valley Trail", "Hidden Valley Trl") == 100
    assert similarity("Peak Trail", "Mission Peak") < 80  # subset only, demoted
    assert similarity("Trail", "Loop") == 0  # nothing significant to compare
    assert similarity("Lover's Leap", "Lovers Leap Trail") == 100


def test_rank_pois_on_recorded_area() -> None:
    data = overpass.parse(load_fixture("mission-peak", "overpass_named.json"))
    th = rank_pois("Stanford Avenue Staging Area", data, kind="trailhead")
    assert th[0].name.startswith("Stanford Avenue Staging Area")
    peaks = sorted(
        rank_pois("Mission Peak", data, kind="peak", max_ele=767), key=lambda c: -c.score
    )
    assert peaks[0].kind == "peak"
    assert peaks[0].ele == pytest.approx(761)


def test_nominatim_parse() -> None:
    places = nominatim.parse(load_fixture("mission-peak", "nominatim.json"))
    s, w, n, e = places[0].bbox
    assert s < places[0].lat < n and w < places[0].lon < e


def test_overpass_parse_network() -> None:
    data = overpass.parse(load_fixture("mission-peak", "overpass.json"))
    assert len(data.ways) > 100
    assert any("Ohlone" in r.name for r in data.relations.values())
    assert all(overpass.is_walkable(w.tags) for w in data.ways.values())
    assert not overpass.is_walkable({"highway": "path", "access": "private"})
    assert overpass.is_walkable({"highway": "path", "access": "no", "foot": "designated"})


def _place(name: str, lat: float, lon: float, half: float = 0.001, kind: str = "peak") -> dict:
    bb = [lat - half, lat + half, lon - half, lon + half]
    return {"display_name": name, "lat": lat, "lon": lon, "boundingbox": [str(x) for x in bb],
            "osm_type": "node", "osm_id": 1, "class": "natural", "type": kind}  # fmt: skip


def test_resolve_keeps_nominatim_hits_inside_padded_area(config) -> None:
    import httpx

    from gpxflow.http import HttpClient
    from gpxflow.resolve import resolve

    park = _place("Black Mountain Open Space Park", 32.9926, -117.1162, kind="park")
    hits = [_place("Black Mountain", 32.9817, -117.1164), _place("Black Mountain", 38.7, -105.7)]

    def handle(request: httpx.Request) -> httpx.Response:
        if "interpreter" in str(request.url):
            return httpx.Response(200, json={"elements": []})
        q = request.url.params["q"]
        return httpx.Response(200, json=[park] if q.startswith("Black Mountain Open") else hits)

    transport = httpx.MockTransport(handle)
    with HttpClient(config, transport=transport, sleep=lambda s: None) as client:
        cands = resolve(client, "Black Mountain", area="Black Mountain Open Space", kind="peak")
    # the summit is 1.2 km outside the park's own box: padding keeps it, Colorado is dropped
    assert [(c.lat, c.lon) for c in cands] == [(32.9817, -117.1164)]
