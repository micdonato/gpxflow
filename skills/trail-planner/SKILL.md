---
name: trail-planner
description: Plan a hike from a natural-language request. Finds trails with the AllTrails MCP, rebuilds the route from OpenStreetMap with the gpxflow CLI, writes a GPX for Organic Maps, and gives a dated conditions brief; or sets a trail up in gpxflow's map page for the user to run. Use when the user asks for a hike, a trail, a GPX, the current conditions on a trail, or to export / set up / open an AllTrails trail in gpxflow.
---

# Trail planner

AllTrails is for **discovery only**: its MCP gives names, stats and description text, never
coordinates or geometry. Every coordinate comes from OpenStreetMap through `gpxflow`, and
AllTrails' numbers are only targets to validate against.

Setup, if the AllTrails tools are missing: installed as the gpxflow plugin, the plugin brings
them (`/mcp` shows `alltrails`; it may need enabling there). Otherwise:
`claude mcp add alltrails --transport http https://www.alltrails.com/mcp`. Any AllTrails tools
will do (a claude.ai AllTrails connector too): use whichever are available.

Where this file says `gpxflow …`, run the CLI from the plugin's own copy:
`uv run -q --no-dev --frozen --project "${CLAUDE_PLUGIN_ROOT}" gpxflow …`. Inside the gpxflow
repo itself (no plugin), `uv run gpxflow …`; or plain `gpxflow …` if it's installed. It needs
[uv](https://docs.astral.sh/uv/): if `uv` is missing, tell the user to install it
(`curl -LsSf https://astral.sh/uv/install.sh | sh`, or `brew install uv`) and stop. The first
run sets up its Python environment, which takes a minute.

## Set it up in gpxflow (when asked to export, set up or open a trail there)

The user runs it and adjusts it in the page; you don't build, write a GPX or brief conditions.
1. Find the trail and its details as in step 1 (a named trail: confirm it's the right one if the
   search returns several). Pull the segment names as in step 2.
2. Open the page with the options filled in (metres; `route_type_enum` L = loop,
   O = out-and-back, P = point-to-point):
   ```sh
   gpxflow open --name "<AllTrails name>" --area "<park>" --type loop \
     --length <length_meters> --gain <elevation_gain_meters> --max-ele <elevation_max_meters> \
     --segment-name "<trail>" ...
   ```
   It starts the page if it isn't running, opens the browser and prints the link. If it says it
   couldn't open a browser (a shell without the desktop's display, common on Linux), the page
   is still running: say so plainly and give the link to click. Give `--start`
   and `--start-name` only for a trailhead AllTrails names that `resolve` finds cleanly (step 3);
   otherwise the page starts at the trailhead nearest the trail. Don't pass `--require-segments`
   or `--fit-length`: they are the user's to tick if a run strays.
3. Tell the user, in one or two lines: the page is open with <trail>'s numbers, press Run, and
   compare with AllTrails' map; if a run strays, tick **Walk every named trail**. Give the link.

## 1. Find the trail

- Parse the request: place, distance, gain, route shape, difficulty, dogs/kids, date.
- Convert units before calling AllTrails: 1 mi = 1609.34 m, 1 ft = 0.3048 m.
- `search_trails_by_name` when a trail is named; `find_trails_near_location` or
  `find_trails_within_bounds` otherwise. Show up to five candidates (name, park, length, gain,
  route type), best fit first, and let the user pick. Skip the list only when the user named
  the trail and the search returns that one trail; a close fit to a described hike (place,
  length, shape) is still a list.
- `get_trail_details` on the pick. Keep: name, park, `length_meters`, `elevation_gain_meters`,
  `elevation_max_meters`, `route_type_enum` (L = loop, O = out-and-back, P = point-to-point),
  and the description / getting-there / tips text.

## 2. Extract hints (your job, not the CLI's)

