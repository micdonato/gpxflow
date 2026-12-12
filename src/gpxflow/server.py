"""`gpxflow serve`: a local web page to run `build` with different options and compare them.

Stdlib only. Binds 127.0.0.1; the page and its API are for the person at this computer.
`start()` runs the server in a thread and returns its URL, so a desktop wrapper can open it
in its own window; `serve()` is the CLI's blocking version that opens the default browser.
"""

from __future__ import annotations

import errno
import http.client
import json
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from gpxflow import __version__, gpx, graph, guess, planner
from gpxflow.config import Config
from gpxflow.http import HttpClient, ServiceError
from gpxflow.match import parse_trail_name
from gpxflow.overpass import OsmData
from gpxflow.photon import search as places
from gpxflow.resolve import trailheads, view_too_big

DEFAULT_PORT = 8765
HOST = "127.0.0.1"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/leaflet.js": ("leaflet.js", "text/javascript; charset=utf-8"),
    "/leaflet.css": ("leaflet.css", "text/css; charset=utf-8"),
}
MAX_BODY = 64 * 1024


class BadRequest(ValueError):
    pass


def _latlon(value: Any, field: str) -> tuple[float, float]:
    try:
        lat, lon = (float(x) for x in value)
    except (TypeError, ValueError):
        raise BadRequest(f"{field}: expected [lat, lon]") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise BadRequest(f"{field}: out of range")
    return lat, lon


def _number(body: dict[str, Any], field: str, required: bool = False) -> float | None:
    value = body.get(field)
    if value in (None, ""):
        if required:
            raise BadRequest(f"{field} is required")
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise BadRequest(f"{field}: not a number") from None


def _bbox(value: Any, field: str) -> tuple[float, float, float, float]:
    try:
        s, w, n, e = (float(x) for x in value)
    except (TypeError, ValueError):
        raise BadRequest(f"{field}: expected [south, west, north, east]") from None
    return s, w, n, e


def _names(body: dict[str, Any], field: str) -> list[str]:
    value = body.get(field) or []
    if not isinstance(value, list):
        raise BadRequest(f"{field}: expected a list")
    return [str(v).strip() for v in value if str(v).strip()]


def request_from_json(body: dict[str, Any]) -> planner.Request:
    name = str(body.get("name") or "").strip()
    if not name:
        raise BadRequest("name is required")
    route_type = body.get("route_type")
    if route_type not in planner.ROUTE_TYPES:
        raise BadRequest(f"route_type: one of {', '.join(planner.ROUTE_TYPES)}")
    length = _number(body, "length", required=True)
    assert length is not None
    return planner.Request(
        name=name,
        start=_latlon(body.get("start"), "start"),
        route_type=route_type,
        target_length=length,
        target_gain=_number(body, "gain"),
        start_name=str(body.get("start_name") or "").strip() or None,
        end=_latlon(body["end"], "end") if body.get("end") else None,
        anchor_names=_names(body, "anchor_names"),
        exclude_names=_names(body, "exclude_names"),
        peak_name=str(body.get("peak_name") or "").strip() or None,
        segment_names=_names(body, "segment_names"),
        require_segments=bool(body.get("require_segments")),
        fit_length=bool(body.get("fit_length")),
        max_ele=_number(body, "max_ele"),
    )


def needs_guess(body: dict[str, Any]) -> bool:
    missing = not body.get("start") or body.get("length") in (None, "")
    return missing or body.get("route_type") == "auto"


# Warnings and errors are written for the CLI; the page names its own controls instead.
_PAGE_WORDS = [
    ("rerun with its trails as --segment-name (in order) --require-segments",
     'add its trails to Named trails, in order, and tick "Walk every named trail"'),
    ("rerun with --require-segments", 'tick "Walk every named trail"'),
    ("with --segment-name", "to Named trails"),
    ("as --segment-name", "to Named trails"),
    ("at least one --segment-name", "at least one named trail"),
    ("try --fit-length", 'tick "Fit the length"'),
    ("--require-segments", '"Walk every named trail"'),
    ("--fit-length", '"Fit the length"'),
    ("--segment-name", "Named trails"),
    ("--exclude", "Exclude these trails"),
]  # fmt: skip


def page_text(text: str) -> str:
    for cli, page in _PAGE_WORDS:
        text = text.replace(cli, page)
    return text


