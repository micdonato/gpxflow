"""Nominatim geocoding (area bounding boxes and free-text place search)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from gpxflow.http import HttpClient


@dataclass
class Place:
    name: str
    lat: float
    lon: float
    bbox: tuple[float, float, float, float]  # south, west, north, east
    osm_type: str
    osm_id: int
    category: str
    type: str


def parse(payload: list[dict[str, Any]]) -> list[Place]:
    places = []
    for item in payload:
        s, n, w, e = (float(x) for x in item["boundingbox"])
        places.append(
            Place(
                name=item.get("display_name", ""),
                lat=float(item["lat"]),
                lon=float(item["lon"]),
                bbox=(s, w, n, e),
                osm_type=item.get("osm_type", ""),
                osm_id=int(item.get("osm_id", 0)),
                category=item.get("category", item.get("class", "")),
                type=item.get("type", ""),
            )
        )
    return places


def search(
    client: HttpClient,
    query: str,
    limit: int = 5,
    within: tuple[float, float, float, float] | None = None,
) -> list[Place]:
    """`within` (south, west, north, east) keeps results inside that box."""
    params = {"q": query, "format": "jsonv2", "limit": str(limit)}
    if within:
        s, w, n, e = within
        params |= {"viewbox": f"{w},{n},{e},{s}", "bounded": "1"}
    raw = client.get(f"{client.config.nominatim_url}/search", params=params)
    return parse(json.loads(raw))
