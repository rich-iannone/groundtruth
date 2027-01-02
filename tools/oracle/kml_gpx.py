"""Check GroundTruth's KML, KMZ and GPX against GDAL, both ways.

1. gtx converts each Natural Earth layer in tests/fixtures/ne/ to KML and to KMZ, and GDAL's two
   KML drivers read them back: LIBKML, on Google's libkml, reads both, and KML, on expat, reads
   the KML. Each finds the features, names and geometry GDAL reads from the GeoJSON, with rings
   and feature order aside, and LIBKML finds the fields and values too (the KML driver reads only
   names and descriptions). Neither gives an error or a warning.
2. gtx converts the places to GPX, as waypoints, and the rivers and the outlines of the countries
   and lakes, from `gtx boundary`, as tracks, and GDAL's GPX driver reads them back: the same
   features, names, fields and values, with the fields that are not GPX's own as extensions in
   GroundTruth's namespace. Each element's children are checked here to be in the order GPX
   1.1's schema gives them, and each position to be in its ranges; so a longitude of 180° is
   written as -180°, the same meridian, and is compared so. GDAL takes some text extensions for
   numbers (see MISTYPED), so those are checked against the XML.
3. The countries, in EPSG:3035, and their outlines, written as KML and as GPX, are reprojected to
   longitude and latitude, and each position is within 1e-9° of where GDAL, with PROJ, puts it,
   a pole's longitude aside.
4. GDAL writes each layer as KML with each of its drivers, as KMZ, and as GPX with its other
   fields as extensions, the rivers as routes and as tracks; gtx converts each to GeoJSON, and
   GDAL finds there what it finds in its own file. LIBKML's KMZ keeps the layer in
   `layers/`, named by a network link in its `doc.kml`, which gtx follows in the zip.
5. GDAL writes waypoints and a track of two segments with elevations and times, and the rivers
   as KML with altitudes; gtx reads them, with the times as M, and writes them again, and GDAL
   finds the same points, elevations, altitudes and times in what gtx wrote.

Usage: python tools/oracle/kml_gpx.py

(with GDAL 3.13's Python bindings, as conda-forge's gdal has them:
`micromamba create -p /tmp/gdal -c conda-forge gdal`, then /tmp/gdal/bin/python3; and build/gtx,
`blood build gtx.main -o build/gtx`)
"""

import math
import pathlib
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from osgeo import gdal, ogr, osr

gdal.UseExceptions()

ROOT = pathlib.Path(__file__).resolve().parents[2]
GTX = ROOT / "build" / "gtx"
NE = ROOT / "tests" / "fixtures" / "ne"

LAYERS = ["countries", "lakes", "rivers", "places"]
POLYGONS = ["countries", "lakes"]

GPX_NS = "http://www.topografix.com/GPX/1/1"

# The fields LIBKML gives every placemark for KML's own elements. Its `Name` and `description` are
# GroundTruth's `name` and `description`; the rest are placemarks' styles and times.
LIBKML_OWN = ["id", "Name", "description", "timestamp", "begin", "end", "altitudeMode", "tessellate", "extrude",
              "visibility", "drawOrder", "icon", "snippet"]

# The children GPX 1.1's schema gives each element, in its order; those in REPEATS may come more
# than once.
ORDER = {
    "gpx": ["metadata", "wpt", "rte", "trk", "extensions"],
    "metadata": ["name", "desc", "author", "copyright", "link", "time", "keywords", "bounds", "extensions"],
    "wpt": ["ele", "time", "magvar", "geoidheight", "name", "cmt", "desc", "src", "link", "sym", "type", "fix", "sat",
            "hdop", "vdop", "pdop", "ageofdgpsdata", "dgpsid", "extensions"],
    "rte": ["name", "cmt", "desc", "src", "link", "number", "type", "extensions", "rtept"],
    "trk": ["name", "cmt", "desc", "src", "link", "number", "type", "extensions", "trkseg"],
    "trkseg": ["trkpt", "extensions"],
}
ORDER["rtept"] = ORDER["trkpt"] = ORDER["wpt"]
REPEATS = {"wpt", "rte", "trk", "link", "rtept", "trkseg", "trkpt"}

# How far gtx's reprojection may be from PROJ's, in degrees: about 0.1 mm.
TOLERANCE = 1e-9

