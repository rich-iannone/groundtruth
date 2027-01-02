"""Time `gtx publish` against GDAL's PMTiles driver, cutting Natural Earth's layers and a million
points into vector tiles.

D19 asks that gtx at 1.0 be as fast as GDAL or faster on every job of the benchmark suite, with
peak memory no more than twice GDAL's; until then, a job may take no more than twice GDAL's time.
Each job is run by both tools, alternately, after a run of each that is not timed; the medians of
the timed runs are compared, with the peak memory of each. A tool whose first run takes more than
a minute is timed by that run alone. Both are timed as processes, as they are run at the command
line, with one thread each.

Each job cuts one layer, as tools/bench/bench.py writes it into DATA/in/ as FlatGeobuf, into a
PMTiles archive at zooms 0 to 7: `gtx publish IN -o OUT.pmtiles --max-zoom 7`, and ogr2ogr's
PMTiles driver with what gtx cuts with, as tools/oracle/tiles.py has it too: a grid of 4,096 to a
tile's side, a margin of 64, and simplification of 2 units before the last zoom and none at it.

Each archive is read here: its tiles, and their features, at each zoom. At the last zoom neither
tool simplifies, and the two agree when they have the same tiles and features. Points are the
exception: GDAL writes a point in the margin of each tile beside the one it is in as well, where
gtx writes each once, in its own tile; so there gtx agrees when it has each point of the layer
within Web Mercator's latitudes once, and GDAL no fewer. Before the last zoom the two differ by
design: gtx keeps one point to a cell of 16 units, where GDAL keeps at most 200,000 features and
500,000 bytes to a tile, as its defaults have it, and leaves out the rest; and they simplify in
ways of their own. tools/oracle/tiles.py checks every tile to the specifications, and gtx's shapes
against the source's.

GDAL's driver writes each feature's pieces into a temporary SQLite database as it reads them, and
reads them back a tile at a time, into a temporary MBTiles file it then turns into the archive;
gtx holds the layer and its tiles in memory until it writes the archive, which shows in its peak
memory on the largest layer.

The results go to DATA/tiles/results.json and DATA/tiles/index.html. The status is 1 when a job
takes more than twice GDAL's time, or its tiles at the last zoom do not agree.

Usage: python tools/bench/tiles_bench.py [--runs N] [-k TEXT] [--gdal DIR] [--gtx PATH] [--data DIR]

Needs build/gtx, and GDAL 3.8 or later (for the PMTiles driver), with its Python bindings, as
conda-forge's gdal has them:

  micromamba create -p /tmp/gdal -c conda-forge gdal
  /tmp/gdal/bin/python3 tools/bench/tiles_bench.py --gdal /tmp/gdal/bin
"""

import argparse
import collections
import datetime
import html
import json
import pathlib
import platform
import shutil
import statistics
import struct
import subprocess
import sys

from osgeo import ogr

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "oracle"))
import bench  # noqa: E402
import tiles as oracle  # noqa: E402

ogr.UseExceptions()

ROOT = bench.ROOT

# The layers cut, as tools/bench/bench.py writes them, and the last zoom they are cut to.
LAYERS = ["countries", "states", "roads", "places", "points"]
MAX_ZOOM = 7

# The farthest latitude Web Mercator shows, north or south.
MAX_LAT = oracle.MAX_LAT

# A first run longer than this is the only one timed.
SLOW_S = 60.0


def gdal_command(ogr2ogr, src, dst):
    """ogr2ogr's command to cut layer SRC into archive DST as gtx cuts it, as the oracle has it."""
    return [ogr2ogr, "-f", "PMTiles", str(dst), str(src), "-dsco", "MINZOOM=0", "-dsco", f"MAXZOOM={MAX_ZOOM}",
            "-dsco", f"EXTENT={oracle.EXTENT}", "-dsco", f"BUFFER={oracle.MARGIN}",
            "-dsco", f"SIMPLIFICATION={oracle.TOLERANCE:g}", "-dsco", "SIMPLIFICATION_MAX_ZOOM=0"]


