"""Compare GroundTruth's transformations with PROJ's on a grid of points, for Phase 1's exit
criterion: agreement with PROJ, through pyproj, within a millimetre in projected coordinates and
1e-9 degrees in geographic ones.

Every CRS in the registry is checked, and so are the UTM zones and the PROJ strings that
tools/oracle/gen_crs.py makes test vectors for, which cover the methods no registry CRS uses. Each
gets a grid of points over its area of use, edges included, in the geographic CRS it is based
on, and two checks:

1. Forward: gtx and PROJ project the grid, and their positions are compared, in metres.
2. Inverse: gtx and PROJ take PROJ's projected positions back to longitude and latitude, and
   their answers are compared, in degrees of arc: the difference in latitude, or in longitude
   times the cosine of the latitude, whichever is larger.

A point that neither can transform, such as one on the far side of the globe in an orthographic
projection, agrees; one that only one of them can transform does not.

Where the two differ, each answer is judged by the grid point it came from. An inverse answer is
the point's when it is within 1e-9 degrees of it, and a forward answer is when PROJ's inverse and
gtx's both take it back to within 1e-9 degrees of it. The report counts the differences by
whose answer is the point's. gtx does no datum shifts
yet, so each CRS is reached from its own geographic CRS, as PROJ's projection alone is. The
geographic CRSs in the registry are the ones reached, in turn for those on WGS 84.

The results go to DATA/results.json and DATA/index.html, which says what each difference found
is. The status is 1 when any point is outside the tolerances.

Usage: uv run --python 3.12 --with pyproj==3.6.1 python tools/oracle/crs_grid.py [--data DIR] [--gtx PATH]

(pyproj 3.6.1 has PROJ 9.3.0, which the registry and the test vectors come from; needs build/gtx:
`blood build gtx.main -o build/gtx`)
"""

import argparse
import csv
import datetime
import html
import json
import math
import pathlib
import re
import shutil
import subprocess
import sys
import warnings

import pyproj
from pyproj import CRS, Transformer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gen_crs import EXTRA_VECTORS, REGISTRY, area  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]

# The tolerances: a millimetre, and 1e-9 degrees, about 0.1 mm on the ground.
METRES = 1e-3
DEGREES = 1e-9

# Points a side of each grid.
SIDE = 25

# The geographic CRSs on WGS 84 in the registry, which the CRSs on WGS 84 are reached from in turn.
WGS84 = ["OGC:CRS84", "EPSG:4326", "EPSG:4979"]


def grid(crs):
    """Longitude and latitude points over the CRS's area of use, its edges included."""
    w, s, e, n = area(crs)
    if e < w:
        e += 360.0
    pts = []
    for i in range(SIDE):
        for j in range(SIDE):
            lon = w + (e - w) * i / (SIDE - 1)
            lat = s + (n - s) * j / (SIDE - 1)
            if lon > 180.0:
                lon -= 360.0
            pts.append((lon, lat))
    return pts


def finite(x, y):
    # PROJ gives inf for a point it cannot transform, and huge finite values for some (the
    # antipode of a polar stereographic), which are no position either.
    return math.isfinite(x) and math.isfinite(y) and abs(x) < 1e12 and abs(y) < 1e12


def geographic(spec, turn):
    """The geographic CRS gtx reaches `spec` from: its own, when the registry has it, or a
    geographic CRS on WGS 84, which a CRS with no datum is taken to be on."""
    g = CRS(spec).geodetic_crs
    code = g.to_authority()
    if code and f"{code[0]}:{code[1]}" in REGISTRY and f"{code[0]}:{code[1]}" not in WGS84:
        return f"{code[0]}:{code[1]}"
    return WGS84[turn % len(WGS84)]


