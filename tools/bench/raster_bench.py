"""Time gtx's raster operations against GDAL's, on the Earth's elevation and on ETOPO 2022.

D19 asks that gtx at 1.0 be as fast as GDAL or faster on every job of the benchmark suite, with
peak memory no more than twice GDAL's; until then, a job may take no more than twice GDAL's time.
Each job is run by both tools, alternately, after a run of each that is not timed; the medians of
the timed runs are compared, with the peak memory of each. A tool whose first run takes more than
a minute is timed by that run alone. Both are timed as processes, with their defaults, as they are
run at the command line: one thread each, and GDAL's cache as it comes. gdalwarp is run with
`-ovr NONE`, so that it warps from the full cells, as gtx does, and not from an overview of the
input that is nearer the output's cell size.

Both write what gtx writes. A raster is a COG, DEFLATE-compressed with a predictor, in tiles of
512 cells, with its overviews averaged; a layer is FlatGeobuf, with its index; zonal statistics
keep each zone's geometry and fields, as gtx keeps them. Each output is read back and compared to
the other: a raster's grid, cell type and cells; a layer's features, with their total length or
area, or their values, feature by feature; and the statistics a read gives. tools/oracle/raster.py
checks every cell and point, and says why where they differ; here a job says how many differ, and
fails only when the outputs are not the same shape.

The inputs are the Earth's elevation the app is built with (assets/earth/elevation.tif, at 10
minutes of arc: 2.3 million cells of int16); ETOPO 2022's surface heights it is averaged from (at
60 seconds of arc: 233 million cells of float32, 466 MB, which tools/earth/make_earth.py fetches
into build/earth-cache/, and which is fetched there the first time if it is not); Europe, cut from
ETOPO by gdal_translate; the Earth's heights in six classes, by `gdal raster reclassify`; and
Natural Earth's countries and places at 1:10m, as tools/bench/bench.py writes them into DATA/in/.
The results go to DATA/raster/results.json and DATA/raster/index.html. The status is 1 when a job
takes more than twice GDAL's time, or its outputs are not the same shape.

Usage: python tools/bench/raster_bench.py [--runs N] [-k TEXT] [--gdal DIR] [--gtx PATH] [--data DIR] [--etopo PATH]

Needs build/gtx, and GDAL 3.12 or later (for `gdal raster zonal-stats`), with its Python bindings
and numpy, as conda-forge's gdal has them:

  micromamba create -p /tmp/gdal -c conda-forge gdal
  /tmp/gdal/bin/python3 tools/bench/raster_bench.py --gdal /tmp/gdal/bin
"""

import argparse
import datetime
import html
import json
import math
import pathlib
import platform
import shutil
import statistics
import subprocess
import sys

import numpy as np
from osgeo import gdal, ogr

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "earth"))
import bench  # noqa: E402
import make_earth  # noqa: E402

gdal.UseExceptions()
ogr.UseExceptions()

ROOT = bench.ROOT
ELEVATION = ROOT / "assets" / "earth" / "elevation.tif"
ETOPO = ROOT / "build" / "earth-cache" / make_earth.ETOPO.split("/")[-1]

# Europe, cut from ETOPO: west, north, east and south, in degrees.
EUROPE = [-25, 72, 45, 34]

# The Earth's heights in six classes: the deep sea, the sea, the shelf, the lowlands, the hills
# and the mountains.
CLASSES = "[-inf,-4000)=1;[-4000,-200)=2;[-200,0)=3;[0,500)=4;[500,2000)=5;[2000,inf]=6"

# How GDAL's programs write what gtx writes: a COG, DEFLATE-compressed with a predictor, in tiles
# of 512 cells, with its overviews averaged.
COG = ["-of", "COG", "-co", "COMPRESS=DEFLATE", "-co", "PREDICTOR=YES", "-co", "BLOCKSIZE=512", "-co", "RESAMPLING=AVERAGE"]
# The same, for the `gdal` program's commands.
COG2 = ["--of", "COG", "--co", "COMPRESS=DEFLATE", "--co", "PREDICTOR=YES", "--co", "BLOCKSIZE=512", "--co", "RESAMPLING=AVERAGE"]

STATS = "count,sum,mean,min,max"

# The programs, found once in main().
GDAL = {}

# A first run longer than this is the only one timed.
SLOW_S = 60.0


