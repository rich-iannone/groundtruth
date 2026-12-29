"""Build the shapefile, FlatGeobuf and GeoPackage fixtures in tests/fixtures/gdal/, written by GDAL.

Each Natural Earth layer in tests/fixtures/ne/ is written as a shapefile (.shp, .shx, .dbf, .prj,
.cpg), as FlatGeobuf and as a GeoPackage with GDAL's defaults, so GroundTruth's readers are tested
on what most files in the wild look like. Small hand-made layers cover what Natural Earth does not:

    kinds.fgb, kinds.gpkg  every geometry type, a feature with no geometry, a column of each type
    kinds.shp              polygons with holes, a multipolygon, a null shape, every .dbf field type
    z.shp, z.fgb           lines with Z values
    cp1252.shp             names in Windows-1252, which the .cpg says
    places-3857.gpkg       the places in Web Mercator, a CRS of the file's own besides WGS 84
    two.gpkg               the lakes and the rivers, two tables of features in one file

and a layer of each of points with Z, points with M, multipoints with Z and M, lines with M,
and polygons with Z and M, as a shapefile, FlatGeobuf and a GeoPackage (points-z.shp,
points-z.fgb, points-z.gpkg, ...). The GeoPackages say they last changed at the start of 2026,
so that they are the same each time they are built.

With --gdal DIR, ogr2ogr in DIR writes those layers again as GeoParquet in WKB (points-z.parquet,
...) and in GeoArrow's native encoding (points-z-geoarrow.parquet, ...), and as Arrow IPC in
GeoArrow's native encoding (points-z.arrow, ...), keeping their M values. pyogrio's GDAL has
neither the Parquet nor the Arrow driver, so these need GDAL 3.9 or later built with them.

Usage: uv run --with pyogrio --with pyarrow python tools/fixtures/make_gdal_fixtures.py [--gdal DIR]
"""

import argparse
import json
import math
import os
import pathlib
import struct
import subprocess
import tempfile

import numpy as np

import pyogrio
import pyogrio.raw as raw

# When GDAL's GeoPackages say they last changed.
os.environ["OGR_CURRENT_DATE"] = "2026-01-01T00:00:00.000Z"

ROOT = pathlib.Path(__file__).resolve().parents[2]
NE = ROOT / "tests" / "fixtures" / "ne"
OUT = ROOT / "tests" / "fixtures" / "gdal"


def translate(src: pathlib.Path, dst: pathlib.Path, **options) -> None:
    """Copy the layer in `src` to `dst` through Arrow, which keeps GDAL's field types."""
    for old in OUT.glob(dst.stem + ".*"):
        if old.suffix in {".shp", ".shx", ".dbf", ".prj", ".cpg"} and dst.suffix == ".shp":
            old.unlink()
    dst.unlink(missing_ok=True)
    meta, table = raw.read_arrow(src)
    kind = options.pop("geometry_type", meta["geometry_type"])
    raw.write_arrow(table, dst, layer=dst.stem, geometry_name=meta["geometry_name"] or "wkb_geometry",
                    geometry_type=kind, crs=meta["crs"], **options)


def geojson(features) -> pathlib.Path:
    """A temporary GeoJSON file of `(geometry, properties)` pairs."""
    data = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": p, "geometry": g} for g, p in features],
    }
    f = tempfile.NamedTemporaryFile("w", suffix=".geojson", delete=False)
    json.dump(data, f)
    f.close()
    return pathlib.Path(f.name)


def ring(x0, y0, x1, y1, clockwise=False):
    r = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    return r[::-1] if clockwise else r


KINDS = [
    ({"type": "Point", "coordinates": [1.5, 2.5]},
     {"name": "point", "n": 1, "big": 5000000000, "x": 0.5, "ok": True, "day": "2020-01-02", "when": "2020-01-02T03:04:05Z"}),
    ({"type": "LineString", "coordinates": [[0, 0], [1, 1], [2, 0]]},
     {"name": "line", "n": -2, "big": None, "x": -1e300, "ok": False, "day": None, "when": None}),
    ({"type": "Polygon", "coordinates": [ring(0, 0, 10, 10), ring(2, 2, 4, 4, True)]},
     {"name": "polygon with a hole", "n": None, "big": 3, "x": None, "ok": None, "day": "1999-12-31", "when": None}),
    ({"type": "MultiPoint", "coordinates": [[1, 2], [3, 4]]},
     {"name": "multipoint", "n": 4, "big": 4, "x": 4.25, "ok": True, "day": None, "when": None}),
    ({"type": "MultiLineString", "coordinates": [[[0, 0], [1, 0]], [[0, 1], [1, 1], [1, 2]]]},
     {"name": "multilinestring", "n": 5, "big": 5, "x": 5.0, "ok": True, "day": None, "when": None}),
    ({"type": "MultiPolygon", "coordinates": [[ring(0, 0, 1, 1)], [ring(5, 5, 9, 9), ring(6, 6, 7, 7, True)]]},
     {"name": "multipolygon", "n": 6, "big": 6, "x": 6.5, "ok": False, "day": None, "when": None}),
    ({"type": "GeometryCollection", "geometries": [
        {"type": "Point", "coordinates": [7, 7]},
        {"type": "LineString", "coordinates": [[7, 7], [8, 8]]},
    ]},
     {"name": "collection", "n": 7, "big": 7, "x": 7.0, "ok": True, "day": None, "when": None}),
    (None,
     {"name": "no geometry", "n": 8, "big": 8, "x": 8.0, "ok": True, "day": None, "when": None}),
]