def gtx_reproject(exe, work, name, rows, header, src, dst):
    """gtx's reprojection of the points in `rows`, from `src` to `dst`, as a CSV file: the
    positions it gives, None for those it left empty, and what it said."""
    inp = work / f"{name}.csv"
    out = work / f"{name}-out.csv"
    with inp.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", *header])
        for i, (a, b) in enumerate(rows):
            w.writerow([i, repr(a), repr(b)])
    r = subprocess.run([exe, "reproject", str(inp), str(out), "--from", src, "--to", dst], capture_output=True, text=True)
    said = [s.replace(str(inp), inp.name).replace(str(out), out.name) for s in r.stderr.splitlines() if not s.startswith("wrote ")]
    if r.returncode != 0:
        return None, said
    got = [None] * len(rows)
    with out.open(newline="") as f:
        rd = csv.DictReader(f)
        xn, yn = ("x", "y") if "x" in rd.fieldnames and header[0] != "x" else ("longitude", "latitude")
        for row in rd:
            if row[xn] != "" and row[yn] != "":
                got[int(row["id"])] = (float(row[xn]), float(row[yn]))
    return got, said


def lon_diff(a, b):
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def arc(a, b):
    """How far apart two longitude and latitude positions are, in degrees of arc: the difference
    in latitude, or in longitude times the cosine of the latitude nearer a pole, whichever is
    larger. At a pole, every longitude is the same place."""
    lat = math.radians(min(90.0, max(abs(a[1]), abs(b[1]))))
    return max(abs(a[1] - b[1]), lon_diff(a[0], b[0]) * math.cos(lat))


def transform(t, pos, keep):
    """PROJ's transformation of `pos` by `t`, or None when there is none to keep."""
    if pos is None:
        return None
    x, y = t.transform(*pos)
    return (x, y) if keep(x, y) else None


def lonlat(lon, lat):
    return math.isfinite(lon) and math.isfinite(lat)


def spread(values, present):
    """`values`, one for each item of `present` that is not None, in their places."""
    it = iter(values)
    return [None if x is None else next(it) for x in present]


# Whose answer is the grid point's, where gtx and PROJ differ.
CLASSES = {
    "gtx": "gtx's answer is the point's, and PROJ's is not",
    "only-gtx": "gtx's answer is the point's, and PROJ gives none",
    "proj": "PROJ's answer is the point's, and gtx's is not",
    "only-proj": "PROJ's answer is the point's, and gtx gives none",
    "both": "both answers are the point's",
    "own": "each answer goes back to the point by its own inverse, and not the other's",
    "neither": "neither answer is the point's",
    "only-gtx-off": "only gtx gives an answer, and it is not the point's",
    "only-proj-off": "only PROJ gives an answer, and it is not the point's",
}


# What the differences found are, each with the CRSs, the check and the classes that show it, so
# that the report explains the ones it finds, and with the PROJs it was found with. They were
# looked into with PROJ 9.3.0, which the registry comes from, and 9.8.1.
EQUAL_AREA = ["EPSG:6933", "EPSG:3035", "EPSG:6931", "EPSG:6932", "EPSG:8857", "+proj=laea +lat_0=0 +lon_0=20 +ellps=WGS84"]
EDGES = ["ESRI:54009", "+proj=moll +lon_0=150 +R=6371000", "ESRI:54030", "+proj=robin +lon_0=150 +R=6371000"]
def pole(lon, lat):
    return abs(lat) == 90.0


def not_pole(lon, lat):
    return abs(lat) != 90.0


