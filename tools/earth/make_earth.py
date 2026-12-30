"""Build the Earth GroundTruth's app opens onto, in assets/earth/.

The app draws it under the files it opens, and on its own when none is: Natural Earth's
countries, borders, places, lakes, rivers, seas and more, and NASA's Blue Marble picture of the
whole world. Both are in the public domain:

- Natural Earth, https://www.naturalearthdata.com/about/terms-of-use/
- NASA Earth Observatory's Blue Marble Next Generation (Reto Stöckli),
  https://science.nasa.gov/earth/earth-observatory/blue-marble-next-generation/

This script fetches them over the network, once, into a cache, checks each download against the
SHA-256 recorded below, and writes what the app reads: a FlatGeobuf for each layer, with the fields
worth keeping, and relief.jpg. What it writes is kept in the repository, so that a clone has the
Earth without going online; run this again only to make it anew, as from a new release of
Natural Earth. The app itself never goes online: app/bundle.sh copies assets/earth into the app,
and the app reads it from there.

Usage: python3 tools/earth/make_earth.py [--gtx build/gtx] [--cache build/earth-cache]
                                         [--out assets/earth] [--trust]

--trust takes downloads whose checksums differ from those recorded, as a new release of
Natural Earth has, and prints the new ones to record here.
"""

import argparse
import csv
import hashlib
import pathlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
NE = "https://naciscdn.org/naturalearth"
BLUE_MARBLE = (
    "https://assets.science.nasa.gov/content/dam/science/esd/eo/images/bmng/"
    "bmng-topography-bathymetry/july/world.topo.bathy.200407.3x5400x2700.jpg"
)

# Each layer the app reads: the file it is written to, the Natural Earth layer it comes from, the
# download's SHA-256, and the fields kept. The app's styles and gazetteer use these names.
LAYERS = [
    ("countries", "50m/cultural/ne_50m_admin_0_countries",
     "5fed433373581fa648920435f937d95f2d3c0200e067409c6478dcdf1b853139",
     ["NAME", "NAME_LONG", "FORMAL_EN", "ADMIN", "SOVEREIGNT", "TYPE", "ADM0_A3", "ISO_A2",
      "ISO_A3", "CONTINENT", "REGION_UN", "SUBREGION", "POP_EST", "POP_YEAR", "GDP_MD",
      "GDP_YEAR", "ECONOMY", "INCOME_GRP", "LABELRANK", "MIN_LABEL", "MAX_LABEL", "WIKIDATAID"]),
    ("borders", "50m/cultural/ne_50m_admin_0_boundary_lines_land",
     "02f369ae10578c4ce33fc4a08f8cdd69ea11eb39b44d7923e88eb7199aaff8ea",
     ["FEATURECLA", "SCALERANK", "MIN_ZOOM"]),
    ("states", "50m/cultural/ne_50m_admin_1_states_provinces_lines",
     "464e762020d198257a07f5f62eb7cbfc287fccbc0a6db788d8068b49844d951e",
     ["FEATURECLA", "ADM0_A3", "ADM0_NAME", "SCALERANK", "MIN_ZOOM"]),
    ("places", "10m/cultural/ne_10m_populated_places_simple",
     "2963ee08f7743f13f37d5243acd77a2f7a510e26a36c7e04b920f1b381f2b251",
     ["name", "nameascii", "featurecla", "adm0name", "adm1name", "adm0_a3", "iso_a2", "adm0cap",
      "worldcity", "megacity", "pop_max", "pop_min", "scalerank", "labelrank", "natscale",
      "min_zoom", "latitude", "longitude", "ne_id"]),
    ("lakes", "50m/physical/ne_50m_lakes",
     "f28d42c286d96b57a17aac2cbeb432f8c65532c20063495711fbc64e24666df3",
     ["name", "featurecla", "scalerank", "min_zoom", "min_label", "wikidataid"]),
    ("rivers", "50m/physical/ne_50m_rivers_lake_centerlines",
     "c607d9d7e7702827a7996fff6dc17b87a338c5ed3b52d12c402e0c9669cc7b56",
     ["name", "featurecla", "scalerank", "min_zoom", "min_label", "wikidataid"]),
    ("airports", "10m/cultural/ne_10m_airports",
     "a29e335cb67e1e4c131ded1772e0d7074cf1c677bd27d25cf2f2c440c27d7db3",
     ["name", "iata_code", "gps_code", "abbrev", "type", "location", "featurecla", "scalerank",
      "natlscale", "wikipedia", "wikidataid"]),
    ("peaks", "10m/physical/ne_10m_geography_regions_elevation_points",
     "c7465b5df43045c3b639ab26ce61128273c2391b597074077a55f06fe63e1c99",
     ["name", "elevation", "featurecla", "region", "subregion", "scalerank", "min_zoom",
      "wikidataid"]),
    ("regions", "50m/physical/ne_50m_geography_regions_points",
     "c4498acc334dc84209bdac0f3262a1762a7983ed66d50073cab17bd3435cdfb9",
     ["name", "featurecla", "region", "subregion", "scalerank", "min_zoom"]),
    ("seas", "50m/physical/ne_50m_geography_marine_polys",
     "9e460b9fe2566d3f466d69096348953f5348bab63ce1328c94c3072b9f48eef1",
     ["name", "featurecla", "scalerank", "min_label", "max_label", "wikidataid"]),
]
RELIEF_SHA256 = "4f4240673a3a1b173d61b92ca4b07bac5fd17059ea5f725ba6da5a9c5386b7ba"

