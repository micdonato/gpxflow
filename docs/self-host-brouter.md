# Self-hosting BRouter

`gpxflow` uses the public BRouter at `https://brouter.de/brouter` by default. It's a volunteer
service: for heavy use, or when it's down, run your own.

## 1. Build and run

```sh
git clone https://github.com/abrensch/brouter.git
cd brouter
docker build -t brouter .
mkdir -p segments4
docker run -d --name brouter -p 17777:17777 \
  -v "$PWD/segments4:/segments4" -v "$PWD/misc/profiles2:/profiles2" brouter
```

The profiles directory must contain `hiking-mountain.brf` (it ships in `misc/profiles2`), or
whatever profile you set as `brouter_profile`.

## 2. Download segments

Routing data comes in 5° × 5° tiles named by their south-west corner, from
<https://brouter.de/brouter/segments4/>. The San Francisco Bay Area (lon −125…−120,
lat 35…40) is `W125_N35.rd5`:

```sh
curl -o segments4/W125_N35.rd5 https://brouter.de/brouter/segments4/W125_N35.rd5
```

Tile name for a point: west edge = `floor(lon / 5) * 5`, south edge = `floor(lat / 5) * 5`,
written `E`/`W` and `N`/`S` with no sign. A route that crosses a tile edge needs both tiles.
Segments are rebuilt weekly; re-download to pick up OSM edits.

## 3. Point gpxflow at it

```sh
export GPXFLOW_BROUTER_URL=http://localhost:17777/brouter
```

or in `~/.config/gpxflow/config.toml`:

```toml
brouter_url = "http://localhost:17777/brouter"
```

Check it answers before building:

```sh
curl "$GPXFLOW_BROUTER_URL?lonlats=-121.9087,37.5043|-121.8809,37.5126&profile=hiking-mountain&format=geojson" | head -c 300
```
