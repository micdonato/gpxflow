# gpxflow

Name a trail, get a GPX of it, built from open data: OpenStreetMap for the paths, BRouter for the track and elevation. It should work with any app that imports GPX, like [Goat Maps](https://www.goatmaps.com) or [Organic Maps for iOS and Android](https://organicmaps.app/).

The trail name and the park or area are enough to start. Length, gain and named trails are optional, and you give them to match a hike as another app or a guidebook describes it. That way `gpxflow` tries to find a trail that is as close as possible to the reference.

**This package is still in Alpha:** some routes still come out wrong. See [Report a miss](#report-a-miss). During initial testing about half of the trails needed some adjustment, and I will try to fix all those that come through reporting.

## Install (TL/DR)

There are three ways to get gpxflow. The easiest is the [Mac app](#mac-app): you name a trail, press Run and save the GPX, without touching a terminal or installing anything else. Windows and Linux versions are in the works and they should not take too much time.

If you use Claude Code, the [plugin](#claude-code-plugin) lets Claude plan hikes for you.

Lastly, you can [install from source](#from-source) on any OS, and use the map page in your browser or the command line.

### Mac app

Download the latest DMG file from [Releases](https://github.com/micdonato/gpxflow/releases), open it and drag `gpxflow` to the Applications folder. The app is signed and notarized by Apple, so it opens like any other app.

### Claude Code plugin

The plugin needs `uv`. On a Mac, Homebrew installs it, and the uv site explains how to do it [on other systems](https://docs.astral.sh/uv/getting-started/installation/).

```sh
brew install uv
```

Then install the plugin in Claude Code.

```
/plugin install gpxflow --marketplace micdonato/gpxflow
```

If your Claude Code is older than 2.1.275, use `/plugin marketplace add micdonato/gpxflow` and then `/plugin install gpxflow@gpxflow` instead. The first run takes a minute to set up.

### From source

You need Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```sh
uv tool install git+https://github.com/micdonato/gpxflow
```

## How to use

The Mac app and the map page in your browser are the same thing, a form on the left and a map on the right. If you installed from source, `gpxflow serve` opens the page at http://127.0.0.1:8765/, which only this computer can reach. Claude uses the same page when you ask it to set a trail up in gpxflow, so only the [command line](#command-line) works differently.

### The map

(**Recommended**) Start by finding the area: type the park under **Start** and press **Go**, or just zoom the map in on it. Run looks for the trail only in what the map shows, so the closer the zoom, the less it has to download and the faster it runs. If you are zoomed out on a big park, like Yosemite, Run finds the trail by name and zooms in for you, and if the name is in more than one place it asks which one you meant.

Then type the trail name and press **Run**. With the map on the park that is all it needs: it finds the trail in OpenStreetMap, starts at the trailhead nearest to it and walks it. With **Route type** on Auto, it reads Loop or Out and back from the name, and otherwise it treats a trail that closes on itself as a loop and one that doesn't as an out and back. To start from a particular trailhead, press **Trailheads in view** and click one, or **Pick on map** to start anywhere.

The rest of the form is there to match a hike as another app or a guidebook describes it. **Length**, **Gain** and **Max elev.** come from the hike's page, and with them Run picks the route whose length fits and checks the gain against yours. If you leave the length blank, it walks the whole trail as OpenStreetMap maps it.

**Named trails** are the trails the hike follows, in order and one per line, and Run favours them. Ticking **Walk every named trail** makes it walk each one end to end, and with that on, **Fit the length** picks the way back that best matches the length.

**Places to pass** are peaks, lakes or viewpoints the route goes through, in order. On an out and back the last one is where you turn around. **Find a peak** (experimental) does the same from the trail name alone, so Clouds Rest Trail turns around at the summit of Clouds Rest.

Under **Advanced** you can give the start's coordinates, set the finish of a point to point, or choose which end to start from when the name reads like "Falls Trail via Ridge Trail". **Exclude these trails** is there too, for the trails the route must never use, one per line.

The **?** next to each field explains it with an example.

Each run shows up on the map with its elevation profile and a summary of its length, gain, the trails it used and any warnings. **Download GPX** saves the track, **Reverse** walks it the other way, and **Reuse options** puts the run's settings back in the form, so you can change one thing and run again. If the route is wrong, **Report a miss** tells me about it.

### With Claude

Ask for a hike, like "a 10 km loop near Fremont with a summit". The `trail-planner` skill finds trails with the AllTrails connector (installed with the plugin), lists the candidates, builds the one you pick and writes the GPX. If you ask it to "set up Mission Peak in gpxflow", it fills the map page instead, so you can check it and press Run yourself.

The plugin runs its own copy of gpxflow, and it doesn't talk to the Mac app **yet**. The map page opens in a browser tab, using the app's server if the app is running. I plan to hand trails to the app window directly after the alpha.

### Command line

Since there is no map to look at, the command line needs the area as well as the name.

```sh
gpxflow build --name "Mission Peak Loop" --area "Mission Peak Regional Preserve" -o ~/hikes
```

To match another app's hike, look up its trailhead first and then add the hike's figures.

```sh
gpxflow resolve "Stanford Avenue Staging Area" --area "Mission Peak Regional Preserve" --kind trailhead
gpxflow build --name "Mission Peak Loop from Stanford Avenue Staging Area" \
  --start 37.50434,-121.90866 --start-name "Stanford Avenue Staging Area" \
  --type loop --length 9817 --gain 654 --max-ele 767 -o ~/hikes
```

Each `--exclude "Rogue Valley Trail"` keeps the route off one trail, and you can repeat it. `gpxflow build --help` lists the rest of the options, such as `--segment-name`, `--require-segments`, `--reverse` and `--json`. If you would rather fill the map page with the same options and check it before building, use `gpxflow open`.

```sh
gpxflow open --name "Mission Peak Loop" --area "Mission Peak Regional Preserve" --length 9817 --type loop
```

## Examples

**Clouds Rest, Yosemite.** Search "Yosemite" under Start and press Go, then type "Clouds Rest" as the trail name and press Run. Run zooms in on Clouds Rest and builds about 30 km, because in OpenStreetMap Clouds Rest Trail runs from Tenaya Lake over the summit and down to the valley, and Run walks all of it.

**Clouds Rest to the summit and back.** Do the same with "Clouds Rest" under Places to pass. On an out and back the last place to pass is where you turn around, so you get about 19.5 km from Sunrise Lakes Trailhead, which is how most hikes there go (AllTrails says 12.6 mi and 3,038 ft). Ticking **Find a peak** (experimental) does the same from the trail name alone, and it turns only at a summit, never at a lake or trailhead with the same name.

**Matching another app's hike.** Copy the hike's length, gain and highest point into the form. Run picks the route whose length fits and checks the gain against yours.

## FAQ

### The app takes a long time

Most of the wait is Overpass, the shared service gpxflow asks for the OpenStreetMap data. A call takes 30 to 80 seconds, and when Overpass is busy it answers that it is "at capacity". gpxflow then waits and tries again by itself, so on a bad day a run can take a few minutes before it either works or gives up with an error.

Zooming in on the park before pressing Run makes the download smaller, and it is the one thing that helps most. Running the same trail again reuses what was already downloaded, so changing an option and running again is much faster than the first run. If you have your own Overpass, set `overpass_url` (see [Configuration](#configuration)).

### The length or the elevation is way off

With the length left blank, Run walks the whole trail as OpenStreetMap maps it, and that can be much longer than the hike you had in mind. Clouds Rest Trail, for example, comes out at about 30 km because it goes all the way down to the valley. If the hike turns around somewhere, put that place under **Places to pass**, or tick **Find a peak** when it turns at the summit the trail is named after (see [Examples](#examples)).

When you are matching a hike, give its length and gain. If the hike follows several trails, list them under **Named trails**, then tick **Walk every named trail** and, if the length still doesn't fit, **Fit the length**.

The gain comes from BRouter's elevation data, filtered to take out the noise, so it can differ a bit from what another app shows, since every app filters elevation in its own way.

### It walked a trail the hike doesn't use

Trails with similar names can trip Run up. The Upper Rogue Valley Trail, for example, joins the Rogue Valley Trail, and a hike on one shouldn't wander onto the other. List the trails the hike follows under **Named trails**, and if the route still takes the wrong one, add that one to **Exclude these trails** under Advanced (or `--exclude` on the command line). An excluded trail is never routed on.

### A trail on the hike is closed

When OpenStreetMap marks a trail as closed, gpxflow never routes on it and the run warns you about it. Berry Creek Falls via Skyline in Big Basin, for example, builds about 10.8 km and warns that a trail on the way has a fire closure. gpxflow follows OpenStreetMap here, so if a trail has reopened and the map doesn't say so yet, the fix belongs in OpenStreetMap.

## Report a miss

Press **Report a miss** on the run, and GitHub opens an issue with the run already described. Add what's wrong and a link to the hike you were matching, then submit it. Nothing is sent until you do, and every report helps me fix the routes that still come out wrong.

## Configuration

gpxflow reads `~/.config/gpxflow/config.toml`, and any setting can also come from a `GPXFLOW_*` environment variable. The settings are `overpass_url`, `nominatim_url`, `photon_url`, `brouter_url`, `brouter_profile`, `contact`, `cache_dir`, `cache_ttl`, `timeout` and `max_retries`.

If you fork gpxflow, set `contact` to your own URL or email, since the OpenStreetMap services ask every client for one. To run your own BRouter, see [docs/self-host-brouter.md](docs/self-host-brouter.md).

## Development

The tests run offline, against fixtures recorded from the live services with `scripts/record_fixtures.py`. These are the commands I use day to day.

```sh
uv run pytest                     # offline
uv run ruff check && uv run ruff format --check
uv run --extra app python -m gpxflow           # the app window, any OS
packaging/macos/build-mac.sh run               # Mac: build and open, unsigned
packaging/macos/build-mac.sh                   # Mac: sign, notarize → dist/gpxflow-<version>.dmg
```

## Licence

MIT. Map data © OpenStreetMap contributors, [ODbL](https://opendatacommons.org/licenses/odbl/).
