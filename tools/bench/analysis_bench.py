"""Time gtx's analysis operations against GDAL and GeoPandas, on Natural Earth's 1:10m layers.

Phase 4 asks that each analysis operation take no more than twice the time of the fastest other
tool that does the same job. Each job is run by each tool that can do it, in turn, after a run of
each that is not timed; the medians of the timed runs are compared. A tool whose first run takes
more than a minute is timed by that run alone, as warming its caches no longer matters. GDAL's
programs are timed as
processes. GeoPandas is timed from reading its inputs to writing its output, after its imports,
as tools/bench/analysis_gpd.py measures it, which is the time it would take in a session that has
already started; the whole process's time is shown beside it. Every output is FlatGeobuf.

Each output is read back, and its features counted and measured: the total area of polygons or
length of lines, in the units of its CRS. Where the tools make different numbers of features, or
measures that differ, the job says why: the tools do not all draw the line in the same place,
and a note says where each does.

The layers are those of tools/bench/bench.py, in DATA/in/, with Natural Earth's lakes, and the
places, roads and countries in Equal Earth (EPSG:8857), for the jobs measured in meters. The
results go to DATA/analysis/results.json and DATA/analysis/index.html. The status is 1 when a job
takes more than twice the fastest other tool's time.

Usage: python tools/bench/analysis_bench.py [--runs N] [-k TEXT] [--gdal DIR] [--gtx PATH] [--data DIR]

Needs build/gtx, GDAL 3.12 or later (for `gdal vector layer-algebra`, `convex-hull` and
`concave-hull`), and GeoPandas, which uv can supply:

  uv run --with geopandas --with pyarrow --with shapely==2.2.0 --with h3 python tools/bench/analysis_bench.py --gdal /tmp/gdal/bin

h3-py, for the H3 jobs, is H3's own C library. With -k, the other jobs' results from the last run
are kept in the results and the page.
"""

import argparse
import datetime
import html
import json
import math
import pathlib
import platform
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bench  # noqa: E402

ROOT = bench.ROOT
GPD = pathlib.Path(__file__).resolve().parent / "analysis_gpd.py"

LAKES = ("physical/ne_10m_lakes", "1,355 lakes and reservoirs: polygons")

# The layers reprojected to Equal Earth, for the jobs in meters.
PROJECTED = ["places", "roads", "countries"]

# The continents of Natural Earth's countries, which `split` makes a layer of each.
CONTINENTS = ["Africa", "Antarctica", "Asia", "Europe", "North America", "Oceania", "Seven seas (open ocean)", "South America"]


