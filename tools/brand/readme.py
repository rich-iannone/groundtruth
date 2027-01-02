"""Draws the README's pictures into assets/readme, each in light and dark:

- `hero`: the world's countries in four CRSs, each morphing into the next as the
  `gtx reproject` that makes it types in. The coordinates are gtx's own: the layers are
  simplified, filtered and reprojected by the gtx in build/, and only scaled to fit here.
- `projections`: six maps `gtx render` draws of the same layers, each in another CRS.
- `app-globe`, `app-map` and `app-table`: GroundTruth's window, as `GroundTruth --screenshot`
  takes it, over the Earth in assets/earth.
- `app-health`: the window with the places' x and y swapped, by `gtx swap-xy`, and their
  health checked, which finds them so.
- `app-sized`: the countries colored by continent, with circles sized by population.
- `app-bookmarks`: the globe at the last of three bookmarks kept.
- `app-alps`: the flat map at the second of them, the Alps, with the streets' main roads, fetched
  from OpenFreeMap (so this needs the network).
- `app-tools`: the places within 100 km of a river, selected by location in the Tools view, in a
  taller window, to show the tool's form.
- `app-project`: a project opened, Atlas.gt, with the History view showing the operations its op
  log keeps: the rivers buffered by 50 km and dissolved, by the gtx in build/.
- `app-layout`: a project opened, Africa.gt, with the Layout view showing the page it sets up:
  Africa in an equal-area projection centered on it, with a title, a legend and an inset.
- `app-publish`: the sheet that publishes the map as a web map, over the countries colored by
  continent.
- `app-url`: the United States' counties read from FlatGeobuf's https URL, colored by state, with
  the Layer view's Info naming the URL (so this needs the network).
- `app-streets`, `app-measure` and `app-download`: the window over downtown Toronto, with
  OpenStreetMap's streets fetched from OpenFreeMap (so these need the network): a feature
  picked, measurements kept, and the sheet that downloads an area.
- `app-elevation` and `app-terrain`: the Earth's elevation over Central and South Asia, shaded,
  and contoured every 1,000 m by the Tools view.
- `app-palette`: the command palette, with "lake" typed in it, over the countries in Equal Earth.
- `app-projection`: the Earth, with no file open, in a Lambert azimuthal equal-area projection
  centered on Europe.
- `app-theme`: Paris on OpenStreetMap's streets (so this needs the network), with the toolbar's
  icons alone and the Louvre's pyramid picked; the README shows its light and dark side by side.
- `africa`: the map the README's tour ends with, made by the tour's own commands.

The pictures in the README's "Why GroundTruth", one to each point it makes, as WebP tiles:

- `why-app`: the globe at a bookmark, as `app-bookmarks` takes it.
- `why-one-file`: gtx and the app as the files they are, with what each has built in and the
  libraries each links to, as otool lists them; the app is build/GroundTruth.app, which
  app/bundle.sh makes.
- `why-health`: the Health view of `app-health`, cropped.
- `why-op-log`: three operations run with an op log, each file with its size and hash, and
  `gtx replay --check` run on the log.
- `why-ops-json`: part of `gtx ops buffer --json`, and the error a bad distance gets.
- `why-formats`: the countries written in each of the twelve vector formats that hold polygons
  and read back, by size.
- `why-terrain`: the western United States from the Earth's elevation, warped, hillshaded and
  contoured.
- `why-remote`: New York's counties read from a file of every US county on the web, with what
  was fetched (so this needs the network).
- `why-page`: two pages `gtx layout` draws, from the user guide's layouts.
- `why-playground`: the Playground, in docs/_site (which the docs build makes), as Chrome
  shows it (so this needs Playwright).

Text is set as outlines of IBM Plex Sans and IBM Plex Mono, as the logo's is (brand.py), so
the pictures look the same wherever they are shown. The hero moves by SMIL, which browsers run
in an SVG shown as an image, as GitHub shows it.

Usage: uv run --with uharfbuzz --with fonttools --with playwright python tools/brand/readme.py
       [--only NAME,...] [--open] [--check]

`--only` draws only the pictures named; without `why-playground`, Playwright is not needed.

`--check` draws nothing in assets/readme. It takes the screenshots again in a scratch folder,
and draws there the two "Why GroundTruth" pictures made from them, why-app and why-health. It
compares each with the one in assets/readme, leaving out the status bar, which says how long
the map took to draw. Then it says which have changed, and where in the window, and gives the
`--only` that draws them again. Run it after a change to the app that shows, such as a new
view in the toolbar. It exits with 1 if any has changed. The screenshots that need the
network also change when OpenStreetMap's streets do, so it is not run in CI. With `--only`,
it checks only the pictures named.
"""

from __future__ import annotations

import argparse
import base64
import functools
import http.server
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import zlib
from dataclasses import dataclass
from pathlib import Path

from brand import AMBER, INK_DARK, INK_LIGHT, ROOT, SAND, TEAL_DARK, TEAL_LIGHT, Outlines, mark_body, png, svg, write

OUT = ROOT / "assets" / "readme"
NE = ROOT / "tests" / "fixtures" / "ne"
GTX = ROOT / "build" / "gtx"
APP = ROOT / "build" / "GroundTruth"
FONTS = Path.home() / "Library" / "Fonts"
SANS = FONTS / "IBMPlexSans-Medium.ttf"
SANS_BOLD = FONTS / "IBMPlexSans-SemiBold.ttf"
MONO = FONTS / "IBMPlexMono-Medium.ttf"


def gtx(work: Path, *args: str, env: dict[str, str] | None = None) -> str:
    """Runs gtx in `work`; gives what it said on standard error, where it reports."""
    done = subprocess.run([str(GTX), *args], cwd=work, capture_output=True, text=True, env=env)
    if done.returncode != 0:
        sys.exit(f"gtx {' '.join(args)} failed:\n{done.stderr}")
    return done.stderr.strip()


def num(v: float) -> str:
    s = f"{v:.1f}"
    if s.endswith(".0"):
        s = s[:-2]
    return "0" if s == "-0" else s


# The hero


@dataclass(frozen=True)
class Projection:
    code: str
    name: str
    kind: str


HERO = [
    Projection("OGC:CRS84", "Longitude and latitude", "as the data came"),
    Projection("EPSG:8857", "Equal Earth", "equal-area"),
    Projection("ESRI:54030", "Robinson", "a compromise"),
    Projection("ESRI:54009", "Mollweide", "equal-area"),
]

# Each CRS is shown for STEP seconds: its code types in, the map morphs to it at RUN, and gtx's
# report shows when the morph is done.
STEP = 4.0
CYCLE = STEP * len(HERO)
TYPE = 0.06
RUN = 0.75
MORPH = 1.25

WIDTH, HEIGHT = 960, 560
MAP = (20, 10, 920, 440)
CARD = (20, 468, 920, 76)


@dataclass(frozen=True)
class Theme:
    dark: bool
    ocean: str
    graticule: str
    rim: str
    borders: str
    ramp: list[str]
    nodata: str
    halo: str
    chip: str
    chip_text: str
    card: str
    card_edge: str
    command: str
    dim: str


LIGHT = Theme(
    dark=False,
    ocean="#e9f1f5",
    graticule="#c9d8e1",
    rim="#93abba",
    borders="#ffffff",
    ramp=["#d2e7dc", "#acd8cc", "#80c1ba", "#52a4a7", "#2a8191", "#115d72"],
    nodata="#e4e0d6",
    halo="#ffffff",
    chip="#ffffff",
    chip_text=INK_LIGHT,
    card=INK_LIGHT,
    card_edge=INK_LIGHT,
    command="#c4d1dc",
    dim="#8aa0b1",
)

DARK = Theme(
    dark=True,
    ocean="#0f2536",
    graticule="#21415a",
    rim="#3d6178",
    borders="#0b1a26",
    ramp=["#24505c", "#29656f", "#2f7c85", "#3a969b", "#56b2b1", "#8ad4d0"],
    nodata="#2a3a45",
    halo="#0b1a26",
    chip="#0b1a26",
    chip_text=INK_DARK,
    card="#101c27",
    card_edge="#24384a",
    command="#c4d1dc",
    dim="#7d93a4",
)


def graticule() -> dict:
    """Meridians and parallels every 30°, close enough in their points to curve."""
    lines = [[[lon, lat] for lat in range(-90, 91, 3)] for lon in range(-150, 151, 30)]
    lines += [[[lon, lat] for lon in range(-180, 181, 4)] for lat in range(-60, 61, 30)]
    feature = {"type": "Feature", "properties": {}, "geometry": {"type": "MultiLineString", "coordinates": lines}}
    return {"type": "FeatureCollection", "features": [feature]}


def sphere() -> dict:
    """The edge of the world: the meridians of ±180° and the poles."""
    ring = [[-180, lat] for lat in range(-90, 90, 3)] + [[lon, 90] for lon in range(-180, 180, 4)]
    ring += [[180, lat] for lat in range(90, -90, -3)] + [[lon, -90] for lon in range(180, -180, -4)]
    ring.append(ring[0])
    feature = {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [ring]}}
    return {"type": "FeatureCollection", "features": [feature]}


def rings(geometry: dict) -> list[list[list[float]]]:
    """The rings or lines of a geometry, as lists of positions."""
    kind, c = geometry["type"], geometry["coordinates"]
    if kind == "Polygon" or kind == "MultiLineString":
        return c
    if kind == "MultiPolygon":
        return [r for p in c for r in p]
    if kind == "LineString":
        return [c]
    if kind == "Point":
        return [[c, c]]
    raise ValueError(kind)


class Fit:
    """Coordinates in a CRS scaled to fill the map's box, keeping their shape."""

    def __init__(self, edge: list[list[float]]):
        xs = [p[0] for p in edge]
        ys = [p[1] for p in edge]
        x, y, w, h = MAP
        self.s = min(w / (max(xs) - min(xs)), h / (max(ys) - min(ys)))
        self.ox = x + (w - self.s * (max(xs) - min(xs))) / 2 - self.s * min(xs)
        self.oy = y + (h - self.s * (max(ys) - min(ys))) / 2 + self.s * max(ys)

    def __call__(self, p: list[float]) -> tuple[int, int]:
        """The point in tenths of a pixel, so that the path's steps add up exactly."""
        return round((self.ox + self.s * p[0]) * 10), round((self.oy - self.s * p[1]) * 10)


def path(parts: list[list[list[float]]], fit: Fit, closed: bool) -> str:
    """Rings or lines as path data in relative steps, the same commands whatever the CRS, so
    that one path morphs into another."""
    out = []
    for part in parts:
        pts = [fit(p) for p in part]
        if closed and len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        x, y = pts[0]
        steps = [f"M{num(x / 10)} {num(y / 10)}"]
        for px, py in pts[1:]:
            steps.append(f"{num((px - x) / 10)} {num((py - y) / 10)}")
            x, y = px, py
        out.append(steps[0] + "l" + " ".join(steps[1:]) + ("z" if closed else ""))
    return "".join(out).replace(" -", "-")


def classes(features: list[dict], n: int) -> tuple[list[int | None], list[float]]:
    """Each country's class of GDP per person, in `n` quantiles, or none without the numbers
    (Antarctica's are its research stations'); and the breaks between the classes."""
    def per_person(f: dict) -> float | None:
        p = f["properties"]
        if p.get("CONTINENT") == "Antarctica" or not p.get("POP_EST") or not p.get("GDP_MD"):
            return None
        return p["GDP_MD"] * 1e6 / p["POP_EST"]

    values = [per_person(f) for f in features]
    known = sorted(v for v in values if v is not None)
    breaks = [known[round(len(known) * k / n)] for k in range(1, n)]
    out: list[int | None] = []
    for v in values:
        out.append(None if v is None else sum(v >= b for b in breaks))
    return out, breaks


