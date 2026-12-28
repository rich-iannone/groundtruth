"""Check GroundTruth's shapefiles and FlatGeobuf files against GDAL, both ways.

1. gtx converts each Natural Earth layer in tests/fixtures/ne/ to a shapefile and to
   FlatGeobuf, and GDAL reads them back: the same features, fields, values and geometry as GDAL
   reads from the GeoJSON, with rings and feature order aside.
2. GDAL queries the FlatGeobuf files gtx wrote by bounding box, through their spatial index,
   and finds the same features as in the GeoJSON.
3. gtx converts each of GDAL's files in tests/fixtures/gdal/ to GeoJSON, and GDAL finds there
   what it finds in its own file, less what GroundTruth does not keep (Z values).

Usage: uv run --with pyogrio --with pyarrow --with shapely python tools/oracle/formats.py
(needs build/gtx: `blood build gtx.cli.main -o build/gtx`)
"""

import math
import pathlib
import subprocess
import sys
import tempfile
import warnings

import numpy as np
import pyogrio
import pyogrio.raw as raw
import shapely

ROOT = pathlib.Path(__file__).resolve().parents[2]
GTX = ROOT / "build" / "gtx"
NE = ROOT / "tests" / "fixtures" / "ne"
GDAL = ROOT / "tests" / "fixtures" / "gdal"

LAYERS = ["countries", "lakes", "rivers", "places"]

# Boxes to query, as (minx, miny, maxx, maxy): Europe, the Pacific across 180, a corner of
# Africa, one that meets nothing, and one around everything.
BOXES = [(-25, 34, 45, 72), (150, -50, 180, 10), (10, -5, 20, 5), (-150, -60, -140, -55), (-180, -90, 180, 90)]

failures = []


def check(ok, what):
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        failures.append(what)


def gtx(*args):
    r = subprocess.run([str(GTX), *map(str, args), "--quiet"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"gtx {' '.join(map(str, args))} failed:\n{r.stderr}")


def value(v):
    """A field value as plain Python, so that the same value read from different formats is
    equal: numbers as int when whole, booleans as 0 or 1, nulls and NaN as None."""
    if isinstance(v, np.generic):
        if isinstance(v, np.datetime64):
            return None if np.isnat(v) else str(np.datetime_as_string(v, unit="s"))
        v = v.item()
    if v is None:
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, float):
        if math.isnan(v):
            return None
        return int(v) if v.is_integer() and abs(v) < 2**53 else v
    return v


def geometry(wkb):
    """WKB as a canonical 2D geometry, with its rings and parts in a fixed order, or None."""
    if wkb is None:
        return None
    g = shapely.force_2d(shapely.from_wkb(wkb))
    return None if g.is_empty else shapely.normalize(g).wkb_hex


def features(path, **options):
    """What GDAL reads from `path`: the CRS, the field names, and a sorted list of features as
    (values, geometry), with any warnings GDAL gave."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        meta, _, geoms, fields = raw.read(path, **options)
    names = list(meta["fields"])
    rows = sorted(
        ((tuple(value(fields[j][i]) for j in range(len(names))), geometry(geoms[i])) for i in range(len(geoms))),
        key=repr,
    )
    return meta["crs"], names, rows, [str(w.message) for w in caught]


def same(label, got, want):
    crs, names, rows, said = got
    want_crs, want_names, want_rows, _ = want
    check(said == [], f"{label}: GDAL reads it without warnings {said if said else ''}".rstrip())
    check(names == want_names, f"{label}: fields {names if names != want_names else ''}".rstrip())
    check(len(rows) == len(want_rows), f"{label}: {len(rows)} features, as GDAL reads {len(want_rows)}")
    check(sorted(map(repr, (r[0] for r in rows))) == sorted(map(repr, (r[0] for r in want_rows))), f"{label}: the same values")
    check(sorted(r[1] or "" for r in rows) == sorted(r[1] or "" for r in want_rows), f"{label}: the same geometry")
    check(crs in ("EPSG:4326", "OGC:CRS84") and want_crs in ("EPSG:4326", "OGC:CRS84"), f"{label}: CRS {crs}")


def main():
    if not GTX.exists():
        sys.exit("build gtx first: blood build gtx.cli.main -o build/gtx")
    print(pyogrio.__gdal_version_string__ and f"GDAL {pyogrio.__gdal_version_string__}")
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp)
        print("\nWritten by gtx, read by GDAL")
        for name in LAYERS:
            src = NE / f"{name}.geojson"
            want = features(src)
            for ext in ["shp", "fgb"]:
                dst = out / f"{name}.{ext}"
                gtx("convert", src, dst)
                same(f"{name}.{ext}", features(dst), want)
            info = pyogrio.read_info(out / f"{name}.fgb")
            check(info["capabilities"]["fast_spatial_filter"], f"{name}.fgb: GDAL finds its spatial index")

        print("\nFlatGeobuf written by gtx, queried by box through its index")
        for name in LAYERS:
            for box in BOXES:
                got = features(out / f"{name}.fgb", bbox=box)
                want = features(NE / f"{name}.geojson", bbox=box)
                ok = got[2] == want[2]
                check(ok, f"{name}.fgb in {box}: {len(got[2])} features, as in the GeoJSON {'' if ok else len(want[2])}".rstrip())

        print("\nWritten by GDAL, read by gtx")
        for path in sorted(GDAL.glob("*.shp")) + sorted(GDAL.glob("*.fgb")):
            dst = out / f"gdal-{path.stem}-{path.suffix[1:]}.geojson"
            gtx("convert", path, dst)
            want = features(path)
            got = features(dst)
            label = path.name
            check(got[1] == want[1], f"{label}: fields {got[1] if got[1] != want[1] else ''}".rstrip())
            check(len(got[2]) == len(want[2]), f"{label}: {len(got[2])} features, as GDAL reads {len(want[2])}")
            check(sorted(map(repr, (r[0] for r in got[2]))) == sorted(map(repr, (r[0] for r in want[2]))), f"{label}: the same values")
            check(sorted(r[1] or "" for r in got[2]) == sorted(r[1] or "" for r in want[2]), f"{label}: the same geometry")

    print(f"\n{len(failures)} failures" if failures else "\nall checks pass")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
