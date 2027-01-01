"""Check gtx's raster commands against GDAL, end to end: gtx writes each result with build/gtx, GDAL
makes the same one, and GDAL reads both back.

The unit tests in pkg/raster check gtx.raster against what GDAL made of the Alps fixtures, a few
cells and sums at a time (tests/fixtures/raster/ops.json). This goes further, through the command
line and over the whole of each result, on the fixtures and on the Earth's elevation the app is
built with (assets/earth/elevation.tif, the whole world at 10 minutes of arc), whose edges are the
world's:

- read: each fixture, copied by `gtx raster-convert`, has the cells, grid, CRS, nodata value,
  band names and palette GDAL reads in the original; and so has each overview gtx reads.
- cog: what gtx writes passes GDAL's COG validator, and its overviews are the ones GDAL's COG
  driver makes of the same cells, averaged (by the nearest cell, for a palette).
- clip: `raster-clip` by a box and by countries is `gdal raster clip`, and by every cell a country
  touches is `gdalwarp` with the cutline's cells all touched.
- convert: cell types and bands as `gdal_translate` converts them, and a new nodata value as
  `gdalwarp` writes one; where GDAL keeps a nodata value the new type cannot hold, its cells on
  gtx's are moved off it, as `gdalwarp` moves them, to compare.
- warp: `warp` is `gdalwarp`, for each resampling, into Equal Earth, Web Mercator, Europe's
  equal-area grid, a polar stereographic grid and the raster's own CRS.
- terrain: `hillshade`, `slope` and `aspect` are `gdaldem`'s, with each option.
- contour: `contour` draws `gdal_contour`'s lines, point for point and in its order; where the
  order differs, among features at one place on the Hilbert curve of FlatGeobuf's index, in the
  order GDAL traced them.
- zonal: `zonal-stats` is `gdal raster zonal-stats`, by cells' centers and by every cell touched.
- sample: `sample` gives the cell GDAL finds at each point, and its bilinear blend of four, on
  the raster's edges and beside cells with no value too.
- calc: `raster-calc` is `gdal raster calc`, and `reclassify` is `gdal raster reclassify`.
- polygonize: `polygonize` draws `gdal_polygonize`'s polygons, point for point and in its order,
  as contours are.
- rasterize: `rasterize` burns the cells `gdal_rasterize` burns, on the grid it lays out.

A raster agrees when its grid, CRS, cell type, nodata value and cells are GDAL's: every cell, or,
where a case says so, within a tolerance it gives the reason for. A layer agrees when it has GDAL's
features, with the same values and points in the same order. Where they differ, CAUSES says why,
from when it was looked into; a difference with no cause counts against the bar, which is every
case agreeing or explained. The results go to DATA/results.json and DATA/index.html. The status is
1 when a case differs with no cause.

Usage: python tools/oracle/raster.py [--data DIR] [-k TEXT]

(with GDAL 3.13's Python bindings and numpy, as conda-forge's gdal has them:
`micromamba create -p /tmp/gdal -c conda-forge gdal`, then /tmp/gdal/bin/python3; and build/gtx,
`blood build gtx.main -o build/gtx`)
"""

import argparse
import datetime
import html
import json
import math
import pathlib
import shutil
import subprocess
import sys
import time
import zlib

import numpy as np
from osgeo import gdal, gdal_array, ogr, osr
from osgeo_utils.samples import validate_cloud_optimized_geotiff

gdal.UseExceptions()
ogr.UseExceptions()
osr.UseExceptions()

ROOT = pathlib.Path(__file__).resolve().parents[2]
GTX = ROOT / "build" / "gtx"
FIX = ROOT / "tests" / "fixtures" / "raster"
NE = ROOT / "tests" / "fixtures" / "ne"
ELEVATION = ROOT / "assets" / "earth" / "elevation.tif"

ALPS = FIX / "alps.tif"
ALPS16 = FIX / "alps-int16.tif"
UTM = FIX / "alps-utm.tif"
CLASSES = FIX / "classes.tif"
RGB = FIX / "rgb.tif"
COUNTRIES = NE / "countries.geojson"

# What the differences found are, when they were looked into. Each names the cases it explains,
# by family (or families) and a part of the case's name (every case of the family, with none), and
# may name a part of the difference as well.
CAUSES = [
    {"family": "read", "case": "rgb-jpeg", "title": "JPEG decoders round differently",
     "text": "gtx decodes JPEG with its own integer IDCT and YCbCr conversion, and GDAL with libjpeg-turbo's; JPEG leaves the rounding "
             "to the decoder, so a cell may be one apart in a band. The tolerance is 1."},
    {"family": "read", "case": "land.tif", "why": "palette", "title": "GDAL gives 1-bit cells a palette the file does not",
     "text": "The file's cells are 1-bit, black where 0, with no palette. GDAL makes up one of black and white for them, and gtx reads "
             "the cells as they are, with none; their values agree."},
    {"family": "warp", "cases": ["half a degree, average", "a degree, mode", "a degree, min"], "title": "GDAL takes 180° around to -180°",
     "text": "On the Earth's own grid, GDAL takes the last column's right edge, at 180°, back to the first column, at -180°, and then "
             "puts the edges in order, so the last column's cell covers the whole row, and its mean, mode or least value is the row's. "
             "gtx takes the cells from 179.5° or 179° to 180°. Every other cell agrees."},
    {"family": "warp", "case": "Web Mercator's square at 80 km, max", "title": "GDAL takes a cell past 180° as the whole row",
     "text": "The square's last column reaches 5 km past 180°. Given a box, GDAL does not check that a point taken back to the Earth "
             "comes out where it was, so the column's right edge lands at -179.6°, and its cells cover the whole row, as above; where "
             "it lays out the grid itself, it checks, and leaves such cells empty, as on Equal Earth. gtx always checks, so the cells "
             "of the last column are empty."},
    {"family": "warp", "case": "720 × 360, bilinear", "title": "A value at an exact half rounds either way",
     "text": "The two cells' values are exactly between two whole numbers, -2558.5 and 2851.5, worked out with the point at "
             "the old cell's center, where gtx puts it. GDAL's approximate transformer puts it a last bit off, so GDAL's value is a hair "
             "past the half, and rounds the other way."},
    {"family": "convert", "why": "cannot hold", "title": "gdal_translate keeps a nodata value the new type cannot hold",
     "text": "Converting the Alps' float32 cells, whose nodata value is -99999, to integers, or the Earth's int16 cells, whose nodata value "
             "is -32768, to int8 or uint32, gdal_translate keeps the old nodata value, which no cell of the new type can have, so a cell "
             "with no value would take the value it is held to, 0, -32768 or -128, and have one. gtx gives the raster a nodata value the "
             "type holds, its lowest for a signed type and its highest for an unsigned one, as gdalwarp does, and moves a value held to "
             "it by one, as gdalwarp moves it: 17,082 of the Alps' heights, held to 255 in uint8, and 1,431,174 of the Earth's depths, "
             "held to -128 in int8. Neither raster has a cell with no value; with GDAL's cells on that value moved, every cell agrees."},
    {"family": "calc", "case": "reclassify", "why": "cannot hold", "title": "gdal raster reclassify keeps a nodata value the new type cannot hold",
     "text": "Reclassifying int16 heights, whose nodata value is -32768, into uint8 classes, gdal raster reclassify keeps -32768 as the "
             "nodata value, which no uint8 cell can have. gtx gives the classes 255, the type's highest, as it does converting. Every "
             "cell agrees, the Alps' cells with no value, which NO_DATA gives 0, among them."},
    {"family": "terrain", "cases": ["slope", "aspect"], "why": "float32 step", "unless": "only in", "title": "The system's arctangent is a last bit off",
     "text": "gtx works out slope and aspect in single precision, step for step as gdaldem does, and takes the arctangent as the float "
             "nearest the true one. gdaldem takes it with the system's single-precision atanf and atan2f, which on macOS are a float step "
             "off the nearest in 1 to 4 cells in a hundred; turned into degrees, that is a step or two of the result, or more near 0°. "
             "Worked out with those functions, called directly, every cell is GDAL's. Slope as a percent, which takes no arctangent, "
             "agrees cell for cell."},
    {"family": "terrain", "case": "0 for flat", "why": "gdaldem gives no nodata value", "unless": "other than 0",
     "title": "With 0 for flat cells, gdaldem's aspect has no nodata value",
     "text": "Asked for 0 where the ground is flat, gdaldem gives the raster no nodata value, so the cells it cannot work out, beside a "
             "missing cell or, without edges, on the raster's edge, are 0 as well, and look flat and facing east. gtx keeps -9999 for "
             "them, so they stay missing. Each of them is 0 in GDAL's."},
    {"family": "terrain", "case": "hillshade", "unless": "only in", "title": "A shade at an exact half rounds either way",
     "text": "gdaldem divides by the processor's estimate of a reciprocal square root, refined once, in single precision, and gtx by the "
             "square root in double precision. Where the shade is within a hundred-thousandth of a half, worked out in double precision, "
             "as it is in 1 of the Alps' 21,004 cells and 11 to 18 of the Earth's 2.3 million, the two round it to bytes either way."},
    {"family": "rasterize", "why": "not asked for; without it, every cell agrees", "title": "gdal_rasterize gives a nodata value of 0 it was not asked for",
     "text": "Since GDAL 3.10, gdal_rasterize and gdal vector rasterize mark a new raster's cells of 0 as having no value when no "
             "nodata value is given (-a_nodata), so the cells no feature covers, and those a feature burns 0 into, have none. Through "
             "3.9 there was none unless one was given, and the documentation names no default; the change came with nodata values "
             "kept as text, in apps/gdal_rasterize_lib.cpp, where an empty one is read as 0. gtx gives a nodata value only when asked. "
             "With GDAL's taken off, every cell agrees."},
    {"families": ["contour", "polygonize"], "why": "every feature agrees", "title": "FlatGeobuf's index leaves ties in no set order",
     "text": "A FlatGeobuf file keeps its features along a Hilbert curve through their boxes' centers, for its index. GDAL sorts them "
             "with C++'s std::sort, which leaves features at the same place on the curve, such as the rings around one peak, in "
             "whatever order the sort ends with, and that depends on every other feature in the file. gtx keeps them in the order "
             "they were traced. Written with no index, in the order traced, and sorted as gtx sorts, GDAL's features are gtx's, "
             "feature for feature."},
]

