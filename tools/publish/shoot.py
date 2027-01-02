#!/usr/bin/env python3
"""Take a picture of a web map `gtx publish` wrote, as a browser draws it.

Opens the page in headless Chrome, drawing WebGL in software, waits until MapLibre has drawn
every tile in view, optionally clicks a feature to show its fields, and writes the window as a
PNG. It talks to Chrome over the DevTools protocol, on a port of its own on this computer, and
needs Google Chrome and the `websockets` package. The user guide's pictures of web maps are
taken with it, by docs/make-images.sh.

Usage: uv run --with websockets python tools/publish/shoot.py PAGE -o PNG
           [--size WxH] [--scale N] [--at ZOOM/LAT/LON] [--click LON,LAT]

PAGE is a page of one file (`gtx publish ... -o map.html`), or the http URL of a folder's.
"""

import argparse
import asyncio
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import websockets

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# Whether the map has drawn what it is to draw, and is still.
DRAWN = "!!(window.gtxMap && gtxMap.loaded() && gtxMap.areTilesLoaded() && !gtxMap.isMoving())"

# What the page says when the map cannot be drawn, if it says it.
TROUBLE = "(document.getElementById('gtx-note') || {}).textContent || ''"


class Page:
    """A tab of Chrome, talked to over the DevTools protocol."""

    def __init__(self, ws):
        self.ws = ws
        self.n = 0
        self.errors: list[str] = []

    async def call(self, method: str, **params):
        """Gives what `method` gives with `params`, keeping the page's errors said meanwhile."""
        self.n += 1
        asked = self.n
        await self.ws.send(json.dumps({"id": asked, "method": method, "params": params}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("method") == "Runtime.exceptionThrown":
                d = m["params"]["exceptionDetails"]
                self.errors.append(d.get("exception", {}).get("description") or d.get("text", ""))
            elif m.get("method") == "Runtime.consoleAPICalled" and m["params"]["type"] in ("error", "warning"):
                self.errors.append(" ".join(str(a.get("value", a.get("description", ""))) for a in m["params"]["args"]))
            if m.get("id") == asked:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error'].get('message')}")
                return m.get("result", {})

    async def value(self, expression: str):
        """Gives what `expression` comes to in the page."""
        r = await self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")

    async def drawn(self, seconds: float) -> bool:
        """Waits up to `seconds` for the map to be drawn and still; whether it was."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if await self.value(DRAWN):
                return True
            await asyncio.sleep(0.1)
        return False


def devtools(profile: Path, chrome: subprocess.Popen) -> tuple[int, str]:
    """The port Chrome, started with `profile`, listens on for the DevTools protocol, and the
    path of the browser's own socket."""
    f = profile / "DevToolsActivePort"
    for _ in range(300):
        lines = f.read_text().split() if f.exists() else []
        if len(lines) == 2:
            return int(lines[0]), lines[1]
        if chrome.poll() is not None:
            sys.exit("shoot: Chrome quit as it started")
        time.sleep(0.05)
    sys.exit("shoot: Chrome did not start")


async def shoot(url: str, out: Path, w: int, h: int, scale: float, click: tuple[float, float] | None) -> None:
    profile = Path(tempfile.mkdtemp(prefix="gtx-shoot-"))
    chrome = subprocess.Popen(
        [CHROME, "--headless=new", "--enable-unsafe-swiftshader", "--use-angle=swiftshader", "--hide-scrollbars",
         "--remote-debugging-port=0", "--remote-allow-origins=*", f"--user-data-dir={profile}", f"--window-size={w},{h}",
         "--no-first-run", "--no-default-browser-check", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port, path = devtools(profile, chrome)
        async with websockets.connect(f"ws://127.0.0.1:{port}{path}", max_size=1 << 28) as browser:
            b = Page(browser)
            target = (await b.call("Target.createTarget", url="about:blank"))["targetId"]
        async with websockets.connect(f"ws://127.0.0.1:{port}/devtools/page/{target}", max_size=1 << 28) as ws:
            p = Page(ws)
            await p.call("Runtime.enable")
            await p.call("Page.enable")
            await p.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=False)
            await p.call("Page.navigate", url=url)
            if not await p.drawn(60):
                said = await p.value(TROUBLE)
                sys.exit(f"shoot: the map was not drawn in a minute{': ' + said if said else ''}\n" + "\n".join(p.errors))
            if click:
                at = await p.value(f"(() => {{ const q = gtxMap.project([{click[0]}, {click[1]}]); return [q.x, q.y]; }})()")
                if not (0 <= at[0] < w and 0 <= at[1] < h):
                    sys.exit(f"shoot: {click[0]},{click[1]} is not in the window")
                await p.call("Input.dispatchMouseEvent", type="mouseMoved", x=at[0], y=at[1])
                for kind in ("mousePressed", "mouseReleased"):
                    await p.call("Input.dispatchMouseEvent", type=kind, x=at[0], y=at[1], button="left", buttons=1 if kind == "mousePressed" else 0, clickCount=1)
                await asyncio.sleep(0.5)
                if not await p.value("!!document.querySelector('.maplibregl-popup')"):
                    sys.exit(f"shoot: no feature's fields were shown at {click[0]},{click[1]}")
            await p.drawn(20)
            # The labels fade in, and the last tiles' symbols are placed, after the map is still.
            await asyncio.sleep(1.0)
            shot = await p.call("Page.captureScreenshot", format="png")
            out.write_bytes(base64.b64decode(shot["data"]))
    finally:
        chrome.terminate()
        chrome.wait()
        shutil.rmtree(profile, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("page", help="a page of one file, or the http URL of a folder's")
    parser.add_argument("-o", "--output", required=True, help="the PNG to write")
    parser.add_argument("--size", default="1000x640", help="the window, in CSS pixels (default 1000x640)")
    parser.add_argument("--scale", type=float, default=2.0, help="pixels to the CSS pixel (default 2)")
    parser.add_argument("--at", metavar="ZOOM/LAT/LON", help="where the map is looked at, as its address has it")
    parser.add_argument("--click", metavar="LON,LAT", help="click the feature here, to show its fields")
    args = parser.parse_args()
    if not Path(CHROME).exists():
        sys.exit(f"shoot: Google Chrome is not at {CHROME}")
    w, h = (int(n) for n in args.size.split("x"))
    url = args.page if args.page.startswith(("http://", "https://", "file://")) else Path(args.page).resolve().as_uri()
    if args.at:
        url += "#" + args.at
    click = tuple(float(n) for n in args.click.split(",")) if args.click else None
    asyncio.run(shoot(url, Path(args.output), w, h, args.scale, click))
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