CAUSES = [
    {
        "title": "The authalic latitude", "crs": EQUAL_AREA, "kind": "inverse", "classes": ["gtx"],
        "where": not_pole, "proj": lambda v: v < (9, 6),
        "text": "The equal-area projections on an ellipsoid, the cylindrical, Lambert azimuthal and Equal Earth, "
        "project an authalic latitude, and PROJ 9.5 and earlier turn it back into a geodetic one with a short series "
        "that is out by up to 1.4e-8°, 1.6 mm on the ground, so their inverse misses the grid point at most "
        "latitudes. gtx's conversion goes back to it, and PROJ 9.8 agrees with gtx.",
    },
    {
        "title": "The poles of Equal Earth", "crs": ["EPSG:8857"], "kind": "inverse", "classes": ["gtx"], "where": pole,
        "text": "Near a pole of Equal Earth the latitude changes fast with y, so that a unit in the last place of y "
        "is about 1e-6° of latitude. PROJ's inverse takes its own positions of the poles to 89.9999934°, 0.7 m from "
        "them, and gtx's takes them to the poles.",
    },
    {
        "title": "The south pole of Equal Earth", "crs": ["EPSG:8857"], "kind": "inverse", "classes": ["neither"],
        "where": pole,
        "text": "PROJ's position of the south pole is a few units in the last place short of its position of "
        "the north pole, and gtx's inverse takes it to 89.9999987°S, so that neither answer is the pole.",
    },
    {
        "title": "The edges of Mollweide and Robinson", "crs": EDGES, "kind": "inverse", "classes": ["only-gtx"],
        "text": "PROJ's inverse refuses its own positions of some points on the meridians at ±180°, which come out "
        "a hair beyond the edge of the map, and gtx's takes them back to the grid points.",
    },
    {
        "title": "Robinson's table", "crs": ["ESRI:54030"], "kind": "inverse", "classes": ["gtx"],
        "text": "PROJ's inverse of ESRI:54030 misses 15°, 30° and 60° north and south, three of the latitudes of "
        "Robinson's table, by up to 1.4e-5°, 1.6 m, and gtx's takes them back to the grid points. The Robinson of "
        "the PROJ string, on a smaller sphere, has no such misses.",
    },
    {
        "title": "The horizon of the orthographic projection", "crs": ["+proj=ortho +lat_0=90 +lon_0=0 +R=6378137"],
        "kind": "inverse", "classes": ["gtx"],
        "text": "On the horizon of the polar orthographic projection, the equator, a unit in the last place of a "
        "position is about 1e-6° of latitude. PROJ's inverse puts its own positions of the equator at 8.5e-7°N, "
        "9 cm from it, and gtx's at the equator.",
    },
    {
        "title": "The south pole of an equatorial Lambert azimuthal projection",
        "crs": ["+proj=laea +lat_0=0 +lon_0=20 +ellps=WGS84"], "kind": "forward", "classes": ["gtx"],
        "where": pole,
        "text": "PROJ takes the cosine of the authalic latitude from its sine, and so projects the south pole "
        "where 89.9999983°S would be, at each longitude, up to 0.27 m from it. gtx puts the pole at x = 0, which "
        "goes back to it, and so does PROJ 9.8.",
    },
    {
        "title": "PROJ's positions of that pole", "crs": ["+proj=laea +lat_0=0 +lon_0=20 +ellps=WGS84"],
        "kind": "inverse", "classes": ["neither"], "where": pole,
        "text": "gtx's inverse takes PROJ's positions of the south pole to 89.9999983°S, where they came from, "
        "and PROJ's puts some at 89.9999979°S or 89.9999985°S, so that neither answer is the pole.",
    },
    {
        "title": "The poles of Mercator", "crs": ["+proj=merc +lat_ts=45 +lon_0=0 +ellps=WGS84"], "kind": "forward",
        "classes": ["only-proj"], "where": pole,
        "text": "A pole is infinitely far from the equator in Mercator, and gtx gives it no position. PROJ gives "
        "y = ±171,751,098 m, from the tangent of 90° in floating point, which is the position of a latitude "
        "3.5e-15° from the pole, so its inverse takes it to the pole.",
    },
    {
        "title": "Equidistant cylindrical on the ellipsoid", "crs": ["EPSG:4087", "ESRI:54001", "ESRI:54002"],
        "kind": "forward", "classes": ["own"],
        "text": "gtx, like PROJ 9.5 and earlier, projects these CRSs as on a sphere with the ellipsoid's semi-major "
        "axis. Later PROJs follow EPSG's method 1028, in which y is the distance along the meridian on the "
        "ellipsoid, so the two differ by up to 36 km, and each one's inverse takes its own positions back.",
    },
    {
        "title": "Equidistant cylindrical on the ellipsoid, back", "crs": ["EPSG:4087", "ESRI:54001", "ESRI:54002"],
        "kind": "inverse", "classes": ["proj"],
        "text": "For the same reason, gtx's inverse of PROJ's ellipsoidal positions is not the grid point.",
    },
]


def proj_version():
    return tuple(int(n) for n in re.findall(r"\d+", pyproj.proj_version_str)[:3])