def dollars(v: float) -> str:
    if v >= 10000:
        return f"${v / 1000:.0f}k"
    if v >= 1000:
        return f"${v / 1000:.1f}k".replace(".0k", "k")
    return f"${v:.0f}"


def timeline(points: list[tuple[float, object]]) -> tuple[str, str]:
    """`values` and `keyTimes` for a discrete animation over the cycle, from (seconds, value)
    pairs."""
    points = sorted(points, key=lambda p: p[0])
    if points[0][0] > 0:
        points.insert(0, (0.0, points[-1][1]))
    values = ";".join(str(v) for _, v in points)
    times = ";".join(f"{t / CYCLE:.5f}".rstrip("0").rstrip(".") if t else "0" for t, _ in points)
    return values, times


def discrete(attribute: str, points: list[tuple[float, object]]) -> str:
    values, times = timeline(points)
    return f'<animate attributeName="{attribute}" dur="{CYCLE:g}s" repeatCount="indefinite" calcMode="discrete" values="{values}" keyTimes="{times}"/>'


def fade(points: list[tuple[float, float]]) -> str:
    """An opacity going linearly between (seconds, opacity) points, wrapping at the cycle."""
    points = sorted((t % CYCLE, v) for t, v in points)
    if points[0][0] > 0:
        # The value at 0 is where the line from the last point, wrapped round, would be.
        (t1, v1), (t0, v0) = points[0], points[-1]
        span = t1 + CYCLE - t0
        points.insert(0, (0.0, v0 + (v1 - v0) * (CYCLE - t0) / span))
    if points[-1][0] < CYCLE:
        points.append((CYCLE, points[0][1]))
    values = ";".join(num(v) if v in (0, 1) else f"{v:.3f}" for _, v in points)
    times = ";".join(f"{t / CYCLE:.5f}".rstrip("0").rstrip(".") if 0 < t < CYCLE else str(int(t / CYCLE)) for t, _ in points)
    return f'<animate attributeName="opacity" dur="{CYCLE:g}s" repeatCount="indefinite" values="{values}" keyTimes="{times}"/>'


def morph(shapes: list[str], ident: str) -> str:
    """Animations of a path's `d` from each shape to the next, one after another forever.

    Each animates `to` its shape from the one before it, which the last froze, so every shape
    is written once."""
    n = len(shapes)
    out = []
    for i, shape in enumerate(shapes):
        if i == 0:
            begin = f"{RUN:g}s;{ident}{n - 1}.end+{STEP - MORPH:g}s"
        else:
            begin = f"{ident}{i - 1}.end+{STEP - MORPH:g}s"
        out.append(
            f'<animate id="{ident}{i}" attributeName="d" to="{shape}" begin="{begin}" dur="{MORPH:g}s" '
            'fill="freeze" calcMode="spline" keyTimes="0;1" keySplines="0.45 0 0.25 1"/>'
        )
    return "".join(out)


@dataclass
class HeroData:
    countries: list[list[str]]  # per class (the last is no data), per CRS
    graticule: list[str]
    sphere: list[str]
    cities: list[str]
    breaks: list[float]
    wrote: list[str]
    commands: list[str]


def hero_data(work: Path) -> HeroData:
    gtx(work, "simplify", "countries.geojson", "world.geojson", "--tolerance", "0.4")
    gtx(work, "filter", "places.geojson", "cities.geojson", "--where", "pop_max >= 10000000")
    (work / "graticule.geojson").write_text(json.dumps(graticule()))
    (work / "sphere.geojson").write_text(json.dumps(sphere()))
    world = json.loads((work / "world.geojson").read_text())["features"]
    ranks, breaks = classes(world, 6)
    data = HeroData([[] for _ in range(7)], [], [], [], breaks, [], [])
    for i, p in enumerate(HERO):
        # The command the hero shows, run as it shows it, for its report.
        command = ["reproject", "world.geojson", "world.gpkg", "--to", p.code]
        data.commands.append("gtx " + " ".join(command))
        data.wrote.append(gtx(work, *command))
        layers = {}
        for name in ["world", "graticule", "sphere", "cities"]:
            gtx(work, "reproject", f"{name}.geojson", f"{name}-{i}.geojson", "--to", p.code)
            layers[name] = json.loads((work / f"{name}-{i}.geojson").read_text())["features"]
        names = [f["properties"]["NAME"] for f in layers["world"]]
        assert names == [f["properties"]["NAME"] for f in world], "gtx kept the features in order"
        edge = layers["sphere"][0]["geometry"]["coordinates"][0]
        fit = Fit(edge)
        by_class: list[list[list[list[float]]]] = [[] for _ in range(7)]
        for f, rank in zip(layers["world"], ranks):
            by_class[6 if rank is None else rank] += rings(f["geometry"])
        for c in range(7):
            data.countries[c].append(path(by_class[c], fit, True))
        data.graticule.append(path(rings(layers["graticule"][0]["geometry"]), fit, False))
        data.sphere.append(path([edge], fit, True))
        dots = [rings(f["geometry"])[0] for f in layers["cities"]]
        data.cities.append(path(dots, fit, False))
    # Every CRS's path must have the same steps as every other's, or it cannot morph.
    for shapes in [*data.countries, data.graticule, data.sphere, data.cities]:
        counts = {len(re.findall(r"-?(?:\d+\.?\d*|\.\d+)", s)) for s in shapes}
        assert len(counts) == 1, "the paths differ in their points"
    return data


def width_of(o: Outlines, text: str, cap: float) -> float:
    _, advance = o.runs(text)
    return advance * cap / o.cap


def hero(d: HeroData, t: Theme, sans: Outlines, bold: Outlines, mono: Outlines) -> str:
    last = len(HERO) - 1
    body = [
        '<defs><clipPath id="rim">',
        f'<path d="{d.sphere[last]}">{morph(d.sphere, "e")}</path>',
        "</clipPath></defs>",
        f'<path d="{d.sphere[last]}" fill="{t.ocean}">{morph(d.sphere, "o")}</path>',
        f'<path d="{d.graticule[last]}" fill="none" stroke="{t.graticule}" stroke-width="0.6" clip-path="url(#rim)">{morph(d.graticule, "g")}</path>',
    ]
    for c, shapes in enumerate(d.countries):
        fill = t.nodata if c == 6 else t.ramp[c]
        body.append(
            f'<path d="{shapes[last]}" fill="{fill}" fill-rule="evenodd" stroke="{t.borders}" '
            f'stroke-width="0.45" stroke-linejoin="round">{morph(shapes, f"c{c}_")}</path>'
        )
    body.append(f'<path d="{d.sphere[last]}" fill="none" stroke="{t.rim}" stroke-width="1">{morph(d.sphere, "r")}</path>')
    body.append(
        f'<path d="{d.cities[last]}" fill="none" stroke="{t.halo}" stroke-width="7" stroke-linecap="round">{morph(d.cities, "h")}</path>'
        f'<path d="{d.cities[last]}" fill="none" stroke="{AMBER}" stroke-width="4.4" stroke-linecap="round">{morph(d.cities, "p")}</path>'
    )
    body.append(legend(d, t, sans, bold))
    body.append(card(d, t, bold, mono))
    title = (
        "The world's countries, colored by GDP per person, morphing from longitude and latitude to "
        "Equal Earth, Robinson and Mollweide as the gtx reproject command for each types in, with "
        "the world's cities of ten million people or more marked."
    )
    return svg(WIDTH, HEIGHT, "".join(body), title)


def legend(d: HeroData, t: Theme, sans: Outlines, bold: Outlines) -> str:
    x, y = MAP[0] + 8, MAP[1] + MAP[3] - 64
    sw, gap = 40, 2
    total = 6 * sw + 5 * gap
    out = [
        f'<rect x="{x}" y="{y}" width="{total + 28}" height="60" rx="10" fill="{t.chip}" fill-opacity="0.88"/>',
    ]
    title, _ = bold.paths([("GDP per person", t.chip_text)], x + 14, y + 20, 9)
    out.append(title)
    for c in range(6):
        out.append(f'<rect x="{x + 14 + c * (sw + gap)}" y="{y + 27}" width="{sw}" height="10" rx="2" fill="{t.ramp[c]}"/>')
    for k, b in enumerate(d.breaks):
        label = dollars(b)
        cx = x + 14 + (k + 1) * (sw + gap) - gap / 2
        lw = width_of(sans, label, 7.5)
        text, _ = sans.paths([(label, t.chip_text)], cx - lw / 2, y + 51, 7.5)
        out.append(f'<g opacity="0.75">{text}</g>')
    return "".join(out)


def card(d: HeroData, t: Theme, bold: Outlines, mono: Outlines) -> str:
    x, y, w, h = CARD
    cap = 10.2
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{t.card}" stroke="{t.card_edge}"/>']
    left = x + 22
    line1, line2 = y + 30, y + 56
    prefix = d.commands[0][: d.commands[0].index("--to") + 5]
    parts = [("$ ", TEAL_DARK), ("gtx ", INK_DARK), (prefix[4:], t.command)]
    text, advance = mono.paths(parts, left, line1, cap)
    out.append(text)
    char = width_of(mono, "M", cap)
    at = left + advance
    caret_points: list[tuple[float, object]] = []
    # What does not move, as a picture that is not animated shows it, is the last CRS, as the
    # paths' own `d` is.
    last = len(HERO) - 1
    for i, p in enumerate(HERO):
        start = i * STEP
        typed, _ = mono.paths([(p.code, AMBER)], at, line1, cap)
        steps = [(0.0, 0)] + [(start + k * TYPE, num(k * char)) for k in range(1, len(p.code) + 1)]
        clip = f'<clipPath id="type{i}"><rect x="{num(at)}" y="{y}" width="{num(len(p.code) * char) if i == last else 0}" height="{h}">{discrete("width", steps)}</rect></clipPath>'
        shown = [(0.0, 0), (start, 1), (start + STEP, 0)] if i else [(0.0, 1), (STEP, 0)]
        out.append(f'{clip}<g clip-path="url(#type{i})" opacity="{1 if i == last else 0}">{typed}{discrete("opacity", shown)}</g>')
        caret_points += [(start + k * TYPE, num(at + k * char)) for k in range(len(p.code) + 1)]
        caption = f"{p.name} · {p.kind}"
        cw = width_of(bold, caption, 9.6)
        words, _ = bold.paths([(p.name, SAND), (" · " + p.kind, t.dim)], x + w - 22 - cw, line1, 9.6)
        # Each caption goes as its command runs, and the next comes once it has gone.
        on, off = start + RUN + 0.35, start + STEP + RUN
        out.append(f'<g opacity="{1 if i == last else 0}">{words}{fade([(on, 0), (on + 0.3, 1), (off, 1), (off + 0.3, 0)])}</g>')
    # The caret, after the code as it types, until the command runs.
    caret_shown = []
    for i in range(len(HERO)):
        caret_shown += [(i * STEP, 1), (i * STEP + RUN, 0)]
    out.append(
        f'<rect x="{num(at)}" y="{line1 - cap - 1.5}" width="{num(char * 0.92)}" height="{cap + 4}" rx="1" fill="{TEAL_DARK}" opacity="0">'
        f"{discrete('x', caret_points)}{discrete('opacity', caret_shown)}</rect>"
    )
    # gtx's report, the same for each CRS, when the map has moved.
    report = d.wrote[0]
    assert all(r == report for r in d.wrote), d.wrote
    said, _ = mono.paths([(report, t.dim)], left, line2, cap * 0.92)
    shown = []
    for i in range(len(HERO)):
        shown += [(i * STEP, 0), (i * STEP + RUN + MORPH, 1)]
    out.append(f'<g>{said}{discrete("opacity", shown)}</g>')
    return "".join(out)


