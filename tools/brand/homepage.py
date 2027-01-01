"""Writes the docs' homepage, docs/index.qmd, from homepage.qmd.in beside this file, with its
terminals, JSON and bench plot filled in.

The terminals and JSON are gtx's own output, as it printed it, kept here and colored. The bench
plot is drawn from tools/bench/bench.py's last results, in build/bench/results.json. The pictures
the page shows are readme.py's, in assets/readme, which docs/assets/readme links to.

Usage: python3 tools/brand/homepage.py
"""

import html
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
esc = html.escape


def bar(name, note="", lights=True):
    lights = '<span class="gt-lights" aria-hidden="true"><i></i><i></i><i></i></span>' if lights else ""
    note = f'<span class="gt-bar-note">{note}</span>' if note else ""
    return f'<div class="gt-bar">{lights}<span class="gt-file">{name}</span>{note}</div>'


def mark(line):
    # What a line of output says, colored: what was made, what holds and what's wrong
    s = esc(line)
    s = re.sub(r"^(wrote )(\S+?)(:| \()", r'\1<span class="gt-hot">\2</span>\3', s)
    s = re.sub(r"^(checked \d+ operations of .*)$", r'<span class="gt-good">\1</span>', s)
    s = re.sub(r"^(checked \d+:)", r'<span class="gt-good">\1</span>', s)
    s = re.sub(r"^(errors|  feature \d+ .*?: self-intersection)", r'<span class="gt-err">\1</span>', s)
    s = re.sub(r"^(error\[[a-z-]+\])", r'<span class="gt-err">\1</span>', s)
    s = re.sub(r"^(note:)", r'<span class="gt-hot">\1</span>', s)
    return s


def term(name, text, note=""):
    lines = []
    for line in text.strip("\n").split("\n"):
        if line.startswith("$ "):
            lines.append(f'<span class="gt-line gt-line-cmd"><span class="gt-dollar">$ </span>{esc(line[2:])}</span>')
        elif line == "":
            lines.append('<span class="gt-line gt-line-out gt-line-gap"></span>')
        else:
            lines.append(f'<span class="gt-line gt-line-out">{mark(line)}</span>')
    return (
        f'<div class="gt-term">{bar(name, note)}<pre class="gt-term-body"><code>'
        + "".join(lines)
        + "</code></pre></div>"
    )


TOKENS = re.compile(r'("(?:[^"\\]|\\.)*")(\s*:)?|(-?\d[\d.e+-]*|true|false|null|…)|([{}\[\],:])')


def js(text, hashes=()):
    # JSON, laid out by hand, colored: keys, strings, numbers and punctuation
    rows = []
    for line in text.strip("\n").split("\n"):
        out, at = [], 0
        for m in TOKENS.finditer(line):
            out.append(esc(line[at : m.start()]))
            if m.group(1):
                cls = "gt-k" if m.group(2) else "gt-s"
                body = esc(m.group(1))
                if any(h in m.group(1) for h in hashes):
                    body = f'<span class="gt-h">{body}</span>'
                out.append(f'<span class="{cls}">{body}</span>')
                if m.group(2):
                    out.append(f'<span class="gt-p">{esc(m.group(2))}</span>')
            elif m.group(3):
                out.append(f'<span class="gt-n">{esc(m.group(3))}</span>')
            else:
                out.append(f'<span class="gt-p">{esc(m.group(4))}</span>')
            at = m.end()
        out.append(esc(line[at:]))
        rows.append("<div>" + ("".join(out) or "&nbsp;").replace("  ", "&nbsp;&nbsp;") + "</div>")
    return '<div class="gt-entry">' + "".join(rows) + "</div>"


# ── What the terminals show (gtx's own output, as it printed it) ──────────────────────────────

VALIDATE = """
$ gtx validate countries.geojson
countries: 177 features, 2 with errors, 177 with warnings
errors
  feature 4 "United States of America": self-intersection: a ring crosses or touches itself at -140.986, 69.712
  feature 14 "Sudan": self-intersection: a ring crosses or touches itself at 33.963393, 9.464285
warnings
  wrong-orientation: the shell runs clockwise; RFC 7946 wants counterclockwise: 177 features, the first feature 0 "Fiji"
  duplicate-points: consecutive positions repeat: 4 features, the first feature 4 "United States of America"
  wrong-orientation: a hole runs counterclockwise; RFC 7946 wants clockwise: feature 25 "South Africa"
$ echo $?
1
"""

