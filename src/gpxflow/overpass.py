"""Overpass API: fetch walkable ways, hiking route relations and POIs; parse into models."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from gpxflow.geo import LatLon, haversine
from gpxflow.http import HttpClient

TRAIL_HIGHWAYS = ("path", "footway", "track", "bridleway", "steps", "pedestrian", "cycleway")
# Roads are penalised in routing. Park roads (service, fire roads) link trails anywhere in a park,
# so they come from the whole area; town streets only near the start, to reach the trail from
# parking, else a park near town pulls in the whole street grid.
PARK_ROAD_HIGHWAYS = ("service", "unclassified")
TOWN_ROAD_HIGHWAYS = ("residential", "living_street")
ROAD_HIGHWAYS = PARK_ROAD_HIGHWAYS + TOWN_ROAD_HIGHWAYS
ROAD_RADIUS_M = 1500
PARKING_NEAR_TRAIL_M = 100
# Unnamed lots too: a hike can start at one (Muir Woods' main lots have no name in OSM).
PUBLIC_PARKING = '[amenity="parking"][access!~"^(private|no|customers)$"]'
URBAN_FOOTWAYS = "^(sidewalk|crossing|traffic_island|access_aisle)$"
POI_FILTERS = (
    '[natural~"^(peak|volcano|saddle|spring)$"]',
    '[waterway~"^(waterfall)$"]',
    '[tourism~"^(viewpoint|alpine_hut|wilderness_hut)$"]',
    '[tourism="information"][information~"^(office|visitor_centre)$"][name]',
    '[highway="trailhead"]',
    '[amenity~"^(parking|shelter)$"][name]',
    '[natural="water"][name]',
)


@dataclass
class Way:
    id: int
    nodes: list[int]
    geometry: list[LatLon]
    tags: dict[str, str]

    @property
    def name(self) -> str:
        return self.tags.get("name", "")


@dataclass
class Relation:
    id: int
    way_ids: list[int]
    tags: dict[str, str]

    @property
    def name(self) -> str:
        return self.tags.get("name", "")


@dataclass
class Poi:
    osm_type: str
    id: int
    lat: float
    lon: float
    tags: dict[str, str]

    @property
    def name(self) -> str:
        return self.tags.get("name", "")

    @property
    def ele(self) -> float | None:
        raw = self.tags.get("ele", "").replace("m", "").replace(",", ".").strip()
        try:
            return float(raw)
        except ValueError:
            return None

    @property
    def kind(self) -> str:
        t = self.tags
        for key in ("natural", "waterway", "tourism", "highway", "amenity", "route"):
            if key in t:
                return t[key]
        return "poi"

    @property
    def latlon(self) -> LatLon:
        return (self.lat, self.lon)


@dataclass
class OsmData:
    ways: dict[int, Way] = field(default_factory=dict)
    relations: dict[int, Relation] = field(default_factory=dict)
    pois: list[Poi] = field(default_factory=list)
    closed: dict[int, Way] = field(default_factory=dict)  # named, not walkable: never routed


def _highway_regex(include_roads: bool) -> str:
    values = TRAIL_HIGHWAYS + (ROAD_HIGHWAYS if include_roads else ())
    return "^(" + "|".join(values) + ")$"


def network_query(center: LatLon, radius_m: float, road_radius_m: float = ROAD_RADIUS_M) -> str:
    """Trails and park roads within radius_m; town streets only within road_radius_m."""
    lat, lon = center
    around = f"(around:{int(radius_m)},{lat:.6f},{lon:.6f})"
    near = f"(around:{int(min(road_radius_m, radius_m))},{lat:.6f},{lon:.6f})"
    park_roads = "^(" + "|".join(PARK_ROAD_HIGHWAYS) + ")$"
    town_roads = "^(" + "|".join(TOWN_ROAD_HIGHWAYS) + ")$"
    pois = "\n".join(f"  nwr{around}{f};" for f in (*POI_FILTERS, PUBLIC_PARKING))
    return f"""[out:json][timeout:120];