FAMILIES = {
    "read": "Reading",
    "cog": "COG writing",
    "clip": "Clipping",
    "convert": "Converting",
    "warp": "Warping",
    "terrain": "Terrain",
    "contour": "Contours",
    "zonal": "Zonal statistics",
    "sample": "Sampling",
    "calc": "Calculating and reclassifying",
    "polygonize": "Polygonizing",
    "rasterize": "Rasterizing",
}


def gtx(*args):
    """Runs build/gtx with ARGS, and gives what it said on standard error."""
    cmd = [str(GTX), *map(str, args)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"gtx {' '.join(map(str, args))} failed with status {p.returncode}:\n{p.stderr.strip()[-2000:]}")
    return p.stderr


def run_gdal(*args):
    """Runs a `gdal` command through the bindings, as `gdal raster ...` would on the command line."""
    gdal.Run(*args[:-1], **args[-1]).Finalize()


# --- Comparing rasters -------------------------------------------------------------------------

def missing(a, nodata):
    """The cells of A with no value: those with the nodata value, and NaN."""
    miss = np.isnan(a)
    if nodata is not None and not math.isnan(nodata):
        miss |= a == nodata
    return miss


def same_crs(a, b):
    if a is None or b is None:
        return a is None and b is None
    return bool(a.IsSame(b, ["IGNORE_DATA_AXIS_TO_SRS_AXIS_MAPPING=YES", "CRITERION=EQUIVALENT_EXCEPT_AXIS_ORDER_GEOGCRS"]))


def same_nodata(a, b):
    if a is None or b is None:
        return a is None and b is None
    return (math.isnan(a) and math.isnan(b)) or a == b


def compare_bands(ga, gb, tol=0.0, types=True, meta=True):
    """How band GA, gtx's, differs from GB, GDAL's: None if it does not, or the difference in words;
    and its measures."""
    if types and ga.DataType != gb.DataType:
        return f"gtx's cells are {gdal.GetDataTypeName(ga.DataType)}, GDAL's {gdal.GetDataTypeName(gb.DataType)}", {}
    na, nb = ga.GetNoDataValue(), gb.GetNoDataValue()
    if meta and not same_nodata(na, nb):
        return f"gtx's nodata value is {na}, GDAL's {nb}", {}
    ra, rb = ga.ReadAsArray(), gb.ReadAsArray()
    a, b = ra.astype(np.float64), rb.astype(np.float64)
    ma, mb = missing(a, na), missing(b, nb)
    both = ~ma & ~mb
    d = np.abs(a - b)[both]
    measures = {"cells": int(a.size), "with_value": int(both.sum()), "value_differs": int((ma != mb).sum()),
                "differ": int((d > tol).sum()), "max_difference": float(d.max()) if d.size else 0.0}
    if ra.dtype == np.float32 and rb.dtype == np.float32 and measures["differ"]:
        measures["max_steps"] = int(np.abs(ordered(ra) - ordered(rb))[both].max())
    parts = []
    if measures["value_differs"]:
        only_g = int((~ma & mb).sum())
        only_w = int((ma & ~mb).sum())
        parts.append(f"{only_g:,} cells have a value only in gtx's and {only_w:,} only in GDAL's")
    if measures["differ"]:
        steps = measures.get("max_steps")
        apart = "" if steps is None else f", {steps} float32 step{'' if steps == 1 else 's'}"
        parts.append(f"{measures['differ']:,} of {measures['with_value']:,} cells differ by more than {tol:g}, by up to {measures['max_difference']:.6g}{apart}")
    return ("; ".join(parts) or None), measures


def ordered(x):
    """float32 cells X as whole numbers in the floats' order, so that the next float up is one more."""
    i = x.view(np.int32).astype(np.int64)
    return np.where(i < 0, -(i & 0x7FFFFFFF), i)


def compare_rasters(g, w, tol=0.0, types=True, meta=True, crs=True):
    """How raster G, gtx's, differs from W, GDAL's, as compare_bands has it, over every band, and
    in its grid and CRS."""
    a, b = gdal.Open(str(g)), gdal.Open(str(w))
    if (a.RasterXSize, a.RasterYSize, a.RasterCount) != (b.RasterXSize, b.RasterYSize, b.RasterCount):
        return (f"gtx's raster is {a.RasterXSize} × {a.RasterYSize} cells, {a.RasterCount} bands, "
                f"and GDAL's {b.RasterXSize} × {b.RasterYSize}, {b.RasterCount}"), {"grid": [a.GetGeoTransform(), b.GetGeoTransform()]}
    ta, tb = a.GetGeoTransform(), b.GetGeoTransform()
    cell = max(abs(tb[1]), abs(tb[2]), abs(tb[4]), abs(tb[5]))
    for i, limit in enumerate([1e-6, 1e-9, 1e-9, 1e-6, 1e-9, 1e-9]):
        if abs(ta[i] - tb[i]) > limit * cell:
            return f"gtx's grid is {fmt_gt(ta)}, and GDAL's {fmt_gt(tb)}", {"grid": [ta, tb]}
    if crs and not same_crs(a.GetSpatialRef(), b.GetSpatialRef()):
        return "the CRSs differ", {}
    total = {}
    for i in range(1, a.RasterCount + 1):
        why, m = compare_bands(a.GetRasterBand(i), b.GetRasterBand(i), tol, types, meta)
        if why:
            return (f"band {i}: {why}" if a.RasterCount > 1 else why), m
        for k, v in m.items():
            total[k] = max(total.get(k, 0), v) if k == "max_difference" else total.get(k, 0) + v
    return None, total


def fmt_gt(t):
    return "(" + ", ".join(f"{x:.10g}" for x in t) + ")"


# --- Comparing layers --------------------------------------------------------------------------

def parts_of(g):
    """The lines and rings of G, each a list of points."""
    kind = ogr.GT_Flatten(g.GetGeometryType())
    if kind in (ogr.wkbLineString, ogr.wkbLinearRing):
        return [g.GetPoints() or []]
    out = []
    for i in range(g.GetGeometryCount()):
        out.extend(parts_of(g.GetGeometryRef(i)))
    return out


def features(path, field):
    """The features of the layer at PATH, in order, each its value of FIELD and its lines' or rings'
    points."""
    ds = ogr.Open(str(path))
    layer = ds.GetLayer(0)
    out = []
    for f in layer:
        g = f.GetGeometryRef()
        out.append((f.GetField(field), [tuple(map(tuple, p)) for p in parts_of(g)] if g else []))
    return out


