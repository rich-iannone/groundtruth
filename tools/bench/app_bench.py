"""Measure GroundTruth's desktop app against the go/no-go thresholds of spike S1 (ADR 0001).

Each case runs `GroundTruth --bench` on some of Natural Earth's 1:10m layers, or on points the
app makes from a seed, and keeps the JSON it writes: how long reading, opening, redrawing at
1440p (in one piece and in strips at once), identifying, hovering, uploading and moving the
picture took, and the frames of View.tris for comparison. Start-up is timed against gtx's, and,
with --live, the app is measured in a window on the screen, and left idle to see what it costs.

The thresholds (PROJECT_PLAN.md §7.4, §7.6 and §22) are: frames while panning and zooming
within 16.7 ms (60 fps); the map of states, 1.3 million vertices, drawn again at 1440p within
250 ms; hovering within 16 ms; next to no CPU while idle; the app up within 1 s; and the app
within 80 MB on disk, and gtx within 40 MB. Memory has no threshold; it is measured.

The layers are those tools/bench/bench.py downloads and writes into DATA/in/. The results go to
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
import signal
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]

# Each case: its name, what it is, the files it opens from DATA/in/, and the points the app
# makes.
CASES = [
    ("states", "4,596 states and provinces: 1.3 million vertices of polygons", ["states.fgb"], 0),
    ("points", "5,000,000 points, made from a seed by the app", [], 5_000_000),
    ("points-file", "1,000,000 points, read from FlatGeobuf", ["points.fgb"], 0),
    ("roads", "56,600 roads: lines", ["roads.fgb"], 0),
    ("together", "countries, states, roads and places, at once", ["countries.fgb", "states.fgb", "roads.fgb", "places.fgb"], 0),
]

# The files the app is left idle with, with --live, as well as with none.
IDLE_FILES = ["countries.fgb", "states.fgb", "places.fgb"]
IDLE_SECONDS = 10

FRAME_MS = 1000 / 60
REDRAW_MS = 250
HOVER_MS = 16
IDLE_CPU = 1.0
START_S = 1.0
# The most each executable may be on disk (PROJECT_PLAN §22). The plan sets no limit on memory:
# the spike measures it.
APP_MB = 80
GTX_MB = 40


def run(cmd, out=None):
    """Runs CMD, its output to the file OUT, and gives its wall time in seconds and its peak
    memory in bytes."""
    start = time.perf_counter()
    with open(out or os.devnull, "wb") as f:
        p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.PIPE, cwd=ROOT)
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


def timed_runs(cmd, n):
    """The median wall time and the largest peak memory of N runs of CMD, after one not timed."""
    run(cmd)
    times, peaks = [], []
    for _ in range(n):
        s, rss = run(cmd)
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


def checks(results, start, idle_r, live):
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
    if start:
        s = start["empty_window"]
        out.append({"check": "start-up: an empty window drawn, offscreen", "limit": f"{START_S:.0f} s", "value": ms(s["median_s"] * 1000), "ok": s["median_s"] <= START_S})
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


def report(out, meta, results, start, idle_r, verdict):
    rows = "".join(
        f"<tr class='{'ok' if c['ok'] else 'bad'}'><td>{html.escape(c['check'])}</td><td class='n'>{html.escape(c['limit'])}</td><td class='n'><b>{html.escape(c['value'])}</b></td><td>{'within' if c['ok'] else 'missed'}</td></tr>"
        for c in verdict
    )
    passed = sum(1 for c in verdict if c["ok"])
    begin = ""
    if start:
        a, g = start["version_app"], start["version_gtx"]
        e, f = start["empty_window"], start["window_with_file"]
        begin = f"""<h2>Start-up and size</h2>
<table><thead><tr><th></th><th>Median</th><th>Peak memory</th></tr></thead><tbody>
<tr><td>GroundTruth --version</td><td class='n'>{ms(a['median_s'] * 1000)}</td><td class='n'>{megabytes(a['peak_rss'])}</td></tr>
<tr><td>gtx --version</td><td class='n'>{ms(g['median_s'] * 1000)}</td><td class='n'>{megabytes(g['peak_rss'])}</td></tr>
<tr><td>GroundTruth --screenshot, no files: an empty window drawn offscreen</td><td class='n'>{ms(e['median_s'] * 1000)}</td><td class='n'>{megabytes(e['peak_rss'])}</td></tr>
<tr><td>GroundTruth --screenshot countries.fgb</td><td class='n'>{ms(f['median_s'] * 1000)}</td><td class='n'>{megabytes(f['peak_rss'])}</td></tr>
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
    cases = "".join(case_html(name, about, results[name]) for name, about, _, _ in CASES if name in results)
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
                "window_with_file": timed_runs([args.app, "--screenshot", shot, str(inp / "countries.fgb")], 5),
                "size_app": pathlib.Path(args.app).stat().st_size,
                "size_gtx": pathlib.Path(args.gtx).stat().st_size,
            }
        e = start["empty_window"]
        print(f"   start-up: empty window {e['median_s'] * 1000:.0f} ms, {e['peak_rss'] / 1e6:.0f} MB", flush=True)

    results = {}
    for name, about, files, points in CASES:
        if args.only not in name:
            continue
        cmd = [args.app, "--bench", "--screenshot", str(out / f"{name}.png")]
        if args.live:
            cmd.append("--live")
        if points:
            cmd += ["--points", str(points)]
        cmd += [str(inp / f) for f in files]
        r = {"load": load(), "dir": out}
        try:
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
                got = pathlib.Path(f.name)
            r["wall_s"], r["peak_rss"] = run(cmd, got)
            r["bench"] = json.loads(got.read_text())
            got.unlink()
            b = r["bench"]
            print(
                f"   {name:<12} framed redraw {b['redraws'][0]['strips']['median_ms']:6.0f} ms in strips, {b['redraws'][0]['whole']['median_ms']:6.0f} in one   "
                f"pan p95 {b['frames']['pan']['frame']['p95_ms']:5.1f} ms   hover p95 {b['hover']['time']['p95_ms']:5.1f} ms   peak {r['peak_rss'] / 1e6:5.0f} MB",
                flush=True,
            )
        except (RuntimeError, ValueError) as e:
            r["error"] = str(e)
            print(f"!! {name}: {e}", file=sys.stderr, flush=True)
        results[name] = r

    idle_r = None
    if args.live and args.only == "":
        idle_r = {"empty": idle(args.app, []), "shown": idle(args.app, [inp / f for f in IDLE_FILES])}
        for k, v in idle_r.items():
            print(f"   idle, {k}: {v['cpu_percent']:.2f} % CPU over {v['seconds']:.0f} s, {v['rss'] / 1e6:.0f} MB resident, {(v['footprint'] or 0) / 1e6:.0f} MB its own", flush=True)

    meta["load_after"] = load()
    verdict = checks(results, start, idle_r, args.live)
    saved = {k: {kk: vv for kk, vv in v.items() if kk != "dir"} for k, v in results.items()}
    (out / "results.json").write_text(json.dumps({"meta": meta, "start": start, "idle": idle_r, "checks": verdict, "cases": saved}, indent=2) + "\n")
    report(out, meta, results, start, idle_r, verdict)
    print(f"app_bench: wrote {out / 'index.html'}", file=sys.stderr)
    failed = [c for c in verdict if not c["ok"]] or [r for r in results.values() if "error" in r]
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