def jobs():
    """Each job: its name, the measure its outputs are compared by, the inputs, gtx's arguments
    after the input and output, GDAL's commands (a function of the inputs and output) or None,
    and a note on how the tools' outputs differ, where they do."""
    la = lambda op, kind: lambda i, o: [[gdal_cmd(), "vector", "layer-algebra", "-q", "--operation", op, "-i", i[0], "--method", i[1], "-o", o, "--geometry-type", kind]]
    return [
        ("intersect", "length", ["roads.fgb", "countries.fgb"], ["--with", "{1}"], la("intersection", "GEOMETRY"),
         "GDAL keeps the points where a road only touches a country, as features of their own."),
        ("identity", "length", ["roads.fgb", "countries.fgb"], ["--with", "{1}"], la("identity", "GEOMETRY"),
         "GDAL and GeoPandas keep 238 pieces of road outside every country, none longer than 10⁻¹³ degrees, where a road crosses from one country into the next; "
         "worked exactly, it crosses with no gap there. GDAL keeps the point where a road only touches a country, too."),
        ("union", "area", ["countries.fgb", "lakes.fgb"], ["--with", "{1}"], la("union", "GEOMETRY"),
         "GDAL and GeoPandas keep 21 slivers of 10⁻¹⁶ square degrees or less, where a lake's edge and a country's run together."),
        ("symmetric-difference", "area", ["countries.fgb", "lakes.fgb"], ["--with", "{1}"], la("sym-difference", "GEOMETRY"),
         "GDAL and GeoPandas keep 21 slivers of lakes, of 10⁻¹⁶ square degrees or less, where a lake's edge and a country's run together."),
        ("spatial-join within", "count", ["places.fgb", "states.fgb"], ["--with", "{1}", "--relation", "within"], None, None),
        ("spatial-join stats", "area", ["countries.fgb", "places.fgb"], ["--with", "{1}", "--relation", "contains", "--stats", "POP_MAX:sum"], None, None),
        ("near", "count", ["places_8857.fgb", "roads_8857.fgb"], ["--to", "{1}"], None, None),
        ("near-table", "length", ["places_8857.fgb", "roads_8857.fgb"], ["--to", "{1}", "--closest", "1"], None, None),
        ("ring-buffer", "area", ["places_8857.fgb"], ["--distances", "10,25,50km"], None, None),
        ("ring-buffer dissolve", "area", ["places_8857.fgb"], ["--distances", "10,25,50km", "--dissolve"], None, None),
        ("voronoi", "area", ["places_8857.fgb"], [], None, None),
        ("delaunay", "area", ["places_8857.fgb"], [], None, None),
        ("delaunay edges", "length", ["places_8857.fgb"], ["--edges"], None, None),
        ("hull convex", "area", ["states.fgb"], [], lambda i, o: [[gdal_cmd(), "vector", "convex-hull", "-i", i[0], "-o", o]], None),
        ("hull concave", "area", ["states.fgb"], ["--method", "concave", "--ratio", "0.3"],
         lambda i, o: [[gdal_cmd(), "vector", "concave-hull", "--ratio", "0.3", "-i", i[0], "-o", o]],
         "Where GDAL's GEOS is 3.15, its concave hulls are not those of GEOS 3.14, which gtx and shapely 2.2 make the same, feature for feature."),
        ("hull by", "area", ["states.fgb"], ["--by", "admin"], None, None),
        ("split", "length", ["roads.fgb", "countries.fgb"], ["--with", "{1}", "--field", "CONTINENT", "--format", "fgb"], split_cmds,
         "GDAL and GeoPandas keep a ferry that only touches New Zealand's coast, at its two ends, as two points."),
        ("summarize-within", "area", ["countries_8857.fgb", "roads_8857.fgb"], ["--with", "{1}"], None, None),
        ("boundary", "length", ["states.fgb"], [], lambda i, o: [[ogr2ogr_cmd(), "-nlt", "MULTILINESTRING", o, i[0]]], None),
        ("boundary neighbors", "length", ["states.fgb"], ["--neighbors"], None,
         "gtx makes every edge once, the coasts too, each with the polygons either side; the GeoPandas recipe makes only the edges two neighbors share."),
        ("tabulate-intersection", "area field", ["countries.fgb", "lakes.fgb"], ["--with", "{1}"], None,
         "gtx measures the pieces on the sphere, with great-circle edges; the GeoPandas recipe measures them in a cylindrical equal-area projection of the same sphere."),
        ("h3-grid", "count", ["lakes.fgb"], ["--resolution", "5"], None,
         "h3-py leaves out the 2 cells that hold a whole island of Lake Victoria and of the Great Salt Lake, with their centers on it: "
         "their edges cross none of the lake's, and their centers are not in it, though most of each cell is."),
        ("h3-grid center", "count", ["countries.fgb"], ["--resolution", "4", "--contain", "center"], None, None),
        ("h3-bin", "count", ["places.fgb"], ["--resolution", "4", "--stats", "POP_MAX:sum"], None, None),
    ]


# The GDAL programs, found once in main().
GDAL = {}


def gdal_cmd():
    return GDAL["gdal"]


def ogr2ogr_cmd():
    return GDAL["ogr2ogr"]