def build(client: HttpClient, body: dict[str, Any]) -> dict[str, Any]:
    """Fill in what the page left out from the trail name and map view, then build."""
    filled = data = None
    own_length = body.get("length") not in (None, "")
    if needs_guess(body):
        name = str(body.get("name") or "").strip()
        if not name:
            raise BadRequest("name is required")
        if body.get("route_type") not in (*planner.ROUTE_TYPES, "auto"):
            raise BadRequest(f"route_type: one of auto, {', '.join(planner.ROUTE_TYPES)}")
        if (body.get("start_side") or "auto") not in guess.START_SIDES:
            raise BadRequest(f"start_side: one of {', '.join(guess.START_SIDES)}")
        if not body.get("view"):
            raise BadRequest("Move the map to the park, or set the start.")
        if _number(body, "length") is None and len(parse_trail_name(name).parts) > 1:
            raise BadRequest(
                "This name lists several trails, and the hike's route uses only part of each: "
                "copy its length from the hike's page (AllTrails, say) into Length."
            )
        filled, data = guess.fill(
            client,
            name,
            _bbox(body["view"], "view"),
            _latlon(body["start"], "start") if body.get("start") else None,
            body["route_type"],
            _number(body, "length"),
            body.get("start_side") or "auto",
            turnaround=bool(_names(body, "anchor_names") or body.get("peak_name")),
        )
        given = {
            "start": filled.start,
            "start_name": filled.start_name,
            "route_type": filled.route_type,
            "length": filled.length,
        }
        body = {**body, **{k: v for k, v in given.items() if v is not None}}
        if filled.segment_names:
            extra = [n for n in _names(body, "segment_names") if n not in filled.segment_names]
            body["segment_names"] = [*filled.segment_names, *extra]
            body["require_segments"] = True
            body["fit_length"] = body.get("fit_length") or filled.fit_length
    req = request_from_json(body)
    # No length given: guess.fill's stand-in only ranks the candidates; nothing to match.
    req.length_guessed = bool(filled) and not own_length
    result = run_build(client, req, data)
    if filled:
        result["filled"] = asdict(filled)
    return result


def run_build(
    client: HttpClient, req: planner.Request, data: OsmData | None = None
) -> dict[str, Any]:
    """Plan one route and return everything the page draws for it."""
    p = planner.plan(client, req, data)
    back = planner.reverse(p)
    xml = gpx.build(req.name, p.track, planner.waypoints(p), planner.description(p))
    xml_back = gpx.build(req.name, back.track, planner.waypoints(back), planner.description(back))
    pos = p.graph.nodes
    named = {
        name: [[pos[u]["pos"], pos[v]["pos"]] for u, v in graph.segment_edges(p.graph, name)]
        for name in req.segment_names
    }
    summary = planner.summary(p)
    summary["warnings"] = [page_text(w) for w in summary["warnings"]]
    return {
        "summary": summary,
        "track": [[lat, lon, ele] for (lat, lon), ele in zip(p.track.points, p.track.elevations,
                                                             strict=True)],
        "named": named,
        "gpx": xml,
        "gpx_reversed": xml_back,
        "reverse_warnings": [page_text(w) for w in back.warnings[len(p.warnings):]],
        "filename": f"{gpx.slugify(req.name)}.gpx",
    }  # fmt: skip


class Handler(BaseHTTPRequestHandler):
    server: GpxflowServer
    server_version = "gpxflow"

    def log_message(self, format: str, *args: Any) -> None:
        if self.server.verbose:
            super().log_message(format, *args)

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, doc: Any) -> None:
        self._send(status, json.dumps(doc).encode(), "application/json")

    def _local_host(self) -> bool:
        """Refuse requests whose Host is not this server (DNS rebinding from a web page)."""
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in {f"{HOST}:{port}", f"localhost:{port}"}

    def do_GET(self) -> None:
        if not self._local_host():
            return self._json(HTTPStatus.FORBIDDEN, {"error": "bad host"})
        url = urlsplit(self.path)
        if url.path in STATIC:
            file, content_type = STATIC[url.path]
            body = resources.files("gpxflow").joinpath("web", file).read_bytes()
            return self._send(HTTPStatus.OK, body, content_type)
        if url.path == "/api/ping":
            return self._json(HTTPStatus.OK, {"app": "gpxflow", "version": __version__})
        if url.path == "/api/places":
            return self._places(parse_qs(url.query))
        if url.path == "/api/trailheads":
            return self._trailheads(parse_qs(url.query))
        self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._local_host():
            return self._json(HTTPStatus.FORBIDDEN, {"error": "bad host"})
        if urlsplit(self.path).path != "/api/build":
            return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        # A JSON content type can't be sent cross-site without a CORS preflight we never answer.
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "send JSON"})
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_BODY:
            return self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "too large"})
        try:
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise BadRequest("expected a JSON object")
            if not needs_guess(body):
                request_from_json(body)  # reject a bad form before any network call
        except (ValueError, planner.PlanError) as exc:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": page_text(str(exc))})
        self._guarded(lambda client: build(client, body))

    def _places(self, query: dict[str, list[str]]) -> None:
        q = (query.get("q") or [""])[0].strip()
        if not q:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": "q is required"})
        try:
            near = _latlon(query["near"][0].split(","), "near") if query.get("near") else None
        except BadRequest as exc:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": page_text(str(exc))})
        self._guarded(lambda client: places(client, q, near))

    def _trailheads(self, query: dict[str, list[str]]) -> None:
        try:
            parts = [float(x) for x in (query.get("bbox") or [""])[0].split(",")]
            if len(parts) != 4:
                raise ValueError
        except ValueError:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": "bbox is south,west,north,east"})
        bbox = (parts[0], parts[1], parts[2], parts[3])
        if view_too_big(bbox):
            return self._json(HTTPStatus.BAD_REQUEST, {"error": "Zoom in to find trailheads."})
        self._guarded(lambda client: [c.as_dict() for c in trailheads(client, bbox)])

    def _guarded(self, work: Any) -> None:
        try:
            with HttpClient(self.server.config) as client:
                result = work(client)
        except BadRequest as exc:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": page_text(str(exc))})
        except (planner.PlanError, ServiceError) as exc:
            return self._json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": page_text(str(exc))})
        except Exception as exc:  # the page shows it; the server keeps running
            traceback.print_exc()
            return self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"internal: {exc}"})
        self._json(HTTPStatus.OK, result)


class GpxflowServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, config: Config, port: int, verbose: bool = False) -> None:
        self.config = config
        self.verbose = verbose
        try:
            super().__init__((HOST, port), Handler)
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE or port == 0:
                raise
            super().__init__((HOST, 0), Handler)  # taken: any free port

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.server_address[1]}/"


def start(config: Config, port: int = DEFAULT_PORT) -> GpxflowServer:
    """Serve in a background thread; the caller stops it with `.shutdown()`."""
    server = GpxflowServer(config, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def serve(config: Config, port: int = DEFAULT_PORT, open_browser: bool = True) -> None:
    server = GpxflowServer(config, port, verbose=True)
    print(f"gpxflow: open {server.url}  (Ctrl-C to stop)", flush=True)
    if open_browser:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


# ---- open: a link that fills the page with one trail's options ----


def prefill_fragment(
    name: str, *, place: str | None = None, start: tuple[float, float] | None = None,
    start_name: str | None = None, route_type: str | None = None,
    end: tuple[float, float] | None = None, length: float | None = None,
    gain: float | None = None, max_ele: float | None = None,
    segments: list[str] = (), anchors: list[str] = (),
    require: bool = False, fit: bool = False, start_side: str | None = None,
    exclude: list[str] = (),
) -> str:  # fmt: skip
    """The page's #fragment for these options (metres; the page converts to its units)."""
    pairs: list[tuple[str, str]] = [("name", name)]
    for key, value in (
        ("place", place), ("start_name", start_name), ("type", route_type),
        ("start_side", start_side),
    ):  # fmt: skip
        if value:
            pairs.append((key, value))
    for key, point in (("start", start), ("end", end)):
        if point:
            pairs.append((key, f"{point[0]:.6f},{point[1]:.6f}"))
    for key, metres in (("length", length), ("gain", gain), ("max_ele", max_ele)):
        if metres is not None:
            pairs.append((key, f"{metres:g}"))
    pairs += [("segment", s) for s in segments] + [("anchor", a) for a in anchors]
    pairs += [("exclude", x) for x in exclude]
    pairs += [(key, "1") for key, on in (("require", require), ("fit", fit)) if on]
    return urlencode(pairs)


def running(port: int) -> bool:
    """A gpxflow page answers on this port (not some other program)."""
    conn = http.client.HTTPConnection(HOST, port, timeout=1)
    try:
        conn.request("GET", "/api/ping")
        resp = conn.getresponse()
        return resp.status == 200 and json.loads(resp.read()).get("app") == "gpxflow"
    except (OSError, ValueError):
        return False
    finally:
        conn.close()


def _free_port(port: int) -> int:
    with socket.socket() as sock:
        try:
            sock.bind((HOST, port))
        except OSError:
            sock.bind((HOST, 0))
        return sock.getsockname()[1]


def ensure_running(port: int = DEFAULT_PORT, config: Path | None = None, wait: float = 15) -> str:
    """The URL of a gpxflow page: the one already on `port`, else a new one left running."""
    if running(port):
        return f"http://{HOST}:{port}/"
    port = _free_port(port)
    cmd = [sys.executable, "-m", "gpxflow.cli"]
    if config:
        cmd += ["--config", str(config)]
    subprocess.Popen(
        [*cmd, "serve", "--no-browser", "--port", str(port)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,  # outlives this command and its terminal
    )  # fmt: skip
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if running(port):
            return f"http://{HOST}:{port}/"
        time.sleep(0.2)
    raise RuntimeError(f"gpxflow serve did not start on port {port}")
