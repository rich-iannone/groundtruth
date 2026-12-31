"""Check gtx.geom's second tier against GEOS: relations, overlay, union, buffers, validity and
make-valid, and the analysis toolbox's geometry, boundaries, hulls, Delaunay triangles, Voronoi
polygons and distances, on Natural Earth and on shapes made to be awkward.

The cases go through build/geomcheck, which runs gtx.geom on hex WKB a line at a time, and
through shapely, which is GEOS. Each family is compared its own way:

- relate: the DE-9IM matrix must be the same, character for character.
- predicates: each of the ten named relations must be the same, from the matrix and from the
  second geometry prepared.
- overlay, union, make-valid: the results must cover the same ground. Their areas may differ by
  no more than 1e-9 of the inputs' areas (the area of their symmetric difference, by GEOS), and
  their lines and points must lie within 1e-9 of the inputs' extent of each other (the Hausdorff
  distance, both ways).
- buffer: the same, within 1e-6 of the buffer's area and of its distance, since a buffer is an
  approximation that GEOS and gtx make by the same method but round differently.
- valid: the verdict must be the same.
- boundary, convex hull, concave hull: the results must cover the same ground, as overlay's do.
- delaunay: the triangles, and the edges, must be the same, position for position.
- voronoi: each point's polygon must cover the same ground as GEOS's, within 1e-9 of the box's
  area, the box being one both are cut to.
- distance: the shortest line's length must be GEOS's distance, and its ends must be on the two
  geometries, within 1e-12 of their extent.

Every polygon gtx makes must be valid by GEOS's test, whatever the case. The bars are 99.9% of
cases in each family agreeing, or differing where exact arithmetic shows gtx's answer is right,
and every result valid. The referee is the in-circle test worked in fractions: a triangulation is
Delaunay when no edge has the far corner of the triangle across it inside the other's circle, and
where four positions are on one circle either diagonal is. A difference is put down to it only
when gtx's triangulation is Delaunay and GEOS's is not, or both are and they differ in ties.

Where gtx and GEOS differ, the difference is shown and put down to a cause in CAUSES, which says
what was found when it was looked into, or counted as unexplained; a cause marked `referee` is one
the exact test settles. The results go to
DATA/results.json and DATA/index.html. The status is 1 when a bar is not met.

Usage: uv run --with shapely==2.2.0 python tools/oracle/geos.py [--data DIR] [--quick]

(shapely 2.2.0 has GEOS 3.14.1; needs build/geomcheck, `blood build gtx.geomcheck.main -o
build/geomcheck`, and build/gtx, `blood build gtx.main -o build/gtx`, to read the built-in Earth)
"""

import argparse
import datetime
import fractions
import html
import json
import math
import pathlib
import random
import shutil
import subprocess
import sys
import time

import shapely
import shapely.affinity
from shapely.geometry import LineString, MultiLineString, MultiPoint, MultiPolygon, Point, Polygon, box

ROOT = pathlib.Path(__file__).resolve().parents[2]
NE = ROOT / "tests" / "fixtures" / "ne"
EARTH = ROOT / "assets" / "earth"
GEOMCHECK = ROOT / "build" / "geomcheck"
GTX = ROOT / "build" / "gtx"

OVERLAY_TOL = 1e-9
BUFFER_TOL = 1e-6
DISTANCE_TOL = 1e-12
BAR = 0.999

PREDICATES = ["intersects", "disjoint", "contains", "within", "covers", "covered_by", "touches", "crosses", "overlaps", "equals"]

# What the differences found are, once looked into. Each names the family and the cases it
# explains, by a test of the case.
CAUSES = [
    {
        "family": "relate",
        "test": lambda x: {x["a"], x["b"]} == {"grid point at origin", "grid two lines"},
        "title": "GEOS misses a boundary point of lines that meet end to end (GEOS is wrong)",
        "text": "The lines (0 0, 1 0) and (1 0, 1 1) have, by the OGC's mod-2 rule, the boundary {(0 0), (1 1)}: (1 0) is the end of "
                "two lines and so lies in their interior, and GEOS's own boundary of them is MULTIPOINT ((0 0), (1 1)). Against the point (0 0), the boundary point (1 1) lies in the point's "
                "exterior, so the exterior-boundary cell is 0, as gtx has it (F0FFFF102, and FF10F0FF2 the other way round). "
                "GEOS 3.14 gives F there (F0FFFF1F2 and FF10FFFF2). It gives 0 against the point (1 1), and for one line from "
                "(0 0) to (1 1) by way of (1 0), so it is only the boundary point away from the point that it misses.",
    },
    {
        "family": "delaunay",
        "test": lambda x: x.get("geos_faults", 0) > 0 and x.get("gtx_faults", 1) == 0,
        "title": "GEOS leaves edges that are not Delaunay where positions are all but on one circle (GEOS is wrong)",
        "referee": True,
        "text": "GEOS 3.14's in-circle test, isInCircleRobust for all its name, works in floating point, and where round-off leaves it unsure "
                "it answers that the position is on the circle, so the edge is not flipped. Where positions are all but on one circle, as "
                "8 and 32 points round a circle or a grid turned by 0.3 rad are once rounded, that leaves edges whose far corner is inside "
                "the circle of the triangle across them, by exact arithmetic: the case gives how many of GEOS's there are, and gtx, "
                "whose in-circle test is exact, has none.",
    },
    {
        "family": "delaunay",
        "test": lambda x: x.get("ties", 0) > 0 and x.get("geos_faults", 1) == 0 and x.get("gtx_faults", 1) == 0,
        "title": "Four or more positions on one circle (both are right)",
        "referee": True,
        "text": "The corners of each square of a grid are on one circle, so a Delaunay triangulation may take either diagonal of it: "
                "the two triangulations are both Delaunay, by exact arithmetic, and differ only in which diagonals they take.",
    },
    {
        "family": "voronoi",
        "test": lambda x: x.get("geos_overlap", False) and x.get("gtx_faults", 1) == 0,
        "title": "GEOS's Voronoi polygons overlap where its triangulation is not Delaunay (GEOS is wrong)",
        "referee": True,
        "text": "GEOS makes the Voronoi polygons from its Delaunay triangulation, and where that has edges that are not Delaunay, as "
                "above, the polygons built round them cover more than the box, overlap one another, and some miss their own point. "
                "gtx's cover the box once, each holding its point.",
    },
    {
        "family": "concave_hull",
        "test": lambda x: (x.get("ties", 0) > 0 or x.get("geos_faults", 0) > 0) and x.get("gtx_faults", 1) == 0,
        "title": "The triangulations the hulls are cut from differ, as above",
        "referee": True,
        "text": "A concave hull is made by taking triangles off the Delaunay triangulation of the positions, so where the two "
                "triangulations differ, because positions are four by four on circles or because GEOS's has edges that are not Delaunay, "
                "the hulls can differ too, most of all at a ratio of 0, which takes off all it can.",
    },
    {
        "family": "relate",
        "test": lambda x: {x["a"], x["b"]} == {"star", "star moved 1e-15"},
        "title": "Boundaries a unit in the last place apart (gtx is wrong)",
        "text": "A 17-pointed star against itself moved by (1e-15, 1e-15/3), which moves its vertices by about a unit in the last "
                "place. Worked in exact arithmetic, the two boundaries cross each other but never run along each other, so the "
                "boundary-boundary cell is 0, as GEOS has it (212101212). gtx gives 1 (212111212). It reads the matrix off the "
                "arrangement the two make, noded in floating point, and where two segments this close cross nearly parallel the "
                "crossing is placed on the nearest end, which can lay a piece of one boundary exactly on the other. Moved by "
                "1e-12 or more, the stars agree; this is far below the precision of any data, but gtx's relations are not exact "
                "at every scale.",
    },
]