def described(layer):
    return bench.LAYERS[layer][1] if layer in bench.LAYERS else bench.MADE[layer]


def source_of(path):
    """What layer PATH is: whether its features are points, how many there are, and how many are
    within Web Mercator's latitudes."""
    ds = ogr.Open(str(path))
    layer = ds.GetLayer(0)
    kind = ogr.GT_Flatten(layer.GetGeomType())
    count = layer.GetFeatureCount()
    layer.SetSpatialFilterRect(-180, -MAX_LAT, 180, MAX_LAT)
    shown = layer.GetFeatureCount()
    return {"points": kind in (ogr.wkbPoint, ogr.wkbMultiPoint), "features": count, "in_range": shown}


def time_jobs(cmds, runs):
    """The median wall times of running each tool's command, and their peak memory: the tools run
    alternately, after a run of each that is not timed, unless it is slower than SLOW_S, and then
    it is the only one."""
    times = {k: [] for k in cmds}
    peaks = {k: 0 for k in cmds}
    done = set()
    for i in range(runs + 1):
        for k, (cmd, out) in cmds.items():
            if k in done:
                continue
            out.unlink(missing_ok=True)
            s, rss = bench.timed(cmd)
            peaks[k] = max(peaks[k], rss)
            if i > 0 or s > SLOW_S:
                times[k].append(s)
            if i == 0 and s > SLOW_S:
                done.add(k)
    return {k: statistics.median(v) for k, v in times.items()}, peaks


# --- Reading the archives ----------------------------------------------------------------------

def features_in(raw):
    """How many features tile RAW (unpacked) holds, in all its layers."""
    varint = oracle.varint
    n = 0
    at, end = 0, len(raw)
    while at < end:
        key, at = varint(raw, at)
        if key & 7 != 2:
            raise oracle.Broken(f"a tile has a field of wire type {key & 7}")
        length, at = varint(raw, at)
        stop = at + length
        if key >> 3 == 3:
            # A layer: its features are its fields 2.
            a = at
            while a < stop:
                k, a = varint(raw, a)
                wire = k & 7
                if wire == 0:
                    _, a = varint(raw, a)
                elif wire == 2:
                    m, a = varint(raw, a)
                    n += k >> 3 == 2
                    a += m
                elif wire == 1:
                    a += 8
                elif wire == 5:
                    a += 4
                else:
                    raise oracle.Broken(f"a layer has a field of wire type {wire}")
        at = stop
    return n


def zooms_of(path):
    """Each zoom of archive PATH, and how many tiles it has there, and features in them."""
    b = path.read_bytes()
    if len(b) < 127 or b[:7] != b"PMTiles" or b[7] != 3:
        raise oracle.Broken(f"{path.name} is not a PMTiles 3 archive")
    h = dict(zip(oracle.HEADER, struct.unpack_from("<11Q", b, 8)))
    internal, packing = b[97], b[98]
    found = oracle.Findings()
    entries = []

    def walk(es):
        for tid, run, off, n in es:
            if run > 0:
                entries.append((tid, run, off, n))
            else:
                at = h["leaves_offset"] + off
                walk(oracle.read_directory(oracle.unpack(b[at:at + n], internal), found, "a leaf directory"))

    root = b[h["root_offset"]:h["root_offset"] + h["root_length"]]
    walk(oracle.read_directory(oracle.unpack(root, internal), found, "the root directory"))
    data = h["data_offset"]
    per = collections.defaultdict(lambda: [0, 0])
    counted = {}
    for tid, run, off, n in entries:
        if (off, n) not in counted:
            counted[(off, n)] = features_in(oracle.unpack(b[data + off:data + off + n], packing))
        for k in range(run):
            z = oracle.tile_zxy(tid + k)[0]
            per[z][0] += 1
            per[z][1] += counted[(off, n)]
    return {z: {"tiles": t, "features": f} for z, (t, f) in sorted(per.items())}


