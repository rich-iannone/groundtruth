"""Check GroundTruth's shapefiles, FlatGeobuf files and GeoPackages against GDAL, and its
GeoParquet and Arrow IPC against geopandas, pyarrow and DuckDB, both ways.

1. gtx converts each Natural Earth layer in tests/fixtures/ne/ to a shapefile, to FlatGeobuf
   and to a GeoPackage, and GDAL reads them back: the same features, fields, values and geometry
   as GDAL reads from the GeoJSON, with rings and feature order aside.
2. GDAL queries the FlatGeobuf files gtx wrote by bounding box, through their spatial index,
   and finds the same features as in the GeoJSON.
3. gtx converts each of GDAL's files in tests/fixtures/gdal/ to GeoJSON, and GDAL finds there
   what it finds in its own file, less what GroundTruth does not keep (Z values).
4. gtx converts each Natural Earth layer to GeoParquet and to Arrow IPC, as a file and as a
   stream, and geopandas, pyarrow and DuckDB read them back: the same features as GDAL reads from
   the GeoJSON, in the same CRS as pyproj compares them. The countries are written in projected
   CRSs too, and read back in them, with the coordinates gtx writes to GeoJSON; so are
   GeoPackages, which GDAL reads.
5. geopandas writes each Natural Earth layer as GeoParquet of each version, with WKB and in
   GeoArrow's native encodings, as Feather and as GeoArrow streams, in longitude/latitude and in
   EPSG:3035; gtx converts them to GeoJSON, and GDAL finds there what geopandas reads from them.

Usage: uv run --with pyogrio --with pyarrow --with shapely --with geopandas --with duckdb \
         python tools/oracle/formats.py
(needs build/gtx: `blood build gtx.main -o build/gtx`, and DuckDB's spatial extension, which
DuckDB installs the first time)
"""

import json
import math
import pathlib
import subprocess
import sys
import tempfile
import warnings

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.feather as feather
import pyarrow.ipc as ipc
import pyarrow.parquet as pq
import pyogrio
import pyogrio.raw as raw
import pyproj
import shapely

ROOT = pathlib.Path(__file__).resolve().parents[2]
GTX = ROOT / "build" / "gtx"
NE = ROOT / "tests" / "fixtures" / "ne"
GDAL = ROOT / "tests" / "fixtures" / "gdal"

LAYERS = ["countries", "lakes", "rivers", "places"]

# GDAL gives a CRS as WKT 1 unless asked for WKT 2. WKT 1 keeps an ESRI datum name, such as the
# `D_Unknown_based_on_GRS_1980_ellipsoid` of a .prj, and pyproj then reads the WKT as ESRI's,
# where an orthographic projection is spherical. WKT 2 is the CRS GDAL read, unchanged.
pyogrio.set_gdal_config_options({"OSR_WKT_FORMAT": "WKT2_2019"})

# Boxes to query, as (minx, miny, maxx, maxy): Europe, the Pacific across 180, a corner of
# Africa, one that meets nothing, and one around everything.
BOXES = [(-25, 34, 45, 72), (150, -50, 180, 10), (10, -5, 20, 5), (-150, -60, -140, -55), (-180, -90, 180, 90)]

# CRSs the countries are written in, each with the CRS pyproj should find. gtx puts a PROJ string
# with no ellipsoid on GRS80, as PROJ's projections do; pyproj puts such a CRS on WGS 84.
PROJECTED = [
    ("EPSG:3035", "EPSG:3035"),
    ("ESRI:54009", "ESRI:54009"),
    ("EPSG:32633", "EPSG:32633"),
    ("+proj=ortho +lat_0=40", "+proj=ortho +lat_0=40 +ellps=GRS80 +type=crs"),
]

CRS84 = pyproj.CRS("OGC:CRS84")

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
    if v is None or v is pd.NA:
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


def frame(gdf):
    """What geopandas reads, as `features` gives what GDAL reads."""
    names = [c for c in gdf.columns if c != gdf.geometry.name]
    rows = sorted(
        ((tuple(value(v) for v in row), geometry(None if g is None else shapely.to_wkb(g)))
         for row, g in zip(gdf[names].itertuples(index=False, name=None), gdf.geometry)),
        key=repr,
    )
    return gdf.crs, names, rows, []


