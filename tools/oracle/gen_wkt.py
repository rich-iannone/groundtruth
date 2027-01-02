"""Generate the WKT data and the PROJ oracle tests for WKT in pkg/crs.

Writes two files, both checked in:

    pkg/crs/wkt_data.blood          the ESRI WKT PROJ writes for each listed code: what a
                                    shapefile's .prj file holds
    pkg/crs/wkt_oracle_tests.blood  WKT that PROJ writes in the ESRI, GDAL and WKT 2 dialects,
                                    with what GroundTruth must read it as and write for it

The registry itself comes from gen_crs.py, whose REGISTRY this script shares.

Usage: uv run --with pyproj==3.8.0 python tools/oracle/gen_wkt.py

pyproj 3.8.0 has PROJ 9.8.1. The generated files record the PROJ version they come from.
"""

import pathlib
import re
import sys
import warnings

import pyproj
from pyproj import CRS
from pyproj.enums import WktVersion

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gen_crs import REGISTRY, ROOT, blood_str, proj_def  # noqa: E402

# pyproj warns that a PROJ string loses information, which proj_def knows.
warnings.filterwarnings("ignore", category=UserWarning)

DIALECTS = [("ESRI", WktVersion.WKT1_ESRI), ("GDAL", WktVersion.WKT1_GDAL), ("WKT2", WktVersion.WKT2_2019)]

# UTM zones, built in Blood rather than listed: reading their WKT finds the zone's code, and
# writing a zone gives PROJ's ESRI WKT for it.
UTM = ["EPSG:32631", "EPSG:32733", "EPSG:25832", "EPSG:26915", "EPSG:26717", "EPSG:23032"]

# CRSs GroundTruth has no code for, with the PROJ string it must read their WKT as.
UNLISTED = {
    "EPSG:2263": "+proj=lcc +lat_0=40.1666666666667 +lon_0=-74 +lat_1=41.0333333333333 +lat_2=40.6666666666667"
    " +k_0=1 +x_0=300000 +y_0=0 +datum=NAD83 +units=us-ft",
}

# PROJ strings with no code: reading PROJ's WKT for each gives the same definition, and writing
# each gives PROJ's ESRI WKT, but for the GEOGCS name (see esri_expected).
DEFINITIONS = [
    "+proj=tmerc +lat_0=49 +lon_0=-2 +k_0=0.9996012717 +x_0=400000 +y_0=-100000 +ellps=airy +units=m",
    "+proj=tmerc +lat_0=0 +lon_0=9 +k=1 +x_0=3500000 +y_0=0 +datum=potsdam +units=m",
    "+proj=tmerc +lon_0=15 +k=0.9996 +x_0=500000 +units=km +ellps=GRS80",
    "+proj=tmerc +lon_0=3 +to_meter=0.5 +ellps=GRS80",
    "+proj=utm +zone=33 +ellps=GRS80",
    "+proj=ortho +lat_0=40 +lon_0=-100 +R=6371000",
    "+proj=ortho +lat_0=40 +lon_0=-100 +ellps=GRS80",
    "+proj=laea +lat_0=52 +lon_0=10 +datum=WGS84",
    "+proj=lcc +lat_1=33 +lat_2=45 +lon_0=-96 +datum=NAD83 +units=us-ft",
    "+proj=lcc +lat_1=33 +lat_2=45 +lon_0=-96 +datum=NAD83 +units=ft",
    "+proj=lcc +lat_1=33 +lat_0=33 +k_0=0.99 +lon_0=-96 +datum=NAD83",
    "+proj=merc +lat_ts=30 +datum=WGS84",
    "+proj=merc +k_0=0.9 +datum=WGS84",
    "+proj=merc +R=6371000",
    "+proj=stere +lat_0=90 +k_0=0.994 +lon_0=0 +datum=WGS84",
    "+proj=stere +lat_0=-90 +lat_ts=-71 +datum=WGS84",
    "+proj=eqc +lat_ts=10 +lon_0=20 +datum=WGS84",
    "+proj=cea +lat_ts=30 +datum=WGS84",
    "+proj=cea +lat_ts=45 +lon_0=-30 +ellps=GRS80",
    "+proj=cea +datum=WGS84",
    "+proj=moll +lon_0=10 +datum=WGS84",
    "+proj=natearth +datum=WGS84",
    "+proj=robin +lon_0=-160 +datum=WGS84",
    "+proj=eqearth +lon_0=150 +datum=WGS84",
    "+proj=aea +lat_1=29.5 +lat_2=45.5 +lat_0=23 +lon_0=-96 +ellps=GRS80",
    "+proj=longlat +ellps=GRS80",
    "+proj=longlat +ellps=intl",
    "+proj=longlat +ellps=krass",
    "+proj=longlat +ellps=bessel",
    "+proj=longlat +ellps=sphere",
    "+proj=longlat +R=6371000",
    "+proj=longlat +a=6378000 +rf=300",
    "+proj=longlat +datum=NAD27",
]

