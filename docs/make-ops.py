"""Writes the operation reference, docs/operations, from the registry that `gtx ops --json`
gives: an index of the operations, and a page for each with its parameters, its JSON Schema and
its examples. Each example is run on the Natural Earth layers of tests/fixtures/ne and the
Earth's elevation in assets/earth, in a scratch directory, and its page shows what it printed. The
gtx in build/ is built first when it is missing.

The pages are kept in the repository, like the maps docs/make-images.sh draws, so run this after
changing an operation. With --check, it writes nothing and fails when a page is not as it would
write it.

Usage: python3 docs/make-ops.py [--check]
"""

import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
GTX = ROOT / "build" / "gtx"
NE = ROOT / "tests" / "fixtures" / "ne"
ELEVATION = ROOT / "assets" / "earth" / "elevation.tif"
OUT = ROOT / "docs" / "operations"

# The page of the user guide about each operation.
GUIDE = {
    "info": ("reading-and-writing-layers", "Reading and Writing Layers"),
    "convert": ("reading-and-writing-layers", "Reading and Writing Layers"),
    "reproject": ("coordinate-reference-systems", "Coordinate Reference Systems"),
    "filter": ("filtering-and-selecting", "Filtering and Selecting"),
    "select": ("filtering-and-selecting", "Filtering and Selecting"),
    "clip": ("clipping-and-simplifying", "Clipping and Simplifying"),
    "simplify": ("clipping-and-simplifying", "Clipping and Simplifying"),
    "validate": ("checking-geometry", "Checking Geometry"),
    "centroid": ("measuring", "Measuring"),
    "area": ("measuring", "Measuring"),
    "length": ("measuring", "Measuring"),
    "doctor": ("coordinate-reference-systems", "Coordinate Reference Systems"),
    "set-crs": ("coordinate-reference-systems", "Coordinate Reference Systems"),
    "swap-xy": ("coordinate-reference-systems", "Coordinate Reference Systems"),
    "repair": ("checking-geometry#repairing", "Repairing"),
    "explode": ("clipping-and-simplifying#splitting-multipart-features", "Splitting Multipart Features"),
    "calc": ("filtering-and-selecting#calculating-fields", "Calculating Fields"),
    "buffer": ("overlay-and-buffers#buffering", "Buffering"),
    "erase": ("overlay-and-buffers#erasing", "Erasing"),
    "dissolve": ("overlay-and-buffers#dissolving", "Dissolving"),
    "spatial-filter": ("overlay-and-buffers#selecting-by-location", "Selecting by Location"),
    "intersect": ("analysis#overlaying-two-layers", "Overlaying Two Layers"),
    "union": ("analysis#overlaying-two-layers", "Overlaying Two Layers"),
    "identity": ("analysis#overlaying-two-layers", "Overlaying Two Layers"),
    "symmetric-difference": ("analysis#overlaying-two-layers", "Overlaying Two Layers"),
    "spatial-join": ("analysis#joining-by-location", "Joining by Location"),
    "ring-buffer": ("analysis#rings-at-several-distances", "Rings at Several Distances"),
    "near": ("analysis#the-nearest-features", "The Nearest Features"),
    "near-table": ("analysis#the-nearest-features", "The Nearest Features"),
    "voronoi": ("analysis#voronoi-and-delaunay", "Voronoi and Delaunay"),
    "delaunay": ("analysis#voronoi-and-delaunay", "Voronoi and Delaunay"),
    "hull": ("analysis#hulls", "Hulls"),
    "split": ("analysis#splitting-by-polygons", "Splitting by Polygons"),
    "summarize-within": ("analysis#summarizing-within-polygons", "Summarizing Within Polygons"),
    "tabulate-intersection": ("analysis#tabulating-by-class", "Tabulating by Class"),
    "boundary": ("analysis#boundaries-and-borders", "Boundaries and Borders"),
    "h3-grid": ("analysis#h3-cells", "H3 Cells"),
    "h3-bin": ("analysis#h3-cells", "H3 Cells"),
    "raster-info": ("rasters-and-terrain#describing-a-raster", "Describing a Raster"),
    "raster-convert": ("rasters-and-terrain#writing-a-raster", "Writing a Raster"),
    "raster-clip": ("rasters-and-terrain#clipping-a-raster", "Clipping a Raster"),
    "warp": ("rasters-and-terrain#warping", "Warping"),
    "hillshade": ("rasters-and-terrain#terrain", "Terrain"),
    "slope": ("rasters-and-terrain#terrain", "Terrain"),
    "aspect": ("rasters-and-terrain#terrain", "Terrain"),
    "contour": ("rasters-and-terrain#contours", "Contours"),
    "raster-calc": ("rasters-and-terrain#the-raster-calculator", "The Raster Calculator"),
    "reclassify": ("rasters-and-terrain#reclassifying", "Reclassifying"),
    "zonal-stats": ("rasters-and-terrain#zonal-statistics", "Zonal Statistics"),
    "sample": ("rasters-and-terrain#sampling-at-points", "Sampling at Points"),
    "polygonize": ("rasters-and-terrain#cells-to-polygons-and-back", "Cells to Polygons and Back"),
    "rasterize": ("rasters-and-terrain#cells-to-polygons-and-back", "Cells to Polygons and Back"),
}

