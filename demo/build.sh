#!/usr/bin/env bash
# Builds demo/out/index.html: maps drawn by `gtx render`, and what other `gtx` commands print,
# all from the Natural Earth fixtures. Every command on the page is run as shown, from
# demo/out, by the gtx in build/ (built first when it is missing).
#
# Usage: demo/build.sh [--open]
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
out="$root/demo/out"
page="$out/index.html"

if [[ ! -x "$root/build/gtx" ]]; then
  echo "building build/gtx" >&2
  (cd "$root" && blood build gtx.main -o build/gtx)
fi
export PATH="$root/build:$PATH"

rm -rf "$out"
mkdir -p "$out/maps"
cp "$root"/tests/fixtures/ne/{countries,lakes,rivers,places}.geojson "$root/tests/fixtures/ne/places.csv" \
  "$root/tests/fixtures/invalid/broken.geojson" "$out/"
cd "$out"

esc() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

# Runs each command, and writes it with what it printed: standard output as it is, standard
# error marked, then the exit status when it is not 0.
run_all() {
  local cmd status
  for cmd in "$@"; do
    printf '<span class="cmd"><span class="prompt">$ </span>%s</span>\n' "$(printf '%s' "$cmd" | esc)"
    status=0
    bash -c "$cmd" > .stdout 2> .stderr || status=$?
    if [[ -s .stdout ]]; then esc < .stdout; fi
    if [[ -s .stderr ]]; then printf '<span class="err">%s</span>\n' "$(esc < .stderr)"; fi
    if (( status != 0 )); then printf '<span class="status">exit status %s</span>\n' "$status"; fi
  done
  rm -f .stdout .stderr
}

# map FILE TITLE TEXT COMMAND...: a map the last command draws as maps/FILE.
map() {
  local file="$1" title="$2" text="$3"
  shift 3
  echo "  map $file" >&2
  {
    printf '<figure>\n<a href="maps/%s"><img src="maps/%s" alt="%s"></a>\n' "$file" "$file" "$title"
    printf '<figcaption><h3>%s</h3><p>%s</p>\n<pre>' "$title" "$text"
    run_all "$@"
    printf '</pre></figcaption>\n</figure>\n'
  } >> "$page"
}

# term TITLE TEXT COMMAND...: commands and what they print.
term() {
  local title="$1" text="$2"
  shift 2
  echo "  $title" >&2
  {
    printf '<div class="term">\n<h3>%s</h3>\n' "$title"
    if [[ -n "$text" ]]; then printf '<p>%s</p>\n' "$text"; fi
    printf '<pre>'
    run_all "$@"
    printf '</pre>\n</div>\n'
  } >> "$page"
}

section() { printf '<section id="%s">\n<h2>%s</h2>\n<p class="lede">%s</p>\n<div class="%s">\n' "$1" "$2" "$3" "$4" >> "$page"; }
end_section() { printf '</div>\n</section>\n' >> "$page"; }

version="$(gtx --version)"
commit="$(git -C "$root" rev-parse --short HEAD 2>/dev/null || echo "no commit")"
if [[ -n "$(git -C "$root" status --porcelain 2>/dev/null)" ]]; then commit="$commit, with uncommitted changes"; fi
built="$(date '+%Y-%m-%d %H:%M')"