# Registry definitions whose ESRI WKT PROJ names after the code it recognizes in them, which
# GroundTruth cannot do for a CRS that has lost its code.
NAMED_BY_PROJ = {"EPSG:3857", "ESRI:102100"}

# Legacy CRSs, whose datum is their own way to WGS 84, with the numbers as PROJ writes them back.
# PROJ's ESRI WKT drops the +towgs84 numbers, so it reads as the CRS without them; the ESRI WKT
# GroundTruth writes keeps them in a TOWGS84.
LEGACY = [
    "+proj=longlat +ellps=bessel +towgs84=598.1,73.7,418.2",
    "+proj=longlat +ellps=bessel +towgs84=598.1,73.7,418.2,0.202,0.045,-2.455,6.7",
    "+proj=longlat +ellps=clrk66 +nadgrids=conus",
    "+proj=longlat +ellps=clrk66 +nadgrids=@conus,@alaska",
    "+proj=longlat +ellps=bessel +nadgrids=@null",
    "+proj=longlat +ellps=WGS84 +towgs84=1,2,3",
    "+proj=longlat +ellps=sphere +towgs84=1,2,3",
    "+proj=longlat +R=6371000 +towgs84=0,0,0",
    "+proj=longlat +a=6378300 +rf=296.5 +towgs84=10,-20,30",
    "+proj=tmerc +lon_0=9 +ellps=bessel +towgs84=598.1,73.7,418.2",
    "+proj=utm +zone=33 +ellps=intl +towgs84=-87,-98,-121",
    "+proj=lcc +lat_1=33 +lat_2=45 +lon_0=-96 +ellps=clrk66 +nadgrids=@conus",
]

# Spherical Mercators with the null grid, which PROJ reads as the Pseudo-Mercator: the first as
# GDAL writes EPSG:3857, which PROJ reads as that.
PSEUDO_MERCATOR = [
    "+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +wktext +no_defs",
    "+proj=merc +a=6378137 +b=6378137 +lon_0=10 +k=1 +nadgrids=@null",
]


def header(what: str):
    return [
        f"// Generated by tools/oracle/gen_wkt.py from PROJ {pyproj.proj_version_str}. Do not edit.",
        *what,
        "namespace gtx.crs",
        "",
    ]


def esri(spec: str) -> str:
    return CRS.from_user_input(spec).to_wkt(WktVersion.WKT1_ESRI)


def wkts(spec: str):
    """The WKT of each dialect PROJ can write the CRS in."""
    crs = CRS.from_user_input(spec)
    out = []
    for name, version in DIALECTS:
        try:
            text = crs.to_wkt(version)
        except pyproj.exceptions.CRSError:
            continue
        if text:
            out.append((name, text))
    return out


def esri_expected(spec: str) -> str:
    """PROJ's ESRI WKT, with GroundTruth's GEOGCS name for a CRS with no code: PROJ writes
    `GCS_unknown` even when it knows the datum, where GroundTruth writes `GCS_` and the datum."""
    text = esri(spec)
    marker = 'GEOGCS["GCS_unknown",DATUM["D_'
    at = text.find(marker)
    if at >= 0:
        datum = text[at + len(marker):text.index('"', at + len(marker))]
        if not datum.lower().startswith("unknown"):
            text = text.replace(marker, f'GEOGCS["GCS_{datum}",DATUM["D_', 1)
    return text


def legacy_expected(spec: str) -> str:
    """PROJ's ESRI WKT for a legacy CRS, with the TOWGS84 that GroundTruth writes after the
    spheroid."""
    text = esri(spec)
    m = re.search(r"\+towgs84=(\S+)", spec)
    if m:
        end = text.index("]", text.index("SPHEROID[")) + 1
        text = f"{text[:end]},TOWGS84[{m.group(1)}]{text[end:]}"
    return text


def esri_name(text: str) -> str:
    return text[text.index('"') + 1:text.index('"', text.index('"') + 1)]