# The note on heights that the terrain operations share.
TERRAIN_NOTE = (
    "The heights and the grid are taken to be in the same unit, as in a projected CRS in meters. A grid "
    "in degrees is measured in meters as `gdaldem` measures it: north and south by the meters in a degree "
    "along the ellipsoid's equator, and east and west by that times the cosine of the raster's middle "
    "latitude. A raster that spans more than 20° of latitude gets a warning, as the east-west steepness "
    "is less true far from the middle; warping it to a projected CRS first gives true slopes. `scale` "
    "says how many of the heights' units make one of the grid's, as 111120 for degrees and meters. The "
    "raster must be north up, as a warped one is, and the new raster keeps its grid and CRS."
)

# The note on coordinates that the overlay operations share.
OVERLAY_NOTE = (
    "The `with` layer is put into the layer's CRS first, and the pieces are cut in the plane of the "
    "layer's coordinates, so in longitude and latitude an edge is a straight line in degrees. The pieces "
    "have no Z or M values. [How Overlay Works](../user-guide/overlay-and-buffers.qmd#how-overlay-works) "
    "has more."
)

# The note on coordinates that the H3 operations share.
H3_NOTE = (
    "The cells are H3's, found in longitude and latitude on H3's own sphere, so a layer in a projected "
    "CRS is put there first, and each cell is drawn back in the layer's CRS, its corners put there with "
    "straight edges between them. A cell the antimeridian crosses is drawn as two polygons, one either "
    "side, and a cell a pole lies in runs along the pole. The cells have no Z or M values. [H3 "
    "Cells](../user-guide/analysis.qmd#h3-cells) has more."
)

