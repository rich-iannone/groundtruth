"""Check gtx validate's checks against Pointblank's `col_vals_geo_*` steps, row by row.

The corpus in tests/fixtures/checks/ has a few small layers made to catch the edge cases of
each check: broken polygons, rings the wrong way round, coordinates rounded to tens, features
at the same place whatever the order of their positions, points outside a CRS's area of use.
manifest.json lists the layers, with their CRSs, and the checks run on each: the Pointblank step
with its arguments, and the same check as gtx validate's parameters.

For each check, the rows that Pointblank fails must be the rows where gtx validate finds one of
the codes of that step (MAPPED below), but for the differences that manifest.json explains, row
by row. For `col_vals_geo_valid()`, the reason Pointblank gives a row must also be one of the
codes that gtx finds there. Pointblank treats an empty geometry as missing in the other steps,
so they run with `na_pass=True`, as gtx checks nothing but emptiness in an empty geometry.

The script writes what Pointblank found to tests/fixtures/checks/expected.json, which a Blood
test (cli/parity_tests.blood) holds gtx to without Python.

Usage (needs build/gtx: `blood build gtx.main -o build/gtx`, and a copy of Pointblank at the
commit below, made with `git archive`, in /tmp/pb-geo):

    PYTHONPATH=/tmp/pb-geo PYTHONDONTWRITEBYTECODE=1 uv run --no-project \\
        --with "pointblank[geo]" --with polars --with pyarrow \\
        python tools/oracle/pointblank_parity.py [--corpus]

--corpus writes the corpus's layers again first, from the definitions here (with pyproj for
the projected coordinates).
"""

import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHECKS = ROOT / "tests" / "fixtures" / "checks"
GTX = ROOT / "build" / "gtx"
POINTBLANK_COMMIT = "c4a73f17dad5e8f0e86f5191943147cbade24f8c"

# The gtx codes that stand for a failure of each step, and for each of the reasons of
# `col_vals_geo_valid()`.
GEOMETRY_ERRORS = [
    "non-finite",
    "too-few-points",
    "ring-not-closed",
    "self-intersection",
    "ring-crossing",
    "hole-outside-shell",
    "nested-holes",
    "disconnected-interior",
    "parts-overlap",
]
VALID_REASONS = {
    "invalid": GEOMETRY_ERRORS,
    "missing": ["empty"],
    "empty": ["empty"],
    "out_of_range": ["out-of-range"],
    "null_island": ["null-island"],
    "antimeridian": ["antimeridian-jump"],
    "orientation": ["wrong-orientation"],
    "degrees": ["degrees"],
    "crs_area": ["outside-crs-area"],
}
MAPPED = {
    "type": ["wrong-type"],
    "precision": ["too-few-decimals"],
    "not_stacked": ["stacked"],
}


# ---- The corpus


def sq(x, y, s):
    return [[x, y], [x + s, y], [x + s, y + s], [x, y + s], [x, y]]


def back(ring):
    return list(reversed(ring))


def turned(ring, k):
    """The same ring, from its kth corner."""
    r = ring[:-1]
    r = r[k:] + r[:k]
    return r + [r[0]]


def feature(name, gtype, coords):
    geometry = {"type": gtype, "geometries": coords} if gtype == "GeometryCollection" else {"type": gtype, "coordinates": coords}
    return {"type": "Feature", "properties": {"name": name}, "geometry": geometry}


