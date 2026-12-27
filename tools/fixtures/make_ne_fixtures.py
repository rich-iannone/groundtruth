"""Build the trimmed Natural Earth fixtures in tests/fixtures/ne/.

Natural Earth data is in the public domain (https://www.naturalearthdata.com/about/terms-of-use/).
The fixtures keep the geometry exactly as published and drop most attribute columns so the
files stay small enough to read in a diff.

Usage: python tools/fixtures/make_ne_fixtures.py SRC_DIR

SRC_DIR holds the GeoJSON exports of the 1:110m layers, named countries.geojson,
places.geojson, lakes.geojson and rivers.geojson (for example, from
https://github.com/nvkelso/natural-earth-vector/tree/master/geojson).
"""

import csv
import json
import pathlib
import sys

KEEP = {
    "countries": [
        "NAME", "NAME_LONG", "ADM0_A3", "ISO_A2", "ISO_A3", "CONTINENT", "REGION_UN",
        "SUBREGION", "POP_EST", "GDP_MD", "ECONOMY", "INCOME_GRP", "MAPCOLOR7", "MAPCOLOR9",
        "LABELRANK", "LABEL_X", "LABEL_Y",
    ],
    "places": [
        "name", "adm0name", "adm0_a3", "featurecla", "scalerank", "labelrank", "adm0cap",
        "worldcity", "megacity", "pop_max", "pop_min", "latitude", "longitude",
    ],
    "lakes": ["name", "scalerank", "featurecla"],
    "rivers": ["name", "scalerank", "featurecla"],
}


def trim(src: pathlib.Path, dst: pathlib.Path, keep: list[str]) -> dict:
    data = json.loads(src.read_text())
    out = {
        "type": "FeatureCollection",
        "name": "ne_110m_" + dst.stem,
        "crs": data.get("crs"),
        "features": [],
    }
    for feat in data["features"]:
        props = feat.get("properties") or {}
        out["features"].append({
            "type": "Feature",
            "properties": {k: props.get(k) for k in keep},
            "geometry": feat["geometry"],
        })
    if out["crs"] is None:
        del out["crs"]
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    # One feature per line keeps diffs readable.
    text = text.replace(',{"type":"Feature"', ',\n{"type":"Feature"')
    dst.write_text(text + "\n")
    return out


def main() -> None:
    src_dir = pathlib.Path(sys.argv[1])
    dst_dir = pathlib.Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "ne"
    dst_dir.mkdir(parents=True, exist_ok=True)
    trimmed = {}
    for name, keep in KEEP.items():
        trimmed[name] = trim(src_dir / f"{name}.geojson", dst_dir / f"{name}.geojson", keep)

    # The places layer again as CSV with longitude/latitude columns, for the CSV reader.
    with open(dst_dir / "places.csv", "w", newline="") as f:
        cols = ["name", "adm0name", "featurecla", "pop_max", "longitude", "latitude"]
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for feat in trimmed["places"]["features"]:
            p = feat["properties"]
            w.writerow([p[c] for c in cols])


if __name__ == "__main__":
    main()