def layer_of(ds_path, name, srs, kind, field_name, field_type, index=True):
    """A FlatGeobuf layer at DS_PATH; with no INDEX, its features stay in the order they are added."""
    drv = ogr.GetDriverByName("FlatGeobuf")
    ds = drv.CreateDataSource(str(ds_path))
    layer = ds.CreateLayer(name, srs=srs, geom_type=kind, options=[] if index else ["SPATIAL_INDEX=NO"])
    layer.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn(field_name, field_type))
    return ds, layer


def hilbert(x, y):
    """The place of cell (X, Y) of a 65536-square grid along the Hilbert curve, as FlatGeobuf's index
    (GDAL's packedrtree.cpp) has it."""
    a = x ^ y
    b = 0xFFFF ^ a
    c = 0xFFFF ^ (x | y)
    d = x & (y ^ 0xFFFF)
    A, B = a | (b >> 1), (a >> 1) ^ a
    C, D = ((c >> 1) ^ (b & (d >> 1))) ^ c, ((a & (c >> 1)) ^ (d >> 1)) ^ d
    a, b, c, d = A, B, C, D
    A, B = (a & (a >> 2)) ^ (b & (b >> 2)), (a & (b >> 2)) ^ (b & ((a ^ b) >> 2))
    C ^= (a & (c >> 2)) ^ (b & (d >> 2))
    D ^= (b & (c >> 2)) ^ ((a ^ b) & (d >> 2))
    a, b, c, d = A, B, C, D
    A, B = (a & (a >> 4)) ^ (b & (b >> 4)), (a & (b >> 4)) ^ (b & ((a ^ b) >> 4))
    C ^= (a & (c >> 4)) ^ (b & (d >> 4))
    D ^= (b & (c >> 4)) ^ ((a ^ b) & (d >> 4))
    a, b, c, d = A, B, C, D
    C ^= (a & (c >> 8)) ^ (b & (d >> 8))
    D ^= (b & (c >> 8)) ^ ((a ^ b) & (d >> 8))
    a, b = C ^ (C >> 1), D ^ (D >> 1)
    i0, i1 = x ^ y, b | (0xFFFF ^ ((x ^ y) | a))
    for s, m in [(8, 0x00FF00FF), (4, 0x0F0F0F0F), (2, 0x33333333), (1, 0x55555555)]:
        i0, i1 = (i0 | (i0 << s)) & m, (i1 | (i1 << s)) & m
    return (i1 << 1) | i0


def curve_places(fs):
    """The place of each of features FS along the Hilbert curve through their boxes' centers, on the
    grid over all of them, that FlatGeobuf's index sorts them by, highest first; an empty one has
    none."""
    boxes = []
    for _, parts in fs:
        pts = [p for part in parts for p in part]
        boxes.append((min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)) if pts else None)
    full = [b for b in boxes if b]
    minx, miny = min(b[0] for b in full), min(b[1] for b in full)
    w, h = max(b[2] for b in full) - minx, max(b[3] for b in full) - miny
    def place(b):
        x = math.floor(65535 * ((b[0] + b[2]) / 2 - minx) / w) if w else 0
        y = math.floor(65535 * ((b[1] + b[3]) / 2 - miny) / h) if h else 0
        return hilbert(x, y)
    return [place(b) if b else None for b in boxes]


def sorted_as_gtx(fs):
    """Features FS in the order gtx writes them to FlatGeobuf: along the curve, highest first, ties
    kept in their order, and empty ones last."""
    places = curve_places(fs)
    return [fs[i] for i in sorted(range(len(fs)), key=lambda i: (1 << 32) if places[i] is None else 0xFFFFFFFF - places[i])]


def compare_features(got, want, measure, traced=None):
    """How features GOT, gtx's, differ from WANT, GDAL's: None if they do not, or the difference in
    words; and the measures of each: per value, how many and their total length or area. TRACED, if
    given, makes GDAL's features again in the order it traced them, with no index, to tell whether
    an order that differs is only the index's."""
    def per_value(fs):
        out = {}
        for v, parts in fs:
            n, total = out.get(v, (0, 0.0))
            out[v] = (n + 1, total + sum(measure(p) for p in parts))
        return out
    pg, pw = per_value(got), per_value(want)
    m = {"features": len(got), "gdal_features": len(want)}
    if got == want:
        return None, m
    if set(pg) != set(pw):
        return f"gtx has {len(pg)} values and GDAL {len(pw)}", m
    counts = [v for v in pw if pg[v][0] != pw[v][0]]
    if counts:
        v = counts[0]
        return f"at {v}, gtx has {pg[v][0]:,} features and GDAL {pw[v][0]:,} ({len(counts)} values differ)", m
    if sorted(got, key=repr) == sorted(want, key=repr):
        if traced is not None and curve_places(got) == curve_places(want):
            ties = sum(1 for a, b in zip(got, want) if a != b)
            lead = f"the same features, point for point, in another order only where they share a place on the curve ({ties:,} features)"
            if sorted_as_gtx(traced()) == got:
                return f"{lead}; in the order GDAL traced them, sorted as gtx sorts, every feature agrees", m
            return f"{lead}; in the order GDAL traced them, sorted as gtx sorts, they still differ", m
        return "the same features, point for point, in another order", m
    worst = max(abs(pg[v][1] - pw[v][1]) / max(abs(pw[v][1]), 1e-300) for v in pw)
    m["measure_rel"] = worst
    return f"the same number of features at each value, with points that differ: their measures by up to {worst:.2g} of GDAL's", m


def length(points):
    return sum(math.dist(points[i], points[i + 1]) for i in range(len(points) - 1))


def ring_area(points):
    return abs(sum(points[i][0] * points[i + 1][1] - points[i + 1][0] * points[i][1] for i in range(len(points) - 1))) / 2


# --- The cases ---------------------------------------------------------------------------------

class Cases:
    def __init__(self, work, pick):
        self.work = work
        self.pick = pick
        self.results = {k: [] for k in FAMILIES}
        self.n = 0

    def path(self, name):
        self.n += 1
        return self.work / f"{self.n:03d}-{name}"

    def case(self, family, name, fn):
        """Runs case NAME of FAMILY: FN gives how gtx's result differs from GDAL's, or None, and its
        measures."""
        if self.pick and self.pick not in f"{family} {name}":
            return
        start = time.perf_counter()
        try:
            why, m = fn()
        except Exception as e:  # noqa: BLE001
            why, m = f"failed: {str(e).strip().splitlines()[-1][:400]}", {}
        s = time.perf_counter() - start
        r = {"name": name, "agree": why is None, "why": why, "measures": m, "seconds": s}
        r["cause"] = cause_for(family, r)
        self.results[family].append(r)
        mark = "ok" if why is None else ("explained" if r["cause"] else "DIFFERS")
        print(f"  {family:10s} {name:60s} {mark}{'' if why is None else ': ' + why}", file=sys.stderr)

    def raster(self, family, name, gtx_args, make_gdal, tol=0.0, then=None, **kw):
        """A case of a raster gtx writes with GTX_ARGS, the output given as `{out}`, against the one
        MAKE_GDAL writes to the path it is given; THEN, if given, looks further into a difference,
        given both paths and the difference, and gives it again."""
        def fn():
            g = self.path(name.replace(" ", "_").replace("/", "_") + ".gtx.tif")
            w = self.path(name.replace(" ", "_").replace("/", "_") + ".gdal.tif")
            gtx(*[str(g) if a == "{out}" else a for a in gtx_args])
            make_gdal(str(w))
            why, m = compare_rasters(g, w, tol, **kw)
            return then(g, w, why, m) if then and why else (why, m)
        self.case(family, name, fn)


def cause_for(family, r):
    """The titles of the causes that explain result R, or None; a cause names the cases it explains,
    and may name a part of the difference it must have (`why`) and one it must not (`unless`)."""
    if r["agree"]:
        return None
    why = r["why"] or ""
    found = []
    for c in CAUSES:
        names = c.get("cases") or [c.get("case", "")]
        if (family in (c.get("families") or [c["family"]]) and any(n in r["name"] for n in names) and c.get("why", "") in why
                and not ("unless" in c and c["unless"] in why)):
            found.append(c["title"])
    return "; ".join(found) or None


def translate(src, dst, **kw):
    gdal.Translate(dst, str(src), format="GTiff", **kw)


