"""Measure how well GDAL and GroundTruth agree on round trips, for Phase 1's exit criterion: at
least 99.9% agreement with GDAL on round trips of the formats GroundTruth supports.

The corpus is Natural Earth's layers in tests/fixtures/ne/, GDAL's files in tests/fixtures/gdal/
with Z and M values, every geometry type and every .dbf field type, and the countries in
EPSG:3035, which GDAL writes here. Each layer goes on two trips through each format:

1. Written by gtx: gtx converts the layer to the format, and GDAL reads what it wrote.
2. Written by GDAL: GDAL writes the layer in the format, gtx reads that and writes it in the
   same format again, and GDAL reads both.

GDAL is the judge each time. What it reads at the end is compared with what it reads from the
layer, feature by feature: each geometry, with its Z and M values, and each field's value is a
cell, and the agreement is the share of cells that are the same, to the last bit. A trip that
either tool refuses, as when a shapefile cannot hold a mix of geometry types, is reported and
left out of the count. Where a format has no place for something, the comparison leaves it out
too, as GroundTruth warns it does: M values in GeoJSON, and the CRS in CSV.

The results go to DATA/results.json and DATA/index.html. The status is 1 when the agreement is
below 99.9%.

Usage: python tools/oracle/roundtrip.py [--data DIR] [--gtx PATH]

Runs on the Python of a GDAL 3.9 or later with its Parquet and Arrow drivers, which conda-forge's
has with libgdal-arrow-parquet:

  micromamba create -p /tmp/gdal -c conda-forge gdal libgdal-arrow-parquet
  /tmp/gdal/bin/python tools/oracle/roundtrip.py

(needs build/gtx: `blood build gtx.main -o build/gtx`)
"""

import argparse
import datetime
import html
import json
import os
import pathlib
import shutil
import subprocess
import sys

# GDAL's Parquet and Arrow drivers refuse geometry with M values unless told otherwise.
os.environ.setdefault("OGR_PARQUET_ALLOW_ALL_DIMS", "YES")
os.environ.setdefault("OGR_ARROW_ALLOW_ALL_DIMS", "YES")

from osgeo import gdal, ogr, osr  # noqa: E402

gdal.UseExceptions()

ROOT = pathlib.Path(__file__).resolve().parents[2]
NE = ROOT / "tests" / "fixtures" / "ne"
FIXTURES = ROOT / "tests" / "fixtures" / "gdal"

# The corpus: each layer, with where it comes from and what it holds.
CORPUS = {
    "countries": (NE / "countries.geojson", "177 countries: polygons and multipolygons, 168 fields"),
    "lakes": (NE / "lakes.geojson", "lakes: polygons"),
    "rivers": (NE / "rivers.geojson", "rivers: lines and multilines"),
    "places": (NE / "places.geojson", "populated places: points"),
    "countries-3035": (None, "the countries in EPSG:3035, as GDAL writes them"),
    "kinds": (FIXTURES / "kinds.fgb", "every geometry type, a feature with no geometry, and a field of each type"),
    "kinds-dbf": (FIXTURES / "kinds.shp", "polygons with holes, a null shape, and every .dbf field type"),
    "cp1252": (FIXTURES / "cp1252.shp", "names in Windows-1252"),
    "z": (FIXTURES / "z.fgb", "lines with Z"),
    "points-z": (FIXTURES / "points-z.fgb", "points with Z, and one with no geometry"),
    "points-m": (FIXTURES / "points-m.fgb", "points with M"),
    "multipoints-zm": (FIXTURES / "multipoints-zm.fgb", "multipoints with Z and M"),
    "lines-m": (FIXTURES / "lines-m.fgb", "lines with M"),
    "polygons-zm": (FIXTURES / "polygons-zm.fgb", "polygons with Z and M, and a hole"),
}

CSV_OPEN = ["AUTODETECT_TYPE=NO", "KEEP_GEOM_COLUMNS=YES"]