# ---------------------------------------------------------------------------------------------
# The corpus.


def features(path):
    """The geometries of a GeoJSON file, with a label each."""
    data = json.loads(path.read_text())
    out = []
    for i, f in enumerate(data["features"]):
        if f.get("geometry") is None:
            continue
        g = shapely.from_geojson(json.dumps(f["geometry"]))
        if g.is_empty:
            continue
        props = f.get("properties") or {}
        name = props.get("NAME") or props.get("name") or props.get("ADMIN") or f"#{i}"
        out.append({"label": f"{path.stem} {name}", "geom": g, "props": props})
    return out


def earth_layer(work, name):
    """A layer of the built-in Earth, read through gtx into GeoJSON."""
    out = work / f"earth-{name}.geojson"
    r = subprocess.run([str(GTX), "convert", str(EARTH / f"{name}.fgb"), str(out)], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"geos: gtx could not read {name}.fgb: {r.stderr.strip()}")
    return [dict(f, label=f["label"].replace(f"earth-{name}", f"Earth {name}")) for f in features(out)]


def corpus(work):
    c = {
        "countries110": features(NE / "countries.geojson"),
        "lakes110": features(NE / "lakes.geojson"),
        "rivers110": features(NE / "rivers.geojson"),
        "places110": features(NE / "places.geojson"),
        "countries": earth_layer(work, "countries"),
        "lakes": earth_layer(work, "lakes"),
        "rivers": earth_layer(work, "rivers"),
        "places": earth_layer(work, "places"),
    }
    return c


def neighbors(xs, ys, limit=None, same=False):
    """The pairs of `xs` and `ys` whose boxes meet."""
    tree = shapely.STRtree([y["geom"] for y in ys])
    pairs = []
    for i, x in enumerate(xs):
        for j in sorted(tree.query(x["geom"])):
            if same and j <= i:
                continue
            pairs.append((x, ys[j]))
    if limit and len(pairs) > limit:
        pairs = random.Random(7).sample(pairs, limit)
    return pairs


def shifted(f, dx, dy, why):
    return {"label": f"{f['label']} {why}", "geom": shapely.transform(f["geom"], lambda c: c + [dx, dy])}


def synthetic_shapes():
    """Shapes on a small grid, which touch, share edges and corners, and lie along each other."""
    def poly(*rings):
        return Polygon(rings[0], rings[1:])
    shapes = {
        "square 0-2": box(0, 0, 2, 2),
        "square 1-3": box(1, 1, 3, 3),
        "square beside": box(2, 0, 4, 2),
        "square at corner": box(2, 2, 4, 4),
        "square inside": box(0.5, 0.5, 1.5, 1.5),
        "square on side inside": box(0, 0.5, 1, 1.5),
        "square 0-2 again": Polygon([(2, 2), (0, 2), (0, 0), (2, 0), (2, 2)]),
        "square with hole": poly([(0, 0), (4, 0), (4, 4), (0, 4), (0, 0)], [(1, 1), (1, 3), (3, 3), (3, 1), (1, 1)]),
        "square in the hole": box(1, 1, 3, 3),
        "triangle": Polygon([(0, 0), (2, 0), (0, 2)]),
        "diamond": Polygon([(1, 0), (2, 1), (1, 2), (0, 1)]),
        "half overlap": box(1, 0, 3, 2),
        "two squares": MultiPolygon([box(0, 0, 1, 1), box(3, 3, 4, 4)]),
        "squares at a corner": MultiPolygon([box(0, 0, 1, 1), box(1, 1, 2, 2)]),
        "diagonal": LineString([(0, 0), (2, 2)]),
        "across": LineString([(-1, 1), (5, 1)]),
        "up the side": LineString([(2, -1), (2, 5)]),
        "along an edge": LineString([(0, 0), (2, 0)]),
        "part of an edge": LineString([(0.5, 0), (1.5, 0)]),
        "edge and beyond": LineString([(1, 0), (3, 0)]),
        "bent": LineString([(0, 1), (1, 1), (1, 3), (3, 3)]),
        "closed line": LineString([(0, 0), (2, 0), (2, 2), (0, 2), (0, 0)]),
        "two lines": MultiLineString([[(0, 0), (1, 0)], [(1, 0), (1, 1)]]),
        "zigzag": LineString([(0, 0), (1, 2), (2, 0), (3, 2), (4, 0)]),
        "point inside": Point(1, 1),
        "point on edge": Point(2, 1),
        "point at corner": Point(2, 2),
        "point at origin": Point(0, 0),
        "point outside": Point(5, 5),
        "points": MultiPoint([(1, 1), (3, 3), (5, 5)]),
        "points on ends": MultiPoint([(0, 0), (2, 2)]),
    }
    return [{"label": f"grid {k}", "geom": g} for k, g in shapes.items()]


def star(n, r0, r1, cx=0.0, cy=0.0, turn=0.0):
    pts = []
    for i in range(2 * n):
        t = turn + i * math.pi / n
        r = r0 if i % 2 == 0 else r1
        pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return Polygon(pts)


def awkward_pairs():
    """Pairs made to stress the noding: stars turned a little, shapes a hair apart, and many
    lines through nearly one point."""
    rng = random.Random(11)
    pairs = []
    for k in range(60):
        n = rng.randint(5, 40)
        a = star(n, 10, rng.uniform(2, 9))
        b = star(n, 10, rng.uniform(2, 9), rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(0, 0.2))
        pairs.append(({"label": f"star {k}", "geom": a}, {"label": f"star {k} turned", "geom": b}))
    for k, eps in enumerate([1e-3, 1e-6, 1e-9, 1e-12, 1e-15]):
        a = star(17, 10, 4)
        pairs.append(({"label": "star", "geom": a}, {"label": f"star moved {eps:g}", "geom": shapely.transform(a, lambda c: c + [eps, eps / 3])}))
        sq = box(0, 0, 1, 1)
        pairs.append(({"label": "unit square", "geom": sq}, {"label": f"unit square moved {eps:g}", "geom": box(eps, 0, 1 + eps, 1)}))
        pairs.append(({"label": "unit square", "geom": sq}, {"label": f"unit square turned {eps:g}", "geom": shapely.affinity.rotate(sq, eps, origin=(0, 0), use_radians=True)}))
    fan = MultiLineString([[(-1000 * math.cos(0.1 * i + 0.013) + 0.1, -1000 * math.sin(0.1 * i + 0.013) + 0.3),
                            (1000 * math.cos(0.1 * i + 0.013) + 0.2, 1000 * math.sin(0.1 * i + 0.013) + 0.1)] for i in range(40)])
    pairs.append(({"label": "fan of lines", "geom": fan}, {"label": "square at the fan's middle", "geom": box(-1, -1, 1, 1)}))
    for k in range(40):
        a = Polygon([(rng.uniform(0, 10), rng.uniform(0, 10)) for _ in range(rng.randint(3, 9))]).buffer(0)
        b = Polygon([(rng.uniform(0, 10), rng.uniform(0, 10)) for _ in range(rng.randint(3, 9))]).buffer(0)
        if not a.is_empty and not b.is_empty:
            pairs.append(({"label": f"random polygon {k}", "geom": a}, {"label": f"random polygon {k}b", "geom": b}))
    return pairs