def split_cmds(i, o):
    """ogr2ogr clipping the roads to each continent's countries in turn, as `split` does, into
    the folder O."""
    return [[ogr2ogr_cmd(), "-nlt", "GEOMETRY", "-clipsrc", i[1], "-clipsrcwhere", f"CONTINENT = '{c}'", str(pathlib.Path(o) / f"{c}.fgb"), i[0]] for c in CONTINENTS]


def prepare_more(data, inp, ogr2ogr):
    """The lakes, downloaded into DATA/src/ the first time, and the layers in Equal Earth."""
    src = data / "src"
    where, _ = LAKES
    stem = where.split("/")[1]
    if not (src / stem / f"{stem}.shp").exists():
        z = src / f"{stem}.zip"
        print(f"bench: downloading {bench.NE}/{where}.zip", file=sys.stderr)
        with urllib.request.urlopen(f"{bench.NE}/{where}.zip") as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(src / stem)
        z.unlink()
    if not (inp / "lakes.fgb").exists():
        subprocess.run([ogr2ogr, "-nlt", "PROMOTE_TO_MULTI", "-nln", "lakes", str(inp / "lakes.fgb"), str(src / stem / f"{stem}.shp")], check=True)
    for layer in PROJECTED:
        if not (inp / f"{layer}_8857.fgb").exists():
            subprocess.run([ogr2ogr, "-t_srs", "EPSG:8857", "-nlt", "PROMOTE_TO_MULTI", "-nln", f"{layer}_8857", str(inp / f"{layer}_8857.fgb"), str(inp / f"{layer}.fgb")], check=True)


def run(cmd):
    """Runs CMD, and gives its wall time in seconds and its standard output."""
    start = time.perf_counter()
    p = subprocess.run(cmd, capture_output=True, text=True)
    seconds = time.perf_counter() - start
    if p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed with status {p.returncode}:\n{p.stderr.strip()[-2000:]}")
    return seconds, p.stdout


def peak(cmd):
    """The peak memory of CMD, in bytes, from one more run."""
    _, rss = bench.timed(cmd)
    return rss


def measure(path, kind):
    """The features in PATH, a layer or a folder of them, and their total area or length, or the
    total of a field, for KIND "NAME field"."""
    import pyogrio
    import shapely

    paths = sorted(pathlib.Path(path).glob("*.fgb")) if pathlib.Path(path).is_dir() else [pathlib.Path(path)]
    count, total = 0, 0.0
    for p in paths:
        if kind.endswith(" field"):
            name = kind.removesuffix(" field")
            _, table = pyogrio.read_arrow(str(p), columns=[name], read_geometry=False)
            count += table.num_rows
            total += float(sum(v for v in table.column(name).to_pylist() if v is not None))
            continue
        meta, table = pyogrio.read_arrow(str(p), columns=[])
        geoms = shapely.from_wkb(table.column(meta.get("geometry_name") or "wkb_geometry").to_numpy(zero_copy_only=False))
        count += len(geoms)
        if kind == "area":
            total += float(shapely.area(geoms).sum())
        elif kind == "length":
            total += float(shapely.length(geoms).sum())
    return count, total


def clear(path, folder=False):
    """Removes PATH, and makes it an empty folder again when FOLDER is set."""
    p = pathlib.Path(path)
    if p.is_dir():
        shutil.rmtree(p)
    elif p.exists():
        p.unlink()
    if folder:
        p.mkdir(parents=True)


# A first run longer than this is the only one timed.
SLOW_S = 60.0


def time_tool(cmds, out, runs, kind, folder=False):
    """The median wall time of running CMDS, one after another, the peak memory of the largest,
    and the features and measure of what they make in OUT, a folder they write into when FOLDER
    is set; the first run is not timed, unless it is slower than SLOW_S."""
    times = []
    for i in range(runs + 1):
        clear(out, folder)
        s = 0.0
        for c in cmds:
            s += run(c)[0]
        if i > 0:
            times.append(s)
        elif s > SLOW_S:
            times.append(s)
            break
    made = measure(out, kind)
    clear(out, folder)
    rss = max(peak(c) for c in cmds)
    clear(out)
    return statistics.median(times), rss, made