def inputs_of(data, etopo):
    """What each job reads, and what it holds."""
    d = data / "raster" / "in"
    return {
        "earth": (ELEVATION, "the Earth at 10′: 2,160 × 1,080 cells of int16"),
        "europe": (d / "europe.tif", "Europe from ETOPO at 1′: 4,200 × 2,280 cells of float32"),
        "etopo": (etopo, "ETOPO 2022 at 1′: 21,600 × 10,800 cells of float32"),
        "classes": (d / "classes.tif", "the Earth at 10′ in six classes: uint8"),
        "countries": (data / "in" / "countries.fgb", bench.LAYERS["countries"][1]),
        "places": (data / "in" / "places.fgb", bench.LAYERS["places"][1]),
    }


def jobs(i, fields):
    """Each job: its name, the inputs it reads, gtx's arguments, GDAL's commands, what it writes,
    and how the outputs are compared. `{out}` is where each writes; FIELDS are the countries'."""
    p = {k: str(v[0]) for k, v in i.items()}
    g = GDAL
    keep = [a for f in fields for a in ["--include-field", f]]
    zonal = lambda src: (
        f"zonal-stats: the countries on {src[0]}", [src[1], "countries"],
        ["zonal-stats", p["countries"], "{out}", "--raster", p[src[1]], "--stats", STATS],
        [[g["gdal"], "raster", "zonal-stats", "--quiet", "-i", p[src[1]], "--zones", p["countries"], "-o", "{out}", "--of", "FlatGeobuf",
          "--stat", STATS, "--include-geom", *keep]],
        "fgb", {"key": "NE_ID", "values": [(s, s) for s in STATS.split(",")]})
    stats = lambda src: (
        f"raster-info: {src[0]}'s statistics", [src[1]], ["raster-info", p[src[1]], "--json"],
        [[g["gdalinfo"], "-json", "-stats", "--config", "GDAL_PAM_ENABLED", "NO", p[src[1]]]], None, {"stats": True})
    shade = lambda src, mode, extra=(), gextra=(): (
        f"{mode}: {src[0]}", [src[1]], [mode, p[src[1]], "{out}", *extra],
        [[g["gdaldem"], mode, "-q", *COG, *gextra, p[src[1]], "{out}"]], "tif", {})
    return [
        stats(("the Earth", "earth")),
        ("raster-convert: the Earth to float32", ["earth"], ["raster-convert", p["earth"], "{out}", "--type", "float32"],
         [[g["gdal_translate"], "-q", *COG, "-ot", "Float32", p["earth"], "{out}"]], "tif", {}),
        ("raster-clip: the Earth by the countries, every cell touched", ["earth", "countries"],
         ["raster-clip", p["earth"], "{out}", "--mask", p["countries"], "--all-touched"],
         [[g["gdal"], "raster", "clip", "--quiet", "-i", p["earth"], "-o", "{out}", *COG2, "--like", p["countries"], "--allow-bbox-outside-source"]], "tif", {}),
        ("warp: the Earth to Equal Earth", ["earth"], ["warp", p["earth"], "{out}", "--to", "EPSG:8857"],
         [[g["gdalwarp"], "-q", "-ovr", "NONE", *COG, "-t_srs", "EPSG:8857", p["earth"], "{out}"]], "tif", {}),
        ("warp: the Earth to Equal Earth at 25 km, bilinear", ["earth"],
         ["warp", p["earth"], "{out}", "--to", "EPSG:8857", "--resolution", "25000", "--resampling", "bilinear"],
         [[g["gdalwarp"], "-q", "-ovr", "NONE", *COG, "-t_srs", "EPSG:8857", "-tr", "25000", "25000", "-r", "bilinear", p["earth"], "{out}"]], "tif", {}),
        ("warp: the Earth to half a degree, average", ["earth"], ["warp", p["earth"], "{out}", "--resolution", "0.5", "--resampling", "average"],
         [[g["gdalwarp"], "-q", "-ovr", "NONE", *COG, "-tr", "0.5", "0.5", "-r", "average", p["earth"], "{out}"]], "tif", {}),
        shade(("the Earth", "earth"), "hillshade"),
        shade(("the Earth", "earth"), "slope"),
        shade(("the Earth", "earth"), "aspect"),
        ("contour: the Earth every 500 m", ["earth"], ["contour", p["earth"], "{out}", "--interval", "500"],
         [[g["gdal_contour"], "-q", "-i", "500", "-a", "elev", "-f", "FlatGeobuf", p["earth"], "{out}"]], "fgb", {"measure": "length"}),
        ("polygonize: the Earth's classes", ["classes"], ["polygonize", p["classes"], "{out}"],
         [[g["gdal"], "raster", "polygonize", "--quiet", "-i", p["classes"], "-o", "{out}", "--of", "FlatGeobuf", "--attribute-name", "value"]],
         "fgb", {"measure": "area"}),
        zonal(("the Earth", "earth")),
        ("sample: the Earth at the places", ["earth", "places"], ["sample", p["places"], "{out}", "--raster", p["earth"]],
         [[g["gdal"], "raster", "pixel-info", "-i", p["earth"], "--position-dataset", p["places"], "-o", "{out}", "--of", "FlatGeobuf"]],
         "fgb", {"key": "NE_ID", "values": [("elevation", "band_1_raw_value")]}),
        ("raster-calc: the Earth, doubled and 1 added", ["earth"], ["raster-calc", p["earth"], "{out}", "--expr", "A * 2 + 1"],
         [[g["gdal"], "raster", "calc", "--quiet", "-i", f"A={p['earth']}", "-o", "{out}", *COG2, "--calc", "A * 2 + 1", "--ot", "Float32", "--nodata", "nan"]],
         "tif", {"meta": False}),
        ("reclassify: the Earth in six classes", ["earth"], ["reclassify", p["earth"], "{out}", "--mapping", CLASSES, "--type", "uint8"],
         [[g["gdal"], "raster", "reclassify", "--quiet", "-i", p["earth"], "-o", "{out}", *COG2, "-m", CLASSES, "--ot", "UInt8"]], "tif", {}),
        ("rasterize: the countries at 0.1°, by a field", ["countries"],
         ["rasterize", p["countries"], "{out}", "--resolution", "0.1", "--field", "MAPCOLOR9", "--type", "int16"],
         [[g["gdal"], "vector", "rasterize", "--quiet", "-i", p["countries"], "-o", "{out}", *COG2, "--resolution", "0.1,0.1", "-a", "MAPCOLOR9",
           "--ot", "Int16", "--init", "0"]], "tif", {"nodata": False}),
        ("warp: Europe to LAEA Europe at 1 km, bilinear", ["europe"],
         ["warp", p["europe"], "{out}", "--to", "EPSG:3035", "--resolution", "1000", "--resampling", "bilinear"],
         [[g["gdalwarp"], "-q", "-ovr", "NONE", *COG, "-t_srs", "EPSG:3035", "-tr", "1000", "1000", "-r", "bilinear", p["europe"], "{out}"]], "tif", {}),
        shade(("Europe", "europe"), "hillshade"),
        shade(("Europe", "europe"), "slope"),
        ("contour: Europe every 250 m", ["europe"], ["contour", p["europe"], "{out}", "--interval", "250"],
         [[g["gdal_contour"], "-q", "-i", "250", "-a", "elev", "-f", "FlatGeobuf", p["europe"], "{out}"]], "fgb", {"measure": "length"}),
        zonal(("Europe", "europe")),
        stats(("ETOPO", "etopo")),
        ("raster-convert: ETOPO to int16", ["etopo"], ["raster-convert", p["etopo"], "{out}", "--type", "int16"],
         [[g["gdal_translate"], "-q", *COG, "-ot", "Int16", p["etopo"], "{out}"]], "tif", {}),
        ("warp: ETOPO to 10′, average", ["etopo"], ["warp", p["etopo"], "{out}", "--resolution", make_earth.ELEVATION_CELL, "--resampling", "average"],
         [[g["gdalwarp"], "-q", "-ovr", "NONE", *COG, "-tr", make_earth.ELEVATION_CELL, make_earth.ELEVATION_CELL, "-r", "average", p["etopo"], "{out}"]], "tif", {}),
        shade(("ETOPO", "etopo"), "hillshade"),
        ("contour: ETOPO every 1,000 m", ["etopo"], ["contour", p["etopo"], "{out}", "--interval", "1000"],
         [[g["gdal_contour"], "-q", "-i", "1000", "-a", "elev", "-f", "FlatGeobuf", p["etopo"], "{out}"]], "fgb", {"measure": "length"}),
        zonal(("ETOPO", "etopo")),
    ]