def invalid_shapes(c):
    """Polygons that are not valid, in each of the ways they can fail to be, and Natural Earth's."""
    rng = random.Random(5)
    out = []
    for k in range(400):
        n = rng.randint(4, 14)
        ring = [(round(rng.uniform(0, 10), 3), round(rng.uniform(0, 10), 3)) for _ in range(n)]
        out.append({"label": f"random ring {k}", "geom": Polygon(ring)})
    for k in range(80):
        ring = [(round(rng.uniform(0, 6)), round(rng.uniform(0, 6))) for _ in range(rng.randint(4, 10))]
        out.append({"label": f"random ring on a grid {k}", "geom": Polygon(ring)})
    shell = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]
    out += [
        {"label": "bow tie", "geom": Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)])},
        {"label": "spike", "geom": Polygon([(0, 0), (10, 0), (10, 10), (5, 10), (5, 15), (5, 10), (0, 10), (0, 0)])},
        {"label": "inward spike", "geom": Polygon([(0, 0), (10, 0), (10, 10), (5, 10), (5, 5), (5, 10), (0, 10), (0, 0)])},
        {"label": "wound twice", "geom": Polygon([(0, 0), (1, 0), (1, 1), (0, 1), (0, 0), (1, 0), (1, 1), (0, 1), (0, 0)])},
        {"label": "figure of eight", "geom": Polygon([(0, 0), (4, 0), (4, 2), (1, 2), (1, -1), (3, -1), (3, 3), (0, 3), (0, 0)])},
        {"label": "hole outside", "geom": Polygon(shell, [[(20, 0), (22, 0), (22, 2), (20, 2), (20, 0)]])},
        {"label": "hole across the shell", "geom": Polygon(shell, [[(8, 4), (12, 4), (12, 6), (8, 6), (8, 4)]])},
        {"label": "holes that overlap", "geom": Polygon(shell, [[(2, 2), (5, 2), (5, 5), (2, 5), (2, 2)], [(4, 4), (7, 4), (7, 7), (4, 7), (4, 4)]])},
        {"label": "hole the size of the shell", "geom": Polygon(shell, [shell])},
        {"label": "hole that crosses itself", "geom": Polygon(shell, [[(2, 2), (6, 6), (6, 2), (2, 6), (2, 2)]])},
        {"label": "hole touching the shell along an edge", "geom": Polygon(shell, [[(0, 2), (3, 2), (3, 4), (0, 4), (0, 2)]])},
        {"label": "self-touching shell", "geom": Polygon([(0, 0), (4, 0), (4, 4), (2, 4), (3, 2), (1, 2), (2, 4), (0, 4), (0, 0)])},
        {"label": "overlapping polygons", "geom": MultiPolygon([box(0, 0, 2, 2), box(1, 0, 3, 2), box(10, 0, 11, 1)])},
        {"label": "nested shells", "geom": MultiPolygon([box(0, 0, 4, 4), box(1, 1, 2, 2)])},
        {"label": "polygons sharing an edge", "geom": MultiPolygon([box(0, 0, 1, 1), box(1, 0, 2, 1)])},
        {"label": "flat ring", "geom": Polygon([(0, 0), (1, 1), (2, 2), (0, 0)])},
    ]
    for k in range(60):
        polys = [box(x, y, x + rng.uniform(0.5, 3), y + rng.uniform(0.5, 3)) for x, y in [(rng.uniform(0, 8), rng.uniform(0, 8)) for _ in range(rng.randint(2, 6))]]
        out.append({"label": f"random overlapping boxes {k}", "geom": MultiPolygon(polys)})
    for k in range(60):
        holes = []
        for _ in range(rng.randint(1, 4)):
            x, y = rng.uniform(-2, 10), rng.uniform(-2, 10)
            w = rng.uniform(0.5, 4)
            holes.append([(x, y), (x + w, y), (x + w, y + w), (x, y + w), (x, y)])
        out.append({"label": f"random holes {k}", "geom": Polygon(shell, holes)})
    for f in c["countries110"] + c["countries"]:
        if not f["geom"].is_valid:
            out.append(f)
    return out