# The gallery of projections


# Each map's CRS, name, box and the tolerance, in degrees, its layers are simplified to: the
# maps are small, and a whole world's coastlines at full detail would make the file large.
GALLERY = [
    ("EPSG:8857", "Equal Earth", None, "0.3"),
    ("+proj=ortho +lat_0=30 +lon_0=10", "Orthographic", None, "0.3"),
    ("EPSG:3995", "Arctic Polar Stereographic", "-180,55,180,90", "0.2"),
    ("EPSG:3035", "LAEA Europe", "-25,34,45,72", "0.1"),
    ("EPSG:5070", "Conus Albers", "-125,24,-66,50", "0.1"),
    ("EPSG:3577", "Australian Albers", "112,-44,154,-10", "0.1"),
]

CELL_W, CELL_H, CAPTION = 300, 200, 40
GAP = 12


def gallery_style(dark: bool) -> dict:
    """The guide's world style without its labels, and in dark colors when `dark`."""
    style = json.loads((ROOT / "docs" / "user_guide" / "styles" / "world.json").read_text())
    style["layers"] = [l for l in style["layers"] if l["type"] != "symbol"]
    style["sources"]["graticule"]["step"] = 15
    if not dark:
        return style
    colors = {
        "#fbfaf7": "#0e1a24",
        "#d9e7ef": "#14293a",
        "#bfd2de": "#21394c",
        "#9a907d": "#5d6c6f",
        "#7fa6c9": "#2f5675",
        "#6f9cc6": "#3f73a0",
        "#8aa0b1": "#3d6178",
        "#a93a2c": AMBER,
        "#ffffff": "#0e1a24",
        "#ede3c9": "#34372c",
        "#e3e7cc": "#2f392e",
        "#f0dcd0": "#3b322f",
        "#dbe3d3": "#2c3933",
        "#ece4c1": "#38362a",
        "#e6dbe0": "#363039",
        "#d9e3dc": "#2a3836",
        "#e6e2d3": "#33342f",
    }
    text = json.dumps(style)
    for light, deep in colors.items():
        text = text.replace(f'"{light}"', f'"{deep}"')
    return json.loads(text)