# How each operation treats coordinates, their units and their CRS.
NOTES = {
    "info": "The extent is in the layer's CRS and its units, which the `crs` line names. A layer that "
    "does not say what CRS it is in is read as `OGC:CRS84`, with a warning, and `--input-crs` gives the "
    "CRS when the file does not or says it wrongly. [When a File Says the Wrong "
    "Thing](../user-guide/coordinate-reference-systems.qmd#when-a-file-says-the-wrong-thing) has more.",
    "convert": "The coordinates are written as they were read, Z and M values included, and the CRS goes "
    "with them in every format with a place for it. GeoJSON is longitude and latitude on WGS 84, so a "
    "layer in another CRS is written to it with a `crs` member and a warning, as [Writing a "
    "CRS](../user-guide/coordinate-reference-systems.qmd#writing-a-crs) explains, and GeoJSON has no "
    "place for M values, which are left out with a warning.",
    "reproject": "Only x and y are transformed: Z and M values are kept as they are. GroundTruth does no "
    "datum shifts yet, so WGS 84 and the datums aligned with it are treated as the same, with a warning, "
    "a CRS with no datum is taken to be on the other's, and any other pair of datums is an error; "
    "[Datums](../user-guide/coordinate-reference-systems.qmd#datums) has the details. A feature with a "
    "position the CRS cannot show, such as the far side of the globe in an orthographic projection, is "
    "left empty, with a warning.",
    "filter": "The condition reads the fields, not the geometry, so the CRS does not matter to it. The "
    "geometry is kept as it was.",
    "select": "The geometry and its CRS are kept as they were.",
    "clip": "The box is in the layer's CRS and its units, unless `crs` gives another. Then the box used is "
    "the smallest one in the layer's CRS that holds the box given, so its edges are straight lines in the "
    "layer's CRS; [A Box in Another CRS](../user-guide/clipping-and-simplifying.qmd#a-box-in-another-crs) "
    "shows one. Where an edge is cut, the new position's Z and M values are interpolated along it. A "
    "`mask` in another CRS is put into the layer's first, and the clip is made in the plane of the layer's "
    "coordinates, so in longitude and latitude an edge of the mask is a straight line in degrees; the "
    "geometries it gives have no Z or M values. [Clipping to "
    "Shapes](../user-guide/overlay-and-buffers.qmd#clipping-to-shapes) has more.",
    "simplify": "The tolerance is in the layer's units: degrees for longitude and latitude, and usually "
    "meters in a projected CRS. A tolerance of a degree or more gets a warning. Reprojecting first "
    "simplifies by a distance on the ground. The positions that are kept keep their Z and M values.",
    "validate": "The rules are checked in the layer's coordinates, whatever its CRS. In longitude and "
    "latitude, a longitude outside -180 to 180 or a latitude outside -90 to 90 is reported as "
    "`out-of-range`. `crs-area` checks each feature against the area of use of the layer's CRS, and that "
    "a projected layer's coordinates are not degrees; when it finds either, or anything out of range, the "
    "report ends by suggesting `gtx doctor`.",
    "centroid": "A centroid is found on the coordinates as given, in the layer's CRS. In longitude and "
    "latitude that treats the globe as flat, which shifts the centroids of large features, so there is a "
    "warning; reprojecting to an equal-area CRS first gives better ones. The points have no Z or M "
    "values.",
    "area": "`geodesic` measures on a sphere with the Earth's mean radius, 6,371,008.8 m, with a projected "
    "layer taken back to longitude and latitude first, so the result does not depend on the projection. "
    "`planar` measures in the plane of a projected CRS, in its units converted to meters, and is an error "
    "for longitude and latitude. Only x and y are measured. [Geodesic and "
    "Planar](../user-guide/measuring.qmd#geodesic-and-planar) compares the two.",
    "doctor": "The doctor judges the layer's coordinates from the numbers alone, looking at up to 4,096 "
    "positions spread through the layer, so what it finds is a guess: the CRSs it suggests are those of the "
    "registry that would put the coordinates within their area of use. A few positions out of range, or "
    "outside the area of use, among many within it, are taken for mistakes in the data, with a warning. "
    "[The CRS Doctor](../user-guide/coordinate-reference-systems.qmd#the-crs-doctor) explains each "
    "finding.",
    "set-crs": "No coordinate moves: only what the layer says its CRS is changes, which `reproject` does "
    "not do. When the coordinates do not fit the CRS given, it is set all the same, with a warning saying "
    "what the CRS doctor would find.",
    "swap-xy": "z and m values are kept as they are, and so is the CRS. Swapping mirrors every shape, so "
    "polygon rings run the other way afterward: `--rewind` puts them right. Swapping twice gives the "
    "layer back. In longitude and latitude, a y beyond -90 to 90 afterward gets a warning, as the layer "
    "may have been the right way round before.",
    "length": "`geodesic` measures along great circles on a sphere with the Earth's mean radius, "
    "6,371,008.8 m, with a projected layer taken back to longitude and latitude first, so the result "
    "does not depend on the projection. `planar` measures in the plane of a projected CRS, in its units "
    "converted to meters, and is an error for longitude and latitude. Only x and y are measured. "
    "[Geodesic and Planar](../user-guide/measuring.qmd#geodesic-and-planar) compares the two.",
    "repair": "Repairs are made on the layer's coordinates, whatever its CRS, and the CRS is kept. "
    "`tolerance` is in the layer's units: by default 1e-6 in longitude and latitude, about 10 cm at the "
    "equator, and 10 cm in a projected CRS, which is 0.1 in meters and about 0.33 in US survey feet. "
    "Which way a ring runs is judged in the plane of the coordinates, as `validate` judges it. The "
    "positions that are kept keep their Z and M values. What is still invalid after the gentle repairs "
    "is rebuilt in the plane of the coordinates too, so in longitude and latitude an edge is a straight "
    "line in degrees.",
    "explode": "Each part keeps its coordinates as they were, Z and M values included, and the layer keeps "
    "its CRS: nothing is moved or measured.",
    "calc": "The expression reads the fields, so the CRS matters only to the functions that read the "
    "geometry. In longitude and latitude, `area()` is in square meters and `length()` in meters, "
    "measured on the sphere; in a projected CRS, they are in its units, in the plane. `x()` and `y()` "
    "are a point's coordinates in the layer's CRS. The geometry is kept as it was.",
    "buffer": "In longitude and latitude, a distance with a unit is measured on the ground: each part of a "
    "geometry is projected about its own center with the azimuthal equidistant projection, buffered there "
    "and projected back, in pieces where it is longer than 1,000 km, on the sphere that `area` and "
    "`length` use. In a projected CRS, it is in the plane, in the CRS's units converted from the unit "
    "given. A distance with no unit is in the layer's own units, which in longitude and latitude are "
    "degrees, with a warning. The buffers have no Z or M values. "
    "[Buffering](../user-guide/overlay-and-buffers.qmd#buffering) has more.",
    "erase": "A `mask` in another CRS is put into the layer's first, and the erasing is done in the plane "
    "of the layer's coordinates, so in longitude and latitude an edge of the mask is a straight line in "
    "degrees. The geometries it gives have no Z or M values.",
    "dissolve": "The geometries are merged in the plane of the layer's coordinates, and the layer keeps "
    "its CRS. The merged geometries have no Z or M values.",
    "spatial-filter": "The `with` layer is put into the layer's CRS first, and the relations are found in "
    "the plane of the layer's coordinates. `distance` is measured as `buffer` measures it, so it can be "
    "given in a unit in any CRS. The features kept are as they were, Z and M values included.",
    "intersect": OVERLAY_NOTE,
    "union": OVERLAY_NOTE,
    "identity": OVERLAY_NOTE,
    "symmetric-difference": OVERLAY_NOTE,
    "spatial-join": "The `with` layer is put into the layer's CRS first, and the relations are found in the "
    "plane of the layer's coordinates. `distance` is measured as `buffer` measures it, so it can be given "
    "in a unit in any CRS. The `nearest` relation is found on the ground in longitude and latitude, on the "
    "sphere that `area` and `length` use, so a `distance` with it needs a unit there, and in a projected CRS in its plane; `join_distance` "
    "is in meters either way. The features keep their geometry as it was.",
    "ring-buffer": "The distances are measured as `buffer` measures them: on the ground in longitude and "
    "latitude, each part projected about its own center and buffered there, and in the plane in a "
    "projected CRS, in its units converted from the unit given. A distance with no unit is in the layer's "
    "own units, which in longitude and latitude are degrees, with a warning. The field holds each "
    "distance in the unit of the last one given. The rings have no Z or M values.",
    "near": "In longitude and latitude, the nearest features are found on the ground, along great circles "
    "on the sphere that `area` and `length` use, so `within` needs a unit; in a projected CRS, they are "
    "found in the plane. The `to` layer is put into the layer's CRS first. The features keep their "
    "geometry as it was.",
    "near-table": "In longitude and latitude, the nearest features are found on the ground, along great "
    "circles on the sphere that `area` and `length` use, so `within` needs a unit; in a projected CRS, "
    "they are found in the plane. The `to` layer is put into the layer's CRS first. Each line runs "
    "straight between the two nearest positions, in the plane of the layer's coordinates.",
    "voronoi": "The polygons are drawn in the plane of the layer's coordinates, so in longitude and "
    "latitude they are stretched east and west away from the equator, with a warning; projecting the "
    "layer first draws them true to distance. A `mask` in another CRS is put into the layer's first. "
    "The polygons have no Z or M values.",
    "delaunay": "The triangles are drawn in the plane of the layer's coordinates, so in longitude and "
    "latitude, with a warning, the circles they are judged by are circles in degrees. Z and M values are "
    "dropped, with a warning.",
    "hull": "Hulls are found in the plane of the layer's coordinates, and the layer keeps its CRS. A "
    "concave hull's edge lengths are in the layer's units, which in longitude and latitude are degrees. "
    "The hulls have no Z or M values.",
    "split": "The `with` layer is put into the layer's CRS first, and the features are cut in the plane of "
    "the layer's coordinates, as `clip` cuts them with a `mask`. Each layer written keeps the input's CRS. "
    "OUTPUT is a folder, made when it is missing, with a file for each value of `field`, in the format of "
    "`--format`, GeoJSON by default.",
    "summarize-within": "The `with` layer is put into the layer's CRS first, and cut in the plane of the "
    "layer's coordinates. In longitude and latitude, the lengths and areas of the pieces are measured on "
    "the ground, on the sphere that `area` and `length` use; in a projected CRS, in its plane. The "
    "polygons keep their geometry as they were.",
    "tabulate-intersection": "The `with` layer is put into the layer's CRS first, and cut in the plane "
    "of the layer's coordinates. In longitude and latitude, the areas and lengths of the pieces, and the "
    "areas of the zones, are measured on the ground, on the sphere that `area` and `length` use; in a "
    "projected CRS, in its plane. The rows have no geometry, so a .csv or a .parquet suits them best.",
    "boundary": "The outlines are the features' own coordinates, Z and M values included, in the layer's "
    "CRS. With `neighbors`, edges are found in the plane of the layer's coordinates, and Z and M values "
    "are dropped, with a warning.",
    "h3-grid": H3_NOTE,
    "h3-bin": H3_NOTE + " A feature that is not a point, nor a multipoint of one, is placed at its "
    "centroid, found in the plane of the layer's coordinates.",
    "raster-info": "The extent and the cell size are in the raster's CRS and its units, which the `crs` "
    "line names. A GeoTIFF that does not say where it is has `crs none`, and `--input-crs` gives the "
    "CRS when the file does not or says it wrongly. The statistics are those of the cells with a value.",
    "raster-convert": "The cells keep their grid and CRS: nothing is moved or resampled. A value too large "
    "or too small for the new type is held at the most or least the type holds, as GDAL holds it, and a "
    "cell with no value takes the new nodata value.",
    "raster-clip": "The box is in the raster's CRS and its units, unless `crs` gives another. Then the box "
    "used is the smallest one in the raster's CRS that holds the box given. The cells are cut on the "
    "raster's own grid, so none is moved or resampled. A `mask` in another CRS is put into the raster's "
    "first.",
    "warp": "The new grid is in `to`, or the raster's own CRS, and `resolution`, `width`, `height` and "
    "`bbox` are in its units. Each new cell's center is put back into the old CRS and its value taken "
    "from the old cells there, as `gdalwarp` takes it, so the cells are warped from the full raster, "
    "not from an overview. GroundTruth does no datum shifts yet, so it puts cells between datums as "
    "`reproject` puts features; [Datums](../user-guide/coordinate-reference-systems.qmd#datums) has the "
    "details.",
    "hillshade": TERRAIN_NOTE,
    "slope": TERRAIN_NOTE,
    "aspect": "Which way a cell faces is found from the heights around it, in the raster's grid, as "
    "`gdaldem` finds it. North is the grid's up, so in a projected CRS it is grid north, which can differ "
    "from true north away from the projection's center. The raster must be north up, as a warped one "
    "is, and the new raster keeps its grid and CRS.",
    "contour": "The lines are in the raster's CRS, and pass between the cells' centers. The levels and "
    "`interval` are in the band's unit, whatever the CRS. A line ends at the raster's edge, and goes "
    "halfway toward a cell with no value.",
    "raster-calc": "The rasters `with` gives must be on the input's grid, with the same CRS, size and "
    "cells, or it is an error: warp one onto it first. The expression reads the cells' values, so the "
    "CRS does not matter to it, and the new raster keeps the input's grid and CRS.",
    "reclassify": "The new raster keeps the input's grid and CRS; only the values change.",
    "zonal-stats": "The layer is put into the raster's CRS first, and the cells under each feature are "
    "found on the raster's grid, as GDAL's rasterizer finds them. The features keep their geometry as it "
    "was, in the layer's CRS. A feature with positions the raster's CRS cannot show gets no values, with "
    "a warning.",
    "sample": "The points are put into the raster's CRS first, and the values taken in the cell each "
    "falls in, or blended from the four cells around it. The points keep their geometry as it was, in "
    "the layer's CRS. A point outside the raster gets no values, and so does a feature that is not a "
    "point; a multipoint is sampled at its first point.",
    "polygonize": "The polygons are in the raster's CRS, with edges along the cells' edges, so a polygon "
    "of many cells has a step at every corner.",
    "rasterize": "The grid is in the layer's CRS, and `resolution` and `bbox` are in its units: degrees "
    "for longitude and latitude. The features are burned in the layer's order, each over those before "
    "it, as GDAL's rasterizer burns them.",
}