def esri_code(code: str) -> str:
    """The code GroundTruth finds for PROJ's ESRI WKT of a listed code, which has no authority:
    the first listed code (OGC:CRS84 aside) with the same ESRI name. PROJ's name for OGC:CRS84
    is its own, so that is found by its definition, as EPSG:4326."""
    name = esri_name(esri(code))
    for other in REGISTRY:
        if other != "OGC:CRS84" and esri_name(registry_esri(other)) == name:
            return other
    if code == "OGC:CRS84":
        return "EPSG:4326"
    raise ValueError(code)


def registry_esri(code: str) -> str:
    # OGC:CRS84 is written as EPSG:4326, which is what ESRI software knows it as.
    return esri("EPSG:4326" if code == "OGC:CRS84" else code)


def write_data() -> None:
    lines = header([])
    lines += [
        "/// The ESRI WKT PROJ writes for a listed code. OGC:CRS84 has EPSG:4326's, which is what",
        "/// ESRI software calls it.",
        "priv fn listed_esri_wkt(code: str) -> Option<str> {",
    ]
    first = True
    for code in REGISTRY:
        kw = "if" if first else "} else if"
        first = False
        lines.append(f"    {kw} code == {blood_str(code)} {{")
        lines.append(f"        .Some({blood_str(registry_esri(code))})")
    lines += ["    } else {", "        .None", "    }", "}", ""]
    (ROOT / "pkg" / "crs" / "wkt_data.blood").write_text("\n".join(lines))


def write_tests() -> None:
    lines = header([
        "//",
        "// WKT that PROJ writes for a CRS, in the ESRI, GDAL and WKT 2 dialects, with the CRS",
        "// GroundTruth must read it as, and the ESRI WKT GroundTruth must write.",
    ])

    def test(title: str, body):
        lines.append(f"test {blood_str(title)} {{")
        lines.extend("    " + b for b in body)
        lines.append("}")
        lines.append("")

    for code in REGISTRY:
        body = []
        for dialect, text in wkts(code):
            want = esri_code(code) if dialect == "ESRI" else code
            body.append(f"check_wkt_code({blood_str(want)}, {blood_str(text)})")
        test(f"reads PROJ's WKT for {code}", body)
    for code in UTM:
        body = [f"check_wkt_code({blood_str(code)}, {blood_str(text)})" for _, text in wkts(code)]
        body.append(f"check_to_wkt({blood_str(code)}, {blood_str(esri(code))})")
        test(f"reads and writes PROJ's WKT for {code}", body)
    for code, proj in UNLISTED.items():
        body = [f"check_wkt_proj({blood_str(proj)}, {blood_str(text)})" for _, text in wkts(code)]
        test(f"reads PROJ's WKT for {code}, which is not listed", body)
    for code in REGISTRY:
        if code in NAMED_BY_PROJ:
            continue
        spec = proj_def(CRS(code))
        test(f"writes PROJ's ESRI WKT for the definition of {code}", [
            f"check_to_wkt({blood_str(spec)}, {blood_str(esri_expected(spec))})",
        ])
    for spec in DEFINITIONS:
        body = [f"check_wkt_same({blood_str(spec)}, {blood_str(text)})" for _, text in wkts(spec)]
        body.append(f"check_to_wkt({blood_str(spec)}, {blood_str(esri_expected(spec))})")
        test(f"reads and writes PROJ's WKT for {spec}", body)
    for spec in LEGACY:
        base = re.sub(r" \+towgs84=\S+", "", spec)
        body = []
        for dialect, text in wkts(spec):
            lost = dialect == "ESRI" and base != spec
            body.append(f"check_wkt_same({blood_str(base if lost else spec)}, {blood_str(text)})")
        mine = legacy_expected(spec)
        body.append(f"check_to_wkt({blood_str(spec)}, {blood_str(mine)})")
        body.append(f"check_wkt_same({blood_str(spec)}, {blood_str(mine)})")
        test(f"reads and writes PROJ's WKT for the legacy CRS {spec}", body)
    for spec in PSEUDO_MERCATOR:
        body = [f"check_wkt_same({blood_str(spec)}, {blood_str(text)})" for _, text in wkts(spec)]
        test(f"reads PROJ's WKT for {spec}", body)
    (ROOT / "pkg" / "crs" / "wkt_oracle_tests.blood").write_text("\n".join(lines))


if __name__ == "__main__":
    write_data()
    write_tests()
