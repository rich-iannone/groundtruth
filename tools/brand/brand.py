"""
Draws GroundTruth's brand: the mark, the logos in their shapes, the favicons, the social card and
the app's icon, into assets/logo, assets/app and docs/assets/logo.

The mark is a trig point (the triangle a map draws for a survey pillar, the ground truth that
every other measurement is tied to) at the summit of a hill drawn in contour lines, on a squircle
of deep sea blue. The wordmark is IBM Plex Sans SemiBold, under the SIL Open Font License, drawn as
outlines so that nothing needs the font to show it.

    uv run --with uharfbuzz --with fonttools python tools/brand/brand.py [--open]

rsvg-convert draws the PNGs, and on a Mac, iconutil makes the app's .icns.
"""

from __future__ import annotations

import argparse
import math
import shutil
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
LOGO = ROOT / "assets" / "logo"
APP = ROOT / "assets" / "app"
DOCS = ROOT / "docs" / "assets" / "logo"
FONT = Path.home() / "Library" / "Fonts" / "IBMPlexSans-SemiBold.ttf"

# The palette: the sea the hill rises from, the sand of its contours, the amber of the trig point,
# and the ink and teal of the wordmark on light pages and on dark.
SEA_TOP = "#14506a"
SEA_BOTTOM = "#0a1c2e"
SAND = "#e9e4d4"
AMBER = "#f5a524"
INK_LIGHT = "#0b1f33"
TEAL_LIGHT = "#0e7490"
INK_DARK = "#eef2f6"
TEAL_DARK = "#5fd4e6"


# Geometry

Point = tuple[float, float]


def smooth_closed(pts: list[Point], digits: int = 1) -> str:
    """A closed path through `pts`, as cubic Béziers on a Catmull-Rom spline."""
    n = len(pts)

    def f(v: float) -> str:
        s = f"{v:.{digits}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s

    out = [f"M{f(pts[0][0])} {f(pts[0][1])}"]
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        out.append(f"C{f(c1[0])} {f(c1[1])} {f(c2[0])} {f(c2[1])} {f(p2[0])} {f(p2[1])}")
    return "".join(out) + "Z"


def resample(pts: list[Point], n: int) -> list[Point]:
    """`n` points spaced evenly along the closed line through `pts`."""
    lengths = [0.0]
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        lengths.append(lengths[-1] + math.dist(a, b))
    total = lengths[-1]
    out = []
    j = 0
    for k in range(n):
        want = total * k / n
        while lengths[j + 1] < want:
            j += 1
        a, b = pts[j], pts[(j + 1) % len(pts)]
        t = (want - lengths[j]) / max(lengths[j + 1] - lengths[j], 1e-12)
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def squircle(x: float, y: float, size: float, n: float = 5.0) -> str:
    """The superellipse |x|ⁿ + |y|ⁿ = 1 filling the square at `x`, `y` of side `size`."""
    r = size / 2
    cx, cy = x + r, y + r
    dense = []
    for i in range(4000):
        t = 2 * math.pi * i / 4000
        c, s = math.cos(t), math.sin(t)
        dense.append((cx + r * math.copysign(abs(c) ** (2 / n), c), cy + r * math.copysign(abs(s) ** (2 / n), s)))
    return smooth_closed(resample(dense, 160))


# The hill: a height field of a summit, steep to the north-east and gentle to the south-west,
# with a few knolls and hollows on its flanks and a lower hill beyond, whose contours are traced
# by marching squares. Contours of one field never cross, and crowd together where the hill is
# steep, as on a real map.
MAIN = (0.58, 0.40)
KNOLLS = [
    # x, y, spread, height (a hollow when negative)
    (0.28, 0.66, 0.08, 0.12),
    (0.80, 0.78, 0.09, -0.10),
    (0.46, 0.18, 0.06, 0.04),
    (0.18, 0.40, 0.07, -0.05),
    (0.02, 1.05, 0.20, 0.50),
]
LEVELS = [0.70, 0.52, 0.39, 0.28, 0.19, 0.11]


def height(x: float, y: float) -> float:
    # The summit, along and across a line 35° up from east, falling faster up it than down it.
    a = math.radians(35)
    u = (x - MAIN[0]) * math.cos(a) - (y - MAIN[1]) * math.sin(a)
    v = (x - MAIN[0]) * math.sin(a) + (y - MAIN[1]) * math.cos(a)
    along = 0.13 if u > 0 else 0.34
    z = math.exp(-(u * u / (2 * along * along) + v * v / (2 * 0.24 * 0.24)))
    for kx, ky, spread, h in KNOLLS:
        z += h * math.exp(-((x - kx) ** 2 + (y - ky) ** 2) / (2 * spread * spread))
    return z