def time_gpd(job, out, inputs, runs, kind):
    """The medians of GeoPandas's work times and of its whole process's, its peak memory, and
    the features and measure of what it makes; or None and why it cannot do the job."""
    cmd = [sys.executable, str(GPD), job, out, *inputs]
    work, whole = [], []
    for i in range(runs + 1):
        clear(out)
        s, stdout = run(cmd)
        j = json.loads(stdout.strip().splitlines()[-1])
        if "unsupported" in j:
            return None, j["unsupported"]
        if i > 0 or s > SLOW_S:
            work.append(j["seconds"])
            whole.append(s)
        if i == 0 and s > SLOW_S:
            break
    made = measure(out, kind)
    clear(out)
    rss = peak(cmd)
    clear(out)
    return {"work_s": statistics.median(work), "process_s": statistics.median(whole), "rss": rss, "made": made}, None


def agreement(a, b, kind):
    """How measure B differs from A, in words."""
    if kind == "count" or (a[1] == 0 and b[1] == 0):
        return "same" if a[0] == b[0] else f"{b[0] - a[0]:+,} features"
    rel = (b[1] - a[1]) / abs(a[1]) if a[1] else math.inf
    parts = []
    if a[0] != b[0]:
        parts.append(f"{b[0] - a[0]:+,} features")
    if abs(rel) > 1e-9:
        parts.append(f"{kind} {rel * 100:+.2g}%")
    return ", ".join(parts) or "same"


def seconds(s):
    if s is None:
        return "—"
    return f"{s * 1000:.0f} ms" if s < 10 else f"{s:.1f} s"