def grid_ring(rng, lo, hi, size):
    """A ring of 3 to 5 corners in a square of `size` on the integer grid, in the order of their
    angles round their center, so that it does not cross itself."""
    x0, y0 = rng.randint(lo, hi - size), rng.randint(lo, hi - size)
    n = rng.randint(3, min(5, (size + 1) ** 2))
    pts = set()
    while len(pts) < n:
        pts.add((x0 + rng.randint(0, size), y0 + rng.randint(0, size)))
    cx = sum(p[0] for p in pts) / n + 1e-3
    cy = sum(p[1] for p in pts) / n + 2e-3
    pts = sorted(pts, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    return pts + [pts[0]]


def touching_shapes():
    """Polygons with holes, and multipolygons, whose rings are on a small grid, so that they touch
    at vertices, cross there and run along each other far more often than real data does: about
    half are valid, and the rest fail in every way rings that meet can."""
    rng = random.Random(12)
    out = []
    plain = [(0, 0), (6, 0), (6, 6), (0, 6), (0, 0)]
    octagon = [(0, 0), (3, -1), (6, 0), (7, 3), (6, 6), (3, 7), (0, 6), (-1, 3), (0, 0)]
    for k in range(2000):
        shell = plain if k % 2 == 0 else octagon
        holes = [grid_ring(rng, 0, 6, rng.randint(1, 3)) for _ in range(rng.randint(1, 4))]
        out.append({"label": f"holes on a grid {k}", "geom": Polygon(shell, holes)})
    for k in range(2000):
        parts = []
        for _ in range(rng.randint(2, 4)):
            shell = grid_ring(rng, 0, 8, rng.randint(1, 5))
            holes = [grid_ring(rng, 0, 8, rng.randint(1, 2)) for _ in range(rng.randint(0, 2))] if rng.random() < 0.3 else []
            parts.append(Polygon(shell, holes))
        out.append({"label": f"parts on a grid {k}", "geom": MultiPolygon(parts)})
    return out


# ---------------------------------------------------------------------------------------------
# Running gtx.


def hexwkb(g):
    return shapely.to_wkb(g, hex=True, output_dimension=2)


def gtx_answers(lines):
    r = subprocess.run([str(GEOMCHECK)], input="\n".join(lines) + "\n", capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"geos: geomcheck failed: {r.stderr.strip()[:500]}")
    out = r.stdout.split("\n")[:-1]
    if len(out) != len(lines):
        sys.exit(f"geos: geomcheck answered {len(out)} of {len(lines)} cases")
    return out


def from_hex(text):
    if text == "error":
        return None
    return shapely.from_wkb(bytes.fromhex(text))


# ---------------------------------------------------------------------------------------------
# Comparing.


def split(g):
    """The polygons, lines and points of `g`, each as one geometry."""
    polys, lines, points = [], [], []
    for p in shapely.get_parts(g) if g is not None and not g.is_empty else []:
        if isinstance(p, (Polygon, MultiPolygon)):
            polys.append(p)
        elif isinstance(p, (LineString, MultiLineString)):
            lines.append(p)
        elif isinstance(p, (Point, MultiPoint)):
            points.append(p)
        else:
            a, b, c = split(p)
            polys += [a] if not a.is_empty else []
            lines += [b] if not b.is_empty else []
            points += [c] if not c.is_empty else []
    return (shapely.union_all(polys) if polys else Polygon(), shapely.union_all(lines) if lines else LineString(),
            shapely.union_all(points) if points else MultiPoint())


def gtx_polygons_valid(g):
    """Whether every polygon in `g` is valid, by GEOS."""
    if g is None:
        return True
    for p in shapely.get_parts(g):
        if isinstance(p, (Polygon, MultiPolygon)) and not p.is_valid:
            return False
        if p.geom_type == "GeometryCollection" and not gtx_polygons_valid(p):
            return False
    return True


def hausdorff(a, b):
    if a.is_empty and b.is_empty:
        return 0.0
    if a.is_empty or b.is_empty:
        return math.inf
    return shapely.hausdorff_distance(a, b)


def same_ground(got, want, area_scale, length_scale, tol):
    """How far apart two results are: the area of where their polygons differ, over
    `area_scale`, and the Hausdorff distances of their lines and of their points, over
    `length_scale`. Returns (agrees, measures)."""
    if got is None:
        return False, {"error": True}
    gp, gl, gpt = split(got)
    wp, wl, wpt = split(want)
    if not gp.is_valid:
        gp = shapely.make_valid(gp)
    da = shapely.area(shapely.symmetric_difference(gp, wp)) / area_scale if not (gp.is_empty and wp.is_empty) else 0.0
    # A line or point the one has where the other has a sliver of area, or nothing, counts by its
    # distance from what the other has.
    dl = hausdorff(gl, wl) / length_scale
    dp = hausdorff(gpt, wpt) / length_scale
    if math.isinf(dl) and (gl.is_empty or wl.is_empty):
        other = gl if not gl.is_empty else wl
        dl = (shapely.length(other) / length_scale) if shapely.length(other) / length_scale < tol else math.inf
    if math.isinf(dp):
        dp = math.inf
    agrees = bool(da <= tol and dl <= tol and dp <= tol)
    return agrees, {"area": float(da), "lines": float(dl), "points": float(dp)}


def scales(*gs):
    area = sum(shapely.area(g) for g in gs) or 1.0
    xs = shapely.total_bounds(shapely.GeometryCollection(list(gs)))
    diag = math.hypot(xs[2] - xs[0], xs[3] - xs[1]) or 1.0
    return area, diag


# ---------------------------------------------------------------------------------------------
# The families.


def family_relate(pairs):
    lines = [f"relate\t{hexwkb(a['geom'])}\t{hexwkb(b['geom'])}" for a, b in pairs]
    got = gtx_answers(lines)
    cases = []
    for (a, b), g in zip(pairs, got):
        want = shapely.relate(a["geom"], b["geom"])
        cases.append({"a": a["label"], "b": b["label"], "gtx": g, "geos": want, "agree": g == want})
    return cases


def family_predicates(pairs):
    lines = [f"predicates\t{hexwkb(a['geom'])}\t{hexwkb(b['geom'])}" for a, b in pairs]
    got = gtx_answers(lines)
    cases = []
    for (a, b), g in zip(pairs, got):
        want = "".join("1" if getattr(shapely, p)(a["geom"], b["geom"]) else "0" for p in PREDICATES)
        plain, prepared = g.split(" ") if " " in g else (g, g)
        cases.append({"a": a["label"], "b": b["label"], "gtx": plain, "prepared": prepared, "geos": want,
                      "agree": plain == want and prepared == want})
    return cases


OVERLAYS = {
    "intersection": shapely.intersection,
    "union": shapely.union,
    "difference": shapely.difference,
    "symdifference": shapely.symmetric_difference,
}


def family_overlay(pairs, ops=tuple(OVERLAYS)):
    lines, meta = [], []
    for a, b in pairs:
        for op in ops:
            lines.append(f"{op}\t{hexwkb(a['geom'])}\t{hexwkb(b['geom'])}")
            meta.append((a, b, op))
    got = gtx_answers(lines)
    cases = []
    for (a, b, op), g in zip(meta, got):
        mine = from_hex(g)
        want = OVERLAYS[op](a["geom"], b["geom"])
        area, diag = scales(a["geom"], b["geom"])
        agree, m = same_ground(mine, want, area, diag, OVERLAY_TOL)
        cases.append({"a": a["label"], "b": b["label"], "op": op, "agree": agree, "measures": m,
                      "valid": gtx_polygons_valid(mine), "gtx_kind": mine.geom_type if mine is not None else "error",
                      "geos_kind": want.geom_type})
    return cases


def family_unary(groups):
    lines = [f"unary\t{hexwkb(shapely.GeometryCollection([f['geom'] for f in fs]))}" for _, fs in groups]
    got = gtx_answers(lines)
    cases = []
    for (label, fs), g in zip(groups, got):
        mine = from_hex(g)
        gs = [f["geom"] if f["geom"].is_valid else shapely.make_valid(f["geom"]) for f in fs]
        want = shapely.union_all(gs)
        area, diag = scales(*gs)
        agree, m = same_ground(mine, want, area, diag, OVERLAY_TOL)
        cases.append({"a": label, "b": f"{len(fs)} parts", "op": "union of all", "agree": agree, "measures": m,
                      "valid": gtx_polygons_valid(mine), "gtx_kind": mine.geom_type if mine is not None else "error",
                      "geos_kind": want.geom_type})
    return cases


# The joins as shapely names them, where its spelling differs.
SHAPELY_JOINS = {"miter": "mitre"}


def family_buffer(specs):
    """`specs` are (feature, distance, quadrant segments, cap, join, miter limit)."""
    lines = [f"buffer\t{hexwkb(f['geom'])}\t{d!r}\t{q}\t{cap}\t{join}\t{miter!r}" for f, d, q, cap, join, miter in specs]
    got = gtx_answers(lines)
    cases = []
    for (f, d, q, cap, join, miter), g in zip(specs, got):
        mine = from_hex(g)
        want = shapely.buffer(f["geom"], d, quad_segs=q, cap_style=cap, join_style=SHAPELY_JOINS.get(join, join), mitre_limit=miter)
        area = max(shapely.area(want), shapely.area(mine) if mine is not None else 0.0, 1e-300)
        agree, m = same_ground(mine, want, area, abs(d), BUFFER_TOL)
        cases.append({"a": f["label"], "b": f"{d:g}, {q} a quadrant, {cap} caps, {join} joins" + (f" (miter limit {miter:g})" if join == "miter" else ""),
                      "op": "buffer", "agree": agree, "measures": m, "valid": gtx_polygons_valid(mine),
                      "gtx_kind": mine.geom_type if mine is not None else "error", "geos_kind": want.geom_type,
                      "distance": d, "kind": f["geom"].geom_type})
    return cases


def family_make_valid(shapes):
    lines = [f"make_valid\t{hexwkb(f['geom'])}" for f in shapes]
    got = gtx_answers(lines)
    cases = []
    for f, g in zip(shapes, got):
        mine = from_hex(g)
        want = shapely.make_valid(f["geom"], method="structure", keep_collapsed=False)
        area, diag = scales(f["geom"])
        area = max(area, shapely.area(want), 1e-300)
        agree, m = same_ground(mine, want, area, diag, OVERLAY_TOL)
        cases.append({"a": f["label"], "b": "", "op": "make valid", "agree": agree, "measures": m,
                      "valid": gtx_polygons_valid(mine), "gtx_kind": mine.geom_type if mine is not None else "error",
                      "geos_kind": want.geom_type})
    return cases


def family_valid(shapes):
    lines = [f"valid\t{hexwkb(f['geom'])}" for f in shapes]
    got = gtx_answers(lines)
    cases = []
    for f, g in zip(shapes, got):
        want = "1" if f["geom"].is_valid else "0"
        reason = "" if want == "1" else shapely.is_valid_reason(f["geom"])
        cases.append({"a": f["label"], "b": "", "gtx": g, "geos": want, "agree": g == want, "reason": reason})
    return cases


def family_shape(op, shapes, want_of):
    """`op` of each of `shapes`, a geometry each, against `want_of` it by GEOS. A shape is a
    feature, or (feature, the numbers to pass after it)."""
    specs = [x if isinstance(x, tuple) else (x, ()) for x in shapes]
    lines = ["\t".join([op, hexwkb(f["geom"])] + [str(v) for v in extra]) for f, extra in specs]
    got = gtx_answers(lines)
    cases = []
    for (f, extra), g in zip(specs, got):
        mine = from_hex(g)
        want = want_of(f["geom"], *extra)
        area, diag = scales(f["geom"])
        area = max(area, shapely.area(want), 1e-300)
        agree, m = same_ground(mine, want, area, diag, OVERLAY_TOL)
        case = {"a": f["label"], "b": ", ".join(str(v) for v in extra), "op": op.replace("_", " "), "agree": agree, "measures": m,
                "valid": gtx_polygons_valid(mine), "gtx_kind": mine.geom_type if mine is not None else "error",
                "geos_kind": want.geom_type}
        if not agree and op == "concave_hull":
            case.update(how_triangulated(f["geom"]))
        cases.append(case)
    return cases


def concave(g, ratio, holes):
    return shapely.concave_hull(g, ratio=ratio, allow_holes=bool(holes))


def in_circle(a, b, c, d):
    """How far `d` is inside the circle through `a`, `b` and `c`, in exact arithmetic: above 0
    inside, 0 on it."""
    a, b, c, d = [(fractions.Fraction(p[0]), fractions.Fraction(p[1])) for p in (a, b, c, d)]
    m = [(p[0] - d[0], p[1] - d[1]) for p in (a, b, c)]
    m = [(x, y, x * x + y * y) for x, y in m]
    det = (m[0][0] * (m[1][1] * m[2][2] - m[2][1] * m[1][2]) - m[0][1] * (m[1][0] * m[2][2] - m[2][0] * m[1][2])
           + m[0][2] * (m[1][0] * m[2][1] - m[2][0] * m[1][1]))
    turn = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return det if turn > 0 else -det


def triangulation_faults(g):
    """Of a triangulation, the inner edges whose far corner is on the circle of the triangle across
    them, where either diagonal would do, and those where it is inside, which no Delaunay
    triangulation has: (ties, faults), by exact arithmetic."""
    by_edge = {}
    for p in shapely.get_parts(g):
        t = tuple(map(tuple, shapely.get_coordinates(p)[:3]))
        for i in range(3):
            by_edge.setdefault(frozenset((t[i], t[(i + 1) % 3])), []).append(t)
    ties = faults = 0
    for e, ts in by_edge.items():
        if len(ts) == 2:
            far = [q for q in ts[1] if q not in e][0]
            s = in_circle(*ts[0], far)
            ties += s == 0
            faults += s > 0
    return ties, faults


def how_triangulated(g):
    """For a case that differs: the ties in gtx's Delaunay triangulation of `g`'s positions, and
    the faults in each of the two."""
    mine = from_hex(gtx_answers([f"delaunay\t{hexwkb(g)}\t0"])[0])
    ties, mine_faults = triangulation_faults(mine)
    _, geos_faults = triangulation_faults(shapely.delaunay_triangles(g))
    return {"ties": ties, "gtx_faults": mine_faults, "geos_faults": geos_faults}


def corners_of(g):
    """A triangle, or an edge, as the set of its positions."""
    return frozenset(map(tuple, shapely.get_coordinates(g)))


def family_delaunay(sets):
    """The triangles and the edges of each of `sets`, a feature of points each."""
    lines, meta = [], []
    for f in sets:
        for edges in (0, 1):
            lines.append(f"delaunay\t{hexwkb(f['geom'])}\t{edges}")
            meta.append((f, edges))
    got = gtx_answers(lines)
    cases = []
    for (f, edges), g in zip(meta, got):
        mine = from_hex(g)
        want = shapely.delaunay_triangles(f["geom"], only_edges=bool(edges))
        mine_set = {corners_of(p) for p in shapely.get_parts(mine)} if mine is not None else set()
        want_set = {corners_of(p) for p in shapely.get_parts(want)}
        noun = "edges" if edges else "triangles"
        case = {"a": f["label"], "b": noun, "op": "delaunay", "agree": mine is not None and mine_set == want_set,
                "gtx": f"{len(mine_set)} {noun}, {len(mine_set - want_set)} not GEOS's", "geos": f"{len(want_set)}"}
        if not case["agree"]:
            case.update(how_triangulated(f["geom"]))
            case["geos"] += f"; by exact arithmetic, {case['ties']} edges of gtx's could be either diagonal, and {case['gtx_faults']} of gtx's and {case['geos_faults']} of GEOS's are not Delaunay"
        cases.append(case)
    return cases


def family_voronoi(sets):
    """The Voronoi polygons of each of `sets`, (feature of distinct points, box), against GEOS's
    in the order of the points."""
    lines = [f"voronoi\t{hexwkb(f['geom'])}\t" + "\t".join(repr(float(v)) for v in b) for f, b in sets]
    got = gtx_answers(lines)
    cases = []
    for (f, b), g in zip(sets, got):
        mine = from_hex(g)
        want = shapely.voronoi_polygons(f["geom"], extend_to=box(*b), ordered=True)
        area = (b[2] - b[0]) * (b[3] - b[1])
        mine_cells = list(shapely.get_parts(mine)) if mine is not None else []
        want_cells = list(shapely.get_parts(want))
        if len(mine_cells) != len(want_cells):
            cases.append({"a": f["label"], "b": "", "op": "voronoi", "agree": False, "measures": {"area": math.inf},
                          "valid": gtx_polygons_valid(mine), "gtx_kind": f"{len(mine_cells)} polygons", "geos_kind": f"{len(want_cells)}"})
            continue
        worst = max((shapely.area(shapely.symmetric_difference(x, y)) / area for x, y in zip(mine_cells, want_cells)), default=0.0)
        case = {"a": f["label"], "b": f"{len(want_cells)} polygons", "op": "voronoi", "agree": bool(worst <= OVERLAY_TOL),
                "measures": {"area": float(worst)}, "valid": gtx_polygons_valid(mine), "gtx_kind": "polygons", "geos_kind": "polygons"}
        if not case["agree"]:
            # Polygons that are a tiling of the box cover it once, and each holds its own point.
            pts = shapely.get_parts(f["geom"])
            case["geos_overlap"] = bool(sum(shapely.area(w) for w in want_cells) > area * (1 + OVERLAY_TOL)
                                        or not all(shapely.covers(w, p) for w, p in zip(want_cells, pts)))
            case.update(how_triangulated(f["geom"]))
            case["geos_kind"] = "polygons that overlap" if case["geos_overlap"] else "polygons"
        cases.append(case)
    return cases


def family_distance(pairs):
    lines = [f"distance\t{hexwkb(a['geom'])}\t{hexwkb(b['geom'])}" for a, b in pairs]
    got = gtx_answers(lines)
    cases = []
    for (a, b), g in zip(pairs, got):
        mine = from_hex(g)
        want = shapely.distance(a["geom"], b["geom"])
        _, diag = scales(a["geom"], b["geom"])
        if mine is None:
            cases.append({"a": a["label"], "b": b["label"], "agree": False, "gtx": "error", "geos": f"{want:.17g}"})
            continue
        ends = shapely.get_coordinates(mine)
        off = max(shapely.distance(Point(ends[0]), a["geom"]), shapely.distance(Point(ends[-1]), b["geom"])) / diag
        gap = abs(shapely.length(mine) - want) / diag
        cases.append({"a": a["label"], "b": b["label"], "agree": bool(gap <= DISTANCE_TOL and off <= DISTANCE_TOL),
                      "gtx": f"{shapely.length(mine):.17g} (ends {off:.1e} off)", "geos": f"{want:.17g}"})
    return cases


def points_feature(label, pts):
    return {"label": label, "geom": MultiPoint([tuple(p) for p in pts])}


def point_sets(c):
    """Sets of points to triangulate: Natural Earth's places, the corners of countries, random
    clouds, clusters, and points on grids and circles, where many are on one circle."""
    rng = random.Random(21)
    sets = [points_feature("Natural Earth 1:110m places", [f["geom"].coords[0] for f in c["places110"]]),
            points_feature("Earth places", [f["geom"].coords[0] for f in c["places"]])]
    for f in c["countries110"][::4]:
        sets.append(points_feature(f"corners of {f['label']}", shapely.get_coordinates(f["geom"])))
    for n in (3, 4, 10, 100, 1000, 5000):
        sets.append(points_feature(f"{n} random points", [(rng.uniform(0, 100), rng.uniform(0, 100)) for _ in range(n)]))
    for k in range(10):
        pts = []
        for _ in range(rng.randint(2, 6)):
            cx, cy, r = rng.uniform(0, 100), rng.uniform(0, 100), rng.uniform(0.01, 5)
            pts += [(rng.gauss(cx, r), rng.gauss(cy, r)) for _ in range(rng.randint(5, 60))]
        sets.append(points_feature(f"clusters {k}", pts))
    for n in (3, 5, 10):
        sets.append(points_feature(f"{n}×{n} grid", [(i, j) for i in range(n) for j in range(n)]))
    sets.append(points_feature("10×10 grid turned 0.3 rad", [(i * math.cos(0.3) - j * math.sin(0.3), i * math.sin(0.3) + j * math.cos(0.3)) for i in range(10) for j in range(10)]))
    for n in (8, 32):
        sets.append(points_feature(f"{n} points on a circle", [(math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n)]))
    sets.append(points_feature("points on a line", [(i, 2 * i) for i in range(8)]))
    sets.append(points_feature("points a hair apart", [(0, 0), (1e-9, 0), (1, 0), (0, 1), (1, 1 + 1e-12), (0.5, 0.5)]))
    return sets


def distinct(f):
    """`f`'s points, each once, in the order they come."""
    seen, pts = set(), []
    for p in map(tuple, shapely.get_coordinates(f["geom"])):
        if p not in seen:
            seen.add(p)
            pts.append(p)
    return points_feature(f["label"], pts)


def voronoi_box(f, grow):
    """The box GEOS cuts Voronoi polygons to by default, the points' box grown on each side by its
    larger side, grown again by `grow` times that."""
    x0, y0, x1, y1 = shapely.bounds(f["geom"])
    d = max(x1 - x0, y1 - y0) * (1 + grow)
    return (x0 - d, y0 - d, x1 + d, y1 + d)


def u_shape():
    """Points along a U, the shape a concave hull is made to follow."""
    pts = [(x / 4, 0) for x in range(41)] + [(10, y / 4) for y in range(1, 41)] + [(0, y / 4) for y in range(1, 41)]
    pts += [(x / 4, 10) for x in range(1, 13)] + [(10 - x / 4, 10) for x in range(1, 13)]
    pts += [(3, y / 4) for y in range(12, 40)] + [(7, y / 4) for y in range(12, 40)] + [(x / 4, 3) for x in range(13, 28)]
    return points_feature("points along a U", pts)


# ---------------------------------------------------------------------------------------------
# The run.


def build_cases(c, quick):
    rng = random.Random(3)
    take = (lambda xs, n: rng.sample(xs, min(n, len(xs)))) if quick else (lambda xs, n: xs)
    grid = synthetic_shapes()
    grid_pairs = [(a, b) for a in grid for b in grid]
    countries = [f for f in c["countries"] if f["geom"].is_valid]
    countries110 = [f for f in c["countries110"] if f["geom"].is_valid]
    by_name = {f["props"].get("ADM0_A3"): f for f in countries110}
    border_pairs = neighbors(countries, countries, same=True)
    near_pairs = [(f, by_name[f["props"].get("ADM0_A3")]) for f in countries if f["props"].get("ADM0_A3") in by_name]
    moved_pairs = [(f, shifted(f, d, d / 2, f"moved {d:g}°")) for f, d in zip(countries[::6], [0.01, 1e-5, 1e-8] * 20)]
    river_pairs = neighbors(c["rivers"], countries, limit=600)
    lake_pairs = neighbors(c["lakes"], countries, limit=400)
    place_pairs = neighbors(c["places"], countries, limit=3000)
    awkward = awkward_pairs()
    families = {}

    def add(name, title, fn, *args):
        t = time.time()
        cases = fn(*args)
        families.setdefault(name, {"title": title, "cases": [], "seconds": 0.0})
        families[name]["cases"] += cases
        families[name]["seconds"] += time.time() - t
        bad = sum(not x["agree"] for x in cases)
        print(f"   {name:<12} {len(cases):>6} cases, {bad:>4} differ  ({time.time() - t:.1f} s)", flush=True)

    add("relate", "DE-9IM matrices", family_relate, take(grid_pairs, 300) + take(border_pairs, 800) + take(near_pairs, 100) + take(river_pairs, 300)
        + take(lake_pairs, 200) + take(place_pairs, 1000) + awkward + moved_pairs)
    add("predicates", "Named relations", family_predicates, take(grid_pairs, 300) + take(border_pairs, 400) + take(river_pairs, 200) + take(place_pairs, 500) + awkward)
    add("overlay", "Intersection, union, difference and symmetric difference", family_overlay,
        take(grid_pairs, 200) + take(border_pairs, 400) + take(near_pairs, 80) + moved_pairs + awkward)
    add("overlay", "Intersection, union, difference and symmetric difference", family_overlay,
        take(river_pairs, 200) + take(place_pairs, 300), ("intersection", "difference"))
    continents = {}
    for f in countries:
        continents.setdefault(f["props"].get("CONTINENT") or "?", []).append(f)
    groups = [(f"Earth countries in {k}", v) for k, v in sorted(continents.items())]
    groups += [("Earth lakes", c["lakes"]), ("Natural Earth 1:110m countries", countries110)]
    groups += [(f"{n} random boxes", [{"label": "", "geom": box(x, y, x + 2, y + 1.5)} for x, y in
                                      [(rng.uniform(0, 30), rng.uniform(0, 30)) for _ in range(n)]]) for n in (10, 100, 1000)]
    add("union", "Union of many", family_unary, groups)

    buffers = []
    for f in take(c["places"], 150):
        for d, q, cap in ((0.5, 8, "round"), (2.0, 3, "square"), (0.25, 16, "round")):
            buffers.append((f, d, q, cap, "round", 5.0))
    rivers = [f for f in c["rivers"] if not f["geom"].is_empty]
    for f in take(rivers, 120) + c["rivers110"]:
        for d, cap, join, miter in ((0.05, "round", "round", 5.0), (0.25, "flat", "miter", 5.0), (0.25, "square", "bevel", 5.0), (1.0, "round", "miter", 2.0)):
            buffers.append((f, d, 8, cap, join, miter))
    for f in take(countries110, 177):
        for d, join in ((0.25, "round"), (1.0, "round"), (-0.25, "round"), (0.5, "miter"), (-0.5, "bevel")):
            buffers.append((f, d, 8, "round", join, 5.0))
    for f in take(countries, 60) + take(c["lakes"], 60):
        for d in (0.1, -0.05):
            buffers.append((f, d, 8, "round", "round", 5.0))
    for k in range(40):
        s = {"label": f"star {k}", "geom": star(5 + k, 10, 2 + k * 0.15)}
        for d, join in ((0.5, "round"), (-0.5, "round"), (1.5, "miter"), (3.0, "bevel")):
            buffers.append((s, d, 8, "round", join, 5.0))
    teeth = [(0, 0), (20, 0)]
    for i in range(10):
        right = 20 - 2 * i
        teeth += [(right, 6), (right - 1, 6), (right - 1, 1), (right - 2, 1)]
    comb = Polygon(teeth)
    for d in (0.1, 0.4, 0.5, 0.6, 2.0, -0.2, -0.5):
        buffers.append(({"label": "comb", "geom": comb}, d, 8, "round", "round", 5.0))
    spiral = LineString([(t * math.cos(t), t * math.sin(t)) for t in [i * 0.2 for i in range(200)]])
    for d in (0.3, 1.0, 3.0):
        for cap, join in (("round", "round"), ("flat", "miter"), ("square", "bevel")):
            buffers.append(({"label": "spiral", "geom": spiral}, d, 8, cap, join, 5.0))
    add("buffer", "Buffers", family_buffer, buffers)

    invalid = invalid_shapes(c)
    touching = take(touching_shapes(), 1000)
    touching_invalid = [f for f in touching if not f["geom"].is_valid]
    add("make_valid", "Make valid", family_make_valid, invalid + take(touching_invalid, 600))
    add("valid", "Validity", family_valid, invalid + touching + grid + take(c["countries110"], 177) + take(c["countries"], 242) + take(c["lakes"], 412) + take(c["rivers"], 478))

    touching_valid = [f for f in touching if f["geom"].is_valid]
    outlines = grid + c["countries110"] + c["lakes110"] + c["rivers110"] + take(countries, 242) + take(c["rivers"], 300) + take(touching_valid, 300)
    add("boundary", "Boundaries", family_shape, "boundary", outlines, shapely.boundary)
    points = point_sets(c)
    add("convex_hull", "Convex hulls", family_shape, "convex_hull", outlines + take(c["places"], 50) + points, shapely.convex_hull)
    hulls = []
    for f in [u_shape()] + points + take(countries110, 60):
        for ratio in (0.0, 0.05, 0.2, 0.5, 1.0):
            for holes in (0, 1):
                hulls.append((f, (ratio, holes)))
    add("concave_hull", "Concave hulls", family_shape, "concave_hull", hulls, concave)
    add("delaunay", "Delaunay triangles", family_delaunay, points)
    add("voronoi", "Voronoi polygons", family_voronoi, [(distinct(f), voronoi_box(distinct(f), grow)) for f in points for grow in (0.0, 2.0)
                                                         if len(distinct(f)["geom"].geoms) > 1])
    far_pairs = [(a, b) for a, b in zip(countries110, countries110[7:] + countries110[:7])]
    river_lake = neighbors(c["rivers110"], c["lakes110"]) + [(a, b) for a, b in zip(c["rivers110"], c["lakes110"])]
    places_rivers = [(p, r) for p in take(c["places110"], 243) for r in c["rivers110"][::3]]
    add("distance", "Distances", family_distance, take(grid_pairs, 300) + far_pairs + river_lake + take(places_rivers, 1000)
        + take(river_pairs, 200) + take(lake_pairs, 200) + awkward + moved_pairs)
    return families


def causes_for(name, case):
    for cause in CAUSES:
        if cause["family"] == name and cause["test"](case):
            return cause
    return None


def report(data, meta, families):
    rows = []
    passed = True
    sections = []
    for name, fam in families.items():
        cases = fam["cases"]
        agree = sum(x["agree"] for x in cases)
        settled = sum(1 for x in cases if not x["agree"] and (causes_for(name, x) or {}).get("referee", False))
        invalid = sum(not x.get("valid", True) for x in cases)
        share = (agree + settled) / len(cases) if cases else 1.0
        ok = share >= BAR and invalid == 0
        passed &= ok
        rows.append(f"<tr class='{'' if ok else 'bad'}'><td>{html.escape(fam['title'])}</td><td class='n'>{len(cases):,}</td>"
                    f"<td class='n'>{agree:,}</td><td class='n'>{settled:,}</td><td class='n'>{100 * share:.3f}%</td><td class='n'>{invalid:,}</td>"
                    f"<td class='n'>{fam['seconds']:.1f}</td></tr>")
        diffs = [x for x in cases if not x["agree"] or not x.get("valid", True)]
        if not diffs:
            continue
        items = []
        unexplained = 0
        for x in diffs[:400]:
            cause = causes_for(name, x)
            if cause is None:
                unexplained += 1
            detail = ""
            if "measures" in x:
                m = x["measures"]
                detail = ", ".join(f"{k} {v:.2e}" for k, v in m.items() if isinstance(v, float)) + f"; gtx {x['gtx_kind']}, GEOS {x['geos_kind']}"
                if "ties" in x:
                    detail += (f"; by exact arithmetic, {x['ties']} edges of gtx's triangulation could be either diagonal, and "
                               f"{x['gtx_faults']} of its edges and {x['geos_faults']} of GEOS's are not Delaunay")
            else:
                detail = f"gtx {x['gtx']}" + (f" (prepared {x['prepared']})" if x.get("prepared", x["gtx"]) != x["gtx"] else "") + f", GEOS {x['geos']}"
                if x.get("reason"):
                    detail += f": {x['reason']}"
            if not x.get("valid", True):
                detail += "; <b>gtx's result is not valid</b>"
            op = f"{x['op']}: " if "op" in x else ""
            items.append(f"<tr><td class='wrap'>{html.escape(op + x['a'])}{' · ' + html.escape(x['b']) if x['b'] else ''}</td>"
                         f"<td class='wrap'>{detail}</td><td class='wrap'>{html.escape(cause['title']) if cause else '<i>unexplained</i>'}</td></tr>")
        sections.append(f"<h2>{html.escape(fam['title'])}: where they differ</h2>"
                        f"<table><thead><tr><th>Case</th><th>Difference</th><th>Cause</th></tr></thead><tbody>{''.join(items)}</tbody></table>")
    causes = "".join(f"<li><b>{html.escape(c['title'])}.</b> {html.escape(c['text'])}</li>" for c in CAUSES)
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Geometry against GEOS</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 80rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
h2 {{ font-size: 1.15rem; margin-top: 2rem; }}
p.meta {{ color: #59636e; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; white-space: nowrap; vertical-align: top; }}
th {{ font-weight: 600; background: #f6f8fa; position: sticky; top: 0; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
td.wrap {{ white-space: normal; font-size: 12px; }}
tr.bad td:first-child {{ color: #cf222e; }}
li {{ margin-bottom: .5rem; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
</style></head><body>
<h1>Geometry against GEOS</h1>
<p class="meta">gtx.geom, through build/geomcheck · GEOS {html.escape(meta['geos'])}, through shapely {html.escape(meta['shapely'])} · {html.escape(meta['at'])}</p>
<p class="verdict">The bars are {100 * BAR:.1f}% of cases in each family agreeing, or differing where exact arithmetic shows gtx's answer is right, and every polygon gtx makes valid by GEOS's test. They are <b>{'met' if passed else 'not met'}</b>.</p>
<table><thead><tr><th>Family</th><th>Cases</th><th>Agree</th><th>gtx right by exact arithmetic</th><th>Share</th><th>Invalid results</th><th>Seconds</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p>Relations must give the same DE-9IM matrix, and the same answer to each named relation, from the matrix and from the second geometry
prepared. Overlay, union and make-valid results must cover the same ground: the area where they differ may be no more than
{OVERLAY_TOL:g} of the inputs' areas, and their lines and points must lie within {OVERLAY_TOL:g} of the inputs' extent of each other.
Buffers are held to {BUFFER_TOL:g} of the buffer's area and of its distance. GEOS's make-valid is its structure method, with collapsed
parts dropped, as gtx's is. Boundaries and convex and concave hulls must cover the same ground, as overlay results must. Delaunay
triangles and edges must be the same, position for position; each Voronoi polygon must cover the same ground as GEOS's for the same
point, within {OVERLAY_TOL:g} of the box both are cut to; and the shortest line between two geometries must be as long as GEOS's
distance, with its ends on the two, within {DISTANCE_TOL:g} of their extent.</p>
<p>Where Delaunay triangles, Voronoi polygons or concave hulls differ, the in-circle test worked exactly, in fractions, judges the two
triangulations they come from. A difference counts toward the bar only when gtx's triangulation is Delaunay and GEOS's is not, or
when both are and they differ only in which diagonal they take where four positions are on one circle. The point sets are made to be
hard: grids, points round a circle, a grid turned, points a hair apart.</p>
<h2>What the differences are</h2>
<ul>{causes or '<li>There are none to explain.</li>'}</ul>
{''.join(sections)}
</body></html>
"""
    (data / "index.html").write_text(page)
    return passed


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=str(ROOT / "build" / "geos-check"), help="where the results go")
    ap.add_argument("--quick", action="store_true", help="a sample of each family")
    args = ap.parse_args()
    for exe, how in ((GEOMCHECK, "blood build gtx.geomcheck.main -o build/geomcheck"), (GTX, "blood build gtx.main -o build/gtx")):
        if not exe.exists():
            sys.exit(f"geos: there is no {exe}; build it with `{how}`")
    data = pathlib.Path(args.data)
    work = data / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    meta = {"geos": shapely.geos_version_string, "shapely": shapely.__version__,
            "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    c = corpus(work)
    families = build_cases(c, args.quick)
    shutil.rmtree(work, ignore_errors=True)
    (data / "results.json").write_text(json.dumps({"meta": meta, "families": families}, indent=1, default=str) + "\n")
    passed = report(data, meta, families)
    total = sum(len(f["cases"]) for f in families.values())
    agree = sum(x["agree"] for f in families.values() for x in f["cases"])
    print(f"geos: {agree:,} of {total:,} cases agree; wrote {data / 'index.html'}", file=sys.stderr)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