def warp(src, dst, **kw):
    options = ["-ovr", "NONE"] + kw.pop("options", [])
    gdal.Warp(dst, str(src), format="GTiff", options=options, **kw)


# --- Reading and writing -----------------------------------------------------------------------

def read_cases(c):
    tifs = sorted(p for p in FIX.glob("*.tif"))
    for f in tifs:
        def fn(f=f):
            out = c.path(f.stem + ".tif")
            gtx("raster-convert", f, out)
            why, m = compare_rasters(out, f, 1.0 if "jpeg" in f.name else 0.0, crs=f.name != "plain.tif")
            if why:
                return why, m
            a, b = gdal.Open(str(out)), gdal.Open(str(f))
            for i in range(1, b.RasterCount + 1):
                ba, bb = a.GetRasterBand(i), b.GetRasterBand(i)
                if (bb.GetDescription() or "") != (ba.GetDescription() or ""):
                    return f"band {i} is named {ba.GetDescription()!r}, and GDAL reads {bb.GetDescription()!r}", m
                pa, pb = ba.GetColorTable(), bb.GetColorTable()
                if (pa is None) != (pb is None):
                    return "a palette is kept by only one", m
                if pb is not None:
                    ea = [pa.GetColorEntry(k) for k in range(pa.GetCount())]
                    eb = [pb.GetColorEntry(k) for k in range(pb.GetCount())]
                    n = min(len(ea), len(eb))
                    if ea[:n] != eb[:n]:
                        return "the palettes differ", m
            return None, m
        c.case("read", f.name, fn)
    # Each overview, as GDAL reads it.
    for f, levels in [(ALPS, 2), (ELEVATION, 3)]:
        for level in range(1, levels + 1):
            def fn(f=f, level=level):
                out = c.path(f"{f.stem}-overview-{level}.tif")
                gtx("raster-convert", f, out, "--overview", level, "--no-overviews")
                ds = gdal.Open(str(f))
                ov = ds.GetRasterBand(1).GetOverview(level - 1)
                w = c.path(f"{f.stem}-overview-{level}.gdal.tif")
                translate(f, str(w), options=["-ovr", str(level - 1)])
                return compare_rasters(out, w)
            c.case("read", f"{f.name} overview {level}", fn)


def cog_cases(c):
    for name, src, args, gdal_opts in [
        ("the Earth's elevation", ELEVATION, [], ["BLOCKSIZE=512", "RESAMPLING=AVERAGE"]),
        ("the Alps in 64-cell tiles", ALPS, ["--tile", "64"], ["BLOCKSIZE=64", "RESAMPLING=AVERAGE"]),
        ("the classes, with a palette", CLASSES, ["--tile", "32"], ["BLOCKSIZE=32", "RESAMPLING=NEAREST"]),
        ("three bands, in 32-cell tiles", RGB, ["--tile", "32"], ["BLOCKSIZE=32", "RESAMPLING=AVERAGE"]),
        ("the Alps as ZSTD", ALPS, ["--tile", "64", "--compression", "zstd"], ["BLOCKSIZE=64", "RESAMPLING=AVERAGE"]),
        ("the Alps as LZW", ALPS, ["--tile", "64", "--compression", "lzw"], ["BLOCKSIZE=64", "RESAMPLING=AVERAGE"]),
    ]:
        def fn(src=src, args=args, gdal_opts=gdal_opts, name=name):
            out = c.path("cog.tif")
            gtx("raster-convert", src, out, *args)
            warnings, errors, _ = validate_cloud_optimized_geotiff.validate(str(out), full_check=True)
            if errors:
                return "GDAL's validator: " + "; ".join(errors), {}
            w = c.path("cog.gdal.tif")
            gdal.Translate(str(w), str(src), format="COG", creationOptions=gdal_opts)
            a, b = gdal.Open(str(out)), gdal.Open(str(w))
            why, m = compare_rasters(out, w)
            if why:
                return why, m
            na, nb = a.GetRasterBand(1).GetOverviewCount(), b.GetRasterBand(1).GetOverviewCount()
            if na != nb:
                return f"gtx wrote {na} overviews and GDAL {nb}", m
            m["overviews"] = na
            for k in range(na):
                for i in range(1, a.RasterCount + 1):
                    oa, ob = a.GetRasterBand(i).GetOverview(k), b.GetRasterBand(i).GetOverview(k)
                    if (oa.XSize, oa.YSize) != (ob.XSize, ob.YSize):
                        return f"overview {k + 1} is {oa.XSize} × {oa.YSize} cells, and GDAL's {ob.XSize} × {ob.YSize}", m
                    why, om = compare_bands(oa, ob)
                    if why:
                        return f"overview {k + 1}, band {i}: {why}", m | {"overview": om}
            return None, m
        c.case("cog", name, fn)


# --- Clipping and converting -------------------------------------------------------------------

def clip_cases(c):
    for name, box, crs in [
        ("the Alps, on the cells' edges", "6,44,12,48", None),
        ("a box off the cells' edges", "5.03,43.97,12.11,48.02", None),
        ("a box inside one cell", "7.01,45.01,7.02,45.02", None),
        ("a box across Europe in Web Mercator", "-1000000,4000000,3000000,8000000", "EPSG:3857"),
    ]:
        def gd(w, box=box, crs=crs):
            kw = {"bbox": [float(x) for x in box.split(",")]}
            if crs:
                kw["bbox_crs"] = crs
            run_gdal("raster", "clip", {"input": str(ELEVATION), "output": w, "output_format": "GTiff", **kw})
        c.raster("clip", f"box: {name}", ["raster-clip", ELEVATION, "{out}", "--bbox", box] + (["--crs", crs] if crs else []), gd)
    # Countries: the cells whose centers are inside, and every cell touched. `gdal raster clip` takes
    # every cell touched, always, so the masks are gdalwarp's cutline, on the box that it gives.
    for where in ["Switzerland", "Chile", "Indonesia", "Fiji", "Russia", "Antarctica", "Vatican"]:
        mask = c.path(f"{where}.geojson")
        def fn_mask(mask=mask, where=where, touched=False):
            out = gdal.VectorTranslate(str(mask), str(COUNTRIES), format="GeoJSON", where=f"NAME = '{where}'")
            out = None
            ds = ogr.Open(str(mask))
            found = ds.GetLayer(0).GetFeatureCount()
            ds = None
            if found == 0:
                return None, {"skipped": True}
            g = c.path(f"mask-{where}{'-touched' if touched else ''}.gtx.tif")
            w = c.path(f"mask-{where}{'-touched' if touched else ''}.gdal.tif")
            gtx("raster-clip", ELEVATION, g, "--mask", mask, *(["--all-touched"] if touched else []))
            run_gdal("raster", "clip", {"input": str(ELEVATION), "output": str(w) + ".box.tif", "output_format": "GTiff", "like": str(mask), "only_bbox": True})
            box = gdal.Open(str(w) + ".box.tif")
            t = box.GetGeoTransform()
            bounds = [t[0], t[3] + t[5] * box.RasterYSize, t[0] + t[1] * box.RasterXSize, t[3]]
            box = None
            warp(ELEVATION, str(w), cutlineDSName=str(mask), outputBounds=bounds, xRes=t[1], yRes=-t[5],
                 warpOptions=["CUTLINE_ALL_TOUCHED=TRUE"] if touched else [])
            return compare_rasters(g, w)
        c.case("clip", f"mask: {where}", fn_mask)
        c.case("clip", f"mask, every cell touched: {where}", lambda mask=mask, where=where: fn_mask(mask, where, True))


def convert_cases(c):
    for name, src, args, kw in [
        ("float32 to int16", ALPS, ["--type", "int16"], {"outputType": gdal.GDT_Int16}),
        ("float32 to uint8, held within 0 to 255", ALPS, ["--type", "uint8"], {"outputType": gdal.GDT_Byte}),
        ("float32 to uint16", ALPS, ["--type", "uint16"], {"outputType": gdal.GDT_UInt16}),
        ("int16 to float64", ELEVATION, ["--type", "float64"], {"outputType": gdal.GDT_Float64}),
        ("int16 to int8", ELEVATION, ["--type", "int8"], {"outputType": gdal.GDT_Int8}),
        ("int16 to uint32", ELEVATION, ["--type", "uint32"], {"outputType": gdal.GDT_UInt32}),
        ("bands 3 and 1", RGB, ["--bands", "3,1"], {"bandList": [3, 1]}),
    ]:
        def fn(src=src, args=args, kw=kw, name=name):
            g = c.path(name.replace(" ", "_") + ".gtx.tif")
            w = c.path(name.replace(" ", "_") + ".gdal.tif")
            gtx("raster-convert", src, g, *args)
            translate(src, str(w), **kw)
            why, m = compare_rasters(g, w)
            if why is None or "nodata value" not in why:
                return why, m
            return moved_nodata(src, g, w, c.path(name.replace(" ", "_") + ".gdal-moved.tif"))
        c.case("convert", name, fn)
    c.raster("convert", "a new nodata value, which the cells with none take", ["raster-convert", UTM, "{out}", "--nodata", "-9999"],
             lambda w: warp(UTM, w, dstNodata=-9999))


