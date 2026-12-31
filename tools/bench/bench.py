"""Time gtx's convert and reproject against GDAL's ogr2ogr, on Natural Earth's 1:10m layers.

Phase 1 asks that `convert` and `reproject` take no more than twice the time of ogr2ogr. Each
job is run by both tools, alternately, after a run of each that is not timed; the median of the
timed runs is compared, with the peak memory of each. Both outputs are read back with ogrinfo,
and a job whose outputs do not have the same features fails, however fast it is.

The layers are downloaded once, from naciscdn.org, into DATA/src/, and written by ogr2ogr in
each format into DATA/in/, as most software would write them. A layer of a million points,
made from a seed, is written there too, as CSV and then by ogr2ogr. The results go to
DATA/results.json and DATA/index.html. The status is 1 when a job takes more than twice
ogr2ogr's time, or its output differs.

Usage: python tools/bench/bench.py [--runs N] [-k TEXT] [--gdal DIR] [--gtx PATH] [--data DIR]

Needs build/gtx (`blood build gtx.main -o build/gtx`), and ogr2ogr and ogrinfo from GDAL 3.9
or later, with its Parquet driver: on PATH, or in --gdal DIR. Homebrew's gdal has it, as does
conda-forge's, with libgdal-arrow-parquet:

  micromamba create -p /tmp/gdal -c conda-forge gdal libgdal-arrow-parquet
  python tools/bench/bench.py --gdal /tmp/gdal/bin
"""

import argparse
import datetime
import html
import json
import os
import pathlib
import platform
import random
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]

NE = "https://naciscdn.org/naturalearth/10m"

# The layers, each with where it comes from and what it holds.
LAYERS = {
    "countries": ("cultural/ne_10m_admin_0_countries", "258 countries: large polygons"),
    "states": ("cultural/ne_10m_admin_1_states_provinces", "4,596 states and provinces: polygons, 121 fields"),
    "roads": ("cultural/ne_10m_roads", "56,600 roads: lines, 31 fields"),
    "places": ("cultural/ne_10m_populated_places", "7,342 places: points, 137 fields"),
}

# The layer made here rather than downloaded, and what it holds.
POINTS = 1_000_000
MADE = {"points": f"{POINTS:,} points, made from a seed: 4 fields"}

FORMATS = ["shp", "geojson", "fgb", "parquet"]

# The CRSs layers are reprojected to: Web Mercator, Europe's equal-area grid, and Equal Earth.
TARGETS = ["EPSG:3857", "EPSG:3035", "EPSG:8857"]

# Web Mercator's square: the y it reaches at latitude 85.06°, as it does x at longitude 180°.
MERCATOR_EDGE = 20037508.342789244


def jobs():
    """Each job: its name, what kind it is, the input, the output's format, and the CRS to
    reproject to, if any."""
    out = []
    for layer in ["states", "roads", "places"]:
        for a in FORMATS:
            for b in FORMATS:
                if a != b:
                    out.append((f"convert {layer}.{a} to .{b}", "convert", f"{layer}.{a}", b, None))
    out.append(("convert places.csv to .geojson", "convert", "places.csv", "geojson", None))
    out.append(("convert places.csv to .parquet", "convert", "places.csv", "parquet", None))
    out.append(("convert places.parquet to .csv", "convert", "places.parquet", "csv", None))
    for crs in TARGETS:
        out.append((f"reproject countries.fgb to {crs}", "reproject", "countries.fgb", "fgb", crs))
    for crs in TARGETS:
        out.append((f"reproject states.parquet to {crs}", "reproject", "states.parquet", "parquet", crs))
    out.append(("reproject roads.shp to EPSG:3857", "reproject", "roads.shp", "shp", "EPSG:3857"))
    out.append(("reproject roads.geojson to EPSG:8857", "reproject", "roads.geojson", "geojson", "EPSG:8857"))
    out.append(("reproject places.geojson to EPSG:8857", "reproject", "places.geojson", "geojson", "EPSG:8857"))
    out.append(("convert points.csv to .parquet", "convert", "points.csv", "parquet", None))
    out.append(("convert points.parquet to .fgb", "convert", "points.parquet", "fgb", None))
    out.append(("convert points.fgb to .geojson", "convert", "points.fgb", "geojson", None))
    out.append(("convert points.geojson to .parquet", "convert", "points.geojson", "parquet", None))
    out.append(("reproject points.parquet to EPSG:8857", "reproject", "points.parquet", "parquet", "EPSG:8857"))
    out.append(("reproject points.fgb to EPSG:3857", "reproject", "points.fgb", "fgb", "EPSG:3857"))
    return out