def geometry_layer():
    return [
        feature("square", "Polygon", [sq(0, 0, 4)]),
        feature("clockwise", "Polygon", [back(sq(10, 0, 4))]),
        feature("holed", "Polygon", [sq(20, 0, 10), back(sq(22, 2, 2))]),
        feature("hole-counter-clockwise", "Polygon", [sq(40, 0, 10), sq(42, 2, 2)]),
        feature("bowtie", "Polygon", [[[60, 0], [62, 2], [62, 0], [60, 2], [60, 0]]]),
        feature("hole-outside", "Polygon", [sq(70, 0, 2), back(sq(75, 0, 1))]),
        feature("rings-cross", "Polygon", [sq(80, 0, 4), back(sq(83, 1, 2))]),
        feature("parts-overlap", "MultiPolygon", [[sq(90, 0, 2)], [sq(91, 1, 2)]]),
        feature("parts-touch", "MultiPolygon", [[sq(100, 0, 1)], [sq(101, 1, 1)]]),
        feature("parts-share-edge", "MultiPolygon", [[sq(110, 0, 1)], [sq(111, 0, 1)]]),
        feature("short-line", "LineString", [[120, 0], [120, 0]]),
        feature("line", "LineString", [[120, 10], [121, 11], [122, 10]]),
        feature("repeats", "LineString", [[125, 0], [125, 0], [126, 1]]),
        feature("empty", "Polygon", []),
        feature("null-island", "Point", [0, 0]),
        feature("far", "Point", [200, 10]),
        feature("jump", "LineString", [[179, 10], [-179, 11]]),
        feature("world", "Polygon", [[[-180, -90], [180, -90], [180, 90], [-180, 90], [-180, -90]]]),
        feature("polar-ring", "Polygon", [[[-170, 60], [170, 60], [170, 70], [-170, 70], [-170, 60]]]),
        feature("point", "Point", [130, 20]),
        feature("flat", "Polygon", [[[135, 0], [136, 0], [137, 0], [135, 0]]]),
        feature("spike", "Polygon", [[[140, 0], [142, 0], [142, 2], [143, 2], [142, 2], [140, 2], [140, 0]]]),
        feature("nested-hole", "Polygon", [sq(150, 0, 10), back(sq(151, 1, 8)), back(sq(153, 3, 2))]),
        feature("collection", "GeometryCollection", [{"type": "Point", "coordinates": [165, 5]}, {"type": "LineString", "coordinates": [[165, 6], [166, 7]]}]),
        feature("hole-touches-shell", "Polygon", [sq(-170, -10, 4), [[-170, -10], [-169, -9], [-168, -9], [-170, -10]]]),
        feature("multipolygon", "MultiPolygon", [[sq(-160, -10, 1)], [sq(-150, -10, 1), back(sq(-149.75, -9.75, 0.5))]]),
    ]


def points_layer():
    ring = sq(30, 30, 1)
    line = [[5, 5], [6, 6], [7, 5]]
    return [
        feature("a", "Point", [2.35, 48.85]),
        feature("b", "Point", [2.35, 48.85]),
        feature("c", "Point", [2.3501, 48.8502]),
        feature("d", "Point", [13.404954, 52.520008]),
        feature("e", "Point", [10, 20]),
        feature("f", "Point", [10.5, 20]),
        feature("g", "Point", [-0.0001, 51.4772]),
        feature("h", "Point", [0.0001, 51.4772]),
        feature("multi", "MultiPoint", [[1, 1], [2, 2]]),
        feature("multi-reordered", "MultiPoint", [[2, 2], [1, 1]]),
        feature("line", "LineString", line),
        feature("line-reversed", "LineString", list(reversed(line))),
        feature("ring", "Polygon", [ring]),
        feature("ring-turned", "Polygon", [turned(ring, 2)]),
        feature("ring-clockwise", "Polygon", [back(ring)]),
        feature("with-z", "Point", [2.35, 48.85, 35]),
        feature("third", "Point", [0.333333333333, 0.1]),
        feature("float-error", "Point", [0.1 + 0.2, 1]),
        feature("empty", "Point", []),
        feature("null-island", "Point", [0, 0]),
        feature("null-island-2", "Point", [0, 0]),
        feature("tens", "Point", [20, 30]),
        feature("hundreds", "Point", [100, 0]),
    ]


def near_layer():
    """Points alone, which Pointblank compares by their coordinates rather than their WKB."""
    return [
        feature("west", "Point", [-0.0001, 1]),
        feature("east", "Point", [0.0001, 1]),
        feature("a", "Point", [1.0004, 2]),
        feature("b", "Point", [1.0001, 2]),
        feature("c", "Point", [1.0006, 2]),
        feature("half", "Point", [2.5, 10]),
        feature("three", "Point", [3, 10]),
        feature("two", "Point", [2, 10]),
        feature("minus-half", "Point", [-2.5, 20]),
        feature("minus-three", "Point", [-3, 20]),
        feature("minus-two", "Point", [-2, 20]),
        feature("tens", "Point", [15, 30]),
        feature("twenty", "Point", [20, 30]),
    ]


def projected(code, places):
    from pyproj import Transformer

    t = Transformer.from_crs("OGC:CRS84", code, always_xy=True)
    out = []
    for name, kind, coords in places:
        if kind == "lonlat":
            x, y = t.transform(*coords)
            out.append(feature(name, "Point", [round(x, 2), round(y, 2)]))
        elif kind == "line":
            pts = [t.transform(*c) for c in coords]
            out.append(feature(name, "LineString", [[round(x, 2), round(y, 2)] for x, y in pts]))
        else:
            out.append(feature(name, "Point", coords))
    return out