POLYGONS = [
    ({"type": "Polygon", "coordinates": [ring(0, 0, 10, 10), ring(2, 2, 4, 4, True), ring(6, 6, 8, 8, True)]},
     {"name": "two holes", "n": 1, "big": 5000000000, "x": 0.5, "ok": True, "day": "2020-01-02"}),
    ({"type": "MultiPolygon", "coordinates": [[ring(20, 0, 30, 10), ring(22, 2, 24, 4, True)], [ring(40, 0, 41, 1)]]},
     {"name": "multipolygon", "n": -2, "big": None, "x": -12.125, "ok": False, "day": None}),
    (None,
     {"name": "", "n": None, "big": 3, "x": None, "ok": None, "day": "1999-12-31"}),
]

Z_LINES = [
    ({"type": "LineString", "coordinates": [[0, 0, 10], [1, 1, 20], [2, 0, 30]]}, {"name": "up"}),
    ({"type": "MultiLineString", "coordinates": [[[0, 5, 1], [1, 5, 2]], [[2, 5, 3], [3, 5, 4]]]}, {"name": "two"}),
]

# FlatGeobuf layers have one geometry type, or none, and GDAL writes Z only for a typed layer.
Z_MULTI = [
    ({"type": "MultiLineString", "coordinates": [Z_LINES[0][0]["coordinates"]]}, {"name": "up"}),
    Z_LINES[1],
]

# Layers with Z and M, each a name, the ordinates it has, GDAL's name for its geometry type, and
# its features: a geometry of (kind, positions), or None, and a name.
ZM = [
    ("points-z", "Z", "Point Z", [
        (("Point", [1, 2, 3]), "a"),
        (None, "none"),
        (("Point", [4, 5, -6.5]), "b"),
    ]),
    ("points-m", "M", "PointM", [
        (("Point", [1, 2, 10]), "a"),
        (("Point", [4, 5, 20.25]), "b"),
    ]),
    ("multipoints-zm", "ZM", "Measured 3D MultiPoint", [
        (("MultiPoint", [[0, 0, 1, 2], [1, 1, 3, 4]]), "two"),
        (("MultiPoint", [[5, 5, 6, 7]]), "one"),
    ]),
    ("lines-m", "M", "Measured LineString", [
        (("LineString", [[0, 0, 0], [1, 1, 1.5], [2, 0, 3]]), "up"),
        (("LineString", [[0, 5, 10], [3, 5, 7]]), "down"),
    ]),
    ("polygons-zm", "ZM", "Measured 3D Polygon", [
        (("Polygon", [
            [[0, 0, 1, 0], [0, 10, 2, 1], [10, 10, 3, 2], [10, 0, 4, 3], [0, 0, 1, 4]],
            [[2, 2, 5, 0], [4, 2, 6, 1], [4, 4, 7, 2], [2, 4, 8, 3], [2, 2, 5, 4]],
        ]), "with a hole"),
        (("Polygon", [[[20, 0, 9, 9], [20, 1, 9, 9], [21, 1, 9, 9], [21, 0, 9, 9], [20, 0, 9, 9]]]), "square"),
    ]),
]

WKB_CODES = {"Point": 1, "LineString": 2, "Polygon": 3, "MultiPoint": 4, "MultiLineString": 5, "MultiPolygon": 6}
WKB_DIMS = {"": 0, "Z": 1000, "M": 2000, "ZM": 3000}


def wkb(g, dims) -> bytes:
    """`g`, a (kind, positions) pair, as little-endian ISO WKB with the ordinates `dims` names."""
    kind, c = g
    out = struct.pack("<BI", 1, WKB_CODES[kind] + WKB_DIMS[dims])
    pos = lambda p: struct.pack(f"<{len(p)}d", *p)
    seq = lambda ps: struct.pack("<I", len(ps)) + b"".join(pos(p) for p in ps)
    if kind == "Point":
        return out + pos(c)
    if kind == "LineString":
        return out + seq(c)
    if kind == "Polygon":
        return out + struct.pack("<I", len(c)) + b"".join(seq(r) for r in c)
    return out + struct.pack("<I", len(c)) + b"".join(wkb((kind[5:], p), dims) for p in c)