def duck(path):
    """What DuckDB reads from the GeoParquet file `path`, as `features` gives what GDAL reads."""
    c = duckdb.connect()
    c.sql("INSTALL spatial; LOAD spatial")
    names = [r[0] for r in c.sql(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall() if r[0] != "geometry"]
    columns = "".join(f'"{n}", ' for n in names)
    got = c.sql(f"SELECT {columns}ST_AsWKB(geometry), ST_CRS(geometry) FROM read_parquet('{path}')").fetchall()
    rows = sorted(((tuple(value(v) for v in r[:-2]), geometry(None if r[-2] is None else bytes(r[-2]))) for r in got),
                  key=repr)
    return got[0][-1] if got else None, names, rows, []


def same_rows(label, got, want, reader="GDAL"):
    _, names, rows, _ = got
    _, want_names, want_rows, _ = want
    check(names == want_names, f"{label}: fields {names if names != want_names else ''}".rstrip())
    check(len(rows) == len(want_rows), f"{label}: {len(rows)} features, as {reader} reads {len(want_rows)}")
    check(sorted(map(repr, (r[0] for r in rows))) == sorted(map(repr, (r[0] for r in want_rows))), f"{label}: the same values")
    check(sorted(r[1] or "" for r in rows) == sorted(r[1] or "" for r in want_rows), f"{label}: the same geometry")


def same(label, got, want):
    crs, _, _, said = got
    want_crs = want[0]
    check(said == [], f"{label}: GDAL reads it without warnings {said if said else ''}".rstrip())
    same_rows(label, got, want)
    check(crs in ("EPSG:4326", "OGC:CRS84") and want_crs in ("EPSG:4326", "OGC:CRS84"), f"{label}: CRS {crs}")


def same_crs(label, crs, want):
    """Whether `crs`, as pyproj reads it, is `want`; no CRS is OGC:CRS84, as GeoParquet says."""
    got = CRS84 if crs is None else pyproj.CRS(crs)
    check(got.equals(want), f"{label}: CRS {got.to_string()[:60] if not got.equals(want) else ''}".rstrip())


def written_by_gtx(dst, want, want_crs):
    """Checks what geopandas, pyarrow and DuckDB read from the files gtx wrote for `dst`, a
    path without its extension, against `want`."""
    name = dst.name
    parquet = dst.with_suffix(".parquet")
    schema = pq.ParquetFile(parquet).schema
    kinds = [schema.column(i).logical_type.type for i in range(len(schema))]
    check(kinds[-1] == "GEOMETRY", f"{name}.parquet: pyarrow finds Parquet's GEOMETRY type {kinds[-1]}")
    check(pq.read_table(parquet).num_rows == len(want[2]), f"{name}.parquet: pyarrow reads every row")
    for label, got in [
        (f"{name}.parquet by geopandas", frame(gpd.read_parquet(parquet))),
        (f"{name}.parquet by DuckDB", duck(parquet)),
        (f"{name}.arrow by geopandas", frame(gpd.read_feather(dst.with_suffix(".arrow")))),
        (f"{name}.arrow as GeoArrow", frame(gpd.GeoDataFrame.from_arrow(feather.read_table(dst.with_suffix(".arrow"))))),
        (f"{name}.arrows as GeoArrow", frame(gpd.GeoDataFrame.from_arrow(ipc.open_stream(dst.with_suffix(".arrows")).read_all()))),
    ]:
        same_rows(label, got, want)
        same_crs(label, got[0], want_crs)


def written_by_geopandas(gdf, dst):
    """Writes `gdf` as geopandas does in each form beside `dst`, and gives each file with what
    geopandas reads back from it."""
    out = []
    for v in ["0.1.0", "0.4.0", "1.0.0", "1.1.0", "2.0.0"]:
        f = dst.with_name(f"{dst.name}-{v}.parquet")
        gdf.to_parquet(f, schema_version=v)
        out.append(f)
    f = dst.with_name(f"{dst.name}-covering.parquet")
    gdf.to_parquet(f, schema_version="1.1.0", write_covering_bbox=True)
    out.append(f)
    f = dst.with_name(f"{dst.name}-geoarrow.parquet")
    gdf.to_parquet(f, schema_version="1.1.0", geometry_encoding="geoarrow")
    out.append(f)
    f = dst.with_name(f"{dst.name}.feather")
    gdf.to_feather(f)
    out.append(f)
    read = [(f, gpd.read_feather(f) if f.suffix == ".feather" else gpd.read_parquet(f)) for f in out]
    for interleaved in [False, True]:
        f = dst.with_name(f"{dst.name}-geoarrow-{'interleaved' if interleaved else 'separated'}.arrows")
        table = pa.table(gdf.to_arrow(geometry_encoding="geoarrow", interleaved=interleaved))
        with ipc.new_stream(f, table.schema) as w:
            w.write_table(table)
        read.append((f, gpd.GeoDataFrame.from_arrow(ipc.open_stream(f).read_all())))
    return read


def main():
    if not GTX.exists():
        sys.exit("build gtx first: blood build gtx.main -o build/gtx")
    print(pyogrio.__gdal_version_string__ and f"GDAL {pyogrio.__gdal_version_string__}")
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp)
        print("\nWritten by gtx, read by GDAL")
        for name in LAYERS:
            src = NE / f"{name}.geojson"
            want = features(src)
            for ext in ["shp", "fgb", "gpkg"]:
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
        for path in sorted(GDAL.glob("*.shp")) + sorted(GDAL.glob("*.fgb")) + sorted(GDAL.glob("*.gpkg")):
            dst = out / f"gdal-{path.stem}-{path.suffix[1:]}.geojson"
            gtx("convert", path, dst)
            want = features(path)
            got = features(dst)
            label = path.name
            same_rows(label, got, want)

        print("\nGeoParquet and Arrow IPC written by gtx, read by geopandas, pyarrow and DuckDB")
        for name in LAYERS:
            src = NE / f"{name}.geojson"
            for ext in ["parquet", "arrow", "arrows"]:
                gtx("convert", src, out / f"{name}.{ext}")
            written_by_gtx(out / name, features(src), CRS84)
        for crs, want_crs in PROJECTED:
            dst = out / f"countries-{crs.split()[0].strip('+').replace(':', '-').replace('=', '-')}"
            for ext in ["geojson", "parquet", "arrow", "arrows", "gpkg"]:
                gtx("reproject", NE / "countries.geojson", dst.with_suffix(f".{ext}"), "--to", crs)
            want = features(dst.with_suffix(".geojson"))
            written_by_gtx(dst, want, pyproj.CRS(want_crs))
            got = features(dst.with_suffix(".gpkg"))
            label = f"{dst.name}.gpkg by GDAL"
            check(got[3] == [], f"{label}: GDAL reads it without warnings {got[3] if got[3] else ''}".rstrip())
            same_rows(label, got, want)
            same_crs(label, got[0], pyproj.CRS(want_crs))

        print("\nGeoParquet and Arrow IPC written by geopandas, read by gtx")
        for name in LAYERS:
            gdf = gpd.read_file(NE / f"{name}.geojson")
            for crs in [None, 3035]:
                g = gdf if crs is None else gdf.to_crs(crs)
                for path, want in written_by_geopandas(g, out / f"gpd-{name}{'' if crs is None else f'-{crs}'}"):
                    dst = path.with_name(f"{path.name}.geojson")
                    gtx("convert", path, dst)
                    same_rows(f"{path.name}", features(dst), frame(want), "geopandas")
                    r = subprocess.run([str(GTX), "info", path, "--json"], capture_output=True, text=True)
                    code = json.loads(r.stdout)["crs"]["code"]
                    check(code == ("EPSG:4326" if crs is None else "EPSG:3035"), f"{path.name}: gtx finds the CRS {code}")

    print(f"\n{len(failures)} failures" if failures else "\nall checks pass")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
