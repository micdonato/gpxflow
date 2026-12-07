"""`build --debug DIR`: GeoJSON layers for eyeballing a plan."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from gpxflow.geo import LatLon
from gpxflow.planner import Plan


def _line(points: list[LatLon], props: dict[str, Any]) -> dict[str, Any]:
    coords = [[lon, lat] for lat, lon in points]
    return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
            "properties": props}  # fmt: skip


def _collection(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": features}


def layers(p: Plan) -> dict[str, dict[str, Any]]:
    ways = [_line(w.geometry, {"id": w.id, **w.tags}) for w in p.data.ways.values()]
    edges = [
        _line([p.graph.nodes[u]["pos"], p.graph.nodes[v]["pos"]],
              {k: d[k] for k in ("way", "name", "highway", "matched", "length", "weight")})
        for u, v, d in p.graph.edges(data=True)
    ]  # fmt: skip
    cands = [
        _line(r.points, {"rank": i, "strategy": r.strategy, "score": round(r.score, 4),
                         "length": round(r.length), "chosen": r is p.route})
        for i, r in enumerate(p.candidates[:10], 1)
    ]  # fmt: skip
    ele = [e for e in p.track.elevations if e is not None]
    track = _line(p.track.points, {"source": p.track.source, "length": round(p.track.length),
                                   "ascend": p.track.ascend, "deviation": p.track.deviation,
                                   "max_ele": max(ele) if ele else None})  # fmt: skip
    return {
        "ways.geojson": _collection(ways),
        "graph.geojson": _collection(edges),
        "candidates.geojson": _collection(cands),
        "brouter.geojson": _collection([track]),
    }


def dump(p: Plan, directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    out = []
    for name, doc in layers(p).items():
        path = directory / name
        path.write_text(json.dumps(doc, separators=(",", ":")))
        out.append(path)
    return out