# Each format: its extension, GDAL's driver, how GDAL writes it, and how GDAL opens it.
FORMATS = {
    "GeoJSON": ("geojson", "GeoJSON", [], []),
    "GeoJSON sequence": ("geojsonl", "GeoJSONSeq", [], []),
    "CSV": ("csv", "CSV", ["GEOMETRY=AS_WKT"], CSV_OPEN),
    "TSV": ("tsv", "CSV", ["GEOMETRY=AS_WKT", "SEPARATOR=TAB"], CSV_OPEN),
    "Shapefile": ("shp", "ESRI Shapefile", ["ENCODING=UTF-8"], []),
    "FlatGeobuf": ("fgb", "FlatGeobuf", [], []),
    "GeoPackage": ("gpkg", "GPKG", [], []),
    "GeoParquet": ("parquet", "Parquet", [], []),
    "GeoParquet, GeoArrow": ("parquet", "Parquet", ["GEOMETRY_ENCODING=GEOARROW"], []),
    "Arrow IPC file": ("arrow", "Arrow", [], []),
    "Arrow IPC stream": ("arrows", "Arrow", ["FORMAT=STREAM"], []),
}

# The formats gtx writes in only one way; GDAL writes GeoParquet in GeoArrow's encoding too.
GTX_FORMATS = [f for f in FORMATS if f != "GeoParquet, GeoArrow"]

# What to try when GDAL will not write a layer in a format as it is: more layer creation
# options, more arguments to ogr2ogr, configuration options, and why. They are tried in turn,
# and the note goes with the trip that the one that worked made. MULTI stands for the layer's
# geometry type as a multi-geometry, which GeoArrow's encoding needs: it has one type a column.
MULTI = "MULTI"
PROMOTE = ([], [MULTI], {}, "GeoArrow's encoding has one geometry type a column, so GDAL wrote the layer as multi-geometries")
NO_ARROW_API = ([], [], {"OGR2OGR_USE_ARROW_API": "NO"},
                "GDAL's Arrow API wrote a file it could not close, so it wrote this one a feature at a time")
WKB = (["GEOMETRY_ENCODING=WKB"], [], {"OGR2OGR_USE_ARROW_API": "NO"},
       "GeoArrow's encoding has one geometry type a column, so GDAL wrote the geometry as WKB")
RETRIES = {
    "FlatGeobuf": [(["SPATIAL_INDEX=NO"], [], {},
                    "GDAL cannot index a layer with a feature with no geometry, so it wrote the file with no index"),
                   (["SPATIAL_INDEX=NO"], [MULTI], {},
                    "GDAL writes FlatGeobuf with one geometry type a layer, so it wrote the layer as multi-geometries, "
                    "with no index")],
    "GeoParquet": [NO_ARROW_API],
    "GeoParquet, GeoArrow": [PROMOTE, (PROMOTE[0], PROMOTE[1], NO_ARROW_API[2], PROMOTE[3])],
    "Arrow IPC file": [PROMOTE, WKB],
    "Arrow IPC stream": [PROMOTE, WKB],
}

# GDAL's programs, beside the Python that runs this.
OGR2OGR = shutil.which("ogr2ogr", path=str(pathlib.Path(sys.executable).parent)) or "ogr2ogr"

# A field that is not there, which is the same as no value.
MISSING = object()

# The names of the CSV columns a reader takes geometry from.
WKT_NAMES = {"wkt", "geometry", "geom", "the_geom", "wkt_geom", "shape"}
XY_NAMES = [("longitude", "latitude"), ("lon", "lat"), ("x", "y")]


class Said:
    """What GDAL says while it reads: its warnings and errors."""

    def __init__(self):
        self.lines = []

    def __call__(self, level, number, message):
        if level >= gdal.CE_Warning:
            self.lines.append(message.strip())


def csv_options(path):
    """How GDAL is to find the geometry of the CSV file at `path`: in its WKT column, or in a pair
    of coordinate columns, with a `z` beside them, as gtx finds it."""
    sep = "\t" if path.suffix == ".tsv" else ","
    with open(path, encoding="utf-8") as f:
        header = [h.strip().strip('"').lower() for h in f.readline().rstrip("\r\n").split(sep)]
    wkt = [h for h in header if h in WKT_NAMES]
    if wkt:
        return CSV_OPEN + [f"GEOM_POSSIBLE_NAMES={wkt[0]}"]
    for x, y in XY_NAMES:
        if x in header and y in header:
            out = CSV_OPEN + [f"X_POSSIBLE_NAMES={x}", f"Y_POSSIBLE_NAMES={y}"]
            return out + (["Z_POSSIBLE_NAMES=z"] if "z" in header else [])
    return CSV_OPEN


