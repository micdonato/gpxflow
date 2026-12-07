"""GPX 1.1 output for Organic Maps: one track plus waypoints (shown there as bookmarks)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import gpxpy.gpx

from gpxflow.brouter import Track
from gpxflow.geo import LatLon

CREATOR = "gpxflow"
OSM_COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"
ODBL_URL = "https://opendatacommons.org/licenses/odbl/"


@dataclass
class Waypoint:
    point: LatLon
    name: str
    kind: str = ""  # e.g. "trailhead", "peak"; written as <type>
    elevation: float | None = None


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "route"


def build(name: str, track: Track, waypoints: list[Waypoint], description: str = "") -> str:
    doc = gpxpy.gpx.GPX()
    doc.creator = CREATOR
    doc.name = name
    doc.description = description or None
    doc.link = OSM_COPYRIGHT_URL
    doc.link_text = "Map data © OpenStreetMap contributors"
    doc.copyright_author = "OpenStreetMap contributors"
    doc.copyright_license = ODBL_URL

    for wp in waypoints:
        doc.waypoints.append(
            gpxpy.gpx.GPXWaypoint(
                latitude=round(wp.point[0], 7),
                longitude=round(wp.point[1], 7),
                elevation=wp.elevation,
                name=wp.name,
                type=wp.kind or None,
            )
        )

    trk = gpxpy.gpx.GPXTrack(name=name)
    seg = gpxpy.gpx.GPXTrackSegment()
    for (lat, lon), ele in zip(track.points, track.elevations, strict=True):
        seg.points.append(
            gpxpy.gpx.GPXTrackPoint(latitude=round(lat, 7), longitude=round(lon, 7), elevation=ele)
        )
    trk.segments.append(seg)
    doc.tracks.append(trk)
    return doc.to_xml(version="1.1")


def write(directory: Path, name: str, xml: str) -> Path:
    path = directory / f"{slugify(name)}.gpx"
    path.write_text(xml, encoding="utf-8")
    return path