def tool(gdal, name):
    path = pathlib.Path(gdal) / name if gdal else shutil.which(name)
    if not path or not pathlib.Path(path).exists():
        sys.exit(f"bench: cannot find {name}; give the directory GDAL's programs are in with --gdal")
    return str(path)


def fetch(data):
    """The layers, downloaded and unzipped into DATA/src/ the first time."""
    src = data / "src"
    src.mkdir(parents=True, exist_ok=True)
    for layer, (where, _) in LAYERS.items():
        stem = where.split("/")[1]
        if (src / stem / f"{stem}.shp").exists():
            continue
        z = src / f"{stem}.zip"
        print(f"bench: downloading {NE}/{where}.zip", file=sys.stderr)
        with urllib.request.urlopen(f"{NE}/{where}.zip") as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(src / stem)
        z.unlink()
    return src


def prepare(data, src, ogr2ogr):
    """Each layer in each format, as ogr2ogr writes it, in DATA/in/."""
    inp = data / "in"
    inp.mkdir(parents=True, exist_ok=True)
    for layer, (where, _) in LAYERS.items():
        stem = where.split("/")[1]
        shp = src / stem / f"{stem}.shp"
        for ext in ["shp", "shx", "dbf", "prj", "cpg"]:
            if not (inp / f"{layer}.{ext}").exists():
                shutil.copy(src / stem / f"{stem}.{ext}", inp / f"{layer}.{ext}")
        for fmt in ["geojson", "fgb", "parquet"]:
            if not (inp / f"{layer}.{fmt}").exists():
                subprocess.run([ogr2ogr, "-nlt", "PROMOTE_TO_MULTI", "-nln", layer, str(inp / f"{layer}.{fmt}"), str(shp)], check=True)
    if not (inp / "places.csv").exists():
        subprocess.run([ogr2ogr, "-lco", "GEOMETRY=AS_XY", str(inp / "places.csv"), str(inp / "places.shp")], check=True)
    if not (inp / "points.csv").exists():
        print(f"bench: making {POINTS:,} points", file=sys.stderr)
        make_points(inp / "points.csv")
    for fmt in ["geojson", "fgb", "parquet"]:
        if not (inp / f"points.{fmt}").exists():
            subprocess.run([ogr2ogr, "-nln", "points", *csv_options(), str(inp / f"points.{fmt}"), str(inp / "points.csv")], check=True)
    return inp


def make_points(path):
    """POINTS points, spread over the globe, each with an id, a name, a kind and a value. The
    seed is fixed, so each machine makes the same file."""
    rng = random.Random(1)
    kinds = ["school", "clinic", "park", "station", "market"]
    with open(path, "w", newline="") as f:
        f.write("id,name,kind,value,lon,lat\n")
        for i in range(POINTS):
            f.write(f"{i},place {i},{rng.choice(kinds)},{rng.uniform(0, 1000):.3f},{rng.uniform(-180, 180):.6f},{rng.uniform(-80, 80):.6f}\n")


def csv_options():
    """What ogr2ogr needs to read the coordinates of a CSV layer, as gtx finds them."""
    return ["-oo", "X_POSSIBLE_NAMES=X,lon", "-oo", "Y_POSSIBLE_NAMES=Y,lat", "-a_srs", "EPSG:4326"]


def commands(job, inp, out, gtx, ogr2ogr):
    """The gtx and ogr2ogr commands that do the job, writing to OUT."""
    _, kind, source, fmt, crs = job
    i = str(inp / source)
    g = str(out / "gtx" / f"{fmt}.{fmt}")
    o = str(out / "ogr2ogr" / f"{fmt}.{fmt}")
    gtx_cmd = [gtx, kind, i, g, "--quiet"] + (["--to", crs] if crs else [])
    ogr_cmd = [ogr2ogr]
    if source.endswith(".csv"):
        ogr_cmd += csv_options()
    if fmt == "fgb":
        # FlatGeobuf has one geometry type to a layer, so GDAL needs telling to make it multi,
        # as gtx does.
        ogr_cmd += ["-nlt", "PROMOTE_TO_MULTI"]
    if fmt == "csv":
        ogr_cmd += ["-lco", "GEOMETRY=AS_WKT"]
    if crs:
        ogr_cmd += ["-t_srs", crs]
    ogr_cmd += [o, i]
    return gtx_cmd, ogr_cmd, g, o


def clear(out):
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)