def value(f, i, kind):
    """Field `i` of feature `f` as plain Python: numbers as int when whole, booleans as 0 or 1,
    dates and times as ISO 8601, nulls and NaN as None."""
    if not f.IsFieldSetAndNotNull(i):
        return None
    if kind == ogr.OFTDate:
        y, m, d = f.GetFieldAsDateTime(i)[:3]
        return f"{y:04d}-{m:02d}-{d:02d}"
    if kind == ogr.OFTDateTime:
        return f.GetFieldAsISO8601DateTime(i)
    v = f.GetField(i)
    if isinstance(v, float):
        if v != v:
            return None
        return int(v) if v.is_integer() and abs(v) < 2**53 else v
    return v


def text_same(a, b):
    """Whether two values are the same when one or both are a CSV file's text: as numbers, as
    booleans, as dates, or empty for null."""
    if a == b:
        return True
    if isinstance(a, str) and not isinstance(b, str):
        a, b = b, a
    if not isinstance(b, str):
        return False
    if a is None or a == "":
        return b == "" or a == b
    if isinstance(a, bool) or a in (0, 1) and b.lower() in ("true", "false"):
        return int(a) == int(b.lower() == "true")
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        pass
    def iso(s):
        return s.replace(" ", "T").replace("/", "-").replace("+00:00", "Z").replace("+00", "Z").removesuffix("T00:00:00")
    return isinstance(a, str) and iso(a) == iso(b)


def coords(g, z, m):
    """The positions of a point, line or ring, each with its Z and M when it has them."""
    out = []
    for i in range(g.GetPointCount()):
        x, y, pz, pm = g.GetPointZM(i)
        out.append((x, y) + ((pz,) if z else ()) + ((pm,) if m else ()))
    return tuple(out)


def ring(r):
    """A ring that starts at its least position and runs the way that comes first, so that two
    rings with the same positions are the same however they were written."""
    r = r[:-1] if len(r) > 1 and r[0] == r[-1] else r
    if not r:
        return r
    best = None
    for seq in (r, r[::-1]):
        i = seq.index(min(seq))
        c = seq[i:] + seq[:i]
        if best is None or c < best:
            best = c
    return best + best[:1]


def shape(g, z, m):
    """A geometry in a canonical form, with its Z and M values, or None when it has none or is
    empty. A multi-geometry of one part is the same as the part: some formats keep that
    difference, but a shapefile cannot. A multipolygon's parts and a polygon's holes are in a
    fixed order, as GDAL reads a shapefile's rings in an order of its own."""
    if g is None or g.IsEmpty():
        return None
    t = ogr.GT_Flatten(g.GetGeometryType())
    if t == ogr.wkbPoint:
        return ("points", (coords(g, z, m),))
    if t == ogr.wkbLineString:
        return ("lines", (coords(g, z, m),))
    if t == ogr.wkbPolygon:
        return ("polygons", (polygon(g, z, m),))
    if t == ogr.wkbMultiPoint:
        return ("points", tuple(coords(g.GetGeometryRef(i), z, m) for i in range(g.GetGeometryCount())))
    if t == ogr.wkbMultiLineString:
        return ("lines", tuple(coords(g.GetGeometryRef(i), z, m) for i in range(g.GetGeometryCount())))
    if t == ogr.wkbMultiPolygon:
        return ("polygons", tuple(sorted(polygon(g.GetGeometryRef(i), z, m) for i in range(g.GetGeometryCount()))))
    if t == ogr.wkbGeometryCollection:
        return ("collection", tuple(shape(g.GetGeometryRef(i), z, m) for i in range(g.GetGeometryCount())))
    return ("other", g.ExportToIsoWkt())


def polygon(g, z, m):
    rings = [ring(coords(g.GetGeometryRef(i), z, m)) for i in range(g.GetGeometryCount())]
    return (rings[0],) + tuple(sorted(rings[1:])) if rings else ()