# The countries' label points, which Natural Earth places by hand, as a layer of their own.
COUNTRY_POINTS = ["NAME", "ADM0_A3", "LABELRANK", "MIN_LABEL", "MAX_LABEL", "POP_EST"]

CREDITS = """\
# GroundTruth's Earth

What GroundTruth's app draws under the files it opens, built by tools/earth/make_earth.py. It is
read from here, on this computer: the app fetches nothing.

## Natural Earth

Natural Earth (https://www.naturalearthdata.com/), releases {version}. In the public domain:
"No permission is needed to use Natural Earth. Crediting the authors is unnecessary." Made with
Natural Earth, all the same.

{layers}

## NASA Blue Marble

relief.jpg: Blue Marble Next Generation, July 2004, with topography and bathymetry, at
5400 × 2700 pixels. NASA Earth Observatory, Reto Stöckli. NASA's imagery is in the public domain.

{relief}
"""


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url: str, to: pathlib.Path, want: str, trust: bool) -> None:
    """Downloads `url` to `to` unless it is there, and checks it is the file recorded."""
    if not to.exists():
        print(f"fetching {url}", file=sys.stderr)
        part = to.with_suffix(to.suffix + ".part")
        req = urllib.request.Request(url, headers={"User-Agent": "groundtruth-make-earth"})
        with urllib.request.urlopen(req, timeout=300) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f)
        part.rename(to)
    got = sha256(to)
    if got != want:
        if not trust:
            sys.exit(f"error: {to.name} has SHA-256 {got}, not {want} as recorded; check the "
                     "new release, then run again with --trust and record the new checksum")
        print(f"note: {to.name} now has SHA-256 {got}", file=sys.stderr)


def gtx(exe: pathlib.Path, *args: str) -> None:
    subprocess.run([str(exe), *args, "--quiet"], check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gtx", default=str(ROOT / "build" / "gtx"))
    ap.add_argument("--cache", default=str(ROOT / "build" / "earth-cache"))
    ap.add_argument("--out", default=str(ROOT / "assets" / "earth"))
    ap.add_argument("--trust", action="store_true")
    a = ap.parse_args()
    exe = pathlib.Path(a.gtx)
    if not exe.exists():
        sys.exit(f"error: {exe} is missing; build it with `blood build gtx.main -o build/gtx`")
    cache = pathlib.Path(a.cache)
    out = pathlib.Path(a.out)
    cache.mkdir(parents=True, exist_ok=True)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    versions = set()
    listed = []
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp)
        for name, path, want, fields in LAYERS:
            stem = path.split("/")[-1]
            zipped = cache / f"{stem}.zip"
            fetch(f"{NE}/{path}.zip", zipped, want, a.trust)
            with zipfile.ZipFile(zipped) as z:
                z.extractall(work / stem)
            shp = work / stem / f"{stem}.shp"
            version = work / stem / f"{stem}.VERSION.txt"
            if version.exists():
                versions.add(version.read_text().strip())
            dst = out / f"{name}.fgb"
            if name == "seas":
                # Seas are labelled at a point inside each, found once here.
                inside = work / "seas-inside.fgb"
                gtx(exe, "centroid", str(shp), str(inside), "--inside")
                gtx(exe, "select", str(inside), str(dst), "--fields", ",".join(fields))
            else:
                gtx(exe, "select", str(shp), str(dst), "--fields", ",".join(fields))
            listed.append(f"- {dst.name}: {stem}, {sha256(zipped)}")
            if name == "countries":
                table = work / "country-points.csv"
                gtx(exe, "select", str(shp), str(table), "--fields",
                    ",".join(COUNTRY_POINTS + ["LABEL_X", "LABEL_Y"]))
                points = work / "country-points-xy.csv"
                csv.field_size_limit(sys.maxsize)
                with open(table, newline="") as f, open(points, "w", newline="") as g:
                    r = csv.DictReader(f)
                    w = csv.DictWriter(g, [c for c in r.fieldnames if c != "wkt"],
                                       lineterminator="\n")
                    w.writeheader()
                    for row in r:
                        del row["wkt"]
                        w.writerow(row)
                dst = out / "country_points.fgb"
                gtx(exe, "convert", str(points), str(dst), "--x", "LABEL_X", "--y", "LABEL_Y",
                    "--input-crs", "EPSG:4326")
                listed.append(f"- {dst.name}: the label points of {stem}")

    relief = cache / "world.topo.bathy.200407.3x5400x2700.jpg"
    fetch(BLUE_MARBLE, relief, RELIEF_SHA256, a.trust)
    shutil.copyfile(relief, out / "relief.jpg")

    (out / "README.md").write_text(CREDITS.format(
        version=", ".join(sorted(versions)) or "(unversioned)",
        layers="\n".join(listed),
        relief=f"- relief.jpg: {relief.name}, {sha256(relief)}",
    ))
    total = sum(p.stat().st_size for p in out.iterdir())
    print(f"wrote {out} ({len(list(out.iterdir()))} files, {total / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