def gallery(work: Path, dark: bool, sans: Outlines, bold: Outlines, mono: Outlines) -> str:
    theme = "dark" if dark else "light"
    cols = 3
    rows = (len(GALLERY) + cols - 1) // cols
    width = cols * CELL_W + (cols - 1) * GAP
    height = rows * (CELL_H + CAPTION) + (rows - 1) * GAP
    ink = INK_DARK if dark else INK_LIGHT
    teal = TEAL_DARK if dark else TEAL_LIGHT
    edge = "#24384a" if dark else "#dfe5ea"
    out = []
    for i, (crs, name, bbox, tolerance) in enumerate(GALLERY):
        style = gallery_style(dark)
        for layer in ["countries", "lakes", "rivers"]:
            small = f"{layer}-{tolerance}.geojson"
            if not (work / small).exists():
                gtx(work, "simplify", f"{layer}.geojson", small, "--tolerance", tolerance)
            style["sources"][layer]["data"] = small
        (work / f"gallery-{theme}-{i}.json").write_text(json.dumps(style))
        file = f"map-{theme}-{i}.svg"
        args = ["render", "--style", f"gallery-{theme}-{i}.json", "-o", file, "--crs", crs, "--width", str(CELL_W * 2), "--height", str(CELL_H * 2), "--quiet"]
        if bbox:
            args += ["--bbox", bbox]
        gtx(work, *args)
        doc = (work / file).read_text()
        inner = re.sub(r"^<\?xml[^>]*>\s*", "", doc)
        # A tenth of a unit is a twentieth of a pixel as the map is shown.
        inner = re.sub(r' d="[^"]*"', lambda m: re.sub(r"\d+\.\d+", lambda n: num(float(n.group())), m.group()), inner)
        inner = re.sub(r'id="([^"]+)"', rf'id="m{i}-\1"', inner)
        inner = inner.replace("url(#", f"url(#m{i}-")
        x = (i % cols) * (CELL_W + GAP)
        y = (i // cols) * (CELL_H + CAPTION + GAP)
        inner = re.sub(r"^<svg ", f'<svg x="{x}" y="{y}" ', inner.replace(f'width="{CELL_W * 2}" height="{CELL_H * 2}"', f'width="{CELL_W}" height="{CELL_H}"', 1))
        out.append(f'<clipPath id="cell{i}"><rect x="{x}" y="{y}" width="{CELL_W}" height="{CELL_H}" rx="10"/></clipPath>')
        out.append(f'<g clip-path="url(#cell{i})">{inner}</g>')
        out.append(f'<rect x="{x + 0.5}" y="{y + 0.5}" width="{CELL_W - 1}" height="{CELL_H - 1}" rx="10" fill="none" stroke="{edge}"/>')
        words, _ = bold.paths([(name, ink)], x + 2, y + CELL_H + 19, 8.8)
        code, _ = mono.paths([(crs, teal)], x + 2, y + CELL_H + 34, 7.4)
        out.append(words + code)
    title = "Six maps gtx render drew of the same layers: " + ", ".join(f"{n} ({c})" for c, n, _, _ in GALLERY) + "."
    return svg(width, height, "".join(out), title)


# The tour


# The README's tour, as it shows it: Africa's countries kept, measured, reprojected and drawn.
TOUR = [
    ["filter", "countries.geojson", "africa.gpkg", "--where", "CONTINENT = 'Africa'"],
    ["area", "africa.gpkg", "africa.parquet", "--unit", "km2"],
    ["reproject", "africa.parquet", "africa.fgb", "--to", "+proj=laea +lat_0=5 +lon_0=20"],
    ["render", "africa.fgb", "lakes.geojson", "rivers.geojson", "-o", "africa.svg", "--bbox", "-20,-36,52,38", "--width", "600"],
]


def tour(work: Path) -> Path:
    for args in TOUR:
        gtx(work, *args)
    doc = (work / "africa.svg").read_text()
    doc = re.sub(r' d="[^"]*"', lambda m: re.sub(r"\d+\.\d+", lambda n: num(float(n.group())), m.group()), doc)
    return write(OUT / "africa.svg", doc)


# The app


SHOTS = {
    "app-globe": ["--globe", "--pin", "30,26"],
    "app-map": ["--crs", "EPSG:8857", "--color-by", "POP_EST", "--panel", "style", "places.geojson", "rivers.geojson", "lakes.geojson", "countries.geojson"],
    "app-table": ["--where", "CONTINENT = 'Africa'", "--table", "places.geojson", "lakes.geojson", "countries.geojson"],
    "app-health": ["--health", "swapped.geojson"],
    "app-sized": ["--crs", "EPSG:8857", "--color-by", "CONTINENT", "--size-by", "POP_EST", "--panel", "style", "countries.geojson"],
    "app-bookmarks": ["--bookmark", "3"],
    "app-alps": ["--bookmark", "2"],
    # The last `--size` given is the one the window takes.
    "app-tools": ["--size", "1280x1000", "--at", "45,-1,2.0", "--tool", "spatial-filter", "--param", "with=rivers", "--param", "distance=100 km", "--run", "countries.geojson", "rivers.geojson", "places.geojson"],
    "app-project": ["--panel", "history", "Atlas.gt"],
    "app-layout": ["--panel", "layout", "Africa.gt"],
    "app-publish": ["--crs", "EPSG:8857", "--color-by", "CONTINENT", "--publish", "lakes.geojson", "countries.geojson"],
    "app-url": ["--at", "-90,35,4.4", "--color-by", "STATE_FIPS", "--panel", "info", "https://flatgeobuf.org/test/data/UScounties.fgb"],
    "app-streets": ["--basemap", "map", "--at", "-79.3862,43.6436,16.3", "--pin", "-79.38709,43.64256"],
    "app-measure": ["--basemap", "map", "--at", "-79.3860,43.6560,13.9", "--measurement", "2"],
    "app-download": ["--at", "-79.38,43.66,12", "--panel", "hidden", "--download"],
    "app-elevation": ["--elevation", "--at", "84,31,4", "--panel", "style"],
    "app-terrain": ["--elevation", "--at", "84,31,4", "--tool", "contour", "--param", "interval=1000", "--run"],
    "app-palette": ["--crs", "EPSG:8857", "--palette", "lake", "places.geojson", "rivers.geojson", "lakes.geojson", "countries.geojson"],
    # A PROJ string, not EPSG:3035, whose datum, ETRS89, the status bar would note.
    "app-projection": ["--flat", "--crs", "+proj=laea +lat_0=52 +lon_0=10", "--at", "15,53,3.3"],
    "app-theme": ["--toolbar", "icon-only", "--basemap", "map", "--at", "2.3370,48.8610,15.6", "--pin", "2.33585,48.86100"],
}

# The measurements app-measure shows kept: a name, a line or an area, and its longitudes and
# latitudes.
MEASUREMENTS = [
    ("CN Tower to Union Station", "line", [[-79.38709, 43.64256], [-79.38390, 43.64400], [-79.38063, 43.64524]]),
    ("Queen's Park", "area", [[-79.39208, 43.66575], [-79.39041, 43.66475], [-79.38986, 43.66195], [-79.39097, 43.66015], [-79.39291, 43.66195], [-79.39388, 43.66455]]),
    ("Yonge, Front to Bloor", "line", [[-79.37720, 43.64685], [-79.37930, 43.65250], [-79.38075, 43.65610], [-79.38310, 43.66120], [-79.38650, 43.67090]]),
]


def measurements(home: Path) -> Path:
    """Keeps MEASUREMENTS where the app reads them from, in `home`, as it keeps them; gives the
    file they are kept in."""
    features = []
    for name, kind, points in MEASUREMENTS:
        geometry = {"type": "Polygon", "coordinates": [points + [points[0]]]} if kind == "area" else {"type": "LineString", "coordinates": points}
        features.append({"type": "Feature", "properties": {"name": name, "kind": kind, "shown": True}, "geometry": geometry})
    kept = home / "Library" / "Application Support" / "GroundTruth" / "measurements.geojson"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    return kept


# The bookmarks app-bookmarks shows kept: a name, the longitude and latitude at the view's
# middle, its zoom, and whether it shows the globe or the map.
BOOKMARKS = [
    ("The Great Lakes", [-83.5, 44.5], 5.2, "globe"),
    ("The Alps", [9.5, 46.4], 6.0, "map"),
    ("Southeast Asia", [110.0, 8.0], 3.6, "globe"),
]


def bookmarks(home: Path) -> Path:
    """Keeps BOOKMARKS where the app reads them from, in `home`, as it keeps them; gives the file
    they are kept in."""
    features = []
    for name, at, zoom, view in BOOKMARKS:
        features.append({"type": "Feature", "properties": {"name": name, "zoom": zoom, "view": view}, "geometry": {"type": "Point", "coordinates": at}})
    kept = home / "Library" / "Application Support" / "GroundTruth" / "bookmarks.geojson"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    return kept


# The layers of the project app-project opens, from the top: a name, the file it reads from
# the project's folder, whether it is shown, and its style.
PROJECT_LAYERS = [
    ("rivers-buffer-dissolve", "data/rivers-buffer-dissolve.geojson", True, {"color": "water"}),
    ("rivers-buffer", "data/rivers-buffer.geojson", False, {"color": "water"}),
    ("countries", "../countries.geojson", True, {"color": "sand", "color_by": "POP_EST"}),
    ("rivers", "../rivers.geojson", True, {"color": "water"}),
    ("lakes", "../lakes.geojson", True, {"color": "water"}),
]


def project(work: Path) -> Path:
    """Writes the project app-project opens, Atlas.gt in `work`, as the app saves one: its layers,
    two made by gtx in its folder with an op log that keeps how, a bookmark and a measurement."""
    folder = work / "Atlas.gt"
    (folder / "data").mkdir(parents=True, exist_ok=True)
    gtx(folder, "buffer", "../rivers.geojson", "data/rivers-buffer.geojson", "--distance", "50 km", "--log", "oplog.jsonl")
    gtx(folder, "dissolve", "data/rivers-buffer.geojson", "data/rivers-buffer-dissolve.geojson", "--log", "oplog.jsonl")
    layers = []
    for name, source, shown, style in PROJECT_LAYERS:
        layers.append({"name": name, "source": source, **({} if shown else {"shown": False}), "style": style})
    doc = {
        "format": "groundtruth-project",
        "version": 1,
        "writer": "GroundTruth 0.1.0",
        "layers": layers,
        "active": layers[0]["name"],
        "map": {"crs": "EPSG:8857", "globe": False, "basemap": "map", "labels": True, "graticule": True, "halo": True, "streets": True},
        "view": {"center": [20, 2], "zoom": 2.4},
    }
    (folder / "project.json").write_text(json.dumps(doc, indent=2) + "\n")
    bookmark = {"type": "Feature", "properties": {"name": "Africa", "zoom": 2.4, "view": "map"}, "geometry": {"type": "Point", "coordinates": [20, 2]}}
    (folder / "bookmarks.geojson").write_text(json.dumps({"type": "FeatureCollection", "name": "bookmarks", "features": [bookmark]}))
    line = {"type": "LineString", "coordinates": [[31.2357, 30.0444], [18.4241, -33.9249]]}
    measurement = {"type": "Feature", "properties": {"name": "Cairo to Cape Town", "kind": "line", "shown": True}, "geometry": line}
    (folder / "measurements.geojson").write_text(json.dumps({"type": "FeatureCollection", "name": "measurements", "features": [measurement]}))
    return folder


# The layers of the project app-layout opens, the top one first, as PROJECT_LAYERS.
PAGE_LAYERS = [
    ("places", "../places.geojson", {"color": "red"}),
    ("rivers", "../rivers.geojson", {"color": "water"}),
    ("lakes", "../lakes.geojson", {"color": "water"}),
    ("countries", "../countries.geojson", {"color": "sand", "color_by": "POP_EST"}),
]


def page_project(work: Path) -> Path:
    """Writes the project app-layout opens, Africa.gt in `work`, as the app saves one: its layers,
    the map in an equal-area projection centered on Africa, and the page laid out."""
    folder = work / "Africa.gt"
    folder.mkdir(parents=True, exist_ok=True)
    layers = [{"name": name, "source": source, "style": style} for name, source, style in PAGE_LAYERS]
    doc = {
        "format": "groundtruth-project",
        "version": 1,
        "writer": "GroundTruth 0.1.0",
        "layers": layers,
        "active": layers[0]["name"],
        "map": {"crs": "+proj=laea +lat_0=0 +lon_0=17", "globe": False, "basemap": "map", "labels": True, "graticule": True, "halo": True, "streets": True},
        "view": {"center": [17, 2], "zoom": 2.2},
        "page": {"size": "A4", "orientation": "landscape", "title": "Africa", "credit": "Data: Natural Earth", "legend": True, "scale_bar": True, "north_arrow": True, "inset": True, "dpi": 150},
    }
    (folder / "project.json").write_text(json.dumps(doc, indent=2) + "\n")
    return folder


@functools.cache
def staged(work: Path) -> Path:
    """Sets up what the screenshots open, once: the file app-health checks, and the projects
    app-project and app-layout open."""
    gtx(work, "swap-xy", "places.geojson", "swapped.geojson")
    project(work)
    page_project(work)
    return work


def shot(work: Path, name: str, theme: str) -> Path:
    """GroundTruth's window as SHOTS has it for `name`, in `theme`, as a PNG in `work`, taken
    once however often it is asked for."""
    picture = work / f"{name}.{theme}.png"
    if picture.exists():
        return picture
    staged(work)
    # A home of its own, so that the window lists no file opened lately on this computer.
    env = {**os.environ, "HOME": str(work)}
    # Only app-measure keeps measurements, and only app-bookmarks and app-alps bookmarks; the
    # others are of a window that has none.
    kept = measurements(work) if name == "app-measure" else bookmarks(work) if name in ("app-bookmarks", "app-alps") else None
    done = subprocess.run([str(APP), "--screenshot", str(picture), "--size", "1280x800", "--theme", theme, *SHOTS[name]], cwd=work, env=env, capture_output=True, text=True)
    if kept:
        kept.unlink()
    if done.returncode != 0:
        sys.exit(f"GroundTruth {name} failed:\n{done.stderr}")
    return picture


def screenshots(work: Path, names: list[str]) -> list[Path]:
    out = []
    for name in names:
        for theme in ["light", "dark"]:
            webp = OUT / f"{name}.{theme}.webp"
            subprocess.run(["cwebp", "-quiet", "-q", "86", "-resize", "1600", "0", str(shot(work, name, theme)), "-o", str(webp)], check=True)
            out.append(webp)
    return out


# Checking the screenshots against the app


# Where each part of GroundTruth's window is, in points of the window, which is 1280 wide: the
# toolbar along the top, the layers panel at the left (view.blood's LAYERS_W), the panel at the
# right (SIDE_W) and the status bar along the bottom.
WINDOW_W, TOOLBAR_H, LAYERS_W, SIDE_W, STATUS_H = 1280, 50, 248, 316, 25

# How far apart a pixel's red, green or blue may be in two takes, out of 255, and how many
# pixels of a part may be further apart than that, before --check says the part has changed:
# enough that the WebP's own noise passes, and few enough that one icon does not.
NEAR, FEW = 32, 20


def pixels(webp: Path) -> tuple[int, int, bytes]:
    """A WebP's width and height, and its pixels' red, green and blue, as dwebp decodes them."""
    ppm = subprocess.run(["dwebp", "-quiet", "-ppm", str(webp), "-o", "-"], check=True, capture_output=True).stdout
    head = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", ppm)
    if not head:
        sys.exit(f"dwebp gave no PPM for {webp}")
    return int(head[1]), int(head[2]), ppm[head.end() :]


def changed_parts(old: Path, new: Path, window: bool) -> list[str]:
    """The parts of a picture that differ between two WebPs of it. Of a `window`, which fills
    the picture, they are its parts, leaving out the status bar, which says how long the map
    took to draw, and so differs every time; of anything else, the picture is one part."""
    (w, h, a), (nw, nh, b) = pixels(old), pixels(new)
    if (w, h) != (nw, nh):
        return ["its size"]
    scale = w / WINDOW_W
    top, bottom = round(TOOLBAR_H * scale), h - round(STATUS_H * scale) if window else h
    left, right = round(LAYERS_W * scale), w - round(SIDE_W * scale)
    parts = {"the toolbar": 0, "the layers panel": 0, "the map": 0, "the panel at the right": 0, "the picture": 0}
    row = 3 * w
    for y in range(bottom):
        ra, rb = a[y * row : (y + 1) * row], b[y * row : (y + 1) * row]
        if ra == rb:
            continue
        for x in range(w):
            i = 3 * x
            if abs(ra[i] - rb[i]) > NEAR or abs(ra[i + 1] - rb[i + 1]) > NEAR or abs(ra[i + 2] - rb[i + 2]) > NEAR:
                if not window:
                    part = "the picture"
                else:
                    part = "the toolbar" if y < top else "the layers panel" if x < left else "the panel at the right" if x >= right else "the map"
                parts[part] += 1
    return [part for part, n in parts.items() if n > FEW]


def check(work: Path, names: list[str], faces: Faces) -> int:
    """Takes each screenshot named again, in `work`, and draws each picture of "Why
    GroundTruth" named that shows the app, and says which differ from assets/readme's, and
    where, with the `--only` that draws them again; 1 if any differ."""
    print(f"Taking {len(names)} pictures of the app again, in light and dark, to compare with {OUT.relative_to(ROOT)}:")
    stale = []
    for name in names:
        parts: list[str] = []
        missing = False
        for theme in ["light", "dark"]:
            old, new = OUT / f"{name}.{theme}.webp", work / f"{name}.{theme}.webp"
            if name in SHOTS:
                subprocess.run(["cwebp", "-quiet", "-q", "86", "-resize", "1600", "0", str(shot(work, name, theme)), "-o", str(new)], check=True)
            else:
                figure, lossless = WHY[name]
                drawn(work, figure(work, TILE_LIGHT if theme == "light" else TILE_DARK, faces), f"{name}.{theme}", lossless, work)
            if not old.exists():
                missing = True
                continue
            # Of the two, only why-app shows the whole window; why-health shows a part of it with
            # no status bar.
            parts += [p for p in changed_parts(old, new, name in SHOTS or name == "why-app") if p not in parts]
        said = f"not in {OUT.relative_to(ROOT)} yet" if missing else f"changed in {' and '.join(parts)}" if parts else "the same"
        print(f"  {name:<16}{said}")
        if missing or parts:
            stale.append(name)
    if not stale:
        print("All are as the app now draws them.")
        return 0
    print(f"\n{len(stale)} of the {len(names)} have changed. To draw them again:\n")
    print(f"  uv run --with uharfbuzz --with fonttools python tools/brand/readme.py --only {','.join(stale)}\n")
    print("Then check that what README.md, docs/user_guide/18-the-app.qmd and tools/brand/homepage.qmd.in")
    print("say of them, in their alt texts too, still holds.")
    return 1


# Why GroundTruth


# The pictures beside the README's "Why GroundTruth", two to a row, one for each point: each is
# 800 by 500, drawn at twice that, on a tile in the theme's colors.
TILE_W, TILE_H = 800, 500


@dataclass(frozen=True)
class Faces:
    sans: Outlines
    bold: Outlines
    mono: Outlines


@dataclass(frozen=True)
class Tile:
    name: str
    bg: str
    edge: str
    panel: str
    ink: str
    dim: str
    faint: str
    teal: str
    rule: str
    land: str
    lakes: str
    rivers: str
    # A terminal's card, dark in both themes, as the hero's is.
    term: str
    term_edge: str

    @property
    def dark(self) -> bool:
        return self.name == "dark"

    @property
    def ramp(self) -> list[str]:
        return (DARK if self.dark else LIGHT).ramp


TILE_LIGHT = Tile(
    name="light",
    bg="#f6f8fa",
    edge="#dfe5ea",
    panel="#ffffff",
    ink=INK_LIGHT,
    dim="#4d6274",
    faint="#8aa0b1",
    teal=TEAL_LIGHT,
    rule="#cfdae2",
    land="#e6ebef",
    lakes="#c3d8e6",
    rivers="#6f9cc6",
    term=INK_LIGHT,
    term_edge=INK_LIGHT,
)

TILE_DARK = Tile(
    name="dark",
    bg="#0e1a24",
    edge="#24384a",
    panel="#13222f",
    ink=INK_DARK,
    dim="#a9bac7",
    faint="#7d93a4",
    teal=TEAL_DARK,
    rule="#2a4256",
    land="#1a2d3c",
    lakes="#1f4560",
    rivers="#3f73a0",
    term="#07111a",
    term_edge="#24384a",
)

# A terminal's colors, the same in both themes, as the hero's card has them.
PROMPT, COMMAND, OUTPUT, ERROR = TEAL_DARK, "#c4d1dc", "#7d93a4", "#ff8f7e"

Run = list[tuple[str, str]]


def words(o: Outlines, text: str, color: str, x: float, baseline: float, cap: float, anchor: str = "start") -> str:
    """`text` in one color, set from `x`, or ending at it for `end`, or centered on it for
    `middle`."""
    if anchor != "start":
        w = width_of(o, text, cap)
        x -= w if anchor == "end" else w / 2
    out, _ = o.paths([(text, color)], x, baseline, cap)
    return out


def tile(t: Tile, body: str, title: str) -> str:
    return svg(
        TILE_W,
        TILE_H,
        f'<clipPath id="tile"><rect width="{TILE_W}" height="{TILE_H}" rx="14"/></clipPath>'
        f'<g clip-path="url(#tile)"><rect width="{TILE_W}" height="{TILE_H}" fill="{t.bg}"/>{body}</g>'
        f'<rect x="0.5" y="0.5" width="{TILE_W - 1}" height="{TILE_H - 1}" rx="13.5" fill="none" stroke="{t.edge}"/>',
        title,
    )


def png_size(picture: Path) -> tuple[int, int]:
    width, height = struct.unpack(">II", picture.read_bytes()[16:24])
    return width, height


def embed(picture: Path, box: tuple[float, float, float, float], view: tuple[float, float, float, float] | None = None) -> str:
    """A PNG filling `box`, or the part of it in `view`, in its pixels, held in the SVG itself,
    for rsvg draws only that."""
    x, y, w, h = box
    pw, ph = png_size(picture)
    vx, vy, vw, vh = view or (0, 0, pw, ph)
    data = base64.b64encode(picture.read_bytes()).decode()
    return (
        f'<svg x="{x}" y="{y}" width="{w}" height="{h}" viewBox="{num(vx)} {num(vy)} {num(vw)} {num(vh)}" preserveAspectRatio="xMidYMid slice">'
        f'<image width="{pw}" height="{ph}" href="data:image/png;base64,{data}"/></svg>'
    )


def drawn(work: Path, doc: str, name: str, lossless: bool, into: Path = OUT) -> Path:
    """`doc` drawn at twice its size, as `name`.webp in `into`: lossless for a drawing of flat
    colors, and not for one with a map or a window in it."""
    source = work / f"{name}.svg"
    source.write_text(doc)
    raster = work / f"{name}.png"
    png(source, raster, width=TILE_W * 2)
    out = into / f"{name}.webp"
    quality = ["-lossless", "-z", "9"] if lossless else ["-q", "88"]
    subprocess.run(["cwebp", "-quiet", *quality, str(raster), "-o", str(out)], check=True)
    return out


def command(text: str) -> Run:
    """A command as typed after the prompt, as the hero's card sets one."""
    if text.startswith("gtx "):
        return [("$ ", PROMPT), ("gtx ", INK_DARK), (text[4:], COMMAND)]
    return [("$ ", PROMPT), (text, COMMAND)]


def shell(args: list[str]) -> str:
    """`args` as they are typed, each with a space or a quote in it in double quotes."""
    return " ".join(f'"{a}"' if re.search(r"[\s'*]", a) else a for a in args)


def terminal(t: Tile, f: Faces, box: tuple[float, float, float, float], lines: list[Run], cap: float, lead: float, dots: bool = False) -> str:
    """A terminal's card in `box`, with `lines` in it, each checked to fit; with a window's three
    dots across its top when `dots`."""
    x, y, w, h = box
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{t.term}" stroke="{t.term_edge}"/>']
    top = y + 18
    if dots:
        for i, color in enumerate(["#ff5f57", "#febc2e", "#28c840"]):
            out.append(f'<circle cx="{x + 22 + i * 18}" cy="{y + 20}" r="5.5" fill="{color}"/>')
        top = y + 42
    left = x + 22
    for i, parts in enumerate(lines):
        parts = [(s, c) for s, c in parts if s]
        if not parts:
            continue
        text, advance = f.mono.paths(parts, left, top + cap + i * lead, cap)
        assert left + advance <= x + w - 14, f"too long for its terminal: {''.join(s for s, _ in parts)!r}"
        out.append(text)
    assert top + cap + (len(lines) - 1) * lead <= y + h - 14, "too many lines for their terminal"
    return "".join(out)


def said(text: str, width: int, color: str = OUTPUT) -> list[Run]:
    """What a command said, wrapped at `width` characters, in a terminal's lines."""
    return [[(line, color)] for line in textwrap.wrap(text, width, break_on_hyphens=False)]


JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?|true|false|null|\s+|.')


def json_run(line: str) -> Run:
    """A line of JSON in a terminal's colors: its keys in teal, its strings in sand, its numbers
    and true and false in amber, and the rest dim."""
    out: Run = []
    for m in JSON_TOKEN.finditer(line):
        s = m.group()
        if s.startswith('"'):
            color = PROMPT if line[m.end() :].lstrip().startswith(":") else SAND
        elif s in ("true", "false", "null") or s[-1].isdigit():
            color = AMBER
        else:
            color = OUTPUT
        if out and (out[-1][1] == color or s.isspace()):
            out[-1] = (out[-1][0] + s, out[-1][1])
        else:
            out.append((s, color))
    return out


def render(work: Path, style: dict, name: str, size: tuple[int, int], crs: str | None = None, bbox: str | None = None) -> Path:
    """`style` drawn by `gtx render` as a PNG of `size`, in `work`."""
    (work / f"{name}.json").write_text(json.dumps(style))
    args = ["render", "--style", f"{name}.json", "-o", f"{name}.png", "--width", str(size[0]), "--height", str(size[1]), "--quiet"]
    if crs:
        args += ["--crs", crs]
    if bbox:
        args += ["--bbox", bbox]
    gtx(work, *args)
    return work / f"{name}.png"


def earth(work: Path, name: str) -> str:
    """A layer of the Earth in assets/earth, copied into `work`; gives its file's name."""
    if not (work / name).exists():
        shutil.copy(ROOT / "assets" / "earth" / name, work / name)
    return name


def box_ring(bbox: str) -> dict:
    """A longitude and latitude box as a polygon close enough in its points to curve as the
    parallels do."""
    w, s, e, n = (float(v) for v in bbox.split(","))
    steps = 40
    ring = [[w + (e - w) * k / steps, s] for k in range(steps)]
    ring += [[e, s + (n - s) * k / steps] for k in range(steps)]
    ring += [[e - (e - w) * k / steps, n] for k in range(steps)]
    ring += [[w, n - (n - s) * k / steps] for k in range(steps)]
    ring.append(ring[0])
    feature = {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [ring]}}
    return {"type": "FeatureCollection", "features": [feature]}