(
  way{around}[highway~"{_highway_regex(False)}"][footway!~"{URBAN_FOOTWAYS}"];
  way{around}[highway~"{park_roads}"];
  way{near}[highway~"{town_roads}"];
)->.w;
.w out body geom;
rel(bw.w)[route~"^(hiking|foot|walking)$"];
out body;
(
{pois}
);
out center tags;
"""


def named_features_query(bbox: tuple[float, float, float, float]) -> str:
    s, w, n, e = bbox
    box = f"({s:.6f},{w:.6f},{n:.6f},{e:.6f})"
    pois = "\n".join(f"  nwr{box}{f}[name];" for f in POI_FILTERS)
    return f"""[out:json][timeout:120];
(
{pois}
  way{box}[highway~"{_highway_regex(False)}"][name];
  rel{box}[route~"^(hiking|foot|walking)$"][name];
);
out center tags;
"""


def trailheads_query(bbox: tuple[float, float, float, float]) -> str:
    """Places to start a hike in a box: trailheads, visitor centres, and parking by a trail."""
    s, w, n, e = bbox
    box = f"({s:.6f},{w:.6f},{n:.6f},{e:.6f})"
    return f"""[out:json][timeout:60];
(
  nwr{box}[highway="trailhead"];
  nwr{box}[amenity="ranger_station"];
  nwr{box}[tourism="information"][information~"^(office|visitor_centre)$"];
)->.heads;
(
  way{box}[highway~"^(path|bridleway)$"];
  way{box}[highway~"^(footway|track)$"][name];
)->.trails;
nwr{box}{PUBLIC_PARKING}(around.trails:{PARKING_NEAR_TRAIL_M})->.lots;
(.heads; .lots;);
out center tags;
"""


def check_payload(raw: bytes) -> str | None:
    """Overpass sometimes answers 200 with an HTML error page or a JSON 'remark'."""
    try:
        payload = json.loads(raw)
    except ValueError:
        return f"Overpass returned non-JSON: {raw[:120]!r}"
    remark = payload.get("remark", "")
    if "error" in remark.lower():
        return f"Overpass error: {remark}"
    return None


def fetch(client: HttpClient, query: str) -> dict[str, Any]:
    raw = client.post(client.config.overpass_url, {"data": query}, validate=check_payload)
    return json.loads(raw)


def is_walkable(tags: dict[str, str]) -> bool:
    foot = tags.get("foot", "")
    if foot == "no":
        return False
    if tags.get("access") in {"no", "private"} and foot not in {"yes", "designated", "permissive"}:
        return False
    return tags.get("area") != "yes"


def parse(payload: dict[str, Any]) -> OsmData:
    data = OsmData()
    for el in payload.get("elements", []):
        etype, tags = el["type"], el.get("tags", {})
        if "center" in el or etype == "node":
            lat = el.get("lat", el.get("center", {}).get("lat"))
            lon = el.get("lon", el.get("center", {}).get("lon"))
            if lat is not None and lon is not None and tags:
                data.pois.append(Poi(etype, el["id"], lat, lon, tags))
        elif etype == "way" and "geometry" in el:
            geom = [(p["lat"], p["lon"]) for p in el["geometry"] if p]
            if is_walkable(tags):
                data.ways[el["id"]] = Way(el["id"], el["nodes"], geom, tags)
            elif tags.get("name"):  # kept to say where a closed trail is, and that it's closed
                data.closed[el["id"]] = Way(el["id"], el["nodes"], geom, tags)
        elif etype == "relation":
            way_ids = [m["ref"] for m in el.get("members", []) if m["type"] == "way"]
            data.relations[el["id"]] = Relation(el["id"], way_ids, tags)
    return data


# A serve session tries option after option on one trail, and Overpass is the slow part: a
# download that already covers the area asked for is reused instead of asked for again.
KEEP_NETWORKS = 4
_networks: list[tuple[LatLon, float, OsmData]] = []  # (centre, radius, data), newest last


def network(client: HttpClient, center: LatLon, radius_m: float) -> OsmData:
    """The walkable network within radius_m of center, from memory when a download covers it."""
    for c, r, data in reversed(_networks):
        if haversine(center, c) + radius_m <= r:
            return data
    data = parse(fetch(client, network_query(center, radius_m)))
    _networks.append((center, radius_m, data))
    del _networks[:-KEEP_NETWORKS]
    return data


def networks_holding(point: LatLon) -> list[OsmData]:
    """Downloads kept in memory whose area holds point, newest first."""
    return [d for c, r, d in reversed(_networks) if haversine(point, c) < r]


def forget_networks() -> None:
    _networks.clear()