def moved_nodata(src, g, w, moved, kept=True):
    """How G, gtx's raster from SRC, differs from W, GDAL's, where GDAL kept a nodata value the new
    type cannot hold: W's cells with none in SRC given gtx's nodata value, the type's lowest when it
    is signed and highest when not, unless they were not KEPT without one, and its values on that
    value moved off it, as gdalwarp moves them."""
    a, b, s = gdal.Open(str(g)), gdal.Open(str(w)), gdal.Open(str(src))
    nd_g, nd_w = a.GetRasterBand(1).GetNoDataValue(), b.GetRasterBand(1).GetNoDataValue()
    kind = np.dtype(gdal_array.GDALTypeCodeToNumericTypeCode(b.GetRasterBand(1).DataType))
    info = np.iinfo(kind)
    want = float(info.min if info.min < 0 else info.max)
    if nd_w is None or (info.min <= nd_w <= info.max and nd_w == math.floor(nd_w)) or nd_g != want:
        return f"gtx's nodata value is {nd_g}, GDAL's {nd_w}", {}
    out = gdal.GetDriverByName("GTiff").CreateCopy(str(moved), b)
    n = shifted = 0
    for i in range(1, b.RasterCount + 1):
        sb = s.GetRasterBand(i)
        none = missing(sb.ReadAsArray().astype(np.float64), sb.GetNoDataValue())
        if not kept:
            none[:] = False
        cells = b.GetRasterBand(i).ReadAsArray()
        on = ~none & (cells == want)
        cells[on] = want + 1 if want == info.min else want - 1
        cells[none] = want
        n, shifted = n + int(none.sum()), shifted + int(on.sum())
        ob = out.GetRasterBand(i)
        ob.WriteArray(cells)
        ob.SetNoDataValue(want)
    out = None
    why, m = compare_rasters(g, moved)
    m["moved"] = shifted
    if why:
        return why, m
    done = ([f"its {n:,} cells that had none given {nd_g:.10g}"] if n else []) + ([f"its {shifted:,} cells on {nd_g:.10g} moved by one"] if shifted else [])
    given = "with " + " and ".join(done) + ", every cell agrees" if done else "every cell agrees"
    return f"gtx's nodata value is {nd_g:.10g}, and GDAL's {nd_w:.10g}, which {kind.name} cannot hold; {given}", m


# --- Warping -----------------------------------------------------------------------------------

WORLD_MERCATOR = [-20037508.342789244, -20037508.342789244, 20037508.342789244, 20037508.342789244]


def warp_cases(c):
    for name, src, args, kw, tol in [
        ("the Alps to UTM 32N", ALPS, ["--to", "EPSG:32632"], {"dstSRS": "EPSG:32632"}, 0),
        ("the Alps to UTM 32N at 2 km, bilinear", ALPS, ["--to", "EPSG:32632", "--resolution", "2000", "--resampling", "bilinear"],
         {"dstSRS": "EPSG:32632", "xRes": 2000, "yRes": 2000, "resampleAlg": "bilinear"}, 0),
        ("the Alps in UTM back to degrees, cubic", UTM, ["--to", "EPSG:4326", "--resolution", "0.05", "--resampling", "cubic"],
         {"dstSRS": "EPSG:4326", "xRes": 0.05, "yRes": 0.05, "resampleAlg": "cubic"}, 0),
        ("the Earth to Equal Earth", ELEVATION, ["--to", "EPSG:8857"], {"dstSRS": "EPSG:8857"}, 0),
        ("the Earth to Equal Earth at 25 km, bilinear", ELEVATION, ["--to", "EPSG:8857", "--resolution", "25000", "--resampling", "bilinear"],
         {"dstSRS": "EPSG:8857", "xRes": 25000, "yRes": 25000, "resampleAlg": "bilinear"}, 0),
        ("the Earth to Equal Earth at 25 km, cubic", ELEVATION, ["--to", "EPSG:8857", "--resolution", "25000", "--resampling", "cubic"],
         {"dstSRS": "EPSG:8857", "xRes": 25000, "yRes": 25000, "resampleAlg": "cubic"}, 0),
        ("the Earth to Equal Earth at 50 km, average", ELEVATION, ["--to", "EPSG:8857", "--resolution", "50000", "--resampling", "average"],
         {"dstSRS": "EPSG:8857", "xRes": 50000, "yRes": 50000, "resampleAlg": "average"}, 0),
        ("the Earth to Web Mercator's square at 40 km", ELEVATION,
         ["--to", "EPSG:3857", "--resolution", "40000", "--bbox", ",".join(map(str, WORLD_MERCATOR))],
         {"dstSRS": "EPSG:3857", "xRes": 40000, "yRes": 40000, "outputBounds": WORLD_MERCATOR}, 0),
        ("the Earth to Web Mercator's square at 80 km, max", ELEVATION,
         ["--to", "EPSG:3857", "--resolution", "80000", "--bbox", ",".join(map(str, WORLD_MERCATOR)), "--resampling", "max"],
         {"dstSRS": "EPSG:3857", "xRes": 80000, "yRes": 80000, "outputBounds": WORLD_MERCATOR, "resampleAlg": "max"}, 0),
        ("Europe to LAEA Europe at 10 km, bilinear", ELEVATION,
         ["--to", "EPSG:3035", "--resolution", "10000", "--bbox", "2500000,1400000,7400000,5500000", "--resampling", "bilinear"],
         {"dstSRS": "EPSG:3035", "xRes": 10000, "yRes": 10000, "outputBounds": [2500000, 1400000, 7400000, 5500000], "resampleAlg": "bilinear"}, 0),
        ("the Arctic to polar stereographic at 25 km", ELEVATION,
         ["--to", "EPSG:3413", "--resolution", "25000", "--bbox", "-3850000,-5350000,3750000,5850000"],
         {"dstSRS": "EPSG:3413", "xRes": 25000, "yRes": 25000, "outputBounds": [-3850000, -5350000, 3750000, 5850000]}, 0),
        ("the Earth at half a degree, average", ELEVATION, ["--resolution", "0.5", "--resampling", "average"],
         {"xRes": 0.5, "yRes": 0.5, "resampleAlg": "average"}, 0),
        ("the Earth at a degree, mode", ELEVATION, ["--resolution", "1", "--resampling", "mode"], {"xRes": 1, "yRes": 1, "resampleAlg": "mode"}, 0),
        ("the Earth at a degree, min", ELEVATION, ["--resolution", "1", "--resampling", "min"], {"xRes": 1, "yRes": 1, "resampleAlg": "min"}, 0),
        ("the Earth at 0.3°, aligned", ELEVATION, ["--resolution", "0.3", "--align"], {"xRes": 0.3, "yRes": 0.3, "targetAlignedPixels": True}, 0),
        ("the Earth to 720 × 360, bilinear", ELEVATION, ["--width", "720", "--height", "360", "--resampling", "bilinear"],
         {"width": 720, "height": 360, "resampleAlg": "bilinear"}, 0),
        ("the Alps to Web Mercator as float32 with a new nodata", ALPS16,
         ["--to", "EPSG:3857", "--type", "float32", "--nodata", "-1"], {"dstSRS": "EPSG:3857", "outputType": gdal.GDT_Float32, "dstNodata": -1}, 0),
    ]:
        c.raster("warp", name, ["warp", src, "{out}", *args], lambda w, src=src, kw=kw: warp(src, w, **kw), tol)


# --- Terrain -----------------------------------------------------------------------------------