cat > "$page" <<HTML
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GroundTruth: $version</title>
<style>
  :root { --ink: #22252a; --muted: #5f6670; --rule: #e3e1dc; --paper: #fbfaf7; --term: #1d2024; --term-ink: #e6e3dc; }
  * { box-sizing: border-box; }
  body { margin: 0; font: 16px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; color: var(--ink); background: var(--paper); }
  header, section, footer { max-width: 1280px; margin: 0 auto; padding: 0 28px; }
  header { padding-top: 40px; padding-bottom: 8px; }
  header h1 { margin: 0; font-size: 34px; letter-spacing: -0.01em; }
  header h1 span { color: var(--muted); font-weight: 400; }
  header p { max-width: 820px; color: var(--muted); }
  nav { margin: 18px 0 0; display: flex; gap: 18px; flex-wrap: wrap; font-size: 15px; }
  nav a { color: var(--ink); text-decoration: none; border-bottom: 1px solid var(--rule); }
  section { border-top: 1px solid var(--rule); margin-top: 40px; padding-top: 8px; }
  h2 { font-size: 24px; margin: 18px 0 4px; }
  h3 { font-size: 17px; margin: 0 0 4px; }
  .lede { color: var(--muted); max-width: 820px; margin-top: 0; }
  code { font: 14px ui-monospace, "SF Mono", Menlo, monospace; background: #efede8; padding: 1px 4px; border-radius: 3px; }
  .maps { display: grid; grid-template-columns: repeat(auto-fill, minmax(560px, 1fr)); gap: 28px; }
  .maps .wide { grid-column: 1 / -1; }
  figure { margin: 0; background: #fff; border: 1px solid var(--rule); border-radius: 6px; overflow: hidden; }
  figure img { display: block; width: 100%; height: auto; border-bottom: 1px solid var(--rule); }
  figcaption { padding: 14px 16px 16px; }
  figcaption p { margin: 0 0 10px; color: var(--muted); font-size: 15px; }
  pre { margin: 0; padding: 12px 14px; background: var(--term); color: var(--term-ink); border-radius: 5px; overflow: auto;
        font: 13px/1.45 ui-monospace, "SF Mono", Menlo, monospace; white-space: pre; }
  .term pre { max-height: 560px; }
  .cmd { color: #fff; font-weight: 600; }
  .prompt { color: #7fb685; }
  .err { color: #e8b86d; }
  .status { color: #ff8a80; }
  .terms { display: grid; grid-template-columns: repeat(auto-fill, minmax(620px, 1fr)); gap: 24px; }
  .term p { margin: 0 0 8px; color: var(--muted); font-size: 15px; }
  footer { color: var(--muted); font-size: 14px; padding-top: 24px; padding-bottom: 48px; border-top: 1px solid var(--rule); margin-top: 48px; }
</style>
</head>
<body>
<header>
<h1>GroundTruth <span>$version</span></h1>
<p>Maps and command output from the <code>gtx</code> command line, made from the 1:110m Natural Earth
layers in <code>tests/fixtures/ne</code>. Every map and every block of output here comes from running the
commands shown, in <code>demo/out</code>, when <code>demo/build.sh</code> built this page. In the output,
<span style="color:#b07a1e">amber</span> is standard error.</p>
<nav><a href="#maps">Maps</a><a href="#layers">Working with layers</a><a href="#crs">Coordinate reference systems</a><a href="#history">The op log</a><a href="#errors">When something is wrong</a><a href="#reference">Reference</a></nav>
</header>
HTML

echo "maps" >&2
section maps "Maps" "<code>gtx render</code> draws GeoJSON and CSV layers as SVG or PNG. A MapLibre style says how; <code>demo/world/style.json</code> is the one most of these use, and <code>--crs</code> redraws it in any projection GroundTruth has. Click a map to see it at full size." maps
map equal-earth.svg "Equal Earth, from a style" \
  "The style in <code>demo/world/style.json</code>: its <code>gtx:sphere</code> and <code>gtx:graticule</code> sources, countries coloured by <code>MAPCOLOR7</code> with a <code>match</code> expression, capitals filtered with <code>gtx:where</code>, and labels that give way to each other by rank. Its <code>gtx:crs</code> is Equal Earth." \
  "gtx render --style ../world/style.json -o maps/equal-earth.svg --width 1200"
map globe.png "An orthographic globe, as PNG" \
  "The same style, from a PROJ string. The data is cut at the horizon, and countries just past it are not labelled. PNG labels are drawn from the built-in font." \
  "gtx render --style ../world/style.json -o maps/globe.png --crs \"+proj=ortho +lat_0=30 +lon_0=10\" --width 800"
map europe.svg "Europe in LAEA" \
  "EPSG:3035, the equal-area CRS for European statistics, framed with a longitude/latitude box." \
  "gtx render --style ../world/style.json -o maps/europe.svg --crs EPSG:3035 --bbox -12,34,42,71 --width 900"
map mollweide.svg "Mollweide" "ESRI:54009, an equal-area world map with an elliptical outline." \
  "gtx render --style ../world/style.json -o maps/mollweide.svg --crs ESRI:54009"
map natural-earth.svg "Natural Earth" "ESRI:54077, a compromise projection with rounded corners." \
  "gtx render --style ../world/style.json -o maps/natural-earth.svg --crs ESRI:54077"
map arctic.svg "The Arctic" "EPSG:3995, polar stereographic, framed from 50°N." \
  "gtx render --style ../world/style.json -o maps/arctic.svg --crs EPSG:3995 --bbox -180,50,180,90 --width 700"
map antarctic.svg "The Antarctic" "EPSG:3031, with Antarctica closed around the pole." \
  "gtx render --style ../world/style.json -o maps/antarctic.svg --crs EPSG:3031 --bbox -180,-90,180,-55 --width 700"
map default.svg "Without a style" \
  "Each INPUT is drawn in plain colours by its kind of geometry, lakes as water because of the file's name, and labelled from a name-like field." \
  "gtx render countries.geojson lakes.geojson rivers.geojson places.geojson -o maps/default.svg --crs EPSG:8857"
map big-cities.svg "Commands piped together" \
  "<code>filter</code> keeps the cities of more than ten million, <code>reproject</code> writes them in Mollweide, and <code>render</code> reads that back, CRS and all." \
  "gtx filter places.geojson --where \"pop_max > 1e7\" | gtx reproject - big-cities.geojson --to ESRI:54009" \
  "gtx render countries.geojson big-cities.geojson -o maps/big-cities.svg --crs ESRI:54009"
map africa.svg "Clipped to a box" \
  "<code>clip</code> keeps what is inside a box and cuts what crosses its edge, here drawn in an azimuthal equal-area projection centred on Africa." \
  "gtx clip countries.geojson africa.geojson --bbox -20,-36,55,38" \
  "gtx render africa.geojson -o maps/africa.svg --crs \"+proj=laea +lat_0=0 +lon_0=17\" --width 700"
map coarse.svg "Simplified" \
  "<code>simplify</code> with a tolerance of 1.5°: Douglas–Peucker, ring by ring. Every ring keeps at least four positions, so no country vanishes, but a few rings come to cross themselves or another part of the same country, as <code>validate</code> shows." \
  "gtx simplify countries.geojson coarse.geojson --tolerance 1.5" \
  "gtx validate coarse.geojson" \
  "gtx render coarse.geojson -o maps/coarse.svg --crs EPSG:8857"
end_section

echo "layers" >&2
section layers "Working with layers" "Layer commands read GeoJSON, GeoJSON sequences and CSV, and write the same. A summary goes to standard error, so that the layer itself can go to standard output and on to the next command." terms
term "Describing a layer" "" \
  "gtx info countries.geojson" \
  "gtx info places.csv"
term "Checking geometry" "Natural Earth has two genuine self-intersections. <code>broken.geojson</code> has one feature for each kind of problem, and the first, a valid square, passes." \
  "gtx validate countries.geojson" \
  "gtx validate broken.geojson"
term "Clipping, filtering and selecting" "" \
  "gtx clip countries.geojson europe.geojson --bbox -25,34,45,72" \
  "gtx filter places.csv --where \"pop_max > 1e7\" | gtx select - big.tsv --fields name,adm0name,pop_max" \
  "head -6 big.tsv"
term "Measuring" "Areas and lengths are on the sphere for longitude/latitude data. Three commands in a pipe: the areas, then centroids so that the CSV has a point per row, then the fields to keep." \
  "gtx area countries.geojson --unit km2 | gtx centroid - --inside | gtx select - areas.csv --fields NAME,area --digits 3" \
  "head -6 areas.csv" \
  "gtx length rivers.geojson --unit km | gtx info -"
term "Reports as JSON" "<code>--json</code> gives the same report for programs." \
  "gtx info lakes.geojson --json"
end_section

echo "crs" >&2
section crs "Coordinate reference systems" "A CRS is an EPSG or ESRI code, <code>OGC:CRS84</code>, or a PROJ string. Writing GeoJSON in anything but longitude/latitude says so, as RFC 7946 does not allow it; GeoJSON sequences and CSV cannot carry a CRS at all." terms
term "Reprojecting" "" \
  "gtx reproject countries.geojson laea.geojson --to EPSG:3035" \
  "gtx info laea.geojson" \
  "gtx reproject places.csv places-3857.csv --to EPSG:3857 --digits 1" \
  "head -3 places-3857.csv"
term "Describing a CRS" "" \
  "gtx crs EPSG:3035" \
  "gtx crs \"+proj=ortho +lat_0=30 +lon_0=10\"" \
  "gtx crs EPSG:32633 --json"
end_section

echo "history" >&2
# The op log's own copy of places.csv, which the last of these changes.
cp places.csv cities.csv
section history "The op log" "With <code>--log</code>, or <code>GTX_LOG</code>, an operation adds a line of JSON to an op log: what it was given, what it read and wrote, with the BLAKE3 hash of each file, its report, who ran it (<code>GTX_ACTOR</code>), where and when. <code>gtx log</code> shows a log, and <code>gtx replay</code> runs it again, checking that the same inputs still make the same outputs. <code>cities.csv</code> is a copy of <code>places.csv</code>." terms
term "Recording operations" "A person clips Europe, a script picks the largest cities and pipes them to a reprojection, and an agent measures Europe. Each command adds a line to <code>ops.jsonl</code>." \
  "gtx clip countries.geojson europe.geojson --bbox -25,34,45,72 --log ops.jsonl" \
  "export GTX_LOG=ops.jsonl GTX_ACTOR=script:cities; gtx filter cities.csv --where \"pop_max > 5e6\" --quiet | gtx reproject - cities-8857.geojson --to EPSG:8857 --quiet" \
  "GTX_LOG=ops.jsonl GTX_ACTOR=agent:claude gtx area europe.geojson europe-areas.geojson --unit km2 --quiet" \
  "GTX_ACTOR=claude gtx info europe.geojson --log ops.jsonl" \
  "head -1 ops.jsonl"
term "Showing a log" "Each operation as the command that runs it again, when it ran, who ran it, the directory it ran in, and the files it read and wrote, with the start of each hash. What the filter wrote to standard output is what the reprojection read." \
  "gtx log ops.jsonl"
term "As a script" "Each operation by its key, so the script fails rather than run an operation whose parameters have changed, in the directory it ran in, with the pipe put back." \
  "gtx log ops.jsonl --script"
term "Replaying" "<code>--check</code> writes nothing: what an operation would write is kept in memory for the operations after it. Without it, the files are made again." \
  "rm europe-areas.geojson cities-8857.geojson" \
  "gtx replay ops.jsonl --check" \
  "ls europe-areas.geojson" \
  "gtx replay ops.jsonl" \
  "ls europe-areas.geojson"
term "From another directory" "Each entry's relative paths are taken from the directory it ran in, so a log replays from anywhere, and names each file as it is found from there." \
  "cd .. && gtx replay out/ops.jsonl --check"
term "When a replay differs" "The first operation that reads or would make something else stops the replay, before it writes anything." \
  "echo \"Atlantis,Atlantis,Admin-0 capital,6000000,-30,35\" >> cities.csv" \
  "gtx replay ops.jsonl --check" \
  "sed 's/\"cut\":14/\"cut\":13/' ops.jsonl > edited.jsonl" \
  "gtx replay edited.jsonl --check --quiet"
end_section

echo "errors" >&2
section errors "When something is wrong" "Errors are one line, <code>error[code]: message</code>, with a stable code and a hint where there is one. A mistake in the arguments exits with status 2; a failure, such as a file that cannot be read, with 1." terms
term "Mistakes in the arguments" "" \
  "gtx clp countries.geojson" \
  "gtx clip countries.geojson --box -25,34,45,72" \
  "gtx clip countries.geojson --bbox 45,34,-25,72" \
  "gtx area countries.geojson --unit km3"
term "Expressions, data and files" "" \
  "gtx filter places.csv --where \"pop > 1e7\"" \
  "gtx filter countries.geojson --where \"POP_EST > '1e7' and CONTINENT = 'Asia'\"" \
  "gtx info countries.shp" \
  "gtx info nowhere.geojson" \
  "gtx render countries.geojson -o world.jpg" \
  "gtx crs EPSG:999999"
end_section

echo "reference" >&2
section reference "Reference" "What <code>gtx</code> says about itself." terms
term "gtx" "" "gtx"
term "A command's help" "" "gtx help clip"
term "Operations" "Each is a versioned entry in a registry, with its parameters as JSON Schema, for programs and for the notebook and web tools to come." \
  "gtx ops" \
  "gtx ops clip"
term "The CRS registry" "" "gtx crs"
term "Rendering" "" "gtx help render"
term "Replaying" "" "gtx help replay"
end_section

cat >> "$page" <<HTML
<footer>Built $built by <code>demo/build.sh</code> with $version, from commit $commit.</footer>
</body>
</html>
HTML

echo "wrote $page" >&2
if [[ "${1:-}" == "--open" ]]; then open "$page"; fi
