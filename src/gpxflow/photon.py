"""Photon place search (komoot's OSM geocoder): finds parks by their everyday name."""

from __future__ import annotations

import json
from typing import Any

from gpxflow.http import HttpClient

POINT_PAD_DEG = 0.01  # a result with no extent gets a box about 2 km across


def parse(payload: dict[str, Any]) -> list[dict[str, Any]]:
    places: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for f in payload.get("features", []):
        props = f.get("properties", {})
        lon, lat = f["geometry"]["coordinates"]
        name = props.get("name") or ""
        where = ", ".join(
            x for x in (props.get("county"), props.get("state"), props.get("country")) if x
        )
        # A park is often mapped twice (boundary and reserve) under one name.
        if not name or (name, where) in seen:
            continue
        seen.add((name, where))
        if "extent" in props:
            w, n, e, s = props["extent"]
        else:
            s, w, n, e = (
                lat - POINT_PAD_DEG,
                lon - POINT_PAD_DEG,
                lat + POINT_PAD_DEG,
                lon + POINT_PAD_DEG,
            )
        places.append(
            {
                "name": name,
                "where": where,
                "lat": lat,
                "lon": lon,
                "bbox": [s, w, n, e],
                "type": props.get("osm_value", ""),
                "key": props.get("osm_key", ""),
            }
        )
    return places


def search(
    client: HttpClient, query: str, near: tuple[float, float] | None = None, limit: int = 8
) -> list[dict[str, Any]]:
    params = {"q": query, "limit": str(limit)}
    if near:
        params |= {"lat": f"{near[0]:.4f}", "lon": f"{near[1]:.4f}"}
    return parse(json.loads(client.get(f"{client.config.photon_url}/api/", params=params)))