def kilobytes(n: int) -> str:
    return f"{n / 1000:.0f} kB" if n >= 100_000 else f"{n / 1000:.1f} kB"


def mebibytes(n: int) -> str:
    """A size in units of 2^20 bytes, as `du -h` gives it, and as the guide gives the app's."""
    v = n / 2**20
    return f"{v:.1f} MB" if v < 10 else f"{v:.0f} MB"


# The app, easy from the first minute: its window at a bookmark.


def why_app(work: Path, t: Tile, f: Faces) -> str:
    picture = shot(work, WHY_SHOTS["why-app"], t.name)
    title = "GroundTruth's window over the globe, turned to Southeast Asia, the last of three bookmarks kept in its Bookmarks view"
    return tile(t, embed(picture, (0, 0, TILE_W, TILE_H)), title)


# Dependency-free: each is one file, linking only to macOS's own libraries.


BUNDLE = ROOT / "build" / "GroundTruth.app"
SYSTEM = ("/System/Library/", "/usr/lib/")


def linked(binary: Path) -> list[str]:
    """The names of the libraries `binary` links to, as otool lists them, each checked to be
    macOS's own."""
    done = subprocess.run(["otool", "-L", str(binary)], capture_output=True, text=True, check=True)
    libs = [line.strip().split(" (")[0] for line in done.stdout.splitlines()[1:] if line.strip()]
    for lib in libs:
        assert lib.startswith(SYSTEM), f"{binary.name} links to {lib}, which is not macOS's own"
    return [lib.rsplit("/", 1)[1].split(".")[0] for lib in libs]


def file_card(t: Tile, f: Faces, x: float, icon: str, name: str, kind: str, items: list[str], links: list[str], note: list[str]) -> str:
    y, w, h = 24, 364, 452
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{t.panel}" stroke="{t.edge}"/>', icon]
    out.append(words(f.bold, name, t.ink, x + 96, y + 50, 19))
    out.append(words(f.sans, kind, t.dim, x + 96, y + 74, 12.5))
    out.append(f'<line x1="{x + 24}" y1="{y + 104.5}" x2="{x + w - 24}" y2="{y + 104.5}" stroke="{t.rule}"/>')
    out.append(words(f.bold, "BUILT IN", t.faint, x + 24, y + 134, 9.5))
    for i, item in enumerate(items):
        base = y + 164 + i * 30
        assert width_of(f.sans, item, 13.5) <= w - 68, f"too long for its card: {item!r}"
        out.append(f'<circle cx="{x + 30}" cy="{base - 4.7}" r="3" fill="{t.teal}"/>')
        out.append(words(f.sans, item, t.ink, x + 44, base, 13.5))
    out.append(words(f.bold, "LINKS TO", t.faint, x + 24, y + 328, 9.5))
    at = x + 24
    for chip in links:
        cw = width_of(f.mono, chip, 11) + 24
        out.append(f'<rect x="{at}" y="{y + 342}" width="{num(cw)}" height="28" rx="14" fill="none" stroke="{t.teal}" stroke-opacity="0.55"/>')
        out.append(words(f.mono, chip, t.teal, at + 12, y + 361.5, 11))
        at += cw + 8
    assert at - 8 <= x + w - 24, f"too many for their card: {links}"
    for i, line in enumerate(note):
        assert width_of(f.sans, line, 12) <= w - 48, f"too long for its card: {line!r}"
        out.append(words(f.sans, line, t.dim, x + 24, y + 402 + i * 20, 12))
    return "".join(out)


def why_one_file(work: Path, t: Tile, f: Faces) -> str:
    if not BUNDLE.exists():
        sys.exit("build/GroundTruth.app is missing: run app/bundle.sh first")
    ops = json.loads(subprocess.run([str(GTX), "ops", "--json"], capture_output=True, text=True, check=True).stdout)
    tool = linked(GTX)
    app = linked(APP)
    assert tool == ["libSystem"], tool
    installed = sum(p.stat().st_size for p in BUNDLE.rglob("*") if p.is_file() and not p.is_symlink())
    frameworks = [name for name in app if name not in ("libSystem", "libobjc")]
    icon = (
        f'<rect x="48" y="48" width="56" height="56" rx="13" fill="{t.term}" stroke="{t.term_edge}"/>'
        + words(f.mono, ">_", TEAL_DARK, 76, 82.5, 15, "middle")
    )
    body = [
        file_card(
            t, f, 24, icon, "gtx", f"one executable, {mebibytes(GTX.stat().st_size)}",
            [f"{len(ops)} operations", f"{len(FORMATS) + len(ALSO)} formats, read and written", "39 named CRSs, and PROJ strings", "a geometry engine", "the font that labels maps"],
            tool,
            ["macOS's system library, and nothing", "else: no GDAL, PROJ or GEOS"],
        ),
        file_card(
            t, f, 412, mark_body(436, 48, 56, f"mark-{t.name}"), "GroundTruth", f"one application, {mebibytes(installed)}",
            ["every operation, in a form", "the Earth, offline", "a globe, and any projection", "a table, a legend, a layout", "projects, undo and history"],
            [*frameworks[:2], f"+{len(app) - 2} more"],
            [f"all {len(app)} of them part of macOS"],
        ),
    ]
    title = (
        f"gtx, one executable of {mebibytes(GTX.stat().st_size)} linking only to macOS's system library, and GroundTruth, "
        f"one application of {mebibytes(installed)} linking only to macOS's own {len(app)}, each with all it needs built in"
    )
    return tile(t, "".join(body), title)


# It checks your data: the places with their x and y swapped, found so.


