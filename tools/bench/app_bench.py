"""Measure GroundTruth's desktop app against the go/no-go thresholds of spike S1 (ADR 0001).

Each case runs `GroundTruth --bench` on some of Natural Earth's 1:10m layers, or on points the
app makes from a seed, and keeps the JSON it writes: how long reading, opening, redrawing at
1440p (in one piece and in strips at once), identifying, hovering, uploading and moving the
picture took, and the frames of View.tris for comparison. The Earth the app opens onto is
measured too: how long it takes to read, to turn the globe and draw it roughly as a drag does,
and to turn and draw it in full as the drag settles.
The streets are measured too, in downtown Toronto: the map over the Earth at zoom 15, given
OpenFreeMap's tiles there as the app reads those it keeps, each read and decoded, and drawn and
moved as the files are.
Start-up is timed against gtx's, and, with --live, the app is measured in a window on the
screen, and left idle to see what it costs.

The thresholds (PROJECT_PLAN.md §7.4, §7.6 and §22) are: frames while panning and zooming
within 16.7 ms (60 fps); a step of a drag turning the globe within 11 ms, a margin within the
frame for the scene to be stepped and shown; the map of states, 1.3 million vertices, drawn
again at 1440p within 250 ms; hovering within 16 ms; next to no CPU while idle; the app up within 1 s; and the app
within 80 MB on disk, and gtx within 40 MB. Memory has no threshold; it is measured.

The layers are those tools/bench/bench.py downloads and writes into DATA/in/; Toronto's tiles are
fetched from OpenFreeMap the first time, into DATA/in/toronto/, as the app keeps them, and given
to the app in a home of its own. The results go to
DATA/app/results.json and DATA/app/index.html (DATA/app-live/ with --live), with a picture of
each case mid-gesture. The status is 1 when a threshold measured is missed. The machine's load
is recorded, since a busy machine makes the times longer.

Usage: python tools/bench/app_bench.py [-k TEXT] [--live] [--app PATH] [--gtx PATH] [--data DIR]

Needs build/GroundTruth (`blood build gtx.app.main -o build/GroundTruth`) and build/gtx.
"""

import argparse
import datetime
import html
import json
import os
import pathlib
import platform
import math
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]

# Each case: its name, what it is, the files it opens from DATA/in/, the points the app makes,
# and the place and zoom whose streets it shows instead.
CASES = [
    ("states", "4,596 states and provinces: 1.3 million vertices of polygons", ["states.fgb"], 0, ""),
    ("points", "5,000,000 points, made from a seed by the app", [], 5_000_000, ""),
    ("points-file", "1,000,000 points, read from FlatGeobuf", ["points.fgb"], 0, ""),
    ("roads", "56,600 roads: lines", ["roads.fgb"], 0, ""),
    ("together", "countries, states, roads and places, at once", ["countries.fgb", "states.fgb", "roads.fgb", "places.fgb"], 0, ""),
    ("toronto", "downtown Toronto at zoom 15 over the Earth, with OpenFreeMap's streets", [], 0, "-79.383,43.648,15"),
]

# Toronto's streets: OpenFreeMap's TileJSON, and the box whose 16 tiles at zoom 14 are fetched,
# which holds the view at 1440p, and larger. Each request says what made it.
OPENFREEMAP = "https://tiles.openfreemap.org/planet"
TORONTO_BOX = (-79.42, 43.625, -79.345, 43.67)
TILE_ZOOM = 14
USER_AGENT = "GroundTruth-app-bench/0.1 (+https://github.com/rich-iannone/groundtruth)"

# The files the app is left idle with, with --live, as well as with none.
IDLE_FILES = ["countries.fgb", "states.fgb", "places.fgb"]
IDLE_SECONDS = 10

FRAME_MS = 1000 / 60
DRAG_MS = 11
REDRAW_MS = 250
HOVER_MS = 16
IDLE_CPU = 1.0
START_S = 1.0
# The most each executable may be on disk (PROJECT_PLAN §22). The plan sets no limit on memory:
# the spike measures it.
APP_MB = 80
GTX_MB = 40