def write_zm(dst: pathlib.Path, dims: str, kind: str, features) -> None:
    """A layer of `features` with Z or M, written by GDAL from WKB."""
    for old in OUT.glob(dst.stem + ".*"):
        if old.suffix == dst.suffix or (dst.suffix == ".shp" and old.suffix in {".shx", ".dbf", ".prj", ".cpg"}):
            old.unlink()
    geoms = np.array([None if g is None else wkb(g, dims) for g, _ in features], dtype=object)
    names = np.array([n for _, n in features], dtype=object)
    # GDAL indexes only features with geometry, so a layer with one it lacks has no index.
    options = {"SPATIAL_INDEX": "NO"} if dst.suffix == ".fgb" and any(g is None for g, _ in features) else {}
    raw.write(dst, geoms, [names], ["name"], layer=dst.stem, geometry_type=kind, crs="EPSG:4326", layer_options=options)


CP1252 = [
    ({"type": "Point", "coordinates": [-46.63, -23.55]}, {"name": "São Paulo"}),
    ({"type": "Point", "coordinates": [8.54, 47.37]}, {"name": "Zürich"}),
    ({"type": "Point", "coordinates": [4.35, 50.85]}, {"name": "€ “quotes”"}),
]


def web_mercator(src: pathlib.Path, dst: pathlib.Path) -> None:
    """The points in `src` in Web Mercator (EPSG:3857), as a GeoPackage."""
    dst.unlink(missing_ok=True)
    meta, table = raw.read_arrow(src)
    r = 6378137.0
    geoms = []
    for g in table.column(meta["geometry_name"] or "wkb_geometry").to_pylist():
        lon, lat = struct.unpack_from("<2d", g, 5)
        x = r * math.radians(lon)
        y = r * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
        geoms.append(struct.pack("<BI2d", 1, 1, x, y))
    fields = [n for n in table.column_names if n != (meta["geometry_name"] or "wkb_geometry")]
    columns = [table.column(n).to_numpy(zero_copy_only=False) for n in fields]
    raw.write(dst, np.array(geoms, dtype=object), columns, fields, layer=dst.stem, geometry_type="Point", crs="EPSG:3857")


def write_arrow_zm(ogr2ogr: str, name: str) -> None:
    """The layer `name` as GeoParquet and Arrow IPC, copied by ogr2ogr from its shapefile.

    GDAL writes only x and y to Parquet and Arrow unless told to write every ordinate."""
    env = dict(os.environ, OGR_PARQUET_ALLOW_ALL_DIMS="YES", OGR_ARROW_ALLOW_ALL_DIMS="YES")
    src = str(OUT / f"{name}.shp")
    for dst, options in [
        (f"{name}.parquet", ["-lco", "GEOMETRY_ENCODING=WKB"]),
        (f"{name}-geoarrow.parquet", ["-lco", "GEOMETRY_ENCODING=GEOARROW"]),
        (f"{name}.arrow", ["-lco", "GEOMETRY_ENCODING=GEOARROW"]),
    ]:
        (OUT / dst).unlink(missing_ok=True)
        subprocess.run([ogr2ogr, *options, "-nln", name, str(OUT / dst), src], check=True, env=env)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--gdal", default="", help="the directory ogr2ogr is in, to write GeoParquet and Arrow")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ["countries", "lakes", "rivers", "places"]:
        src = NE / f"{name}.geojson"
        translate(src, OUT / f"{name}.shp")
        translate(src, OUT / f"{name}.fgb")
        translate(src, OUT / f"{name}.gpkg")
    web_mercator(NE / "places.geojson", OUT / "places-3857.gpkg")
    (OUT / "two.gpkg").unlink(missing_ok=True)
    for name in ["lakes", "rivers"]:
        meta, table = raw.read_arrow(NE / f"{name}.geojson")
        raw.write_arrow(table, OUT / "two.gpkg", layer=name, geometry_name=meta["geometry_name"] or "wkb_geometry",
                        geometry_type=meta["geometry_type"], crs=meta["crs"])
    kinds = geojson(KINDS)
    # GDAL indexes only features with geometry, so a layer with one it lacks has no index.
    translate(kinds, OUT / "kinds.fgb", layer_options={"SPATIAL_INDEX": "NO"})
    translate(kinds, OUT / "kinds.gpkg")
    translate(geojson(POLYGONS), OUT / "kinds.shp", geometry_type="Polygon")
    z = geojson(Z_LINES)
    translate(z, OUT / "z.shp", geometry_type="MultiLineString Z")
    translate(geojson(Z_MULTI), OUT / "z.fgb", geometry_type="MultiLineString Z")
    translate(geojson(CP1252), OUT / "cp1252.shp", encoding="cp1252")
    for name, dims, kind, features in ZM:
        write_zm(OUT / f"{name}.shp", dims, kind, features)
        write_zm(OUT / f"{name}.fgb", dims, kind, features)
        write_zm(OUT / f"{name}.gpkg", dims, kind, features)
        if args.gdal:
            write_arrow_zm(str(pathlib.Path(args.gdal) / "ogr2ogr"), name)
    for f in sorted(OUT.iterdir()):
        print(f.name, f.stat().st_size)
    print(pyogrio.read_info(OUT / "cp1252.shp")["encoding"])


if __name__ == "__main__":
    main()
