"""Build the GeoParquet fixtures in tests/fixtures/geoparquet/, written by geopandas, DuckDB and
pyarrow.

    lakes-<version>.parquet   Natural Earth's lakes, as geopandas writes each GeoParquet version
    lakes-3035.parquet        the lakes projected to EPSG:3035 (2.0.0, PROJJSON in both places)
    lakes-covering.parquet    the lakes with a covering `bbox` column (1.1.0)
    lakes-geoarrow.parquet    the lakes in GeoArrow's native polygon encoding (1.1.0)
    native-<type>.parquet     each native encoding, with a null and an empty geometry (1.1.0)
    two-geometries.parquet    a primary and a second geometry column (1.1.0)
    kinds.parquet             every geometry type and a column of each Arrow type (1.1.0, pyarrow)
    spherical.parquet         `"edges": "spherical"` (1.1.0, pyarrow)
    crs-null.parquet          `"crs": null`, a CRS the file does not know (1.1.0, pyarrow)
    no-geometry.parquet       plain Parquet, with no geometry at all (pyarrow)
    duck-1.0.0.parquet        DuckDB's default: GeoParquet 1.0 metadata, no logical type
    duck-2.0.0.parquet        DuckDB's GeoParquet 2.0: metadata and the GEOMETRY logical type
    duck-none.parquet         DuckDB's GEOMETRY logical type with no GeoParquet metadata

GDAL is not among the writers: the GDAL in pyogrio's wheels is built without its Parquet driver.

Usage: uv run --with geopandas --with pyarrow --with duckdb python tools/fixtures/make_geoparquet_fixtures.py
"""

import datetime as dt
import decimal
import json
import pathlib

import duckdb
import geopandas as gpd
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely.geometry import (GeometryCollection, LineString, MultiLineString, MultiPoint, MultiPolygon, Point,
                              Polygon)

ROOT = pathlib.Path(__file__).resolve().parents[2]
NE = ROOT / "tests" / "fixtures" / "ne"
OUT = ROOT / "tests" / "fixtures" / "geoparquet"


def ring(x0, y0, x1, y1, clockwise=False):
    r = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return r[::-1] if clockwise else r


def lakes() -> None:
    gdf = gpd.read_file(NE / "lakes.geojson")
    for v in ["0.1.0", "0.4.0", "1.0.0", "1.1.0", "2.0.0"]:
        gdf.to_parquet(OUT / f"lakes-{v}.parquet", schema_version=v)
    gdf.to_crs(3035).to_parquet(OUT / "lakes-3035.parquet", schema_version="2.0.0")
    gdf.to_parquet(OUT / "lakes-covering.parquet", schema_version="1.1.0", write_covering_bbox=True)
    gdf.to_parquet(OUT / "lakes-geoarrow.parquet", schema_version="1.1.0", geometry_encoding="geoarrow")


NATIVE = {
    "point": [Point(1, 2), None, Point(), Point(-3.5, 4.25)],
    "linestring": [LineString([(0, 0), (1, 1), (2, 0)]), None, LineString(), LineString([(5, 5), (6, 7)])],
    "polygon": [Polygon(ring(0, 0, 10, 10), [ring(2, 2, 4, 4, True)]), None, Polygon(), Polygon(ring(20, 20, 21, 21))],
    "multipoint": [MultiPoint([(1, 2), (3, 4)]), None, MultiPoint(), MultiPoint([(5, 6)])],
    "multilinestring": [MultiLineString([[(0, 0), (1, 0)], [(0, 1), (1, 1), (1, 2)]]), None, MultiLineString(),
                        MultiLineString([[(9, 9), (8, 8)]])],
    "multipolygon": [MultiPolygon([Polygon(ring(0, 0, 1, 1)), Polygon(ring(5, 5, 9, 9), [ring(6, 6, 7, 7, True)])]),
                     None, MultiPolygon(), MultiPolygon([Polygon(ring(-1, -1, 0, 0))])],
}


def native() -> None:
    for name, geoms in NATIVE.items():
        gdf = gpd.GeoDataFrame({"n": list(range(1, len(geoms) + 1))}, geometry=geoms, crs="EPSG:4326")
        gdf.to_parquet(OUT / f"native-{name}.parquet", schema_version="1.1.0", geometry_encoding="geoarrow")


def two_geometries() -> None:
    gdf = gpd.GeoDataFrame({"name": ["a", "b"], "centre": gpd.GeoSeries([Point(0.5, 0.5), None], crs="EPSG:3857")},
                           geometry=[Polygon(ring(0, 0, 1, 1)), Point(5, 5)], crs="EPSG:3857")
    gdf.to_parquet(OUT / "two-geometries.parquet", schema_version="1.1.0")


KINDS = [
    Point(1.5, 2.5),
    LineString([(0, 0), (1, 1), (2, 0)]),
    Polygon(ring(0, 0, 10, 10), [ring(2, 2, 4, 4, True)]),
    MultiPoint([(1, 2), (3, 4)]),
    MultiLineString([[(0, 0), (1, 0)], [(0, 1), (1, 1), (1, 2)]]),
    MultiPolygon([Polygon(ring(0, 0, 1, 1)), Polygon(ring(5, 5, 9, 9), [ring(6, 6, 7, 7, True)])]),
    GeometryCollection([Point(7, 7), LineString([(7, 7), (8, 8)])]),
    None,
    Point(),
    shapely.from_wkt("POINT Z (1 2 3)"),
]


