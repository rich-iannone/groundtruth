# GeoParquet fixtures

GeoParquet files written by geopandas 1.2, pyarrow 27 and DuckDB 2.0, so that GroundTruth's
reader is tested on every version of GeoParquet as other software writes it.

| File                      | What it holds                                                                 |
|---------------------------|-------------------------------------------------------------------------------|
| `lakes-<version>.parquet` | Natural Earth's lakes, as geopandas writes GeoParquet 0.1, 0.4, 1.0, 1.1, 2.0 |
| `lakes-3035.parquet`      | the lakes in EPSG:3035, GeoParquet 2.0, the CRS as PROJJSON in both places    |
| `lakes-covering.parquet`  | the lakes with a covering `bbox` column (1.1)                                 |
| `lakes-geoarrow.parquet`  | the lakes in GeoArrow's native polygon encoding (1.1)                         |
| `native-<type>.parquet`   | each native encoding, with a null and an empty geometry (1.1)                 |
| `two-geometries.parquet`  | a primary geometry column and a second one (1.1)                              |
| `kinds.parquet`           | every geometry type, some with Z, and a column of each Arrow type (pyarrow)   |
| `spherical.parquet`       | `"edges": "spherical"` (pyarrow)                                              |
| `crs-null.parquet`        | `"crs": null`, a CRS the file says it does not know (pyarrow)                 |
| `no-geometry.parquet`     | plain Parquet with no geometry (pyarrow)                                      |
| `duck-1.0.0.parquet`      | DuckDB's default: GeoParquet 1.0 metadata, no logical type                    |
| `duck-2.0.0.parquet`      | DuckDB's GeoParquet 2.0: the metadata and Parquet's `GEOMETRY` type           |
| `duck-none.parquet`       | DuckDB's `GEOMETRY` type with no GeoParquet metadata                          |

The columns of `kinds.parquet` are a string, a 32-bit integer, an unsigned 64-bit integer with
values past the signed range, a double, a bool, a date, a timestamp in UTC and one in no time
zone, a time, a decimal, a half float, a UUID, a list, a struct, a map and a binary column.
GDAL is not among the writers: the GDAL in pyogrio's wheels is built without its Parquet driver.

`tools/fixtures/make_geoparquet_fixtures.py` builds them all:

```sh
uv run --with geopandas --with pyarrow --with duckdb python tools/fixtures/make_geoparquet_fixtures.py
```

Their data is in the public domain, as Natural Earth's is.
