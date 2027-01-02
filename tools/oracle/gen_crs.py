"""Generate the CRS registry data and the PROJ oracle tests for pkg/crs.

Writes two files, both checked in:

    pkg/crs/registry_data.blood   names, PROJ definitions and areas of use, from PROJ's database
    pkg/crs/oracle_tests.blood    projected test vectors, computed by PROJ through pyproj

UTM zones (EPSG:326xx, 327xx, 258xx, 269xx, 267xx, 230xx) are built in Blood, not listed here;
only their areas of use are, and sample zones get oracle vectors too.

Usage: uv run --with pyproj==3.8.0 python tools/oracle/gen_crs.py

pyproj 3.8.0 has PROJ 9.8.1. The generated files record the PROJ version they come from.
"""

import math
import pathlib

import pyproj
from pyproj import CRS, Transformer

ROOT = pathlib.Path(__file__).resolve().parents[2]

# The codes in the registry, in the order `gtx crs --list` shows them. EPSG:4979 is EPSG:4326
# with heights above the ellipsoid, which GDAL takes GeoJSON with Z to be in.
REGISTRY = [
    "OGC:CRS84", "EPSG:4326", "EPSG:4979", "EPSG:4258", "EPSG:4269", "EPSG:4171", "EPSG:4283", "EPSG:7844",
    "EPSG:4167", "EPSG:4619", "EPSG:10690",
    # Older national datums, which need a datum shift to WGS 84.
    "EPSG:4267", "EPSG:4277", "EPSG:4230", "EPSG:4314", "EPSG:4312", "EPSG:4313", "EPSG:4289", "EPSG:4149",
    "EPSG:4284", "EPSG:4301", "EPSG:4202", "EPSG:4203", "EPSG:4272", "EPSG:4618",
    "EPSG:3857", "EPSG:3395", "EPSG:4087", "EPSG:8857", "EPSG:6933",
    "EPSG:3035", "EPSG:3034", "EPSG:2154", "EPSG:3067", "EPSG:3006",
    "EPSG:27700", "EPSG:31466", "EPSG:31467", "EPSG:31468", "EPSG:31469", "EPSG:31370", "EPSG:31287",
    "EPSG:5070", "EPSG:3338", "EPSG:3978",
    "EPSG:3577", "EPSG:3112", "EPSG:7845", "EPSG:2193",
    "EPSG:3413", "EPSG:3995", "EPSG:3031", "EPSG:3976", "EPSG:6931", "EPSG:6932",
    "ESRI:54001", "ESRI:54002", "ESRI:54009", "ESRI:54030", "ESRI:54077", "ESRI:102003", "ESRI:102008",
    "ESRI:102100",
]

# Codes that only get oracle vectors (built in Blood), and PROJ strings for methods with no
# registry entry.
EXTRA_VECTORS = [
    "EPSG:32631", "EPSG:32733", "EPSG:32660", "EPSG:32701", "EPSG:25832", "EPSG:26915", "EPSG:26717",
    "EPSG:23032",
    "+proj=ortho +lat_0=40 +lon_0=-100 +R=6371000 +type=crs",
    "+proj=ortho +lat_0=90 +lon_0=0 +R=6378137 +type=crs",
    "+proj=lcc +lat_1=40 +lat_0=40 +lon_0=-97 +k_0=0.9996 +x_0=500000 +y_0=100000 +ellps=GRS80 +type=crs",
    "+proj=laea +lat_0=0 +lon_0=20 +ellps=WGS84 +type=crs",
    "+proj=stere +lat_0=90 +lon_0=0 +k=0.994 +x_0=2000000 +y_0=2000000 +datum=WGS84 +type=crs",
    "+proj=merc +lat_ts=45 +lon_0=0 +ellps=WGS84 +type=crs",
    "+proj=cea +lat_ts=0 +lon_0=0 +R=6371007.181 +type=crs",
    "+proj=eqc +lat_0=30 +lat_ts=20 +lon_0=10 +x_0=100000 +y_0=200000 +ellps=GRS80 +type=crs",
    "+proj=eqc +lat_ts=30 +R=6371000 +type=crs",
    "+proj=moll +lon_0=150 +R=6371000 +type=crs",
    "+proj=robin +lon_0=150 +R=6371000 +type=crs",
    "+proj=tmerc +lat_0=49 +lon_0=-2 +k=0.9996012717 +x_0=400000 +y_0=-100000 +ellps=airy +type=crs",
    "+proj=aea +lat_1=-18 +lat_2=-36 +lat_0=0 +lon_0=132 +ellps=GRS80 +units=km +type=crs",
]