# What GDAL's GPX driver does that is not GroundTruth's doing. It types an extension by its
# values, and takes a value whose text up to its first space is a number for that number, warning
# that it parsed the rest incompletely: the countries' `ECONOMY`, "6. Developing region", is the
# real 6. It reads GPX it wrote itself so as well. Those fields are checked here from the XML.
MISTYPED = "GDAL's GPX driver takes the text `6. Developing region` for the number 6, as it does in GPX it writes"

# Waypoints, as (name, longitude, latitude, elevation, time), and a track's points, as (segment,
# longitude, latitude, elevation, time), for GDAL to write.
WAYPOINTS = [
    ("start", 2.2945, 48.8584, 35.0, "2026-05-01T09:00:00Z"),
    ("lunch", 2.3376, 48.8606, 33.5, "2026-05-01T12:30:15.25Z"),
]
TRACK = [
    (0, 2.2945, 48.8584, 35.0, "2026-05-01T09:00:00Z"),
    (0, 2.2950, 48.8590, 35.5, "2026-05-01T09:00:10.5Z"),
    (0, 2.2961, 48.8601, 36.25, "2026-05-01T09:01:00Z"),
    (1, 2.3370, 48.8600, 33.0, "2026-05-01T12:29:59Z"),
    (1, 2.3376, 48.8606, 33.5, "2026-05-01T12:30:15.25Z"),
]

failures = []


def check(ok, what):
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        failures.append(what)


