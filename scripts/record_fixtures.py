"""Record raw service responses into tests/fixtures/<name>/ (run manually; needs network).

    uv run python scripts/record_fixtures.py mission-peak --lat 37.5 --lon -121.9 --radius 4500

Writes overpass.json (network query around the start), and when --resolve is given,
nominatim.json + overpass_named.json for the resolve step.

    uv run python scripts/record_fixtures.py mission-peak brouter --label loop \
        --trail "Mission Peak Loop from Stanford Avenue Staging Area" --type loop --target 9817 \
        --start 37.50434,-121.90866 --anchor 37.51255,-121.88091

plans a route on the recorded overpass.json and writes BRouter's answer to brouter_<label>.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from gpxflow import brouter, graph, overpass
from gpxflow.config import load_config
from gpxflow.http import HttpClient
from gpxflow.match import parse_trail_name

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


def _latlon(text: str) -> tuple[float, float]:
    lat, lon = (float(x) for x in text.split(","))
    return lat, lon


def record_brouter(argv: list[str], name: str) -> None:
    ap = argparse.ArgumentParser(prog="record_fixtures.py NAME brouter")
    ap.add_argument("--label", required=True)
    ap.add_argument("--trail", required=True)
    ap.add_argument("--type", required=True, choices=["loop", "out-and-back", "point-to-point"])
    ap.add_argument("--target", type=float, required=True)
    ap.add_argument("--start", type=_latlon, required=True)
    ap.add_argument("--anchor", type=_latlon, action="append", default=[])
    ap.add_argument("--end", type=_latlon)
    args = ap.parse_args(argv)

    out = FIXTURES / name
    data = overpass.parse(json.loads((out / "overpass.json").read_text()))
    g = graph.main_component(graph.build_graph(data, parse_trail_name(args.trail).all_names))
    start, _ = graph.snap(g, args.start)
    anchors = [graph.snap(g, a)[0] for a in args.anchor]
    end = graph.snap(g, args.end)[0] if args.end else None
    route = graph.rank(
        graph.candidates(g, start, args.target, args.type, anchors=anchors, end=end)
    )[0]
    with HttpClient(load_config()) as client:
        cfg = client.config
        raw = client.get(
            cfg.brouter_url,
            params=brouter.request_params(route.points, cfg.brouter_profile),
            use_cache=False,
        )
    (out / f"brouter_{args.label}.json").write_bytes(raw)
    track = brouter.parse(raw)
    print(
        f"brouter_{args.label}.json: {len(track.points)} points, {track.length:.0f} m, "
        f"ascend {track.ascend} m, deviation {brouter.deviation(track.points, route.points):.1f} m"
    )


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[2] == "brouter":
        record_brouter(sys.argv[3:], sys.argv[1])
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--lat", type=float, required=True)
    ap.add_argument("--lon", type=float, required=True)
    ap.add_argument("--radius", type=float, required=True)
    ap.add_argument("--resolve-area", help="also record named features in this area's bbox")
    args = ap.parse_args()

    out = FIXTURES / args.name
    out.mkdir(parents=True, exist_ok=True)
    with HttpClient(load_config()) as client:
        payload = overpass.fetch(client, overpass.network_query((args.lat, args.lon), args.radius))
        (out / "overpass.json").write_text(json.dumps(payload, separators=(",", ":")))
        print(f"overpass.json: {len(payload['elements'])} elements")
        if args.resolve_area:
            raw = client.get(
                f"{client.config.nominatim_url}/search",
                params={"q": args.resolve_area, "format": "jsonv2", "limit": "3"},
            )
            (out / "nominatim.json").write_bytes(raw)
            s, n, w, e = (float(x) for x in json.loads(raw)[0]["boundingbox"])
            named = overpass.fetch(client, overpass.named_features_query((s, w, n, e)))
            (out / "overpass_named.json").write_text(json.dumps(named, separators=(",", ":")))
            print(f"overpass_named.json: {len(named['elements'])} elements")


if __name__ == "__main__":
    main()