# GroundTruth's short names for the datums, as tools/oracle/gen_datums.py knows them too.
DATUMS = {
    "World Geodetic System 1984 ensemble": "WGS84",
    "World Geodetic System 1984": "WGS84",
    "European Terrestrial Reference System 1989 ensemble": "ETRS89",
    "EUREF-FIN": "EUREF-FIN",
    "North American Datum 1983": "NAD83",
    "Reseau Geodesique Francais 1993 v1": "RGF93",
    "Geocentric Datum of Australia 1994": "GDA94",
    "Geocentric Datum of Australia 2020": "GDA2020",
    "New Zealand Geodetic Datum 2000": "NZGD2000",
    "SWEREF99": "SWEREF99",
    "North American Datum 1927": "NAD27",
    "Ordnance Survey of Great Britain 1936": "OSGB36",
    "European Datum 1950": "ED50",
    "Deutsches Hauptdreiecksnetz": "DHDN",
    "Militar-Geographische Institut": "MGI",
    "Reseau National Belge 1972": "BD72",
    "Amersfoort": "Amersfoort",
    "CH1903": "CH1903",
    "Pulkovo 1942": "Pulkovo1942",
    "Tokyo": "Tokyo",
    "Australian Geodetic Datum 1966": "AGD66",
    "Australian Geodetic Datum 1984": "AGD84",
    "New Zealand Geodetic Datum 1949": "NZGD49",
    "South American Datum 1969": "SAD69",
}

# The families of UTM zones built in Blood, by their first and last codes. Their areas of use
# are EPSG's, which are not all the zone's 6 degrees of longitude.
UTM_FAMILIES = [(32601, 32660), (32701, 32760), (25828, 25838), (26901, 26923), (26701, 26722), (23028, 23038)]


def blood_f64(x: float) -> str:
    r = repr(float(x))
    if r in ("inf", "-inf", "nan"):
        raise ValueError(r)
    mant, _, exp = r.partition("e")
    if "." not in mant:
        mant += ".0"
    return mant + ("e" + exp if exp else "")


def blood_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$") + '"'


def proj_def(crs: CRS) -> str:
    keep = [t for t in crs.to_proj4().split() if t not in ("+no_defs", "+type=crs", "+wktext")]
    return " ".join(keep)


def area(crs: CRS):
    a = crs.area_of_use
    return (a.west, a.south, a.east, a.north) if a else (-180.0, -90.0, 180.0, 90.0)