def lambert_layer():
    return projected("EPSG:2154", [
        ("paris", "lonlat", (2.3522, 48.8566)),
        ("marseille", "lonlat", (5.3698, 43.2965)),
        ("whole", "xy", [355578, 6689723]),
        ("hundreds", "xy", [355500, 6689700]),
        ("thousands", "xy", [356000, 6690000]),
        ("degrees", "xy", [2.35, 48.85]),
        ("stockholm", "lonlat", (18.0686, 59.3293)),
        ("to-stockholm", "line", [(2.3522, 48.8566), (18.0686, 59.3293)]),
        ("ajaccio", "lonlat", (8.7369, 41.9192)),
        ("zero", "xy", [0, 0]),
    ])


def alaska_layer():
    return projected("EPSG:3338", [
        ("anchorage", "lonlat", (-149.9, 61.2)),
        ("attu", "lonlat", (173.2, 52.9)),
        ("nome", "lonlat", (-165.4, 64.5)),
        ("seattle", "lonlat", (-122.3, 47.6)),
        ("tokyo", "lonlat", (139.7, 35.7)),
        ("degrees", "xy", [-149.9, 61.2]),
    ])


def manifest():
    """The layers and the checks of the corpus. A check's `differ` explains the rows where gtx
    and Pointblank do not agree, by row."""
    zero = (
        "rounded, -0.0001 is -0.0 and 0.0001 is 0.0, which Pointblank's key for a geometry column,"
        " the WKB, tells apart; gtx counts them as one place, as Pointblank does for point columns"
    )
    half = (
        "Pointblank rounds the halves of point columns away from zero, -2.5 to -3, where GEOS,"
        " which it uses for a geometry column, and gtx round them up, -2.5 to -2"
    )
    checks = [
        ("geometry", "valid", {}, {}, {}),
        ("geometry", "valid", {"orientation": "ccw"}, {"orientation": "ccw"}, {}),
        ("geometry", "valid", {"orientation": "cw"}, {"orientation": "cw"}, {}),
        ("geometry", "type", {"types": ["Polygon", "MultiPolygon"]}, {"types": "Polygon,MultiPolygon"}, {}),
        ("geometry", "precision", {"min_decimals": 0}, {"min-decimals": "0"}, {}),
        ("points", "valid", {}, {}, {}),
        ("points", "type", {"types": ["Point"]}, {"types": "Point"}, {}),
        ("points", "type", {"types": ["Point", "MultiPoint"]}, {"types": "Point,MultiPoint"}, {}),
        ("points", "precision", {"min_decimals": 3}, {"min-decimals": "3"}, {}),
        ("points", "precision", {"min_decimals": 1}, {"min-decimals": "1"}, {}),
        ("points", "precision", {"min_decimals": 0}, {"min-decimals": "0"}, {}),
        ("points", "precision", {"min_decimals": -1}, {"min-decimals": "-1"}, {}),
        ("points", "not_stacked", {"max_rows": 1}, {"max-stacked": "1"}, {}),
        ("points", "not_stacked", {"max_rows": 2}, {"max-stacked": "2"}, {}),
        ("points", "not_stacked", {"max_rows": 1, "decimals": 3}, {"max-stacked": "1", "stacked-decimals": "3"}, {6: zero, 7: zero}),
        ("points", "not_stacked", {"max_rows": 1, "decimals": 0}, {"max-stacked": "1", "stacked-decimals": "0"}, {6: zero, 7: zero}),
        ("near", "not_stacked", {"max_rows": 1}, {"max-stacked": "1"}, {}),
        ("near", "not_stacked", {"max_rows": 1, "decimals": 3}, {"max-stacked": "1", "stacked-decimals": "3"}, {0: zero, 1: zero}),
        ("near", "not_stacked", {"max_rows": 1, "decimals": 0}, {"max-stacked": "1", "stacked-decimals": "0"}, {0: zero, 1: zero}),
        ("near", "not_stacked", {"max_rows": 1, "decimals": -1}, {"max-stacked": "1", "stacked-decimals": "-1"}, {0: zero}),
        ("near", "precision", {"min_decimals": 1}, {"min-decimals": "1"}, {}),
        ("near-columns", "not_stacked", {"max_rows": 1}, {"max-stacked": "1"}, {}),
        ("near-columns", "not_stacked", {"max_rows": 1, "decimals": 3}, {"max-stacked": "1", "stacked-decimals": "3"}, {}),
        ("near-columns", "not_stacked", {"max_rows": 1, "decimals": 0}, {"max-stacked": "1", "stacked-decimals": "0"}, {9: half, 10: half}),
        ("near-columns", "not_stacked", {"max_rows": 1, "decimals": -1}, {"max-stacked": "1", "stacked-decimals": "-1"}, {}),
        ("lambert", "valid", {"crs_area": True}, {"crs-area": "true"}, {}),
        ("lambert", "precision", {"min_decimals": 2}, {"min-decimals": "2"}, {}),
        ("lambert", "precision", {"min_decimals": 0}, {"min-decimals": "0"}, {}),
        ("lambert", "precision", {"min_decimals": -1}, {"min-decimals": "-1"}, {}),
        ("lambert", "precision", {"min_decimals": -2}, {"min-decimals": "-2"}, {}),
        ("lambert", "not_stacked", {"max_rows": 1, "decimals": -6}, {"max-stacked": "1", "stacked-decimals": "-6"}, {}),
        ("alaska", "valid", {"crs_area": True}, {"crs-area": "true"}, {}),
    ]
    return {
        "about": "The corpus of tools/oracle/pointblank_parity.py, which writes it with --corpus.",
        "pointblank": POINTBLANK_COMMIT,
        "layers": {
            "geometry": {"file": "geometry.geojson", "crs": "OGC:CRS84"},
            "points": {"file": "points.geojson", "crs": "OGC:CRS84"},
            "near": {"file": "near.geojson", "crs": "OGC:CRS84"},
            "near-columns": {"file": "near.csv", "crs": "OGC:CRS84", "point": ["lon", "lat"]},
            "lambert": {"file": "lambert.geojson", "crs": "EPSG:2154"},
            "alaska": {"file": "alaska.geojson", "crs": "EPSG:3338"},
        },
        "checks": [
            {"layer": layer, "step": step, "pointblank": pb, "gtx": gtx, "differ": {str(k): v for k, v in differ.items()}}
            for layer, step, pb, gtx, differ in checks
        ],
    }