def compare(g, w, source):
    """How gtx's archive G differs from GDAL's W at the last zoom, in words, or None; a note on how
    they agree; and each's tiles and features at each zoom."""
    a, b = zooms_of(g), zooms_of(w)
    zooms = {"gtx": a, "gdal": b}
    if list(a) != list(b):
        return f"gtx's archive has zooms {min(a)}–{max(a)}, and GDAL's {min(b)}–{max(b)}", None, zooms
    z = max(a)
    x, y = a[z], b[z]
    if source["points"]:
        want = source["in_range"]
        out = source["features"] - want
        within = f" within Web Mercator's latitudes ({out:,} of the layer's {source['features']:,} {'is' if out == 1 else 'are'} beyond them)" if out else ""
        if x["features"] != want:
            return f"at zoom {z} gtx has {x['features']:,} points, not the {want:,}{within}", None, zooms
        if y["features"] < x["features"]:
            return f"at zoom {z} GDAL has {y['features']:,} points, fewer than the {want:,}{within}", None, zooms
        return None, (f"at zoom {z}, gtx has each of the {want:,} points{within} once, in {x['tiles']:,} tiles; "
                      f"GDAL has {y['features']:,} in {y['tiles']:,}, with those in a tile's margin again"), zooms
    if x != y:
        return (f"at zoom {z} gtx has {x['tiles']:,} tiles and {x['features']:,} features, "
                f"and GDAL {y['tiles']:,} and {y['features']:,}"), None, zooms
    return None, f"at zoom {z}, the same {x['tiles']:,} tiles and {x['features']:,} features", zooms


# --- The report --------------------------------------------------------------------------------

def seconds(s):
    return f"{s * 1000:.0f} ms" if s < 10 else f"{s:.1f} s"


def zoom_table(zooms):
    rows = "".join(
        f"<tr><td class='n'>{z}</td><td class='n'>{zooms['gtx'][z]['tiles']:,}</td><td class='n'>{zooms['gtx'][z]['features']:,}</td>"
        f"<td class='n'>{zooms['gdal'].get(z, {}).get('tiles', 0):,}</td><td class='n'>{zooms['gdal'].get(z, {}).get('features', 0):,}</td></tr>"
        for z in zooms["gtx"])
    return (f"<details><summary>Each zoom</summary><table class='z'><thead><tr><th>Zoom</th><th>gtx tiles</th><th>features</th>"
            f"<th>GDAL tiles</th><th>features</th></tr></thead><tbody>{rows}</tbody></table></details>")


