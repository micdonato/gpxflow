# gpxflow

Name a trail, get a GPX of it for [Organic Maps](https://organicmaps.app/) or any app that
imports GPX, built entirely from open data: OpenStreetMap for the paths, BRouter for the track
and its elevation.

The name and the park are enough: gpxflow finds the trail in OSM **by name**, starts at a
trailhead by it and walks it as OpenStreetMap maps it. Everything else is optional. A length,
a gain and the trails along the way are there for when you want the same hike as another app
or a guidebook describes it (AllTrails, say, or a park's own page): gpxflow then picks the
route whose length best matches yours and checks its gain against yours. It isn't affiliated
with any of those apps and needs none of their data beyond the few figures you read off a
trail page.

## Install

Python 3.11+, [uv](https://docs.astral.sh/uv/):

```sh
uv tool install .        # or: uv run gpxflow … inside the repo
```

## Use

```sh
# 1. find the trailhead and summit
gpxflow resolve "Stanford Avenue Staging Area" --area "Mission Peak Regional Preserve" --kind trailhead
gpxflow resolve "Mission Peak" --area "Mission Peak Regional Preserve" --kind peak --max-ele 767

# 2. build the GPX
gpxflow build --name "Mission Peak Loop from Stanford Avenue Staging Area" \
  --start 37.50434,-121.90866 --start-name "Stanford Avenue Staging Area" \
  --type loop --length 9817 --gain 654 --max-ele 767 -o ~/hikes
```

The start is optional: leave out `--start` and give `--area "<park>"`, and `build` starts at
the trailhead nearest the first trail the name lists, as the browser page does. If the
trailhead is easy to find (AllTrails names it and `resolve` finds it), give it: the route then
starts where AllTrails' does.

```
wrote ~/hikes/mission-peak-loop-from-stanford-avenue-staging-area.gpx
geometry: brouter (loop via node 433553174 (reuse penalty x10))
length: 9668 m vs 9817 m  (-149 m, -1.5%, ±10%) ok
gain: 678 m vs 654 m  (+24 m, +3.6%, ±20%) ok
BRouter filtered ascend: 639 m
loop direction: counter-clockwise (arbitrary: AllTrails doesn't say)
```

Open the GPX on your phone, or share it to Organic Maps: the track and the trailhead and
summit waypoints import as a bookmark list.

`build` options: `--end LAT,LON` (point-to-point), `--via LAT,LON`, `--anchor LAT,LON`,
`--anchor-name NAME`, `--segment-name NAME` (trails to favour; repeat, in order),
`--require-segments` (route through every segment name, end to end, in the order given),
`--fit-length` (with `--require-segments`, loop or point-to-point: leave the last named trail
where the route's length best matches `--length`, instead of at its point nearest the finish),
`--start-side auto|via|first` (without `--start`, for "X via Y" names: start on Y nearest X,
nearest X, or whichever fits `--length`; default auto), `--reverse` (walk it the other way: same route, GPX flipped; deltas still use AllTrails'
direction), `--json` (machine-readable summary), `--strict` (exit 2 if length misses ±10 % or gain ±20 %), `--debug DIR` (GeoJSON
layers for geojson.io), `--no-brouter` (graph geometry, no elevation).

### In the browser

```sh
gpxflow serve            # opens http://127.0.0.1:8765/
```

`gpxflow open --name "<trail>" --area "<park>" --length <m> --gain <m> --type loop` opens the
same page with those options filled in (starting it if needed); press Run. The link it prints
carries the options, so Claude, or anything else, can hand a trail to the page.

A form for the same options. The trail name and a map on the park are enough: Run finds the
trail in OSM, starts at the trailhead nearest it and walks all of it. If the hike you're
matching names an easy-to-find trailhead, set Start to it instead (place search, **Trailheads in view**, or a map click). A name that lists several
trails ("A and B and C Loop") also needs the hike's length, since its route uses only part of each.
Repeat runs on the same trail reuse the map data already downloaded, so only the first waits on
Overpass. Or find the park by name,
press **Trailheads in view** and click one (trailheads, visitor centres and parking by a
trail; or pick any spot on the map), and, to match a hike as another app or a guide gives it,
add its length, gain and named trails. Each run adds a line to the map with its
deltas, warnings and metres per named trail, a GPX download and a Reverse button (flips the
elevation profile under the map and the GPX), so you can compare option sets
side by side with the hike's own map in another tab. It listens on this computer only
(`--port N`, `--no-browser`).

### As a Mac app

The same page in a window of its own, for people who don't use a terminal: a GPX gets a
Save dialog, and outside links open in your browser. On any computer with Python,
`uv run --extra app python -m gpxflow` opens it. To build the signed, notarized `.dmg` (on a
Mac, with Xcode's Command Line Tools and [uv](https://docs.astral.sh/uv/)):

```sh
packaging/macos/build-mac.sh run   # build and open it, unsigned, to try it
packaging/macos/build-mac.sh       # sign with your Developer ID, notarize: dist/gpxflow-<version>.dmg
```

The script says what's missing (the Developer ID certificate, say) and how to get it.

### When a run takes the wrong way

gpxflow is an alpha: some routes still come out wrong. When one does, press **Report a miss** on
that run. GitHub opens a new issue with the report already written: the run's options, the
start it used, its length and gain against the figures you gave, the named trails it walked,
its warnings, and a link that rebuilds the run. Add a link to the hike you were matching, if
there is one, and a line on what's wrong (where it turns off, which trail it should take), then
press **Submit** on GitHub. Nothing is sent before that, and you need a GitHub account to submit.

### Why a run can take a minute

Most of the wait is Overpass, the public OpenStreetMap query service gpxflow downloads the
trail network from. It is free, shared and often overloaded: a call can take 30–80 s, or fail
with "at capacity" (try again after about 20 s). A name-only build asks it once. Running our
own Overpass would make this fast, but a server that holds the OSM data costs money that
gpxflow, a free project, doesn't have at the moment. If enough people use it and donations cover the cost,
we'll run one. If you already have an Overpass instance, set `overpass_url` (see
[Configuration](#configuration)).

### With Claude Code

Install gpxflow as a Claude Code plugin, in Claude Code:

```
/plugin install gpxflow --marketplace micdonato/gpxflow
```

(Before Claude Code 2.1.275: `/plugin marketplace add micdonato/gpxflow`, then
`/plugin install gpxflow@gpxflow`.) It needs [uv](https://docs.astral.sh/uv/), which runs the
gpxflow CLI from the plugin's own copy; the first run takes a minute to set it up.

The plugin brings the `trail-planner` skill, which drives the whole flow from a request like
"a 10 km loop near Fremont with a summit": it finds trails with AllTrails' connector (which
the plugin also brings; `/mcp` shows it), lists the candidates, rebuilds the one you pick from
OpenStreetMap, writes the GPX, and gives a conditions brief where every item carries its source
and date. Or it sets a trail up in the map page for you to run ("set up Mission Peak in
gpxflow"). Inside this repo, the skill is there without installing anything
(`.claude/skills/trail-planner` links to `skills/`).

## How it works

1. **Fetch** walkable ways, hiking relations and POIs from Overpass around the start.
2. **Graph** them (networkx); ways whose name matches the trail or a hinted segment cost half.
3. **Candidates**: shortest paths through anchors (named POIs, the peak near AllTrails' max
   elevation, or sampled nodes at the right distance). Loops come back a different way by
   penalising the outbound edges. Scored on length error, name match and retracing. With
   `--require-segments` the only candidate walks each named trail end to end, in order. If the
   named trails don't close a loop on their own (the only way home is back along them), the
   route comes back the way it went and a warning says so: AllTrails' loop likely returns on a
   trail it doesn't name; check its map and add that trail with `--segment-name`. gpxflow
   doesn't guess it.
4. **Render** the best candidates with BRouter, waypoints at edge midpoints every ~400 m so it
   can't take a sibling path. If BRouter's track strays more than 50 m from the graph route, or
   BRouter is down, the graph geometry is used instead, without elevation.
5. **Validate** length (±10 %) and gain (±20 %, 5 m hysteresis) and report how much of each
   named segment the route uses; if it strays, a warning says how and what to rerun with.
   Then write GPX 1.1 with OSM attribution.

## Configuration

Defaults, then `~/.config/gpxflow/config.toml`, then `GPXFLOW_*` environment variables:
`overpass_url`, `nominatim_url`, `photon_url`, `brouter_url`, `brouter_profile` (`hiking-mountain`),
`contact`, `cache_dir`, `cache_ttl`, `timeout`, `max_retries`.

**If you fork this, set `contact`** (`GPXFLOW_CONTACT`) to your own URL or email: it goes in
the User-Agent, and the OSM services' usage policies require a way to reach whoever runs the
client. Responses are cached on disk for a week, and each service gets at most one request a second.

Public BRouter is a volunteer service. To run your own, see
[docs/self-host-brouter.md](docs/self-host-brouter.md).

## Development

```sh
uv run pytest            # offline: network access fails the test
uv run ruff check && uv run ruff format --check
```

Fixtures are recorded with `scripts/record_fixtures.py`.

## Licence

MIT. Map data © OpenStreetMap contributors, [ODbL](https://opendatacommons.org/licenses/odbl/).
