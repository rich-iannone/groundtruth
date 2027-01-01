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
- `app-tools`: the places within 100 km of a river, selected by location in the Tools view, in a
  taller window, to show the tool's form.
- `app-project`: a project opened, Atlas.gt, with the History view showing the operations its op
  log keeps: the rivers buffered by 50 km and dissolved, by the gtx in build/.
- `app-layout`: a project opened, Africa.gt, with the Layout view showing the page it sets up:
  Africa in an equal-area projection centered on it, with a title, a legend and an inset.
- `app-url`: the United States' counties read from FlatGeobuf's https URL, colored by state, with
  the Layer view's Info naming the URL (so this needs the network).
- `app-streets`, `app-measure` and `app-download`: the window over downtown Toronto, with
  OpenStreetMap's streets fetched from OpenFreeMap (so these need the network): a feature
  picked, measurements kept, and the sheet that downloads an area.
- `africa`: the map the README's tour ends with, made by the tour's own commands.

Text is set as outlines of IBM Plex Sans and IBM Plex Mono, as the logo's is (brand.py), so
the pictures look the same wherever they are shown. The hero moves by SMIL, which browsers run
in an SVG shown as an image, as GitHub shows it.

Usage: uv run --with uharfbuzz --with fonttools python tools/brand/readme.py [--open]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from brand import AMBER, INK_DARK, INK_LIGHT, ROOT, SAND, TEAL_DARK, TEAL_LIGHT, Outlines, svg, write

OUT = ROOT / "assets" / "readme"
NE = ROOT / "tests" / "fixtures" / "ne"
GTX = ROOT / "build" / "gtx"
APP = ROOT / "build" / "GroundTruth"
FONTS = Path.home() / "Library" / "Fonts"
SANS = FONTS / "IBMPlexSans-Medium.ttf"
SANS_BOLD = FONTS / "IBMPlexSans-SemiBold.ttf"
MONO = FONTS / "IBMPlexMono-Medium.ttf"


def gtx(work: Path, *args: str) -> str:
    """Runs gtx in `work`; gives what it said on standard error, where it reports."""
    done = subprocess.run([str(GTX), *args], cwd=work, capture_output=True, text=True)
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
    # The last `--size` given is the one the window takes.
    "app-tools": ["--size", "1280x1000", "--at", "45,-1,2.0", "--tool", "spatial-filter", "--param", "with=rivers", "--param", "distance=100 km", "--run", "countries.geojson", "rivers.geojson", "places.geojson"],
    "app-project": ["--panel", "history", "Atlas.gt"],
    "app-layout": ["--panel", "layout", "Africa.gt"],
    "app-url": ["--at", "-90,35,4.4", "--color-by", "STATE_FIPS", "--panel", "info", "https://flatgeobuf.org/test/data/UScounties.fgb"],
    "app-streets": ["--basemap", "map", "--at", "-79.3862,43.6436,16.3", "--pin", "-79.38709,43.64256"],
    "app-measure": ["--basemap", "map", "--at", "-79.3860,43.6560,13.9", "--measurement", "2"],
    "app-download": ["--at", "-79.38,43.66,12", "--panel", "hidden", "--download"],
    "app-elevation": ["--elevation", "--at", "84,31,4", "--panel", "style"],
    "app-terrain": ["--elevation", "--at", "84,31,4", "--tool", "contour", "--param", "interval=1000", "--run"],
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


def screenshots(work: Path) -> list[Path]:
    out = []
    # A home of its own, so that the window lists no file opened lately on this computer.
    env = {**os.environ, "HOME": str(work)}
    # The file app-health checks.
    gtx(work, "swap-xy", "places.geojson", "swapped.geojson")
    # The projects app-project and app-layout open.
    project(work)
    page_project(work)
    for name, args in SHOTS.items():
        # Only app-measure keeps measurements, and only app-bookmarks bookmarks; the others are
        # of a window that has none.
        kept = measurements(work) if name == "app-measure" else bookmarks(work) if name == "app-bookmarks" else None
        for theme in ["light", "dark"]:
            png = work / f"{name}.{theme}.png"
            done = subprocess.run([str(APP), "--screenshot", str(png), "--size", "1280x800", "--theme", theme, *args], cwd=work, env=env, capture_output=True, text=True)
            if done.returncode != 0:
                sys.exit(f"GroundTruth {name} failed:\n{done.stderr}")
            webp = OUT / f"{name}.{theme}.webp"
            subprocess.run(["cwebp", "-quiet", "-q", "86", "-resize", "1600", "0", str(png), "-o", str(webp)], check=True)
            out.append(webp)
        if kept:
            kept.unlink()
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--open", action="store_true", help="open what was drawn")
    args = parser.parse_args()
    for tool in [GTX, APP]:
        if not tool.exists():
            sys.exit(f"{tool.relative_to(ROOT)} is missing: build it first")
    OUT.mkdir(parents=True, exist_ok=True)
    sans, bold, mono = Outlines(SANS), Outlines(SANS_BOLD), Outlines(MONO, tracking=0)
    written: list[Path] = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for f in NE.glob("*.geojson"):
            shutil.copy(f, work / f.name)
        data = hero_data(work)
        for t in [LIGHT, DARK]:
            theme = "dark" if t.dark else "light"
            written.append(write(OUT / f"hero.{theme}.svg", hero(data, t, sans, bold, mono)))
            written.append(write(OUT / f"projections.{theme}.svg", gallery(work, t.dark, sans, bold, mono)))
        written.append(tour(work))
        written += screenshots(work)
    for p in written:
        print(f"  {p.relative_to(ROOT)}  {p.stat().st_size // 1024} KB")
    if args.open:
        subprocess.run(["open", *[str(p) for p in written if p.suffix == ".webp" or p.name == "africa.svg"]], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