def geo_metadata(table: pa.Table, column: str, **extra) -> dict:
    geoms = [shapely.from_wkb(b) for b in table.column(column).to_pylist() if b is not None]
    types = sorted({g.geom_type + (" Z" if g.has_z else "") for g in geoms if not g.is_empty})
    bounds = shapely.total_bounds([g for g in geoms if not g.is_empty])
    col = {"encoding": "WKB", "geometry_types": types, "bbox": [float(b) for b in bounds]}
    col.update(extra)
    return {"version": "1.1.0", "primary_column": column, "columns": {column: col}}


def write_geo(name: str, table: pa.Table, geo: dict) -> None:
    table = table.replace_schema_metadata({"geo": json.dumps(geo)})
    pq.write_table(table, OUT / f"{name}.parquet")


def kinds() -> None:
    n = len(KINDS)
    utc = dt.timezone.utc
    t = pa.table({
        "name": pa.array([g.geom_type if g is not None else None for g in KINDS]),
        "n": pa.array([i if i != 2 else None for i in range(n)], pa.int32()),
        "big": pa.array([2**63 + i if i % 3 == 0 else i for i in range(n)], pa.uint64()),
        "x": pa.array([i / 4 if i != 1 else None for i in range(n)]),
        "ok": pa.array([i % 2 == 0 if i != 3 else None for i in range(n)]),
        "day": pa.array([dt.date(2020, 1, 2) + dt.timedelta(days=400 * i) if i != 4 else None for i in range(n)]),
        "when": pa.array([dt.datetime(2020, 1, 2, 3, 4, 5, 6000 * i, utc) if i != 5 else None for i in range(n)],
                         pa.timestamp("ms", "UTC")),
        "local": pa.array([dt.datetime(1969, 12, 31, 23, 59, 59) + dt.timedelta(seconds=i) for i in range(n)],
                          pa.timestamp("us")),
        "clock": pa.array([dt.time(i, 30, 15) for i in range(n)], pa.time32("s")),
        "price": pa.array([decimal.Decimal(f"{i * 125 - 300}.25") for i in range(n)], pa.decimal128(12, 2)),
        "half": pa.array([i / 2 - 1 for i in range(n)], pa.float16()),
        "uuid": pa.array([bytes([i] * 16) for i in range(n)], pa.uuid()),
        "tags": pa.array([[f"t{j}" for j in range(i % 3)] if i != 6 else None for i in range(n)],
                         pa.list_(pa.string())),
        "info": pa.array([{"a": i, "b": f"b{i}"} if i != 7 else None for i in range(n)],
                         pa.struct([("a", pa.int64()), ("b", pa.string())])),
        "attrs": pa.array([[("k", i)] for i in range(n)], pa.map_(pa.string(), pa.int64())),
        "blob": pa.array([bytes([i]) for i in range(n)], pa.binary()),
        "geometry": pa.array([shapely.to_wkb(g, output_dimension=3) if g is not None else None for g in KINDS]),
    })
    write_geo("kinds", t, geo_metadata(t, "geometry", crs=json.loads(gpd.GeoSeries([], crs="EPSG:4326").crs.to_json())))


def small() -> pa.Table:
    geoms = [Point(1, 2), Polygon(ring(0, 0, 1, 1)), None]
    return pa.table({
        "name": pa.array(["a", "b", None]),
        "geometry": pa.array([shapely.to_wkb(g) if g is not None else None for g in geoms]),
    })


def handmade() -> None:
    t = small()
    write_geo("spherical", t, geo_metadata(t, "geometry", edges="spherical"))
    write_geo("crs-null", t, geo_metadata(t, "geometry", crs=None))
    pq.write_table(pa.table({"name": ["a", "b"], "n": [1, 2]}), OUT / "no-geometry.parquet", store_schema=False)


def duck() -> None:
    c = duckdb.connect()
    c.sql("INSTALL spatial; LOAD spatial")
    c.sql("""create table t as select * from (values
        (1, 'a', 1.5, true, ST_GeomFromText('POINT (1 2)')),
        (2, null, null, false, ST_GeomFromText('POLYGON ((0 0, 1 0, 1 1, 0 0))')),
        (3, 'c', 2.5, null, null),
        (4, 'd', -0.5, true, ST_GeomFromText('MULTILINESTRING ((0 0, 1 1), (2 2, 3 3))'))) v(n, name, x, ok, geom)""")
    c.sql(f"COPY t TO '{OUT / 'duck-1.0.0.parquet'}'")
    c.sql(f"COPY t TO '{OUT / 'duck-2.0.0.parquet'}' (GEOPARQUET_VERSION 'V2')")
    c.sql(f"COPY t TO '{OUT / 'duck-none.parquet'}' (GEOPARQUET_VERSION 'NONE')")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.parquet"):
        old.unlink()
    lakes()
    native()
    two_geometries()
    kinds()
    handmade()
    duck()
    for f in sorted(OUT.glob("*.parquet")):
        print(f.relative_to(ROOT), f.stat().st_size)


if __name__ == "__main__":
    main()
