"""Check GroundTruth's H3 grid against h3-py, on H3's own C library.

1. gtx bins 5,000 positions at each resolution from 0 to 15 (`gtx h3-bin`): spread evenly over
   the sphere, with the poles, the antimeridian, and the centers of the cells at resolution 0
   and positions just beside their corners among them. Each resolution's cells, with the number of positions in each, are
   those h3-py finds.
2. Every cell gtx draws has H3's corners, in H3's order, to 1e-9°: a cell that crosses the
   antimeridian is cut there in two, and the cell a pole lies in runs along the pole, so those
   are checked to hold H3's corners with the cut's positions aside. By a pole, where H3 finds a
   corner's latitude as the arcsine of a number within 1e-14 of 1, a few ulps of that arcsine
   are allowed besides. Each cell's area on the sphere (`gtx area`), at resolutions 0, 3, 9 and
   15, is within 1e-6 of the area of the corners gtx drew, found from their unit vectors on
   H3's sphere: h3-py's own `cell_area` is less precise than that for a few of the smallest
   cells by the antimeridian and the poles, which are named.
3. gtx covers the whole Earth with cells at resolutions 0, 1 and 2 (`gtx h3-grid`), and finds
   each of them once: 122, 842 and 5,882.
4. gtx covers the lakes and the countries with the cells that meet them, those whose centers are
   inside them and those wholly inside them (`gtx h3-grid --contain`), at several resolutions,
   and finds the cells h3-py's `h3shape_to_cells_experimental` does for each feature, but for
   two kinds that H3 cannot judge, which shapely judges on the polygons gtx draws: a feature
   with an edge across more than 180° of longitude, as Antarctica's runs along the south pole,
   which H3 reads as crossing the antimeridian; and, wholly inside, a cell the antimeridian cuts
   whose two parts lie in a feature's polygons either side of it, as in Russia, since H3 finds
   the cells of each polygon apart.

Usage: uv run --with h3 --with shapely python tools/oracle/h3_grid.py

(with build/gtx: `blood build gtx.main -o build/gtx`)
"""

import json
import math
import pathlib
import random
import subprocess
import sys
import tempfile
from collections import Counter

import h3
import shapely
import shapely.geometry

ROOT = pathlib.Path(__file__).resolve().parents[2]
GTX = ROOT / "build" / "gtx"
NE = ROOT / "tests" / "fixtures" / "ne"
# H3's sphere, in meters; gtx measures on the mean one, 6,371,008.8 m, so areas differ by 5.1e-7.
H3_RADIUS = 6371007.180918475

failures = []


def check(ok, what):
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        failures.append(what)


