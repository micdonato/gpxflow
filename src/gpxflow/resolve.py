"""Resolve a place name (trailhead, peak, lake...) to ranked OSM coordinate candidates."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from gpxflow import nominatim, overpass
from gpxflow.geo import LatLon, bbox_around, haversine
from gpxflow.http import HttpClient
from gpxflow.match import similarity

KINDS: dict[str, set[str]] = {
    "trailhead": {"trailhead", "parking", "information"},
    "peak": {"peak", "volcano", "saddle"},
    "water": {"waterfall", "water", "spring"},
    "path": set(overpass.TRAIL_HIGHWAYS) | {"hiking", "foot", "walking"},
}
MAX_BBOX_DIAGONAL_M = 80_000
AREA_PAD_M = 2_000


@dataclass
class Candidate:
    name: str
    kind: str
    lat: float
    lon: float
    score: float
    source: str
    osm: str
    ele: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def score_poi(query: str, poi: overpass.Poi, kind: str | None, max_ele: float | None) -> float:
    score = similarity(query, poi.name)
    if kind and poi.kind in KINDS.get(kind, set()):
        score += 10
    if max_ele is not None and poi.ele is not None and poi.kind in KINDS["peak"]:
        score -= min(20.0, abs(poi.ele - max_ele) / 10)
    return round(score, 1)


def rank_pois(
    query: str,
    data: overpass.OsmData,
    kind: str | None = None,
    max_ele: float | None = None,
    min_score: float = 50.0,
) -> list[Candidate]:
    out = []
    for poi in data.pois:
        if not poi.name:
            continue
        score = score_poi(query, poi, kind, max_ele)
        if score >= min_score:
            out.append(
                Candidate(
                    name=poi.name,
                    kind=poi.kind,
                    lat=poi.lat,
                    lon=poi.lon,
                    score=score,
                    source="overpass",
                    osm=f"{poi.osm_type}/{poi.id}",
                    ele=poi.ele,
                )
            )
    return out


def dedupe(cands: list[Candidate], within_m: float = 30.0) -> list[Candidate]:
    kept: list[Candidate] = []
    for c in sorted(cands, key=lambda c: -c.score):
        if not any(
            k.name == c.name and haversine((k.lat, k.lon), (c.lat, c.lon)) < within_m for k in kept
        ):
            kept.append(c)
    return kept


def area_bbox(
    client: HttpClient, area: str | None, near: LatLon | None, radius_m: float
) -> tuple[float, float, float, float] | None:
    if near is not None:
        return bbox_around(near, radius_m)
    if area:
        places = nominatim.search(client, area, limit=3)
        if places:
            s, w, n, e = places[0].bbox
            if haversine((s, w), (n, e)) > MAX_BBOX_DIAGONAL_M:
                c = (places[0].lat, places[0].lon)
                return bbox_around(c, MAX_BBOX_DIAGONAL_M / 2.83)
            return pad_bbox(places[0].bbox, AREA_PAD_M)
    return None


def pad_bbox(
    bbox: tuple[float, float, float, float], pad_m: float
) -> tuple[float, float, float, float]:
    """Grow a bbox: an area's OSM outline often leaves out its own summit or trailhead."""
    s, w, n, e = bbox
    ps, pw, pn, pe = bbox_around(((s + n) / 2, (w + e) / 2), pad_m)
    dlat, dlon = (pn - ps) / 2, (pe - pw) / 2
    return s - dlat, w - dlon, n + dlat, e + dlon


def in_bbox(point: LatLon, bbox: tuple[float, float, float, float]) -> bool:
    s, w, n, e = bbox
    return s <= point[0] <= n and w <= point[1] <= e


def resolve(
    client: HttpClient,
    query: str,
    *,
    area: str | None = None,
    near: LatLon | None = None,
    radius_m: float = 15_000,
    kind: str | None = None,
    max_ele: float | None = None,
    limit: int = 8,
) -> list[Candidate]:
    cands: list[Candidate] = []
    bbox = area_bbox(client, area, near, radius_m)
    if bbox is not None:
        payload = overpass.fetch(client, overpass.named_features_query(bbox))
        cands += rank_pois(query, overpass.parse(payload), kind, max_ele)

    text = f"{query}, {area}" if area else query
    for place in nominatim.search(client, text, limit=5):
        if bbox is not None and not in_bbox((place.lat, place.lon), bbox):
            continue  # same name, wrong mountain range
        label = place.name.split(",")[0]
        cands.append(
            Candidate(
                name=label,
                kind=place.type,
                lat=place.lat,
                lon=place.lon,
                score=round(similarity(query, label), 1),
                source="nominatim",
                osm=f"{place.osm_type}/{place.osm_id}",
            )
        )
    return dedupe(cands)[:limit]
