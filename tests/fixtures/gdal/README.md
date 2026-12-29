# GDAL fixtures

Shapefiles and FlatGeobuf files written by GDAL 3.12, and GeoParquet and Arrow IPC files written
by GDAL 3.13, so that GroundTruth's readers are tested on files as most software writes them,
not only on files GroundTruth wrote itself.

The four Natural Earth layers in `../ne/` are each written as a shapefile (`.shp`, `.shx`,
`.dbf`, `.prj`, `.cpg`) and as FlatGeobuf with GDAL's defaults: shells clockwise in the
shapefiles, and the features in Hilbert order behind a spatial index in the FlatGeobuf files.
A few small hand-made layers cover what Natural Earth does not:

| File         | What it holds                                                                    |
|--------------|----------------------------------------------------------------------------------|
| `kinds.fgb`  | every geometry type, a feature with no geometry, a column of each type; no index |
| `kinds.shp`  | a polygon with two holes, a multipolygon, a null shape, and each `.dbf` type      |
| `z.shp`      | a line and a multiline with Z values                                             |
| `z.fgb`      | the same lines, as multilines, since a FlatGeobuf file with Z has one type      |
| `cp1252.shp` | names in Windows-1252, which the `.cpg` says                                     |

Five more layers have Z or M values, or both. Each is written as a shapefile, as FlatGeobuf, as
GeoParquet in WKB (`.parquet`) and in GeoArrow's native encoding (`-geoarrow.parquet`), and as
Arrow IPC in GeoArrow's native encoding (`.arrow`):

| Layer            | What it holds                                                                |
|------------------|------------------------------------------------------------------------------|
| `points-z`       | points with Z, and a feature with no geometry                                |
| `points-m`       | points with M                                                                |
| `multipoints-zm` | multipoints with Z and M                                                     |
| `lines-m`        | lines with M                                                                 |
| `polygons-zm`    | polygons with Z and M, one with a hole whose last M is not its first        |

GDAL writes only X and Y to GeoParquet and Arrow unless `OGR_PARQUET_ALLOW_ALL_DIMS` and
`OGR_ARROW_ALLOW_ALL_DIMS` are set, as they were for these. It turns polygons counterclockwise
in WKB GeoParquet, but leaves them as they are in the native encoding and in Arrow.

The `.dbf` of `kinds.shp` has a character field, integers as `N` fields 9 and 18 wide, a real
as `N` 24.15, a logical and a date, with GDAL's encodings of null in each: blanks, asterisks,
`?` and `00000000`.

`tools/fixtures/make_gdal_fixtures.py` builds them all. pyogrio's GDAL has neither the Parquet
nor the Arrow driver, so the GeoParquet and Arrow files need `ogr2ogr` from a GDAL built with
them, given with `--gdal`:

```sh
uv run --with pyogrio --with pyarrow python tools/fixtures/make_gdal_fixtures.py --gdal /path/to/gdal/bin
```

Their data is in the public domain, as Natural Earth's is.