def fetched(url, packed=False):
    """The body of URL; if PACKED, as it was served, packed if it was, as the app keeps a tile."""
    headers = {"User-Agent": USER_AGENT}
    if packed:
        headers["Accept-Encoding"] = "gzip"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def tiles_over(box, z):
    """The web map's tiles at zoom Z over BOX, west, south, east and north in degrees."""
    n = 2**z

    def ty(lat):
        r = math.radians(lat)
        return int((1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * n)

    x0, x1 = int((box[0] + 180) / 360 * n), int((box[2] + 180) / 360 * n)
    return [(x, y) for x in range(x0, x1 + 1) for y in range(ty(box[3]), ty(box[1]) + 1)]


def toronto_tiles(inp):
    """OpenFreeMap's tiles over TORONTO_BOX, kept as the app keeps those it fetches: its TileJSON
    in planet.json, and each tile, packed, in VERSION/Z/X/Y.pbf. Fetched the first time, and again
    once OpenFreeMap's version has moved on and any is missing. The directory."""
    d = inp / "toronto"
    d.mkdir(parents=True, exist_ok=True)
    tj = d / "planet.json"

    def template():
        t = json.loads(tj.read_text())["tiles"][0]
        return t, t.split("/planet/", 1)[1].split("/", 1)[0]

    want = tiles_over(TORONTO_BOX, TILE_ZOOM)
    try:
        t, version = template()
    except (OSError, ValueError, KeyError, IndexError):
        version = None
    if version:
        if all((d / version / str(TILE_ZOOM) / str(x) / f"{y}.pbf").exists() for x, y in want):
            return d
    print(f"app_bench: fetching {len(want)} of OpenFreeMap's tiles of Toronto into {d}", file=sys.stderr, flush=True)
    tj.write_bytes(fetched(OPENFREEMAP))
    t, version = template()
    for old in d.iterdir():
        if old.is_dir() and old.name != version:
            shutil.rmtree(old)
    for x, y in want:
        p = d / version / str(TILE_ZOOM) / str(x) / f"{y}.pbf"
        if p.exists():
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_suffix(".part")
        part.write_bytes(fetched(t.replace("{z}", str(TILE_ZOOM)).replace("{x}", str(x)).replace("{y}", str(y)), True))
        part.replace(p)
    return d


def home_with_tiles(home, tiles):
    """A home for the app with TILES kept where it keeps those it fetches, and the environment
    to give it."""
    home = pathlib.Path(home)
    cache = home / "Library" / "Caches" / "GroundTruth" / "tiles" if sys.platform == "darwin" else home / "cache" / "groundtruth" / "tiles"
    shutil.copytree(tiles, cache)
    return {"HOME": str(home), "XDG_CACHE_HOME": str(home / "cache"), "XDG_DATA_HOME": str(home / "data")}


def run(cmd, out=None, env=None):
    """Runs CMD, its output to the file OUT, with ENV added to its environment, and gives its
    wall time in seconds and its peak memory in bytes."""
    start = time.perf_counter()
    with open(out or os.devnull, "wb") as f:
        p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.PIPE, cwd=ROOT, env={**os.environ, **(env or {})})
        err = p.stderr.read().decode(errors="replace")
        _, status, usage = os.wait4(p.pid, 0)
    seconds = time.perf_counter() - start
    p.stderr.close()
    code = os.waitstatus_to_exitcode(status)
    if code != 0:
        raise RuntimeError(f"{' '.join(map(str, cmd))} failed with status {code}:\n{err}")
    # ru_maxrss is in bytes on macOS, and in kilobytes on Linux.
    rss = usage.ru_maxrss if sys.platform == "darwin" else usage.ru_maxrss * 1024
    return seconds, rss


def timed_runs(cmd, n, env=None):
    """The median wall time and the largest peak memory of N runs of CMD, after one not timed."""
    run(cmd, env=env)
    times, peaks = [], []
    for _ in range(n):
        s, rss = run(cmd, env=env)
        times.append(s)
        peaks.append(rss)
    return {"median_s": statistics.median(times), "min_s": min(times), "peak_rss": max(peaks), "runs": n}