def read(path, fmt, drop_m=False):
    """What GDAL reads from `path`: its CRS, its field names, its features as (values, shape),
    and what GDAL said as it read. `drop_m` leaves M values out, as a format without them
    would."""
    said = Said()
    options = csv_options(path) if FORMATS[fmt][1] == "CSV" else FORMATS[fmt][3]
    gdal.PushErrorHandler(said)
    try:
        ds = gdal.OpenEx(str(path), gdal.OF_VECTOR, open_options=options)
        layer = ds.GetLayer(0)
        defn = layer.GetLayerDefn()
        names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        kinds = [defn.GetFieldDefn(i).GetType() for i in range(defn.GetFieldCount())]
        srs = layer.GetSpatialRef()
        rows = []
        for f in layer:
            g = f.GetGeometryRef()
            z = g is not None and g.Is3D()
            m = g is not None and g.IsMeasured() and not drop_m
            rows.append((tuple(value(f, i, kinds[i]) for i in range(len(names))), shape(g, z, m)))
    finally:
        gdal.PopErrorHandler()
    return {"srs": srs.Clone() if srs else None, "names": names, "rows": rows, "said": said.lines}


def same_crs(a, b, fmt):
    """Whether GDAL reads the same CRS. GeoJSON has one, longitude and latitude on WGS 84, which
    GDAL calls EPSG:4979 when the coordinates have heights and EPSG:4326 when they do not, so
    there the heights are not compared."""
    if a is None or b is None:
        return a is None and b is None
    if FORMATS[fmt][1] == "GeoJSON":
        a, b = a.Clone(), b.Clone()
        a.DemoteTo2D(None)
        b.DemoteTo2D(None)
    return bool(a.IsSame(b, ["IGNORE_DATA_AXIS_TO_SRS_AXIS_MAPPING=YES", "CRITERION=EQUIVALENT_EXCEPT_AXIS_ORDER_GEOGCRS"]))


def compare(want, got, fmt):
    """How many cells `got` has the same as `want`, of how many, with the first few that differ.

    Features are paired first where they are the same in every cell, then where their values
    are the same or their geometry is, and then in the order left; a feature with no partner
    differs in every cell."""
    text = FORMATS[fmt][1] == "CSV"
    # The CSV columns a reader takes the geometry from are not fields to compare.
    names = [n for n in want["names"] if not (text and n.lower() in WKT_NAMES)]
    have = {n: i for i, n in enumerate(got["names"])}
    wi = [want["names"].index(n) for n in names]
    gi = [have.get(n) for n in names]

    def cells(row, idx):
        return tuple(MISSING if i is None else row[0][i] for i in idx), row[1]

    left = [cells(r, wi) for r in want["rows"]]
    right = [cells(r, gi) for r in got["rows"]]

    def same_values(a, b):
        return len(a) == len(b) and all((text_same(x, y) if text else x == y) for x, y in zip(a, b))

    per = 1 + len(names)
    agree = 0
    diffs = []
    # Pass 1: the same in every cell.
    pool = {}
    for j, r in enumerate(right):
        pool.setdefault(repr(r), []).append(j)
    used = set()
    rest = []
    for r in left:
        js = pool.get(repr(r))
        if js:
            used.add(js.pop())
            agree += per
        else:
            rest.append(r)
    others = [right[j] for j in range(len(right)) if j not in used]

    def pair(a, b):
        nonlocal agree
        n = (a[1] == b[1]) + sum(1 for x, y in zip(a[0], b[0]) if (text_same(x, y) if text else x == y))
        agree += n
        if n < per and len(diffs) < 5:
            if a[1] != b[1]:
                diffs.append(f"geometry {short(a[1])} became {short(b[1])}")
            for k, (x, y) in enumerate(zip(a[0], b[0])):
                if not (text_same(x, y) if text else x == y) and len(diffs) < 5:
                    diffs.append(f"{names[k]}: {x!r} became {y!r}")

    # Pass 2: the same values, or the same geometry; then in order.
    for key in (lambda r, o: same_values(r[0], o[0]), lambda r, o: r[1] == o[1], lambda r, o: True):
        still = []
        for r in rest:
            k = next((k for k, o in enumerate(others) if key(r, o)), None)
            if k is None:
                still.append(r)
            else:
                pair(r, others.pop(k))
        rest = still
    missing = len(rest)
    if missing and len(diffs) < 5:
        diffs.append(f"{missing} features are missing")
    if others and len(diffs) < 5:
        diffs.append(f"{len(others)} features too many")
    fields_same = all(i is not None for i in gi)
    if not fields_same:
        diffs.insert(0, "fields missing: " + ", ".join(n for n, i in zip(names, gi) if i is None))
    return {"cells": per * len(left), "agree": agree, "diffs": diffs, "fields": fields_same}


def short(s):
    t = repr(s)
    return t if len(t) < 90 else t[:87] + "..."