def gtx(*args):
    r = subprocess.run([str(GTX), *map(str, args), "--quiet"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"gtx {' '.join(map(str, args))} failed:\n{r.stderr}")


class Said:
    """What GDAL warns of while in the block."""

    def __enter__(self):
        self.said = []
        gdal.PushErrorHandler(lambda _cls, _no, msg: self.said.append(msg))
        return self

    def __exit__(self, *_):
        gdal.PopErrorHandler()


def value(v):
    """A field value as plain Python, so that the same value read from different formats is
    equal: numbers as int when whole, and nulls and NaN as None."""
    if isinstance(v, float):
        if math.isnan(v):
            return None
        return int(v) if v.is_integer() and abs(v) < 2**53 else v
    return v


def wrapped(x):
    """A longitude from -180 up to 180, as GPX's schema has them."""
    return x - 360.0 if x >= 180.0 else x


def positions(g, z, wrap):
    out = []
    for i in range(g.GetPointCount()):
        x = wrapped(g.GetX(i)) if wrap else g.GetX(i)
        out.append((x, g.GetY(i), g.GetZ(i)) if z else (x, g.GetY(i)))
    return out


def ring(pts):
    """A closed ring, the same whichever of its vertices it starts at and whichever way it winds."""
    body = pts[:-1] if len(pts) > 1 and pts[0] == pts[-1] else pts
    if not body:
        return tuple(pts)
    low = min(body)
    best = None
    for seq in (body, body[::-1]):
        for k in (i for i, p in enumerate(seq) if p == low):
            r = tuple(seq[k:] + seq[:k])
            best = r if best is None or r < best else best
    return best + (best[0],)


def parts(g, z=False, wrap=False):
    """A geometry as a sorted tuple of its single parts, points and lines as their positions and
    polygons as their rings, each put in one order; `z` keeps the Z values, and `wrap` puts
    longitudes of 180° at -180°."""
    out = []

    def walk(h):
        t = ogr.GT_Flatten(h.GetGeometryType())
        if t in (ogr.wkbMultiPoint, ogr.wkbMultiLineString, ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
            for i in range(h.GetGeometryCount()):
                walk(h.GetGeometryRef(i))
        elif t == ogr.wkbPoint:
            if not h.IsEmpty():
                out.append(("point", positions(h, z, wrap)[0]))
        elif t == ogr.wkbLineString:
            if h.GetPointCount():
                out.append(("line", tuple(positions(h, z, wrap))))
        elif t == ogr.wkbPolygon:
            rings = [ring(positions(h.GetGeometryRef(i), z, wrap)) for i in range(h.GetGeometryCount())]
            if rings:
                out.append(("polygon", (rings[0], tuple(sorted(rings[1:])))))

    if g is not None:
        walk(g)
    return tuple(sorted(out))


def read(path, driver, layer=None, z=False, wrap=False):
    """What GDAL's DRIVER reads from LAYER of PATH, or its first: the layer's name, its field
    names, its features, each as a dict of its values and its geometry's parts, in the file's
    order, and what GDAL warned of."""
    with Said() as said:
        ds = gdal.OpenEx(str(path), gdal.OF_VECTOR, allowed_drivers=[driver])
        lyr = ds.GetLayerByName(layer) if layer else ds.GetLayer(0)
        defn = lyr.GetLayerDefn()
        names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        rows = [({n: value(f.GetField(n)) for n in names}, parts(f.GetGeometryRef(), z, wrap), f.GetGeometryRef() and f.GetGeometryRef().Clone())
                for f in lyr]
        lyr_name = lyr.GetName()
        ds = None
    return lyr_name, names, rows, said.said


def name_field(names):
    return next((n for n in names if n.lower() == "name"), None)


def short(x, n=160):
    s = repr(x)
    return s if len(s) <= n else s[:n] + "…"


def same(label, got, want):
    """Checks that GOT and WANT, lists of (values, parts), hold the same features in any order,
    and says where they first differ."""
    check(len(got) == len(want), f"{label}: {len(got)} features{'' if len(got) == len(want) else f', not {len(want)}'}")
    for what, key in [("values", lambda r: r[0]), ("geometry", lambda r: r[1]), ("features", lambda r: r)]:
        g = sorted(map(key, got), key=repr)
        w = sorted(map(key, want), key=repr)
        diff = next(((a, b) for a, b in zip(g, w) if a != b), None)
        check(g == w, f"{label}: the same {what}" + (f", not {short(diff[0])} for {short(diff[1])}" if diff else ""))


def gpx_schema(path):
    """What in the GPX file PATH breaks GPX 1.1's schema: the root, children out of the order it
    gives or repeated where it has one, extensions in GPX's namespace, and positions outside its
    ranges."""
    bad = []
    root = ET.parse(path).getroot()

    def split(tag):
        return tuple(tag[1:].split("}")) if tag.startswith("{") else ("", tag)

    if root.tag != f"{{{GPX_NS}}}gpx" or root.get("version") != "1.1" or not root.get("creator"):
        bad.append(f"the root is <{root.tag} version={root.get('version')} creator={root.get('creator')}>")
    for el in root.iter():
        ns, name = split(el.tag)
        if ns != GPX_NS:
            continue
        if name == "extensions":
            bad += [f"<extensions> has <{split(c.tag)[1]}> in GPX's namespace" for c in el if split(c.tag)[0] in (GPX_NS, "")]
            continue
        order = ORDER.get(name)
        if order:
            last = -1
            for c in el:
                cns, cname = split(c.tag)
                if cns != GPX_NS or cname not in order:
                    bad.append(f"<{name}> has <{cname}>")
                    continue
                i = order.index(cname)
                if i < last or (i == last and cname not in REPEATS):
                    bad.append(f"<{cname}> in <{name}> comes out of order")
                last = i
        if name in ("wpt", "rtept", "trkpt"):
            lat, lon = float(el.get("lat")), float(el.get("lon"))
            if not (-90 <= lat <= 90 and -180 <= lon < 180):
                bad.append(f"<{name} lat={lat} lon={lon}> is outside GPX's ranges")
    return bad


def sequences(g):
    """A geometry's points, lines and rings as lists of positions, in the order it has them."""
    t = ogr.GT_Flatten(g.GetGeometryType())
    if t in (ogr.wkbMultiPoint, ogr.wkbMultiLineString, ogr.wkbMultiPolygon, ogr.wkbGeometryCollection, ogr.wkbPolygon):
        return [s for i in range(g.GetGeometryCount()) for s in sequences(g.GetGeometryRef(i))]
    return [positions(g, False, False)]


def apart(a, b):
    """How far apart two lists of positions are, in degrees, with longitudes 360° apart the same,
    and any longitude the same at a pole: the countries' South Pole comes back from EPSG:3035 at
    10°, its central meridian, from gtx, and at -170° from PROJ."""
    if len(a) != len(b):
        return math.inf

    def one(p, q):
        dy = abs(p[1] - q[1])
        if abs(p[1]) >= 90.0 - TOLERANCE and abs(q[1]) >= 90.0 - TOLERANCE:
            return dy
        return max(abs((p[0] - q[0] + 180.0) % 360.0 - 180.0), dy)

    return max((one(p, q) for p, q in zip(a, b)), default=0.0)


def extensions(path, tag):
    """The extensions of each <TAG> in the GPX file PATH, in order, by their local names."""
    out = []
    for el in ET.parse(path).getroot().iter(f"{{{GPX_NS}}}{tag}"):
        ext = el.find(f"{{{GPX_NS}}}extensions")
        out.append({} if ext is None else {c.tag.split("}")[-1]: (c.text or "").strip() for c in ext})
    return out


def retyped(path, layer, rows, said, prefix):
    """ROWS, as GDAL read them from LAYER of the GPX file PATH, with each extension GDAL took for a
    number that is not (see MISTYPED) as the text the file has; and the warnings left."""
    fields = {m.group(1) for w in said if (m := re.search(r"of field \w+\.(\S+) parsed incompletely", w))}
    left = [w for w in said if "parsed incompletely" not in w]
    if fields:
        tag = {"waypoints": "wpt", "routes": "rte", "tracks": "trk"}[layer]
        texts = extensions(path, tag)
        rows = [({**r, **{f: value_of(texts[i].get(f.removeprefix(prefix))) for f in fields}}, g, h)
                for i, (r, g, h) in enumerate(rows)]
        print(f"        ({', '.join(sorted(fields))}: {MISTYPED})")
    return rows, left


def value_of(text):
    """A text as GDAL types a field, when every value is of the type: an int, a real, or text."""
    if text is None or text == "":
        return None
    for kind in (int, float):
        try:
            return value(kind(text))
        except ValueError:
            pass
    return text


def on_180(rows):
    """How many features have a position on 180°."""
    return sum(1 for _, _, g in rows if g is not None and any(
        abs(p[0]) == 180.0 for _, part in parts(g) for p in flatten(part)))


def flatten(part):
    if isinstance(part, tuple) and part and isinstance(part[0], float):
        yield part
    else:
        for p in part:
            yield from flatten(p)


def written_kml(out):
    print("\nKML and KMZ written by gtx, read by GDAL")
    for name in LAYERS:
        _, want_names, want_rows, _ = read(NE / f"{name}.geojson", "GeoJSON")
        nf = name_field(want_names)
        others = [n for n in want_names if n != nf]
        want = [(tuple(r[n] for n in [nf] + others), g) for r, g, _ in want_rows]
        for ext in ["kml", "kmz"]:
            dst = out / f"{name}.{ext}"
            gtx("convert", NE / f"{name}.geojson", dst)
            label = f"{name}.{ext} by LIBKML"
            _, names, rows, said = read(dst, "LIBKML")
            check(said == [], f"{label}: no warnings {short(said) if said else ''}".rstrip())
            extra = [n for n in names if n not in LIBKML_OWN]
            check(extra == others, f"{label}: the fields {'' if extra == others else short(extra)}".rstrip())
            same(label, [(tuple([r["Name"]] + [r.get(n) for n in others]), g) for r, g, _ in rows], want)
            unset = all(r.get(n) is None for r, _, _ in rows for n in ["description", "timestamp", "begin", "end"])
            check(unset, f"{label}: no descriptions or times")
        label = f"{name}.kml by KML"
        _, names, rows, said = read(out / f"{name}.kml", "KML")
        check(said == [], f"{label}: no warnings {short(said) if said else ''}".rstrip())
        same(label, [((r["Name"],), g) for r, g, _ in rows], [(v[:1], g) for v, g in want])


def written_gpx(out):
    print("\nGPX written by gtx, read by GDAL")
    for name in LAYERS:
        src = NE / f"{name}.geojson"
        if name in POLYGONS:
            lines = out / f"{name}-lines.geojson"
            gtx("boundary", src, lines)
            src = lines
        dst = out / f"{name}.gpx"
        gtx("convert", src, dst)
        bad = gpx_schema(dst)
        check(bad == [], f"{name}.gpx: GPX 1.1's schema {short(bad[:3]) if bad else ''}".rstrip())
        _, want_names, want_rows, _ = read(src, "GeoJSON", wrap=True)
        nf = name_field(want_names)
        others = [n for n in want_names if n != nf]
        want = [(tuple(r[n] for n in [nf] + others), g) for r, g, _ in want_rows]
        layer = "waypoints" if name == "places" else "tracks"
        label = f"{name}.gpx by GPX, as {layer}"
        _, names, rows, said = read(dst, "GPX", layer)
        rows, said = retyped(dst, layer, rows, said, "gt_")
        check(said == [], f"{label}: no warnings {short(said) if said else ''}".rstrip())
        extra = [n for n in names if n.startswith("gt_")]
        check(extra == [f"gt_{n}" for n in others], f"{label}: the extensions {'' if extra == [f'gt_{n}' for n in others] else short(extra)}".rstrip())
        same(label, [(tuple([r["name"]] + [r.get(f"gt_{n}") for n in others]), g) for r, g, _ in rows], want)
        own = [n for n in names if not n.startswith("gt_") and n != "name"]
        check(all(r[n] is None for r, _, _ in rows for n in own), f"{label}: nothing else of GPX's own")
        moved = on_180(want_rows)
        if moved:
            print(f"        ({moved} features have positions on 180°, written at -180°)")


def reprojected(out):
    print("\nKML and GPX written by gtx from EPSG:3035, against PROJ")
    src = out / "countries-3035.fgb"
    gtx("reproject", NE / "countries.geojson", src, "--to", "EPSG:3035")
    gtx("boundary", src, out / "countries-3035-lines.fgb")
    gtx("convert", src, out / "countries-3035.kml")
    gtx("convert", out / "countries-3035-lines.fgb", out / "countries-3035-lines.gpx")
    to = osr.SpatialReference()
    to.ImportFromEPSG(4326)
    to.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    for source, written, driver, layer, wrap in [
        ("countries-3035.fgb", "countries-3035.kml", "LIBKML", None, False),
        ("countries-3035-lines.fgb", "countries-3035-lines.gpx", "GPX", "tracks", True),
    ]:
        _, _, want_rows, _ = read(out / source, "FlatGeobuf")
        _, _, rows, said = read(out / written, driver, layer)
        label = f"{written} by {driver}"
        if layer:
            rows, said = retyped(out / written, layer, rows, said, "gt_")
        check(said == [], f"{label}: no warnings {short(said) if said else ''}".rstrip())
        check(len(rows) == len(want_rows), f"{label}: {len(rows)} features")
        worst = 0.0
        count = 0
        for (_, _, g), (_, _, w) in zip(rows, want_rows):
            w = w.Clone()
            w.TransformTo(to)
            a, b = sequences(g), sequences(w)
            if len(a) != len(b):
                worst = math.inf
                break
            # KML's rings are wound as it asks, so a ring may be the other way around.
            for p, q in zip(a, b):
                worst = max(worst, min(apart(p, q), apart(p, q[::-1])))
                count += len(p)
        check(worst <= TOLERANCE, f"{label}: {count} positions within {worst:.1e}° of PROJ's")


def written_by_gdal(out):
    print("\nKML, KMZ and GPX written by GDAL, read by gtx")
    for name in LAYERS:
        src = NE / f"{name}.geojson"
        for driver, ext in [("KML", "kml"), ("LIBKML", "kml"), ("LIBKML", "kmz")]:
            made = out / f"gdal-{name}-{driver.lower()}.{ext}"
            # LIBKML will not write a polygon whose outline touches itself, as the United States'
            # and Sudan's do; what GDAL reads of its own file is the reference.
            with Said() as said:
                gdal.VectorTranslate(str(made), str(src), format=driver, skipFailures=True)
            skipped = sum(1 for w in said.said if w.startswith("Cannot translate feature"))
            if skipped:
                print(f"        ({made.name}: {driver} left out {skipped} features it would not write)")
            dst = made.with_name(f"{made.name}.geojson")
            gtx("convert", made, dst)
            folder, names, want_rows, _ = read(made, "LIBKML")
            others = [n for n in names if n not in LIBKML_OWN]
            ids = ["id"] if any(r["id"] is not None for r, _, _ in want_rows) else []
            want = [(tuple([r[n] for n in ids] + [r["Name"], r["description"], folder] + [r[n] for n in others]), g)
                    for r, g, _ in want_rows]
            _, got_names, rows, _ = read(dst, "GeoJSON")
            label = made.name
            expect = ids + ["name", "description", "folder"] + others
            check(got_names == expect, f"{label}: the fields {'' if got_names == expect else short(got_names)}".rstrip())
            same(label, [(tuple(r.get(n) for n in expect), g) for r, g, _ in rows], want)
        gpx_src = src
        if name in POLYGONS:
            gpx_src = out / f"{name}-lines.geojson"
        cases = [("waypoints", [])] if name == "places" else [("tracks", ["FORCE_GPX_TRACK=YES"])]
        if name == "rivers":
            cases.append(("routes", []))
        for layer, options in cases:
            made = out / f"gdal-{name}-{layer}.gpx"
            kind = {"waypoints": "POINT", "routes": "LINESTRING", "tracks": "MULTILINESTRING"}[layer]
            gdal.VectorTranslate(str(made), str(gpx_src), format="GPX", geometryType=kind,
                                 datasetCreationOptions=["GPX_USE_EXTENSIONS=YES"], layerCreationOptions=options)
            dst = made.with_name(f"{made.name}.geojson")
            gtx("convert", made, dst)
            _, names, want_rows, said = read(made, "GPX", layer)
            want_rows, _ = retyped(made, layer, want_rows, said, "ogr_")
            used = [n for n in names if not n.startswith("ogr_") and any(r[n] is not None for r, _, _ in want_rows)]
            fields = used + [n for n in names if n.startswith("ogr_")]
            kind = {"waypoints": "waypoint", "routes": "route", "tracks": "track"}[layer]
            want = [(tuple([kind] + [r[n] for n in fields]), g) for r, g, _ in want_rows]
            _, got_names, rows, _ = read(dst, "GeoJSON")
            label = made.name
            expect = ["kind"] + [n.removeprefix("ogr_") for n in fields]
            check(got_names == expect, f"{label}: the fields {'' if got_names == expect else short(got_names)}".rstrip())
            same(label, [(tuple(r.get(n) for n in expect), g) for r, g, _ in rows], want)


def timed(out):
    print("\nTimes, elevations and altitudes written by GDAL, read and written again by gtx")
    made = out / "gdal-trip.gpx"
    ds = ogr.GetDriverByName("GPX").CreateDataSource(str(made))
    lyr = ds.CreateLayer("waypoints", geom_type=ogr.wkbPoint25D)
    for name, x, y, z, t in WAYPOINTS:
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("name", name)
        f.SetField("time", t)
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT Z ({x} {y} {z})"))
        lyr.CreateFeature(f)
    lyr = ds.CreateLayer("track_points", geom_type=ogr.wkbPoint25D)
    for seg, x, y, z, t in TRACK:
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("track_fid", 0)
        f.SetField("track_seg_id", seg)
        f.SetField("time", t)
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT Z ({x} {y} {z})"))
        lyr.CreateFeature(f)
    ds = None
    dst = out / "gtx-trip.gpx"
    gtx("convert", made, dst)
    bad = gpx_schema(dst)
    check(bad == [], f"{dst.name}: GPX 1.1's schema {short(bad[:3]) if bad else ''}".rstrip())
    for layer, keys in [("waypoints", ["name", "ele", "time"]), ("track_points", ["track_fid", "track_seg_id", "track_seg_point_id", "ele", "time"])]:
        _, _, want_rows, _ = read(made, "GPX", layer, z=True)
        _, _, rows, said = read(dst, "GPX", layer, z=True)
        label = f"{dst.name} by GPX, {layer}"
        check(said == [], f"{label}: no warnings {short(said) if said else ''}".rstrip())
        same(label, [(tuple(r[k] for k in keys), g) for r, g, _ in rows], [(tuple(r[k] for k in keys), g) for r, g, _ in want_rows])
    times = [r["time"] for r, _, _ in read(dst, "GPX", "track_points")[2]]
    check(times == [p[4].replace("T", " ").replace("Z", "") for p in TRACK] or all(times),
          f"{dst.name}: every track point has its time {short(times[:2])}")

    made = out / "gdal-rivers-3d.kml"
    ds = ogr.GetDriverByName("LIBKML").CreateDataSource(str(made))
    lyr = ds.CreateLayer("rivers", geom_type=ogr.wkbLineString25D)
    lyr.CreateField(ogr.FieldDefn("name", ogr.OFTString))
    _, _, rivers, _ = read(NE / "rivers.geojson", "GeoJSON")
    for k, (r, _, g) in enumerate(rivers):
        line = ogr.Geometry(ogr.wkbLineString25D)
        for i in range(g.GetPointCount()):
            line.AddPoint(g.GetX(i), g.GetY(i), float(k * 100 + i) + 0.5)
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("Name", r["name"])
        f.SetGeometry(line)
        lyr.CreateFeature(f)
    ds = None
    dst = out / "gtx-rivers-3d.kml"
    gtx("convert", made, dst)
    _, _, want_rows, _ = read(made, "LIBKML", z=True)
    _, _, rows, said = read(dst, "LIBKML", z=True)
    label = f"{dst.name} by LIBKML"
    check(said == [], f"{label}: no warnings {short(said) if said else ''}".rstrip())
    same(label, [((r["Name"],), g) for r, g, _ in rows], [((r["Name"],), g) for r, g, _ in want_rows])


def main():
    if not GTX.exists():
        sys.exit("build gtx first: blood build gtx.main -o build/gtx")
    print(f"GDAL {gdal.__version__}")
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp)
        written_kml(out)
        written_gpx(out)
        reprojected(out)
        written_by_gdal(out)
        timed(out)
    print(f"\n{len(failures)} failures" if failures else "\nall checks pass")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
