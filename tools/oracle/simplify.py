"""Check gtx's simplification against GEOS's Douglas-Peucker and the geo crate's
Visvalingam-Whyatt.

gtx simplifies Natural Earth's rivers and countries in tests/fixtures/ne/ at three tolerances
by each method. Each line and ring it writes must be the one the other library makes from the
same positions, to the last bit:

- Douglas-Peucker against shapely's `simplify(..., preserve_topology=False)`, which is GEOS's.
  gtx splits a ring at the vertex farthest from its start, and simplifies the two lines that
  make; GEOS does not split rings, so here it is given the two lines.
- Visvalingam-Whyatt against `simplification`'s `simplify_coords_vw`, which is the geo crate's,
  at an area of the tolerance squared, as gtx and GEOS take it.

A ring that the other library leaves with fewer than four positions is not compared, but for
having four or more: gtx keeps four, where GEOS and geo would let it collapse.

Usage: uv run --with shapely --with simplification python tools/oracle/simplify.py
(needs build/gtx: `blood build gtx.main -o build/gtx`)
"""

import json
import pathlib
import subprocess
import sys
import tempfile

import shapely
from shapely.geometry import LineString
from simplification.cutil import simplify_coords_vw

ROOT = pathlib.Path(__file__).resolve().parents[2]
NE = ROOT / "tests" / "fixtures" / "ne"
GTX = ROOT / "build" / "gtx"

LAYERS = ["rivers", "countries"]
TOLERANCES = [0.01, 0.05, 0.2]


def parts(g):
    """The lines and rings of a GeoJSON geometry, each with whether it is a ring."""
    if g is None:
        return []
    t, c = g["type"], g["coordinates"]
    if t == "LineString":
        return [(c, False)]
    if t == "MultiLineString":
        return [(l, False) for l in c]
    if t == "Polygon":
        return [(r, True) for r in c]
    if t == "MultiPolygon":
        return [(r, True) for p in c for r in p]
    return []


def geos_dp(line, tol):
    return [list(p) for p in shapely.simplify(LineString(line), tol, preserve_topology=False).coords]


def dp(line, ring, tol):
    if not ring or len(line) <= 4:
        return geos_dp(line, tol) if not ring else line
    far, best = 0, 0.0
    for i in range(1, len(line) - 1):
        d = (line[i][0] - line[0][0]) ** 2 + (line[i][1] - line[0][1]) ** 2
        if d > best:
            far, best = i, d
    a = geos_dp(line[: far + 1], tol)
    b = geos_dp(line[far:], tol)
    return a + b[1:]


def vw(line, ring, tol):
    return [list(p) for p in simplify_coords_vw(line, tol * tol)]


def main():
    if not GTX.exists():
        sys.exit(f"simplify: there is no {GTX}; build it with `blood build gtx.main -o build/gtx`")
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        for layer in LAYERS:
            src = json.loads((NE / f"{layer}.geojson").read_text())
            for method, oracle, name in [("douglas-peucker", dp, "GEOS"), ("visvalingam", vw, "geo")]:
                for tol in TOLERANCES:
                    out = pathlib.Path(tmp) / f"{layer}-{method}-{tol}.geojson"
                    subprocess.run([str(GTX), "simplify", str(NE / f"{layer}.geojson"), str(out), "--tolerance", str(tol),
                                    "--method", method, "--quiet"], check=True)
                    got = json.loads(out.read_text())
                    same = differ = passed = 0
                    for a, b in zip(src["features"], got["features"]):
                        for (line, ring), (kept, _) in zip(parts(a["geometry"]), parts(b["geometry"])):
                            want = oracle(line, ring, tol)
                            if ring and len(want) < 4:
                                passed += 1
                                if len(kept) < 4:
                                    differ += 1
                                continue
                            if want == kept:
                                same += 1
                            else:
                                differ += 1
                    bad += differ
                    mark = "  " if differ == 0 else "!!"
                    print(f"{mark} {layer:<9} {method:<15} {tol:<5} {same:4} the same as {name}, {differ} not, {passed} not compared")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