def isolines(level: float, n: int = 240, lo: float = -0.08, hi: float = 1.08) -> list[tuple[list[Point], bool]]:
    """The lines where the field is `level`, traced over a grid of `n` cells a side from `lo` to
    `hi`, as runs of points and whether each closes on itself."""
    d = (hi - lo) / n
    grid = [[height(lo + i * d, lo + j * d) for i in range(n + 1)] for j in range(n + 1)]

    def cross(a: Point, b: Point, va: float, vb: float) -> Point:
        t = (level - va) / (vb - va)
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

    segments = []
    for j in range(n):
        for i in range(n):
            x0, y0 = lo + i * d, lo + j * d
            corners = [(x0, y0), (x0 + d, y0), (x0 + d, y0 + d), (x0, y0 + d)]
            values = [grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i]]
            hits = []
            for k in range(4):
                va, vb = values[k], values[(k + 1) % 4]
                if (va >= level) != (vb >= level):
                    hits.append(cross(corners[k], corners[(k + 1) % 4], va, vb))
            if len(hits) == 2:
                segments.append((hits[0], hits[1]))
            elif len(hits) == 4:
                # A saddle in one cell: join the crossings as the cell's centre says.
                centre = sum(values) / 4
                if (centre >= level) == (values[0] >= level):
                    segments += [(hits[0], hits[1]), (hits[2], hits[3])]
                else:
                    segments += [(hits[0], hits[3]), (hits[1], hits[2])]

    def key(p: Point) -> tuple[int, int]:
        return (round(p[0] * 1e7), round(p[1] * 1e7))

    ends: dict[tuple[int, int], list[int]] = {}
    for k, (a, b) in enumerate(segments):
        ends.setdefault(key(a), []).append(k)
        ends.setdefault(key(b), []).append(k)
    used = [False] * len(segments)
    lines = []
    for k in range(len(segments)):
        if used[k]:
            continue
        used[k] = True
        line = [segments[k][0], segments[k][1]]
        for forward in (True, False):
            while True:
                tip = line[-1] if forward else line[0]
                nxt = [m for m in ends.get(key(tip), []) if not used[m]]
                if not nxt:
                    break
                m = nxt[0]
                used[m] = True
                a, b = segments[m]
                other = b if key(a) == key(tip) else a
                if forward:
                    line.append(other)
                else:
                    line.insert(0, other)
        closed = key(line[0]) == key(line[-1])
        lines.append((line[:-1] if closed else line, closed))
    return lines


