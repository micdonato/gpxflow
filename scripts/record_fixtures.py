"""Record raw service responses into tests/fixtures/<name>/ (run manually; needs network).

    uv run python scripts/record_fixtures.py mission-peak --lat 37.5 --lon -121.9 --radius 4500

Writes overpass.json (network query around the start), and when --resolve is given,
nominatim.json + overpass_named.json for the resolve step.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from trail2gpx import overpass
from trail2gpx.config import load_config
from trail2gpx.http import HttpClient

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


def main() -> None:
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