def gtx(*args):
    r = subprocess.run([str(GTX), *map(str, args), "--quiet"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"gtx {' '.join(map(str, args))} failed:\n{r.stderr}")
    return r.stdout


def features(path):
    return json.loads(pathlib.Path(path).read_text())["features"]


def write_points(path, pts):
    fs = [{"type": "Feature", "properties": {"id": i}, "geometry": {"type": "Point", "coordinates": [x, y]}}
          for i, (x, y) in enumerate(pts)]
    pathlib.Path(path).write_text(json.dumps({"type": "FeatureCollection", "features": fs}))


def positions():
    """5,000 positions: the awkward ones, then others spread evenly over the sphere."""
    pts = [(0.0, 90.0), (0.0, -90.0), (123.0, 90.0), (180.0, 0.0), (-180.0, 0.0), (180.0, 45.0), (-180.0, -60.0)]
    # The centers of the cells at resolution 0, and positions just beside their corners, where
    # three meet: on a corner, which of them holds it is decided by the last bit.
    for c in h3.get_res0_cells():
        lat, lng = h3.cell_to_latlng(c)
        pts.append((lng, lat))
        for lat, lng in h3.cell_to_boundary(c):
            pts.append((lng + 1e-7, lat - 1e-7))
            pts.append((lng - 1e-7, lat + 1e-7))
    rng = random.Random(20270101)
    while len(pts) < 5000:
        pts.append((rng.uniform(-180, 180), math.degrees(math.asin(rng.uniform(-1, 1)))))
    return pts


def outer_rings(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"][0]]
    return [p[0] for p in geom["coordinates"]]


def near(g, w, tol):
    """Whether positions `g` and `w` are within `tol` degrees of each other, on the sphere: by the
    pole, where the meridians meet, longitudes that differ more are as close. There H3 finds a
    latitude as the arcsine of a number within 1e-14 of 1, which makes an ulp's difference in a
    sine or cosine 1 / cos(latitude) times as large, so 8 ulps that size are allowed besides."""
    d = abs(g[0] - w[0]) % 360.0
    cos = math.cos(math.radians(w[1]))
    d = min(d, 360.0 - d) * cos
    return math.hypot(d, g[1] - w[1]) <= tol + math.degrees(8 * 2.0**-52 / max(cos, 1e-300))


def corners_match(cell, geom, tol=1e-9):
    """Whether gtx's polygon for `cell` holds H3's corners, in order when it is one ring."""
    want = [(lng, lat) for lat, lng in h3.cell_to_boundary(cell)]
    rings = outer_rings(geom)
    if geom["type"] == "Polygon" and len(rings[0]) == len(want) + 1:
        got = rings[0][:-1]
        return all(near(g, w, tol) for g, w in zip(got, want))
    # Cut at the antimeridian, or along a pole: every corner is there, and every other position
    # is on the cut.
    got = [tuple(p) for r in rings for p in r[:-1]]
    for w in want:
        if not any(near(g, w, tol) for g in got):
            return False
    for g in got:
        on_cut = abs(abs(g[0]) - 180.0) <= tol or abs(abs(g[1]) - 90.0) <= tol
        if not on_cut and not any(near(g, w, tol) for w in want):
            return False
    return True


def unit(lat, lng):
    la, lo = math.radians(lat), math.radians(lng)
    return (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))


def dot(u, v):
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def sphere_area(center, corners):
    """The area on H3's sphere, in square meters, of the cell with `center` and `corners`, (lat,
    lng) pairs: the triangles from its center to each edge, each found from the unit vectors
    (Van Oosterom and Strackee), which keeps its precision for the smallest cells."""
    o = unit(*center)
    v = [unit(*p) for p in corners]
    total = 0.0
    for i in range(len(v)):
        a, b = v[i], v[(i + 1) % len(v)]
        # o · (a × b), as o · ((a - o) × (b - o)), whose sides are small and exact.
        da = [a[k] - o[k] for k in range(3)]
        db = [b[k] - o[k] for k in range(3)]
        cross = (da[1] * db[2] - da[2] * db[1], da[2] * db[0] - da[0] * db[2], da[0] * db[1] - da[1] * db[0])
        total += 2.0 * math.atan2(abs(dot(o, cross)), 1.0 + dot(o, a) + dot(a, b) + dot(b, o))
    return total * H3_RADIUS**2


def drawn_corners(cell, geom):
    """The corners gtx drew for `cell`, (lat, lng) pairs in H3's order: the position nearest each
    of H3's, of those not on a cut, which are all a pole's when H3 puts a corner there."""
    got = [p for r in outer_rings(geom) for p in r[:-1]]
    corners = [p for p in got if abs(p[0]) != 180.0 and abs(p[1]) != 90.0] or got
    out = []
    for lat, lng in h3.cell_to_boundary(cell):
        g = min(corners, key=lambda g: math.hypot((g[0] - lng) * math.cos(math.radians(lat)), g[1] - lat))
        out.append((g[1], g[0]))
    return out


def binned(out):
    pts = positions()
    src = out / "positions.geojson"
    write_points(src, pts)
    print(f"\nCells of {len(pts)} positions, binned by gtx, against h3-py")
    for res in range(16):
        dst = out / f"bins-{res}.geojson"
        gtx("h3-bin", src, dst, "--resolution", res)
        got = {f["properties"]["h3"]: f["properties"]["count"] for f in features(dst)}
        want = Counter(h3.latlng_to_cell(lat, lng, res) for lng, lat in pts)
        differ = sorted(set(got.items()) ^ set(want.items()))
        check(not differ, f"resolution {res:2}: {len(got)} cells, with their counts" + (f"; differ: {differ[:6]}" if differ else ""))
        fs = features(dst)
        bad = [f["properties"]["h3"] for f in fs if not corners_match(f["properties"]["h3"], f["geometry"])]
        cut = sum(1 for f in fs if f["geometry"]["type"] == "MultiPolygon" or len(outer_rings(f["geometry"])[0]) != len(h3.cell_to_boundary(f["properties"]["h3"])) + 1)
        check(not bad, f"resolution {res:2}: H3's corners, {cut} cells cut at the antimeridian or a pole" + (f"; differ: {bad[:6]}" if bad else ""))
        if res in (0, 3, 9, 15):
            areas = out / f"areas-{res}.geojson"
            gtx("area", dst, areas, "--unit", "m2")
            worst = 0.0
            h3_off = []
            for f in features(areas):
                cell = f["properties"]["h3"]
                center = h3.cell_to_latlng(cell)
                want_area = sphere_area(center, drawn_corners(cell, f["geometry"]))
                worst = max(worst, abs(f["properties"]["area"] - want_area) / want_area)
                if abs(h3.cell_area(cell, "m^2") / sphere_area(center, h3.cell_to_boundary(cell)) - 1.0) > 1e-6:
                    h3_off.append(cell)
            check(worst <= 1e-6, f"resolution {res:2}: areas on the sphere within {worst:.1e} of those of the corners drawn")
            if h3_off:
                print(f"        (h3-py's own cell_area, for {plural(len(h3_off), 'cell')} by the antimeridian or a pole, is off from its corners' by more than 1e-6: {h3_off[:3]})")


def world_src(out):
    src = out / "world.geojson"
    if not src.exists():
        ring = [[-180, -90], [180, -90], [180, 90], [-180, 90], [-180, -90]]
        src.write_text(json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [ring]}}]}))
    return src