# The part of app-health's window why-health shows, as fractions of it: the map's right half and
# the Layer view's Info, with the health checks.
HEALTH_CROP = (0.43125, 0.0625, 0.56875, 0.56875)


def why_health(work: Path, t: Tile, f: Faces) -> str:
    picture = shot(work, WHY_SHOTS["why-health"], t.name)
    w, h = png_size(picture)
    x, y, cw, ch = HEALTH_CROP
    title = "GroundTruth's Layer view checking the health of the world's places with their x and y swapped, which it finds, and says how to fix"
    return tile(t, embed(picture, (0, 0, TILE_W, TILE_H), (x * w, y * h, cw * w, ch * h)), title)


# Every step is recorded: the tour's first three steps, in their op log.


@functools.cache
def op_log(work: Path) -> tuple[list[dict], str]:
    """The README tour's first three steps, run again in a folder of their own with an op log,
    with GTX_DETERMINISTIC set so that the log is the same each time; gives the log's entries,
    and what `gtx replay --check` says of them last."""
    folder = work / "oplog"
    folder.mkdir()
    shutil.copy(work / "countries.geojson", folder)
    env = {**os.environ, "GTX_DETERMINISTIC": "1"}
    for args in TOUR[:3]:
        gtx(folder, *args, "--log", "ops.jsonl", env=env)
    log = [json.loads(line) for line in (folder / "ops.jsonl").read_text().splitlines()]
    checked = gtx(folder, "replay", "ops.jsonl", "--check").splitlines()[-1]
    return log, checked


def africa_style(t: Tile) -> dict:
    """Africa's countries colored by the area `gtx area` gave each, with its lakes and rivers."""
    ramp = t.ramp
    fill = ["interpolate", ["linear"], ["sqrt", ["get", "area"]], 0, ramp[0], 700, ramp[2], 1600, ramp[5]]
    return {
        "version": 8,
        "sources": {
            "africa": {"type": "geojson", "data": "oplog/africa.fgb"},
            "lakes": {"type": "geojson", "data": "africa-lakes.geojson"},
            "rivers": {"type": "geojson", "data": "africa-rivers.geojson"},
        },
        "layers": [
            {"id": "bg", "type": "background", "paint": {"background-color": t.bg}},
            {"id": "africa", "type": "fill", "source": "africa", "paint": {"fill-color": fill}},
            {"id": "borders", "type": "line", "source": "africa", "paint": {"line-color": t.bg, "line-width": 1.2}},
            {"id": "lakes", "type": "fill", "source": "lakes", "paint": {"fill-color": t.lakes}},
            {"id": "rivers", "type": "line", "source": "rivers", "paint": {"line-color": t.rivers, "line-width": 1.4}},
        ],
    }


def why_op_log(work: Path, t: Tile, f: Faces) -> str:
    log, checked = op_log(work)
    files = [log[0]["read"][0]] + [e["wrote"][0] for e in log]
    body = []
    x, w, step = 24, 512, 96
    for i, file in enumerate(files):
        y = 24 + i * step
        body.append(f'<rect x="{x}" y="{y}" width="{w}" height="44" rx="10" fill="{t.panel}" stroke="{t.edge}"/>')
        name = file["path"].rsplit("/", 1)[-1]
        text, advance = f.bold.paths([(name, t.ink)], x + 18, y + 27, 13)
        body.append(text)
        body.append(words(f.sans, kilobytes(file["size"]), t.dim, x + 18 + advance + 10, y + 27, 11.5))
        body.append(words(f.mono, f"blake3 {file['blake3'][:8]}", t.faint, x + w - 18, y + 27, 11, "end"))
        if i < len(log):
            args = TOUR[i]
            top, bottom = y + 44 + 7, y + step - 7
            ax = x + 30
            body.append(f'<line x1="{ax}" y1="{top}" x2="{ax}" y2="{bottom - 6}" stroke="{t.teal}" stroke-width="1.6"/>')
            body.append(f'<path d="M{ax - 5} {bottom - 7}L{ax} {bottom}L{ax + 5} {bottom - 7}z" fill="{t.teal}"/>')
            label = f"gtx {args[0]} {shell(args[3:])}"
            assert width_of(f.mono, label, 10.5) <= w - 48, label
            body.append(words(f.mono, label, t.teal, ax + 18, (top + bottom) / 2 + 4, 10.5))
    folder = work / "oplog"
    for layer in ["lakes", "rivers"]:
        if not (work / f"africa-{layer}.geojson").exists():
            gtx(work, "clip", f"{layer}.geojson", f"africa-{layer}.geojson", "--mask", "oplog/africa.gpkg")
    assert (folder / "africa.fgb").exists()
    picture = render(work, africa_style(t), f"why-africa.{t.name}", (448, 664), bbox="-20,-36,52,38")
    body.append(embed(picture, (556, 24, 224, 332)))
    lines = [command("gtx replay ops.jsonl --check"), *said(checked, 70)]
    body.append(terminal(t, f, (24, 384, 752, 88), lines, 11.5, 22))
    title = (
        "Three gtx commands, filter, area and reproject, as their op log keeps them: each file they read and wrote, "
        "with its size and BLAKE3 hash, and Africa's countries, as the last wrote them, colored by area; "
        "gtx replay with --check runs the log again and finds each step makes what it made"
    )
    return tile(t, "".join(body), title)


# Made for scripts and agents: an operation's schema, and an error with a code.


def why_ops_json(work: Path, t: Tile, f: Faces) -> str:
    op = json.loads(subprocess.run([str(GTX), "ops", "buffer", "--json"], capture_output=True, text=True, check=True).stdout)
    params = op["params"]
    assert list(params).index("properties") < list(params).index("required")
    hints = list(op["hints"].items())
    distance = params["properties"]["distance"]
    assert list(params["properties"])[3] == "join"

    def value(v: object) -> str:
        return json.dumps(v, separators=(", ", ": "))

    schema = [
        "{",
        f'  "key": {value(op["key"])},',
        f'  "hints": {{…, {value(hints[-1][0])}: {value(hints[-1][1])}}},',
        '  "params": {',
        '    "properties": {',
        '      "distance": {',
        f'        "type": {value(distance["type"])},',
        f'        "examples": {value(distance["examples"])}',
        "      },",
        f'      "join": {{…, "enum": {value(params["properties"]["join"]["enum"])}}},',
        "      …",
        "    },",
        f'    "required": {value(params["required"])}',
        "  }, …",
        "}",
    ]
    wrong = ["buffer", "rivers.geojson", "near.fgb", "--distance", "5 furlongs"]
    done = subprocess.run([str(GTX), *wrong], cwd=work, capture_output=True, text=True)
    assert done.returncode == 2, done
    error, usage = done.stderr.strip().splitlines()
    code, rest = error.split(": ", 1)
    # Wrapped as the terminal would, but between the code spans, not in them.
    rest = re.sub(r"`[^`]*`", lambda m: m.group().replace(" ", "\0"), rest)
    wrapped = textwrap.wrap(rest, 72 - len(code) - 2, break_on_hyphens=False)
    wrapped = [wrapped[0], *textwrap.wrap(" ".join(wrapped[1:]), 72, break_on_hyphens=False)]
    wrapped = [line.replace("\0", " ") for line in wrapped]
    lines = [command("gtx ops buffer --json"), *[json_run(line) for line in schema]]
    lines.append(command(f"gtx {shell(wrong)}"))
    lines.append([(code + ": ", ERROR), (wrapped[0], COMMAND)])
    lines += [[(line, COMMAND)] for line in wrapped[1:]]
    lines.append([(usage, OUTPUT)])
    title = (
        "gtx ops buffer with --json giving the buffer operation's key, hints and JSON Schema, and gtx buffer given "
        "a distance of 5 furlongs, refusing it with the error code param-invalid and the distances it takes"
    )
    return tile(t, terminal(t, f, (16, 16, 768, 468), lines, 11.5, 20.5), title)


# Fourteen formats: the countries written in each, and read back.


# The formats why-formats writes the countries in: each one's name, its file's extension, and the
# files beside it that it is written with.
FORMATS = [
    ("GeoJSON", "geojson", []),
    ("GeoJSON sequence", "geojsonl", []),
    ("CSV", "csv", []),
    ("TSV", "tsv", []),
    ("Shapefile", "shp", ["shx", "dbf", "prj", "cpg"]),
    ("FlatGeobuf", "fgb", []),
    ("GeoPackage", "gpkg", []),
    ("GeoParquet", "parquet", []),
    ("Arrow IPC file", "arrow", []),
    ("Arrow IPC stream", "arrows", []),
    ("KML", "kml", []),
    ("KMZ", "kmz", []),
]

# And the formats the countries are not written in: GPX, which holds no polygons, and GeoTIFF,
# which holds rasters.
ALSO = ["GPX", "GeoTIFF"]