def terrain_cases(c):
    for src, label, scale in [(ALPS, "the Alps", None), (UTM, "the Alps in UTM", None), (ALPS16, "the Alps as int16", None),
                              (ELEVATION, "the Earth", None), (ELEVATION, "the Earth at a fixed scale", 111120)]:
        extra_g = ["--scale", str(scale)] if scale else []
        extra_w = {"scale": scale} if scale else {}
        for name, mode, args, kw in [
            ("hillshade", "hillshade", [], {}),
            ("hillshade with edges", "hillshade", ["--edges"], {"computeEdges": True}),
            ("hillshade, Zevenbergen-Thorne, z 2, sun at 200° and 30°", "hillshade",
             ["--gradient", "zevenbergen-thorne", "--z", "2", "--azimuth", "200", "--altitude", "30"],
             {"alg": "ZevenbergenThorne", "zFactor": 2, "azimuth": 200, "altitude": 30}),
            ("slope", "slope", [], {}),
            ("slope as a percent, with edges", "slope", ["--percent", "--edges"], {"slopeFormat": "percent", "computeEdges": True}),
            ("slope, Zevenbergen-Thorne", "slope", ["--gradient", "zevenbergen-thorne"], {"alg": "ZevenbergenThorne"}),
            ("aspect", "aspect", [], {}),
            ("aspect, trigonometric, 0 for flat, with edges", "aspect", ["--trigonometric", "--zero-for-flat", "--edges"],
             {"trigonometric": True, "zeroForFlat": True, "computeEdges": True}),
        ]:
            if mode == "aspect" and scale:
                continue
            gargs = [mode, src, "{out}", *args] + (extra_g if mode != "aspect" else [])
            wkw = kw | (extra_w if mode != "aspect" else {})
            if "zeroForFlat" in wkw:
                c.case("terrain", f"{label}: {name}", lambda src=src, gargs=gargs, wkw=wkw, name=name, label=label: zero_for_flat(c, f"{label}: {name}", src, gargs, wkw))
                continue
            c.raster("terrain", f"{label}: {name}", gargs, lambda w, src=src, mode=mode, wkw=wkw: gdal.DEMProcessing(w, str(src), mode, format="GTiff", **wkw))


def zero_for_flat(c, name, src, gargs, wkw):
    """How gtx's aspect with 0 for flat cells differs from gdaldem's, which has no nodata value then, so
    that the cells it cannot work out are 0 as well: those cells, -9999 in gtx's, are checked to be 0
    in GDAL's, and then taken as -9999."""
    stem = name.replace(" ", "_").replace("/", "_").replace(":", "")
    g, w, fixed = c.path(stem + ".gtx.tif"), c.path(stem + ".gdal.tif"), c.path(stem + ".gdal-marked.tif")
    gtx(*[str(g) if a == "{out}" else a for a in gargs])
    gdal.DEMProcessing(str(w), str(src), "aspect", format="GTiff", **wkw)
    a, b = gdal.Open(str(g)), gdal.Open(str(w))
    nd_g, nd_w = a.GetRasterBand(1).GetNoDataValue(), b.GetRasterBand(1).GetNoDataValue()
    if nd_w is not None or nd_g != -9999:
        return compare_rasters(g, w)
    mine, theirs = a.ReadAsArray(), b.ReadAsArray()
    none = mine == -9999
    if (theirs[none] != 0).any():
        return f"{int((theirs[none] != 0).sum()):,} cells with no value in gtx's have one other than 0 in GDAL's", {}
    out = gdal.GetDriverByName("GTiff").CreateCopy(str(fixed), b)
    theirs[none] = -9999
    out.GetRasterBand(1).WriteArray(theirs)
    out.GetRasterBand(1).SetNoDataValue(-9999)
    out = None
    why, m = compare_rasters(g, fixed)
    n = int(none.sum())
    lead = "gdaldem gives no nodata value" + (f", and its {n:,} cells with none are 0; with them -9999" if n else ", and every cell has a value")
    return f"{lead}, {why}" if why else f"{lead}, every cell agrees", m


# --- Contours and polygons ---------------------------------------------------------------------

def gdal_contours(src, out, interval=0.0, base=0.0, levels=(), index=True):
    ds = gdal.Open(str(src))
    band = ds.GetRasterBand(1)
    vec, layer = layer_of(out, "contour", ds.GetSpatialRef(), ogr.wkbLineString, "elev", ogr.OFTReal, index)
    nd = band.GetNoDataValue()
    gdal.ContourGenerate(band, interval, base, list(levels), 1 if nd is not None else 0, nd if nd is not None else 0, layer, 0, 1)
    vec = None


def contour_cases(c):
    for name, src, args, kw in [
        ("the Alps every 500 m", ALPS, ["--interval", "500"], {"interval": 500}),
        ("the Alps every 250 m from 125 m", ALPS, ["--interval", "250", "--base", "125"], {"interval": 250, "base": 125}),
        ("the Alps at 0, 1,000 and 2,500 m", ALPS, ["--levels", "0,1000,2500"], {"levels": [0, 1000, 2500]}),
        ("the Alps in UTM every 500 m, with no value at the edges", UTM, ["--interval", "500"], {"interval": 500}),
        ("the Earth every 1,000 m", ELEVATION, ["--interval", "1000"], {"interval": 1000}),
        ("the Earth at sea level and 4,000 m either side", ELEVATION, ["--levels", "-4000,0,4000"], {"levels": [-4000, 0, 4000]}),
    ]:
        def fn(src=src, args=args, kw=kw, name=name):
            g = c.path("contour.gtx.fgb")
            w = c.path("contour.gdal.fgb")
            gtx("contour", src, g, *args)
            gdal_contours(src, w, **kw)
            def traced():
                t = c.path("contour.gdal-traced.fgb")
                gdal_contours(src, t, index=False, **kw)
                return features(t, "elev")
            return compare_features(features(g, "elev"), features(w, "elev"), length, traced)
        c.case("contour", name, fn)


def polygonize_cases(c):
    classes = c.work / "earth-classes.tif"
    gtx("reclassify", ELEVATION, classes, "--mapping", "[-inf,-4000)=1;[-4000,-200)=2;[-200,0)=3;[0,500)=4;[500,2000)=5;[2000,inf]=6", "--type", "uint8")
    for name, src, eight in [("the Alps' classes", CLASSES, False), ("the Alps' classes, corners joined", CLASSES, True),
                             ("the Earth's classes", classes, False), ("the Earth's classes, corners joined", classes, True),
                             ("land and sea, 1-bit", FIX / "land.tif", False)]:
        def fn(src=src, eight=eight):
            g = c.path("poly.gtx.fgb")
            w = c.path("poly.gdal.fgb")
            gtx("polygonize", src, g, *(["--eight"] if eight else []))
            def gdal_polygons(out, index=True):
                ds = gdal.Open(str(src))
                band = ds.GetRasterBand(1)
                vec, layer = layer_of(out, "poly", ds.GetSpatialRef(), ogr.wkbPolygon, "value", ogr.OFTInteger, index)
                gdal.Polygonize(band, band.GetMaskBand(), layer, 1, ["8CONNECTED=8"] if eight else [])
                vec = None
                return features(out, "value")
            return compare_features(features(g, "value"), gdal_polygons(w), ring_area,
                                    lambda: gdal_polygons(c.path("poly.gdal-traced.fgb"), index=False))
        c.case("polygonize", name, fn)


# --- Zonal statistics and sampling -------------------------------------------------------------

STATS = ["count", "sum", "mean", "min", "max", "stdev", "mode"]


def zonal_cases(c):
    for name, zones, src in [("the countries on the Earth", COUNTRIES, ELEVATION), ("the zones on the Alps as int16", FIX / "zones.geojson", ALPS16),
                             ("the zones on the Alps as float32", FIX / "zones.geojson", ALPS), ("the lakes on the Earth", NE / "lakes.geojson", ELEVATION)]:
        for touched in [False, True]:
            def fn(zones=zones, src=src, touched=touched):
                g = c.path("zonal.gtx.csv")
                w = c.path("zonal.gdal.csv")
                gtx("zonal-stats", zones, g, "--raster", src, "--stats", ",".join(STATS), *(["--all-touched"] if touched else []))
                run_gdal("raster", "zonal-stats", {"input": str(src), "zones": str(zones), "output": str(w), "stat": STATS,
                                                   "pixels": "all-touched" if touched else "default", "output_format": "CSV", "overwrite": True})
                got = read_csv(g)
                want = read_csv(w)
                if len(got) != len(want):
                    return f"gtx has {len(got)} rows and GDAL {len(want)}", {}
                diffs = []
                for i, (a, b) in enumerate(zip(got, want)):
                    for s in STATS:
                        x, y = num(a.get(s)), num(b.get(s))
                        if s == "count" and y is not None and x is None:
                            x = 0.0
                        if s in ("mean", "min", "max", "stdev", "mode") and (y is None or y != y) and x is None:
                            continue
                        if x is None or y is None:
                            if not (x is None and y is None):
                                diffs.append((i, s, x, y))
                            continue
                        if abs(x - y) > 1e-9 * max(1.0, abs(y)):
                            diffs.append((i, s, x, y))
                m = {"features": len(got), "values": len(got) * len(STATS), "differ": len(diffs)}
                if diffs:
                    i, s, x, y = diffs[0]
                    label = got[i].get("NAME") or got[i].get("name") or f"row {i + 1}"
                    m["examples"] = [(got[i].get("NAME") or got[i].get("name") or i, s, x, y) for i, s, x, y in diffs[:20]]
                    return f"{len(diffs)} of {m['values']:,} values differ: {label}'s {s} is {x} in gtx's and {y} in GDAL's", m
                return None, m
            c.case("zonal", f"{name}{', every cell touched' if touched else ''}", fn)