def write_corpus():
    CHECKS.mkdir(parents=True, exist_ok=True)
    layers = {"geometry": geometry_layer(), "points": points_layer(), "near": near_layer(), "lambert": lambert_layer(), "alaska": alaska_layer()}
    for name, features in layers.items():
        text = '{"type": "FeatureCollection", "features": [\n'
        text += ",\n".join(json.dumps(f, separators=(", ", ": ")) for f in features)
        text += "\n]}\n"
        (CHECKS / f"{name}.geojson").write_text(text)
    rows = ["name,lon,lat"] + [f"{f['properties']['name']},{f['geometry']['coordinates'][0]},{f['geometry']['coordinates'][1]}" for f in near_layer()]
    (CHECKS / "near.csv").write_text("\n".join(rows) + "\n")
    (CHECKS / "manifest.json").write_text(listed(manifest()))


def listed(doc):
    """`doc` as JSON, with each of its layers and checks on a line."""
    parts = []
    for key, value in doc.items():
        if isinstance(value, (dict, list)):
            items = value.items() if isinstance(value, dict) else enumerate(value)
            rows = [(f"{json.dumps(k)}: " if isinstance(value, dict) else "") + json.dumps(v) for k, v in items]
            close = "}" if isinstance(value, dict) else "]"
            parts.append(f"{json.dumps(key)}: {'{' if isinstance(value, dict) else '['}\n    " + ",\n    ".join(rows) + f"\n  {close}")
        else:
            parts.append(f"{json.dumps(key)}: {json.dumps(value)}")
    return "{\n  " + ",\n  ".join(parts) + "\n}\n"


# ---- Running both


def gtx(*args):
    r = subprocess.run([str(GTX), *args], capture_output=True, text=True)
    if r.returncode not in (0, 1):
        sys.exit(f"gtx {' '.join(args)} failed: {r.stderr}")
    return r.stdout


def gtx_codes(layer, check):
    """The codes gtx validate finds in each row."""
    args = ["validate", str(CHECKS / layer["file"]), "--input-crs", layer["crs"], "--json"]
    for name, value in check["gtx"].items():
        args += [f"--{name}"] if value == "true" else [f"--{name}", value]
    report = json.loads(gtx(*args))
    rows = {}
    for issue in report["issues"]:
        rows.setdefault(issue["feature"], set()).add(issue["code"])
    return rows, report["features"]