From the name and the text, pull out:
- **trailhead** name ("… from Stanford Avenue Staging Area", parking lots named in getting-there);
- **anchors**: summits, lakes, waterfalls, viewpoints the route visits;
- **segment names**: named trails the description says it uses ("Peak Trail", "Hidden Valley Trail"),
  **in the order the route walks them** (AllTrails' order);
- for point-to-point, the **end** trailhead.

Don't invent hints the text doesn't support.

## 3. Resolve names to coordinates

**The start is optional.** Without `--start`, `build --area "<park>"` starts at the trailhead
nearest the first trail the AllTrails name lists (names list trails in walking order), the
same as serve's blank Start. Use that by default. Give `--start` only when the trailhead is
easy to find: the name or getting-there text names it and `resolve` returns it as a clear
top candidate. If `resolve` can't find it, don't guess coordinates: fall back to `--area`.

For "X via Y" names (`Berry Creek Falls Trail via Skyline to the Sea Trail`) the start reads
the name one of two ways: on Y nearest X, or nearest X itself. `--start-side auto` (default)
keeps the one whose walk to X and back is nearer `--length`; the JSON `notes` say which and
why. If the user says AllTrails starts elsewhere, rerun with `--start-side via` or `first`.
Notes also say when a named trail is closed in OSM (`access=no`): tell the user; gpxflow won't
route on it, and an anchor behind closed trails is dropped with a warning saying so.

```
gpxflow resolve "<trailhead>" --area "<park>" --kind trailhead --json
gpxflow resolve "<summit>" --area "<park>" --kind peak --max-ele <max m> --json
```

Candidates come back ranked by `score` (name similarity, +10 for the right kind; peaks lose
points for elevation far from `--max-ele`). If the top two are close in score and more than a
few hundred metres apart, **ask the user** which one, showing name, kind and an OSM link
(`https://www.openstreetmap.org/<osm>`). Never pick a trailhead silently when it's ambiguous.

## 4. Build the GPX

```
gpxflow build --name "<AllTrails name>" (--area "<park>" | --start LAT,LON --start-name "<trailhead>") \
  --type loop|out-and-back|point-to-point --length <m> --gain <m> --max-ele <m> \
  [--end LAT,LON] [--anchor-name "<summit>"] [--anchor LAT,LON] [--segment-name "<trail>" …] [--exclude "<trail>" …] \
  [--require-segments] [-o <dir or file.gpx>] --json
```

The JSON gives `gpx` (path), `source` (`brouter` or `graph`), `validation` (length and gain,
each with `actual`, `target`, `delta`, `relative`, `ok`), `brouter_ascend`, `direction`,
`start`/`start_name` (when picked from `--area`: name it in the brief), `segments` (per named trail: `used_m`, `network_m`, `found` in OSM, `used`), `strayed`,
`warnings`. Don't pass `--require-segments` on the first run.

Always pass `-o`: the folder the user named, else `"$HOME/Downloads"`. **Never the scratchpad or any
temp folder**: it is wiped, and the GPX is what the user came for. Reruns overwrite the same file.

- `source: graph` means BRouter failed or strayed: the track has **no elevation** and gain is
  unvalidated. Say so.
- **`strayed: true`** (length or gain misses, or a named trail goes unused): the first warning
  says how. Show the user the deltas and the missing trails, and **ask** whether to rerun with
  `--require-segments` (routes through every `--segment-name` end to end, in the given order).
  Never rerun with it on your own. A trail marked `found: false` is not in OSM under that name:
  say so, it is skipped even when required.
- **Still strayed with `--require-segments`, on length**: the warning explains it (AllTrails
  likely uses a trail it doesn't name, or the route skips a stretch). Show the user, suggest
  checking AllTrails' map for that trail (add it as `--segment-name`) or a detour to skip, and
  **ask** whether to rerun with `--fit-length` (loops and point-to-point only).
- **"The named trails don't make a loop on their own"** (with `--require-segments`): the route
  goes out and comes back the same way, so it is not AllTrails' loop. Tell the user, ask them to
  find the return trail on AllTrails' map, and rerun with it added as a `--segment-name`. Don't
  guess the trail.
- **The route uses a trail the hike doesn't** (the user says so, or AllTrails' map shows it
  stays off it): rerun with `--exclude "<trail>"` (repeat), which never routes on it. A trail
  can't be both a `--segment-name` and excluded.
- **The user wants to walk it the other way**: rerun with `--reverse`. Same route, GPX flipped,
  trailhead waypoint unchanged; the deltas still compare with AllTrails' own direction.
- Otherwise, if length misses by more than 10 %, try once more with better hints (an `--anchor`
  at the resolved summit), then report what you got. Don't loop.
- For a second look, `--debug DIR` writes GeoJSON layers (`candidates.geojson`,
  `brouter.geojson`, …) the user can open in geojson.io.

## 5. Conditions

Search, in this order, and keep the **publication date** of everything you use:
1. the land manager's own site (park district, state park, national forest): closures, alerts;
2. recent trip reports (last 30 days);
3. fire restrictions, burn bans, smoke/air quality;
4. trail or road closures, construction, washouts.

`get_trail_weather_overview` covers the weather.

## 6. The brief

- Trail: name, park, AllTrails link if the MCP gave one.
- **OSM vs AllTrails side by side**: length and gain, with deltas and the tolerances (±10 % length,
  ±20 % gain). Report BRouter's filtered ascend too.
- For loops: state which way the GPX runs. Direction is arbitrary (AllTrails doesn't say) unless
  segments were required: then it follows their order.
- GPX path, and: "Import into your map app (Organic Maps, Goat Maps, …): open the file on the phone, or share it to the app."
- Conditions, each item with **source and date**. Undated items go in a separate list marked
  "undated, not treated as current". If nothing recent turned up, say
  "nothing recent found (searched: …)" and name the searches.
- Link to the land manager's page.
- Every warning from the build JSON, in plain words.
