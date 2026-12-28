"""Build the shapefile and FlatGeobuf fixtures in tests/fixtures/gdal/, written by GDAL.

Each Natural Earth layer in tests/fixtures/ne/ is written as a shapefile (.shp, .shx, .dbf, .prj,
.cpg) and as FlatGeobuf with GDAL's defaults, so GroundTruth's readers are tested on what most
files in the wild look like. Small hand-made layers cover what Natural Earth does not:

    kinds.fgb    every geometry type, a feature with no geometry, and a column of each type
    kinds.shp    polygons with holes, a multipolygon, a null shape, and every .dbf field type
    z.shp, z.fgb lines with Z values
    cp1252.shp   names in Windows-1252, which the .cpg says

Usage: uv run --with pyogrio --with pyarrow python tools/fixtures/make_gdal_fixtures.py
"""

import json
import pathlib
import tempfile

import pyogrio
import pyogrio.raw as raw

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

CP1252 = [
    ({"type": "Point", "coordinates": [-46.63, -23.55]}, {"name": "São Paulo"}),
    ({"type": "Point", "coordinates": [8.54, 47.37]}, {"name": "Zürich"}),
    ({"type": "Point", "coordinates": [4.35, 50.85]}, {"name": "€ “quotes”"}),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ["countries", "lakes", "rivers", "places"]:
        src = NE / f"{name}.geojson"
        translate(src, OUT / f"{name}.shp")
        translate(src, OUT / f"{name}.fgb")
    kinds = geojson(KINDS)
    # GDAL indexes only features with geometry, so a layer with one it lacks has no index.
    translate(kinds, OUT / "kinds.fgb", layer_options={"SPATIAL_INDEX": "NO"})
    translate(geojson(POLYGONS), OUT / "kinds.shp", geometry_type="Polygon")
    z = geojson(Z_LINES)
    translate(z, OUT / "z.shp", geometry_type="MultiLineString Z")
    translate(geojson(Z_MULTI), OUT / "z.fgb", geometry_type="MultiLineString Z")
    translate(geojson(CP1252), OUT / "cp1252.shp", encoding="cp1252")
    for f in sorted(OUT.iterdir()):
        print(f.name, f.stat().st_size)
    print(pyogrio.read_info(OUT / "cp1252.shp")["encoding"])


if __name__ == "__main__":
    main()
