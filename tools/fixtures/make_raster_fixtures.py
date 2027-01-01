"""Build the GeoTIFF fixtures in tests/fixtures/raster/ with GDAL, from ETOPO 2022.

Each file holds the Alps, or a piece of them, as GDAL writes one of the layouts GroundTruth reads:
strips and tiles, either byte order, TIFF and BigTIFF, each compression and predictor, bands
apart and together, a palette, 1-bit cells, CRSs with and without an EPSG code, and the cell
values the files should all give. The tests check that each reads as the others do.

Then what GDAL makes of them, in ops.json: hillshade, slope and aspect, contours, warps,
zonal statistics, rasterized and polygonized layers, for the tests of each. Contours and polygons
have a digest as well, of every point in order.

ETOPO 2022 is NOAA's, in the public domain:
https://www.ncei.noaa.gov/products/etopo-global-relief-model

Usage: python tools/fixtures/make_raster_fixtures.py ETOPO_60S.tif
(with GDAL's Python bindings; ETOPO_60S.tif is ETOPO_2022_v1_60s_N90W180_surface.tif)
"""

import json
import pathlib
import struct
import sys
import zlib

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "tests" / "fixtures" / "raster"


def path(name: str) -> str:
    return str(OUT / name)


def bits(v: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", float(v)))[0]


def digest(layer, field: str) -> int:
    """The CRC-32 of every feature in order: its value and each ring's or line's points, as the
    bits of their doubles, so the tests can check features point for point and in order."""
    lines = []
    for f in layer:
        g = f.GetGeometryRef()
        parts = [g] if g.GetGeometryType() in (ogr.wkbLineString, ogr.wkbLineString25D) else [g.GetGeometryRef(i) for i in range(g.GetGeometryCount())]
        text = str(bits(f.GetField(field)))
        for part in parts:
            text += ";" + " ".join(f"{bits(part.GetX(k))},{bits(part.GetY(k))}" for k in range(part.GetPointCount()))
        lines.append(text + "\n")
    layer.ResetReading()
    return zlib.crc32("".join(lines).encode())


def save(name: str, arr: np.ndarray, gt, srs: str | None, dtype, options=(), nodata=None, **kw) -> None:
    """Writes `arr` (bands, rows, cols) with GDAL's GTiff driver."""
    bands, h, w = arr.shape
    ds = gdal.GetDriverByName("GTiff").Create(path(name), w, h, bands, dtype, list(options))
    if gt is not None:
        ds.SetGeoTransform(gt)
    if srs is not None:
        s = osr.SpatialReference()
        s.SetFromUserInput(srs)
        ds.SetSpatialRef(s)
    for b in range(bands):
        band = ds.GetRasterBand(b + 1)
        if nodata is not None:
            band.SetNoDataValue(nodata)
        if "names" in kw:
            band.SetDescription(kw["names"][b])
        if "colors" in kw:
            band.SetColorInterpretation(kw["colors"][b])
        if "palette" in kw and b == 0:
            band.SetRasterColorTable(kw["palette"])
    for b in range(bands):
        ds.GetRasterBand(b + 1).WriteArray(arr[b])
    if "point" in kw:
        ds.SetMetadataItem("AREA_OR_POINT", "Point")
    ds = None


def main() -> None:
    src = sys.argv[1]
    OUT.mkdir(parents=True, exist_ok=True)
    # The Alps at 2 minutes of arc: 180 by 120 cells, the means of ETOPO's 1-minute cells.
    alps = gdal.Translate(
        "/vsimem/alps.tif", src, projWin=[6, 48, 12, 44], xRes=1 / 30, yRes=1 / 30,
        resampleAlg="average", outputType=gdal.GDT_Float32,
    )
    gt = alps.GetGeoTransform()
    z = alps.ReadAsArray().astype(np.float32)
    alps = None
    heights = z[np.newaxis]
    whole = np.round(z).astype(np.int16)[np.newaxis]

    # The float heights, as a COG: 128 by 128 tiles, DEFLATE with the floating-point predictor,
    # two overviews, a nodata value and a band name.
    save("/vsimem/base.tif", heights, gt, "EPSG:4326", gdal.GDT_Float32, nodata=-99999, names=["elevation"])
    gdal.Translate(path("alps.tif"), "/vsimem/base.tif", format="COG", creationOptions=[
        "BLOCKSIZE=128", "OVERVIEW_COUNT=2", "COMPRESS=DEFLATE", "PREDICTOR=YES", "OVERVIEW_RESAMPLING=AVERAGE",
    ])
    # The same heights big-endian, in tiles.
    save("alps-be.tif", heights, gt, "EPSG:4326", gdal.GDT_Float32, [
        "TILED=YES", "BLOCKXSIZE=64", "BLOCKYSIZE=64", "COMPRESS=DEFLATE", "PREDICTOR=3", "ENDIANNESS=BIG",
    ], nodata=-99999)
    # The heights to the meter, as 16-bit integers, in each compression.
    save("alps-int16.tif", whole, gt, "EPSG:4326", gdal.GDT_Int16, ["COMPRESS=LZW", "PREDICTOR=2", "BLOCKYSIZE=16"])
    save("alps-zstd-big.tif", whole, gt, "EPSG:4326", gdal.GDT_Int16, [
        "BIGTIFF=YES", "TILED=YES", "BLOCKXSIZE=32", "BLOCKYSIZE=32", "COMPRESS=ZSTD", "PREDICTOR=2",
    ])
    save("alps-packbits.tif", whole, gt, "EPSG:4326", gdal.GDT_Int16, ["COMPRESS=PACKBITS", "BLOCKYSIZE=7"])
    save("alps-raw-be.tif", whole, gt, "EPSG:4326", gdal.GDT_Int16, ["ENDIANNESS=BIG", "BLOCKYSIZE=50"])
    # Samples at the cells' centers: GDAL's geotransform still gives the first cell's corner, and
    # the file's tie point its center.
    save("alps-point.tif", whole, gt, "EPSG:4326", gdal.GDT_Int16, ["COMPRESS=DEFLATE"], point=True)

    # The heights in projected CRSs: UTM zone 32 (EPSG:32632), a Lambert conic with no EPSG code,
    # and Mollweide, which GeoTIFF's keys cannot say.
    for name, crs, res in [
        ("alps-utm.tif", "EPSG:32632", 4000),
        ("alps-lcc.tif", "+proj=lcc +lat_1=44 +lat_2=48 +lat_0=46 +lon_0=9 +x_0=500000 +y_0=0 +datum=WGS84 +units=m +no_defs", 4000),
        ("alps-moll.tif", "ESRI:54009", 4000),
    ]:
        gdal.Warp(path(name), "/vsimem/base.tif", dstSRS=crs, xRes=res, yRes=res, resampleAlg="bilinear",
                  outputType=gdal.GDT_Int16, dstNodata=-32768, creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2"])

    # Colors: the heights shaded, a color for each band, together and apart, and as JPEG and WEBP.
    shade = gdal.DEMProcessing("/vsimem/shade.tif", "/vsimem/base.tif", "hillshade", computeEdges=True)
    s = shade.ReadAsArray().astype(np.float32)
    shade = None
    land = np.clip(z / 4000.0, 0, 1)
    sea = z < 0
    r = np.where(sea, 40, 80 + 150 * land) * s / 255
    g = np.where(sea, 90, 150 + 60 * land) * s / 255
    b = np.where(sea, 170, 70 + 160 * land) * s / 255
    rgb = np.clip(np.stack([r, g, b]), 0, 255).astype(np.uint8)
    rgb_colors = [gdal.GCI_RedBand, gdal.GCI_GreenBand, gdal.GCI_BlueBand]
    save("rgb.tif", rgb, gt, "EPSG:4326", gdal.GDT_Byte, ["COMPRESS=DEFLATE", "PHOTOMETRIC=RGB"], colors=rgb_colors)
    save("rgb-band.tif", rgb, gt, "EPSG:4326", gdal.GDT_Byte, ["COMPRESS=LZW", "INTERLEAVE=BAND", "PHOTOMETRIC=RGB"], colors=rgb_colors)
    save("rgb-jpeg.tif", rgb, gt, "EPSG:4326", gdal.GDT_Byte, [
        "COMPRESS=JPEG", "PHOTOMETRIC=YCBCR", "JPEG_QUALITY=90", "TILED=YES", "BLOCKXSIZE=64", "BLOCKYSIZE=64",
    ])
    alpha = np.where(sea, 0, 255).astype(np.uint8)[np.newaxis]
    save("rgba-webp.tif", np.concatenate([rgb, alpha]), gt, "EPSG:4326", gdal.GDT_Byte, [
        "COMPRESS=WEBP", "WEBP_LOSSLESS=YES", "TILED=YES", "BLOCKXSIZE=64", "BLOCKYSIZE=64",
    ], colors=rgb_colors + [gdal.GCI_AlphaBand])

    # Classes of height with a palette, and 1-bit cells: land and sea.
    classes = np.digitize(z, [0, 500, 1000, 2000, 3000]).astype(np.uint8)
    ct = gdal.ColorTable()
    for i, c in enumerate([(30, 80, 160), (90, 160, 90), (170, 190, 110), (190, 150, 90), (150, 120, 100), (250, 250, 250)]):
        ct.SetColorEntry(i, (*c, 255))
    save("classes.tif", classes[np.newaxis], gt, "EPSG:4326", gdal.GDT_Byte, ["COMPRESS=DEFLATE"], palette=ct, names=["height class"])
    save("land.tif", (z > 0).astype(np.uint8)[np.newaxis], gt, "EPSG:4326", gdal.GDT_Byte, ["NBITS=1", "COMPRESS=PACKBITS"])

    # A small grid turned 30 degrees, and a plain image with no place at all.
    small = whole[:, :6, :8]
    a = np.radians(30)
    save("turned.tif", small, (500000, 1000 * np.cos(a), -1000 * np.sin(a), 5000000, -1000 * np.sin(a), -1000 * np.cos(a)), "EPSG:32632", gdal.GDT_Int16)
    save("plain.tif", small, None, None, gdal.GDT_Int16)

    # What the tests check the files against: the heights at a few cells, from GDAL.
    cells = [(0, 0), (179, 119), (90, 60), (37, 101), (150, 12)]
    expected = {
        "geotransform": list(gt),
        "float": [float(z[r, c]) for c, r in cells],
        "int16": [int(whole[0, r, c]) for c, r in cells],
        "rgb": [[int(rgb[k, r, c]) for k in range(3)] for c, r in cells],
        "classes": [int(classes[r, c]) for c, r in cells],
        "cells": cells,
    }
    for name in ["alps-utm.tif", "alps-lcc.tif", "alps-moll.tif"]:
        ds = gdal.Open(path(name))
        expected[name] = {
            "size": [ds.RasterXSize, ds.RasterYSize],
            "geotransform": list(ds.GetGeoTransform()),
            "sum": int(ds.ReadAsArray().astype(np.int64)[ds.ReadAsArray() != -32768].sum()),
        }
        ds = None
    ds = gdal.Open(path("alps.tif"))
    band = ds.GetRasterBand(1)
    expected["overviews"] = [[band.GetOverview(i).XSize, band.GetOverview(i).YSize] for i in range(band.GetOverviewCount())]
    expected["overview_sums"] = [float(band.GetOverview(i).ReadAsArray().astype(np.float64).sum()) for i in range(band.GetOverviewCount())]
    ds = None
    (OUT / "expected.json").write_text(json.dumps(expected, indent=1) + "\n")
    ops(gt)
    for f in sorted(OUT.glob("*.aux.xml")):
        f.unlink()
    print(json.dumps(expected, indent=1))


def summary(ds) -> dict:
    """The size, geotransform, nodata value, cells with a value and their sum, of band 1."""
    band = ds.GetRasterBand(1)
    a = band.ReadAsArray().astype(np.float64)
    nd = band.GetNoDataValue()
    valid = ~np.isnan(a) if nd is None else (a != nd) & ~np.isnan(a)
    return {
        "size": [ds.RasterXSize, ds.RasterYSize],
        "geotransform": list(ds.GetGeoTransform()),
        "nodata": nd,
        "count": int(valid.sum()),
        "sum": float(a[valid].sum()),
    }


def zones() -> dict:
    """Polygons over the Alps: a box on the cells' edges, a triangle, a ring with a hole, two
    squares as one feature, and a sliver thinner than a cell."""
    def feature(i, name, kind, coords):
        return {"type": "Feature", "properties": {"id": i, "name": name}, "geometry": {"type": kind, "coordinates": coords}}
    return {"type": "FeatureCollection", "features": [
        feature(1, "box", "Polygon", [[[7, 45], [8, 45], [8, 46], [7, 46], [7, 45]]]),
        feature(2, "triangle", "Polygon", [[[9, 44.5], [11.5, 45], [10, 47.2], [9, 44.5]]]),
        feature(3, "ring", "Polygon", [
            [[6.5, 46.5], [8.5, 46.5], [8.5, 47.8], [6.5, 47.8], [6.5, 46.5]],
            [[7, 47], [7, 47.5], [8, 47.5], [8, 47], [7, 47]],
        ]),
        feature(4, "pair", "MultiPolygon", [
            [[[10.5, 46], [11, 46], [11, 46.5], [10.5, 46.5], [10.5, 46]]],
            [[[11.21, 47.01], [11.83, 47.04], [11.79, 47.61], [11.2, 47.58], [11.21, 47.01]]],
        ]),
        feature(5, "sliver", "Polygon", [[[6.1, 44.1], [11.9, 44.12], [11.9, 44.13], [6.1, 44.11], [6.1, 44.1]]]),
    ]}


def paths() -> dict:
    """Lines and points to burn: steep and shallow lines both ways, and points."""
    def feature(i, kind, coords):
        return {"type": "Feature", "properties": {"id": i}, "geometry": {"type": kind, "coordinates": coords}}
    return {"type": "FeatureCollection", "features": [
        feature(1, "LineString", [[6.2, 44.3], [11.7, 47.9]]),
        feature(2, "LineString", [[11.5, 44.2], [6.4, 45.1], [6.9, 47.6]]),
        feature(3, "MultiLineString", [[[8.01, 44.01], [8.02, 47.99]], [[6.05, 46.0], [11.95, 46.03]]]),
        feature(4, "Point", [9.5, 46.5]),
        feature(5, "MultiPoint", [[7.3, 45.3], [10.1, 44.9]]),
    ]}


def ops(gt) -> None:
    """What GDAL makes of the Alps, in ops.json."""
    heights = path("alps.tif")
    whole = path("alps-int16.tif")
    out: dict = {}
    # Terrain, as gdaldem works it out: the default, with edges, Zevenbergen and Thorne's
    # gradient, slope as a percent, and aspect the mathematical way.
    cells = [(1, 1), (179, 119), (90, 60), (37, 101), (150, 12), (0, 50)]
    for name, mode, opts in [
        ("hillshade", "hillshade", {}),
        ("hillshade-edges", "hillshade", {"computeEdges": True}),
        ("hillshade-zt", "hillshade", {"alg": "ZevenbergenThorne", "zFactor": 2, "azimuth": 200, "altitude": 30}),
        ("slope", "slope", {}),
        ("slope-percent", "slope", {"slopeFormat": "percent", "computeEdges": True}),
        ("slope-zt", "slope", {"alg": "ZevenbergenThorne"}),
        ("aspect", "aspect", {}),
        ("aspect-trig", "aspect", {"trigonometric": True, "zeroForFlat": True, "computeEdges": True}),
    ]:
        ds = gdal.DEMProcessing("/vsimem/t.tif", heights, mode, **opts)
        a = ds.GetRasterBand(1).ReadAsArray().astype(np.float64)
        out[name] = summary(ds) | {"cells": [float(a[r, c]) for c, r in cells]}
        ds = None
    out["terrain_cells"] = cells
    # Contours every 500 m: how many lines at each level, and how long they are all together.
    ds = gdal.Open(heights)
    vec = ogr.GetDriverByName("MEM").CreateDataSource("c")
    layer = vec.CreateLayer("c", srs=ds.GetSpatialRef(), geom_type=ogr.wkbLineString)
    layer.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn("elev", ogr.OFTReal))
    band = ds.GetRasterBand(1)
    gdal.ContourGenerate(band, 500, 0, [], 1, band.GetNoDataValue(), layer, 0, 1)
    levels: dict = {}
    for f in layer:
        k = str(f.GetField("elev"))
        g = f.GetGeometryRef()
        n, length = levels.get(k, (0, 0.0))
        levels[k] = (n + 1, length + g.Length())
    out["contour"] = {k: {"lines": v[0], "length": v[1]} for k, v in sorted(levels.items(), key=lambda kv: float(kv[0]))}
    layer.ResetReading()
    out["contour-digest"] = digest(layer, "elev")
    vec = None
    ds = None
    # Warps: to UTM as gdalwarp lays the grid out, at a resolution by bilinear and cubic, to Web
    # Mercator by average, coarser in the same CRS by average, mode and max, and to a size. All
    # from the full-resolution cells, with `-ovr NONE`: gdalwarp otherwise takes a coarser warp
    # from the COG's overviews.
    for name, src, kw in [
        ("utm", heights, {"dstSRS": "EPSG:32632"}),
        ("utm-bilinear", heights, {"dstSRS": "EPSG:32632", "xRes": 4000, "yRes": 4000, "resampleAlg": "bilinear"}),
        ("utm-cubic", heights, {"dstSRS": "EPSG:32632", "xRes": 3000, "yRes": 3000, "resampleAlg": "cubic"}),
        ("mercator-average", heights, {"dstSRS": "EPSG:3857", "xRes": 10000, "yRes": 10000, "resampleAlg": "average"}),
        ("coarse-average", heights, {"xRes": 0.1, "yRes": 0.1, "resampleAlg": "average"}),
        ("coarse-max", whole, {"xRes": 0.1, "yRes": 0.1, "resampleAlg": "max"}),
        ("classes-mode", path("classes.tif"), {"xRes": 0.25, "yRes": 0.25, "resampleAlg": "mode"}),
        ("sized-bilinear", heights, {"width": 70, "height": 40, "resampleAlg": "bilinear"}),
        ("box-nearest", heights, {"dstSRS": "EPSG:32632", "outputBounds": [300000, 4900000, 700000, 5300000], "xRes": 5000, "yRes": 5000}),
    ]:
        ds = gdal.Warp("/vsimem/w.tif", src, options=["-ovr", "NONE"], **kw)
        out["warp-" + name] = summary(ds)
        ds = None
    # Zonal statistics of the heights to the meter, by the cells' centers and by every cell
    # touched.
    (OUT / "zones.geojson").write_text(json.dumps(zones()) + "\n")
    (OUT / "paths.geojson").write_text(json.dumps(paths()) + "\n")
    stats = ["count", "sum", "mean", "min", "max", "stdev", "mode"]
    for name, pixels in [("zonal", "default"), ("zonal-touched", "all-touched")]:
        gdal.Run("raster", "zonal-stats", input=whole, zones=path("zones.geojson"), output="/vsimem/z.csv",
                 stat=stats, pixels=pixels, include_field=["name"], output_format="CSV", overwrite=True)
        f = gdal.VSIFOpenL("/vsimem/z.csv", "rb")
        text = gdal.VSIFReadL(1, 1 << 20, f).decode()
        gdal.VSIFCloseL(f)
        rows = [line.split(",") for line in text.strip().splitlines()]
        head = rows[0]
        out[name] = [{k: (v if k == "name" else float(v)) for k, v in zip(head, row)} for row in rows[1:]]
    # The zones and the paths burned onto the heights' grid by id, by centers and every cell
    # touched: how many cells each id has.
    for name, src, touched in [("rasterize", "zones", False), ("rasterize-touched", "zones", True), ("rasterize-paths", "paths", False), ("rasterize-paths-touched", "paths", True)]:
        ds = gdal.Rasterize("/vsimem/r.tif", path(src + ".geojson"), attribute="id", outputBounds=[6, 44, 12, 48],
                            xRes=1 / 30, yRes=1 / 30, outputType=gdal.GDT_Int16, initValues=0, allTouched=touched)
        a = ds.GetRasterBand(1).ReadAsArray()
        assert list(ds.GetGeoTransform()) == list(gt)
        out[name] = {str(int(v)): int((a == v).sum()) for v in np.unique(a) if v != 0}
        ds = None
    # The height classes as polygons, side by side and corner to corner: how many of each class,
    # and their area in cells.
    for name, eight in [("polygonize", False), ("polygonize-8", True)]:
        ds = gdal.Open(path("classes.tif"))
        vec = ogr.GetDriverByName("MEM").CreateDataSource("p")
        layer = vec.CreateLayer("p", srs=ds.GetSpatialRef(), geom_type=ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn("value", ogr.OFTInteger))
        gdal.Polygonize(ds.GetRasterBand(1), None, layer, 0, ["8CONNECTED=8"] if eight else [])
        per: dict = {}
        holes = 0
        for f in layer:
            k = str(f.GetField("value"))
            g = f.GetGeometryRef()
            holes += g.GetGeometryCount() - 1
            n, area = per.get(k, (0, 0.0))
            per[k] = (n + 1, area + g.GetArea() * 900)
        out[name] = {"holes": holes} | {k: {"polygons": v[0], "cells": round(v[1], 6)} for k, v in sorted(per.items())}
        layer.ResetReading()
        out[name + "-digest"] = digest(layer, "value")
        vec = None
        ds = None
    (OUT / "ops.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    main()
