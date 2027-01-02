#!/usr/bin/env bash
# Draws the maps in docs/user_guide/images with the gtx in build/ (built first when it is
# missing). Each map is drawn by the commands the guide shows for it, run in a scratch
# directory set up as the guide asks its readers to set theirs up: the Natural Earth layers
# of tests/fixtures/ne and the Earth's elevation, with the guide's styles beside them. One
# map is of a file on the web, so the script needs a network. The web maps are drawn by
# MapLibre GL JS in headless Chrome, by tools/publish/shoot.py, which needs Google Chrome and
# uv; without them, their pictures are left as they are.
#
# Usage: docs/make-images.sh [--open]
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
images="$root/docs/user_guide/images"

if [[ ! -x "$root/build/gtx" ]]; then
  echo "building build/gtx" >&2
  (cd "$root" && blood build gtx.main -o build/gtx)
fi
export PATH="$root/build:$PATH"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp "$root"/tests/fixtures/ne/*.geojson "$root/tests/fixtures/ne/places.csv" \
  "$root/assets/earth/elevation.tif" "$root"/docs/user_guide/styles/*.json "$work/"
mkdir -p "$images"
cd "$work"

# map FILE COMMAND...: runs the commands, the last of which draws FILE, and keeps FILE. What
# a command prints is shown only when it fails.
map() {
  local file="$1" cmd
  shift
  echo "  $file" >&2
  for cmd in "$@"; do
    if ! bash -c "$cmd" > .out 2>&1; then
      echo "failed: $cmd" >&2
      cat .out >&2
      exit 1
    fi
  done
  cp "$file" "$images/$file"
}

echo "maps" >&2

# Quickstart
map europe.svg \
  "gtx clip countries.geojson europe.geojson --bbox -25,34,45,72" \
  "gtx render europe.geojson -o europe.svg --crs EPSG:3035 --width 800"

# Drawing maps
map countries.svg "gtx render countries.geojson -o countries.svg"
map layers.svg \
  "gtx render countries.geojson lakes.geojson rivers.geojson places.geojson -o layers.svg --crs EPSG:8857"
map globe.png \
  "gtx render --style world.json -o globe.png --crs \"+proj=ortho +lat_0=30 +lon_0=10\" --width 700"
map arctic.svg \
  "gtx render --style world.json -o arctic.svg --crs EPSG:3995 --bbox -180,50,180,90 --width 600"
map africa.svg \
  "gtx render --style world.json -o africa.svg --crs \"+proj=laea +lat_0=0 +lon_0=17\" --bbox -20,-36,55,38 --width 600"
map bering.svg \
  "gtx render --style world.json -o bering.svg --crs \"+proj=laea +lat_0=64 +lon_0=-170\" --bbox 160,55,200,72 --width 600"

# Map styles
map world.svg "gtx render --style world.json -o world.svg"
map income.svg "gtx render countries.geojson --style income.json -o income.svg"
map people.svg "gtx render --style people.json -o people.svg"

# Print layouts: the guide shows the first page drawn as a PDF, and pictures it as a PNG
map africa-page.png \
  "gtx layout --style world.json -o africa-page.png --dpi 120 --title \"Africa\" --crs \"+proj=laea +lat_0=0 +lon_0=17\" --bbox -20,-36,55,38 --inset --credit \"Data: Natural Earth\""
map hemispheres.png "gtx layout hemispheres.json -o hemispheres.png --dpi 120"

# Web maps: each page of one file, as a browser draws it, the first with a country's fields shown
shoot="uv run --quiet --with websockets python \"$root/tools/publish/shoot.py\""
if [[ -x "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" ]] && command -v uv > /dev/null; then
  map web-world.png \
    "gtx publish --style world.json -o world.html --title \"The World\" --credit \"Data: Natural Earth\"" \
    "$shoot world.html -o web-world.png --at 2.2/14/14 --click 18,15"
  map web-globe.png \
    "gtx publish --style world.json -o globe.html --title \"The World\" --credit \"Data: Natural Earth\" --globe" \
    "$shoot globe.html -o web-globe.png"
else
  echo "  web-world.png and web-globe.png are left as they are: they need Google Chrome and uv" >&2
fi

# Clipping and simplifying
map coarse.svg \
  "gtx simplify countries.geojson coarse.geojson --tolerance 1.5" \
  "gtx render coarse.geojson -o coarse.svg --crs EPSG:8857"
map smooth.svg \
  "gtx simplify countries.geojson smooth.geojson --tolerance 1.5 --method visvalingam" \
  "gtx render smooth.geojson -o smooth.svg --crs EPSG:8857"

# Overlay and buffers
map continents.svg \
  "gtx dissolve countries.geojson continents.geojson --by CONTINENT --stats POP_EST:sum,count" \
  "gtx render --style continents.json -o continents.svg --width 800"
map riverside.svg \
  "gtx buffer rivers.geojson near-rivers.geojson --distance \"100 km\"" \
  "gtx spatial-filter places.csv riverside.geojson --with rivers.geojson --distance \"100 km\"" \
  "gtx render --style riverside.json -o riverside.svg --crs \"+proj=laea +lat_0=0 +lon_0=17\" --bbox -20,-36,55,38 --width 600"

# Analysis
map voronoi.svg \
  "gtx filter countries.geojson europe.geojson --where \"CONTINENT = 'Europe'\"" \
  "gtx spatial-filter places.csv european-places.geojson --with europe.geojson --relation within" \
  "gtx reproject european-places.geojson european-places.fgb --to EPSG:3035" \
  "gtx voronoi european-places.fgb european-cells.fgb --mask europe.geojson" \
  "gtx delaunay european-places.fgb european-edges.fgb --edges" \
  "gtx render --style voronoi.json -o voronoi.svg --bbox -12,35,42,64 --width 700"
map borders.svg \
  "gtx boundary countries.geojson borders.geojson --neighbors" \
  "gtx render --style borders.json -o borders.svg --crs \"+proj=laea +lat_0=0 +lon_0=17\" --bbox -20,-36,55,38 --width 600"
map h3.svg \
  "gtx h3-grid lakes.geojson lake-cells.geojson --resolution 4" \
  "gtx h3-grid lakes.geojson lake-centers.geojson --resolution 4 --contain center" \
  "gtx h3-grid lakes.geojson lake-inside.geojson --resolution 4 --contain full" \
  "gtx render --style h3.json -o h3.svg --bbox 28.6,-9.2,35.2,1.2 --width 560"

# Rasters and terrain
map heights.png \
  "gtx reclassify elevation.tif classes.tif --mapping \"[-inf,0)=0;[0,500)=1;[500,2000)=2;[2000,inf]=3\" --type uint8" \
  "gtx polygonize classes.tif class-areas.geojson --field class" \
  "gtx contour elevation.tif coasts.geojson --levels -200,0" \
  "gtx render --style heights.json -o heights.png --width 800"

# Reading and writing layers: this one is fetched from flatgeobuf.org, about 2 MB of it
map counties.svg \
  "gtx render https://flatgeobuf.org/test/data/UScounties.fgb -o counties.svg --bbox -80,40,-72,45 --width 800"

rm -f .out
echo "wrote $images" >&2
if [[ "${1:-}" == "--open" ]]; then
  open "$images"
fi
