"""Build the Arrow IPC fixtures in tests/fixtures/arrow/, written by geopandas and pyarrow.

    lakes.feather             Natural Earth's lakes as geopandas writes Feather: `geoarrow.wkb`,
                              with the GeoParquet `geo` metadata too (LZ4)
    lakes-wkb.arrows          the lakes as geopandas' `to_arrow` gives them, `geoarrow.wkb` with a
                              PROJJSON CRS, as an IPC stream
    lakes-geoarrow.arrow      the lakes in GeoArrow's native polygons, interleaved (ZSTD)
    lakes-3035.arrow          the lakes in EPSG:3035, `geoarrow.wkb`
    native-<type>.arrow       each native encoding, separated, with a null and an empty geometry
    interleaved-<type>.arrow  the same, interleaved
    kinds.arrow               every geometry type, some with Z, and a column of each Arrow type
                              GroundTruth reads, as an IPC file without compression
    wkt.arrow                 `geoarrow.wkt` geometry
    box.arrow                 `geoarrow.box` geometry
    crs-<form>.arrow          a CRS as an authority code, an SRID, WKT2 and none at all
    spherical.arrow           `"edges": "spherical"`
    two-geometries.arrow      a primary and a second geometry column
    no-geometry.arrow         no geometry at all
    float16.arrow             a half-float column, which GroundTruth does not read
    string-view.arrow         a string-view column, as Polars writes strings

Usage: uv run --with geopandas --with pyarrow python tools/fixtures/make_arrow_fixtures.py
"""

import datetime as dt
import decimal
import json
import pathlib

import geopandas as gpd
import numpy as np
import pyarrow as pa
import pyarrow.feather as feather
import pyarrow.ipc as ipc
import shapely
from shapely.geometry import (GeometryCollection, LineString, MultiLineString, MultiPoint, MultiPolygon, Point,
                              Polygon)

ROOT = pathlib.Path(__file__).resolve().parents[2]
NE = ROOT / "tests" / "fixtures" / "ne"
OUT = ROOT / "tests" / "fixtures" / "arrow"


def ring(x0, y0, x1, y1, clockwise=False):
    r = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return r[::-1] if clockwise else r


def write_file(name: str, table: pa.Table, compression: str = "uncompressed") -> None:
    feather.write_feather(table, OUT / name, compression=compression)


def write_stream(name: str, table: pa.Table) -> None:
    with ipc.new_stream(OUT / name, table.schema) as w:
        w.write_table(table)


def lakes() -> None:
    gdf = gpd.read_file(NE / "lakes.geojson")
    gdf.to_feather(OUT / "lakes.feather")
    write_stream("lakes-wkb.arrows", pa.table(gdf.to_arrow(geometry_encoding="WKB")))
    write_file("lakes-geoarrow.arrow", pa.table(gdf.to_arrow(geometry_encoding="geoarrow", interleaved=True)), "zstd")
    write_file("lakes-3035.arrow", pa.table(gdf.to_crs(3035).to_arrow(geometry_encoding="WKB")))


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
        for interleaved, prefix in [(False, "native"), (True, "interleaved")]:
            t = pa.table(gdf.to_arrow(geometry_encoding="geoarrow", interleaved=interleaved))
            write_file(f"{prefix}-{name}.arrow", t)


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


def wkb_field(name: str, crs: object = None, **extra) -> pa.Field:
    meta = dict(extra)
    if crs is not None:
        meta["crs"] = crs
    return pa.field(name, pa.binary(), metadata={"ARROW:extension:name": "geoarrow.wkb",
                                                 "ARROW:extension:metadata": json.dumps(meta)})


def projjson(code: str) -> dict:
    return json.loads(gpd.GeoSeries([], crs=code).crs.to_json())


def wkb_table(columns: dict, geoms: list, field: pa.Field) -> pa.Table:
    wkb = pa.array([shapely.to_wkb(g, output_dimension=3) if g is not None else None for g in geoms], pa.binary())
    t = pa.table(columns)
    return t.append_column(field, wkb)


