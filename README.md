# gpxflow

Name a trail, get a GPX of it, built from open data: OpenStreetMap for the paths, BRouter for
the track and elevation. It should work with any app that
imports GPX like [Goat Maps](https://www.goatmaps.com) or [Organic Maps for iOS and Android](https://organicmaps.app/) .

The trail name and the park/area are enough to start. Length, gain and named trails are optional: give them
to match a hike as another app or a guidebook describes it. That way `gpxflow` tries to find a trail that is as close as possible to the reference.

**This package is still in Alpha:** some routes still come out wrong. See [Report a miss](#report-a-miss). During initial testing about half of the trails needed some adjustment, and I will try to fix all those that come through reporting.

## Install (TL/DR)

The easiest way is the [Mac app](#mac-app): you name a trail,
press Run and save the GPX. No terminal involved, nothing else to install.

Windows and Linux versions are in the works and they should not take too much time.

To have Claude plan hikes for you, install the [Claude Code plugin](#claude-code-plugin). It
needs Claude Code and `uv`; on a Mac, Homebrew installs `uv`.

Lastly, you can [install from source](#from-source).

That way you can use the command line or the map page opened by the app in your browser, on any OS.

## Mac app

Download the latest DMG file from
[Releases](https://github.com/micdonato/gpxflow/releases), open it and drag `gpxflow` to the 
Applications folder.

(**Recommended**) Find the area first: search under **Start** and press **Go**, or zoom the map in on it. That makes the trail search much faster.
Then type the trail name and press **Run**. `GPXFlow` looks for the trail in what the map shows, so
the closer the zoom, the faster it runs. Zoomed out on a big park (Yosemite, say), Run finds
the trail by name and zooms to it; if the name is in more than one place, it asks
which. Each run gets a line with its length and gain, a **Reverse** button and a GPX download,
which opens a Save dialog.

## Claude Code plugin

Install uv ([other systems](https://docs.astral.sh/uv/getting-started/installation/)):

```sh
brew install uv
```

Then, in Claude Code:

```
/plugin install gpxflow --marketplace micdonato/gpxflow
```

Before Claude Code 2.1.275: `/plugin marketplace add micdonato/gpxflow`, then
`/plugin install gpxflow@gpxflow`. The first run takes a minute to set up.

Ask for a hike: "a 10 km loop near Fremont with a summit". The `trail-planner` skill finds
trails with the AllTrails connector (installed with the plugin), lists candidates, builds the
one you pick and writes the GPX. "Set up Mission Peak in gpxflow" fills the map page instead.

The plugin runs its own copy of gpxflow. It does not talk to the Mac app **yet**: the map page opens
in a browser tab, using the app's server if the app is running. Handing a trail to the app
window directly is planned after alpha.

## From source

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```sh
uv tool install git+https://github.com/micdonato/gpxflow
```

Or clone it and go the uv way yourself.

Map page in your browser:

```sh
gpxflow serve                     # http://127.0.0.1:8765/, this computer only
```

Command line:

```sh
gpxflow build --name "Mission Peak Loop" --area "Mission Peak Regional Preserve" -o ~/hikes
```

To match another app's hike, add its figures and trailhead:

```sh
gpxflow resolve "Stanford Avenue Staging Area" --area "Mission Peak Regional Preserve" --kind trailhead
gpxflow build --name "Mission Peak Loop from Stanford Avenue Staging Area" \
  --start 37.50434,-121.90866 --start-name "Stanford Avenue Staging Area" \
  --type loop --length 9817 --gain 654 --max-ele 767 -o ~/hikes
```

`gpxflow build --help` lists the rest (`--segment-name`, `--require-segments`, `--reverse`,
`--json`, …). To fill the map page instead of building:

```sh
gpxflow open --name "Mission Peak Loop" --area "Mission Peak Regional Preserve" --length 9817 --type loop
```

## Examples

**Clouds Rest, Yosemite.** Search "Yosemite" under Start and press Go, type "Clouds Rest" as
the trail name and press Run. Run zooms in on Clouds Rest and builds about 30 km: in
OpenStreetMap, Clouds Rest Trail runs from Tenaya Lake over the summit and down to the
valley, and Run walks all of it.

**Clouds Rest to the summit and back.** Same, with "Clouds Rest" under Places to pass. On an
out and back the last place to pass is where you turn around: about 19.5 km from Sunrise
Lakes Trailhead, as most hikes there go (AllTrails: 12.6 mi, 3,038 ft).
Ticking **Find a peak** (experimental) does the same from the trail name alone, and turns
only at a summit, never at a lake or trailhead of the same name.

**Matching another app's hike.** Copy its length, gain and highest point into the form. Run
picks the route whose length fits and checks the gain against yours.

**Closed trails.** Berry Creek Falls via Skyline, Big Basin: Run builds about 10.8 km and
warns that a trail on the way is closed (fire closure in OpenStreetMap). Closed trails are
never routed.

## Report a miss

Press **Report a miss** on the run. GitHub opens an issue with the run already described. Add
what's wrong and a link to the hike you were matching, then submit. Nothing is sent before
that.

## Slow runs

Zoom in on the park before pressing Run: Run downloads the trails in the map view, so a
smaller view is a smaller download. Most of the wait is Overpass, the shared OpenStreetMap query service: 30–80 s a call, sometimes "at capacity" (retry after ~20 s). Repeat runs on the same trail reuse the download. Have your own Overpass? Set `overpass_url`.

## Configuration

`~/.config/gpxflow/config.toml`, or `GPXFLOW_*` environment variables: `overpass_url`,
`nominatim_url`, `photon_url`, `brouter_url`, `brouter_profile`, `contact`, `cache_dir`,
`cache_ttl`, `timeout`, `max_retries`.

Forks: set `contact` to your own URL or email. The OSM services require it.

Own BRouter: [docs/self-host-brouter.md](docs/self-host-brouter.md).

## Development

```sh
uv run pytest                     # offline
uv run ruff check && uv run ruff format --check
uv run --extra app python -m gpxflow           # the app window, any OS
packaging/macos/build-mac.sh run               # Mac: build and open, unsigned
packaging/macos/build-mac.sh                   # Mac: sign, notarize → dist/gpxflow-<version>.dmg
```

Fixtures: `scripts/record_fixtures.py`.

## Licence

MIT. Map data © OpenStreetMap contributors, [ODbL](https://opendatacommons.org/licenses/odbl/).