TOUR = """
$ gtx filter countries.geojson africa.gpkg --where "CONTINENT = 'Africa'"
kept 51 of 177 features
wrote africa.gpkg (51 features)
$ gtx area africa.gpkg africa.parquet --unit km2
added `area` (km2, geodesic); the total is 30042768.91 km2
wrote africa.parquet (51 features)
$ gtx reproject africa.parquet africa.fgb --to "+proj=laea +lat_0=5 +lon_0=20"
wrote africa.fgb (51 features)
$ gtx render africa.fgb lakes.geojson rivers.geojson -o africa.svg \\
    --bbox -20,-36,52,38 --width 600
read africa.fgb: the 51 of 51 features that meet the box, all 54.9 kB of it
wrote africa.svg: 600 × 644 px, in +proj=laea +lat_0=5 +lon_0=20 +x_0=0 +y_0=0 +ellps=GRS80 +units=m
"""

REMOTE = """
$ gtx clip https://flatgeobuf.org/test/data/UScounties.fgb ny.fgb --bbox -80,40,-72,45
note: GroundTruth fetches https URLs with Blood's own TLS, which has not been audited; it reads only public data that way, and sends no credentials
read https://flatgeobuf.org/test/data/UScounties.fgb: the 173 of 3221 features that meet the box, fetching 1.5 MB of 14.1 MB in 6 requests
kept 172 of 173 features; cut 37 features at the box's edge
wrote ny.fgb (172 features)
"""

RASTER = """
$ gtx reclassify elevation.tif classes.tif \\
    --type uint8 --mapping \\
    "[-inf,0)=0;[0,500)=1;[500,2000)=2;[2000,inf]=3"
wrote classes.tif (2160 × 1080 cells, 1 band of uint8)
$ gtx polygonize classes.tif class-areas.geojson \\
    --field class
made 5237 polygons
wrote class-areas.geojson (5237 features)
$ gtx contour elevation.tif coasts.geojson \\
    --levels -200,0
drew 1638 lines at 2 levels
wrote coasts.geojson (1638 features)
$ gtx render --style heights.json -o heights.png \\
    --width 800
wrote heights.png: 800 × 406 px, in EPSG:8857 (WGS 84 / Equal Earth Greenwich)
"""

LOG = """
$ gtx log ops.jsonl
ops.jsonl: 4 operations

  …
3. gtx area africa.gpkg africa.parquet --unit km2
   2026-12-29T22:11:50.971Z, by user, in 2 ms
   ran in /home/ana/gt-tour
   read africa.gpkg: 90.1 kB, blake3 574a3a10
   wrote africa.parquet: 30.2 kB, blake3 46c6eeb9
  …
$ gtx replay ops.jsonl --check
checked 1: gtx validate countries.geojson
checked 2: gtx filter countries.geojson africa.gpkg --where 'CONTINENT = '\\''Africa'\\'''
checked 3: gtx area africa.gpkg africa.parquet --unit km2
checked 4: gtx reproject africa.parquet africa.fgb --to '+proj=laea +lat_0=5 +lon_0=20'
checked 4 operations of ops.jsonl: each still reads what it read, and makes what it made
"""

ENTRY = """
{
  "gtx": "0.1.0",
  "op": "vector.area@1",
  "params": {"unit": "km2"},
  "cwd": "/home/ana/gt-tour",
  "input": "africa.gpkg",
  "output": "africa.parquet",
  "read": [{"path": "africa.gpkg", "size": 90112, "read": 90112,
            "blake3": "574a3a10fcff4a4b35702af8…"}],
  "wrote": [{"path": "africa.parquet", "size": 30155,
             "blake3": "46c6eeb95c6cd051c94d1ede…"}],
  "report": {"op": "vector.area@1", "features_in": 51, "features_out": 51,
             "field": "area", "unit": "km2", "method": "geodesic",
             "total": 30042768.913100537},
  "actor": "user",
  "at": "2026-12-29T22:11:50.971Z",
  "ms": 2
}
"""

AGENTS = """
$ gtx area africa.gpkg africa.parquet --unit km2 --json 2>/dev/null
{"op":"vector.area@1","features_in":51,"features_out":51,"field":"area","unit":"km2","method":"geodesic","total":30042768.913100537}
$ gtx filter places.geojson --where "pop_max > 5e6" | gtx reproject - big.fgb --to EPSG:8857
kept 38 of 243 features
wrote big.fgb (38 features)
$ gtx filter countries.geojson out.fgb --where "x > 1"
error[filter-where]: there is no field `x`; for text, use single quotes: 'x'
  x > 1
  ^
run `gtx help filter` for usage
$ echo $?
2
"""