def read_csv(path):
    import csv
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except ValueError:
        return None


def sample_cases(c):
    alps_points = c.work / "alps-points.geojson"
    rng = np.random.default_rng(7)
    pts = [[float(x), float(y)] for x, y in zip(rng.uniform(6, 12, 400), rng.uniform(44, 48, 400))]
    # On cells' edges and corners, and on the raster's edges.
    pts += [[6 + k / 30, 44 + k / 45] for k in range(0, 180, 7)] + [[6.0, 48.0], [12.0, 44.0], [9.0, 48.0], [6.0, 46.0]]
    alps_points.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": i}, "geometry": {"type": "Point", "coordinates": p}} for i, p in enumerate(pts)]}))
    # In UTM, over the whole grid, where the cells at the edges have no value.
    utm_points = c.work / "alps-utm-points.fgb"
    u = gdal.Open(str(UTM))
    t = u.GetGeoTransform()
    vec, layer = layer_of(utm_points, "points", u.GetSpatialRef(), ogr.wkbPoint, "n", ogr.OFTInteger)
    for i, (px, py) in enumerate(zip(rng.uniform(0, u.RasterXSize, 600), rng.uniform(0, u.RasterYSize, 600))):
        f = ogr.Feature(layer.GetLayerDefn())
        f.SetField("id", i)
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT ({t[0] + px * t[1]} {t[3] + py * t[5]})"))
        layer.CreateFeature(f)
    vec = None
    for name, points, src, bilinear in [("the places on the Earth", NE / "places.geojson", ELEVATION, False),
                                        ("the places on the Earth, bilinear", NE / "places.geojson", ELEVATION, True),
                                        ("points on the Alps", alps_points, ALPS, False),
                                        ("points on the Alps, bilinear", alps_points, ALPS, True),
                                        ("points on the Alps in three bands", alps_points, RGB, False),
                                        ("points on the Alps in UTM, bilinear, beside cells with no value", utm_points, UTM, True)]:
        def fn(points=points, src=src, bilinear=bilinear):
            g = c.path("sample.gtx.fgb")
            gtx("sample", points, g, "--raster", src, *(["--bilinear"] if bilinear else []))
            ds = gdal.Open(str(src))
            t = ds.GetGeoTransform()
            inv = gdal.InvGeoTransform(t)
            vds = ogr.Open(str(g))
            layer = vds.GetLayer(0)
            defn = layer.GetLayerDefn()
            names = [ds.GetRasterBand(b).GetDescription() or f"band_{b}" for b in range(1, ds.RasterCount + 1)]
            fields = [defn.GetFieldIndex(n) for n in names]
            if any(i < 0 for i in fields):
                have = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
                fields = list(range(len(have) - ds.RasterCount, len(have)))
            arrays = [ds.GetRasterBand(b).ReadAsArray().astype(np.float64) for b in range(1, ds.RasterCount + 1)]
            nodata = [ds.GetRasterBand(b).GetNoDataValue() for b in range(1, ds.RasterCount + 1)]
            n, diffs = 0, []
            for f in layer:
                p = f.GetGeometryRef()
                x, y = p.GetX(), p.GetY()
                px, py = gdal.ApplyGeoTransform(inv, x, y)
                for b in range(ds.RasterCount):
                    got = f.GetField(fields[b])
                    if bilinear:
                        try:
                            want = ds.GetRasterBand(b + 1).InterpolateAtPoint(px, py, gdal.GRIORA_Bilinear)
                        except RuntimeError:
                            want = None
                        if want is not None and nodata[b] is not None and want == nodata[b]:
                            want = None
                    else:
                        col, row = math.floor(px), math.floor(py)
                        inside = 0 <= col < ds.RasterXSize and 0 <= row < ds.RasterYSize
                        want = arrays[b][row, col] if inside else None
                        if want is not None and (math.isnan(want) or (nodata[b] is not None and want == nodata[b])):
                            want = None
                    n += 1
                    if (got is None) != (want is None) or (got is not None and abs(got - want) > 1e-6 * max(1.0, abs(want))):
                        diffs.append((f.GetFID(), b + 1, got, want))
            m = {"values": n, "differ": len(diffs), "examples": diffs[:20]}
            if diffs:
                fid, b, got, want = diffs[0]
                return f"{len(diffs)} of {n:,} values differ: feature {fid}'s band {b} is {got} in gtx's and {want} in GDAL's", m
            return None, m
        c.case("sample", name, fn)


# --- Calculating, reclassifying and rasterizing -------------------------------------------------

def calc_cases(c):
    for name, gargs, inputs, expr, extra in [
        ("a sum and a product", ["--expr", "A * 2 + 1"], {"A": ALPS}, "A * 2 + 1", {}),
        ("a square root of the size", ["--expr", "sqrt(abs(A))"], {"A": ALPS}, "sqrt(abs(A))", {}),
        ("the difference of two rasters", ["--expr", "A - B", "--with", str(ALPS16)], {"A": ALPS, "B": ALPS16}, "A - B", {}),
        ("the land alone, as int16", ["--expr", "if(A > 0, A, null)", "--type", "int16", "--nodata", "-32768"], {"A": ELEVATION},
         "A > 0 ? A : -32768", {"output_data_type": "Int16", "nodata": -32768}),
    ]:
        def gd(w, inputs=inputs, expr=expr, extra=extra):
            kw = {"input": [f"{k}={v}" for k, v in inputs.items()], "output": w, "calc": [expr], "output_format": "GTiff"}
            kw.setdefault("output_data_type", "Float32")
            kw.update(extra)
            if "nodata" not in extra:
                kw["nodata"] = "nan"
            run_gdal("raster", "calc", kw)
        c.raster("calc", f"calc: {name}", ["raster-calc", inputs["A"], "{out}", *gargs], gd, meta=False)
    # GDAL's mapping, where it is not gtx's: GDAL's NO_DATA is the nodata value, so no range may
    # take it in, where gtx's is the cells with none, whatever range takes in their value.
    for name, src, mapping, gtype, gmapping in [
        ("heights in four classes", ALPS, "[-inf,0)=1;[0,500)=2;[500,1500)=3;[1500,inf]=4", None, None),
        ("the Earth's depths and heights, as uint8", ELEVATION, "[-inf,-4000)=1;[-4000,-200)=2;[-200,0)=3;[0,500)=4;[500,2000)=5;[2000,inf]=6", "uint8", None),
        ("a value alone and the rest kept", ALPS16, "0=-1;[1000,2000]=1000;DEFAULT=PASS_THROUGH", None, None),
        ("the rest given a value, and the cells with none another", UTM, "(-inf,1000)=1;NO_DATA=0;DEFAULT=2", "uint8",
         "(-32768,1000)=1;NO_DATA=0;DEFAULT=2"),
    ]:
        gd_kw = {"mapping": gmapping or mapping}
        if gtype:
            gd_kw["output_data_type"] = {"uint8": "UInt8"}[gtype]
        case = f"reclassify: {name}"
        c.raster("calc", case, ["reclassify", src, "{out}", "--mapping", mapping] + (["--type", gtype] if gtype else []),
                 lambda w, src=src, gd_kw=gd_kw: run_gdal("raster", "reclassify", {"input": str(src), "output": w, "output_format": "GTiff", **gd_kw}),
                 then=lambda g, w, why, m, src=src, case=case, kept="NO_DATA" not in mapping: (
                     moved_nodata(src, g, w, c.path(case.replace(" ", "_").replace(":", "") + ".gdal-moved.tif"), kept)
                     if "nodata value" in why else (why, m)))


