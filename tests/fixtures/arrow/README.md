# Arrow IPC fixtures

Arrow IPC files and streams written by geopandas 1.2 and pyarrow 27, so that GroundTruth's
reader is tested on GeoArrow as other software writes it.

| File                       | What it holds                                                                |
|----------------------------|------------------------------------------------------------------------------|
| `lakes.feather`            | Natural Earth's lakes, as geopandas writes Feather: WKB, with `geo` metadata |
| `lakes-wkb.arrows`         | the lakes as `geoarrow.wkb`, the CRS as PROJJSON, as an IPC stream           |
| `lakes-geoarrow.arrow`     | the lakes in GeoArrow's native polygons, interleaved, compressed with ZSTD   |
| `lakes-3035.arrow`         | the lakes in EPSG:3035                                                       |
| `native-<type>.arrow`      | each native encoding, separated, with a null and an empty geometry           |
| `interleaved-<type>.arrow` | the same, interleaved                                                        |
| `kinds.arrow`              | every geometry type, some with Z, and a column of each Arrow type (pyarrow)  |
| `wkt.arrow`                | `geoarrow.wkt` geometry, with no CRS (pyarrow)                               |
| `box.arrow`                | `geoarrow.box` geometry (pyarrow)                                            |
| `crs-<form>.arrow`         | the CRS as an authority code, an SRID, WKT2 and not at all (pyarrow)         |
| `spherical.arrow`          | `"edges": "spherical"` (pyarrow)                                             |
| `two-geometries.arrow`     | a primary geometry column and a second one                                   |
| `no-geometry.arrow`        | no geometry at all (pyarrow)                                                 |
| `float16.arrow`            | a half-float column, which GroundTruth does not read (pyarrow)               |
| `string-view.arrow`        | a string-view column, as Polars writes strings (pyarrow)                     |

The columns of `kinds.arrow` are integers of each width, signed and unsigned (an unsigned 64-bit
one with values past the signed range), floats of both widths, a bool, strings small and large,
a dictionary, dates of both units, timestamps in UTC, in a named zone and in none, times,
a duration, a decimal, a UUID, JSON, a list, a fixed-size list, a struct, nulls and a binary
column.

`tools/fixtures/make_arrow_fixtures.py` builds them all:

```sh
uv run --with geopandas --with pyarrow python tools/fixtures/make_arrow_fixtures.py
```

Their data is in the public domain, as Natural Earth's is.