def world_cells(out, res):
    """Every cell at `res`, with the polygon gtx draws for it, from covering the whole Earth."""
    dst = out / f"world-{res}.geojson"
    if not dst.exists():
        gtx("h3-grid", world_src(out), dst, "--resolution", res)
    return {f["properties"]["h3"]: shapely.geometry.shape(f["geometry"]) for f in features(dst)}


def world(out):
    print("\nThe whole Earth, covered by gtx")
    for res in range(3):
        got = list(world_cells(out, res))
        want = h3.get_num_cells(res)
        check(len(got) == want and len(set(got)) == want and all(h3.is_valid_cell(c) and h3.get_resolution(c) == res for c in got),
              f"resolution {res}: {len(got)} cells, each once, of {want}")


def to_shape(geom):
    def poly(rings):
        outer = [(lat, lng) for lng, lat in rings[0]]
        holes = [[(lat, lng) for lng, lat in r] for r in rings[1:]]
        return h3.LatLngPoly(outer, *holes)
    if geom["type"] == "Polygon":
        return poly(geom["coordinates"])
    return h3.LatLngMultiPoly(*[poly(p) for p in geom["coordinates"]])


def crosses_180(cell):
    lngs = [lng for _, lng in h3.cell_to_boundary(cell)]
    return max(lngs) - min(lngs) > 180.0


def across(geom):
    """Whether a ring of `geom` has an edge across more than 180° of longitude, as Antarctica's
    does along the south pole, from 180 to -180: H3 reads such a ring as one that crosses the
    antimeridian."""
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    return any(abs(a[0] - b[0]) > 180.0 for rings in polys for r in rings for a, b in zip(r, r[1:]))


def judged(shape, mode, cells):
    """The cells `mode` picks for `shape`, found with shapely, on the polygons gtx draws for them
    and the centers H3 gives them."""
    shapely.prepare(shape)
    if mode == "center":
        return {c for c in cells if shapely.intersects_xy(shape, *reversed(h3.cell_to_latlng(c)))}
    if mode == "full":
        return {c for c, poly in cells.items() if shape.covers(poly)}
    return {c for c, poly in cells.items() if shape.intersects(poly)}


def covered(out):
    print("\nCells that cover the lakes and the countries, by gtx, against h3-py")
    for layer, resolutions in [("lakes", [3, 4, 5]), ("countries", [1, 2, 3])]:
        src = NE / f"{layer}.geojson"
        fs = [f for f in features(src) if f["geometry"]]
        odd = [f for f in fs if across(f["geometry"])]
        plain = [f for f in fs if not across(f["geometry"])]
        shapes = [to_shape(f["geometry"]) for f in plain]
        plain_shapes = [shapely.geometry.shape(f["geometry"]) for f in plain]
        for res in resolutions:
            cells = world_cells(out, res) if odd else None
            for mode in ["overlap", "center", "full"]:
                dst = out / f"{layer}-{res}-{mode}.geojson"
                gtx("h3-grid", src, dst, "--resolution", res, "--contain", mode)
                got = {f["properties"]["h3"] for f in features(dst)}
                want = set()
                for s in shapes:
                    want |= set(h3.h3shape_to_cells_experimental(s, res, contain=mode))
                notes = []
                for f in odd:
                    want |= judged(shapely.geometry.shape(f["geometry"]), mode, cells)
                    notes.append(f"{f['properties'].get('NAME', f['properties'].get('name', '?'))} judged with shapely")
                extra = got - want
                if mode == "full":
                    # H3 finds the cells of each polygon of a multipolygon apart, so a cell the
                    # antimeridian cuts, whose parts lie in the feature's polygons either side of
                    # it, is never wholly in one.
                    whole = {c for c in extra if crosses_180(c) and any(s.covers(cell_shape(c, dst)) for s in plain_shapes)}
                    extra -= whole
                    if whole:
                        notes.append(f"{plural(len(whole), 'cell')} cut by the antimeridian wholly in a feature's polygons either side, judged with shapely")
                missing = want - got
                check(not extra and not missing, f"{layer}, resolution {res}, {mode}: {len(got)} cells" + (f" ({'; '.join(notes)})" if notes else "")
                      + (f"; {len(extra)} more than H3's, {sorted(extra)[:4]}; {len(missing)} fewer, {sorted(missing)[:4]}" if extra or missing else ""))


def cell_shape(cell, path):
    """The polygon gtx draws for `cell`, from the layer it wrote to `path`."""
    for f in features(path):
        if f["properties"]["h3"] == cell:
            return shapely.geometry.shape(f["geometry"])


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def main():
    if not GTX.exists():
        sys.exit("build gtx first: blood build gtx.main -o build/gtx")
    print(f"h3-py {h3.versions()['python']}, H3 {h3.versions()['c']}")
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp)
        binned(out)
        world(out)
        covered(out)
    print(f"\n{len(failures)} failures" if failures else "\nall checks pass")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