def gtx(exe, *args):
    """Runs gtx, and gives its status and what it said, with the files named by their own names."""
    r = subprocess.run([exe, *map(str, args)], capture_output=True, text=True)
    said = [line for line in r.stderr.splitlines() if not line.startswith("wrote ")]
    for a in args:
        if isinstance(a, pathlib.Path):
            said = [s.replace(str(a), a.name) for s in said]
    return r.returncode, said


def remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def multi_type(src):
    """The layer's geometry type as a multi-geometry, with its Z and M, as ogr2ogr's -nlt takes
    it, or None when it has more than one kind of geometry."""
    ds = gdal.OpenEx(str(src), gdal.OF_VECTOR)
    kinds, z, m = set(), False, False
    for f in ds.GetLayer(0):
        g = f.GetGeometryRef()
        if g is None or g.IsEmpty():
            continue
        t = ogr.GT_Flatten(g.GetGeometryType())
        kinds.add({ogr.wkbPoint: "POINT", ogr.wkbMultiPoint: "POINT", ogr.wkbLineString: "LINESTRING",
                   ogr.wkbMultiLineString: "LINESTRING", ogr.wkbPolygon: "POLYGON", ogr.wkbMultiPolygon: "POLYGON"}.get(t, "OTHER"))
        z, m = z or g.Is3D(), m or g.IsMeasured()
    if len(kinds) != 1 or "OTHER" in kinds:
        return None
    return "MULTI" + kinds.pop() + ("Z" if z else "") + ("M" if m else "")


def gdal_write(src, dst, fmt):
    """GDAL's copy of `src` in `fmt` at `dst`: the error it gave, or None, and a note on how it
    was written when it was written otherwise than as usual. ogr2ogr writes it, in a process of
    its own, as GDAL can crash on what it cannot write."""
    _, driver, lco, _ = FORMATS[fmt]
    # GDAL's CSV driver takes a name it does not know the extension of for a directory to fill.
    path = dst.with_suffix(".csv") if driver == "CSV" else dst
    error = None
    for more_lco, args, config, note in [([], [], {}, None)] + RETRIES.get(fmt, []):
        if MULTI in args:
            t = multi_type(src)
            if t is None:
                continue
            args = ["-nlt", t]
        remove(path)
        cmd = [OGR2OGR, "-f", driver, "-nln", dst.stem]
        for o in lco + more_lco:
            cmd += ["-lco", o]
        for k, v in config.items():
            cmd += ["--config", k, v]
        r = subprocess.run(cmd + args + [str(path), str(src)], capture_output=True, text=True)
        if r.returncode != 0:
            said = [s for s in r.stderr.splitlines() if s.startswith("ERROR")]
            why = said[0] if said else f"ogr2ogr ended with status {r.returncode}"
            if r.returncode < 0 or r.returncode > 128:
                why = f"ogr2ogr crashed (signal {abs(r.returncode) % 128}); {why}"
            error = error or why
            continue
        if path != dst:
            path.rename(dst)
        return None, [note] if note else []
    remove(path)
    return error, []


def trip(kind, layer, fmt, result, want, got, notes):
    """A trip's record: the comparison of `got` with `want`, and its CRS."""
    c = compare(want, got, fmt)
    # CSV has no place for a CRS, nor a GeoJSON sequence for one but WGS 84.
    crs = None if FORMATS[fmt][1] in ("CSV", "GeoJSONSeq") else same_crs(want["srs"], got["srs"], fmt)
    if crs is False:
        c["diffs"].insert(0, f"CRS {got['srs'].GetName() if got['srs'] else 'none'}, not {want['srs'].GetName() if want['srs'] else 'none'}")
    result.update({
        "kind": kind, "layer": layer, "format": fmt, "features": len(want["rows"]), "got_features": len(got["rows"]),
        "cells": c["cells"], "agree": c["agree"], "fields": c["fields"], "crs": crs,
        "diffs": c["diffs"], "notes": notes + [f"GDAL: {s}" for s in got["said"]],
    })
    return result


