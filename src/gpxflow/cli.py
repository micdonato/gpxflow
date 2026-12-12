"""gpxflow: OSM + BRouter trail planner that writes GPX for Organic Maps."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from gpxflow import __version__, gpx, guess, overpass, planner
from gpxflow.config import load_config
from gpxflow.geo import LatLon
from gpxflow.http import HttpClient, ServiceError
from gpxflow.resolve import area_bbox, resolve
from gpxflow.validate import Metric

EXIT_ERROR = 1
EXIT_MISS = 2


def latlon(text: str) -> LatLon:
    try:
        lat, lon = (float(x) for x in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected LAT,LON, got {text!r}") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise argparse.ArgumentTypeError(f"out of range: {text!r}")
    return lat, lon


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gpxflow", description=__doc__)
    parser.add_argument("--version", action="version", version=f"gpxflow {__version__}")
    parser.add_argument("--config", type=Path, help="config.toml (default: XDG config dir)")
    sub = parser.add_subparsers(dest="command", required=True)

    r = sub.add_parser("resolve", help="find coordinates for a named place in OSM")
    r.add_argument("query")
    r.add_argument("--area", help="park / area name to search inside")
    r.add_argument("--near", type=latlon, metavar="LAT,LON")
    r.add_argument("--radius", type=float, default=15_000, help="metres around --near")
    r.add_argument("--kind", choices=("trailhead", "peak", "poi"))
    r.add_argument("--max-ele", type=float, help="the hike's max elevation, metres (optional)")
    r.add_argument("--limit", type=int, default=8)
    r.add_argument("--json", action="store_true")

    b = sub.add_parser("build", help="plan a route and write GPX")
    b.add_argument("--name", required=True, help="trail name")
    b.add_argument("--start", type=latlon, metavar="LAT,LON",
                   help="omit with --area: start at the trailhead nearest the first trail"
                   " the name lists")  # fmt: skip
    b.add_argument("--area", help="park the trail is in; needed without --start")
    b.add_argument("--start-name", help="trailhead name for the GPX waypoint")
    b.add_argument("--start-side", choices=guess.START_SIDES, default="auto",
                   help="without --start, for 'X via Y' names: start on Y nearest X (via), nearest"
                   " X (first), or whichever fits --length (auto)")  # fmt: skip
    b.add_argument("--type", dest="route_type", required=True, choices=planner.ROUTE_TYPES)
    b.add_argument("--length", type=float, required=True, help="target length, metres")
    b.add_argument("--gain", type=float, help="target elevation gain, metres")
    b.add_argument("--end", type=latlon, metavar="LAT,LON", help="point-to-point only")
    b.add_argument("--via", type=latlon, action="append", default=[], metavar="LAT,LON")
    b.add_argument("--anchor", type=latlon, action="append", default=[], metavar="LAT,LON")
    b.add_argument("--anchor-name", action="append", default=[], help="POI name to pass through")
    b.add_argument(
        "--segment-name",
        action="append",
        default=[],
        help="named trail on the route (repeat, in the hike's order)",
    )
    b.add_argument("--exclude", action="append", default=[], metavar="NAME",
                   help="trail never to route on (repeat)")  # fmt: skip
    b.add_argument("--require-segments", action="store_true",
                   help="route through every --segment-name, in the order given")  # fmt: skip
    b.add_argument("--fit-length", action="store_true",
                   help="with --require-segments: leave the last trail where the route's length"
                   " best matches --length (loop or point-to-point)")  # fmt: skip
    b.add_argument("--max-ele", type=float, help="the hike's max elevation, metres (optional)")
    b.add_argument("-o", "--output", type=Path, help="GPX file or directory (default: .)")
    b.add_argument("--strict", action="store_true", help="exit 2 if length or gain misses")
    b.add_argument("--debug", type=Path, metavar="DIR", help="write GeoJSON layers here")
    b.add_argument("--json", action="store_true")
    b.add_argument("--reverse", action="store_true", help="walk it the other way (GPX + profile)")
    b.add_argument("--no-brouter", action="store_true", help="graph geometry, no elevation")

    s = sub.add_parser("serve", help="open a local web page to run and compare builds")
    s.add_argument("--port", type=int, default=8765, help="local port (busy: any free one)")
    s.add_argument("--no-browser", action="store_true", help="don't open the browser")
    o = sub.add_parser("open", help="open the page with a trail's options filled in (no run)")
    o.add_argument("--name", required=True, help="trail name")
    o.add_argument("--area", help="park or place: the page moves its map there")
    o.add_argument("--start", type=latlon, metavar="LAT,LON")
    o.add_argument("--start-name", help="trailhead name")
    o.add_argument("--start-side", choices=guess.START_SIDES, help="as build's")
    o.add_argument("--type", dest="route_type", choices=("auto", *planner.ROUTE_TYPES))
    o.add_argument("--length", type=float, help="the hike's length to match, metres (optional)")
    o.add_argument("--gain", type=float, help="the hike's elevation gain, metres (optional)")
    o.add_argument("--max-ele", type=float, help="the hike's max elevation, metres (optional)")
    o.add_argument("--end", type=latlon, metavar="LAT,LON", help="point-to-point only")
    o.add_argument("--segment-name", action="append", default=[], help="named trail (repeat)")
    o.add_argument("--anchor-name", action="append", default=[], help="POI name to pass through")
    o.add_argument("--exclude", action="append", default=[], metavar="NAME", help="trail to avoid")
    o.add_argument("--require-segments", action="store_true", help="tick Walk every named trail")
    o.add_argument("--fit-length", action="store_true", help="tick Fit the length")
    o.add_argument("--port", type=int, default=8765, help="page port; started if not running")
    o.add_argument("--no-browser", action="store_true", help="print the link only")
    return parser


def cmd_open(args: argparse.Namespace) -> int:
    from gpxflow import server

    fragment = server.prefill_fragment(
        args.name, place=args.area, start=args.start, start_name=args.start_name,
        route_type=args.route_type, end=args.end, length=args.length, gain=args.gain,
        max_ele=args.max_ele, segments=args.segment_name, anchors=args.anchor_name,
        require=args.require_segments, fit=args.fit_length, start_side=args.start_side,
        exclude=args.exclude,
    )  # fmt: skip
    try:
        url = f"{server.ensure_running(args.port, args.config)}#{fragment}"
    except RuntimeError as exc:
        print(f"gpxflow: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(url)
    if not args.no_browser:
        import webbrowser

        if not webbrowser.open(url):  # e.g. a shell without the desktop's DISPLAY
            print("gpxflow: no browser opened; open the link above", file=sys.stderr)
    return 0


def cmd_resolve(args: argparse.Namespace, client: HttpClient) -> int:
    cands = resolve(
        client, args.query, area=args.area, near=args.near, radius_m=args.radius,
        kind=args.kind, max_ele=args.max_ele, limit=args.limit,
    )  # fmt: skip
    if args.json:
        print(json.dumps([c.as_dict() for c in cands], indent=2))
        return 0
    if not cands:
        print("no match", file=sys.stderr)
        return EXIT_ERROR
    for c in cands:
        ele = f"  ele {c.ele:.0f}" if c.ele is not None else ""
        print(f"{c.score:5.1f}  {c.lat:.5f},{c.lon:.5f}  {c.kind:<12} {c.name}{ele}  [{c.osm}]")
    return 0


def _delta(m: Metric) -> str:
    if m.actual is None:
        return f"{m.name}: n/a (target {m.target:.0f} m)" if m.target else f"{m.name}: n/a"
    if m.target is None:
        return f"{m.name}: {m.actual:.0f} m (no target)"
    flag = "ok" if m.ok else "MISS"
    return (f"{m.name}: {m.actual:.0f} m vs {m.target:.0f} m  "
            f"({m.delta:+.0f} m, {m.relative:+.1%}, ±{m.tolerance:.0%}) {flag}")  # fmt: skip


def auto_start(
    args: argparse.Namespace, client: HttpClient
) -> tuple[LatLon, str | None, overpass.OsmData, list[str]]:
    """Start as serve picks it: the trailhead nearest the first trail the name lists."""
    if not args.area:
        raise planner.PlanError("give --start, or --area to pick the start from the trail name")
    view = area_bbox(client, args.area, None, 0)
    if view is None:
        raise planner.PlanError(f"area not found: {args.area!r}")
    filled, data = guess.fill(
        client, args.name, view, None, args.route_type, args.length, args.start_side
    )
    if filled.start is None:
        raise planner.PlanError("no trailhead found near the trail: give --start")
    notes = [n for n in filled.notes if n.startswith("Start:") or "closed" in n]
    return filled.start, filled.start_name, data, notes


def cmd_build(args: argparse.Namespace, client: HttpClient) -> int:
    start, start_name, data, notes = args.start, args.start_name, None, []
    if start is None:
        start, picked, data, notes = auto_start(args, client)
        start_name = start_name or picked
    req = planner.Request(
        name=args.name, start=start, route_type=args.route_type,
        target_length=args.length, target_gain=args.gain, start_name=start_name,
        end=args.end, vias=args.via, anchors=args.anchor, anchor_names=args.anchor_name,
        segment_names=args.segment_name, require_segments=args.require_segments,
        fit_length=args.fit_length, exclude_names=args.exclude,
        max_ele=args.max_ele, use_brouter=not args.no_brouter, reverse=args.reverse,
    )  # fmt: skip
    p = planner.plan(client, req, data)
    xml = gpx.build(req.name, p.track, planner.waypoints(p), planner.description(p))
    out = args.output
    if out is not None and out.suffix.lower() == ".gpx":
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(xml, encoding="utf-8")
        path = out
    else:
        directory = out or Path.cwd()
        directory.mkdir(parents=True, exist_ok=True)
        path = gpx.write(directory, req.name, xml)
    if args.debug:
        from gpxflow import debug

        debug.dump(p, args.debug)

    v = p.validation
    if args.json:
        auto = {"start": list(start), "start_name": start_name, "notes": notes}
        auto = auto if args.start is None else {}
        print(json.dumps({**planner.summary(p, str(path)), **auto}, indent=2))
    else:
        print(f"wrote {path}")
        for n in notes:
            print(f"note: {n}")
        if args.start is None:
            print(f"start: {start_name or 'unnamed'} ({start[0]:.6f},{start[1]:.6f}), picked")
        print(f"geometry: {p.track.source} ({p.route.strategy})")
        print(_delta(v.length))
        print(_delta(v.gain))
        if p.direction:
            print(f"loop direction: {p.direction} ({p.direction_note})")
        if p.coverage:
            used = ", ".join(
                f"{c.name} {c.used_m:.0f} m" + (" (touched)" if c.touched and not c.used else "")
                for c in p.coverage
            )
            print(f"named trails used: {used}")
        for w in p.warnings:
            print(f"warning: {w}")
    return EXIT_MISS if args.strict and not v.ok else 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "serve":
        from gpxflow import server

        server.serve(load_config(args.config), args.port, open_browser=not args.no_browser)
        return 0
    if args.command == "open":
        return cmd_open(args)
    try:
        with HttpClient(load_config(args.config)) as client:
            if args.command == "resolve":
                return cmd_resolve(args, client)
            return cmd_build(args, client)
    except (planner.PlanError, ServiceError) as exc:
        print(f"gpxflow: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