def verdict(w, g, w_ok, g_ok):
    if w is None:
        return "only-gtx" if g_ok else "only-gtx-off"
    if g is None:
        return "only-proj" if w_ok else "only-proj-off"
    return {(True, True): "both", (False, True): "gtx", (True, False): "proj", (False, False): "neither"}[(w_ok, g_ok)]


def check(exe, work, spec, turn):
    crs = CRS(spec)
    geo = crs.geodetic_crs
    src = geographic(spec, turn)
    to_m = crs.axis_info[0].unit_conversion_factor
    fwd = Transformer.from_crs(geo, crs, always_xy=True)
    inv = Transformer.from_crs(crs, geo, always_xy=True)
    pts = grid(crs)
    want = [transform(fwd, p, finite) for p in pts]
    name = re.sub(r"[^A-Za-z0-9]+", "-", spec).strip("-")[:60]
    target = spec.replace(" +type=crs", "")
    got, said_f = gtx_reproject(exe, work, name, pts, ["longitude", "latitude"], src, target)
    r = {
        "crs": target, "name": crs.name, "method": method(crs), "from": src, "points": len(pts),
        "said": said_f, "forward": {}, "inverse": {},
    }
    if got is None:
        r["refused"] = " ".join(said_f)
        return r
    # Back to longitude and latitude: PROJ's projected positions, by PROJ and by gtx, which is
    # the inverse check, and gtx's, by each, which judge gtx's forward answers.
    xy = [w for w in want if w is not None]
    from_pt = [p for p, w in zip(pts, want) if w is not None]
    back = [transform(inv, w, lonlat) for w in xy]
    got_b, said_i = gtx_reproject(exe, work, name + "-inverse", xy, ["x", "y"], target, src)
    r["said"] += said_i
    if got_b is None:
        r["refused"] = " ".join(said_i)
        return r
    mine = [g for g in got if g is not None]
    mine_g, _ = gtx_reproject(exe, work, name + "-back", mine, ["x", "y"], target, src)
    mine_g = mine_g or [None] * len(mine)
    proj_by_proj, proj_by_gtx = spread(back, want), spread(got_b, want)
    gtx_by_proj, gtx_by_gtx = [transform(inv, g, lonlat) for g in got], spread(mine_g, got)

    def judge_forward(k):
        p = pts[k]

        def leads(*backs):
            return all(b is not None and arc(b, p) <= DEGREES for b in backs)

        w, g = want[k], got[k]
        w_ok = w is not None and leads(proj_by_proj[k], proj_by_gtx[k])
        g_ok = g is not None and leads(gtx_by_proj[k], gtx_by_gtx[k])
        if w is not None and g is not None and not (w_ok or g_ok) and leads(proj_by_proj[k]) and leads(gtx_by_gtx[k]):
            return "own"
        return verdict(w, g, w_ok, g_ok)

    def judge_inverse(j):
        p = from_pt[j]
        w, g = back[j], got_b[j]
        return verdict(w, g, w is not None and arc(w, p) <= DEGREES, g is not None and arc(g, p) <= DEGREES)

    r["forward"] = compare(pts, want, got, lambda w, g: math.hypot(w[0] - g[0], w[1] - g[1]) * to_m, METRES, judge_forward, pts)
    r["inverse"] = compare(xy, back, got_b, arc, DEGREES, judge_inverse, from_pt)
    return r


def compare(inputs, want, got, error, tol, judge, origin):
    """How many points agree, the largest error, how many of the others are of each class, the
    grid points they came from, and the worst of them."""
    ok, worst, bad, both_none, classes, differ = 0, 0.0, [], 0, {}, []
    for k, (p, w, g) in enumerate(zip(inputs, want, got)):
        if w is None and g is None:
            ok += 1
            both_none += 1
            continue
        e = None if w is None or g is None else error(w, g)
        if e is not None:
            worst = max(worst, e)
            if e <= tol:
                ok += 1
                continue
        c = judge(k)
        classes[c] = classes.get(c, 0) + 1
        differ.append([*origin[k], c])
        bad.append({"at": p, "proj": w, "gtx": g, "error": e, "class": c})
    bad.sort(key=lambda b: -(b["error"] if b["error"] is not None else math.inf))
    return {"points": len(inputs), "agree": ok, "neither": both_none, "worst": worst, "classes": classes, "differ": differ, "bad": bad[:8], "bad_count": len(bad)}