def kinds() -> None:
    n = len(KINDS)
    utc = dt.timezone.utc
    names = pa.array([g.geom_type if g is not None else None for g in KINDS])
    columns = {
        "name": names,
        "i8": pa.array([i - 5 for i in range(n)], pa.int8()),
        "i16": pa.array([i * 1000 for i in range(n)], pa.int16()),
        "n": pa.array([i if i != 2 else None for i in range(n)], pa.int32()),
        "i64": pa.array([-(2**63) + i for i in range(n)], pa.int64()),
        "u8": pa.array([250 + i % 6 for i in range(n)], pa.uint8()),
        "u32": pa.array([2**32 - 1 - i for i in range(n)], pa.uint32()),
        "big": pa.array([2**63 + i if i % 3 == 0 else i for i in range(n)], pa.uint64()),
        "f32": pa.array([i / 4 for i in range(n)], pa.float32()),
        "x": pa.array([i / 4 if i != 1 else None for i in range(n)]),
        "ok": pa.array([i % 2 == 0 if i != 3 else None for i in range(n)]),
        "large": pa.array([f"l{i}" for i in range(n)], pa.large_string()),
        "cat": pa.array([["a", "b", "c"][i % 3] if i != 4 else None for i in range(n)]).dictionary_encode(),
        "day": pa.array([dt.date(2020, 1, 2) + dt.timedelta(days=400 * i) if i != 4 else None for i in range(n)]),
        "day64": pa.array([dt.date(1969, 12, 31) + dt.timedelta(days=i) for i in range(n)], pa.date64()),
        "when": pa.array([dt.datetime(2020, 1, 2, 3, 4, 5, 6000 * i, utc) if i != 5 else None for i in range(n)],
                         pa.timestamp("ms", "UTC")),
        "zoned": pa.array([dt.datetime(2020, 6, 1, 12, 0, i, tzinfo=utc) for i in range(n)],
                          pa.timestamp("s", "Europe/Paris")),
        "local": pa.array([dt.datetime(1969, 12, 31, 23, 59, 59) + dt.timedelta(seconds=i) for i in range(n)],
                          pa.timestamp("us")),
        "nanos": pa.array([1_600_000_000_123_456_789 + i for i in range(n)], pa.timestamp("ns")),
        "clock": pa.array([dt.time(i, 30, 15) for i in range(n)], pa.time32("s")),
        "clock_ns": pa.array([(i * 3600 + 1) * 10**9 + 5 for i in range(n)], pa.time64("ns")),
        "wait": pa.array([dt.timedelta(seconds=90, milliseconds=500 * i) if i != 6 else None for i in range(n)],
                         pa.duration("ms")),
        "price": pa.array([decimal.Decimal(f"{i * 125 - 300}.25") for i in range(n)], pa.decimal128(12, 2)),
        "uuid": pa.array([bytes([i] * 16) for i in range(n)], pa.uuid()),
        "doc": pa.array(['{"a": [1, 2]}' if i % 2 == 0 else "3" for i in range(n)], pa.json_(pa.string())),
        "tags": pa.array([[f"t{j}" for j in range(i % 3)] if i != 6 else None for i in range(n)],
                         pa.list_(pa.string())),
        "pair": pa.array([[i, -i] for i in range(n)], pa.list_(pa.int64(), 2)),
        "info": pa.array([{"a": i, "b": f"b{i}"} if i != 7 else None for i in range(n)],
                         pa.struct([("a", pa.int64()), ("b", pa.string())])),
        "nothing": pa.nulls(n),
        "blob": pa.array([bytes([i]) for i in range(n)], pa.binary()),
    }
    write_file("kinds.arrow", wkb_table(columns, KINDS, wkb_field("geometry", projjson("EPSG:4326"),
                                                                    crs_type="projjson")))


def small_geoms() -> list:
    return [Point(1, 2), Polygon(ring(0, 0, 1, 1)), None]


def handmade() -> None:
    geoms = small_geoms()
    names = {"name": pa.array(["a", "b", None])}
    wkt = pa.array([g.wkt if g is not None else None for g in geoms])
    wkt_field = pa.field("geometry", pa.string(), metadata={"ARROW:extension:name": "geoarrow.wkt",
                                                            "ARROW:extension:metadata": "{}"})
    write_file("wkt.arrow", pa.table(names).append_column(wkt_field, wkt))
    boxes = pa.array([{"xmin": 0.0, "ymin": 1.0, "xmax": 2.0, "ymax": 3.0}, None, {"xmin": -1.0, "ymin": -1.0,
                      "xmax": 1.0, "ymax": 1.0}], pa.struct([(k, pa.float64()) for k in ["xmin", "ymin", "xmax", "ymax"]]))
    box_field = pa.field("bounds", boxes.type, metadata={"ARROW:extension:name": "geoarrow.box",
                                                         "ARROW:extension:metadata": json.dumps({"crs": "OGC:CRS84"})})
    write_file("box.arrow", pa.table(names).append_column(box_field, boxes))
    wkt2 = gpd.GeoSeries([], crs="EPSG:3035").crs.to_wkt()
    forms = {
        "code": wkb_field("geometry", "EPSG:3857", crs_type="authority_code"),
        "srid": wkb_field("geometry", "3857", crs_type="srid"),
        "wkt": wkb_field("geometry", wkt2, crs_type="wkt2:2019"),
        "none": wkb_field("geometry"),
    }
    for form, field in forms.items():
        write_file(f"crs-{form}.arrow", wkb_table(names, geoms, field))
    write_file("spherical.arrow", wkb_table(names, geoms, wkb_field("geometry", projjson("OGC:CRS84"),
                                                                     edges="spherical")))
    gdf = gpd.GeoDataFrame({"name": ["a", "b"], "centre": gpd.GeoSeries([Point(0.5, 0.5), None], crs="EPSG:3857")},
                           geometry=[Polygon(ring(0, 0, 1, 1)), Point(5, 5)], crs="EPSG:3857")
    write_file("two-geometries.arrow", pa.table(gdf.to_arrow(geometry_encoding="WKB")))
    write_file("no-geometry.arrow", pa.table({"name": ["a", "b"], "n": [1, 2]}))
    write_file("float16.arrow", pa.table({"name": ["a", "b"], "half": pa.array(np.array([0.5, 1.5], np.float16))}))
    write_file("string-view.arrow", pa.table({"n": [1, 2], "name": pa.array(["a", "b"], pa.string_view())}))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in list(OUT.glob("*.arrow")) + list(OUT.glob("*.arrows")) + list(OUT.glob("*.feather")):
        old.unlink()
    lakes()
    native()
    kinds()
    handmade()
    for f in sorted(OUT.iterdir()):
        if f.suffix != ".md":
            print(f.relative_to(ROOT), f.stat().st_size)


if __name__ == "__main__":
    main()