def smooth_open(pts: list[Point], digits: int = 1) -> str:
    """An open path through `pts`, as cubic Béziers on a Catmull-Rom spline."""

    def f(v: float) -> str:
        s = f"{v:.{digits}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s

    out = [f"M{f(pts[0][0])} {f(pts[0][1])}"]
    n = len(pts)
    for i in range(n - 1):
        p0, p1, p2, p3 = pts[max(i - 1, 0)], pts[i], pts[i + 1], pts[min(i + 2, n - 1)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        out.append(f"C{f(c1[0])} {f(c1[1])} {f(c2[0])} {f(c2[1])} {f(p2[0])} {f(p2[1])}")
    return "".join(out)


def even(pts: list[Point], spacing: float, closed: bool) -> list[Point]:
    """`pts` again, spaced about `spacing` apart along the line."""
    run = pts + [pts[0]] if closed else pts
    lengths = [0.0]
    for a, b in zip(run, run[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    total = lengths[-1]
    n = max(int(total / spacing), 4 if closed else 2)
    out = []
    j = 0
    for k in range(n if closed else n + 1):
        want = total * k / n
        while j < len(lengths) - 2 and lengths[j + 1] < want:
            j += 1
        a, b = run[j], run[j + 1]
        t = (want - lengths[j]) / max(lengths[j + 1] - lengths[j], 1e-12)
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


_CONTOURS: dict[tuple[float, float, float], list[tuple[list[Point], bool]]] = {}


def contours(level: float, lo: float, hi: float) -> list[tuple[list[Point], bool]]:
    if (level, lo, hi) not in _CONTOURS:
        _CONTOURS[(level, lo, hi)] = [(even(line, 0.022, closed), closed) for line, closed in isolines(level, lo=lo, hi=hi)]
    return _CONTOURS[(level, lo, hi)]


def contour_paths(level: float, unit: float, x0: float, y0: float, lo: float = -0.08, hi: float = 1.08) -> str:
    """The `d` of the contour at `level`, drawn in the square at `x0`, `y0` of side `unit`, over
    the field from `lo` to `hi`."""
    out = []
    for line, closed in contours(level, lo, hi):
        pts = [(x0 + unit * x, y0 + unit * y) for x, y in line]
        out.append(smooth_closed(pts) if closed else smooth_open(pts))
    return "".join(out)


def trig(level: float, unit: float, x0: float = 0.0, y0: float = 0.0, side: float = 0.22) -> tuple[str, Point, float]:
    """The trig point's triangle, pointing up, in the middle of the highest contour (at `level`),
    and its centre and side."""
    ring = max(contours(level, -0.08, 1.08), key=lambda c: len(c[0]))[0]
    mx = sum(p[0] for p in ring) / len(ring)
    my = sum(p[1] for p in ring) / len(ring)
    cx, cy = x0 + unit * mx, y0 + unit * my
    s = unit * side
    h = s * math.sqrt(3) / 2
    top = (cx, cy - 2 * h / 3)
    left = (cx - s / 2, cy + h / 3)
    right = (cx + s / 2, cy + h / 3)
    d = f"M{top[0]:.1f} {top[1]:.1f}L{right[0]:.1f} {right[1]:.1f}L{left[0]:.1f} {left[1]:.1f}Z"
    return d, (cx, cy), s


# The mark


@dataclass(frozen=True)
class Detail:
    """How much of the hill the mark draws, for the size it is shown at."""

    levels: list[float]
    opacities: list[float]
    # The contours' width, as a share of the mark's side, and which is the heavier index contour.
    width: float
    index: int | None
    # The trig point's side, as a share of the mark's, and its outline and dot, as shares of that.
    side: float
    outline: float
    dot: float


# From 64 pixels up; for 24 to 48, where six contours would blur together; and for 16.
FULL = Detail(LEVELS, [0.95, 0.83, 0.71, 0.59, 0.47, 0.35], 0.018, 2, 0.22, 0.13, 0.10)
SMALL = Detail([0.62, 0.36, 0.17], [0.95, 0.72, 0.5], 0.036, None, 0.27, 0.17, 0.13)
TINY = Detail([0.30], [0.8], 0.06, None, 0.46, 0.17, 0.12)


def mark_body(x: float, y: float, size: float, ident: str, detail: Detail = FULL) -> str:
    """The mark's squircle, contours and trig point, filling the square at `x`, `y`."""
    sq = squircle(x, y, size)
    width = size * detail.width
    parts = [
        f'<defs><linearGradient id="{ident}-sea" x1="0.2" y1="0" x2="0.8" y2="1">'
        f'<stop offset="0" stop-color="{SEA_TOP}"/><stop offset="1" stop-color="{SEA_BOTTOM}"/></linearGradient>'
        f'<clipPath id="{ident}-clip"><path d="{sq}"/></clipPath></defs>',
        f'<path d="{sq}" fill="url(#{ident}-sea)"/>',
        f'<g clip-path="url(#{ident}-clip)" fill="none" stroke="{SAND}" stroke-linejoin="round" stroke-linecap="round">',
    ]
    for i, level in enumerate(detail.levels):
        # Every few contours a map draws one heavier, the index contour.
        w = width * (1.6 if i == detail.index else 1.0)
        parts.append(f'<path d="{contour_paths(level, size, x, y)}" stroke-width="{w:.1f}" stroke-opacity="{detail.opacities[i]:.2f}"/>')
    parts.append("</g>")
    # The trig point as a map draws one: a triangle with a dot in it, in the highest contour.
    tri, (cx, cy), side = trig(LEVELS[0], size, x, y, side=detail.side)
    parts.append(f'<path d="{tri}" fill="{SEA_BOTTOM}" fill-opacity="0.55" stroke="{AMBER}" stroke-width="{side * detail.outline:.1f}" stroke-linejoin="round"/>')
    parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{side * detail.dot:.1f}" fill="{AMBER}"/>')
    return "".join(parts)


def svg(width: float, height: float, body: str, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}" height="{height:g}" '
        f'viewBox="0 0 {width:g} {height:g}" role="img" aria-label="{title}"><title>{title}</title>{body}</svg>\n'
    )


MARK_TITLE = "GroundTruth: a trig point at the summit of a hill drawn in contour lines"


def mark(size: float = 512, detail: Detail = FULL) -> str:
    return svg(size, size, mark_body(0, 0, size, "m", detail), MARK_TITLE)


def app_icon() -> str:
    """The app's icon on Apple's grid: a body of 824 points in a canvas of 1024, with a shadow."""
    body = mark_body(100, 100, 824, "a")
    shadow = (
        '<defs><filter id="shadow" x="-10%" y="-10%" width="120%" height="125%">'
        '<feGaussianBlur in="SourceAlpha" stdDeviation="9"/><feOffset dy="10"/>'
        '<feComponentTransfer><feFuncA type="linear" slope="0.35"/></feComponentTransfer>'
        "<feMerge><feMergeNode/><feMergeNode in=\"SourceGraphic\"/></feMerge></filter></defs>"
    )
    return svg(1024, 1024, f'{shadow}<g filter="url(#shadow)">{body}</g>', "The GroundTruth app")


# The wordmark


class Outlines:
    """Text set in a font as outlines, the same wherever it is shown: the wordmark in IBM Plex
    Sans SemiBold, and the text of the README's pictures."""

    def __init__(self, font: Path, tracking: float = -0.012):
        self.tracking = tracking
        self.font = TTFont(font)
        self.glyphs = self.font.getGlyphSet()
        self.order = self.font.getGlyphOrder()
        blob = hb.Blob.from_file_path(str(font))
        self.hb = hb.Font(hb.Face(blob))
        self.upem = self.font["head"].unitsPerEm
        self.cap = self.font["OS/2"].sCapHeight

    def runs(self, text: str) -> tuple[list[tuple[str, float, float]], float]:
        """The glyphs of `text`, shaped with the font's kerning, and the advance of the whole."""
        tracking = self.tracking
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hb, buf, {"kern": True, "liga": True})
        x = 0.0
        out = []
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            out.append((self.order[info.codepoint], x + pos.x_offset, pos.y_offset))
            x += pos.x_advance + tracking * self.upem
        return out, x - tracking * self.upem

    def paths(self, parts: list[tuple[str, str]], x: float, baseline: float, cap: float) -> tuple[str, float]:
        """`parts`, runs of text with their colours, set from `x` on `baseline` with capitals
        `cap` tall; gives the SVG and the width set."""
        scale = cap / self.cap
        text = "".join(t for t, _ in parts)
        glyphs, advance = self.runs(text)
        out = []
        at = 0
        for t, colour in parts:
            pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
            for name, gx, gy in glyphs[at : at + len(t)]:
                tp = TransformPen(pen, (scale, 0, 0, -scale, x + gx * scale, baseline - gy * scale))
                self.glyphs[name].draw(tp)
            out.append(f'<path fill="{colour}" d="{pen.getCommands()}"/>')
            at += len(t)
        return "".join(out), advance * scale


def colours(dark: bool) -> list[tuple[str, str]]:
    return [("Ground", INK_DARK if dark else INK_LIGHT), ("Truth", TEAL_DARK if dark else TEAL_LIGHT)]


def wordmark(w: Outlines, dark: bool, cap: float = 100) -> str:
    pad = cap * 0.08
    body, width = w.paths(colours(dark), pad, pad + cap, cap)
    # Room below the baseline for nothing: GroundTruth has no descenders.
    return svg(round(width + 2 * pad), round(cap + 2 * pad), body, "GroundTruth")


def horizontal(w: Outlines, dark: bool, height: float = 120) -> str:
    """The mark and the wordmark side by side, the capitals 0.4 of the mark's height."""
    cap = height * 0.40
    gap = height * 0.26
    words, width = w.paths(colours(dark), height + gap, height / 2 + cap / 2, cap)
    total = height + gap + width + height * 0.04
    return svg(round(total), height, mark_body(0, 0, height, "h") + words, "GroundTruth")


def stacked(w: Outlines, dark: bool, size: float = 240) -> str:
    """The mark above the wordmark, centred."""
    cap = size * 0.22
    _, width = w.paths(colours(dark), 0, 0, cap)
    total = max(width + cap * 0.4, size)
    top = cap * 0.2
    m = mark_body((total - size) / 2, top, size, "s")
    words, _ = w.paths(colours(dark), (total - width) / 2, top + size + cap * 0.55 + cap, cap)
    height = top + size + cap * 0.55 + cap + cap * 0.3
    return svg(round(total), round(height), m + words, "GroundTruth")


# The social card


def social_card(w: Outlines) -> str:
    """A card of 1200 by 630 for links to the site: the hill grown to fill it, faint, behind the
    logo and what GroundTruth is."""
    width, height = 1200, 630
    parts = [
        '<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{SEA_TOP}"/><stop offset="1" stop-color="{SEA_BOTTOM}"/></linearGradient></defs>',
        f'<rect width="{width}" height="{height}" fill="url(#bg)"/>',
        f'<g fill="none" stroke="{SAND}" stroke-linejoin="round">',
    ]
    levels = [0.92, 0.8, 0.68, 0.56, 0.45, 0.35, 0.26, 0.18, 0.11, 0.06]
    for i, level in enumerate(levels):
        d = contour_paths(level, 1000, 380, -110, lo=-0.4, hi=1.2)
        parts.append(f'<path d="{d}" stroke-width="{3.4 if i % 5 == 2 else 2}" stroke-opacity="{0.22 - 0.012 * i:.3f}"/>')
    parts.append("</g>")
    size = 150
    parts.append(mark_body(96, 150, size, "c"))
    words, _ = w.paths([("Ground", INK_DARK), ("Truth", TEAL_DARK)], 96 + size + 40, 150 + size / 2 + 33, 66)
    parts.append(words)
    lines = [
        ("A fast, single-binary GIS for people and for agents.", 40, INK_DARK, 1.0),
        ("Open, check, transform and map geodata, with every step recorded.", 28, INK_DARK, 0.72),
    ]
    y = 400
    for text, cap_px, colour, opacity in lines:
        body, _ = w.paths([(text, colour)], 100, y, cap_px * 0.7)
        parts.append(f'<g opacity="{opacity}">{body}</g>')
        y += cap_px * 1.55
    chips = ["gtx, the command line", "GroundTruth, the app", "a replayable op log", "10 formats, both ways"]
    x = 100
    for chip in chips:
        body, cw = w.paths([(chip, SAND)], x + 18, 560, 15)
        parts.append(f'<rect x="{x}" y="535" width="{cw + 36:.0f}" height="36" rx="18" fill="{SAND}" fill-opacity="0.10" stroke="{SAND}" stroke-opacity="0.28"/>')
        parts.append(body)
        x += cw + 36 + 14
    return svg(width, height, "".join(parts), "GroundTruth: a fast, single-binary GIS for people and for agents")


# Rendering


def png(svg_path: Path, out: Path, width: int | None = None, height: int | None = None) -> None:
    """`svg_path` drawn as a PNG `width` wide, or `height` high, keeping its shape."""
    args = ["rsvg-convert"]
    if width is not None:
        args += ["-w", str(width)]
    if height is not None:
        args += ["-h", str(height)]
    subprocess.run([*args, "-o", str(out), str(svg_path)], check=True)


def ico(pngs: list[Path], out: Path) -> None:
    """An .ico holding the PNGs as they are, as every browser since Vista reads."""
    images = [p.read_bytes() for p in pngs]
    head = struct.pack("<HHH", 0, 1, len(images))
    entries = b""
    offset = 6 + 16 * len(images)
    for p, data in zip(pngs, images):
        w, h = struct.unpack(">II", data[16:24])
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    out.write_bytes(head + entries + b"".join(images))


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--font", type=Path, default=FONT, help="IBM Plex Sans SemiBold")
    p.add_argument("--open", action="store_true", help="open the sheet of everything drawn")
    args = p.parse_args()
    if not args.font.exists():
        print(f"brand.py: no font at {args.font}; get IBM Plex Sans from https://github.com/IBM/plex", file=sys.stderr)
        return 1
    if shutil.which("rsvg-convert") is None:
        print("brand.py: needs rsvg-convert (brew install librsvg)", file=sys.stderr)
        return 1
    w = Outlines(args.font)
    png_dir = LOGO / "png"
    png_dir.mkdir(parents=True, exist_ok=True)

    m = write(LOGO / "groundtruth-mark.svg", mark())
    small = write(LOGO / "groundtruth-mark-small.svg", mark(detail=SMALL))
    tiny = write(LOGO / "groundtruth-mark-tiny.svg", mark(detail=TINY))
    for dark in (False, True):
        suffix = "-dark" if dark else ""
        write(LOGO / f"groundtruth-wordmark{suffix}.svg", wordmark(w, dark))
        write(LOGO / f"groundtruth-logo{suffix}.svg", horizontal(w, dark))
        write(LOGO / f"groundtruth-logo-stacked{suffix}.svg", stacked(w, dark))
    card = write(LOGO / "social-card.svg", social_card(w))

    for size in (64, 128, 256, 512, 1024):
        png(m, png_dir / f"groundtruth-mark-{size}.png", size)
    for size in (24, 32, 48):
        png(small, png_dir / f"groundtruth-mark-small-{size}.png", size)
    png(tiny, png_dir / "groundtruth-mark-tiny-16.png", 16)
    for dark in (False, True):
        suffix = "-dark" if dark else ""
        for height in (64, 128, 256):
            png(LOGO / f"groundtruth-logo{suffix}.svg", png_dir / f"groundtruth-logo{suffix}-{height}.png", height=height)
    png(card, LOGO / "social-card.png", 1200, 630)
    shutil.copy(small, LOGO / "favicon.svg")
    shutil.copy(png_dir / "groundtruth-mark-tiny-16.png", LOGO / "favicon-16x16.png")
    shutil.copy(png_dir / "groundtruth-mark-small-32.png", LOGO / "favicon-32x32.png")
    png(m, LOGO / "favicon-512.png", 512)
    png(m, LOGO / "apple-touch-icon.png", 180)
    ico([png_dir / "groundtruth-mark-tiny-16.png", png_dir / "groundtruth-mark-small-32.png", png_dir / "groundtruth-mark-small-48.png"], LOGO / "favicon.ico")

    # The app's icon, and its .icns: with less of the hill at 16 and 32 pixels, where all of it
    # would blur together.
    icon = write(APP / "GroundTruth-icon.svg", app_icon())
    icon_small = write(APP / "GroundTruth-icon-small.svg", svg(1024, 1024, mark_body(100, 100, 824, "a", SMALL), "The GroundTruth app"))
    icon_tiny = write(APP / "GroundTruth-icon-tiny.svg", svg(1024, 1024, mark_body(100, 100, 824, "a", TINY), "The GroundTruth app"))
    png(icon, APP / "GroundTruth-icon-1024.png", 1024)
    if shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "GroundTruth.iconset"
            iconset.mkdir()
            for points in (16, 32, 128, 256, 512):
                for scale in (1, 2):
                    px = points * scale
                    name = f"icon_{points}x{points}{'@2x' if scale == 2 else ''}.png"
                    png(icon_tiny if px <= 16 else icon_small if px <= 64 else icon, iconset / name, px)
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(APP / "GroundTruth.icns")], check=True)
    else:
        print("brand.py: no iconutil, so assets/app/GroundTruth.icns was left as it was", file=sys.stderr)

    # The site's copies.
    DOCS.mkdir(parents=True, exist_ok=True)
    for name in ["groundtruth-logo.svg", "groundtruth-logo-dark.svg", "groundtruth-logo-stacked.svg", "groundtruth-logo-stacked-dark.svg", "groundtruth-mark.svg", "favicon.svg", "favicon.ico", "favicon-512.png", "apple-touch-icon.png", "social-card.png"]:
        shutil.copy(LOGO / name, DOCS / name)

    if args.open:
        sheet = write(Path(tempfile.gettempdir()) / "groundtruth-brand.html", contact_sheet())
        subprocess.run(["open", str(sheet)], check=False)
    return 0


def contact_sheet() -> str:
    """A page of everything drawn, on light and on dark, to look over."""
    rows = []
    for bg, suffix in (("#ffffff", ""), ("#0d1117", "-dark")):
        rows.append(
            f'<section style="background:{bg};padding:32px;display:flex;gap:40px;align-items:center;flex-wrap:wrap">'
            f'<img src="{LOGO}/groundtruth-mark.svg" width="160">'
            f'<img src="{LOGO}/groundtruth-logo{suffix}.svg" height="96">'
            f'<img src="{LOGO}/groundtruth-logo-stacked{suffix}.svg" height="200">'
            f'<img src="{LOGO}/groundtruth-wordmark{suffix}.svg" height="48">'
            f'<img src="{LOGO}/favicon-32x32.png" width="32"><img src="{LOGO}/favicon-16x16.png" width="16">'
            "</section>"
        )
    rows.append(f'<section style="padding:32px;background:#e5e7eb"><img src="{APP}/GroundTruth-icon.svg" width="256"><img src="{LOGO}/social-card.png" width="600"></section>')
    return f"<!doctype html><title>GroundTruth brand</title><body style=\"margin:0;font-family:system-ui\">{''.join(rows)}</body>\n"


if __name__ == "__main__":
    sys.exit(main())