def why_formats(work: Path, t: Tile, f: Faces) -> str:
    folder = work / "formats"
    folder.mkdir(exist_ok=True)
    source = json.loads(subprocess.run([str(GTX), "info", "countries.geojson", "--json"], cwd=work, capture_output=True, text=True, check=True).stdout)
    rows = []
    for name, ext, beside in FORMATS:
        file = folder / f"countries.{ext}"
        if not file.exists():
            gtx(work, "convert", "countries.geojson", f"formats/countries.{ext}")
        back = json.loads(subprocess.run([str(GTX), "info", str(file), "--json"], capture_output=True, text=True, check=True).stdout)
        # KML names a placemark by its `name`, so `NAME` comes back as that, with an empty
        # `description` beside it.
        kept = {field["name"].lower() for field in back["fields"]}
        assert back["features"] == source["features"] and all(field["name"].lower() in kept for field in source["fields"]), (name, back)
        size = sum((folder / f"countries.{e}").stat().st_size for e in [ext, *beside])
        rows.append((name, f".{ext}" + (f" and {len(beside)} more" if beside else ""), size, ext == "parquet"))
    rows.sort(key=lambda r: -r[2])
    body = [
        words(f.bold, f"The world's {source['features']} countries, in each format", t.ink, 28, 50, 15),
        words(f.sans, f"written by gtx, and read back with all {source['features']} and their {len(source['fields'])} fields", t.dim, 28, 74, 12.5),
    ]
    label_w = max(width_of(f.sans, name, 13) + 10 + width_of(f.mono, ext, 10.5) for name, ext, _, _ in rows)
    bar_x = 28 + label_w + 18
    bar_w = TILE_W - 28 - bar_x - 76
    top = max(size for _, _, size, _ in rows)
    step = min(34, 336 // len(rows))
    for i, (name, ext, size, picked) in enumerate(rows):
        y = 104 + i * step
        text, advance = f.sans.paths([(name, t.ink)], 28, y + 17, 13)
        body.append(text)
        body.append(words(f.mono, ext, t.faint, 28 + advance + 10, y + 17, 10.5))
        color = AMBER if picked else t.teal
        body.append(f'<rect x="{num(bar_x)}" y="{y + 4}" width="{num(bar_w * size / top)}" height="16" rx="4" fill="{color}" fill-opacity="{1 if picked else 0.8}"/>')
        body.append(words(f.mono, kilobytes(size), t.ink if picked else t.dim, bar_x + bar_w * size / top + 8, y + 17, 11))
    body.append(words(f.sans, "And GPX for points, routes and tracks, and GeoTIFF for rasters, as COGs", t.dim, 28, 470, 12.5))
    listed = ", ".join(f"{name} {kilobytes(size)}" for name, _, size, _ in rows)
    title = f"The world's {source['features']} countries written by gtx in {len(rows)} vector formats and read back whole, by size: {listed}"
    return tile(t, "".join(body), title)


# Rasters and terrain: the western United States from the Earth's elevation.


# The commands why-terrain shows, as it runs them. `gtx render` leaves pictures to live maps,
# so the heights are warped into the map's CRS here and laid under the map it draws.
TERRAIN_CRS = "EPSG:5070"
TERRAIN = [
    ["raster-clip", "elevation.tif", "west.tif", "--bbox", "-134,22,-86,56"],
    ["warp", "west.tif", "albers.tif", "--to", TERRAIN_CRS, "--resampling", "cubic"],
    ["hillshade", "albers.tif", "shade.tif", "--z", "8", "--edges"],
    ["contour", "west.tif", "contours.geojson", "--interval", "1000"],
]
TERRAIN_VIEW = "-125,28,-101,50"
# The cities of a million people or more in the view, and not Chicago, at its edge.
WEST_CITIES = "pop_max >= 1000000 AND longitude < -100"
TERRAIN_SIZE = (1600, 1000)

# The colors of heights, in meters: the tints of a relief map, shaded by the hillshade.
TINTS = {
    "light": [(0, "#bcd6b4"), (600, "#d9dfb4"), (1300, "#e3d3a4"), (2000, "#cfb38c"), (2800, "#b89c86"), (3600, "#efebe6")],
    "dark": [(0, "#2b4a38"), (600, "#43543b"), (1300, "#5a573c"), (2000, "#654f3c"), (2800, "#5f5048"), (3600, "#8b8680")],
}

# What gtx writes in a GeoTIFF: each TIFF field type's size and struct code.
TIFF_TYPES = {1: "B", 2: "s", 3: "H", 4: "I", 6: "b", 7: "B", 8: "h", 9: "i", 11: "f", 12: "d", 16: "Q"}


def tiff_cells(file: Path) -> tuple[int, int, list[float], tuple[float, float, float, float]]:
    """The first band of a GeoTIFF gtx wrote, little-endian and tiled, deflated or not and with
    horizontal differencing or not: its width, height, cells row by row, and its box in longitude
    and latitude."""
    data = file.read_bytes()
    assert data[:4] == b"II*\x00", "a little-endian TIFF"
    (ifd,) = struct.unpack_from("<I", data, 4)
    (n,) = struct.unpack_from("<H", data, ifd)
    tags: dict[int, list] = {}
    for k in range(n):
        at = ifd + 2 + 12 * k
        tag, kind, count = struct.unpack_from("<HHI", data, at)
        code = TIFF_TYPES[kind]
        size = struct.calcsize(f"<{code}") * count
        where = at + 8 if size <= 4 else struct.unpack_from("<I", data, at + 8)[0]
        tags[tag] = [data[where : where + count]] if kind == 2 else list(struct.unpack_from(f"<{count}{code}", data, where))
    width, height = tags[256][0], tags[257][0]
    tw, th = tags[322][0], tags[323][0]
    compression, predictor = tags[259][0], tags.get(317, [1])[0]
    assert tags.get(277, [1])[0] == 1 and compression in (1, 8) and predictor in (1, 2), (compression, predictor)
    code = {(8, 1): "B", (16, 1): "H", (16, 2): "h", (32, 3): "f"}[(tags[258][0], tags.get(339, [1])[0])]
    bits = {"B": 0xFF, "H": 0xFFFF, "h": 0xFFFF}
    cells = [0.0] * (width * height)
    across = (width + tw - 1) // tw
    for i, (offset, count) in enumerate(zip(tags[324], tags[325])):
        raw = data[offset : offset + count]
        if compression == 8:
            raw = zlib.decompress(raw)
        values = list(struct.unpack(f"<{tw * th}{code}", raw[: tw * th * struct.calcsize(code)]))
        if predictor == 2:
            mask = bits[code]
            for r in range(th):
                for c in range(1, tw):
                    values[r * tw + c] = (values[r * tw + c] + values[r * tw + c - 1]) & mask
            if code == "h":
                values = [v - 0x10000 if v >= 0x8000 else v for v in values]
        tx, ty = (i % across) * tw, (i // across) * th
        for r in range(min(th, height - ty)):
            row = (ty + r) * width + tx
            cells[row : row + min(tw, width - tx)] = values[r * tw : r * tw + min(tw, width - tx)]
    sx, sy = tags[33550][0], tags[33550][1]
    tie = tags[33922]
    west, north = tie[3] - tie[0] * sx, tie[4] + tie[1] * sy
    return width, height, cells, (west, north - height * sy, west + width * sx, north)


def write_png(file: Path, width: int, height: int, rgba: bytes) -> Path:
    """An RGBA PNG, as zlib and struct write one."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    rows = b"".join(b"\0" + rgba[y * width * 4 : (y + 1) * width * 4] for y in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    file.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
    return file


def tint(stops: list[tuple[float, str]], h: float) -> tuple[float, float, float]:
    def rgb(c: str) -> tuple[int, int, int]:
        return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)

    if h <= stops[0][0]:
        return rgb(stops[0][1])
    for (h0, c0), (h1, c1) in zip(stops, stops[1:]):
        if h <= h1:
            k = (h - h0) / (h1 - h0)
            a, b = rgb(c0), rgb(c1)
            return tuple(a[j] + (b[j] - a[j]) * k for j in range(3))
    return rgb(stops[-1][1])


@functools.cache
def terrain(work: Path) -> Path:
    """TERRAIN run on the Earth's elevation, in `work`; gives the folder."""
    earth(work, "elevation.tif")
    for args in TERRAIN:
        gtx(work, *args)
    return work


def relief(work: Path, t: Tile) -> tuple[Path, tuple[float, float, float, float]]:
    """The warped heights tinted and shaded, as a PNG in `work`; gives it and its box in the
    map's CRS."""
    width, height, heights, box = tiff_cells(work / "albers.tif")
    sw, sh, shades, _ = tiff_cells(work / "shade.tif")
    assert (sw, sh) == (width, height)
    stops = TINTS[t.name]
    rgba = bytearray()
    for h, shade in zip(heights, shades):
        if h <= 0 or shade == 0:
            rgba += b"\0\0\0\0"
            continue
        light = min(max(shade / 180, 0.45), 1.25)
        r, g, b = tint(stops, h)
        rgba += bytes([min(255, round(r * light)), min(255, round(g * light)), min(255, round(b * light)), 255])
    return write_png(work / f"relief.{t.name}.png", width, height, bytes(rgba)), box


def framed(work: Path, crs: str, bbox: str, size: tuple[int, int]) -> tuple[float, float, float]:
    """Where `gtx render --crs crs --bbox bbox` at `size` puts the map's projected coordinates:
    the pixels to a unit, and the pixel of the origin. It frames the box as its points, 33 along
    each side, projected, and centers that frame inside 16 pixels of padding."""
    w, s, e, n = (float(v) for v in bbox.split(","))
    steps = 32
    points = []
    for i in range(steps + 1):
        x, y = w + (e - w) * i / steps, s + (n - s) * i / steps
        points += [[x, s], [x, n], [w, y], [e, y]]
    feature = {"type": "Feature", "properties": {}, "geometry": {"type": "MultiPoint", "coordinates": points}}
    (work / "frame.geojson").write_text(json.dumps(feature))
    gtx(work, "reproject", "frame.geojson", "frame.fgb", "--to", crs, "--quiet")
    info = subprocess.run([str(GTX), "info", "frame.fgb", "--json"], cwd=work, capture_output=True, text=True, check=True)
    minx, miny, maxx, maxy = json.loads(info.stdout)["bbox"]
    width, height = size
    pad = 16
    scale = min((width - 2 * pad) / (maxx - minx), (height - 2 * pad) / (maxy - miny))
    ox = (width - (maxx - minx) * scale) / 2 - minx * scale
    oy = (height + (maxy - miny) * scale) / 2 + miny * scale
    return scale, ox, oy


def why_terrain(work: Path, t: Tile, f: Faces) -> str:
    terrain(work)
    image, (w, s, e, n) = relief(work, t)
    scale, ox, oy = framed(work, TERRAIN_CRS, TERRAIN_VIEW, TERRAIN_SIZE)
    # The relief's box on the tile, which is half the map's size.
    k = TILE_W / TERRAIN_SIZE[0]
    x0, y0 = (ox + w * scale) * k, (oy - n * scale) * k
    x1, y1 = (ox + e * scale) * k, (oy - s * scale) * k
    data = base64.b64encode(image.read_bytes()).decode()
    under = (
        f'<rect width="{TILE_W}" height="{TILE_H}" fill="{t.lakes}"/>'
        f'<image x="{num(x0)}" y="{num(y0)}" width="{num(x1 - x0)}" height="{num(y1 - y0)}" preserveAspectRatio="none" '
        f'href="data:image/png;base64,{data}"/>'
    )
    ink = "#3b3a33" if not t.dark else "#e8e2d6"
    style = {
        "version": 8,
        "sources": {
            "contours": {"type": "geojson", "data": "contours.geojson"},
            "states": {"type": "geojson", "data": earth(work, "states.fgb")},
            "lakes": {"type": "geojson", "data": earth(work, "lakes.fgb")},
            "rivers": {"type": "geojson", "data": earth(work, "rivers.fgb")},
            "places": {"type": "geojson", "data": "places.geojson"},
        },
        "layers": [
            {"id": "contours", "type": "line", "source": "contours", "gtx:where": "elev > 0", "paint": {"line-color": ink, "line-width": 1.1, "line-opacity": 0.32}},
            {"id": "states", "type": "line", "source": "states", "paint": {"line-color": ink, "line-width": 1.4, "line-opacity": 0.45}},
            {"id": "lakes", "type": "fill", "source": "lakes", "paint": {"fill-color": t.lakes}},
            {"id": "rivers", "type": "line", "source": "rivers", "paint": {"line-color": t.rivers, "line-width": 1.6}},
            {"id": "cities", "type": "circle", "source": "places", "gtx:where": WEST_CITIES, "paint": {"circle-radius": 5, "circle-color": AMBER, "circle-stroke-color": t.bg, "circle-stroke-width": 1.5}},
            {
                "id": "city-labels",
                "type": "symbol",
                "source": "places",
                "gtx:where": WEST_CITIES,
                "layout": {"text-field": ["get", "name"], "text-size": 22, "text-anchor": "left", "text-offset": [0.5, 0], "symbol-sort-key": ["-", ["get", "pop_max"]]},
                "paint": {"text-color": ink, "text-halo-color": t.bg, "text-halo-width": 2.5},
            },
        ],
    }
    picture = render(work, style, f"why-terrain-map.{t.name}", TERRAIN_SIZE, TERRAIN_CRS, TERRAIN_VIEW)
    lines = [command(f"gtx {shell(args)}") for args in TERRAIN]
    body = under + embed(picture, (0, 0, TILE_W, TILE_H)) + terminal(t, f, (16, 366, 768, 118), lines, 11.5, 23)
    title = (
        "The western United States drawn from the elevation built into GroundTruth: warped to an Albers projection, "
        "tinted by height, hillshaded and contoured every 1000 meters, with the four gtx commands that made it"
    )
    return tile(t, body, title)


# It reads only what it needs: New York's counties from a file of every US county, on the web.


REMOTE = ["clip", "https://flatgeobuf.org/test/data/UScounties.fgb", "ny.fgb", "--bbox", "-80,40,-72,45"]
REMOTE_READ = re.compile(r"the (\d+) of (\d+) features that meet the box, fetching ([\d.]+) (\w+) of ([\d.]+) (\w+) in (\d+) requests")


@functools.cache
def remote(work: Path) -> re.Match:
    """REMOTE run, over https, as the README's section on it runs it; gives what it said it read."""
    said = gtx(work, *REMOTE)
    found = REMOTE_READ.search(said)
    assert found, said
    return found


def why_remote(work: Path, t: Tile, f: Faces) -> str:
    found = remote(work)
    features, total, fetched, fetched_unit, size, size_unit, requests = found.groups()
    units = {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9}
    share = float(fetched) * units[fetched_unit] / (float(size) * units[size_unit])
    (work / "remote-box.geojson").write_text(json.dumps(box_ring(REMOTE[-1])))
    style = {
        "version": 8,
        "sources": {
            "countries": {"type": "geojson", "data": "countries.geojson"},
            "states": {"type": "geojson", "data": earth(work, "states.fgb")},
            "lakes": {"type": "geojson", "data": earth(work, "lakes.fgb")},
            "ny": {"type": "geojson", "data": "ny.fgb"},
            "box": {"type": "geojson", "data": "remote-box.geojson"},
        },
        "layers": [
            {"id": "bg", "type": "background", "paint": {"background-color": t.bg}},
            {"id": "land", "type": "fill", "source": "countries", "paint": {"fill-color": t.land}},
            {"id": "states", "type": "line", "source": "states", "paint": {"line-color": t.rule, "line-width": 1.6}},
            {"id": "lakes", "type": "fill", "source": "lakes", "paint": {"fill-color": t.bg}},
            {"id": "ny", "type": "fill", "source": "ny", "paint": {"fill-color": t.teal, "fill-opacity": 0.85}},
            {"id": "ny-lines", "type": "line", "source": "ny", "paint": {"line-color": t.bg, "line-width": 1}},
            {"id": "box", "type": "line", "source": "box", "paint": {"line-color": AMBER, "line-width": 3.5}},
        ],
    }
    picture = render(work, style, f"why-remote-map.{t.name}", (1600, 744), "EPSG:5070", "-125,24,-66,50")
    body = [embed(picture, (0, 0, TILE_W, 372))]
    body.append(words(f.bold, f"{features} of {int(total):,} counties", t.ink, 28, 48, 15))
    body.append(words(f.sans, "the ones that meet the box, read through", t.dim, 28, 70, 12))
    body.append(words(f.sans, "the file's spatial index", t.dim, 28, 88, 12))
    url = REMOTE[1]
    lines = [command(f"gtx clip {url} \\"), [(f"    {shell(REMOTE[2:])}", COMMAND)], []]
    x, y, w, h = 16, 384, 768, 100
    body.append(terminal(t, f, (x, y, w, h), lines, 11.5, 23))
    bar_x, bar_y, bar_w = x + 22, y + 74, 330
    body.append(f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="10" rx="5" fill="#24384a"/>')
    body.append(f'<rect x="{bar_x}" y="{bar_y}" width="{num(max(bar_w * share, 10))}" height="10" rx="5" fill="{AMBER}"/>')
    fetched_text, advance = f.mono.paths([(f"{fetched} {fetched_unit}", AMBER), (f" of {size} {size_unit}, in {requests} requests", COMMAND)], bar_x + bar_w + 16, bar_y + 10, 11.5)
    assert bar_x + bar_w + 16 + advance <= x + w - 14
    body.append(fetched_text)
    title = (
        f"The United States' counties with New York's {features} of the {int(total):,} in a box, read by gtx clip from a file on the web "
        f"through its spatial index, fetching {fetched} {fetched_unit} of {size} {size_unit} in {requests} requests"
    )
    return tile(t, "".join(body), title)


# Pages to print: the guide's two pages, laid out by gtx layout.


# The pages why-page shows, the one at the back first: the guide's first page, and its page from
# a layout file.
PAGES = [
    ["layout", "--style", "world.json", "-o", "africa.png", "--title", "Africa", "--crs", "+proj=laea +lat_0=0 +lon_0=17", "--bbox", "-20,-36,55,38", "--inset", "--credit", "Data: Natural Earth", "--dpi", "100"],
    ["layout", "hemispheres.json", "-o", "hemispheres.png", "--dpi", "100"],
]
PAGE_COMMAND = ["layout", "hemispheres.json", "-o", "hemispheres.pdf"]


@functools.cache
def pages(work: Path) -> tuple[list[Path], str]:
    """PAGES drawn by `gtx layout`, with the styles they use from the guide; gives them, and what
    PAGE_COMMAND says."""
    for name in ["world.json", "hemispheres.json"]:
        shutil.copy(ROOT / "docs" / "user_guide" / "styles" / name, work / name)
    for args in PAGES:
        gtx(work, *args, "--quiet")
    report = gtx(work, *PAGE_COMMAND)
    return [work / args[args.index("-o") + 1] for args in PAGES], report


def why_page(work: Path, t: Tile, f: Faces) -> str:
    drawn_pages, report = pages(work)
    w = 372
    body = ['<filter id="shadow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="7"/></filter>']
    for picture, (cx, cy, turn) in zip(drawn_pages, [(290, 160, -5), (502, 200, 4)]):
        pw, ph = png_size(picture)
        h = w * ph / pw
        place = f"translate({cx} {cy}) rotate({turn}) translate({-w / 2} {num(-h / 2)})"
        body.append(f'<rect transform="{place}" x="3" y="9" width="{w}" height="{num(h)}" fill="#000" opacity="{0.5 if t.dark else 0.2}" filter="url(#shadow)"/>')
        body.append(f'<g transform="{place}">{embed(picture, (0, 0, w, h))}<rect width="{w}" height="{num(h)}" fill="none" stroke="#000" stroke-opacity="0.12"/></g>')
    lines = [command(f"gtx {shell(PAGE_COMMAND)}"), *said(report, 73)]
    body.append(terminal(t, f, (16, 376, 768, 108), lines, 11.5, 20))
    title = (
        "Two A4 pages gtx layout drew: Africa in an equal-area projection with a title, a legend, a scale bar and an inset, "
        "and the two hemispheres from a layout file, as a PDF"
    )
    return tile(t, "".join(body), title)


# It runs in a browser too: the Playground's spatial index, at its address.


PLAYGROUND = "rich-iannone.github.io/groundtruth/playground/"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


@functools.cache
def playground(work: Path) -> dict[str, Path]:
    """The Playground's section on the spatial index, as Chrome shows it in each theme, from the
    docs built in docs/_site; gives the PNGs."""
    site = ROOT / "docs" / "_site"
    if not (site / "playground" / "index.html").exists():
        sys.exit("docs/_site/playground is missing: build the docs first")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("why-playground needs Playwright: run this with --with playwright")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = {}
    width = 1100
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            for theme in ["light", "dark"]:
                page = browser.new_page(viewport={"width": width, "height": 720}, device_scale_factor=2, color_scheme=theme, reduced_motion="reduce")
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/playground/")
                page.wait_for_selector("#gp-idx-canvas")
                # The button back to the top shows once the page has scrolled.
                page.add_style_tag(content=".gd-back-to-top{display:none!important}")
                page.locator("#gp-idx-canvas").scroll_into_view_if_needed()
                page.wait_for_timeout(2500)
                top = page.evaluate("document.querySelector('#gp-idx-canvas').getBoundingClientRect().top + window.scrollY")
                nav = page.evaluate("document.querySelector('header, nav.navbar').getBoundingClientRect().height")
                page.evaluate(f"window.scrollTo(0, {top} - {nav} - 20)")
                page.wait_for_timeout(800)
                # Below the navigation bar, whose count of the repository's stars would date the
                # picture.
                picture = work / f"playground.{theme}.png"
                page.screenshot(path=str(picture), clip={"x": 0, "y": nav + 1, "width": width, "height": width * (TILE_H - 40) / TILE_W})
                out[theme] = picture
            browser.close()
    finally:
        server.shutdown()
    return out


def why_playground(work: Path, t: Tile, f: Faces) -> str:
    picture = playground(work)[t.name]
    bar = "#e9eef2" if not t.dark else "#16293a"
    body = [f'<rect width="{TILE_W}" height="40" fill="{bar}"/>', f'<line x1="0" y1="40.5" x2="{TILE_W}" y2="40.5" stroke="{t.edge}"/>']
    for i, color in enumerate(["#ff5f57", "#febc2e", "#28c840"]):
        body.append(f'<circle cx="{22 + i * 18}" cy="20" r="5.5" fill="{color}"/>')
    body.append(f'<rect x="170" y="9" width="460" height="22" rx="11" fill="{t.panel}" stroke="{t.edge}"/>')
    body.append(words(f.sans, PLAYGROUND, t.dim, 400, 24.5, 10.5, "middle"))
    body.append(embed(picture, (0, 41, TILE_W, TILE_H - 41)))
    title = (
        "The Playground, gtx compiled to WebAssembly, in a browser: a search of the world's countries through a FlatGeobuf "
        "file's spatial index, finding the 5 of 177 whose boxes touch Japan's"
    )
    return tile(t, "".join(body), title)


# Each picture of the README's "Why GroundTruth", by name, its function, and whether it is
# drawn lossless.
WHY = {
    "why-app": (why_app, False),
    "why-one-file": (why_one_file, True),
    "why-health": (why_health, False),
    "why-op-log": (why_op_log, False),
    "why-ops-json": (why_ops_json, True),
    "why-formats": (why_formats, True),
    "why-terrain": (why_terrain, False),
    "why-remote": (why_remote, False),
    "why-page": (why_page, False),
    "why-playground": (why_playground, False),
}

# The pictures of "Why GroundTruth" that show the app, which --check draws again too, and the
# screenshot each is drawn from.
WHY_SHOTS = {"why-app": "app-bookmarks", "why-health": "app-health"}

NAMES = ["hero", "projections", "africa", *SHOTS, *WHY]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--open", action="store_true", help="open what was drawn")
    parser.add_argument("--only", metavar="NAME,...", help="draw only these pictures: " + ", ".join(NAMES))
    parser.add_argument("--check", action="store_true", help="draw nothing, but say which pictures of the app it now draws otherwise")
    args = parser.parse_args()
    names = args.only.split(",") if args.only else NAMES
    unknown = [n for n in names if n not in NAMES]
    if unknown:
        parser.error(f"no picture is named {', '.join(unknown)}; they are {', '.join(NAMES)}")
    checked = [n for n in names if n in SHOTS or n in WHY_SHOTS]
    if args.check and not checked:
        parser.error(f"--check compares only the pictures of the app: {', '.join([*SHOTS, *WHY_SHOTS])}")
    for tool in [GTX, APP]:
        if not tool.exists():
            sys.exit(f"{tool.relative_to(ROOT)} is missing: build it first")
    OUT.mkdir(parents=True, exist_ok=True)
    sans, bold, mono = Outlines(SANS), Outlines(SANS_BOLD), Outlines(MONO, tracking=0)
    faces = Faces(sans, bold, mono)
    written: list[Path] = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for f in NE.glob("*.geojson"):
            shutil.copy(f, work / f.name)
        if args.check:
            return check(work, checked, faces)
        if "hero" in names:
            data = hero_data(work)
            for t in [LIGHT, DARK]:
                theme = "dark" if t.dark else "light"
                written.append(write(OUT / f"hero.{theme}.svg", hero(data, t, sans, bold, mono)))
        if "projections" in names:
            for dark in [False, True]:
                written.append(write(OUT / f"projections.{'dark' if dark else 'light'}.svg", gallery(work, dark, sans, bold, mono)))
        if "africa" in names:
            written.append(tour(work))
        written += screenshots(work, [n for n in names if n in SHOTS])
        for name in [n for n in names if n in WHY]:
            figure, lossless = WHY[name]
            for t in [TILE_LIGHT, TILE_DARK]:
                written.append(drawn(work, figure(work, t, faces), f"{name}.{t.name}", lossless))
    for p in written:
        print(f"  {p.relative_to(ROOT)}  {p.stat().st_size // 1024} KB")
    if args.open:
        subprocess.run(["open", *[str(p) for p in written if p.suffix == ".webp" or p.name == "africa.svg"]], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