# What each kind of operation gives.
GIVES = {"layer": "a new layer", "raster": "a new raster", "layers": "a folder of layers", "report": "a report on its input"}

HEADER = "<!-- Written by docs/make-ops.py from `gtx ops --json`; run it again rather than editing this page. -->\n"


# What an operation's examples read besides the Natural Earth layers and the elevation.
PREPARE = {
    "raster-calc": [["slope", "elevation.tif", "slope.tif"]],
    "polygonize": [["reclassify", "elevation.tif", "classes.tif", "--mapping", "[-inf,0)=0;[0,500)=1;[500,2000)=2;[2000,inf]=3", "--type", "uint8"]],
}


def gtx(*args, cwd=None):
    return subprocess.run([str(GTX), *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def yes(b):
    return "yes" if b else "no"


def code(s):
    """`s` as inline code, with room for backticks in it."""
    return f"`` {s} ``" if "`" in s else f"`{s}`"


def cell(s):
    return s.replace("|", "\\|").replace("\n", " ")


def value_kind(p):
    """What a parameter's JSON Schema says it takes, in words."""
    if "enum" in p:
        words = [code(w) for w in p["enum"]]
        if len(words) <= 2:
            return " or ".join(words)
        return "one of " + ", ".join(words[:-1]) + " or " + words[-1]
    t = p["type"]
    if isinstance(t, list):
        t = " or ".join(t)
    if t == "array":
        item = p["items"]["type"]
        n = p.get("minItems")
        if n is not None and n == p.get("maxItems"):
            return f"{n} {item}s"
        return f"{item}s"
    if t == "boolean":
        return "boolean"
    if "examples" in p:
        ex = [code(e) for e in p["examples"]]
        return f"{t}, such as " + ", ".join(ex[:-1]) + " or " + ex[-1]
    return t


def default_text(p):
    if "default" not in p:
        return ""
    d = p["default"]
    if isinstance(d, bool):
        return code("true" if d else "false")
    return code(str(d))


def usage(command):
    """The usage line of `gtx help COMMAND`."""
    for line in gtx("help", command).splitlines():
        if line.startswith("Usage: "):
            return line[len("Usage: "):]
    sys.exit(f"make-ops: `gtx help {command}` has no usage line")


def option(name, p, line):
    """`--name` with the value the usage line gives it, but for a choice of words, which the
    table lists beside it."""
    if "enum" in p:
        return f"--{name}"
    m = re.search(rf"--{re.escape(name)}(?: ([^\s\])]+))?", line)
    if m and m.group(1) and not m.group(1).startswith("[") and "|" not in m.group(1):
        return f"--{name} {m.group(1)}"
    return f"--{name}"


def cli_page(command):
    """The CLI reference's page for `gtx COMMAND`, which Great Docs names with `_` for `-`."""
    return f"../reference/cli/{command.replace('-', '_')}.qmd"


def run_example(args, work):
    """What `gtx ARGS` printed, standard output and standard error together, and its status."""
    r = subprocess.run([str(GTX), *args], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return r.stdout, r.returncode


def op_page(op, work):
    cmd = op["command"]
    params = op["params"]
    line = usage(cmd)
    h = op["hints"]
    out = [
        "---",
        f'title: "{op["id"]}"',
        "---",
        "",
        HEADER,
        f"{op['summary']}",
        "",
        "```text",
        line,
        "```",
        "",
        "| Key | Command | Gives | Read-only | Destructive | Idempotent | Deterministic |",
        "|-----|---------|-------|-----------|-------------|------------|---------------|",
        f"| `{op['key']}` | `gtx {cmd}` | {GIVES[op['output']]} | "
        f"{yes(h['readOnly'])} | {yes(h['destructive'])} | {yes(h['idempotent'])} | {yes(h['deterministic'])} |",
        "",
        "## Parameters",
        "",
    ]
    props = params["properties"]
    if props:
        out += [
            "| Parameter | Option | Takes | Default | Description |",
            "|-----------|--------|-------|---------|-------------|",
        ]
        # Parameters of which one is needed, as `bbox` or `mask` for a clip.
        either = [n for c in params.get("oneOf", []) for n in c.get("required", [])]
        for name, p in props.items():
            required = name in params["required"]
            if name in either:
                others = [code(n) for n in either if n != name]
                default = "required, or " + " or ".join(others)
            else:
                default = "required" if required else default_text(p)
            out.append(f"| `{name}` | {code(option(name, p, line))} | {cell(value_kind(p))} | {default} | {cell(p['description'])} |")
        out += [
            "",
            "On the command line, each parameter is the option of the same name. An array is written with "
            "commas between its items, and a boolean is an option with no value.",
        ]
    else:
        out.append(f"`{cmd}` takes no parameters.")
    out += [
        "",
        f"Every operation also takes the options for reading its INPUT{'' if op['output'] == 'report' else ' and writing its OUTPUT'}, "
        f"such as `--input-crs`, which are not parameters. [`gtx {cmd}`]({cli_page(cmd)}) in the CLI "
        "reference lists them.",
        "",
    ]
    if cmd in NOTES:
        out += ["## Units and CRS", "", NOTES[cmd], ""]
    out += ["## Examples", ""]
    for x in op["examples"]:
        printed, status = run_example(x["args"], work)
        out += [
            x["description"],
            "",
            '```{.bash filename="Terminal"}',
            x["command"],
            "```",
            "",
        ]
        if printed.strip():
            out += ["```text", printed.rstrip("\n"), "```", ""]
        if status != 0:
            out += [f"The exit status is {status}.", ""]
        if x["params"]:
            out += [f"Its parameters, as JSON: `{json.dumps(x['params'], separators=(',', ':'))}`", ""]
    out += [
        "## JSON Schema",
        "",
        f"The parameters as [JSON Schema](https://json-schema.org), as `gtx ops {cmd}` gives them in `params`:",
        "",
        "```json",
        json.dumps(params, indent=2, ensure_ascii=False),
        "```",
        "",
    ]
    if cmd in GUIDE:
        page, title = GUIDE[cmd]
        page, _, section = page.partition("#")
        link = f"../user-guide/{page}.qmd" + (f"#{section}" if section else "")
        out += ["## See Also", "", f"- [{title}]({link}), in the user guide", f"- [`gtx {cmd}`]({cli_page(cmd)}), in the CLI reference", ""]
    return "\n".join(out)


def index_page(ops):
    out = [
        "---",
        'title: "Operations"',
        'description: "Every operation in GroundTruth\'s registry, with its parameters and examples"',
        "---",
        "",
        HEADER,
        "Every operation GroundTruth has is in its registry, with an id, a version, the parameters it "
        "takes and examples of its use. The `gtx` commands, their help and the JSON that "
        "`gtx ops --json` gives are all made from the registry, and so are these pages. "
        "[Scripting](../user-guide/scripting.qmd#operations-as-data) says how a program reads it.",
        "",
        "| Operation | Command | Gives | What it does |",
        "|-----------|---------|-------|--------------|",
    ]
    for op in ops:
        # The site drops the numbers that order the pages from their names.
        gives = GIVES[op["output"]].replace("a new ", "a ").replace(" on its input", "")
        out.append(f"| [`{op['key']}`]({op['command']}.qmd) | `gtx {op['command']}` | {gives} | {cell(op['summary'])} |")
    out += [
        "",
        "The examples read the Natural Earth layers in the repository's `tests/fixtures/ne`: "
        "`countries.geojson`, `lakes.geojson`, `rivers.geojson` and `places.csv`, and the Earth's "
        "elevation in `assets/earth/elevation.tif`. A test runs every one, and what each page shows it "
        "printing is what it printed when the page was made.",
        "",
    ]
    return "\n".join(out)


def pages():
    ops = json.loads(gtx("ops", "--json"))
    out = {"index.qmd": index_page(ops)}
    with tempfile.TemporaryDirectory() as tmp:
        for i, op in enumerate(ops, 1):
            # Each operation's examples run in a directory of their own, with the layers fresh.
            work = pathlib.Path(tmp) / op["command"]
            work.mkdir()
            for f in ["countries.geojson", "lakes.geojson", "rivers.geojson", "places.csv"]:
                shutil.copy(NE / f, work / f)
            shutil.copy(ELEVATION, work / "elevation.tif")
            # The rasters that examples read besides, made as the slope and reclassify examples make them.
            for x in PREPARE.get(op["command"], []):
                gtx(*x, "--quiet", cwd=work)
            out[f"{i:02d}-{op['command']}.qmd"] = op_page(op, work)
    return out


def main():
    check = sys.argv[1:] == ["--check"]
    if sys.argv[1:] not in ([], ["--check"]):
        sys.exit(__doc__)
    if not GTX.exists():
        print("building build/gtx", file=sys.stderr)
        subprocess.run(["blood", "build", "gtx.main", "-o", "build/gtx"], cwd=ROOT, check=True)
    want = pages()
    have = {p.name: p.read_text() for p in OUT.glob("*.qmd")} if OUT.exists() else {}
    if check:
        stale = sorted(n for n in set(want) | set(have) if want.get(n) != have.get(n))
        for n in stale:
            print(f"make-ops: docs/operations/{n} is not as the registry would make it", file=sys.stderr)
        sys.exit(1 if stale else 0)
    OUT.mkdir(exist_ok=True)
    for n in set(have) - set(want):
        (OUT / n).unlink()
    for n, text in want.items():
        (OUT / n).write_text(text)
    print(f"wrote {len(want)} pages in docs/operations", file=sys.stderr)


if __name__ == "__main__":
    main()