def prepare(data, inp, etopo):
    """ETOPO, fetched the first time, and Europe and the classes, as GDAL writes them."""
    if not etopo.exists():
        etopo.parent.mkdir(parents=True, exist_ok=True)
        make_earth.fetch(make_earth.ETOPO, etopo, make_earth.ETOPO_SHA256, False)
    d = data / "raster" / "in"
    d.mkdir(parents=True, exist_ok=True)
    europe = d / "europe.tif"
    if not europe.exists():
        subprocess.run([GDAL["gdal_translate"], "-q", *COG, "-projwin", *map(str, EUROPE), str(etopo), str(europe)], check=True)
    classes = d / "classes.tif"
    if not classes.exists():
        subprocess.run([GDAL["gdal"], "raster", "reclassify", "--quiet", "-i", str(ELEVATION), "-o", str(classes), *COG2,
                        "-m", CLASSES, "--ot", "UInt8"], check=True)


def clear(path):
    p = pathlib.Path(path)
    if p.is_dir():
        shutil.rmtree(p)
    elif p.exists():
        p.unlink()


def time_jobs(cmds, runs):
    """The median wall times of running each tool's commands, one after another, and their peak
    memory: the tools run alternately, after a run of each that is not timed, unless it is slower
    than SLOW_S, and then it is the only one."""
    times = {k: [] for k in cmds}
    peaks = {k: 0 for k in cmds}
    done = set()
    for i in range(runs + 1):
        for k, (cs, out) in cmds.items():
            if k in done:
                continue
            if out:
                clear(out)
            s = 0.0
            for c in cs:
                t, rss = bench.timed(c)
                s += t
                peaks[k] = max(peaks[k], rss)
            if i > 0 or s > SLOW_S:
                times[k].append(s)
            if i == 0 and s > SLOW_S:
                done.add(k)
    return {k: statistics.median(v) for k, v in times.items()}, peaks