def cpu_seconds(pid):
    """The CPU time process PID has used, in seconds, and its resident memory in bytes, by ps."""
    p = subprocess.run(["ps", "-o", "time=,rss=", "-p", str(pid)], capture_output=True, text=True)
    t, rss = p.stdout.split()
    secs = 0.0
    for part in t.replace("-", ":").split(":"):
        secs = secs * 60 + float(part)
    return secs, int(rss) * 1024


def footprint(pid):
    """The memory process PID has to itself, and the most it has had, in bytes, by vmmap: on
    macOS, unlike its resident size, this leaves out the system's libraries, which it shares."""
    if sys.platform != "darwin":
        return None, None
    p = subprocess.run(["vmmap", "--summary", str(pid)], capture_output=True, text=True)
    now = peak = None
    for line in p.stdout.splitlines():
        if line.startswith("Physical footprint"):
            size = line.split(":", 1)[1].strip()
            n = float(size[:-1]) * {"K": 1e3, "M": 1e6, "G": 1e9}.get(size[-1], 1)
            if "(peak)" in line:
                peak = n
            else:
                now = n
    return now, peak


def idle(app, files):
    """What the app costs left alone in a window on the screen with FILES, once it has drawn
    them."""
    p = subprocess.Popen([app] + [str(f) for f in files], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(4)
        c0, _ = cpu_seconds(p.pid)
        t0 = time.perf_counter()
        time.sleep(IDLE_SECONDS)
        c1, rss = cpu_seconds(p.pid)
        wall = time.perf_counter() - t0
        own, peak = footprint(p.pid)
    finally:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
    return {"files": [pathlib.Path(f).name for f in files], "seconds": wall, "cpu_s": c1 - c0, "cpu_percent": 100 * (c1 - c0) / wall, "rss": rss, "footprint": own, "peak_footprint": peak}


def megabytes(n):
    return f"{n / 1e6:.0f} MB" if n is not None else "–"


def ms(x):
    return f"{x:.1f} ms" if x >= 1 else f"{x:.2f} ms"


def load():
    try:
        return list(os.getloadavg())
    except OSError:
        return None


def checks(results, start, idle_r, live, earth=None):
    """Each threshold: what it is, what was measured, and whether that is within it. Offscreen,
    a frame's own time is measured; in a window, each frame waits for the display, so what is
    measured is how many miss it: the 95th percentile of the time from one frame to the next
    within one and a half frames means fewer than one in twenty are late."""
    out = []
    late = 1.5 * FRAME_MS
    for name, r in results.items():
        if "error" in r:
            continue
        b = r["bench"]
        frames = b["frames"]
        if live:
            worst = max(frames["pan"]["interval"]["p95_ms"], frames["zoom"]["interval"]["p95_ms"])
            out.append({"check": f"{name}: pan and zoom, frame to frame in a window, 95th percentile", "limit": f"{late:.1f} ms", "value": ms(worst), "ok": worst <= late})
        else:
            worst = max(frames["pan"]["frame"]["p95_ms"], frames["zoom"]["frame"]["p95_ms"])
            out.append({"check": f"{name}: pan and zoom frames, 95th percentile", "limit": f"{FRAME_MS:.1f} ms", "value": ms(worst), "ok": worst <= FRAME_MS})
        if name == "states":
            fit = b["redraws"][0]
            out.append({"check": "states: the framed map drawn again at 1440p, in strips at once (median)", "limit": f"{REDRAW_MS} ms", "value": ms(fit["strips"]["median_ms"]), "ok": fit["strips"]["median_ms"] <= REDRAW_MS})
        hover = b["hover"]["time"]["p95_ms"]
        if live:
            out.append({"check": f"{name}: hover shown in the next frame, 95th percentile", "limit": f"{late:.1f} ms", "value": ms(hover), "ok": hover <= late})
        else:
            out.append({"check": f"{name}: hover found, marked and shown, 95th percentile", "limit": f"{HOVER_MS} ms", "value": ms(hover), "ok": hover <= HOVER_MS})
    if earth and "error" not in earth:
        step = earth["bench"]["drag_step"]["p95_ms"]
        out.append({"check": "the Earth: a step of a drag, the globe turned and drawn roughly, 95th percentile", "limit": f"{DRAG_MS} ms", "value": ms(step), "ok": step <= DRAG_MS})
    if start:
        s = start["empty_window"]
        out.append({"check": "start-up: the window, with no files, drawn offscreen: the Earth", "limit": f"{START_S:.0f} s", "value": ms(s["median_s"] * 1000), "ok": s["median_s"] <= START_S})
        out.append({"check": "size: GroundTruth on disk", "limit": f"{APP_MB} MB", "value": megabytes(start["size_app"]), "ok": start["size_app"] <= APP_MB * 1e6})
        out.append({"check": "size: gtx on disk", "limit": f"{GTX_MB} MB", "value": megabytes(start["size_gtx"]), "ok": start["size_gtx"] <= GTX_MB * 1e6})
    if idle_r:
        for k, v in idle_r.items():
            what = ", ".join(v["files"]) + " shown" if v["files"] else "no files"
            out.append({"check": f"idle in a window: CPU over {IDLE_SECONDS} s, {what}", "limit": f"{IDLE_CPU:.0f} %", "value": f"{v['cpu_percent']:.2f} %", "ok": v["cpu_percent"] <= IDLE_CPU})
    return out


def spread_cells(s):
    return f"<td class='n'>{ms(s['median_ms'])}</td><td class='n'>{ms(s['p95_ms'])}</td><td class='n'>{ms(s['max_ms'])}</td>"


def case_html(name, about, r):
    if "error" in r:
        return f"<h2>{html.escape(name)}</h2><p>{html.escape(about)}</p><pre class='bad'>{html.escape(r['error'])}</pre>"
    b = r["bench"]
    files = ", ".join(f"{html.escape(pathlib.Path(f['path']).name)} ({f['features']:,} features, {f['coords']:,} vertices, read in {ms(f['read_ms'])})" for f in b["files"])
    redraws = "".join(
        f"<tr><td>×{d['zoom_factor']:.0f}{'' if d['with_labels'] else ', no labels'}</td><td class='n'>{d['zoom']:.2f}</td>"
        f"<td class='n'>{d['features_drawn']:,}</td><td class='n'>{d['labels_placed']:,}</td>"
        f"<td class='n'>{ms(d['whole']['median_ms'])}</td><td class='n'><b>{ms(d['strips']['median_ms'])}</b></td></tr>"
        for d in b["redraws"]
    )
    strips = " · ".join(f"{s['strips']}: {s['time']['median_ms']:.0f}" for s in b["by_strips"])
    fr = b["frames"]
    frames = "".join(
        f"<tr><td>{k}</td>{spread_cells(fr[k]['frame'])}{spread_cells(fr[k]['interval'])}</tr>" for k in ["still", "pan", "zoom"]
    )
    tris = "".join(
        f"<tr><td class='n'>{t['triangles']:,}</td><td class='n'>{t['vertices']:,}</td>{spread_cells(t['frame'])}</tr>" for t in b["tris"]
    )
    st = b.get("streets")
    streets = ""
    if st:
        streets = (
            f"<p class='meta'>The streets: {st['kept']} of the {st['wanted']} tiles at zoom {st['zoom']} the view shows were kept "
            f"({megabytes(st['bytes'])} packed, version {html.escape(st['version'])}), each read and decoded in {ms(st['read']['median_ms'])} "
            f"(95th percentile {ms(st['read']['p95_ms'])}); the map was given them all in {ms(b['open_ms'])}.</p>"
        )
    shot = pathlib.Path(b["screenshot"]).name if b["screenshot"] else ""
    pics = ""
    if shot:
        pics = f"<div class='shots'><figure><img src='{html.escape(shot)}' alt=''><figcaption>Mid zoom: the picture drawn, scaled</figcaption></figure>"
        tri = shot.replace(".png", "-tris.png")
        if (r["dir"] / tri).exists():
            pics += f"<figure><img src='{html.escape(tri)}' alt=''><figcaption>333,334 triangles by View.tris</figcaption></figure>"
        pics += "</div>"
    pane = b["pane_redraw"]
    return f"""<h2>{html.escape(name)}</h2>
<p>{html.escape(about)}: {files}. Opened as a map in {ms(b['open_ms'])}; the process took {r['wall_s']:.1f} s and {megabytes(r['peak_rss'])} at its peak
(resident when read {megabytes(b['rss_read'])}, opened as a map {megabytes(b.get('rss_open'))}, after the redraws {megabytes(b.get('rss_drawn'))},
shown in the window {megabytes(b['rss_shown'])}, after View.tris {megabytes(b['rss_tris'])}). Load average when it ran: {', '.join(f'{x:.1f}' for x in r['load'] or [])}.</p>
{streets}
{pics}
<div class="grid"><div>
<h3>Drawn again at {html.escape(b['redraw_size'])}</h3>
<table><thead><tr><th>View</th><th>Zoom</th><th>Features</th><th>Labels</th><th>In one piece</th><th>In {b['strips']} strips</th></tr></thead><tbody>{redraws}</tbody></table>
<p class="meta">The framed view by strips, median ms: {strips}.</p>
<h3>Pointer</h3>
<table><thead><tr><th></th><th>Median</th><th>95th</th><th>Most</th></tr></thead><tbody>
<tr><td>identify ({b['identify']['hits']} of {b['identify']['places']} places hit)</td>{spread_cells(b['identify']['time'])}</tr>
<tr><td>highlight</td>{spread_cells(b['highlight'])}</tr>
<tr><td>hover, frame to frame ({b['hover']['hits']} of {b['hover']['places']} hit)</td>{spread_cells(b['hover']['time'])}</tr>
<tr><td>upload of the pane's picture</td>{spread_cells(b['upload'])}</tr>
</tbody></table>
<p class="meta">In the window, {html.escape(b['pane'])}: drawn again in {ms(pane['draw_ms'])}, and shown {ms(pane['frame_ms'])} after it was asked for.</p>
</div><div>
<h3>Frames, {html.escape(b['mode'])}</h3>
<table><thead><tr><th></th><th colspan="3">Frame</th><th colspan="3">From one to the next</th></tr>
<tr><th></th><th>Median</th><th>95th</th><th>Most</th><th>Median</th><th>95th</th><th>Most</th></tr></thead><tbody>{frames}</tbody></table>
<h3>View.tris, moved each frame</h3>
<table><thead><tr><th>Triangles</th><th>Vertices</th><th>Median</th><th>95th</th><th>Most</th></tr></thead><tbody>{tris}</tbody></table>
</div></div>"""


def earth_html(r):
    """What the Earth cost: reading it, opening the map onto it, and turning and drawing the globe."""
    if "error" in r:
        return f"<h2>The Earth</h2><pre class='bad'>{html.escape(r['error'])}</pre>"
    b = r["bench"]
    layers = ", ".join(f"{html.escape(l['name'])} ({l['features']:,})" for l in b["layers"])
    rows = "".join(
        f"<tr><td>{html.escape(what)}</td>{spread_cells(b[k])}</tr>"
        for k, what in [
            ("turn", "the globe turned roughly, as a drag does: the layers shown without labels projected again, a pixel apart, by all the workers"),
            ("rough", f"drawn roughly, at {b['rough_size']}, without labels"),
            ("drag_step", "a step of a drag: turned and drawn roughly"),
            ("full", f"drawn in full, at {b['redraw_size']}"),
            ("settle", "as a drag settles: every layer turned again, and drawn in full"),
            ("flat", f"drawn flat, framed, at {b['redraw_size']}"),
        ]
    )
    return f"""<h2>The Earth</h2>
<p>Natural Earth's layers, {b['features']:,} features and {b['coords']:,} vertices: {layers}; with {b['places']:,} places to go to by name,
and the relief. Read in {ms(b['load_ms'])}, the map opened onto them as the globe in {ms(b['open_ms'])}, and made flat in {ms(b['flat_open_ms'])}.
The globe is drawn with {b['features_drawn']:,} features and {b['labels_placed']:,} labels. Resident when read {megabytes(b['rss_read'])},
after turning {megabytes(b['rss_globe'])}; {megabytes(r['peak_rss'])} at its peak. Load average when it ran: {', '.join(f'{x:.1f}' for x in r['load'] or [])}.</p>
<table><thead><tr><th></th><th>Median</th><th>95th</th><th>Most</th></tr></thead><tbody>{rows}</tbody></table>
<p class="meta">A drag across the globe, a step at a time, {b['turn']['n']} steps; every eighth settles, and is turned and drawn in full.
The frame a step is shown in also takes the time to step the scene and present it, as for panning.</p>"""


def report(out, meta, results, start, idle_r, verdict, earth=None):
    rows = "".join(
        f"<tr class='{'ok' if c['ok'] else 'bad'}'><td>{html.escape(c['check'])}</td><td class='n'>{html.escape(c['limit'])}</td><td class='n'><b>{html.escape(c['value'])}</b></td><td>{'within' if c['ok'] else 'missed'}</td></tr>"
        for c in verdict
    )
    passed = sum(1 for c in verdict if c["ok"])
    begin = ""
    if start:
        a, g = start["version_app"], start["version_gtx"]
        e, f, bare = start["empty_window"], start["window_with_file"], start["bare_window"]
        begin = f"""<h2>Start-up and size</h2>
<table><thead><tr><th></th><th>Median</th><th>Peak memory</th></tr></thead><tbody>
<tr><td>GroundTruth --version</td><td class='n'>{ms(a['median_s'] * 1000)}</td><td class='n'>{megabytes(a['peak_rss'])}</td></tr>
<tr><td>gtx --version</td><td class='n'>{ms(g['median_s'] * 1000)}</td><td class='n'>{megabytes(g['peak_rss'])}</td></tr>
<tr><td>GroundTruth --screenshot, no files: the Earth, as the globe, drawn offscreen</td><td class='n'>{ms(e['median_s'] * 1000)}</td><td class='n'>{megabytes(e['peak_rss'])}</td></tr>
<tr><td>GroundTruth --screenshot, no files and no Earth (GROUNDTRUTH_EARTH=none)</td><td class='n'>{ms(bare['median_s'] * 1000)}</td><td class='n'>{megabytes(bare['peak_rss'])}</td></tr>
<tr><td>GroundTruth --screenshot countries.fgb, over the Earth</td><td class='n'>{ms(f['median_s'] * 1000)}</td><td class='n'>{megabytes(f['peak_rss'])}</td></tr>
</tbody></table>
<p class="meta">GroundTruth is {megabytes(start['size_app'])} on disk ({start['size_app']:,} bytes), and gtx {megabytes(start['size_gtx'])} ({start['size_gtx']:,} bytes).</p>"""
    if idle_r:
        rows_idle = "".join(
            f"<tr><td>{html.escape(', '.join(v['files']) or 'no files')}</td><td class='n'>{v['cpu_s']:.3f} s</td><td class='n'>{v['cpu_percent']:.2f} %</td>"
            f"<td class='n'>{megabytes(v['rss'])}</td><td class='n'>{megabytes(v['footprint'])}</td><td class='n'>{megabytes(v['peak_footprint'])}</td></tr>"
            for v in idle_r.values()
        )
        begin += f"""<h2>Idle in a window</h2>
<table><thead><tr><th>Shown</th><th>CPU in {IDLE_SECONDS} s</th><th></th><th>Resident</th><th>Its own</th><th>Its own at most</th></tr></thead><tbody>{rows_idle}</tbody></table>
<p class="meta">Its own memory is macOS's physical footprint, by vmmap: what the process has to itself, leaving out the system's
libraries it shares, which its resident size counts.</p>"""
    cases = "".join(case_html(name, about, results[name]) for name, about, _, _, _ in CASES if name in results)
    if earth:
        cases += earth_html(earth)
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>GroundTruth, spike S1</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 80rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
h2 {{ font-size: 1.2rem; margin-top: 2.2rem; border-bottom: 1px solid #d1d9e0; padding-bottom: .2rem; }}
h3 {{ font-size: 1rem; margin: 1rem 0 .3rem; }}
p.meta {{ color: #59636e; margin-top: .3rem; }}
table {{ border-collapse: collapse; }}
th, td {{ padding: .25rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; white-space: nowrap; }}
th {{ font-weight: 600; background: #f6f8fa; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
tr.bad td {{ color: #cf222e; }}
tr.ok td:last-child {{ color: #1a7f37; }}
pre.bad {{ color: #cf222e; white-space: pre-wrap; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
.grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; }}
.shots {{ display: flex; gap: 1rem; }}
.shots figure {{ margin: 0; flex: 1; }}
.shots img {{ width: 100%; border: 1px solid #d1d9e0; }}
figcaption {{ color: #59636e; font-size: 12px; }}
</style></head><body>
<h1>GroundTruth's desktop app, spike S1</h1>
<p class="meta">GroundTruth {html.escape(meta['app'])} · {html.escape(meta['machine'])}, {meta['cpus']} cores · {html.escape(meta['mode'])} ·
load average {', '.join(f'{x:.1f}' for x in meta['load_before'] or [])} before, {', '.join(f'{x:.1f}' for x in meta['load_after'] or [])} after · {html.escape(meta['at'])}</p>
<p class="verdict"><b>{passed} of {len(verdict)}</b> thresholds measured are met.</p>
<table><thead><tr><th>Threshold</th><th>Limit</th><th>Measured</th><th></th></tr></thead><tbody>{rows}</tbody></table>
<p class="meta">Each redraw is the median of 5; each gesture is 120 frames. Offscreen, a frame is the time to step the scene and
present it, waiting for the GPU, with no display to wait for. In a window (--live) each frame waits for the display, so a frame takes
the display's time, and what is checked is how many are late: the 95th percentile from one frame to the next within one and a half
frames means fewer than one in twenty are.</p>
{begin}
{cases}
</body></html>
"""
    (out / "index.html").write_text(page)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("-k", dest="only", default="", help="run only the cases whose names hold TEXT")
    ap.add_argument("--live", action="store_true", help="measure in a window on the screen, and leave the app idle in one")
    ap.add_argument("--app", default=str(ROOT / "build" / "GroundTruth"), help="the app to measure")
    ap.add_argument("--gtx", default=str(ROOT / "build" / "gtx"), help="the gtx to compare its start-up with")
    ap.add_argument("--data", default=str(ROOT / "build" / "bench"), help="where the layers are, in in/, and the results go, in app/ or app-live/")
    args = ap.parse_args()

    data = pathlib.Path(args.data)
    inp = data / "in"
    out = data / ("app-live" if args.live else "app")
    out.mkdir(parents=True, exist_ok=True)
    for exe, how in [(args.app, "blood build gtx.app.main -o build/GroundTruth"), (args.gtx, "blood build gtx.main -o build/gtx")]:
        if not pathlib.Path(exe).exists():
            sys.exit(f"app_bench: there is no {exe}; build it with `{how}`")
    if not (inp / "states.fgb").exists():
        sys.exit(f"app_bench: there are no layers in {inp}; run tools/bench/bench.py once to download and write them")

    meta = {
        "app": subprocess.run([args.app, "--version"], capture_output=True, text=True).stdout.strip(),
        "machine": f"{platform.machine()} {platform.system()} {platform.release()}",
        "cpus": os.cpu_count(),
        "mode": "live" if args.live else "offscreen",
        "load_before": load(),
        "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    try:
        meta["machine"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() or meta["machine"]
    except OSError:
        pass

    start = None
    if args.only == "":
        with tempfile.TemporaryDirectory() as tmp:
            shot = str(pathlib.Path(tmp) / "start.png")
            start = {
                "version_app": timed_runs([args.app, "--version"], 10),
                "version_gtx": timed_runs([args.gtx, "--version"], 10),
                "empty_window": timed_runs([args.app, "--screenshot", shot], 5),
                "bare_window": timed_runs([args.app, "--screenshot", shot], 5, {"GROUNDTRUTH_EARTH": "none"}),
                "window_with_file": timed_runs([args.app, "--screenshot", shot, str(inp / "countries.fgb")], 5),
                "size_app": pathlib.Path(args.app).stat().st_size,
                "size_gtx": pathlib.Path(args.gtx).stat().st_size,
            }
        e = start["empty_window"]
        bare = start["bare_window"]
        print(f"   start-up: the Earth {e['median_s'] * 1000:.0f} ms, {e['peak_rss'] / 1e6:.0f} MB; with no Earth {bare['median_s'] * 1000:.0f} ms, {bare['peak_rss'] / 1e6:.0f} MB", flush=True)

    results = {}
    for name, about, files, points, at in CASES:
        if args.only not in name:
            continue
        cmd = [args.app, "--bench", "--screenshot", str(out / f"{name}.png")]
        if args.live:
            cmd.append("--live")
        if points:
            cmd += ["--points", str(points)]
        if at:
            cmd += ["--at", at]
        cmd += [str(inp / f) for f in files]
        r = {"load": load(), "dir": out}
        try:
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
                got = pathlib.Path(f.name)
            with tempfile.TemporaryDirectory() as home:
                env = home_with_tiles(home, toronto_tiles(inp)) if at else None
                r["load"] = load()
                r["wall_s"], r["peak_rss"] = run(cmd, got, env)
            r["bench"] = json.loads(got.read_text())
            got.unlink()
            b = r["bench"]
            print(
                f"   {name:<12} framed redraw {b['redraws'][0]['strips']['median_ms']:6.0f} ms in strips, {b['redraws'][0]['whole']['median_ms']:6.0f} in one   "
                f"pan p95 {b['frames']['pan']['frame']['p95_ms']:5.1f} ms   hover p95 {b['hover']['time']['p95_ms']:5.1f} ms   peak {r['peak_rss'] / 1e6:5.0f} MB",
                flush=True,
            )
        except (RuntimeError, ValueError, OSError) as e:
            r["error"] = str(e)
            print(f"!! {name}: {e}", file=sys.stderr, flush=True)
        results[name] = r

    # The Earth: `--bench` with no files measures it. The cases above run without it.
    earth = None
    if args.only in "earth":
        earth = {"load": load()}
        try:
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
                got = pathlib.Path(f.name)
            earth["wall_s"], earth["peak_rss"] = run([args.app, "--bench"], got)
            earth["bench"] = json.loads(got.read_text())
            got.unlink()
            b = earth["bench"]
            print(f"   {'earth':<12} read {b['load_ms']:6.0f} ms   turned {b['turn']['median_ms']:5.1f} ms, drawn roughly {b['rough']['median_ms']:5.1f}, a drag step p95 {b['drag_step']['p95_ms']:5.1f}   settled {b['settle']['median_ms']:5.1f}", flush=True)
        except (RuntimeError, ValueError) as e:
            earth["error"] = str(e)
            print(f"!! earth: {e}", file=sys.stderr, flush=True)

    idle_r = None
    if args.live and args.only == "":
        idle_r = {"empty": idle(args.app, []), "shown": idle(args.app, [inp / f for f in IDLE_FILES])}
        for k, v in idle_r.items():
            print(f"   idle, {k}: {v['cpu_percent']:.2f} % CPU over {v['seconds']:.0f} s, {v['rss'] / 1e6:.0f} MB resident, {(v['footprint'] or 0) / 1e6:.0f} MB its own", flush=True)

    meta["load_after"] = load()
    verdict = checks(results, start, idle_r, args.live, earth)
    saved = {k: {kk: vv for kk, vv in v.items() if kk != "dir"} for k, v in results.items()}
    (out / "results.json").write_text(json.dumps({"meta": meta, "start": start, "idle": idle_r, "earth": earth, "checks": verdict, "cases": saved}, indent=2) + "\n")
    report(out, meta, results, start, idle_r, verdict, earth)
    print(f"app_bench: wrote {out / 'index.html'}", file=sys.stderr)
    failed = [c for c in verdict if not c["ok"]] or [r for r in results.values() if "error" in r] or (earth and "error" in earth)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