def run(exe, out):
    results = []
    src = out / "src"
    src.mkdir(parents=True)
    layers = {}
    for name, (path, _) in CORPUS.items():
        if path is None:
            dst = src / f"{name}.fgb"
            gdal.VectorTranslate(str(dst), str(NE / "countries.geojson"), format="FlatGeobuf", dstSRS="EPSG:3035")
            path = dst
        layers[name] = path
    for name, path in layers.items():
        ref_fmt = "Shapefile" if path.suffix == ".shp" else "FlatGeobuf" if path.suffix == ".fgb" else "GeoJSON"
        for fmt in GTX_FORMATS:
            ext = FORMATS[fmt][0]
            drop_m = FORMATS[fmt][1] in ("GeoJSON", "GeoJSONSeq")
            dst = out / "gtx" / name / f"{name}.{ext}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            status, said = gtx(exe, "convert", path, dst)
            r = {"kind": "gtx", "layer": name, "format": fmt}
            if status != 0:
                r.update({"refused": "gtx: " + " ".join(said)})
                results.append(r)
            else:
                results.append(trip("gtx", name, fmt, r, read(path, ref_fmt, drop_m), read(dst, fmt), [f"gtx: {s}" for s in said]))
            print(line(results[-1]), flush=True)
        for fmt in FORMATS:
            ext = FORMATS[fmt][0]
            base = out / "gdal" / name / fmt.replace(" ", "-").replace(",", "")
            base.mkdir(parents=True, exist_ok=True)
            first = base / f"{name}.{ext}"
            again = base / f"{name}-gtx.{ext}"
            r = {"kind": "gdal", "layer": name, "format": fmt}
            error, written = gdal_write(path, first, fmt)
            if error:
                r.update({"refused": "GDAL: " + error})
                results.append(r)
                print(line(r), flush=True)
                continue
            status, said = gtx(exe, "convert", first, again)
            if status != 0:
                r.update({"refused": "gtx: " + " ".join(said)})
            else:
                trip("gdal", name, fmt, r, read(first, fmt), read(again, fmt), [f"GDAL: {s}" for s in written] + [f"gtx: {s}" for s in said])
            results.append(r)
            print(line(r), flush=True)
    return results


def pct(agree, cells):
    return 100.0 * agree / cells if cells else 100.0


def line(r):
    if "refused" in r:
        return f"   {r['kind']:<4} {r['layer']:<15} {r['format']:<22} refused: {r['refused'][:80]}"
    p = pct(r["agree"], r["cells"])
    mark = "  " if r["agree"] == r["cells"] and r["crs"] is not False else "!!"
    return f"{mark} {r['kind']:<4} {r['layer']:<15} {r['format']:<22} {r['agree']:>7}/{r['cells']:<7} {p:8.4f}%  {'; '.join(r['diffs'][:2])[:100]}"