def method(crs):
    with warnings.catch_warnings():
        # A PROJ string loses things a CRS has, which the name of its method is not among.
        warnings.simplefilter("ignore", UserWarning)
        m = re.search(r"\+proj=(\S+)", crs.to_proj4())
    return m.group(1) if m else ""


def fmt_err(e, unit):
    if e is None:
        return "—"
    return f"{e * 1000:.6f} mm" if unit == "m" else f"{e:.2e}°"


GTX_RIGHT = ("gtx", "only-gtx")
PROJ_RIGHT = ("proj", "only-proj")


def report(data, meta, results):
    rows = []
    fwd_pts = fwd_ok = inv_pts = inv_ok = 0
    fwd_worst = inv_worst = 0.0
    # The differences of each class, in each check, and the CRSs they are in.
    found = {kind: {c: [] for c in CLASSES} for kind in ("forward", "inverse")}
    # And the grid points they came from.
    origins = {kind: {r["crs"]: r[kind]["differ"] for r in results if r[kind]} for kind in ("forward", "inverse")}
    for r in results:
        f, i = r["forward"], r["inverse"]
        if "refused" in r:
            rows.append(f"<tr class='bad'><td>{html.escape(r['crs'])}</td><td>{html.escape(r['name'])}</td><td>{html.escape(r['method'])}</td>"
                        f"<td colspan='6' class='note'>refused: {html.escape(r['refused'])}</td></tr>")
            continue
        fwd_pts += f["points"]
        fwd_ok += f["agree"]
        inv_pts += i["points"]
        inv_ok += i["agree"]
        fwd_worst = max(fwd_worst, f["worst"])
        inv_worst = max(inv_worst, i["worst"])
        ok = f["agree"] == f["points"] and i["agree"] == i["points"]
        notes = []
        for kind, c, unit in (("forward", f, "m"), ("inverse", i, "°")):
            for cls, n in sorted(c["classes"].items(), key=lambda kv: -kv[1]):
                found[kind][cls].append((r["crs"], n))
                notes.append(f"<div><b>{kind}</b>, {n:,} point{'s' if n != 1 else ''}: {html.escape(CLASSES[cls])}</div>")
            for b in c["bad"][:3]:
                at = ", ".join(f"{v:.6f}" for v in b["at"])
                proj = "none" if b["proj"] is None else ", ".join(repr(v) for v in b["proj"])
                gtx = "none" if b["gtx"] is None else ", ".join(repr(v) for v in b["gtx"])
                notes.append(f"<div class='note'>{kind} ({at}): PROJ {proj}; gtx {gtx}; apart by {fmt_err(b['error'], unit)}</div>")
        if f["neither"]:
            notes.append(f"<div class='note'>{f['neither']} points neither can project</div>")
        notes += [f"<div class='note'>gtx: {html.escape(s)}</div>" for s in sorted(set(r["said"]))]
        rows.append(
            f"<tr class='{'ok' if ok else 'bad'}'><td>{html.escape(r['crs'])}</td><td>{html.escape(r['name'])}</td>"
            f"<td>{html.escape(r['method'])}</td><td>{html.escape(r['from'])}</td>"
            f"<td class='n'>{f['agree']:,} of {f['points']:,}</td><td class='n'>{f['worst'] * 1000:.6f}</td>"
            f"<td class='n'>{i['agree']:,} of {i['points']:,}</td><td class='n'>{i['worst']:.1e}</td>"
            f"<td class='wrap'>{''.join(notes)}</td></tr>"
        )
    refused = sum(1 for r in results if "refused" in r)
    passed = fwd_ok == fwd_pts and inv_ok == inv_pts and refused == 0
    verdict = "meets" if passed else "strictly does not meet"
    methods = sorted({r["method"] for r in results})
    geos = sorted({r["from"] for r in results})

    def total(kind, classes):
        return sum(n for c in classes for _, n in found[kind][c])

    differ = total("forward", CLASSES) + total("inverse", CLASSES)
    gtx_right = total("forward", GTX_RIGHT) + total("inverse", GTX_RIGHT)
    proj_right = total("forward", PROJ_RIGHT) + total("inverse", PROJ_RIGHT)
    summary = ""
    if differ:
        summary = (f" Of the {differ:,} points where they differ, gtx's answer is the grid point's and PROJ's is not, or PROJ "
                   f"gives none, at <b>{gtx_right:,}</b>; PROJ's is and gtx's is not, or gtx gives none, at <b>{proj_right:,}</b>; "
                   f"and at the other {differ - gtx_right - proj_right:,}, neither or both are, or each only by its own inverse. "
                   "<a href='#causes'>What the differences are</a> says why.")
    classes = []
    for c, label in CLASSES.items():
        fw, iv = total("forward", [c]), total("inverse", [c])
        if fw or iv:
            where = sorted({crs for kind in found for crs, _ in found[kind][c]})
            classes.append(f"<tr><td>{html.escape(label)}</td><td class='n'>{fw:,}</td><td class='n'>{iv:,}</td>"
                           f"<td class='wrap'>{html.escape(', '.join(where))}</td></tr>")
    # The causes that explain what this run found, and what is left unexplained.
    version = proj_version()
    explained = set()
    causes = []
    for cause in CAUSES:
        if not cause.get("proj", lambda v: True)(version):
            continue
        kind, test = cause["kind"], cause.get("where", lambda lon, lat: True)
        hits = []
        for crs in cause["crs"]:
            points = [(kind, crs, i) for i, (lon, lat, c) in enumerate(origins[kind].get(crs, [])) if c in cause["classes"] and test(lon, lat)]
            if points:
                hits.append((crs, len(points)))
                explained |= set(points)
        if not hits:
            continue
        where = ", ".join(f"{html.escape(crs)} ({n:,})" for crs, n in hits)
        causes.append(f"<li><b>{html.escape(cause['title'])}.</b> {html.escape(cause['text'])} "
                      f"<span class='note'>{kind.capitalize()}: {where}.</span></li>")
    unexplained = sum(len(points) for kind in origins for points in origins[kind].values()) - len(explained)
    if unexplained:
        causes.append(f"<li><b>{unexplained:,} differences have no explanation here.</b> The causes above were looked into "
                      "with PROJ 9.3.0 and 9.8.1.</li>")
    differences = ""
    if differ:
        differences = f"""<h2>Where They Differ</h2>
<p>Where gtx and PROJ differ, each answer is judged by the grid point it came from. An inverse answer is the grid point's when it is
within 1e-9° of it, and a forward answer is when PROJ's inverse and gtx's both take it back to within 1e-9° of it.</p>
<table><thead><tr><th>Whose answer is the grid point's</th><th>Forward</th><th>Inverse</th><th>CRSs</th></tr></thead>
<tbody>{''.join(classes)}</tbody></table>
<h2 id="causes">What the Differences Are</h2>
<ul>{''.join(causes)}</ul>
"""
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Transformations against PROJ</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 80rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
h2 {{ font-size: 1.15rem; margin-top: 2rem; }}
p.meta {{ color: #59636e; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; white-space: nowrap; vertical-align: top; }}
th {{ font-weight: 600; background: #f6f8fa; position: sticky; top: 0; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
td.wrap {{ white-space: normal; font-size: 12px; }}
tr.bad td:first-child {{ color: #cf222e; }}
li {{ margin-bottom: .5rem; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
.note {{ color: #59636e; white-space: normal; font-size: 12px; }}
</style></head><body>
<h1>Transformations against PROJ</h1>
<p class="meta">{html.escape(meta['gtx'])} · PROJ {html.escape(meta['proj'])}, through pyproj {html.escape(meta['pyproj'])} · {html.escape(meta['at'])}</p>
<p class="verdict">Over {len(results)} CRSs, <b>{fwd_ok:,} of {fwd_pts:,}</b> points project to within a millimetre of PROJ's
(the largest difference is {fwd_worst * 1000:.6f} mm), and <b>{inv_ok:,} of {inv_pts:,}</b> go back to within 1e-9 degrees
(the largest is {inv_worst:.1e}°), which {verdict} Phase 1's criterion.{f' {refused} CRSs were refused.' if refused else ''}{summary}</p>
<p>Each CRS gets a grid of {SIDE} by {SIDE} points over its area of use, edges included, in the geographic CRS it is based on.
<b>Forward</b>, gtx and PROJ project the grid, and their positions are compared, in metres. <b>Inverse</b>, both take PROJ's
projected positions back to longitude and latitude, and their answers are compared in degrees of arc: the difference in latitude, or
in longitude times the cosine of the latitude, whichever is larger, so that any longitude is the same place at a pole. A point that
neither can transform, such as one on the far side of the globe in an orthographic projection, agrees, and one that only one of them
can does not. gtx reads and writes the points as CSV, which keeps every bit of them.</p>
<p class="note">gtx does no datum shifts yet, so each CRS is reached from its own geographic CRS, as PROJ's projection alone is, and
the CRSs on WGS 84 are reached from {', '.join(WGS84)} in turn; a PROJ string with no datum is taken to be on WGS 84.
The geographic CRSs reached are {', '.join(geos)}. The methods are {', '.join(methods)}.</p>
{differences}<h2>Every CRS</h2>
<table><thead><tr><th>CRS</th><th>Name</th><th>Method</th><th>From</th><th>Forward within 1 mm</th><th>Largest (mm)</th>
<th>Inverse within 1e-9°</th><th>Largest (°)</th><th>Differences and notes</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p class="meta">The registry and the test vectors in pkg/crs come from PROJ 9.3.0, by tools/oracle/gen_crs.py.</p>
</body></html>
"""
    (data / "index.html").write_text(page)
    return passed, fwd_ok, fwd_pts, inv_ok, inv_pts


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--gtx", default=str(ROOT / "build" / "gtx"), help="the gtx to check")
    ap.add_argument("--data", default=str(ROOT / "build" / "crs-grid"), help="where the results go")
    args = ap.parse_args()
    if not pathlib.Path(args.gtx).exists():
        sys.exit(f"crs_grid: there is no {args.gtx}; build it with `blood build gtx.main -o build/gtx`")
    data = pathlib.Path(args.data)
    work = data / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    meta = {
        "gtx": subprocess.run([args.gtx, "--version"], capture_output=True, text=True).stdout.strip(),
        "proj": pyproj.proj_version_str,
        "pyproj": pyproj.__version__,
        "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    specs = [c for c in REGISTRY if not CRS(c).is_geographic] + EXTRA_VECTORS
    results = []
    turn = 0
    for spec in specs:
        r = check(args.gtx, work, spec, turn)
        if r["from"] in WGS84:
            turn += 1
        results.append(r)
        f, i = r["forward"], r["inverse"]
        if "refused" in r:
            print(f"!! {r['crs'][:40]:<40} refused: {r['refused'][:100]}", flush=True)
        else:
            mark = "  " if f["agree"] == f["points"] and i["agree"] == i["points"] else "!!"
            print(f"{mark} {r['crs'][:40]:<40} {r['method']:<8} forward {f['agree']:>4}/{f['points']:<4} {f['worst'] * 1000:10.6f} mm"
                  f"   inverse {i['agree']:>4}/{i['points']:<4} {i['worst']:.1e}°", flush=True)
            for kind, c in (("forward", f), ("inverse", i)):
                for cls, n in sorted(c["classes"].items(), key=lambda kv: -kv[1]):
                    print(f"     {kind} {n:>4}: {CLASSES[cls]}", flush=True)
    shutil.rmtree(work, ignore_errors=True)
    (data / "results.json").write_text(json.dumps({"meta": meta, "results": results}, indent=2) + "\n")
    passed, fo, fp, io, ip = report(data, meta, results)
    print(f"crs_grid: {fo:,} of {fp:,} forward and {io:,} of {ip:,} inverse within tolerance; wrote {data / 'index.html'}", file=sys.stderr)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