def timed(cmd):
    """Runs CMD, and gives its wall time in seconds and its peak memory in bytes."""
    start = time.perf_counter()
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    _, status, usage = os.wait4(p.pid, 0)
    seconds = time.perf_counter() - start
    err = p.stderr.read().decode(errors="replace")
    p.stderr.close()
    p.returncode = os.waitstatus_to_exitcode(status)
    if p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed with status {p.returncode}:\n{err}")
    # ru_maxrss is in bytes on macOS, and in kilobytes on Linux.
    rss = usage.ru_maxrss if sys.platform == "darwin" else usage.ru_maxrss * 1024
    return seconds, rss


def summary(ogrinfo, path):
    """What ogrinfo finds in PATH: its feature count and extent."""
    p = subprocess.run([ogrinfo, "-json", "-so", "-al", path], capture_output=True, text=True, check=True)
    j = json.loads(p.stdout)
    layer = j["layers"][0]
    geom = layer.get("geometryFields") or [{}]
    return {"features": layer.get("featureCount"), "extent": geom[0].get("extent")}


def same_output(ogrinfo, g, o, crs):
    """Whether the outputs differ, in words, or None; and a note on how they differ where the
    difference is expected."""
    a = summary(ogrinfo, g)
    b = summary(ogrinfo, o)
    if a["features"] != b["features"]:
        return f"gtx wrote {a['features']} features, and ogr2ogr {b['features']}", None
    ea, eb = a["extent"], b["extent"]
    note = None
    if ea and eb:
        compared = [0, 1, 2, 3]
        if crs == "EPSG:3857" and eb[1] < -MERCATOR_EDGE * 1.01:
            # Web Mercator cannot show a pole. GDAL writes the South Pole far below the map, and
            # gtx leaves a feature that reaches it empty, with a warning, so the bottom of the
            # extents differs.
            compared = [0, 2, 3]
            note = f"Antarctica reaches the pole: ogr2ogr writes it at y = {eb[1]:,.0f}, and gtx leaves it empty"
        # In meters, a projected extent can be a little off and still be the same; in degrees
        # it must be within a millionth.
        tol = 0.01 if crs else 1e-6
        for i in compared:
            x, y = ea[i], eb[i]
            if abs(x - y) > tol * max(1.0, abs(y) if crs else 1.0):
                return f"gtx's extent is {ea}, and ogr2ogr's {eb}", None
    return None, note


def size_of(path):
    p = pathlib.Path(path)
    if p.suffix == ".shp":
        return sum(f.stat().st_size for f in p.parent.glob(p.stem + ".*") if f.suffix in {".shp", ".shx", ".dbf", ".prj", ".cpg"})
    return p.stat().st_size