def pointblank_rows(table, column, check):
    """The rows that Pointblank fails, with the reason it gives each (or None)."""
    from pointblank import _geo_steps as steps

    args = check["pointblank"]
    step = check["step"]
    if step == "valid":
        config = {"allow_empty": False, "allow_null_island": False, "allow_antimeridian_jump": False, **args}
        results, _ = steps.interrogate_geo_valid(table, column, config, na_pass=False)
    elif step == "type":
        results, _ = steps.interrogate_geo_type(table, column, args["types"], None, na_pass=True)
    elif step == "precision":
        results, _ = steps.interrogate_geo_precision(table, column, args["min_decimals"], None, na_pass=True)
    else:
        results, _ = steps.interrogate_geo_not_stacked(table, column, args["max_rows"], args.get("decimals"), None, na_pass=True)
    good = results.column("pb_is_good_").to_pylist()
    names = results.column_names
    reasons = results.column("pb_reason_").to_pylist() if "pb_reason_" in names else [None] * len(good)
    return {i: reasons[i] for i, ok in enumerate(good) if not ok}


def disagreement(r, ours, theirs, found, failing, step):
    """How gtx and Pointblank disagree about row `r`, or None when they agree."""
    codes = sorted(found.get(r, []))
    if r in ours and r not in theirs:
        return f"gtx only: gtx {codes}"
    if r in theirs and r not in ours:
        return f"Pointblank only: Pointblank {failing[r]!r}, gtx {codes}"
    if r in ours and step == "valid":
        reason = (failing[r] or "").split(":")[0]
        if not set(VALID_REASONS.get(reason, [])) & found[r]:
            return f"Pointblank's reason {failing[r]!r} is not among gtx's codes {codes}"
    return None


def main():
    if "--corpus" in sys.argv:
        write_corpus()
    import pyarrow.parquet as pq

    m = json.loads((CHECKS / "manifest.json").read_text())
    expected = []
    unexplained = 0
    with tempfile.TemporaryDirectory() as tmp:
        tables = {}
        for name, layer in m["layers"].items():
            if "point" in layer:
                import pyarrow.csv
                import pointblank as pb

                lon, lat = layer["point"]
                tables[name] = (pyarrow.csv.read_csv(CHECKS / layer["file"]), pb.geo.point(lon=lon, lat=lat))
                continue
            path = pathlib.Path(tmp) / f"{name}.parquet"
            gtx("convert", str(CHECKS / layer["file"]), str(path), "--input-crs", layer["crs"])
            table = pq.read_table(path)
            geo = json.loads(table.schema.metadata[b"geo"])
            tables[name] = (table, geo["primary_column"])
        for n, check in enumerate(m["checks"]):
            layer = m["layers"][check["layer"]]
            table, column = tables[check["layer"]]
            failing = pointblank_rows(table, column, check)
            found, count = gtx_codes(layer, check)
            codes = MAPPED.get(check["step"], [c for cs in VALID_REASONS.values() for c in cs])
            if check["step"] == "valid" and "orientation" not in check["pointblank"]:
                codes = [c for c in codes if c != "wrong-orientation"]
            ours = {r for r, cs in found.items() if cs & set(codes)}
            theirs = set(failing)
            differ = {int(k) for k in check["differ"]}
            label = f"{n:2} {check['layer']} {check['step']} {json.dumps(check['pointblank'])}"
            problems = []
            for r in sorted(ours | theirs | differ):
                why = disagreement(r, ours, theirs, found, failing, check["step"])
                if why and r not in differ:
                    problems.append(f"row {r}: {why}")
                elif not why and r in differ:
                    problems.append(f"row {r}: explained as differing, but both agree")
            print(f"{label}: {len(theirs)} of {count} rows fail" + ("" if problems else ", the same in gtx"))
            for p in problems:
                print(f"     {p}")
            unexplained += len(problems)
            expected.append({"check": n, "failing": sorted(theirs), "reasons": {str(r): failing[r] for r in sorted(theirs) if failing[r] is not None}})
    out = {"about": "What Pointblank's col_vals_geo_* steps fail in each check of manifest.json, from tools/oracle/pointblank_parity.py.", "pointblank": POINTBLANK_COMMIT, "checks": expected}
    (CHECKS / "expected.json").write_text(listed(out))
    if unexplained:
        sys.exit(f"{unexplained} unexplained differences")
    print("every difference is explained")


if __name__ == "__main__":
    main()
