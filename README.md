# gpxflow

Name a trail, get a GPX of it, built from open data: OpenStreetMap for the paths, BRouter for
the track and elevation. It should work with any app that
imports GPX like [Goat Maps](https://www.goatmaps.com) or [Organic Maps for iOS and Android](https://organicmaps.app/) .

The trail name and the park/area are enough to start. Length, gain and named trails are optional: give them
to match a hike as another app or a guidebook describes it. That way `gpxflow` tries to find a trail that is as close as possible to the reference.

**This package is still in Alpha:** some routes still come out wrong. See [Report a miss](#report-a-miss). During initial testing about half of the trails needed some adjustment, and I will try to fix all those that come through reporting.

## Install (TL/DR)

There are three ways to get gpxflow. The easiest is the [Mac app](#mac-app): a map in its own
window, where you name a trail, press Run and save the GPX. There is no terminal involved and
nothing else to install. Windows and Linux versions are in the works and they should not take
too much time.

If you use Claude Code, the [plugin](#claude-code-plugin) lets Claude plan hikes for you.

Lastly, you can [install from source](#from-source) on any OS, and use the map page in your
browser or the command line.

### Mac app

Download the latest DMG file from [Releases](https://github.com/micdonato/gpxflow/releases),
open it and drag gpxflow to Applications. The app is signed and notarized by Apple, so it opens
like any other app.

### Claude Code plugin

The plugin needs `uv`. On a Mac, Homebrew installs it
([other systems](https://docs.astral.sh/uv/getting-started/installation/)):

```sh
brew install uv
```

Then, in Claude Code:

```
/plugin install gpxflow --marketplace micdonato/gpxflow
```

Before Claude Code 2.1.275, use `/plugin marketplace add micdonato/gpxflow` and then
`/plugin install gpxflow@gpxflow`. The first run takes a minute to set up.

### From source

You need Python 3.11 or later and [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/micdonato/gpxflow
```

## How to use

The Mac app and the map page in your browser are the same thing: a form on the left and a map
on the right. From source, `gpxflow serve` opens the page at http://127.0.0.1:8765/, reachable
from this computer only. Claude uses the same page when you ask it to set a trail up in
gpxflow. Only the [command line](#command-line) works differently.

### The map

Start by finding the area: type the park under **Start** and press **Go**, or just zoom the
map in on it. Run looks for the trail only in what the map shows, so the closer the zoom, the
less it has to download and the faster it runs. If you are zoomed out on a big park, like
Yosemite, Run finds the trail by name and zooms in for you, and if the name is in more than one
place it asks which one you meant.

Then type the trail name and press **Run**. With the map on the park, that is all it needs: it
finds the trail in OpenStreetMap, starts at the trailhead nearest to it and walks it. **Route
type** on Auto reads Loop or Out and back from the name, otherwise a trail that closes on
itself is a loop and one that doesn't is an out and back. To start from a particular
trailhead, press **Trailheads in view** and click one, or **Pick on map** to start anywhere.

The rest of the form is there to match a hike as another app or a guidebook describes it:

- **Length**, **Gain** and **Max elev.** come from the hike's page. Run then picks the route
  whose length fits and checks the gain against yours. Left blank, it walks the whole trail as
  OpenStreetMap maps it.
- **Named trails** are the trails the hike follows, in order, one per line. Run favours them,
  and **Walk every named trail** makes it walk each one end to end. With that on, **Fit the
  length** picks the way back that best matches the length.
- **Places to pass** are peaks, lakes or viewpoints to go through, in order. On an out and
  back, the last one is where you turn around.
- **Find a peak** (experimental) does the same from the trail name alone, so Clouds Rest Trail
  turns around at the summit of Clouds Rest.
- **Advanced** has the start's coordinates, the finish of a point to point, and which end to
  start from when the name reads like "Falls Trail via Ridge Trail".

The **?** next to a field explains it with an example.

Each run shows up on the map with its elevation profile and a summary: length, gain, the
trails it used and any warnings. **Download GPX** saves the track, **Reverse** walks it the
other way, and **Reuse options** puts the run's settings back in the form, so you can change
one thing and run again. If the route is wrong, **Report a miss** tells me about it.

### With Claude

Ask for a hike, like "a 10 km loop near Fremont with a summit". The `trail-planner` skill finds
trails with the AllTrails connector (installed with the plugin), lists the candidates, builds
the one you pick and writes the GPX. "Set up Mission Peak in gpxflow" fills the map page
instead, so you can check it and press Run yourself.

The plugin runs its own copy of gpxflow, and it doesn't talk to the Mac app **yet**: the map
page opens in a browser tab, using the app's server if the app is running. Handing a trail to
the app window directly is planned after alpha.

### Command line

The command line needs the area, since there is no map to look at:

```sh
gpxflow build --name "Mission Peak Loop" --area "Mission Peak Regional Preserve" -o ~/hikes
```

To match another app's hike, look up its trailhead and add its figures:

```sh
gpxflow resolve "Stanford Avenue Staging Area" --area "Mission Peak Regional Preserve" --kind trailhead
gpxflow build --name "Mission Peak Loop from Stanford Avenue Staging Area" \
  --start 37.50434,-121.90866 --start-name "Stanford Avenue Staging Area" \
  --type loop --length 9817 --gain 654 --max-ele 767 -o ~/hikes
```

`gpxflow build --help` lists the rest (`--segment-name`, `--require-segments`, `--reverse`,
`--json`, …). To fill the map page with the same options instead of building:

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

Press **Report a miss** on the run, and GitHub opens an issue with the run already described.
Add what's wrong and a link to the hike you were matching, then submit it. Nothing is sent until
you do, and every report helps me fix the routes that still come out wrong.

## Slow runs

Most of the wait is Overpass, the shared OpenStreetMap query service. A call takes 30 to 80
seconds, and sometimes it answers that it is "at capacity", in which case try again after about
20 seconds. Zooming in on the park before pressing Run makes the download smaller, and repeat
runs on the same trail reuse it. If you have your own Overpass, set `overpass_url`.

## Configuration

`~/.config/gpxflow/config.toml`, or `GPXFLOW_*` environment variables: `overpass_url`,
`nominatim_url`, `photon_url`, `brouter_url`, `brouter_profile`, `contact`, `cache_dir`,
`cache_ttl`, `timeout`, `max_retries`.

If you fork gpxflow, set `contact` to your own URL or email, since the OpenStreetMap services
ask every client for one.

To run your own BRouter, see [docs/self-host-brouter.md](docs/self-host-brouter.md).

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