def report(dest, meta, results):
    rows = []
    worst = max((r["ratio"] for r in results if r["ratio"]), default=1)
    scale = max(2.0, worst)
    for r in results:
        ok = r["ratio"] is not None and r["ratio"] <= 2
        bar = min(100, 100 * (r["ratio"] or 0) / scale)
        line = 100 * 1 / scale
        limit = 100 * 2 / scale
        g = r.get("gpd") or {}
        out = [f"gtx {r['gtx_n']:,}"]
        if r.get("gdal_n") is not None:
            out.append(f"GDAL {r['gdal_n']:,} ({html.escape(r['gdal_vs'])})")
        if r.get("gpd_n") is not None:
            out.append(f"GeoPandas {r['gpd_n']:,} ({html.escape(r['gpd_vs'])})")
        gpd_cell = seconds(g.get("work_s")) if g else f"<span class='note'>{html.escape(r.get('gpd_why') or '—')}</span>"
        ratio = f"<b>{r['ratio']:.2f}×</b>" if r["ratio"] is not None else "—"
        rows.append(
            f"<tr class='{'ok' if ok else 'bad'}'><td>{html.escape(r['job'])}<div class='note'>{html.escape(r['inputs'])}</div></td>"
            f"<td class='n'>{seconds(r['gtx_s'])}</td><td class='n'>{seconds(r.get('gdal_s'))}</td>"
            f"<td class='n'>{gpd_cell}</td><td class='n dim'>{seconds(g.get('process_s'))}</td>"
            f"<td class='n'>{ratio}</td>"
            f"<td class='bar'><div class='b' style='width:{bar:.1f}%'></div>"
            f"<div class='one' style='left:{line:.1f}%'></div><div class='two' style='left:{limit:.1f}%'></div></td>"
            f"<td class='n'>{bench.megabytes(r['gtx_rss'])}</td>"
            f"<td>{'<br>'.join(out)}<div class='note'>{html.escape(r.get('note') or '')}</div></td></tr>"
        )
    timed = [r for r in results if r["ratio"] is not None]
    passed = sum(1 for r in timed if r["ratio"] <= 2)
    geo = statistics.geometric_mean([r["ratio"] for r in timed]) if timed else 0
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>gtx's analysis against GDAL and GeoPandas</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 84rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
p.meta {{ color: #59636e; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; vertical-align: top; }}
th {{ font-weight: 600; background: #f6f8fa; position: sticky; top: 0; white-space: nowrap; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
td.dim {{ color: #59636e; }}
td.bar {{ width: 16%; position: relative; }}
.b {{ height: .8rem; background: #2f81f7; border-radius: 2px; margin-top: .25rem; }}
tr.bad .b {{ background: #cf222e; }}
.one, .two {{ position: absolute; top: 0; bottom: 0; border-left: 1px dashed #8c959f; }}
.two {{ border-left: 2px solid #cf222e; }}
tr.bad td:first-child {{ color: #cf222e; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
.note {{ color: #59636e; font-size: 12px; }}
</style></head><body>
<h1>gtx's analysis against GDAL and GeoPandas</h1>
<p class="meta">{html.escape(meta['gtx'])} · {html.escape(meta['gdal'])} · GeoPandas {html.escape(meta['geopandas'])}, shapely {html.escape(meta['shapely'])} (GEOS {html.escape(meta['geos'])}) ·
{html.escape(meta['machine'])} · median of {meta['runs']} runs · {html.escape(meta['at'])}</p>
<p class="verdict"><b>{passed} of {len(timed)}</b> jobs take no more than twice the time of the fastest other tool.
The geometric mean of gtx's time over the fastest other's is <b>{geo:.2f}×</b>.
The dashed line is the fastest other tool's time, and the red one twice it.</p>
<table><thead><tr><th>Job</th><th>gtx</th><th>GDAL</th><th>GeoPandas</th><th>its process</th><th>Ratio</th><th></th>
<th>gtx memory</th><th>Features, and how each differs from gtx's</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p class="meta">GeoPandas's time is from reading its inputs to writing its output, after its imports; its whole process, with
Python starting and the imports, is the next column. A tool whose first run takes more than a minute is timed by that run alone. The ratio is gtx's time over the fastest other tool's.
Areas and lengths are totals in the units of each output's CRS, compared to gtx's; a field's is the total of its values.
The layers are Natural Earth's at 1:10m, in the public domain: {', '.join(html.escape(d) for _, d in bench.LAYERS.values())};
and {html.escape(LAKES[1])}; the jobs on `_8857` layers have them in Equal Earth, written by ogr2ogr.
Memory is the process's peak resident size.</p>
</body></html>
"""
    (dest / "index.html").write_text(page)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", type=int, default=3, help="timed runs of each tool for each job")
    ap.add_argument("-k", dest="only", default="", help="run only the jobs whose names hold TEXT")
    ap.add_argument("--gdal", default="", help="the directory GDAL's programs are in")
    ap.add_argument("--gtx", default=str(ROOT / "build" / "gtx"), help="the gtx to time")
    ap.add_argument("--data", default=str(ROOT / "build" / "bench"), help="where the layers are, and the results go")
    args = ap.parse_args()

    try:
        import geopandas
        import shapely
    except ImportError:
        sys.exit("bench: GeoPandas is missing; run the bench with `uv run --with geopandas --with pyarrow --with shapely==2.2.0 python ...`")
    data = pathlib.Path(args.data)
    for name in ["gdal", "ogr2ogr", "ogrinfo"]:
        GDAL[name] = bench.tool(args.gdal, name)
    if not pathlib.Path(args.gtx).exists():
        sys.exit(f"bench: there is no {args.gtx}; build it with `blood build gtx.main -o build/gtx`")
    inp = bench.prepare(data, bench.fetch(data), GDAL["ogr2ogr"])
    prepare_more(data, inp, GDAL["ogr2ogr"])
    dest = data / "analysis"
    work = dest / "out"
    work.mkdir(parents=True, exist_ok=True)

    meta = {
        "gtx": bench.version([args.gtx, "--version"]),
        "gdal": bench.version([GDAL["ogr2ogr"], "--version"]).split(",")[0],
        "geopandas": geopandas.__version__,
        "shapely": shapely.__version__,
        "geos": shapely.geos_version_string,
        "machine": f"{platform.machine()} {platform.system()} {platform.release()}",
        "runs": args.runs,
        "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    try:
        meta["machine"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() or meta["machine"]
    except OSError:
        pass

    results = []
    failed = False
    for name, kind, sources, extra, gdal_job, note in jobs():
        if args.only not in name:
            continue
        inputs = [str(inp / s) for s in sources]
        folder = name == "split"
        outs = {t: str(work / (t if folder else f"{t}.fgb")) for t in ["gtx", "gdal", "gpd"]}
        op = name.split(" ")[0]
        gtx_cmd = [args.gtx, op, inputs[0], outs["gtx"], "--quiet"] + [a.format(*inputs) for a in extra]
        r = {"job": name, "inputs": " and ".join(sources), "kind": kind, "note": note}
        try:
            r["gtx_s"], r["gtx_rss"], mine = time_tool([gtx_cmd], outs["gtx"], args.runs, kind)
            r["gtx_n"] = mine[0]
            others = []
            if gdal_job:
                r["gdal_s"], r["gdal_rss"], theirs = time_tool(gdal_job(inputs, outs["gdal"]), outs["gdal"], args.runs, kind, folder)
                r["gdal_n"], r["gdal_vs"] = theirs[0], agreement(mine, theirs, kind)
                others.append(r["gdal_s"])
            g, why = time_gpd(name, outs["gpd"], inputs, args.runs, kind)
            if g:
                theirs = g.pop("made")
                r["gpd"] = g
                r["gpd_n"], r["gpd_vs"] = theirs[0], agreement(mine, theirs, kind)
                others.append(g["work_s"])
            else:
                r["gpd_why"] = why
            r["ratio"] = r["gtx_s"] / min(others) if others else None
        except RuntimeError as e:
            print(f"bench: {name}: {e}", file=sys.stderr)
            failed = True
            continue
        finally:
            for o in outs.values():
                clear(o)
        results.append(r)
        mark = "  " if r["ratio"] is None or r["ratio"] <= 2 else "!!"
        g = r.get("gpd") or {}
        ratio = f"{r['ratio']:5.2f}x" if r["ratio"] is not None else "    —"
        print(
            f"{mark} {name:<22} gtx {seconds(r['gtx_s']):>8}   GDAL {seconds(r.get('gdal_s')):>8}   GeoPandas {seconds(g.get('work_s')):>8} ({seconds(g.get('process_s'))})   {ratio}"
            f"   {r.get('gdal_vs') or ''} {r.get('gpd_vs') or ''}",
            flush=True,
        )

    shutil.rmtree(work, ignore_errors=True)
    if args.only and (dest / "results.json").exists():
        # The jobs not run this time, as they were, in the jobs' order.
        ran = {r["job"]: r for r in results}
        earlier = {r["job"]: r for r in json.loads((dest / "results.json").read_text())["results"]}
        results = [ran.get(name) or earlier[name] for name, *_ in jobs() if name in ran or name in earlier]
    (dest / "results.json").write_text(json.dumps({"meta": meta, "results": results}, indent=2) + "\n")
    report(dest, meta, results)
    print(f"bench: wrote {dest / 'index.html'}", file=sys.stderr)
    bad = [r for r in results if r["ratio"] is not None and r["ratio"] > 2]
    sys.exit(1 if bad or failed else 0)


if __name__ == "__main__":
    main()