def report(dest, meta, results):
    rows = []
    worst = max((r["ratio"] for r in results), default=1)
    scale = max(2.0, worst)
    for r in results:
        ok = r["ratio"] <= 2 and not r["differs"]
        lean = r["memory_ratio"] <= 2
        bar = min(100, 100 * r["ratio"] / scale)
        line = 100 * 1 / scale
        limit = 100 * 2 / scale
        out = html.escape(r["differs"] or r["note"] or "")
        out += f"<div class='note'>{bench.megabytes(r['gtx_bytes'])} and {bench.megabytes(r['gdal_bytes'])}</div>"
        if r.get("zooms"):
            out += zoom_table(r["zooms"])
        rows.append(
            f"<tr class='{'ok' if ok else 'bad'}'><td>{html.escape(r['job'])}<div class='note'>{html.escape(r['reads'])}</div></td>"
            f"<td class='n'>{seconds(r['gtx_s'])}</td><td class='n'>{seconds(r['gdal_s'])}</td>"
            f"<td class='n'><b>{r['ratio']:.2f}×</b></td>"
            f"<td class='bar'><div class='b' style='width:{bar:.1f}%'></div>"
            f"<div class='one' style='left:{line:.1f}%'></div><div class='two' style='left:{limit:.1f}%'></div></td>"
            f"<td class='n'>{bench.megabytes(r['gtx_rss'])}</td><td class='n'>{bench.megabytes(r['gdal_rss'])}</td>"
            f"<td class='n{'' if lean else ' heavy'}'>{r['memory_ratio']:.2f}×</td>"
            f"<td>{out}</td></tr>"
        )
    passed = sum(1 for r in results if r["ratio"] <= 2 and not r["differs"])
    faster = sum(1 for r in results if r["ratio"] <= 1)
    lean = sum(1 for r in results if r["memory_ratio"] <= 2)
    geo = statistics.geometric_mean([r["ratio"] for r in results]) if results else 0
    geo_m = statistics.geometric_mean([r["memory_ratio"] for r in results]) if results else 0
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>gtx's vector tiles against GDAL</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 84rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
p.meta {{ color: #59636e; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; vertical-align: top; }}
th {{ font-weight: 600; background: #f6f8fa; position: sticky; top: 0; white-space: nowrap; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
td.heavy {{ color: #9a6700; font-weight: 600; }}
td.bar {{ width: 16%; position: relative; }}
.b {{ height: .8rem; background: #2f81f7; border-radius: 2px; margin-top: .25rem; }}
tr.bad .b {{ background: #cf222e; }}
.one, .two {{ position: absolute; top: 0; bottom: 0; border-left: 1px dashed #8c959f; }}
.two {{ border-left: 2px solid #cf222e; }}
tr.bad td:first-child {{ color: #cf222e; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
.note {{ color: #59636e; font-size: 12px; }}
details {{ font-size: 12px; margin-top: .3rem; }}
summary {{ color: #59636e; cursor: pointer; }}
table.z {{ width: auto; margin-top: .2rem; }}
table.z th, table.z td {{ padding: .1rem .5rem; position: static; }}
</style></head><body>
<h1>gtx's vector tiles against GDAL</h1>
<p class="meta">{html.escape(meta['gtx'])} · {html.escape(meta['gdal'])} · {html.escape(meta['machine'])} ·
median of {meta['runs']} runs · {html.escape(meta['at'])}</p>
<p class="verdict"><b>{passed} of {len(results)}</b> jobs take no more than twice GDAL's time, and agree with its tiles at the last zoom;
<b>{faster}</b> take no more than its time, and <b>{lean}</b> no more than twice its memory.
The geometric mean of gtx's time over GDAL's is <b>{geo:.2f}×</b>, and of its peak memory over GDAL's <b>{geo_m:.2f}×</b>.
The dashed line is GDAL's time, and the red one twice it.</p>
<table><thead><tr><th>Job</th><th>gtx</th><th>GDAL</th><th>Ratio</th><th></th>
<th>gtx memory</th><th>GDAL memory</th><th>Ratio</th><th>Tiles, and the archive's size from each</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p class="meta">Each job cuts a layer, as FlatGeobuf, into a PMTiles archive at zooms 0 to {MAX_ZOOM}: <code>gtx publish</code>, and ogr2ogr's PMTiles driver
with a grid of {oracle.EXTENT:,}, a margin of {oracle.MARGIN} and simplification of {oracle.TOLERANCE:g} units before the last zoom, as gtx cuts.
At the last zoom neither simplifies; GDAL writes a point in the margin of the tiles beside its own as well, where gtx writes it once.
Before it, gtx keeps one point to a cell of 16 units, and GDAL at most 200,000 features and 500,000 bytes to a tile, leaving out the rest.
GDAL writes each feature's pieces into a temporary SQLite database, and reads them back a tile at a time; gtx holds the layer and its tiles
in memory until it writes the archive. Each tool is timed as a process, with one thread; a tool whose first run takes more than a minute is
timed by that run alone. Memory is the process's peak resident size. tools/oracle/tiles.py checks every tile to the specifications.</p>
</body></html>
"""
    (dest / "index.html").write_text(page)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", type=int, default=3, help="timed runs of each tool for each job")
    ap.add_argument("-k", dest="only", default="", help="run only the jobs whose names hold TEXT")
    ap.add_argument("--gdal", default="", help="the directory GDAL's programs are in")
    ap.add_argument("--gtx", default=str(ROOT / "build" / "gtx"), help="the gtx to time")
    ap.add_argument("--data", default=str(ROOT / "build" / "bench"), help="where the inputs are, and the results go")
    args = ap.parse_args()

    data = pathlib.Path(args.data)
    ogr2ogr = bench.tool(args.gdal, "ogr2ogr")
    if not pathlib.Path(args.gtx).exists():
        sys.exit(f"bench: there is no {args.gtx}; build it with `blood build gtx.main -o build/gtx`")
    inp = bench.prepare(data, bench.fetch(data), ogr2ogr)
    dest = data / "tiles"
    work = dest / "out"
    work.mkdir(parents=True, exist_ok=True)

    meta = {
        "gtx": bench.version([args.gtx, "--version"]),
        "gdal": bench.version([ogr2ogr, "--version"]).split(",")[0],
        "machine": f"{platform.machine()} {platform.system()} {platform.release()}",
        "runs": args.runs,
        "max_zoom": MAX_ZOOM,
        "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    try:
        meta["machine"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() or meta["machine"]
    except OSError:
        pass

    results = []
    failed = False
    for layer in LAYERS:
        name = f"publish: {layer}, zooms 0–{MAX_ZOOM}"
        if args.only not in name:
            continue
        src = inp / f"{layer}.fgb"
        outs = {t: work / f"{layer}.{t}.pmtiles" for t in ["gtx", "gdal"]}
        gtx_cmd = [args.gtx, "publish", str(src), "-o", str(outs["gtx"]), "--max-zoom", str(MAX_ZOOM), "--quiet"]
        gdal_cmd = gdal_command(ogr2ogr, src, outs["gdal"])
        r = {"job": name, "reads": described(layer)}
        try:
            t, m = time_jobs({"gtx": (gtx_cmd, outs["gtx"]), "gdal": (gdal_cmd, outs["gdal"])}, args.runs)
            source = source_of(src)
            r["differs"], r["note"], r["zooms"] = compare(outs["gtx"], outs["gdal"], source)
        except (RuntimeError, subprocess.CalledProcessError, oracle.Broken) as e:
            print(f"bench: {name}: {e}", file=sys.stderr)
            failed = True
            continue
        r |= {"gtx_s": t["gtx"], "gdal_s": t["gdal"], "gtx_rss": m["gtx"], "gdal_rss": m["gdal"],
              "gtx_bytes": outs["gtx"].stat().st_size, "gdal_bytes": outs["gdal"].stat().st_size, "source": source}
        r["ratio"] = r["gtx_s"] / r["gdal_s"]
        r["memory_ratio"] = r["gtx_rss"] / r["gdal_rss"]
        for o in outs.values():
            o.unlink(missing_ok=True)
        results.append(r)
        mark = "  " if r["ratio"] <= 2 and not r["differs"] else "!!"
        print(f"{mark} {name:<34} gtx {seconds(r['gtx_s']):>8}   GDAL {seconds(r['gdal_s']):>8}   {r['ratio']:5.2f}x"
              f"   memory {bench.megabytes(r['gtx_rss']):>9} {bench.megabytes(r['gdal_rss']):>9} {r['memory_ratio']:5.2f}x   {r['differs'] or r['note']}", flush=True)

    shutil.rmtree(work, ignore_errors=True)
    inputs = {layer: described(layer) for layer in LAYERS}
    (dest / "results.json").write_text(json.dumps({"meta": meta, "inputs": inputs, "results": results}, indent=2) + "\n")
    report(dest, meta, results)
    print(f"bench: wrote {dest / 'index.html'}", file=sys.stderr)
    bad = [r for r in results if r["ratio"] > 2 or r["differs"]]
    sys.exit(1 if bad or failed else 0)


if __name__ == "__main__":
    main()