def version(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def megabytes(n):
    return f"{n / 1e6:.1f} MB"


def report(data, meta, results):
    rows = []
    worst = max((r["ratio"] for r in results), default=1)
    scale = max(2.0, worst)
    for r in results:
        ok = r["ratio"] <= 2 and not r["differs"]
        bar = min(100, 100 * r["ratio"] / scale)
        line = 100 * 1 / scale
        limit = 100 * 2 / scale
        rows.append(
            f"<tr class='{'ok' if ok else 'bad'}'><td>{html.escape(r['job'])}</td>"
            f"<td class='n'>{megabytes(r['input_bytes'])}</td>"
            f"<td class='n'>{r['gtx_s'] * 1000:.0f} ms</td><td class='n'>{r['ogr_s'] * 1000:.0f} ms</td>"
            f"<td class='n'><b>{r['ratio']:.2f}×</b></td>"
            f"<td class='bar'><div class='b' style='width:{bar:.1f}%'></div>"
            f"<div class='one' style='left:{line:.1f}%'></div><div class='two' style='left:{limit:.1f}%'></div></td>"
            f"<td class='n'>{megabytes(r['gtx_rss'])}</td><td class='n'>{megabytes(r['ogr_rss'])}</td>"
            f"<td>{html.escape(r['differs'] or '')}<span class='note'>{html.escape(r.get('note') or '')}</span></td></tr>"
        )
    passed = sum(1 for r in results if r["ratio"] <= 2 and not r["differs"])
    geo = statistics.geometric_mean([r["ratio"] for r in results]) if results else 0
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>gtx against ogr2ogr</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 74rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
p.meta {{ color: #59636e; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; white-space: nowrap; }}
th {{ font-weight: 600; background: #f6f8fa; position: sticky; top: 0; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
td.bar {{ width: 22%; position: relative; }}
.b {{ height: .8rem; background: #2f81f7; border-radius: 2px; }}
tr.bad .b {{ background: #cf222e; }}
.one, .two {{ position: absolute; top: 0; bottom: 0; border-left: 1px dashed #8c959f; }}
.two {{ border-left: 2px solid #cf222e; }}
tr.bad td:first-child {{ color: #cf222e; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
.note {{ color: #59636e; white-space: normal; font-size: 12px; }}
</style></head><body>
<h1>gtx against ogr2ogr</h1>
<p class="meta">{html.escape(meta['gtx'])} · {html.escape(meta['gdal'])} · {html.escape(meta['machine'])} ·
median of {meta['runs']} runs · {html.escape(meta['at'])}</p>
<p class="verdict"><b>{passed} of {len(results)}</b> jobs take no more than twice ogr2ogr's time, and make what it makes.
The geometric mean of gtx's time over ogr2ogr's is <b>{geo:.2f}×</b>.
The dashed line is ogr2ogr's time, and the red one twice it.</p>
<table><thead><tr><th>Job</th><th>Input</th><th>gtx</th><th>ogr2ogr</th><th>Ratio</th><th></th>
<th>gtx memory</th><th>ogr2ogr memory</th><th>Output</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p class="meta">The layers are Natural Earth's at 1:10m, in the public domain: {', '.join(html.escape(d) for _, d in LAYERS.values())};
and {html.escape(MADE['points'])}.
Each input but the CSV of points was written by ogr2ogr. Memory is each process's peak resident size.</p>
</body></html>
"""
    (data / "index.html").write_text(page)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", type=int, default=5, help="timed runs of each tool for each job")
    ap.add_argument("-k", dest="only", default="", help="run only the jobs whose names hold TEXT")
    ap.add_argument("--gdal", default="", help="the directory ogr2ogr and ogrinfo are in")
    ap.add_argument("--gtx", default=str(ROOT / "build" / "gtx"), help="the gtx to time")
    ap.add_argument("--data", default=str(ROOT / "build" / "bench"), help="where the layers and results go")
    args = ap.parse_args()

    data = pathlib.Path(args.data)
    ogr2ogr = tool(args.gdal, "ogr2ogr")
    ogrinfo = tool(args.gdal, "ogrinfo")
    if not pathlib.Path(args.gtx).exists():
        sys.exit(f"bench: there is no {args.gtx}; build it with `blood build gtx.main -o build/gtx`")
    inp = prepare(data, fetch(data), ogr2ogr)
    out = data / "out"

    meta = {
        "gtx": version([args.gtx, "--version"]),
        "gdal": version([ogr2ogr, "--version"]).split(",")[0],
        "machine": f"{platform.machine()} {platform.processor() or ''} {platform.system()} {platform.release()}".strip(),
        "runs": args.runs,
        "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    try:
        meta["machine"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() or meta["machine"]
    except OSError:
        pass

    results = []
    for job in jobs():
        if args.only not in job[0]:
            continue
        gtx_cmd, ogr_cmd, g, o = commands(job, inp, out, args.gtx, ogr2ogr)
        gt, ot, gm, om = [], [], [], []
        try:
            for i in range(args.runs + 1):
                for cmd, path, times, mem in [(gtx_cmd, g, gt, gm), (ogr_cmd, o, ot, om)]:
                    clear(pathlib.Path(path).parent)
                    s, rss = timed(cmd)
                    if i > 0:
                        times.append(s)
                        mem.append(rss)
            differs, note = same_output(ogrinfo, g, o, job[4])
        except RuntimeError as e:
            print(f"bench: {job[0]}: {e}", file=sys.stderr)
            gt, ot, gm, om = gt or [float("nan")], ot or [float("nan")], gm or [0], om or [0]
            differs, note = "a command failed", None
        r = {
            "job": job[0],
            "input_bytes": size_of(inp / job[2]),
            "gtx_s": statistics.median(gt),
            "ogr_s": statistics.median(ot),
            "gtx_rss": max(gm),
            "ogr_rss": max(om),
            "differs": differs,
            "note": note,
        }
        r["ratio"] = r["gtx_s"] / r["ogr_s"]
        results.append(r)
        mark = "  " if r["ratio"] <= 2 and not differs else "!!"
        print(f"{mark} {r['job']:<42} gtx {r['gtx_s'] * 1000:7.0f} ms   ogr2ogr {r['ogr_s'] * 1000:7.0f} ms   {r['ratio']:5.2f}x   {differs or note or ''}", flush=True)

    data.mkdir(parents=True, exist_ok=True)
    (data / "results.json").write_text(json.dumps({"meta": meta, "results": results}, indent=2) + "\n")
    report(data, meta, results)
    shutil.rmtree(out, ignore_errors=True)
    print(f"bench: wrote {data / 'index.html'}", file=sys.stderr)
    bad = [r for r in results if r["ratio"] > 2 or r["differs"]]
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