def rasterize_cases(c):
    rivers = NE / "rivers.geojson"
    places = NE / "places.geojson"
    for name, src, gargs, kw in [
        ("the countries by a field at half a degree", COUNTRIES, ["--resolution", "0.5", "--field", "MAPCOLOR9", "--type", "int16"],
         {"attribute": "MAPCOLOR9", "xRes": 0.5, "yRes": 0.5, "outputType": gdal.GDT_Int16}),
        ("the countries, every cell touched", COUNTRIES, ["--resolution", "0.5", "--field", "MAPCOLOR9", "--type", "int16", "--all-touched"],
         {"attribute": "MAPCOLOR9", "xRes": 0.5, "yRes": 0.5, "outputType": gdal.GDT_Int16, "allTouched": True}),
        ("the countries on the world's grid, aligned", COUNTRIES, ["--resolution", "0.3", "--align", "--value", "7", "--type", "uint8"],
         {"burnValues": [7], "xRes": 0.3, "yRes": 0.3, "targetAlignedPixels": True, "outputType": gdal.GDT_Byte}),
        ("the rivers at a quarter of a degree", rivers, ["--resolution", "0.25", "--type", "uint8"],
         {"burnValues": [1], "xRes": 0.25, "yRes": 0.25, "outputType": gdal.GDT_Byte}),
        ("the rivers, every cell touched", rivers, ["--resolution", "0.25", "--type", "uint8", "--all-touched"],
         {"burnValues": [1], "xRes": 0.25, "yRes": 0.25, "outputType": gdal.GDT_Byte, "allTouched": True}),
        ("the places at a degree, in a box, with a nodata value", places,
         ["--resolution", "1", "--bbox", "-180,-90,180,90", "--field", "scalerank", "--init", "-1", "--nodata", "-1", "--type", "int16"],
         {"attribute": "scalerank", "xRes": 1, "yRes": 1, "outputBounds": [-180, -90, 180, 90], "initValues": [-1], "noData": -1, "outputType": gdal.GDT_Int16}),
    ]:
        c.raster("rasterize", name, ["rasterize", src, "{out}", *gargs],
                 lambda w, src=src, kw=kw: gdal.Rasterize(w, str(src), format="GTiff", **({"initValues": [0]} | kw)),
                 then=lambda g, w, why, m, kw=kw, name=name: unasked_nodata(c, name, g, w, why, m) if "noData" not in kw else (why, m))


def unasked_nodata(c, name, g, w, why, m):
    """How G differs from W, gdal_rasterize's, where GDAL gave W a nodata value of 0 it was not asked
    for: W with none."""
    if why != "gtx's nodata value is None, GDAL's 0.0":
        return why, m
    bare = c.path(name.replace(" ", "_").replace(",", "").replace("'", "") + ".gdal-bare.tif")
    gdal.Translate(str(bare), str(w), format="GTiff")
    ds = gdal.Open(str(bare), gdal.GA_Update)
    for i in range(1, ds.RasterCount + 1):
        ds.GetRasterBand(i).DeleteNoDataValue()
    ds = None
    why2, m2 = compare_rasters(g, bare)
    lead = "gdal_rasterize gives the raster a nodata value of 0, not asked for"
    return (f"{lead}; without it, {why2}" if why2 else f"{lead}; without it, every cell agrees"), m2


# --- The report --------------------------------------------------------------------------------

def report(data, meta, results):
    rows = []
    sections = []
    passed = True
    for key, title in FAMILIES.items():
        cases = results[key]
        if not cases:
            continue
        agree = sum(x["agree"] for x in cases)
        explained = sum(1 for x in cases if not x["agree"] and x["cause"])
        ok = agree + explained == len(cases)
        passed &= ok
        rows.append(f"<tr class='{'' if ok else 'bad'}'><td>{html.escape(title)}</td><td class='n'>{len(cases)}</td><td class='n'>{agree}</td>"
                    f"<td class='n'>{explained}</td><td class='n'>{sum(x['seconds'] for x in cases):.1f}</td></tr>")
        items = []
        for x in cases:
            mark = "agree" if x["agree"] else (f"explained: {x['cause']}" if x["cause"] else "<b>differs</b>")
            m = x["measures"]
            detail = html.escape(x["why"] or "")
            if x["agree"]:
                if "with_value" in m:
                    detail = f"{m['with_value']:,} cells with a value, of {m['cells']:,}" + (f"; within {m['max_difference']:.3g}" if m.get("max_difference") else "")
                elif "features" in m and "gdal_features" in m:
                    detail = f"{m['features']:,} features, point for point"
                elif "values" in m:
                    detail = f"{m['values']:,} values"
                if m.get("overviews"):
                    detail += f"; {m['overviews']} overviews"
            items.append(f"<tr class='{'' if x['agree'] or x['cause'] else 'bad'}'><td class='wrap'>{html.escape(x['name'])}</td>"
                         f"<td class='wrap'>{mark}</td><td class='wrap'>{detail}</td><td class='n'>{x['seconds']:.2f}</td></tr>")
        sections.append(f"<h2>{html.escape(title)}</h2><table><thead><tr><th>Case</th><th>Verdict</th><th>Detail</th><th>Seconds</th></tr></thead>"
                        f"<tbody>{''.join(items)}</tbody></table>")
    causes = "".join(f"<li><b>{html.escape(c['title'])}.</b> {html.escape(c['text'])}</li>" for c in CAUSES)
    total = sum(len(v) for v in results.values())
    agree = sum(x["agree"] for v in results.values() for x in v)
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Rasters against GDAL</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 80rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
h2 {{ font-size: 1.15rem; margin-top: 2rem; }}
p.meta {{ color: #59636e; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; white-space: nowrap; vertical-align: top; }}
th {{ font-weight: 600; background: #f6f8fa; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
td.wrap {{ white-space: normal; }}
tr.bad td {{ color: #cf222e; }}
li {{ margin-bottom: .5rem; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
</style></head><body>
<h1>Rasters against GDAL</h1>
<p class="meta">build/gtx · GDAL {html.escape(meta['gdal'])} · {html.escape(meta['at'])}</p>
<p class="verdict">{agree} of {total} cases agree with GDAL, and the bar, every case agreeing or its difference explained, is <b>{'met' if passed else 'not met'}</b>.</p>
<table><thead><tr><th>Family</th><th>Cases</th><th>Agree</th><th>Explained</th><th>Seconds</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<p>A raster agrees when its grid, CRS, cell type, nodata value and every cell are GDAL's, or within a tolerance its case gives the reason
for; a layer agrees when it has GDAL's features, with the same values and points, in the same order. The inputs are the Alps fixtures in
tests/fixtures/raster/, the Earth's elevation the app is built with, at 10 minutes of arc, and Natural Earth's layers in tests/fixtures/ne/.</p>
<h2>What the differences are</h2>
<ul>{causes or '<li>There are none to explain.</li>'}</ul>
{''.join(sections)}
</body></html>
"""
    (data / "index.html").write_text(page)
    return passed


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=str(ROOT / "build" / "raster-check"), help="where the results go")
    ap.add_argument("-k", default="", help="only the cases whose family and name hold TEXT")
    args = ap.parse_args()
    if not GTX.exists():
        sys.exit(f"raster: there is no {GTX}; build it with `blood build gtx.main -o build/gtx`")
    if tuple(int(x) for x in gdal.__version__.split(".")[:2]) < (3, 13):
        sys.exit(f"raster: GDAL {gdal.__version__} is too old; this needs 3.13")
    data = pathlib.Path(args.data)
    work = data / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    c = Cases(work, args.k)
    for fam in [read_cases, cog_cases, clip_cases, convert_cases, warp_cases, terrain_cases, contour_cases, polygonize_cases,
                zonal_cases, sample_cases, calc_cases, rasterize_cases]:
        fam(c)
    meta = {"gdal": gdal.__version__, "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    (data / "results.json").write_text(json.dumps({"meta": meta, "families": c.results}, indent=1, default=str) + "\n")
    passed = report(data, meta, c.results)
    total = sum(len(v) for v in c.results.values())
    agree = sum(x["agree"] for v in c.results.values() for x in v)
    print(f"raster: {agree} of {total} cases agree; wrote {data / 'index.html'}", file=sys.stderr)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