OPS = """
{
  "id": "vector.area",
  "version": 1,
  "key": "vector.area@1",
  "command": "area",
  "summary": "Adds a field with the area of each feature.",
  "output": "layer",
  "hints": {"readOnly": false, "destructive": false,
            "idempotent": true, "deterministic": true},
  "params": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {
      "field": {"type": "string", "default": "area"},
      "unit": {"type": "string", "enum": ["m2", "km2", "ha"], "default": "m2"},
      "method": {"type": "string", "enum": ["geodesic", "planar"],
                 "default": "geodesic"}
    },
    "additionalProperties": false
  },
  "examples": [{"description": "Add each country's area in square kilometers.",
                "command": "gtx area countries.geojson areas.csv --unit km2", …}]
}
"""

INSTALL = """
$ curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version 0.0.25
$ export PATH="$HOME/.blood/bin:$PATH"
$ git clone https://github.com/rich-iannone/groundtruth.git
$ cd groundtruth
$ blood pkg fetch
$ blood build gtx.main -o build/gtx
$ build/gtx --version
gtx 0.1.0
$ app/bundle.sh --open
"""



def bench_plot(results):
    # Each job a dot on a log scale of gtx's time over ogr2ogr's, from 1/16 to 2.83, stacked in
    # rows where dots would touch
    jobs = sorted(results["results"], key=lambda j: j["ratio"])
    lo, hi = -4.0, 1.5
    x = lambda v: (math.log2(v) - lo) / (hi - lo) * 100
    rows, dots = [], []
    for i, j in enumerate(jobs):
        at = x(j["ratio"])
        for k, last in enumerate(rows):
            if at - last >= 1.55:
                rows[k] = at
                row = k
                break
        else:
            rows.append(at)
            row = len(rows) - 1
        kind = j["job"].split()[0]
        t = f"{j['job']}: {j['gtx_s']:.2f} s, against ogr2ogr's {j['ogr_s']:.2f} s ({j['ratio']:.2f}×)"
        dots.append(f'<i class="gt-dot gt-dot-{kind}" style="--x:{at:.2f}%;--row:{row};--i:{i}" title="{esc(t)}"></i>')
    mean = math.exp(sum(math.log(j["ratio"]) for j in jobs) / len(jobs))
    ticks = [(1 / 16, "1/16"), (1 / 8, "1/8"), (1 / 4, "1/4"), (1 / 2, "1/2"), (1, "1"), (2, "2")]
    label = (
        f"The {len(jobs)} jobs' times, as a fraction of ogr2ogr's, on a log scale: from "
        f"{jobs[0]['ratio']:.2f} to {jobs[-1]['ratio']:.2f}, with a geometric mean of {mean:.2f}"
    )
    lines = [
        f'<div class="gt-bench-plot" style="--gt-limit:{x(2):.2f}%" role="img" aria-label="{esc(label)}">',
        f'<span class="gt-rule gt-rule-mean" style="--x:{x(mean):.2f}%"><span>mean {mean:.2f}</span></span>',
        f'<span class="gt-rule" style="--x:{x(1):.2f}%"><span>as fast</span></span>',
        f'<span class="gt-rule gt-rule-limit" style="--x:{x(2):.2f}%"><span>2×</span></span>',
        *(f'<span class="gt-tick" style="--x:{x(v):.2f}%">{s}</span>' for v, s in ticks),
        "".join(dots),
        "</div>",
    ]
    return "\n".join(lines) + "\n"


results = ROOT / "build/bench/results.json"
if not results.exists():
    sys.exit(f"no {results.relative_to(ROOT)}: run tools/bench/bench.py first")
BENCH = bench_plot(json.loads(results.read_text()))

page = (HERE / "homepage.qmd.in").read_text()
fills = {
    "VALIDATE": term("zsh — ~/gt-tour", VALIDATE),
    "TOUR": term("zsh — ~/gt-tour", TOUR),
    "RASTER": term("zsh — ~/gt-tour", RASTER),
    "REMOTE": term("zsh", REMOTE),
    "LOG": term("zsh — ~/gt-tour", LOG, "entries 1, 2 and 4 left out"),
    "ENTRY": js(ENTRY, hashes=("574a3a10", "46c6eeb9")),
    "AGENTS": term("zsh — ~/gt-tour", AGENTS),
    "OPS": js(OPS),
    "INSTALL": term("zsh", INSTALL),
    "BENCH": BENCH,
}
for k, v in fills.items():
    assert page.count("{{" + k + "}}") == 1, k
    page = page.replace("{{" + k + "}}", v)
assert "{{" not in page
(ROOT / "docs/index.qmd").write_text(page)
print(f"wrote docs/index.qmd ({len(page):,} characters)")