# --- Comparing what the tools make -------------------------------------------------------------

def same_number(a, b, rel=1e-9):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    return abs(a - b) <= rel * max(1.0, abs(b))


def compare_rasters(g, w, how):
    """How raster G differs from W, in words, or None; and a note on the cells that differ."""
    a, b = gdal.Open(str(g)), gdal.Open(str(w))
    if (a.RasterXSize, a.RasterYSize, a.RasterCount) != (b.RasterXSize, b.RasterYSize, b.RasterCount):
        return f"gtx's is {a.RasterXSize} × {a.RasterYSize} cells in {a.RasterCount} bands, and GDAL's {b.RasterXSize} × {b.RasterYSize} in {b.RasterCount}", None
    ta, tb = a.GetGeoTransform(), b.GetGeoTransform()
    if any(abs(x - y) > 1e-9 * max(1.0, abs(y)) for x, y in zip(ta, tb)):
        return f"gtx's grid is {ta}, and GDAL's {tb}", None
    notes = []
    cells, differ, most = 0, 0, 0.0
    for k in range(1, a.RasterCount + 1):
        ba, bb = a.GetRasterBand(k), b.GetRasterBand(k)
        if ba.DataType != bb.DataType:
            return f"gtx's cells are {gdal.GetDataTypeName(ba.DataType)}, and GDAL's {gdal.GetDataTypeName(bb.DataType)}", None
        na, nb = ba.GetNoDataValue(), bb.GetNoDataValue()
        if not how.get("nodata", True):
            # A nodata value one tool gives unasked: the cells are compared as they are.
            if not same_number(na, nb):
                notes.append(f"gtx's nodata value is {na}, and GDAL's {nb}, not asked for; the cells are compared as they are")
            na = nb = None
        elif not same_number(na, nb):
            notes.append(f"gtx's nodata value is {na}, and GDAL's {nb}")
        oa, ob = ba.GetOverviewCount(), bb.GetOverviewCount()
        if oa != ob:
            return f"gtx wrote {oa} overviews, and GDAL {ob}", None
        step = max(1, (1 << 24) // a.RasterXSize)
        for y in range(0, a.RasterYSize, step):
            n = min(step, a.RasterYSize - y)
            x1 = ba.ReadAsArray(0, y, a.RasterXSize, n).astype(np.float64)
            x2 = bb.ReadAsArray(0, y, a.RasterXSize, n).astype(np.float64)
            none1 = np.isnan(x1) | (x1 == na if na is not None else False)
            none2 = np.isnan(x2) | (x2 == nb if nb is not None else False)
            off = (none1 != none2) | (~none1 & ~none2 & (x1 != x2))
            cells += x1.size
            d = int(off.sum())
            if d:
                differ += d
                both = off & ~none1 & ~none2
                if both.any():
                    most = max(most, float(np.abs(x1[both] - x2[both]).max()))
    if differ:
        by = f", by at most {most:.6g}" if most else ""
        notes.append(f"{differ:,} of {cells:,} cells differ{by}")
    else:
        notes.append(f"all {cells:,} cells agree")
    return None, "; ".join(notes)


def layer_rows(path):
    ds = ogr.Open(str(path))
    layer = ds.GetLayer(0)
    defn = layer.GetLayerDefn()
    names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
    rows = []
    for f in layer:
        geom = f.GetGeometryRef()
        rows.append(({n: f.GetField(n) for n in names}, geom.Length() if geom else 0.0, geom.Area() if geom else 0.0))
    return rows


def compare_layers(g, w, how):
    """How layer G differs from W, in words, or None; and a note on how they agree."""
    a, b = layer_rows(g), layer_rows(w)
    if len(a) != len(b):
        return f"gtx wrote {len(a):,} features, and GDAL {len(b):,}", None
    if "measure" in how:
        i = 1 if how["measure"] == "length" else 2
        sa, sb = sum(r[i] for r in a), sum(r[i] for r in b)
        rel = (sa - sb) / sb if sb else 0.0
        if abs(rel) > 1e-9:
            return f"the features' total {how['measure']} is {sa:.9g} in gtx's and {sb:.9g} in GDAL's", None
        return None, f"{len(a):,} features, and the same total {how['measure']}"
    key = how["key"]
    theirs = {r[0][key]: r[0] for r in b}
    differ, values, empty = 0, 0, 0
    for r, _, _ in a:
        o = theirs.get(r[key])
        if o is None:
            return f"GDAL has no feature with {key} {r[key]}", None
        # A zone with no cells: gtx's statistics are null, where GDAL's sum is 0 and the rest NaN
        # or null.
        if o.get("count") == 0 and (r.get("count") or 0) == 0:
            empty += 1
            continue
        for mine, gd in how["values"]:
            values += 1
            x, y = r.get(mine), o.get(gd)
            x = float(x) if x is not None else None
            y = float(y) if y is not None else None
            if not same_number(x, y):
                differ += 1
    note = f"{len(a):,} features"
    if empty:
        note += f"; {empty:,} hold no cell, and have null statistics in gtx's, a sum of 0 in GDAL's"
    if differ:
        return None, f"{note}; {differ:,} of {values:,} values differ"
    return None, f"{note}; all {values:,} values {'else ' if empty else ''}agree"


def compare_stats(gtx_cmd, gdal_cmd):
    """How the statistics gtx reports differ from gdalinfo's, in words, or None; and a note."""
    mine = json.loads(subprocess.run(gtx_cmd, capture_output=True, text=True, check=True).stdout)["bands"][0]
    theirs = json.loads(subprocess.run(gdal_cmd, capture_output=True, text=True, check=True).stdout)["bands"][0]
    for k, t in [("min", "minimum"), ("max", "maximum"), ("mean", "mean"), ("stdev", "stdDev")]:
        # gdalinfo gives the mean and standard deviation to three places.
        if abs(mine[k] - theirs[t]) > 1e-3 * max(1.0, abs(theirs[t])):
            return f"gtx's {k} is {mine[k]}, and gdalinfo's {theirs[t]}", None
    return None, f"the same minimum, maximum, mean and standard deviation: {mine['min']:g} to {mine['max']:g}, around {mine['mean']:.6g}"


def size_of(path):
    p = pathlib.Path(path)
    return p.stat().st_size if p.exists() else None


# --- The report --------------------------------------------------------------------------------

def seconds(s):
    return f"{s * 1000:.0f} ms" if s < 10 else f"{s:.1f} s"


def report(dest, meta, inputs, results):
    rows = []
    worst = max((r["ratio"] for r in results), default=1)
    scale = max(2.0, worst)
    for r in results:
        ok = r["ratio"] <= 2 and not r["differs"]
        lean = r["memory_ratio"] <= 2
        bar = min(100, 100 * r["ratio"] / scale)
        line = 100 * 1 / scale
        limit = 100 * 2 / scale
        out = html.escape(r["differs"] or r["note"] or "")
        if r.get("gtx_bytes") and r.get("gdal_bytes"):
            out += f"<div class='note'>{bench.megabytes(r['gtx_bytes'])} and {bench.megabytes(r['gdal_bytes'])}</div>"
        rows.append(
            f"<tr class='{'ok' if ok else 'bad'}'><td>{html.escape(r['job'])}<div class='note'>{html.escape(r['gdal_program'])}</div></td>"
            f"<td class='n'>{seconds(r['gtx_s'])}</td><td class='n'>{seconds(r['gdal_s'])}</td>"
            f"<td class='n'><b>{r['ratio']:.2f}×</b></td>"
            f"<td class='bar'><div class='b' style='width:{bar:.1f}%'></div>"
            f"<div class='one' style='left:{line:.1f}%'></div><div class='two' style='left:{limit:.1f}%'></div></td>"
            f"<td class='n'>{bench.megabytes(r['gtx_rss'])}</td><td class='n'>{bench.megabytes(r['gdal_rss'])}</td>"
            f"<td class='n{'' if lean else ' heavy'}'>{r['memory_ratio']:.2f}×</td>"
            f"<td>{out}</td></tr>"
        )
    passed = sum(1 for r in results if r["ratio"] <= 2 and not r["differs"])
    faster = sum(1 for r in results if r["ratio"] <= 1)
    lean = sum(1 for r in results if r["memory_ratio"] <= 2)
    geo = statistics.geometric_mean([r["ratio"] for r in results]) if results else 0
    geo_m = statistics.geometric_mean([r["memory_ratio"] for r in results]) if results else 0
    made = "; ".join(f"{html.escape(what)}" for _, what in inputs.values())
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>gtx's rasters against GDAL</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 84rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
p.meta {{ color: #59636e; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; vertical-align: top; }}
th {{ font-weight: 600; background: #f6f8fa; position: sticky; top: 0; white-space: nowrap; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
td.heavy {{ color: #9a6700; font-weight: 600; }}
td.bar {{ width: 16%; position: relative; }}
.b {{ height: .8rem; background: #2f81f7; border-radius: 2px; margin-top: .25rem; }}
tr.bad .b {{ background: #cf222e; }}
.one, .two {{ position: absolute; top: 0; bottom: 0; border-left: 1px dashed #8c959f; }}
.two {{ border-left: 2px solid #cf222e; }}
tr.bad td:first-child {{ color: #cf222e; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
.note {{ color: #59636e; font-size: 12px; }}
</style></head><body>
<h1>gtx's rasters against GDAL</h1>
<p class="meta">{html.escape(meta['gtx'])} · {html.escape(meta['gdal'])} · {html.escape(meta['machine'])} ·
median of {meta['runs']} runs · {html.escape(meta['at'])}</p>
<p class="verdict"><b>{passed} of {len(results)}</b> jobs take no more than twice GDAL's time, and make what it makes;
<b>{faster}</b> take no more than its time, and <b>{lean}</b> no more than twice its memory.
The geometric mean of gtx's time over GDAL's is <b>{geo:.2f}×</b>, and of its peak memory over GDAL's <b>{geo_m:.2f}×</b>.
The dashed line is GDAL's time, and the red one twice it.</p>
<table><thead><tr><th>Job</th><th>gtx</th><th>GDAL</th><th>Ratio</th><th></th>
<th>gtx memory</th><th>GDAL memory</th><th>Ratio</th><th>Output, and its size from each</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p class="meta">The inputs: {made}. Europe and the classes were written by GDAL, as COGs.
Both tools write a raster as a COG (DEFLATE with a predictor, 512-cell tiles, overviews averaged), and a layer as FlatGeobuf.
Each is timed as a process, with one thread; a tool whose first run takes more than a minute is timed by that run alone.
Memory is the process's peak resident size. Where cells differ, tools/oracle/raster.py says why.</p>
</body></html>
"""
    (dest / "index.html").write_text(page)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", type=int, default=3, help="timed runs of each tool for each job")
    ap.add_argument("-k", dest="only", default="", help="run only the jobs whose names hold TEXT")
    ap.add_argument("--gdal", default="", help="the directory GDAL's programs are in")
    ap.add_argument("--gtx", default=str(ROOT / "build" / "gtx"), help="the gtx to time")
    ap.add_argument("--data", default=str(ROOT / "build" / "bench"), help="where the inputs are, and the results go")
    ap.add_argument("--etopo", default=str(ETOPO), help="ETOPO 2022's surface heights at 60 seconds of arc, fetched there if missing")
    args = ap.parse_args()

    data = pathlib.Path(args.data)
    for name in ["gdal", "gdalinfo", "gdal_translate", "gdalwarp", "gdaldem", "gdal_contour", "ogr2ogr"]:
        GDAL[name] = bench.tool(args.gdal, name)
    if not pathlib.Path(args.gtx).exists():
        sys.exit(f"bench: there is no {args.gtx}; build it with `blood build gtx.main -o build/gtx`")
    bench.prepare(data, bench.fetch(data), GDAL["ogr2ogr"])
    etopo = pathlib.Path(args.etopo)
    prepare(data, data / "in", etopo)
    inputs = inputs_of(data, etopo)
    ds = ogr.Open(str(inputs["countries"][0]))
    defn = ds.GetLayer(0).GetLayerDefn()
    fields = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
    ds = None
    dest = data / "raster"
    work = dest / "out"
    work.mkdir(parents=True, exist_ok=True)

    meta = {
        "gtx": bench.version([args.gtx, "--version"]),
        "gdal": bench.version([GDAL["gdalinfo"], "--version"]).split(",")[0],
        "machine": f"{platform.machine()} {platform.system()} {platform.release()}",
        "runs": args.runs,
        "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    try:
        meta["machine"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() or meta["machine"]
    except OSError:
        pass

    results = []
    failed = False
    for name, reads, gargs, gdal_cmds, ext, how in jobs(inputs, fields):
        if args.only not in name:
            continue
        outs = {t: str(work / f"{t}.{ext}") if ext else None for t in ["gtx", "gdal"]}
        fill = lambda cmd, t: [outs[t] if a == "{out}" else a for a in cmd]
        gtx_cmd = [args.gtx, *fill(gargs, "gtx"), "--quiet"]
        gd = [fill(c, "gdal") for c in gdal_cmds]
        r = {"job": name, "reads": reads, "gdal_program": " ".join(pathlib.Path(c[0]).name + (f" {c[1]} {c[2]}" if pathlib.Path(c[0]).name == "gdal" else "") for c in gdal_cmds)}
        try:
            t, m = time_jobs({"gtx": ([gtx_cmd], outs["gtx"]), "gdal": (gd, outs["gdal"])}, args.runs)
            if how.get("stats"):
                r["differs"], r["note"] = compare_stats(gtx_cmd, gd[0])
            elif ext == "tif":
                r["differs"], r["note"] = compare_rasters(outs["gtx"], outs["gdal"], how)
            else:
                r["differs"], r["note"] = compare_layers(outs["gtx"], outs["gdal"], how)
        except (RuntimeError, subprocess.CalledProcessError) as e:
            print(f"bench: {name}: {e}", file=sys.stderr)
            failed = True
            continue
        r |= {"gtx_s": t["gtx"], "gdal_s": t["gdal"], "gtx_rss": m["gtx"], "gdal_rss": m["gdal"],
              "gtx_bytes": size_of(outs["gtx"]) if ext else None, "gdal_bytes": size_of(outs["gdal"]) if ext else None}
        r["ratio"] = r["gtx_s"] / r["gdal_s"]
        r["memory_ratio"] = r["gtx_rss"] / r["gdal_rss"]
        for o in outs.values():
            if o:
                clear(o)
        results.append(r)
        mark = "  " if r["ratio"] <= 2 and not r["differs"] else "!!"
        print(f"{mark} {name:<58} gtx {seconds(r['gtx_s']):>8}   GDAL {seconds(r['gdal_s']):>8}   {r['ratio']:5.2f}x"
              f"   memory {bench.megabytes(r['gtx_rss']):>9} {bench.megabytes(r['gdal_rss']):>9} {r['memory_ratio']:5.2f}x   {r['differs'] or r['note']}", flush=True)

    shutil.rmtree(work, ignore_errors=True)
    (dest / "results.json").write_text(json.dumps({"meta": meta, "inputs": {k: v[1] for k, v in inputs.items()}, "results": results}, indent=2) + "\n")
    report(dest, meta, inputs, results)
    print(f"bench: wrote {dest / 'index.html'}", file=sys.stderr)
    bad = [r for r in results if r["ratio"] > 2 or r["differs"]]
    sys.exit(1 if bad or failed else 0)


if __name__ == "__main__":
    main()