def report(data, meta, results):
    done = [r for r in results if "refused" not in r]
    cells = sum(r["cells"] for r in done)
    agree = sum(r["agree"] for r in done)
    total = pct(agree, cells)
    by_format = []
    for fmt in FORMATS:
        rs = [r for r in done if r["format"] == fmt]
        for kind in ["gtx", "gdal"]:
            k = [r for r in rs if r["kind"] == kind]
            if not k:
                continue
            c, a = sum(r["cells"] for r in k), sum(r["agree"] for r in k)
            by_format.append((fmt, kind, len(k), sum(1 for r in results if r["format"] == fmt and r["kind"] == kind and "refused" in r), c, a))

    def who(kind):
        return "gtx → GDAL" if kind == "gtx" else "GDAL → gtx → GDAL"

    summary = "".join(
        f"<tr class='{'ok' if a == c else 'bad'}'><td>{html.escape(fmt)}</td><td>{who(kind)}</td><td class='n'>{n}</td>"
        f"<td class='n'>{refused}</td><td class='n'>{c:,}</td><td class='n'>{a:,}</td><td class='n'><b>{pct(a, c):.4f}%</b></td></tr>"
        for fmt, kind, n, refused, c, a in by_format
    )
    rows = []
    for r in results:
        if "refused" in r:
            rows.append(
                f"<tr class='refused'><td>{who(r['kind'])}</td><td>{html.escape(r['layer'])}</td><td>{html.escape(r['format'])}</td>"
                f"<td colspan='5' class='note'>left out: {html.escape(r['refused'])}</td></tr>"
            )
            continue
        ok = r["agree"] == r["cells"] and r["crs"] is not False
        crs = "n/a" if r["crs"] is None else "same" if r["crs"] else "<b>differs</b>"
        notes = "".join(f"<div>{html.escape(d)}</div>" for d in r["diffs"])
        notes += "".join(f"<div class='note'>{html.escape(n)}</div>" for n in r["notes"])
        rows.append(
            f"<tr class='{'ok' if ok else 'bad'}'><td>{who(r['kind'])}</td><td>{html.escape(r['layer'])}</td><td>{html.escape(r['format'])}</td>"
            f"<td class='n'>{r['got_features']:,} of {r['features']:,}</td><td class='n'>{r['agree']:,} of {r['cells']:,}</td>"
            f"<td class='n'><b>{pct(r['agree'], r['cells']):.4f}%</b></td><td>{crs}</td><td class='wrap'>{notes}</td></tr>"
        )
    refused = len(results) - len(done)
    corpus = "".join(f"<li><b>{html.escape(k)}</b>: {html.escape(d)}</li>" for k, (_, d) in CORPUS.items())
    verdict = "meets" if total >= 99.9 else "does not meet"
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Round trips with GDAL</title>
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
tr.refused td {{ color: #59636e; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
.note {{ color: #59636e; white-space: normal; font-size: 12px; }}
</style></head><body>
<h1>Round trips with GDAL</h1>
<p class="meta">{html.escape(meta['gtx'])} · GDAL {html.escape(meta['gdal'])} · {html.escape(meta['at'])}</p>
<p class="verdict">Over {len(done)} round trips, <b>{agree:,} of {cells:,}</b> cells are the same: <b>{total:.4f}%</b>,
which {verdict} Phase 1's criterion of 99.9%. {refused} trips were left out, because a tool refused them.</p>
<p>Each layer goes through each format two ways: <b>gtx → GDAL</b>, where gtx converts the layer and GDAL reads what it wrote;
and <b>GDAL → gtx → GDAL</b>, where GDAL writes the layer, gtx reads that and writes the same format again, and GDAL reads both.
GDAL judges every trip: a cell is a feature's geometry, with its Z and M values, or one of its field values, and it agrees
when GDAL reads the same from the end of the trip as from its start, to the last bit.</p>
<p class="note">What a format has no place for is left out of the comparison, as GroundTruth warns it is: M values in GeoJSON,
the CRS in a GeoJSON sequence, and the CRS in CSV and TSV, whose values are text and compared as numbers, booleans and dates
where they are those. GeoJSON's CRS is compared without heights, as GDAL calls it EPSG:4979 when it has Z values and EPSG:4326
when it has none.
A multi-geometry of one part is taken as the part, rings as the same however they start and turn, and an empty geometry as none.</p>
<h2>By format</h2>
<table><thead><tr><th>Format</th><th>Trip</th><th>Layers</th><th>Left out</th><th>Cells</th><th>The same</th><th>Agreement</th></tr></thead>
<tbody>{summary}</tbody></table>
<h2>Every trip</h2>
<table><thead><tr><th>Trip</th><th>Layer</th><th>Format</th><th>Features</th><th>Cells the same</th><th>Agreement</th><th>CRS</th><th>Differences and notes</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<h2>The corpus</h2>
<ul>{corpus}</ul>
<p class="meta">Natural Earth's layers are in the public domain. The others are made by tools/fixtures/make_gdal_fixtures.py.</p>
</body></html>
"""
    (data / "index.html").write_text(page)
    return total


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--gtx", default=str(ROOT / "build" / "gtx"), help="the gtx to check")
    ap.add_argument("--data", default=str(ROOT / "build" / "roundtrip"), help="where the results go")
    args = ap.parse_args()
    if not pathlib.Path(args.gtx).exists():
        sys.exit(f"roundtrip: there is no {args.gtx}; build it with `blood build gtx.main -o build/gtx`")
    data = pathlib.Path(args.data)
    out = data / "work"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    meta = {
        "gtx": subprocess.run([args.gtx, "--version"], capture_output=True, text=True).stdout.strip(),
        "gdal": gdal.__version__,
        "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    results = run(args.gtx, out)
    shutil.rmtree(out, ignore_errors=True)
    (data / "results.json").write_text(json.dumps({"meta": meta, "results": results}, indent=2) + "\n")
    total = report(data, meta, results)
    print(f"roundtrip: {total:.4f}% of cells agree; wrote {data / 'index.html'}", file=sys.stderr)
    sys.exit(0 if total >= 99.9 else 1)


if __name__ == "__main__":
    main()
