# Raster fixtures

GeoTIFF files written by GDAL 3.13, so that `gtx.raster` is tested on files as most software
writes them, and what GDAL makes of them, so that each raster operation is tested against GDAL's
own. `tools/fixtures/make_raster_fixtures.py` writes them all from ETOPO 2022's 60-second
surface heights:

```sh
python tools/fixtures/make_raster_fixtures.py ETOPO_2022_v1_60s_N90W180_surface.tif
```

Most hold the Alps, from 6° to 12° east and 44° to 48° north at 2 minutes of arc: 180 by 120
cells, each the mean of ETOPO's 1-minute cells.

| File                | What it holds                                                                    |
|---------------------|----------------------------------------------------------------------------------|
| `alps.tif`          | the heights as 32-bit floats, a COG: 128 by 128 tiles, DEFLATE with the floating-point predictor, two overviews, a nodata value and a band name |
| `alps-be.tif`       | the same heights big-endian, in 64 by 64 tiles                                   |
| `alps-int16.tif`    | the heights to the meter as 16-bit integers: strips, LZW with the predictor      |
| `alps-zstd-big.tif` | the same as BigTIFF, in 32 by 32 tiles, ZSTD with the predictor                  |
| `alps-packbits.tif` | the same in strips of 7 rows, PackBits                                           |
| `alps-raw-be.tif`   | the same big-endian and not compressed                                           |
| `alps-point.tif`    | the same with the cells as samples at their centers (`PixelIsPoint`)             |
| `alps-utm.tif`      | the heights in UTM zone 32 (EPSG:32632), warped by GDAL at 4 km                  |
| `alps-lcc.tif`      | the same in a Lambert conic with no EPSG code                                    |
| `alps-moll.tif`     | the same in Mollweide (ESRI:54009), which GeoTIFF's keys cannot say              |
| `rgb.tif`           | the heights shaded in color: three bands, pixel-interleaved, DEFLATE             |
| `rgb-band.tif`      | the same band-interleaved, LZW                                                   |
| `rgb-jpeg.tif`      | the same as JPEG in YCbCr, in tiles                                              |
| `rgba-webp.tif`     | the same with an alpha band, as lossless WEBP, in tiles                          |
| `classes.tif`       | six classes of height, with a palette                                            |
| `land.tif`          | land and sea in 1-bit cells, PackBits                                            |
| `turned.tif`        | a small grid turned 30 degrees                                                   |
| `plain.tif`         | a plain image with no place at all                                               |
| `zones.geojson`     | polygons for zonal statistics: a box on the cells' sides, a triangle, a ring with a hole, two squares as one feature and a sliver thinner than a cell |
| `paths.geojson`     | lines to burn and to sample along                                                |
| `expected.json`     | what GDAL reads in the files: their grids, CRSs and the values at a few cells    |
| `ops.json`          | what GDAL makes of them: hillshade, slope and aspect, contours, warps, zonal statistics, rasterized and polygonized layers |

The contours and polygons in `ops.json` have a digest as well: the CRC-32 of every feature's
value and points, as the bits of their doubles, in GDAL's order, so the tests check that
`gtx.raster` draws them point for point as GDAL does. GDAL on arm64 fuses multiplies into adds
where its compiler can, and `gtx.raster` does the same where it matters to a cell or a point;
GDAL built without that may differ from these in the last bit.

ETOPO 2022 is NOAA's, in the public domain: <https://www.ncei.noaa.gov/products/etopo-global-relief-model>.