def write_registry() -> None:
    lines = [
        f"// Generated by tools/oracle/gen_crs.py from PROJ {pyproj.proj_version_str}. Do not edit.",
        "namespace gtx.crs",
        "",
        "/// The listed codes, in display order.",
        "priv fn listed_codes() -> Vec<str> {",
        "    [",
    ]
    for code in REGISTRY:
        lines.append(f"        {blood_str(code)},")
    lines += ["    ]", "}", "", "/// The registry entry for an authority code, if it is listed.",
              "priv fn listed_entry(code: str) -> Option<Entry> {"]
    first = True
    for code in REGISTRY:
        crs = CRS(code)
        g = crs.geodetic_crs
        datum = DATUMS[g.datum.name]
        w, s, e, n = area(crs)
        kw = "if" if first else "} else if"
        first = False
        lines.append(f"    {kw} code == {blood_str(code)} {{")
        lines.append(
            f"        .Some(Entry {{ code: {blood_str(code)}, name: {blood_str(crs.name)}, datum: {blood_str(datum)},"
        )
        lines.append(f"            proj: {blood_str(proj_def(crs))},")
        lines.append(
            f"            area: gtx.geom.Bbox.of({blood_f64(w)}, {blood_f64(s)}, {blood_f64(e)}, {blood_f64(n)}) }})"
        )
    lines += ["    } else {", "        .None", "    }", "}", ""]
    codes, areas = [], []
    for first, last in UTM_FAMILIES:
        for code in range(first, last + 1):
            codes.append(str(code))
            areas += [blood_f64(v) for v in area(CRS(f"EPSG:{code}"))]
    lines += [
        "/// The UTM zones built on demand, by code; `UTM_AREAS` has the area of use of each, west,",
        "/// south, east and north.",
        f"priv const UTM_CODES: [u64; {len(codes)}] = [{', '.join(codes)}]",
        f"priv const UTM_AREAS: [f64; {len(areas)}] = [{', '.join(areas)}]",
        "",
    ]
    (ROOT / "pkg" / "crs" / "registry_data.blood").write_text("\n".join(lines))


def samples(crs: CRS):
    """Lon/lat points spread over the area of use, plus the edges where a method is defined."""
    w, s, e, n = area(crs)
    if e < w:
        e += 360.0
    name = crs.to_proj4()
    pts = []
    for i in range(5):
        for j in range(4):
            lon = w + (e - w) * (0.03 + 0.94 * i / 4)
            lat = s + (n - s) * (0.03 + 0.94 * j / 3)
            if lon > 180.0:
                lon -= 360.0
            pts.append((round(lon, 6), round(lat, 6)))
    if crs.is_geographic:
        return pts
    world = (e - w) >= 359.0 and (n - s) >= 170.0
    if world and "+proj=merc" not in name and "+proj=cea" not in name and "+proj=ortho" not in name:
        pts += [(180.0, 0.0), (-180.0, 45.0), (0.0, 90.0), (0.0, -90.0), (-180.0, -89.0)]
    if "+lat_0=90" in name and "+proj=ortho" not in name:
        pts.append((0.0, 90.0))
    if "+lat_0=-90" in name:
        pts.append((0.0, -90.0))
    return pts


def vectors(spec: str):
    crs = CRS(spec)
    geo = crs.geodetic_crs
    fwd = Transformer.from_crs(geo, crs, always_xy=True)
    out = []
    for lon, lat in samples(crs):
        x, y = fwd.transform(lon, lat)
        # PROJ returns huge finite values for points it cannot project (the antipode of a polar
        # stereographic); those are not test vectors.
        if math.isfinite(x) and math.isfinite(y) and abs(x) < 1e12 and abs(y) < 1e12:
            out.append((lon, lat, x, y))
    return out


def write_tests() -> None:
    lines = [
        f"// Generated by tools/oracle/gen_crs.py from PROJ {pyproj.proj_version_str}. Do not edit.",
        "//",
        "// Each row is lon, lat, x, y: PROJ's projection of the lon/lat point on the CRS's own datum.",
        "namespace gtx.crs",
        "",
    ]
    for spec in [c for c in REGISTRY if not CRS(c).is_geographic] + EXTRA_VECTORS:
        rows = vectors(spec)
        title = spec if not spec.startswith("+") else spec.replace(" +type=crs", "")
        lines.append(f"test {blood_str('matches PROJ for ' + title)} {{")
        lines.append("    let v: Vec<f64> = [")
        for lon, lat, x, y in rows:
            lines.append(f"        {blood_f64(lon)}, {blood_f64(lat)}, {blood_f64(x)}, {blood_f64(y)},")
        lines.append("    ]")
        lines.append(f"    check_vectors({blood_str(spec.replace(' +type=crs', ''))}, v)")
        lines.append("}")
        lines.append("")
    (ROOT / "pkg" / "crs" / "oracle_tests.blood").write_text("\n".join(lines))


if __name__ == "__main__":
    write_registry()
    write_tests()
