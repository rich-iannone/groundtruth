"""Generate the datum-shift tables and their PROJ oracle tests for pkg/crs.

Writes three files, all checked in:

    pkg/crs/datum_data.blood            PROJ's transformations between the datums GroundTruth knows
    pkg/crs/datum_oracle_tests.blood    PROJ's choice among them for each pair, and points it shifted
    pkg/raster/grid_oracle_tests.blood  points shifted through the grid in tests/fixtures/grids

For every ordered pair of the datums below, the transformations come from PROJ's own search,
run twice: once with no grids (what PROJ uses when none are installed) and once with every grid
counted as available. GroundTruth repeats the rest of PROJ's choice itself: it filters the
candidates by area, sorts them, drops the ones that add nothing, and picks one per point. This
script ports that choice to Python first and checks the port against PROJ for every pair, in
PROJ's order, so a mistake in the rules fails here rather than in the Blood tests.

Usage: uv run --with pyproj==3.8.0 python tools/oracle/gen_datums.py --grids DIR

DIR holds the grid files from cdn.proj.org that the transformations use (`gtx grids fetch all`
saves the same files). The script checks the choice against PROJ with those grids installed,
one grid at a time and all together, records each grid's size and SHA-256 hash, and copies the
few small ones the tests read into tests/fixtures/grids.

pyproj 3.8.0 has PROJ 9.8.1. The generated files record the PROJ version they come from.
"""

import argparse
import collections
import ctypes as C
import functools
import glob
import hashlib
import json
import math
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile

import pyproj
import pyproj.datadir
from pyproj import Transformer

ROOT = pathlib.Path(__file__).resolve().parents[2]

# The datums GroundTruth shifts between, by their short names, with the geographic CRS each is
# looked up by. The first nine are the modern ones (aligned with WGS 84 to a meter or two); the
# rest are the older national datums that need a real shift.
DATUMS = [
    ("WGS84", 4326), ("ETRS89", 4258), ("NAD83", 4269), ("RGF93", 4171), ("GDA94", 4283), ("GDA2020", 7844),
    ("NZGD2000", 4167), ("SWEREF99", 4619), ("EUREF-FIN", 10690), ("NAD27", 4267), ("OSGB36", 4277), ("ED50", 4230), ("DHDN", 4314),
    ("Tokyo", 4301), ("AGD66", 4202), ("AGD84", 4203), ("NZGD49", 4272), ("Pulkovo1942", 4284), ("SAD69", 4618),
    ("MGI", 4312), ("BD72", 4313), ("Amersfoort", 4289), ("CH1903", 4149),
]

# Projected pairs whose choice is checked too: a projected CRS has a smaller area of use than its
# geographic one, which changes the area PROJ filters and sorts by.
PROJECTED_PAIRS = [
    ("EPSG:26717", "EPSG:4326"), ("EPSG:4326", "EPSG:26717"), ("EPSG:26917", "EPSG:26717"),
    ("EPSG:27700", "EPSG:4326"), ("EPSG:27700", "EPSG:3857"), ("EPSG:4326", "EPSG:27700"),
    ("EPSG:31467", "EPSG:25832"), ("EPSG:31468", "EPSG:4326"), ("EPSG:23032", "EPSG:32632"),
    ("EPSG:23031", "EPSG:2154"), ("EPSG:3035", "EPSG:4230"), ("EPSG:4267", "EPSG:3857"),
    ("EPSG:3857", "EPSG:4267"), ("EPSG:5070", "EPSG:4267"), ("EPSG:31370", "EPSG:4326"),
    ("EPSG:26710", "EPSG:26910"), ("EPSG:23030", "EPSG:4326"), ("EPSG:31287", "EPSG:3035"),
]

# Transformations GroundTruth leaves out: NADCON5 (+proj=gridshift with its own interpolation),
# deformation models and velocity grids. Pipelines with these steps are dropped from every list;
# the checks below then compare against PROJ's lists without them.
UNSUPPORTED_STEPS = ("+proj=gridshift", "+proj=defmodel", "+proj=deformation")

# Operations PROJ prefers per point whatever their area (coord_operation.cpp), by a name that
# holds one of these.
PRIORITY_OPS = [
    "NAD83 to NAD83(HARN) (47)", "NAD83 to NAD83(HARN) (48)", "NAD83 to NAD83(HARN) (49)",
    "NAD83 to NAD83(HARN) (50)", "GDA94 to WGS 84 (1)", "GDA2020 to WGS 84 (2)",
]

NULL_PREFIXES = ("Ballpark geocentric translation", "Ballpark geographic offset", "Null geographic offset",
                 "Null geocentric translation")

DATUMS_CODE = dict(DATUMS)

WORLD = (-180.0, -90.0, 180.0, 90.0)

# Step kinds in datum_data.blood.
STEP_CART, STEP_TRANSLATION, STEP_HELMERT_PV, STEP_HELMERT_CF, STEP_GRID = 0, 1, 2, 3, 4

# Op flags in datum_data.blood: a ballpark; an area named "- offshore", or not named; one of
# PRIORITY_OPS; a code of its own; only for legacy CRSs; the same two for the area of its steps,
# which a legacy CRS's candidate takes; steps written otherwise inside a longer operation; and a
# step that is one of PRIORITY_OPS.
FLAG_BALLPARK, FLAG_OFFSHORE, FLAG_UNKNOWN_AREA, FLAG_PRIORITY, FLAG_HAS_ID = 1, 2, 4, 8, 16
FLAG_LEGACY_ONLY, FLAG_STEP_OFFSHORE, FLAG_STEP_UNKNOWN_AREA, FLAG_LEGACY_FORM = 32, 64, 128, 256
FLAG_STEP_PRIORITY = 512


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


# ---------------------------------------------------------------------------------------------
# PROJ through its C API. pyproj has no binding for the operation factory's options, so the
# library pyproj bundles is called directly.


def find_libproj() -> str:
    base = os.path.dirname(pyproj.__file__)
    for pattern in (".dylibs/libproj*.dylib", "../pyproj.libs/libproj*.so*", ".libs/libproj*.so*"):
        hits = sorted(glob.glob(os.path.join(base, pattern)))
        if hits:
            return hits[0]
    raise SystemExit("cannot find the PROJ library inside pyproj")


LIB = C.CDLL(find_libproj())
P = C.c_void_p


def fn(name, res, *args):
    f = getattr(LIB, name)
    f.restype = res
    f.argtypes = list(args)
    return f


ctx_create = fn("proj_context_create", P)
set_paths = fn("proj_context_set_search_paths", None, P, C.c_int, C.POINTER(C.c_char_p))
set_network = fn("proj_context_set_enable_network", C.c_int, P, C.c_int)
create = fn("proj_create", P, P, C.c_char_p)
destroy = fn("proj_destroy", None, P)
fctx_create = fn("proj_create_operation_factory_context", P, P, C.c_char_p)
set_crit = fn("proj_operation_factory_context_set_spatial_criterion", None, P, P, C.c_int)
set_grid = fn("proj_operation_factory_context_set_grid_availability_use", None, P, P, C.c_int)
set_ball = fn("proj_operation_factory_context_set_allow_ballpark_transformations", None, P, P, C.c_int)
set_aoi = fn("proj_operation_factory_context_set_area_of_interest", None, P, P, C.c_double, C.c_double,
             C.c_double, C.c_double)
create_ops = fn("proj_create_operations", P, P, P, P, P)
list_count = fn("proj_list_get_count", C.c_int, P)
list_get = fn("proj_list_get", P, P, P, C.c_int)
get_name = fn("proj_get_name", C.c_char_p, P)
id_auth = fn("proj_get_id_auth_name", C.c_char_p, P, C.c_int)
accuracy = fn("proj_coordoperation_get_accuracy", C.c_double, P, P)
area_of_use = fn("proj_get_area_of_use", C.c_int, P, P, C.POINTER(C.c_double), C.POINTER(C.c_double),
                 C.POINTER(C.c_double), C.POINTER(C.c_double), C.POINTER(C.c_char_p))
grid_count = fn("proj_coordoperation_get_grid_used_count", C.c_int, P, P)
grid_used = fn("proj_coordoperation_get_grid_used", C.c_int, P, P, C.c_int, C.POINTER(C.c_char_p),
               C.POINTER(C.c_char_p), C.POINTER(C.c_char_p), C.POINTER(C.c_char_p), C.POINTER(C.c_int),
               C.POINTER(C.c_int), C.POINTER(C.c_int))
as_proj = fn("proj_as_proj_string", C.c_char_p, P, P, C.c_int, P)
ballpark = fn("proj_coordoperation_has_ballpark_transformation", C.c_int, P, P)
get_type = fn("proj_get_type", C.c_int, P)
step_count = fn("proj_concatoperation_get_step_count", C.c_int, P, P)
get_step = fn("proj_concatoperation_get_step", P, P, P, C.c_int)
log_level = fn("proj_log_level", C.c_int, P, C.c_int)
create_crs_to_crs = fn("proj_create_crs_to_crs", P, P, C.c_char_p, C.c_char_p, P)
normalize = fn("proj_normalize_for_visualization", P, P, P)
method_info = fn("proj_coordoperation_get_method_info", C.c_int, P, P, C.POINTER(C.c_char_p), C.POINTER(C.c_char_p),
                 C.POINTER(C.c_char_p))
source_crs = fn("proj_get_source_crs", P, P, P)
target_crs = fn("proj_get_target_crs", P, P, P)
get_ellipsoid = fn("proj_get_ellipsoid", P, P, P)
ellipsoid_parameters = fn("proj_ellipsoid_get_parameters", C.c_int, P, P, C.POINTER(C.c_double),
                          C.POINTER(C.c_double), C.POINTER(C.c_int), C.POINTER(C.c_double))


class Coord(C.Structure):
    _fields_ = [("x", C.c_double), ("y", C.c_double), ("z", C.c_double), ("t", C.c_double)]


trans = fn("proj_trans", Coord, P, C.c_int, Coord)
PJ_FWD = 1

PJ_TYPE_CONVERSION, PJ_TYPE_CONCATENATED = 21, 23
GRID_DISCARD, GRID_KNOWN = 1, 3


def context(extra_dirs=()):
    """A PROJ context that reads grids only from `extra_dirs`, with the network off."""
    ctx = ctx_create()
    dirs = [str(d).encode() for d in extra_dirs] + [pyproj.datadir.get_data_dir().encode()]
    arr = (C.c_char_p * len(dirs))(*dirs)
    set_paths(ctx, len(dirs), arr)
    set_network(ctx, 0)
    log_level(ctx, 0)
    return ctx


def flat_steps(ctx, op):
    """The operation's steps, with nested concatenations flattened."""
    if get_type(op) != PJ_TYPE_CONCATENATED:
        return [op]
    out = []
    for k in range(step_count(ctx, op)):
        out += flat_steps(ctx, get_step(ctx, op, k))
    return out


def operations(ctx, a: str, b: str, use: int, aoi=None):
    """PROJ's list of operations from `a` to `b`, as crs_to_crs asks for it."""
    A = create(ctx, a.encode())
    B = create(ctx, b.encode())
    f = fctx_create(ctx, None)
    set_ball(ctx, f, 1)
    set_crit(ctx, f, 1)  # PROJ_SPATIAL_CRITERION_PARTIAL_INTERSECTION
    set_grid(ctx, f, use)
    if aoi:
        set_aoi(ctx, f, *aoi)
    lst = create_ops(ctx, A, B, f)
    out = []
    for i in range(list_count(lst)):
        op = list_get(ctx, lst, i)
        w, s, e, n = C.c_double(), C.c_double(), C.c_double(), C.c_double()
        an = C.c_char_p()
        has_area = area_of_use(ctx, op, C.byref(w), C.byref(s), C.byref(e), C.byref(n), C.byref(an))
        grids = []
        for g in range(grid_count(ctx, op)):
            sn, fn_, pk, url = C.c_char_p(), C.c_char_p(), C.c_char_p(), C.c_char_p()
            dd, ol, av = C.c_int(), C.c_int(), C.c_int()
            grid_used(ctx, op, g, C.byref(sn), C.byref(fn_), C.byref(pk), C.byref(url), C.byref(dd), C.byref(ol),
                      C.byref(av))
            grids.append(sn.value.decode())
        t = get_type(op)
        steps = flat_steps(ctx, op)
        nsteps = step_count(ctx, op) if t == PJ_TYPE_CONCATENATED else 1
        tsteps = sum(1 for st in steps if get_type(st) != PJ_TYPE_CONVERSION) if t == PJ_TYPE_CONCATENATED else 1
        signature = [get_name(st).decode() for st in steps if get_type(st) != PJ_TYPE_CONVERSION]
        step_areas = [area_of(ctx, st) for st in steps if get_type(st) != PJ_TYPE_CONVERSION]
        step_raws = [step_raw(ctx, st) for st in steps if get_type(st) != PJ_TYPE_CONVERSION]
        step_accs = [accuracy(ctx, st) for st in steps if get_type(st) != PJ_TYPE_CONVERSION]
        ps = as_proj(ctx, op, 0, None)
        out.append(dict(
            name=get_name(op).decode(), has_id=bool(id_auth(op, 0)), acc=accuracy(ctx, op),
            area=(w.value, s.value, e.value, n.value) if has_area else None, area_name=(an.value or b"").decode(),
            grids=grids, ball=bool(ballpark(ctx, op)), steps=nsteps, tsteps=tsteps, signature=signature,
            step_areas=step_areas, step_raws=step_raws, step_accs=step_accs, proj=(ps or b"").decode(), pj=normalize(ctx, op),
        ))
    destroy(A)
    destroy(B)
    return out


def area_of(ctx, obj):
    """An object's area of use and its description, or (None, "")."""
    w, s, e, n = C.c_double(), C.c_double(), C.c_double(), C.c_double()
    an = C.c_char_p()
    if not area_of_use(ctx, obj, C.byref(w), C.byref(s), C.byref(e), C.byref(n), C.byref(an)):
        return (None, "")
    return ((w.value, s.value, e.value, n.value), (an.value or b"").decode())


# The methods of the null transformations PROJ writes as nothing at all: a trip through
# geocentric coordinates with no shift between GRS80 and WGS 84, or a geographic offset of zero.
NULL_METHODS = {"Geocentric translations (geog2D domain)": True, "Position Vector transformation (geog2D domain)": True,
                "Coordinate Frame rotation (geog2D domain)": True, "Geographic2D offsets": False,
                "Geographic3D offsets": False}


def step_raw(ctx, st):
    """A step as PROJ writes it inside a longer operation, before the simplification that can
    leave a null transformation nothing: GroundTruth's steps, or None for a step that is not
    latitude first on both sides (a PROJ string's leg)."""
    ps = (as_proj(ctx, st, 0, None) or b"").decode()
    # PROJ writes no string for some steps, and GroundTruth has no prime meridians but Greenwich.
    if not ps or any(u in ps for u in UNSUPPORTED_STEPS + ("+t_epoch=", "+pm=")):
        return None
    tokens = [] if ps == "+proj=axisswap +order=2,1" else parse_tokens(ps)
    if tokens:
        # A side that is longitude first has no axis swap; next to it is the step that swaps.
        swap_in, swap_out = tokens[:1] == [("axisswap",)], tokens[-1:] == [("axisswap",)]
        if (tokens[swap_in:swap_in + 1] != [("uc", "deg", "rad")] or any(t[0] == "longlat" for t in tokens)
                or any(t[0] == "grid" and (len(t[2]) > 1 or t[2][0].startswith("@")) for t in tokens)):
            return None
        return tokens_to_steps(frame_body(tokens, swap_in, swap_out))
    m = C.c_char_p()
    method_info(ctx, st, C.byref(m), None, None)
    method = m.value.decode().removeprefix("Inverse of ")
    if method not in NULL_METHODS:
        return None
    if not NULL_METHODS[method]:
        return []
    return [(STEP_CART, False, crs_ellipsoid(ctx, source_crs(ctx, st))),
            (STEP_CART, True, crs_ellipsoid(ctx, target_crs(ctx, st)))]


def crs_ellipsoid(ctx, crs):
    a, b, rf = C.c_double(), C.c_double(), C.c_double()
    computed = C.c_int()
    ellipsoid_parameters(ctx, get_ellipsoid(ctx, crs), C.byref(a), C.byref(b), C.byref(computed), C.byref(rf))
    e = identify_ellipsoid(a.value, rf.value)
    assert isinstance(e, str), e
    return e


def crs_area(ctx, code: str):
    c = create(ctx, code.encode())
    w, s, e, n = C.c_double(), C.c_double(), C.c_double(), C.c_double()
    an = C.c_char_p()
    ok = area_of_use(ctx, c, C.byref(w), C.byref(s), C.byref(e), C.byref(n), C.byref(an))
    destroy(c)
    return (w.value, s.value, e.value, n.value) if ok else None


def supported(op) -> bool:
    return not any(s in op["proj"] for s in UNSUPPORTED_STEPS)


# ---------------------------------------------------------------------------------------------
# PROJ's choice, ported from coordinateoperationfactory.cpp (FilterResults) and metadata.cpp
# (GeographicBoundingBox). Boxes are (west, south, east, north) tuples; None is no extent.


def make_box(w, s, e, n):
    """GeographicBoundingBox::create, which widens a box reduced to a line by one ulp."""
    if w == e:
        if w > -180.0:
            w = math.nextafter(w, -math.inf)
        if e < 180.0:
            e = math.nextafter(e, math.inf)
    if s == n:
        if s > -90.0:
            s = math.nextafter(s, -math.inf)
        if n < 90.0:
            n = math.nextafter(n, math.inf)
    return (w, s, e, n)


def box_contains(a, b) -> bool:
    W, S, E, N = a
    oW, oS, oE, oN = b
    if not (S <= oS and N >= oN):
        return False
    if W == -180.0 and E == 180.0:
        return oW != oE
    if oW == -180.0 and oE == 180.0:
        return False
    if W < E:
        return oW < oE and W <= oW and E >= oE
    if oW < oE:
        return oW >= W or oE <= E
    return W <= oW and E >= oE


def box_intersects(a, b) -> bool:
    W, S, E, N = a
    oW, oS, oE, oN = b
    if N < oS or S > oN:
        return False
    if W == -180.0 and E == 180.0 and oW > oE:
        return True
    if oW == -180.0 and oE == 180.0 and W > E:
        return True
    if W <= E:
        if oW <= oE:
            return max(W, oW) < min(E, oE)
        if oW > 180.0 or oE < -180.0:
            return False
        return box_intersects(a, (oW, oS, 180.0, oN)) or box_intersects(a, (-180.0, oS, oE, oN))
    if oW <= oE:
        return box_intersects(b, a)
    return True


def box_intersection_raw(a, b):
    W, S, E, N = a
    oW, oS, oE, oN = b
    if N < oS or S > oN:
        return None
    if W == -180.0 and E == 180.0 and oW > oE:
        return (oW, max(S, oS), oE, min(N, oN))
    if oW == -180.0 and oE == 180.0 and W > E:
        return (W, max(S, oS), E, min(N, oN))
    if W <= E:
        if oW <= oE:
            rw, re = max(W, oW), min(E, oE)
            return (rw, max(S, oS), re, min(N, oN)) if rw < re else None
        if oW > 180.0 or oE < -180.0:
            return None
        i1 = box_intersection_raw(a, (oW, oS, 180.0, oN))
        i2 = box_intersection_raw(a, (-180.0, oS, oE, oN))
        if i1 is None:
            return i2
        if i2 is None:
            return i1
        return i1 if i1[2] - i1[0] > i2[2] - i2[0] else i2
    if oW <= oE:
        return box_intersection_raw(b, a)
    return (max(W, oW), max(S, oS), min(E, oE), min(N, oN))


def extent_intersection(a, b):
    """Extent::intersection: the other box when one holds the other, else their overlap."""
    if box_contains(a, b):
        return b
    if box_contains(b, a):
        return a
    r = box_intersection_raw(a, b)
    return make_box(*r) if r else None


def fold_areas(areas):
    """A concatenation's area and its description from its steps' (oputils.cpp, getExtent): each
    step's area intersected into the ones before it, skipping steps with none. An intersection
    that is neither box has no description."""
    res = None
    for box, name in areas:
        if box is None:
            continue
        if res is None:
            res = (box, name)
        elif box_contains(res[0], box):
            res = (box, name)
        elif not box_contains(box, res[0]):
            r = box_intersection_raw(res[0], box)
            assert r, areas
            res = (make_box(*r), "")
    return res or (None, "")


def pseudo_area(b) -> float:
    if b is None:
        return 0.0
    w, s, e, n = b
    if w > e:
        e += 360.0
    # Angle::getSIValue multiplies by the constant pi / 180.
    return (e - w) * (math.sin(n * (math.pi / 180.0)) - math.sin(s * (math.pi / 180.0)))


def is_null(name: str) -> bool:
    return " + " not in name and name.startswith(NULL_PREFIXES)


def proj_step_count(s: str) -> int:
    if "+proj=xyzgridshift" in s:
        return 0
    n = s.count("+step")
    return n if n else 1


def similar_ballpark(name: str):
    """For "Ballpark geographic offset from X to Y": whether X and Y start alike."""
    tag = "Ballpark geographic offset from "
    pos = name.find(tag)
    if pos < 0:
        return None
    pos2 = name.find(" to ", pos)
    if pos2 < 0:
        return None
    pos3 = name.find(" + ", pos2)
    frm = name[pos + len(tag):pos2]
    to = name[pos2 + 4:] if pos3 < 0 else name[pos2 + 4:pos3]
    return frm.startswith(to) or to.startswith(frm)


def choose(pool, aoi):
    """FilterResults(...).andSort() for PARTIAL_INTERSECTION, ballpark allowed, no accuracy wanted.

    `aoi` is the area of interest crs_to_crs gets from the CRS extents (the smaller one). The
    names in a pool differ, which makes the sort's order total, as GroundTruth's sort needs."""
    assert len({op["name"] for op in pool}) == len(pool), names(pool)
    res = []
    has_contains_no_grid = False
    only_ballpark = True
    nonball_without_ext = False
    nonball_with_ext = False
    for op in pool:
        if aoi is not None:
            ext = op["area"]
            if ext is None:
                if not op["ball"]:
                    nonball_without_ext = True
                continue
            if not op["ball"]:
                nonball_with_ext = True
            if not has_contains_no_grid and box_contains(ext, aoi) and not op["ball"] and not op["grids"]:
                has_contains_no_grid = True
            if not box_intersects(ext, aoi):
                continue
        if not op["ball"]:
            only_ballpark = False
        res.append(op)
    if (not res and not nonball_with_ext) or (only_ballpark and nonball_without_ext):
        res += list(pool)

    def chars(op):
        ext = op["area"]
        if ext is None:
            area = 0.0
        elif aoi is not None:
            area = pseudo_area(extent_intersection(ext, aoi))
        else:
            area = pseudo_area(ext)
        return dict(area=area, acc=op["acc"], approx=op["ball"], null=is_null(op["name"]), grids=bool(op["grids"]),
                    steps=op["steps"], psteps=op.get("psteps", proj_step_count(op["proj"])), name=op["name"])

    def before(a, b) -> bool:
        if not a["approx"] and b["approx"]:
            return True
        if a["approx"] and not b["approx"]:
            return False
        if not a["null"] and b["null"]:
            return True
        if a["null"] and not b["null"]:
            return False
        ea, eb = a["acc"], b["acc"]
        if ea >= 0 and eb < 0:
            return True
        if eb >= 0 and ea < 0:
            return False
        if ea < 0 and eb < 0:
            if a["grids"] and not b["grids"]:
                return True
            if not a["grids"] and b["grids"]:
                return False
        if a["area"] > 0:
            if a["area"] > b["area"]:
                return True
            if a["area"] < b["area"]:
                return False
        elif b["area"] > 0:
            return False
        if ea >= 0 and ea < eb:
            return True
        if eb >= 0 and eb < ea:
            return False
        if ea >= 0 and ea == eb:
            if not a["grids"] and b["grids"]:
                return True
            if a["grids"] and not b["grids"]:
                return False
        if a["steps"] < b["steps"]:
            return True
        if b["steps"] < a["steps"]:
            return False
        if a["psteps"] != 0 and b["psteps"] != 0:
            if a["psteps"] < b["psteps"]:
                return True
            if b["psteps"] < a["psteps"]:
                return False
        sa, sb = similar_ballpark(a["name"]), similar_ballpark(b["name"])
        if sa is not None and sb is not None:
            if sa and not sb:
                return True
            if not sa and sb:
                return False
        la, lb = len(a["name"].encode()), len(b["name"].encode())
        if la < lb:
            return True
        if lb < la:
            return False
        return a["name"].encode() > b["name"].encode()

    cs = {id(op): chars(op) for op in res}

    def cmp(x, y):
        if before(cs[id(x)], cs[id(y)]):
            return -1
        if before(cs[id(y)], cs[id(x)]):
            return 1
        return 0

    res.sort(key=functools.cmp_to_key(cmp))

    def drop_synthetic_null(r):
        if has_contains_no_grid and len(r) > 1 and (r[-1]["ball"] or is_null(r[-1]["name"])):
            return r[:-1]
        return r

    res = drop_synthetic_null(res)
    kept = []
    last = None
    for op in res:
        cur_acc = op["acc"]
        cur_steps = 1 if op["has_id"] else op["tsteps"]
        if last is None:
            kept.append(op)
        else:
            if last[0]["name"] == op["name"]:
                continue
            le = last[1]
            ce = op["area"]
            same = (ce is None and le is None) or (ce is not None and le is not None and box_contains(ce, le)
                                                   and box_contains(le, ce))
            la = last[2]
            if ((cur_acc >= la and la >= 0) or (cur_acc < 0 and la >= 0)) and same and cur_steps > last[3]:
                continue
            kept.append(op)
        last = (op, op["area"], cur_acc, cur_steps)
    res = kept
    seen = set()
    kept = []
    for op in res:
        key = (op["proj"], op["area"])
        if key in seen:
            continue
        seen.add(key)
        kept.append(op)
    return drop_synthetic_null(kept)


def smallest_aoi(a, b):
    if a is not None and b is not None:
        return a if pseudo_area(a) < pseudo_area(b) else b
    return a if a is not None else b


def pool_for(k_ops, n_ops, available):
    """The candidates PROJ searches when only the grids in `available` are installed.

    With a direct transformation through an installed grid, PROJ takes the direct ones and does
    not look through other datums; otherwise it searches as with no grids at all."""
    kg = [op for op in k_ops if all(g in available for g in op["grids"])]
    if any(op["grids"] for op in kg):
        return kg
    return n_ops


# ---------------------------------------------------------------------------------------------
# PROJ's choice per point, ported from crs_to_crs.cpp (the alternatives and the boxes they are
# picked by) and trans.cpp (proj_trans). Points are in the source CRS's units, x first, the way
# GroundTruth and PROJ after proj_normalize_for_visualization take them.

DBL_MAX = sys.float_info.max
N_STEPS = 20


def lonlat_to(code: str):
    """The transformation from the CRS's own lon/lat to it, or None for a geographic CRS (to
    which it is an exact axis swap)."""
    crs = pyproj.CRS(code)
    if crs.is_geographic:
        return None
    return Transformer.from_crs(crs.geodetic_crs, crs, always_xy=True)


def reproject_bbox(to, w, s, e, n):
    if (w, s, e, n) == WORLD:
        return (-DBL_MAX, -DBL_MAX, DBL_MAX, DBL_MAX)
    step_lon = (e - w) / N_STEPS
    step_lat = (n - s) / N_STEPS
    xs, ys = [], []
    for j in range(N_STEPS + 1):
        x = w + j * step_lon
        y = s + j * step_lat
        xs += [x, x, w, e]
        ys += [s, n, y, y]
    if to is not None:
        xs, ys = to.transform(xs, ys)
    box = [DBL_MAX, DBL_MAX, -DBL_MAX, -DBL_MAX]
    for x, y in zip(xs, ys):
        if x != math.inf and y != math.inf:
            box = [min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)]
    return tuple(box)


def alternatives(ops, src_to, dst_to):
    """The operations crs_to_crs keeps, each with the box of source coordinates it is picked
    for; a single one when only one is kept, which proj_trans then applies everywhere."""
    alts = []
    for i, op in enumerate(ops):
        w, s, e, n = op["area"] or WORLD
        parts = [(w, s, e, n)] if w <= e else [(w, s, 180.0, n), (-180.0, s, e, n)]
        for part in parts:
            rw, rs, re, rn = (v / 180 * math.pi for v in part)
            if rw > re:
                re += 2 * math.pi
            src = reproject_bbox(src_to, *part)
            dst = reproject_bbox(dst_to, *part)
            if src[0] <= src[2] and dst[0] <= dst[2]:
                alts.append(dict(
                    op=i, src=src, acc=op["acc"], pseudo=(re - rw) * (math.sin(rn) - math.sin(rs)),
                    offshore="- offshore" in op["area_name"], unknown=op["area_name"] in ("", "unknown"),
                    priority=op["priority"] if "priority" in op else is_priority(op["name"]), grids=bool(op["grids"]),
                ))
    if not alts:
        raise SystemExit("crs_to_crs would keep no operation")
    return alts


def is_priority(name: str) -> bool:
    return any(p in name for p in PRIORITY_OPS)


def flat_acc(op) -> float:
    """The accuracy PROJ gives an operation inside a longer one: the sum of its steps', written
    to 15 digits and read back (ConcatenatedOperation::createComputeMetadata), or -1 if a step
    has none."""
    if any(a < 0 for a in op["step_accs"]):
        return -1.0
    return float("%.15g" % sum(op["step_accs"]))


def flat_view(op):
    """An operation as PROJ keeps it inside a longer one, which it makes whenever a CRS is not a
    geographic CRS from its database (a projected CRS, or one read from a PROJ string, whose axes
    come in the other order): the accuracy, area and area name of its steps, and a priority by
    their names."""
    step_area, step_name = fold_areas(op["step_areas"])
    return dict(op, acc=flat_acc(op), area=step_area, area_name=step_name, priority=is_priority(long_name(op)))


def check_flat(label, ops, own):
    """PROJ's operations inside longer ones against the flat view of the pool's (`own`, by PROJ's
    operation): the number that differ."""
    bad = 0
    for op in ops:
        g = own(op)
        if g is None:
            continue
        v = flat_view(g)
        got = (v["acc"], v["area"], v["area_name"], v["priority"])
        want = (op["acc"], op["area"], op["area_name"], is_priority(op["name"]))
        if got != want:
            bad += 1
            if bad <= 3:
                print(f"  {label}: {op['name']}\n    PROJ {want}\n    port {got}")
    return bad


def normalize_longitude(x: float) -> float:
    if x > 180.0:
        x -= 360.0
        if x > 180.0:
            x = math.fmod(x + 180.0, 360.0) - 180.0
    elif x < -180.0:
        x += 360.0
        if x < -180.0:
            x = math.fmod(x + 180.0, 360.0) - 180.0
    return x


def suggested(alts, excluded, x, y, src_geographic) -> int:
    best, best_acc = -1, DBL_MAX
    for i, a in enumerate(alts):
        if i in excluded:
            continue
        minx, miny, maxx, maxy = a["src"]
        ok = minx <= x <= maxx and miny <= y <= maxy
        if not ok and src_geographic and miny <= y <= maxy:
            ok = minx <= normalize_longitude(x) <= maxx
        if not ok:
            continue
        b = alts[best] if best >= 0 else None
        if best < 0 or (((a["acc"] >= 0 and a["acc"] < best_acc)
                         or (a["acc"] == best_acc and a["pseudo"] < b["pseudo"]
                             and not (a["unknown"] and not b["unknown"]) and not b["priority"]))
                        and not a["offshore"]):
            best, best_acc = i, a["acc"]
    return best


def apply_op(op, x, y):
    r = trans(op["pj"], PJ_FWD, Coord(x, y, 0.0, math.inf))
    return None if r.x == math.inf else (r.x, r.y)


def emulate(ops, alts, x, y, src_geographic, run=apply_op):
    """proj_trans for one point: the operation it picks (an index into `ops`) and the result,
    with `run` applying an operation."""
    if len(alts) == 1:
        i = alts[0]["op"]
        return i, run(ops[i], x, y)
    excluded = []
    for _ in range(3):
        best = suggested(alts, excluded, x, y, src_geographic)
        if best < 0:
            break
        got = run(ops[alts[best]["op"]], x, y)
        if got is not None:
            return alts[best]["op"], got
        excluded.append(best)
    for a in alts:
        if not a["grids"]:
            return a["op"], run(ops[a["op"]], x, y)
    return -1, None


def proj_transform(ctx, a: str, b: str, pts):
    """What PROJ itself gives: proj_create_crs_to_crs with x first, as pyproj's always_xy."""
    t = create_crs_to_crs(ctx, a.encode(), b.encode(), None)
    tn = normalize(ctx, t)
    out = []
    for x, y in pts:
        r = trans(tn, PJ_FWD, Coord(x, y, 0.0, math.inf))
        out.append(None if r.x == math.inf else (r.x, r.y))
    destroy(tn)
    destroy(t)
    return out


def sample_points(aoi, alts_areas, to):
    """Points to check a pair at: a 3 by 3 grid over the area of interest, the middle of each
    operation's area, and a point outside all of them; in the source CRS's coordinates."""
    w, s, e, n = aoi
    if w > e:
        e += 360.0
    pts = []
    for i in range(3):
        for j in range(3):
            lon = w + (e - w) * (i + 0.5) / 3
            pts.append((lon - 360.0 if lon > 180.0 else lon, s + (n - s) * (j + 0.5) / 3))
    for area in alts_areas:
        aw, as_, ae, an = area
        if aw > ae:
            ae += 360.0
        lon = (aw + ae) / 2
        pts.append((lon - 360.0 if lon > 180.0 else lon, (as_ + an) / 2))
    cx, cy = pts[4]
    pts.append((cx - 180.0 if cx > 0 else cx + 180.0, -cy))
    pts = [(round(x, 6), round(y, 6)) for x, y in dict.fromkeys(pts)]
    if to is None:
        return pts
    xs, ys = to.transform([p[0] for p in pts], [p[1] for p in pts])
    return [(x, y) for x, y in zip(xs, ys) if math.isfinite(x) and math.isfinite(y)]


def check_points(ctx, a, b, ops, aoi):
    """PROJ's crs_to_crs against the port's choice per point, at the sample points."""
    src_to, dst_to = lonlat_to(a), lonlat_to(b)
    alts = alternatives(ops, src_to, dst_to)
    areas = [op["area"] for op in ops if op["area"] is not None and op["area"] != WORLD]
    pts = sample_points(aoi, areas, src_to)
    want = proj_transform(ctx, a, b, pts)
    geographic = src_to is None
    bad = 0
    rows = []
    for (x, y), w in zip(pts, want):
        i, got = emulate(ops, alts, x, y, geographic)
        same = (got is None and w is None) or (got is not None and w is not None and got == w)
        if not same:
            bad += 1
            if bad <= 3:
                print(f"  {a} -> {b} at {x}, {y}: PROJ {w}, port {got} ({ops[i]['name'] if i >= 0 else 'none'})")
        rows.append((x, y, w, ops[i]["name"] if i >= 0 else None))
    return bad, rows


# ---------------------------------------------------------------------------------------------
# The steps, as GroundTruth runs them. PROJ writes each transformation here as one pipeline:
# longitude/latitude degrees to radians, groups of steps, and back. A group is a grid shift, or a
# trip through geocentric coordinates (cart, one or more Helmert transformations, cart back)
# between a push and a pop of the height, which keeps the height out of the shift. GroundTruth
# stores the groups' steps, and this script checks its reading of every step against PROJ at
# points over the operation's area.

DEG_TO_RAD = 0.017453292519943296
ARCSEC_TO_RAD = DEG_TO_RAD / 3600.0
ELLPS = pyproj.get_ellps_map()
FRAME_HEAD = ["+proj=axisswap +order=2,1", "+proj=unitconvert +xy_in=deg +xy_out=rad"]
FRAME_TAIL = ["+proj=unitconvert +xy_in=rad +xy_out=deg", "+proj=axisswap +order=2,1"]
HELMERT_KEYS = {"x", "y", "z", "rx", "ry", "rz", "s", "convention"}

# The ellipsoids GroundTruth knows by name, in the order of PROJ's list (ellps.cpp), which is the
# order PROJ looks a CRS's ellipsoid up in when it writes a pipeline.
ELL_NAMES = ["GRS80", "airy", "aust_SA", "bessel", "clrk66", "intl", "krass", "WGS84", "sphere"]


def ellipsoid_params(e):
    """a, es, f, e2s and ra, as ell_set.cpp and pj_calc_ellipsoid_params compute them, for a
    name in ELLPS or an (a, rf) pair (rf 0 for a sphere)."""
    if isinstance(e, str):
        d = ELLPS[e]
        a = d["a"]
        f = 1 / d["rf"] if "rf" in d else (a - d["b"]) / a
    else:
        a, rf = e
        f = 1 / rf if rf else 0.0
    es = 2 * f - f * f
    e2 = math.tan(math.asin(math.sqrt(es)))
    return (a, es, f, e2 * e2, 1.0 / a)


def identify_ellipsoid(a: float, rf: float):
    """The name PROJ writes for an ellipsoid given by its numbers (datum.cpp,
    lookForProjWellKnownEllps), among the ones GroundTruth knows, or (a, rf)."""
    b = a if rf == 0 else a * (1 - 1 / rf)
    for name in ELL_NAMES:
        d = ELLPS[name]
        if abs(a - d["a"]) < 1e-10 * d["a"]:
            if "b" in d:
                if abs(b - d["b"]) < 1e-10 * d["b"]:
                    return name
            elif abs(rf - d["rf"]) < 1e-10 * d["rf"]:
                return name
    return (a, rf)


def step_fields(text: str):
    toks = text.split()
    inv = "+inv" in toks
    kv = {}
    for t in toks:
        if t == "+inv":
            continue
        assert t.startswith("+"), text
        k, _, v = t[1:].partition("=")
        assert k not in kv, text
        kv[k] = v
    return inv, kv.pop("proj"), kv


def helmert_step(inv: bool, kv: dict):
    """A Helmert step as helmert.cpp sets it up, with the rotations from arc-seconds to radians:
    a translation when it has only +x, +y and +z (never inverted: PROJ negates it instead)."""
    t = [float(kv.get(k, "0")) for k in ("x", "y", "z")]
    if set(kv) == {"x", "y", "z"}:
        assert not inv, kv
        return (STEP_TRANSLATION, False, tuple(t) + (0.0,) * 4)
    assert set(kv) == HELMERT_KEYS, kv
    r = [float(kv[k]) for k in ("rx", "ry", "rz")]
    conv = kv["convention"]
    assert conv in ("position_vector", "coordinate_frame"), kv
    kind = STEP_HELMERT_CF if conv == "coordinate_frame" else STEP_HELMERT_PV
    return (kind, inv, tuple(t) + tuple(v * ARCSEC_TO_RAD for v in r) + (float(kv["s"]),))


def cart_ellipsoid(kv: dict):
    """A cart step's ellipsoid: a name in ELL_NAMES, or an (a, rf) pair, rf 0 for a sphere."""
    if set(kv) == {"ellps"}:
        assert kv["ellps"] in ELL_NAMES, kv
        return kv["ellps"]
    if set(kv) == {"R"}:
        return (float(kv["R"]), 0.0)
    assert set(kv) == {"a", "rf"}, kv
    return (float(kv["a"]), float(kv["rf"]))


def parse_tokens(proj: str):
    """A pipeline PROJ wrote as the tokens below. Fails on anything outside them."""
    if proj == "+proj=noop":
        return []
    parts = proj.split(" +step ")
    assert parts[0] == "+proj=pipeline", proj
    out = []
    for text in parts[1:]:
        if text == "+proj=axisswap +order=2,1":
            out.append(("axisswap",))
        elif text == "+proj=unitconvert +xy_in=deg +xy_out=rad":
            out.append(("uc", "deg", "rad"))
        elif text == "+proj=unitconvert +xy_in=rad +xy_out=deg":
            out.append(("uc", "rad", "deg"))
        elif text == "+proj=push +v_3":
            out.append(("push",))
        elif text == "+proj=pop +v_3":
            out.append(("pop",))
        else:
            inv, name, kv = step_fields(text)
            if name in ("cart", "longlat"):
                out.append((name, inv, cart_ellipsoid(kv)))
            elif name == "hgridshift":
                assert set(kv) == {"grids"}, proj
                out.append(("grid", inv, tuple(kv["grids"].split(","))))
            else:
                assert name == "helmert", proj
                kind, hinv, v = helmert_step(inv, kv)
                conv = {STEP_TRANSLATION: "", STEP_HELMERT_PV: "position_vector", STEP_HELMERT_CF: "coordinate_frame"}
                out.append(("helmert", hinv, 3 if kind == STEP_TRANSLATION else 8, v, conv[kind]))
    return out


def tokens_to_steps(tokens):
    """The steps between a pipeline's unit conversions: grid shifts, and trips through
    geocentric coordinates (push, cart, Helmert steps, cart back, pop) with any number of
    Helmert steps, none for a change of ellipsoid alone."""
    out = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t[0] == "grid":
            assert len(t[2]) == 1 and not t[2][0].startswith("@"), tokens
            out.append((STEP_GRID, t[1], t[2][0]))
            i += 1
            continue
        assert t == ("push",) and tokens[i + 1][0] == "cart" and not tokens[i + 1][1], tokens
        assert tokens[i + 1][2] in ELL_NAMES, tokens
        out.append((STEP_CART, False, tokens[i + 1][2]))
        i += 2
        while tokens[i][0] == "helmert":
            _, inv, keys, v, conv = tokens[i]
            if keys == 3:
                assert not inv, tokens
                out.append((STEP_TRANSLATION, False, v))
            else:
                out.append((STEP_HELMERT_PV if conv == "position_vector" else STEP_HELMERT_CF, inv, v))
            i += 1
        t = tokens[i]
        assert t[0] == "cart" and t[1] and t[2] in ELL_NAMES and tokens[i + 1] == ("pop",), tokens
        out.append((STEP_CART, True, t[2]))
        i += 2
    return out


def frame_body(tokens, swap_in=True, swap_out=True):
    """The tokens between the frame op_tokens puts around an operation's steps."""
    head = ([("axisswap",)] if swap_in else []) + [("uc", "deg", "rad")]
    tail = [("uc", "rad", "deg")] + ([("axisswap",)] if swap_out else [])
    assert tokens[:len(head)] == head and tokens[len(tokens) - len(tail):] == tail, tokens
    return tokens[len(head):len(tokens) - len(tail)]


def parse_steps(proj: str):
    """An operation's pipeline as GroundTruth's steps, (kind, inverse, value) each: the
    ellipsoid's name for a cart step, the grid's file name for a grid step, and the seven
    numbers of a Helmert step. Fails on anything outside the grammar above."""
    tokens = parse_tokens(proj)
    if not tokens:
        return []
    out = tokens_to_steps(frame_body(tokens))
    # PROJ's simplification leaves no trip without a Helmert step.
    assert out and all(inv or k != STEP_CART or out[i + 1][0] != STEP_CART for i, (k, inv, _) in enumerate(out)), proj
    return out


# A pipeline as GroundTruth builds and runs it is a list of tokens:
#
#     ("uc", "deg", "rad")   ("uc", "rad", "deg")   ("axisswap",)   ("push",)   ("pop",)
#     ("cart", inverse, ellipsoid)        a name in ELL_NAMES, or an (a, rf) pair
#     ("helmert", inverse, keys, values, convention)
#     ("grid", inverse, grids)            the names as given, "@" for an optional one
#     ("longlat", inverse, ellipsoid)     which only checks the point and wraps its longitude
#
# `keys` is 3 for a translation (+x +y +z) and 8 for a Helmert step with rotations, scale and
# a convention, which PROJ keeps even when they are zero. `values` are the seven numbers with
# the rotations in radians.


def op_tokens(steps, swap_in=True, swap_out=True):
    """An operation's steps as the pipeline PROJ writes for it: latitude first on both sides
    unless told otherwise. With no steps it is at most an axis swap."""
    if not steps:
        return [("axisswap",)] if swap_in != swap_out else []
    t = ([("axisswap",)] if swap_in else []) + [("uc", "deg", "rad")]
    for kind, inv, v in steps:
        if kind == STEP_CART and not inv:
            t += [("push",), ("cart", False, v)]
        elif kind == STEP_CART:
            t += [("cart", True, v), ("pop",)]
        elif kind == STEP_GRID:
            t += [("grid", inv, (v,))]
        elif kind == STEP_TRANSLATION:
            t += [("helmert", inv, 3, v, "")]
        else:
            t += [("helmert", inv, 8, v, "position_vector" if kind == STEP_HELMERT_PV else "coordinate_frame")]
    return t + [("uc", "rad", "deg")] + ([("axisswap",)] if swap_out else [])


def is_uc(t) -> bool:
    return t[0] == "uc"


def proj_round(x: float) -> float:
    """A number as PROJ writes it into a pipeline it simplifies (internal::toString): 15
    significant digits, or 14 where 15 show a run of nines."""
    t = f"{x:.15g}"
    if "9999999999" in t:
        t = f"{x:.14g}"
    return float(t)


def optimize(tokens):
    """PROJ's simplification of a pipeline (io.cpp, PROJStringFormatter::toString), for the
    steps here: zero Helmert steps go, and neighbors that undo each other are removed or merged,
    scanning back a step after each change."""
    s = [t for t in tokens if not (t[0] == "helmert" and all(v == 0.0 for v in t[3][:3])
                                   and (t[2] == 3 or all(v == 0.0 for v in t[3][3:])))]
    # A longlat step with only an ellipsoid's name does nothing inside a pipeline.
    s = [t for k, t in enumerate(s) if not (t[0] == "longlat" and isinstance(t[2], str) and 0 < k < len(s) - 1)]

    def drop_pair(i):
        del s[i - 1:i + 1]
        j = i - 1
        if j != 0:
            j -= 1
        if j == 0 and s:
            j = 1
        return j

    i = 1
    while i < len(s):
        prev, cur = s[i - 1], s[i]
        nxt = s[i + 1] if i + 1 < len(s) else None
        if (cur[0], prev[0]) in (("pop", "push"), ("push", "pop")):
            i = drop_pair(i)
        elif is_uc(cur) and is_uc(prev) and cur[1] == prev[2] and cur[2] == prev[1]:
            i = drop_pair(i)
        elif nxt is not None and is_uc(prev) and cur[0] == "axisswap" and is_uc(nxt):
            s[i - 1], s[i] = s[i], s[i - 1]
            i += 1
        elif cur[0] == "axisswap" and prev[0] == "axisswap":
            i = drop_pair(i)
        elif nxt is not None and prev[0] == "axisswap" and is_uc(cur) and nxt[0] == "axisswap":
            del s[i + 1]
            del s[i - 1]
            i = i - 2 if i - 1 != 0 else 0
            if i == 0:
                i = 1
        elif (cur[0] == "cart" and prev[0] == "cart" and cur[1] != prev[1]
              and {cur[2], prev[2]} == {"WGS84", "GRS80"}):
            i = drop_pair(i)
        elif cur[0] == "helmert" and prev[0] == "helmert" and not cur[1] and not prev[1] and cur[2] == prev[2] == 3:
            sums = tuple(proj_round(a + b) for a, b in zip(prev[3][:3], cur[3][:3]))
            if sums == (0.0, 0.0, 0.0):
                i = drop_pair(i)
            else:
                s[i - 1] = ("helmert", False, 3, sums + (0.0,) * 4, "")
                del s[i]
        elif (cur[0] == "helmert" and prev[0] == "helmert" and not cur[1] and not prev[1] and cur[2] == prev[2]
              and cur[4] == prev[4] and all(a == -b for a, b in zip(prev[3][:3 if cur[2] == 3 else 7],
                                                                    cur[3][:3 if cur[2] == 3 else 7]))):
            i = drop_pair(i)
        elif (cur[0] == "helmert" and prev[0] == "helmert" and cur[1] != prev[1] and cur[2] == prev[2] == 8
              and cur[4] != prev[4] and all(prev[3][k] == -cur[3][k] for k in (3, 4, 5))
              and all(prev[3][k] == cur[3][k] for k in (0, 1, 2, 6))):
            i = drop_pair(i)
        elif (cur[0] == prev[0] and cur[0] in ("cart", "helmert", "grid", "longlat") and cur[1] != prev[1]
              and cur[2:] == prev[2:]):
            i = drop_pair(i)
        else:
            i += 1
    return s


def token_count(tokens) -> int:
    """The number of steps PROJ counts in the simplified pipeline, at least one."""
    return max(len(optimize(tokens)), 1)


def adjlon(x: float) -> float:
    if abs(x) < math.pi + 1e-12:
        return x
    x += math.pi
    x -= 2 * math.pi * math.floor(x / (2 * math.pi))
    return x - math.pi


def radians_in(lam: float, phi: float):
    """fwd_prepare for a step that takes radians, or None where PROJ refuses the point."""
    if (abs(phi) - math.pi / 2) > 1e-12 or lam > 10 or lam < -10:
        return None
    phi = min(max(phi, -math.pi / 2), math.pi / 2)
    return adjlon(lam), phi


def cart_forward(v, lam, phi, h):
    a, es, _, _, _ = v
    cosphi, sinphi = math.cos(phi), math.sin(phi)
    n = a if es == 0 else a / math.sqrt(1 - es * sinphi * sinphi)
    return (n + h) * cosphi * math.cos(lam), (n + h) * cosphi * math.sin(lam), (n * (1 - es) + h) * sinphi


def cart_inverse(v, x, y, z):
    a, es, f, e2s, ra = v
    xa, ya, za = x * ra, y * ra, z * ra
    pa = math.sqrt(xa * xa + ya * ya)
    ba = 1 - f
    pb = pa * ba
    norm = math.sqrt(za * za + pb * pb)
    if norm != 0:
        inv = 1.0 / norm
        c, s = pb * inv, za * inv
    else:
        c, s = 1.0, 0.0
    y_phi = za + e2s * ba * s * s * s
    x_phi = pa - es * c * c * c
    norm_phi = math.sqrt(y_phi * y_phi + x_phi * x_phi)
    if norm_phi != 0:
        cosphi, sinphi = x_phi / norm_phi, y_phi / norm_phi
    else:
        cosphi, sinphi = 1.0, 0.0
    if x_phi <= 0:
        phi = math.pi / 2 if z >= 0 else -math.pi / 2
        cosphi, sinphi = 0.0, (1.0 if z >= 0 else -1.0)
    else:
        phi = math.atan(y_phi / x_phi)
    lam = math.atan2(ya, xa)
    if cosphi < 1e-6:
        c2, s2, b2 = cosphi * cosphi, sinphi * sinphi, ba * ba
        r = a * math.sqrt((c2 + b2 * (b2 * s2)) / (c2 + b2 * s2))
        h = abs(z) - r
    else:
        n = a if es == 0 else a / math.sqrt(1 - es * sinphi * sinphi)
        h = a * pa / cosphi - n
    return adjlon(lam), phi, h


def helmert_apply(keys, inv, conv, v, x, y, z):
    if keys == 3:
        tx, ty, tz = v[:3]
        return (x - tx, y - ty, z - tz) if inv else (x + tx, y + ty, z + tz)
    tx, ty, tz, f, t, p, s = v
    r = [[1.0, p, -t], [-p, 1.0, f], [t, -f, 1.0]]
    if conv == "position_vector":
        r = [[r[j][i] for j in range(3)] for i in range(3)]
    scale = 1 + s * 1e-6
    if not inv:
        return (scale * (r[0][0] * x + r[0][1] * y + r[0][2] * z) + tx,
                scale * (r[1][0] * x + r[1][1] * y + r[1][2] * z) + ty,
                scale * (r[2][0] * x + r[2][1] * y + r[2][2] * z) + tz)
    X, Y, Z = (x - tx) / scale, (y - ty) / scale, (z - tz) / scale
    return (r[0][0] * X + r[1][0] * Y + r[2][0] * Z,
            r[0][1] * X + r[1][1] * Y + r[2][1] * Z,
            r[0][2] * X + r[1][2] * Y + r[2][2] * Z)


def run_tokens(tokens, x: float, y: float):
    """What GroundTruth computes for a point, in the pipeline's own axis order, or None; the
    height starts at 0 and is kept as PROJ keeps it. No grids are installed: a grid step passes
    the point through when all its grids are optional (or @null), as PROJ's does."""
    c = [x, y, 0.0]
    stack = []
    for t in tokens:
        k = t[0]
        if k == "uc":
            f = DEG_TO_RAD if t[1] == "deg" else 1.0 / DEG_TO_RAD
            c[0] *= f
            c[1] *= f
        elif k == "axisswap":
            c[0], c[1] = c[1], c[0]
        elif k == "push":
            stack.append(c[2])
        elif k == "pop":
            if stack:
                c[2] = stack.pop()
        elif k == "cart" and not t[1]:
            p = radians_in(c[0], c[1])
            if p is None:
                return None
            c = list(cart_forward(ellipsoid_params(t[2]), p[0], p[1], c[2]))
        elif k == "cart":
            c = list(cart_inverse(ellipsoid_params(t[2]), *c))
        elif k == "longlat" and not t[1]:
            p = radians_in(c[0], c[1])
            if p is None:
                return None
            c[0], c[1] = p
        elif k == "longlat":
            c[0] = adjlon(c[0])
        elif k == "helmert":
            c = list(helmert_apply(t[2], t[1], t[4], t[3], *c))
        elif not all(g.startswith("@") for g in t[2]):
            raise ValueError("run_tokens has no grids")
    return c[0], c[1]


def check_steps(ops):
    """GroundTruth's steps against PROJ's pipeline for every operation without a grid, at a 4 by 4
    lattice over its area and a point 360 degrees around."""
    same = total = 0
    worst = 0.0
    for op in ops:
        steps = op["parsed"]
        if any(k == STEP_GRID for k, _, _ in steps):
            continue
        tokens = op_tokens(steps, False, False)
        w, s, e, n = op["area"] or WORLD
        if w > e:
            e += 360.0
        pts = [(w + (e - w) * i / 3, s + (n - s) * j / 3) for i in range(4) for j in range(4)]
        pts.append((pts[5][0] + 360.0, pts[5][1]))
        for lon, lat in pts:
            lon = lon - 360.0 if lon > 180.0 else lon
            want = apply_op(op, lon, lat)
            got = run_tokens(tokens, lon, lat) if steps else (lon, lat)
            total += 1
            if want is None or got is None:
                if want is not None or got is not None:
                    raise SystemExit(f"{op['name']} at {lon}, {lat}: PROJ {want}, steps {got}")
                same += 1
                continue
            d = max(abs(want[0] - got[0]), abs(want[1] - got[1]))
            worst = max(worst, d)
            same += d == 0.0
    print(f"steps: {same}/{total} points exactly as PROJ's pipelines give them; the largest "
          f"difference is {worst:.3g} degrees")
    if worst > 1e-11:
        raise SystemExit("the steps do not match PROJ")


# ---------------------------------------------------------------------------------------------
# CRSs read from a PROJ string with +towgs84 or +nadgrids, whose datum PROJ calls unknown. PROJ
# goes through WGS 84 for them: the CRS's own shift to WGS 84 (its leg), then each transformation
# from WGS 84 to the other datum; or the same backward. GroundTruth builds these candidates from
# its WGS 84 pools when it needs them, and the checks below compare them with PROJ's lists.

# Legacy CRSs to check, as (ellipsoid, towgs84, nadgrids): the ellipsoid by PROJ name or as an
# (a, rf) pair, rf 0 for a sphere. +nadgrids wins when both are given.
LEGACY_SPECS = [
    ("intl", (-87.0, -98.0, -121.0), None),
    ("bessel", (598.1, 73.7, 418.2, 0.202, 0.045, -2.455, 6.7), None),
    ("GRS80", (0.0, 0.0, 0.0), None),
    ("GRS80", (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), None),
    ("intl", (1.0, 2.0, 3.0, 0.0, 0.0, 0.0, 0.0), None),
    ("clrk66", (-8.0, 160.0, 176.0), None),
    ("airy", (446.448, -125.157, 542.06, 0.15, 0.247, 0.842, -20.489), None),
    ("WGS84", (1.0, 2.0, 3.0), None),
    ((6378300.0, 296.5), (10.0, -20.0, 30.0), None),
    ((6378388.0, 297.0), (-87.0, -98.0, -121.0), None),
    ((6371000.0, 0.0), (1.0, 2.0, 3.0), None),
    ("clrk66", None, "@conus,@alaska"),
    ("clrk66", (-8.0, 160.0, 176.0), "@conus"),
    ("intl", None, "@foo.gsb"),
    ("bessel", None, "@null"),
    ("clrk66", None, "conus"),
    ((6378300.0, 296.5), None, "@null"),
]

# Projected legacy CRSs to check, each with the EPSG CRSs on the other side.
LEGACY_PROJECTED = [
    ("+proj=utm +zone=17", 5, ["EPSG:26717", "EPSG:26917", "EPSG:4326", "EPSG:3857", "EPSG:5070", "EPSG:27700"]),
    ("+proj=utm +zone=17", 11, ["EPSG:26717", "EPSG:26917", "EPSG:4326", "EPSG:5070"]),
    ("+proj=utm +zone=32", 0, ["EPSG:23032", "EPSG:32632", "EPSG:4230", "EPSG:27700", "EPSG:3035"]),
    ("+proj=tmerc +lat_0=49 +lon_0=-2 +k=0.9996012717 +x_0=400000 +y_0=-100000", 6,
     ["EPSG:27700", "EPSG:4326", "EPSG:4258", "EPSG:32630"]),
]

# Legacy CRSs whose legs do nothing, or nothing but an optional grid that is not there: PROJ's
# candidates for them show the operations it finds for legacy CRSs beyond the WGS 84 pools.
PROBE_LEGS = [((6378000.0, 300.0), (0.0, 0.0, 0.0), None), ("GRS80", (0.0, 0.0, 0.0), None),
              ("WGS84", (0.0, 0.0, 0.0), None), ("intl", None, "@gtx_probe.gsb")]
OTHER_STRINGS = [("+proj=longlat +datum=WGS84 +type=crs", "WGS84"), ("+proj=longlat +datum=NAD27 +type=crs", "NAD27"),
                 ("+proj=longlat +datum=NAD83 +type=crs", "NAD83"), ("+proj=longlat +ellps=intl +type=crs", None)]
CLRK66_AXES = (6378206.4, 6356583.8)


def legacy_string(spec, head="+proj=longlat") -> str:
    ell, towgs84, nadgrids = spec
    if isinstance(ell, str):
        e = f"+ellps={ell}"
    elif ell[1] == 0:
        e = f"+R={ell[0]!r}"
    else:
        e = f"+a={ell[0]!r} +rf={ell[1]!r}"
    parts = [head, e]
    if towgs84 is not None:
        parts.append("+towgs84=" + ",".join(repr(v) for v in towgs84))
    if nadgrids is not None:
        parts.append("+nadgrids=" + nadgrids)
    return " ".join(parts + ["+type=crs"])


def spec_ellipsoid(spec):
    ell = spec[0]
    return ell if isinstance(ell, str) else identify_ellipsoid(*ell)


def is_clarke_1866(spec) -> bool:
    """Whether PROJ takes the legacy CRS's ellipsoid for EPSG's Clarke 1866 (datum.cpp,
    Ellipsoid::_isEquivalentTo): the same semi-axes to one part in 10^10."""
    a, _, f, _, _ = ellipsoid_params(spec_ellipsoid(spec))
    b = a * (1 - f)
    return abs(a - CLRK66_AXES[0]) <= 1e-10 * CLRK66_AXES[0] and abs(b - CLRK66_AXES[1]) <= 1e-10 * CLRK66_AXES[1]


def leg_name(spec) -> str:
    return "unknown to WGS84" if spec[2] is not None else "Transformation from unknown to WGS84"


def leg_grids(spec):
    return sorted(spec[2].split(",")) if spec[2] is not None else []


def legacy_leg(spec, inverse: bool, swap: bool = True, hub: str = "WGS84"):
    """The legacy CRS's leg as PROJ writes it: longitude first on the CRS's side, and latitude
    first on the other when `swap`. With `inverse`, from the other side to the CRS."""
    ell, towgs84, nadgrids = spec
    if nadgrids is not None:
        body = [("uc", "deg", "rad"), ("grid", inverse, tuple(nadgrids.split(","))), ("uc", "rad", "deg")]
    else:
        e = spec_ellipsoid(spec)
        if len(towgs84) == 3:
            h = ("helmert", False, 3, tuple(-v if inverse else v for v in towgs84) + (0.0,) * 4, "")
        else:
            h = ("helmert", inverse, 8, tuple(towgs84[:3]) + tuple(v * ARCSEC_TO_RAD for v in towgs84[3:6])
                 + (towgs84[6],), "position_vector")
        ends = [("cart", False, hub), ("cart", True, e)] if inverse else [("cart", False, e), ("cart", True, hub)]
        body = [("push",), ends[0], h, ends[1], ("pop",)]
        # The CRS's own longlat step, which PROJ drops unless the ellipsoid has no name.
        body = [("uc", "deg", "rad")] + (body + [("longlat", False, e)] if inverse else [("longlat", True, e)] + body)
        body += [("uc", "rad", "deg")]
    if not swap:
        return body
    return [("axisswap",)] + body if inverse else body + [("axisswap",)]


def long_name(op) -> str:
    """The name PROJ gives an operation inside a longer one: its steps' names when it is a
    concatenation named for itself."""
    if " + " not in op["name"] and len(op["signature"]) > 1:
        return " + ".join(op["signature"])
    return op["name"]


def composite(name, tokens, area=None, area_name="", ball=False, grids=(), steps=1, tsteps=1):
    """A legacy CRS's candidate; `base` is the pool operation it goes through, if any."""
    tokens = optimize(tokens)
    return dict(name=name, has_id=False, acc=-1.0, area=area, area_name=area_name, grids=list(grids), ball=ball,
                steps=steps, tsteps=tsteps, tokens=tokens, psteps=max(len(tokens), 1), proj=repr(tokens), base=None)


def legacy_op(spec, op, legacy_source: bool, far_swap: bool):
    """The candidate through the legacy CRS's leg and `op`, which goes from WGS 84 to the other
    datum (or back, when the legacy CRS is the target). PROJ writes the operation's steps as they
    are before its own simplification, and takes the area from the steps of the operations it
    is made of (EPSG's area for a concatenation goes)."""
    grids = sorted(set(op["grids"]) | set(leg_grids(spec)))
    steps = op.get("legacy", op["parsed"])
    inner = long_name(op)
    if op["ball"] and not far_swap:
        # A ballpark is named for its CRSs, and a CRS read from a PROJ string is "unknown".
        inner = "Ballpark geographic offset from " + ("WGS 84 to unknown" if legacy_source else "unknown to WGS 84")
    if legacy_source:
        tokens = legacy_leg(spec, False) + op_tokens(steps, True, far_swap)
        name = f"{leg_name(spec)} + {inner}"
    else:
        tokens = op_tokens(steps, far_swap, True) + legacy_leg(spec, True)
        name = f"{inner} + Inverse of {leg_name(spec)}"
    area, area_name = fold_areas(op["step_areas"])
    c = composite(name, tokens, area, area_name, op["ball"], grids, op["steps"] + 1, op["tsteps"] + 1)
    c["base"] = op["name"]
    return c


def legacy_candidates(spec, other, legacy_source: bool, far_swap: bool, pools):
    """PROJ's candidates between a legacy CRS and `other`: a datum's short name, another legacy
    spec, or None for a CRS with no datum. Returns the list and whether PROJ's choice applies
    (it does not to a single candidate)."""
    if other is None:
        return [composite("Ballpark geographic offset from unknown to unknown", [], None, "", True)], False
    if isinstance(other, tuple):
        a, b = (spec, other) if legacy_source else (other, spec)
        tokens = legacy_leg(a, False) + legacy_leg(b, True)
        grids = sorted(set(leg_grids(a)) | set(leg_grids(b)))
        return [composite(f"{leg_name(a)} + Inverse of {leg_name(b)}", tokens, grids=grids)], False
    if other == "WGS84":
        name = leg_name(spec) if legacy_source else f"Inverse of {leg_name(spec)}"
        return [composite(name, legacy_leg(spec, not legacy_source, far_swap), grids=leg_grids(spec))], False
    if other == "NAD83" and is_clarke_1866(spec):
        # Named for the CRSs, and a CRS read from a PROJ string is "unknown".
        hub = "NAD83" if far_swap else "unknown"
        name = f"Transformation from unknown to {hub}" if legacy_source else f"Transformation from {hub} to unknown"
        return [composite(name, legacy_leg(spec, not legacy_source, far_swap, "GRS80"), grids=leg_grids(spec))], False
    return [legacy_op(spec, op, legacy_source, far_swap) for op in pools], True


def proj_legacy_name(op) -> str:
    """PROJ's name for a candidate, without the axis-order and null steps a PROJ string adds."""
    name = " + ".join(op["signature"]) if op["signature"] else op["name"]
    for junk in ("Null geographic offset from unknown to unknown + ", " + Null geographic offset from unknown to unknown"):
        name = name.replace(junk, "")
    return name


def run_lonlat(tokens, lon, lat, swap_in: bool, swap_out: bool):
    """run_tokens with longitude first on both sides, as GroundTruth passes points."""
    got = run_tokens(tokens, lat, lon) if swap_in else run_tokens(tokens, lon, lat)
    if got is None:
        return None
    return (got[1], got[0]) if swap_out else got


# ---------------------------------------------------------------------------------------------
# Collecting and checking.


def union(lists):
    out, seen = [], set()
    for lst in lists:
        for op in lst:
            if op["name"] not in seen:
                seen.add(op["name"])
                out.append(op)
    return out


def names(ops):
    return [op["name"] for op in ops]


def collect(ctx):
    """For each ordered pair: PROJ's lists with no grids (N) and with all grids known (K), with
    no area of interest (what crs_to_crs gets) and with the world (which filters nothing), and
    the pools: the union of the two, without unsupported operations."""
    pairs = {}
    for da, ca in DATUMS:
        for db, cb in DATUMS:
            if da == db:
                continue
            row = {}
            for use, tag in ((GRID_DISCARD, "N"), (GRID_KNOWN, "K")):
                plain = operations(ctx, f"EPSG:{ca}", f"EPSG:{cb}", use)
                world = operations(ctx, f"EPSG:{ca}", f"EPSG:{cb}", use, WORLD)
                row[tag] = [op for op in plain if supported(op)]
                # A transformation GroundTruth leaves out that needs a grid: with it found, PROJ
                # looks no further than the direct ones, which GroundTruth's grids cannot make it do.
                row[tag + "unsupported"] = any(op["grids"] and not supported(op) for op in plain)
                # The ballpark operation is dropped from the plain list when an operation with no
                # grid covers the whole area; a projected CRS's smaller area can keep it.
                row[tag + "pool"] = [op for op in union([plain, [op for op in world if op["ball"]]]) if supported(op)]
                for op in row[tag] + row[tag + "pool"]:
                    op["parsed"] = parse_steps(op["proj"])
            pairs[(da, db)] = row
    return pairs


def all_grids(pairs):
    return {g for row in pairs.values() for op in row["Kpool"] for g in op["grids"]}


def check_geographic(ctx, pairs, areas):
    """PROJ's lists for every pair against the port's, with no grids and with all known; the
    second is also what the port's pool rule gives with every grid installed, which is how
    GroundTruth is asked for it."""
    bad = skipped = 0
    every = all_grids(pairs)
    for (da, db), row in pairs.items():
        aoi = smallest_aoi(areas[da], areas[db])
        for tag in ("N", "K"):
            got = names(choose(row[tag + "pool"], aoi))
            want = names(row[tag])
            if tag == "K" and got == want:
                if row["Kunsupported"]:
                    skipped += 1
                else:
                    got = names(choose(pool_for(row["Kpool"], row["Npool"], every), aoi))
            if got != want:
                bad += 1
                if bad <= 8:
                    print(f"  {da} -> {db} {tag}:\n    PROJ {want}\n    port {got}")
    print(f"geographic pairs: {2 * len(pairs) - bad}/{2 * len(pairs)} in PROJ's order; {skipped} with every grid "
          f"known not checked against the pool rule, for a grid GroundTruth leaves out")
    return bad


def datum_of_code(code: str) -> str:
    crs = pyproj.CRS(code)
    g = crs.geodetic_crs
    for d, c in DATUMS:
        if pyproj.CRS(f"EPSG:{c}").datum == g.datum:
            return d
    raise SystemExit(f"{code}: datum {g.datum.name} is not in DATUMS")


def check_projected(ctx, pairs):
    """PROJ's list for a projected pair, matched to the geographic pair's operations by their
    steps, against the port run with the projected CRSs' areas."""
    bad = 0
    out = []
    for a, b in PROJECTED_PAIRS:
        da, db = datum_of_code(a), datum_of_code(b)
        aoi = smallest_aoi(crs_area(ctx, a), crs_area(ctx, b))
        row = pairs[(da, db)]
        by_sig = {tuple(op["signature"]): op for op in row["Kpool"] + row["Npool"]}
        for tag, use in (("N", GRID_DISCARD), ("K", GRID_KNOWN)):
            lst = [op for op in operations(ctx, a, b, use) if supported(op)]
            bad += check_flat(f"{a} -> {b} {tag}", lst, lambda op: by_sig.get(tuple(op["signature"])))
            want = []
            for op in lst:
                sig = tuple(op["signature"])
                if sig not in by_sig:
                    raise SystemExit(f"{a} -> {b}: no geographic operation with steps {sig}")
                want.append(by_sig[sig]["name"])
            got = names(choose(row[tag + "pool"], aoi))
            if tag == "K" and got == want and not row["Kunsupported"]:
                got = names(choose(pool_for(row["Kpool"], row["Npool"], all_grids(pairs)), aoi))
            if got != want:
                bad += 1
                print(f"  {a} -> {b} {tag}:\n    PROJ {want}\n    port {got}")
            out.append((a, b, tag, want))
    print(f"projected pairs: {2 * len(PROJECTED_PAIRS) - bad}/{2 * len(PROJECTED_PAIRS)} in PROJ's order")
    return bad, out


def op_raw(op):
    """An operation's steps as PROJ writes them inside a longer one, or None when a step is not
    one of GroundTruth's."""
    if any(r is None for r in op["step_raws"]):
        return None
    return [st for r in op["step_raws"] for st in r]


def simplified_steps(raw):
    tokens = optimize(op_tokens(raw))
    return tokens_to_steps(frame_body(tokens)) if tokens else []


def legacy_extras(ctx, pairs):
    """Gives each pool operation "legacy", its steps as PROJ writes them inside a longer one,
    where they differ from its own; and returns the operations PROJ finds for legacy CRSs beyond
    the pools, by (datum, whether the legacy CRS is the source, N or K). Those are the ones PROJ's
    own list merges into a twin with the same pipeline and area, and a leg in front can tell
    apart; each probe's leg cancels against the first steps in its own way."""
    no_raw = 0
    for row in pairs.values():
        for op in row["Npool"] + row["Kpool"]:
            raw = op_raw(op)
            if raw is None:
                no_raw += 1
                continue
            assert optimize(op_tokens(raw)) == op_tokens(op["parsed"]), (op["name"], raw, op["parsed"])
            if raw != op["parsed"]:
                op["legacy"] = raw
    extras = {}
    for d, code in DATUMS[1:]:
        for legacy_source in (True, False):
            row = pairs[("WGS84", d) if legacy_source else (d, "WGS84")]
            known = {long_name(op): op for op in row["Npool"] + row["Kpool"]}
            rest = slice(1, None) if legacy_source else slice(0, -1)
            for use, tag in ((GRID_DISCARD, "N"), (GRID_KNOWN, "K")):
                found = {}
                for probe in PROBE_LEGS:
                    z = legacy_string(probe)
                    leg = leg_name(probe) if legacy_source else "Inverse of " + leg_name(probe)
                    a, b = (z, f"EPSG:{code}") if legacy_source else (f"EPSG:{code}", z)
                    for op in operations(ctx, a, b, use):
                        if not supported(op) or op["ball"]:
                            continue
                        sig = op["signature"]
                        assert sig[0 if legacy_source else -1] == leg, op["name"]
                        name = " + ".join(sig[rest])
                        raws = op["step_raws"][rest]
                        raw = None if any(r is None for r in raws) else [st for r in raws for st in r]
                        if name in known:
                            assert raw is None or raw == op_raw(known[name]), name
                            continue
                        assert raw is not None and len(sig) > 2, op["name"]
                        area, area_name = fold_areas(op["step_areas"][rest])
                        extra = dict(
                            name=name, has_id=False, acc=-1.0, area=area, area_name=area_name,
                            grids=sorted(g for g in op["grids"] if g not in leg_grids(probe)), ball=False,
                            steps=op["steps"] - 1, tsteps=op["tsteps"] - 1, signature=sig[rest],
                            step_areas=op["step_areas"][rest], step_raws=raws, step_accs=op["step_accs"][rest],
                            proj="", parsed=simplified_steps(raw),
                            legacy=raw,
                        )
                        extra["proj"] = repr(extra["parsed"])
                        seen = found.setdefault(name, extra)
                        assert all(seen[k] == extra[k] for k in ("area", "grids", "steps", "legacy")), name
                extras[(d, legacy_source, tag)] = list(found.values())
    print(f"legacy forms: {sum(1 for row in pairs.values() for op in row['Npool'] + row['Kpool'] if 'legacy' in op)} "
          f"pool operations written otherwise inside a longer one, {no_raw} with steps outside GroundTruth's; "
          f"{len({o['name'] for v in extras.values() for o in v})} operations beyond the pools")
    return extras


def legacy_pool(pairs, extras, d, legacy_source, tag, available=None):
    """The WGS 84 pool a legacy CRS's candidates are built from, with the extras; with
    `available`, the grids installed."""
    row = pairs[("WGS84", d) if legacy_source else (d, "WGS84")]
    if available is None:
        return row[tag + "pool"] + extras[(d, legacy_source, tag)]
    base = pool_for(row["Kpool"], row["Npool"], available)
    return base + extras[(d, legacy_source, "N" if base is row["Npool"] else "K")]


def legacy_sides(areas):
    """The CRSs each legacy CRS is checked against: (PROJ's name for it, what GroundTruth sees
    on that side, whether it is latitude first, the area PROJ filters by)."""
    sides = [(f"EPSG:{c}", d, True, areas[d]) for d, c in DATUMS]
    sides += [(s, d, False, None) for s, d in OTHER_STRINGS]
    sides += [(legacy_string(sp), sp, False, None) for sp in LEGACY_SPECS]
    return sides


def compare_legacy(label, want_ops, got, psteps: bool, steps: bool):
    """PROJ's list against the port's: the names in order, then each candidate's fields, with
    the counts of steps when asked."""
    want = [proj_legacy_name(op) for op in want_ops]
    if want != names(got):
        return [f"  {label}:\n    PROJ {want}\n    port {names(got)}"]
    out = []
    for w, g in zip(want_ops, got):
        fields = [("area", w["area"], g["area"]), ("ball", w["ball"], g["ball"]), ("acc", w["acc"], g["acc"]),
                  ("grids", sorted(w["grids"]), sorted(g["grids"]))]
        if psteps:
            fields.append(("psteps", proj_step_count(w["proj"]), g["psteps"]))
        if steps:
            fields += [("steps", w["steps"], g["steps"]), ("tsteps", w["tsteps"], g["tsteps"])]
        for k, a, b in fields:
            if a != b and not (k == "area" and len(got) == 1):
                out.append(f"  {label}: {g['name']}: {k} PROJ {a}, port {b}")
    return out


def check_legacy_points(w, g, legacy_source, far_swap, worst):
    """A candidate's tokens against PROJ's pipeline at five points over its area."""
    if any(t[0] == "grid" and not all(n.startswith("@") for n in t[2]) for t in g["tokens"]):
        return worst, 0
    aw, as_, ae, an = w["area"] or (-170.0, -80.0, 170.0, 80.0)
    if aw > ae:
        ae += 360.0
    n = 0
    for fx, fy in ((0.5, 0.5), (0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
        lon, lat = aw + (ae - aw) * fx, as_ + (an - as_) * fy
        lon = lon - 360.0 if lon > 180.0 else lon
        want = apply_op(w, lon, lat)
        got = run_lonlat(g["tokens"], lon, lat, far_swap and not legacy_source, far_swap and legacy_source)
        if (want is None) != (got is None):
            raise SystemExit(f"{g['name']} at {lon}, {lat}: PROJ {want}, port {got}")
        if want is not None:
            d = max(abs(want[0] - got[0]), abs(want[1] - got[1]))
            if d > 1e-11:
                print(f"  {g['name']} at {lon}, {lat}: PROJ {want}, port {got}")
            worst = max(worst, d)
            n += 1
    return worst, n


def check_legacy(ctx, pairs, areas, extras, available=None, show=12, out=None, specs=None):
    """PROJ's candidates for legacy CRSs against the port's, with no grids and with all known;
    or, given the grids `available` (which `ctx` finds), with those installed. Appends to `out`
    each comparison: the CRSs, N, K or G, and the candidates. With `specs`, only those legacy
    CRSs and the sides in it are checked."""
    uses = [(GRID_DISCARD, "N"), (GRID_KNOWN, "K")] if available is None else [(GRID_DISCARD, "G")]
    bad = []
    total = 0
    worst, points = 0.0, 0
    sides = legacy_sides(areas)
    if specs is not None:
        sides = [side for side in sides if side[1] in specs]
    for spec in LEGACY_SPECS:
        s = legacy_string(spec)
        for other_name, other, far_swap, aoi in sides:
            if other == spec:
                continue
            for legacy_source in (True, False):
                a, b = (s, other_name) if legacy_source else (other_name, s)
                for use, tag in uses:
                    if tag == "N" and spec[2] is not None and not all(g.startswith("@") for g in spec[2].split(",")):
                        # A grid PROJ must have and cannot find: GroundTruth refuses the CRS.
                        if out is not None:
                            out.append((a, b, tag, None))
                        continue
                    want_ops = [op for op in operations(ctx, a, b, use) if supported(op)]
                    pool = []
                    if isinstance(other, str) and other != "WGS84":
                        pool = legacy_pool(pairs, extras, other, legacy_source, "K" if tag == "G" else tag, available)
                    cands, chosen = legacy_candidates(spec, other, legacy_source, far_swap, pool)
                    got = choose(cands, aoi) if chosen else cands
                    if tag == "K" and pool:
                        every = legacy_pool(pairs, extras, other, legacy_source, "K", all_grids(pairs))
                        if names(choose(legacy_candidates(spec, other, legacy_source, far_swap, every)[0], aoi)) \
                                != names(got):
                            bad.append(f"  {a} -> {b} K: not what every grid installed gives")
                    total += 1
                    # Only for a choice on an EPSG side do the steps PROJ counts match: a PROJ
                    # string's CRS adds steps of its own, and a single candidate's are not used.
                    bad += compare_legacy(f"{a} -> {b} {tag}", want_ops, got, chosen, chosen and far_swap)
                    if out is not None:
                        out.append((a, b, tag, got))
                    if tag == "N" and not bad:
                        for w, g in zip(want_ops, got):
                            worst, n = check_legacy_points(w, g, legacy_source, far_swap, worst)
                            points += n
    for line in bad[:show]:
        print(line)
    print(f"legacy pairs: {total} compared, {len(bad)} differences; {points} points, the largest difference "
          f"{worst:.3g} degrees")
    return len(bad) + (worst > 1e-11)


def check_legacy_projected(ctx, pairs, extras, available=None, out=None):
    """PROJ's candidates for projected legacy CRSs against the port's, which chooses in the
    frame of the geographic CRSs on both sides, by the EPSG CRS's area."""
    uses = [(GRID_DISCARD, "N"), (GRID_KNOWN, "K")] if available is None else [(GRID_DISCARD, "G")]
    bad = []
    total = 0
    for head, i, codes in LEGACY_PROJECTED:
        spec = LEGACY_SPECS[i]
        s = legacy_string(spec, head)
        for code in codes:
            other = datum_of_code(code)
            aoi = crs_area(ctx, code)
            for legacy_source in (True, False):
                a, b = (s, code) if legacy_source else (code, s)
                for use, tag in uses:
                    if tag == "N" and spec[2] is not None and not all(g.startswith("@") for g in spec[2].split(",")):
                        continue
                    want_ops = [op for op in operations(ctx, a, b, use) if supported(op)]
                    pool = []
                    if other != "WGS84":
                        pool = legacy_pool(pairs, extras, other, legacy_source, "K" if tag == "G" else tag, available)
                    cands, chosen = legacy_candidates(spec, other, legacy_source, True, pool)
                    got = choose(cands, aoi) if chosen else cands
                    if tag == "K" and pool:
                        every = legacy_pool(pairs, extras, other, legacy_source, "K", all_grids(pairs))
                        if names(choose(legacy_candidates(spec, other, legacy_source, True, every)[0], aoi)) \
                                != names(got):
                            bad.append(f"  {a} -> {b} K: not what every grid installed gives")
                    total += 1
                    bad += compare_legacy(f"{a} -> {b} {tag}", want_ops, got, False, False)
                    if out is not None:
                        out.append((a, b, tag, got))
    for line in bad[:12]:
        print(line)
    print(f"projected legacy pairs: {total} compared, {len(bad)} differences")
    return len(bad)


def check_grids(pairs, areas, grid_dir: pathlib.Path):
    """PROJ with some grids installed against the port's pool rule: each grid alone, then all."""
    used = sorted({g for row in pairs.values() for op in row["Kpool"] for g in op["grids"]})
    missing = [g for g in used if not (grid_dir / g).exists()]
    if missing:
        raise SystemExit(f"--grids {grid_dir} lacks {', '.join(missing)}")
    sets = [(g,) for g in used] + [tuple(used)]
    bad = total = 0
    out = []
    for gs in sets:
        with tempfile.TemporaryDirectory() as tmp:
            for g in gs:
                os.symlink(grid_dir / g, pathlib.Path(tmp) / g)
            ctx = context([tmp])
            for (da, db), row in pairs.items():
                if len(gs) == 1 and not any(gs[0] in op["grids"] for op in row["Kpool"]):
                    continue
                aoi = smallest_aoi(areas[da], areas[db])
                want = names(op for op in operations(ctx, f"EPSG:{DATUMS_CODE[da]}", f"EPSG:{DATUMS_CODE[db]}",
                                                     GRID_DISCARD) if supported(op))
                got = names(choose(pool_for(row["Kpool"], row["Npool"], set(gs)), aoi))
                total += 1
                if len(gs) == 1:
                    out.append((gs[0], da, db, want))
                if got != want:
                    bad += 1
                    if bad <= 8:
                        label = gs[0] if len(gs) == 1 else "all grids"
                        print(f"  {da} -> {db} with {label}:\n    PROJ {want}\n    port {got}")
    print(f"pairs with grids installed: {total - bad}/{total} in PROJ's order")
    return bad, out


# PROJ strings that name a datum with +datum, and the datum PROJ reads each as (io.cpp).
DATUM_STRINGS = [("WGS84", "WGS84"), ("NAD83", "NAD83"), ("NAD27", "NAD27"), ("potsdam", "DHDN"),
                 ("hermannskogel", "MGI"), ("nzgd49", "NZGD49"), ("OSGB36", "OSGB36")]


def check_datum_strings(ctx, pairs, areas):
    """PROJ's lists and points for geographic CRSs given as PROJ strings with +datum, against the
    port's choice for their datums' pair, by the area of the EPSG CRS on the other side (a CRS
    read from a PROJ string has none). PROJ's operations are named as the pair's with the same
    steps, and its ballpark as the pair's.

    For some pairs PROJ finds more than the pair's list: a CRS outside its database is also
    joined to the other datum through WGS 84, around a direct transformation. GroundTruth takes
    the pair's list for these; they are counted when the pair's list is PROJ's with operations
    left out, and not written to the tests."""
    strings = [(f"+proj=longlat +datum={p} +type=crs", d, None) for p, d in DATUM_STRINGS]
    sides = [(f"EPSG:{c}", d, areas[d]) for d, c in DATUMS] + strings
    bad = pbad = total = npts = wider = 0
    choices, points = [], []
    done = set()
    every = all_grids(pairs)
    for s, d, _ in strings:
        for other, od, oarea in sides:
            if od == d:
                continue
            for a, b, da, db in ((s, other, d, od), (other, s, od, d)):
                if (a, b) in done:
                    continue
                done.add((a, b))
                row = pairs[(da, db)]
                by_sig = {tuple(op["signature"]): op for op in row["Kpool"] + row["Npool"]}
                ball = next(op for op in row["Kpool"] + row["Npool"] if op["ball"])
                for use, tag in ((GRID_DISCARD, "N"), (GRID_KNOWN, "K")):
                    lst = [op for op in operations(ctx, a, b, use) if supported(op)]
                    own = lambda op: ball if op["ball"] else by_sig.get(tuple(op["signature"]))
                    bad += check_flat(f"{a} -> {b} {tag}", lst, own)
                    want = [own(op)["name"] if own(op) else "?" + op["name"] for op in lst]
                    pool = row["Npool"] if tag == "N" else pool_for(row["Kpool"], row["Npool"], every)
                    got = choose(pool, oarea)
                    total += 1
                    if names(got) != want:
                        rest = iter(want)
                        if all(n in rest for n in names(got)):
                            wider += 1
                            continue
                        bad += 1
                        if bad <= 8:
                            print(f"  {a} -> {b} {tag}:\n    PROJ {want}\n    port {names(got)}")
                        continue
                    choices.append((a, b, tag, got))
                    if tag == "N":
                        nb, rows = check_points(ctx, a, b, [flat_view(op) for op in got], oarea or areas[da])
                        pbad += nb
                        npts += len(rows)
                        points.append((a, b, rows))
    print(f"+datum strings: {total - bad - wider}/{total} lists in PROJ's order, {wider} where PROJ finds more; "
          f"{npts - pbad}/{npts} points as PROJ shifts them")
    return bad + pbad, choices, points


def required_grid(op) -> bool:
    return any(not g.startswith("@") for g in op["grids"])


def lacks_grid(op, available, old) -> bool:
    """Whether a candidate needs a grid that is not installed: one not marked optional with "@",
    not "null", whose name or older name (`old`) is not in `available`."""
    for g in op["grids"]:
        if g.startswith("@") or g == "null":
            continue
        if g not in available and old.get(g) not in available:
            return True
    return False


def check_legacy_transform(ctx, pairs, areas, extras):
    """crs_to_crs for legacy CRSs against the port's candidates, per point: the candidate
    proj_trans picks and what it gives, with no grids installed. Pairs through a grid PROJ must
    have are left out, as GroundTruth refuses them."""
    bad = total = 0
    worst = 0.0
    out = []
    for spec in LEGACY_SPECS:
        s = legacy_string(spec)
        for other_name, other, far_swap, aoi in legacy_sides(areas):
            if other == spec:
                continue
            for legacy_source in (True, False):
                a, b = (s, other_name) if legacy_source else (other_name, s)
                pool = []
                if isinstance(other, str) and other != "WGS84":
                    pool = legacy_pool(pairs, extras, other, legacy_source, "N")
                cands, chosen = legacy_candidates(spec, other, legacy_source, far_swap, pool)
                ops = choose(cands, aoi) if chosen else cands
                if any(required_grid(op) for op in ops):
                    continue
                swap = (far_swap and not legacy_source, far_swap and legacy_source)

                def run(op, x, y, swap=swap):
                    return run_lonlat(op["tokens"], x, y, *swap)

                alts = alternatives(ops, None, None)
                boxes = [op["area"] for op in ops if op["area"] is not None and op["area"] != WORLD]
                pts = sample_points(aoi or (-170.0, -80.0, 170.0, 80.0), boxes, None)
                rows = []
                for (x, y), w in zip(pts, proj_transform(ctx, a, b, pts)):
                    i, got = emulate(ops, alts, x, y, True, run)
                    total += 1
                    ok = (got is None) == (w is None)
                    if ok and w is not None:
                        d = max(abs(w[0] - got[0]), abs(w[1] - got[1]))
                        worst = max(worst, d)
                        ok = d <= 1e-11
                    if not ok:
                        bad += 1
                        if bad <= 8:
                            print(f"  {a} -> {b} at {x}, {y}: PROJ {w}, port {got} "
                                  f"({ops[i]['name'] if i >= 0 else 'none'})")
                    rows.append((x, y, w, ops[i]["base"] if i >= 0 else None))
                out.append((a, b, rows))
    print(f"legacy points: {total - bad}/{total} as PROJ shifts them; the largest difference is {worst:.3g} degrees")
    return bad, out


# ---------------------------------------------------------------------------------------------
# The grid files the tests read, in tests/fixtures/grids: four small grids from cdn.proj.org and
# a synthetic NTv2 file with a child grid, which no small published grid has.

FIXTURES = ROOT / "tests" / "fixtures" / "grids"
FIXTURE_GRIDS = ["us_noaa_conus.tif", "us_noaa_MD.tif", "nl_nsgi_rdtrans2018.tif", "es_ign_SPED2ETV2.tif"]
SYNTHETIC = "gtx_synthetic.gsb"
FIXTURE_LICENSES = {
    "us_noaa": "Public Domain, from NOAA's National Geodetic Survey",
    "nl_nsgi": "Creative Commons Attribution 4.0, from [NSGI](https://www.nsgi.nl/)",
    "es_ign": "Derivated from Original IGN Data www.ign.es CC-BY 4.0",
}

# Legacy CRSs that name grids, checked with the grids installed: an old name, optional grids, a
# file name, the synthetic NTv2 file, and @null.
LEGACY_GRID_CASES = [
    ("+proj=longlat +ellps=clrk66 +nadgrids=conus +type=crs", "EPSG:4326", ["us_noaa_conus.tif"]),
    ("EPSG:4326", "+proj=longlat +ellps=clrk66 +nadgrids=conus +type=crs", ["us_noaa_conus.tif"]),
    ("+proj=longlat +ellps=clrk66 +nadgrids=@conus,@alaska +type=crs", "EPSG:4269", ["us_noaa_conus.tif"]),
    ("+proj=longlat +ellps=clrk66 +nadgrids=us_noaa_conus.tif +type=crs", "+proj=longlat +datum=WGS84 +type=crs",
     ["us_noaa_conus.tif"]),
    ("+proj=longlat +ellps=intl +nadgrids=es_ign_SPED2ETV2.tif +type=crs", "EPSG:4258", ["es_ign_SPED2ETV2.tif"]),
    (f"+proj=longlat +ellps=intl +nadgrids={SYNTHETIC} +type=crs", "EPSG:4326", [SYNTHETIC]),
    ("EPSG:4326", f"+proj=longlat +ellps=intl +nadgrids={SYNTHETIC} +type=crs", [SYNTHETIC]),
    ("+proj=longlat +ellps=bessel +nadgrids=@null +type=crs", "EPSG:4230", []),
]

# The synthetic NTv2 file: a parent grid over 10 to 5 degrees west, 40 to 44 north, at half a
# degree, and a child over 8 to 7 west, 41 to 42 north, at a quarter degree. NTv2 counts
# longitude positive west, in arc-seconds.
SYNTHETIC_GRIDS = [
    ("PARENT  ", "NONE    ", (40.0, 44.0, 5.0, 10.0), 0.5, 0.0),
    ("CHILD   ", "PARENT  ", (41.0, 42.0, 7.0, 8.0), 0.25, 0.4),
]


def write_synthetic(path: pathlib.Path):
    """A little-endian NTv2 file: an overview header, then each grid's header and its cells, from
    the south-east corner west along each row and the rows north, each cell the latitude and
    longitude shifts and their accuracies in arc-seconds, as float32."""
    import struct

    def rec(key, val):
        k = key.ljust(8).encode()
        if isinstance(val, str):
            return k + val.ljust(8).encode()
        if isinstance(val, int):
            return k + struct.pack("<i", val) + b"\0" * 4
        return k + struct.pack("<d", val)

    out = b"".join([rec("NUM_OREC", 11), rec("NUM_SREC", 11), rec("NUM_FILE", len(SYNTHETIC_GRIDS)),
                    rec("GS_TYPE", "SECONDS"), rec("VERSION", "NTv2.0"), rec("SYSTEM_F", "INTL"),
                    rec("SYSTEM_T", "WGS84"), rec("MAJOR_F", 6378388.0), rec("MINOR_F", 6356911.946),
                    rec("MAJOR_T", 6378137.0), rec("MINOR_T", 6356752.314)])
    for name, parent, (s_lat, n_lat, e_lon, w_lon), step, bump in SYNTHETIC_GRIDS:
        rows = round((n_lat - s_lat) / step) + 1
        cols = round((w_lon - e_lon) / step) + 1
        out += b"".join([rec("SUB_NAME", name), rec("PARENT", parent), rec("CREATED", "20270101"),
                         rec("UPDATED", "20270101"), rec("S_LAT", s_lat * 3600), rec("N_LAT", n_lat * 3600),
                         rec("E_LONG", e_lon * 3600), rec("W_LONG", w_lon * 3600), rec("LAT_INC", step * 3600),
                         rec("LONG_INC", step * 3600), rec("GS_COUNT", rows * cols)])
        for r in range(rows):
            for c in range(cols):
                lat = s_lat + r * step
                lon_w = e_lon + c * step
                dlat = 1.5 + 0.25 * (lat - 40.0) - 0.125 * (lon_w - 5.0) + bump
                dlon = -2.0 + 0.375 * (lon_w - 5.0) + 0.0625 * (lat - 40.0) * (lon_w - 5.0) - bump
                out += struct.pack("<4f", dlat, dlon, 0.01, 0.01)
    out += rec("END", 0.0)
    path.write_bytes(out)


def tiff_ifds(path):
    """The tags of each image in a classic TIFF file, by number, as tuples (text as str)."""
    import struct
    b = path.read_bytes()
    e = "<" if b[:2] == b"II" else ">"
    assert struct.unpack(e + "H", b[2:4])[0] == 42, path
    off = struct.unpack(e + "I", b[4:8])[0]
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 11: 4, 12: 8, 16: 8}
    fmt = {1: "B", 3: "H", 4: "I", 5: "II", 11: "f", 12: "d", 16: "Q"}
    out = []
    while off:
        n = struct.unpack(e + "H", b[off:off + 2])[0]
        tags = {}
        for k in range(n):
            ent = b[off + 2 + 12 * k:off + 14 + 12 * k]
            tag, typ, cnt = struct.unpack(e + "HHI", ent[:8])
            size = sizes[typ] * cnt
            data = ent[8:12] if size <= 4 else b[struct.unpack(e + "I", ent[8:12])[0]:][:size]
            if typ == 2:
                tags[tag] = data[:cnt].rstrip(b"\0").decode("latin1")
            else:
                tags[tag] = struct.unpack(e + fmt[typ] * cnt, data[:size])
        out.append(tags)
        off = struct.unpack(e + "I", b[off + 2 + 12 * n:off + 6 + 12 * n])[0]
    return out


def grid_extents(path: pathlib.Path):
    """Each grid's extent in a grid file, (west, south, east, north) in degrees, roughly (to the
    nearest half cell), for placing test points."""
    if path.suffix == ".gsb":
        return [(-w, s, -e, n) for _, _, (s, n, e, w), _, _ in SYNTHETIC_GRIDS]
    out = []
    for tags in tiff_ifds(path):
        width, height = tags[256][0], tags[257][0]
        sx, sy = tags[33550][:2]
        x0, y0 = tags[33922][3:5]
        out.append((x0, y0 - height * sy, x0 + width * sx, y0))
    return out


def lattice(box, fractions=(-0.01, 0.0, 0.2, 0.5, 0.8, 1.0, 1.01)):
    w, s, e, n = box
    return [(round(w + (e - w) * fx, 9), round(s + (n - s) * fy, 9)) for fx in fractions for fy in fractions]


def hgrid_vectors(ctx, name):
    """PROJ's hgridshift with the one grid, forward and inverse, at a lattice over each of the
    file's grids: (lon, lat, forward or None, inverse or None) in degrees."""
    pipe = (f"+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=rad +step +proj=hgridshift "
            f"+grids={name} +step +proj=unitconvert +xy_in=rad +xy_out=deg")
    pj = create(ctx, pipe.encode())
    assert pj, name
    rows = []
    for box in grid_extents(FIXTURES / name):
        for lon, lat in lattice(box):
            res = []
            for direction in (PJ_FWD, -1):
                r = trans(pj, direction, Coord(lon, lat, 0.0, math.inf))
                res.append(None if r.x == math.inf else (r.x, r.y))
            rows.append((lon, lat, res[0], res[1]))
    destroy(pj)
    return rows


def grid_cases(pairs):
    """The pairs checked with fixture grids installed: each pair of datums whose pool has an
    operation through one of them, with that grid, then LEGACY_GRID_CASES."""
    cases = []
    for g in FIXTURE_GRIDS:
        for (da, db), row in pairs.items():
            if any(g in op["grids"] for op in row["Kpool"]):
                cases.append((f"EPSG:{DATUMS_CODE[da]}", f"EPSG:{DATUMS_CODE[db]}", [g]))
    return cases + LEGACY_GRID_CASES


def check_grid_cases(pairs, areas):
    """crs_to_crs with the fixture grids installed, per point. For a pair of datums the port's
    choice per point is checked too (PROJ's list is checked against the port's in
    check_grids); a legacy CRS's points are only PROJ's."""
    bad = total = 0
    out = []
    for a, b, gs in grid_cases(pairs):
        with tempfile.TemporaryDirectory() as tmp:
            for g in gs:
                os.symlink(FIXTURES / g, pathlib.Path(tmp) / g)
            ctx = context([tmp])
            boxes = [box for g in gs for box in grid_extents(FIXTURES / g)]
            pts = list(dict.fromkeys(pt for box in boxes for pt in lattice(box, (0.1, 0.35, 0.65, 0.9))))
            pts.append((-150.0, -60.0))
            if a.startswith("EPSG:") and b.startswith("EPSG:"):
                ops = [op for op in operations(ctx, a, b, GRID_DISCARD) if supported(op)]
                alts = alternatives(ops, None, None)
                want = proj_transform(ctx, a, b, pts)
                rows = []
                for (x, y), w in zip(pts, want):
                    i, got = emulate(ops, alts, x, y, True)
                    total += 1
                    if got != w:
                        bad += 1
                        print(f"  {a} -> {b} with {gs} at {x}, {y}: PROJ {w}, port {got}")
                    rows.append((x, y, w, ops[i]["name"] if i >= 0 else None))
            else:
                rows = [(x, y, w, None) for (x, y), w in zip(pts, proj_transform(ctx, a, b, pts))]
            assert any(w is not None for _, _, w, _ in rows), (a, b)
            out.append((a, b, gs, rows))
    print(f"grid points: {total - bad}/{total} of the pairs of datums as PROJ shifts them, with the fixture grids")
    return bad, out


# ---------------------------------------------------------------------------------------------
# Writing the tables.

NONE16 = 0xFFFF


def blood_array(name: str, typ: str, values, doc: str) -> str:
    """A const array on one line, as the other generated tables are written."""
    values = list(values)
    assert values, name
    fmt = {"str": blood_str, "f64": blood_f64}.get(typ, str)
    limit = {"u8": 0xFF, "u16": 0xFFFF, "u32": 0xFFFFFFFF}.get(typ)
    if limit is not None:
        assert all(0 <= v <= limit for v in values), name
    lines = "".join(f"/// {line}\n" for line in doc.split("\n")) if doc else ""
    return f"{lines}priv const {name}: [{typ}; {len(values)}] = [{', '.join(fmt(v) for v in values)}]\n"


def op_record(op, legacy_only=False):
    """An operation as datum_data.blood stores it."""
    step_area, step_name = fold_areas(op["step_areas"])
    legacy = op.get("legacy")
    flags = ((FLAG_BALLPARK if op["ball"] else 0) | (FLAG_OFFSHORE if "- offshore" in op["area_name"] else 0)
             | (FLAG_UNKNOWN_AREA if op["area_name"] in ("", "unknown") else 0)
             | (FLAG_PRIORITY if is_priority(op["name"]) else 0) | (FLAG_HAS_ID if op["has_id"] else 0)
             | (FLAG_LEGACY_ONLY if legacy_only else 0) | (FLAG_STEP_OFFSHORE if "- offshore" in step_name else 0)
             | (FLAG_STEP_UNKNOWN_AREA if step_name in ("", "unknown") else 0)
             | (FLAG_LEGACY_FORM if legacy is not None and legacy != op["parsed"] else 0)
             | (FLAG_STEP_PRIORITY if is_priority(long_name(op)) else 0))
    # An operation only for legacy CRSs is only ever behind a leg, with no accuracy.
    flat = op["acc"] if legacy_only else flat_acc(op)
    return dict(name=op["name"], long=long_name(op), acc=op["acc"], flat_acc=flat, flags=flags, area=op["area"],
                area_name=op["area_name"], step_area=step_area, steps=op["steps"], tsteps=op["tsteps"],
                parsed=op["parsed"], legacy=legacy if flags & FLAG_LEGACY_FORM else None,
                grids=list(dict.fromkeys(op["grids"])), proj=op["proj"])


def op_table(pairs, extras):
    """The operations in the pools, by first appearance, and each pool as indexes into them:
    by (source, target, N or K), the extras last in their WGS 84 pools."""
    recs, index = [], {}

    def add(op, legacy_only=False):
        r = op_record(op, legacy_only)
        i = index.get(r["name"])
        if i is None:
            index[r["name"]] = i = len(recs)
            recs.append(r)
        assert recs[i] == r, r["name"]
        return i

    pools = {}
    for da, _ in DATUMS:
        for db, _ in DATUMS:
            if da != db:
                for tag in ("N", "K"):
                    pools[(da, db, tag)] = [add(op) for op in pairs[(da, db)][tag + "pool"]]
    for (d, legacy_source, tag), ops in extras.items():
        key = ("WGS84", d, tag) if legacy_source else (d, "WGS84", tag)
        pools[key] += [add(op, True) for op in ops]
    # GroundTruth compares operations by their steps where PROJ compares their PROJ strings, and
    # counts the steps of the string from them.
    by_proj, by_steps = {}, {}
    for r in recs:
        steps = repr(r["parsed"])
        if not r["flags"] & FLAG_LEGACY_ONLY:
            assert by_proj.setdefault(r["proj"], steps) == steps, r["name"]
            assert by_steps.setdefault(steps, r["proj"]) == r["proj"], r["name"]
            assert proj_step_count(r["proj"]) == max(len(op_tokens(r["parsed"])), 1), r["name"]
        step_grids = {v for k, _, v in r["parsed"] if k == STEP_GRID}
        assert step_grids == set(r["grids"]), r["name"]
        if r["legacy"] is not None:
            assert {v for k, _, v in r["legacy"] if k == STEP_GRID} == step_grids, r["name"]
    assert len(recs) < NONE16
    return recs, index, pools


def grid_table(recs, grid_dir: pathlib.Path):
    """The grids the operations use, with their sizes, hashes, the shortest name of an area they
    are used in, and the old names PROJ reads them by (grid_alternatives in proj.db)."""
    grid_names = sorted({g for r in recs for g in r["grids"]}, key=str.lower)
    used_in = collections.defaultdict(list)
    for r in recs:
        for g in r["grids"]:
            if r["area_name"]:
                used_in[g].append(r["area_name"])
    grids = []
    for g in grid_names:
        data = (grid_dir / g).read_bytes()
        areas = sorted(used_in[g], key=lambda a: (len(a), a))
        grids.append(dict(name=g, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                          area=areas[0] if areas else ""))
    db = sqlite3.connect(os.path.join(pyproj.datadir.get_data_dir(), "proj.db"))
    # PROJ takes the first row for an old name (factory.cpp, getProjGridName); no old name has two.
    first = {}
    for o, n in db.execute("SELECT old_proj_grid_name, proj_grid_name FROM grid_alternatives "
                           "WHERE old_proj_grid_name IS NOT NULL"):
        assert first.setdefault(o, n) == n, o
    old = sorted(((o, n) for o, n in first.items() if n in grid_names and o != n), key=lambda r: r[0])
    for o, n in old:
        assert not o.endswith(".tif") and "/" not in o and "," not in o and not o.startswith("@"), o
    for (url,) in db.execute(f"SELECT DISTINCT url FROM grid_alternatives WHERE proj_grid_name IN "
                             f"({','.join('?' * len(grid_names))})", grid_names):
        assert url.startswith("https://cdn.proj.org/"), url
    return grids, old


def encode_steps(steps, ell_index, grid_index, helmert):
    """Steps as u32s: the kind in bits 0 to 2, inverse in bit 3, and from bit 4 the ellipsoid's,
    grid's or Helmert values' index."""
    out = []
    for kind, inv, v in steps:
        if kind == STEP_CART:
            val = ell_index[v]
        elif kind == STEP_GRID:
            val = grid_index[v]
        else:
            val = helmert.setdefault(tuple(v), len(helmert))
        out.append(kind | (8 if inv else 0) | (val << 4))
    return out


def write_data(recs, pools, grids, old):
    """pkg/crs/datum_data.blood."""
    ell_index = {e: i for i, e in enumerate(ELL_NAMES)}
    grid_index = {g["name"]: i for i, g in enumerate(grids)}
    areas = {}

    def area(box):
        if box is None:
            return NONE16
        return areas.setdefault(box, len(areas))

    helmert = {}
    steps, step_start, legacy_at = [], [], []
    for r in recs:
        step_start.append(len(steps))
        steps += encode_steps(r["parsed"], ell_index, grid_index, helmert)
        legacy_at.append(len(steps))
        if r["legacy"] is not None:
            steps += encode_steps(r["legacy"], ell_index, grid_index, helmert)
    step_start.append(len(steps))
    op_area = [area(r["area"]) for r in recs]
    op_step_area = [area(r["step_area"]) for r in recs]
    grid_start, op_grids = [], []
    for r in recs:
        grid_start.append(len(op_grids))
        op_grids += [grid_index[g] for g in r["grids"]]
    grid_start.append(len(op_grids))
    pool_start, pool_ops = [], []
    for da, _ in DATUMS:
        for db, _ in DATUMS:
            for tag in ("N", "K"):
                pool_start.append(len(pool_ops))
                pool_ops += pools.get((da, db, tag), [])
    pool_start.append(len(pool_ops))
    ells = [(e, ellipsoid_params(e)) for e in ELL_NAMES]
    ident = [ELLPS[e]["b"] if "b" in ELLPS[e] else ELLPS[e]["rf"] for e in ELL_NAMES]
    out = [
        f"// Generated by tools/oracle/gen_datums.py from PROJ {pyproj.proj_version_str}. Do not edit.",
        "namespace gtx.crs",
        "",
        "/// The PROJ version the transformations and the choice among them come from.",
        f"priv const DATUM_PROJ_VERSION: str = {blood_str(pyproj.proj_version_str)}",
        "",
        blood_array("DATUM_NAMES", "str", [d for d, _ in DATUMS],
                    "The datums GroundTruth shifts between, by their short names."),
        blood_array("DATUM_CODES", "u32", [c for _, c in DATUMS], "The EPSG code of each datum's geographic CRS."),
        blood_array("ELL_NAMES", "str", ELL_NAMES,
                    "The ellipsoids the steps name, in the order PROJ looks them up in (ellps.cpp)."),
        blood_array("ELL_A", "f64", [v[0] for _, v in ells], "Each ellipsoid's semi-major axis, in meters."),
        blood_array("ELL_ES", "f64", [v[1] for _, v in ells],
                    "The first eccentricity squared, the flattening, the second eccentricity squared and the\n"
                    "reciprocal of the semi-major axis, as PROJ computes them (ell_set.cpp)."),
        blood_array("ELL_F", "f64", [v[2] for _, v in ells], ""),
        blood_array("ELL_E2S", "f64", [v[3] for _, v in ells], ""),
        blood_array("ELL_RA", "f64", [v[4] for _, v in ells], ""),
        blood_array("ELL_IDENT", "f64", ident,
                    "What PROJ knows each ellipsoid by besides its semi-major axis: its semi-minor axis where\n"
                    "`ELL_BY_B` is 1, else its inverse flattening."),
        blood_array("ELL_BY_B", "u8", [1 if "b" in ELLPS[e] else 0 for e in ELL_NAMES], ""),
        blood_array("AREAS", "f64", [v for box in areas for v in box],
                    "Areas of use, west, south, east and north in degrees, four numbers each."),
        blood_array("OP_NAMES", "str", [r["name"] for r in recs], "The transformations' names."),
        blood_array("OP_LONG_NAMES", "str", ["" if r["long"] == r["name"] else r["long"] for r in recs],
                    "The name PROJ gives a transformation inside a longer one, where it is not its own: the\n"
                    "names of its steps."),
        blood_array("OP_ACC", "f64", [r["acc"] for r in recs], "Accuracy in meters, or -1 for none given."),
        blood_array("OP_FLAT_AT", "u16", [i for i, r in enumerate(recs) if r["flat_acc"] != r["acc"]],
                    "The transformations PROJ gives another accuracy inside a longer one, the sum of their\n"
                    "steps', with those accuracies."),
        blood_array("OP_FLAT_ACC", "f64", [r["flat_acc"] for r in recs if r["flat_acc"] != r["acc"]], ""),
        blood_array("OP_FLAGS", "u16", [r["flags"] for r in recs], "`FLAG_` bits."),
        blood_array("OP_AREA", "u16", op_area, "The area of use, by index into `AREAS`, or `NONE16`."),
        blood_array("OP_STEP_AREA", "u16", op_step_area,
                    "The area of the steps, which a legacy CRS's transformation through this one takes."),
        blood_array("OP_STEPS", "u8", [r["steps"] for r in recs],
                    "The number of steps PROJ counts, and of those that are transformations."),
        blood_array("OP_TSTEPS", "u8", [r["tsteps"] for r in recs], ""),
        blood_array("OP_STEP_START", "u32", step_start,
                    "Where each transformation's steps start in `STEPS`. Its steps as PROJ writes them inside\n"
                    "a longer one follow from `OP_LEGACY_AT`, where `FLAG_LEGACY_FORM` says they differ."),
        blood_array("OP_LEGACY_AT", "u32", legacy_at, ""),
        blood_array("STEPS", "u32", steps,
                    "Steps: the `STEP_` kind in bits 0 to 2, inverse in bit 3, and from bit 4 the index of the\n"
                    "ellipsoid, the grid or the Helmert values."),
        blood_array("HELMERT", "f64", [v for vals in helmert for v in vals],
                    "Helmert values, seven each: the translations in meters, the rotations in radians and the\n"
                    "scale difference in parts per million."),
        blood_array("OP_GRID_START", "u32", grid_start, "The grids each transformation uses, into `OP_GRIDS`."),
        blood_array("OP_GRIDS", "u8", op_grids, ""),
        blood_array("GRID_NAMES", "str", [g["name"] for g in grids],
                    "The grids, by their file names on cdn.proj.org, with their sizes in bytes and SHA-256\n"
                    "hashes, and the name of an area each is used in."),
        blood_array("GRID_BYTES", "u64", [g["size"] for g in grids], ""),
        blood_array("GRID_SHA256", "str", [g["sha256"] for g in grids], ""),
        blood_array("GRID_AREAS", "str", [g["area"] for g in grids], ""),
        blood_array("GRID_OLD_NAMES", "str", [o for o, _ in old],
                    "The older names PROJ strings give some of the grids by, and the grid each is."),
        blood_array("GRID_OLD_TO", "u8", [grid_index[n] for _, n in old], ""),
        blood_array("POOL_START", "u32", pool_start,
                    "The transformations PROJ searches for each ordered pair of datums, with no grids and with\n"
                    "all: pool (a * 23 + b) * 2 + k runs from `POOL_START` to the next one in `POOL_OPS`."),
        blood_array("POOL_OPS", "u16", pool_ops, ""),
    ]
    (ROOT / "pkg" / "crs" / "datum_data.blood").write_text("\n".join(out))
    print(f"datum_data.blood: {len(recs)} operations, {len(steps)} steps, {len(helmert)} Helmert steps, "
          f"{len(areas)} areas, {len(grids)} grids, {len(pool_ops)} pool entries")


def name_hash(ns) -> int:
    """FNV-1a, 32 bits, of the names, a line each."""
    h = 0x811C9DC5
    for byte in "\n".join(ns).encode():
        h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return h


class Strings:
    """A table of strings the rows index into."""

    def __init__(self):
        self.index = {}

    def __call__(self, s: str) -> int:
        return self.index.setdefault(s.replace(" +type=crs", ""), len(self.index))


def point_values(rows, index):
    """Rows (x, y, PROJ's result or None, the operation's name or None) as the test tables."""
    pts, ops, ok = [], [], []
    for x, y, w, name in rows:
        pts += [x, y] + (list(w) if w is not None else [0.0, 0.0])
        ops.append(index[name] if name is not None else NONE16)
        ok.append(1 if w is not None else 0)
    return pts, ops, ok


def write_tests(index, pairs, areas, grids, old, projected, grid_rows, legacy_rows, string_rows, point_rows,
                legacy_points):
    """pkg/crs/datum_oracle_tests.blood."""
    di = {d: i for i, (d, _) in enumerate(DATUMS)}
    gi = {g["name"]: i for i, g in enumerate(grids)}
    old = dict(old)
    choices = []
    for (da, db), row in pairs.items():
        for k, tag in enumerate(("N", "K")):
            choices += [di[da], di[db], k, len(row[tag])] + [index[op["name"]] for op in row[tag]]
    grid_choices = []
    for g, da, db, want in grid_rows:
        grid_choices += [gi[g], di[da], di[db], len(want)] + [index[n] for n in want]
    crs = Strings()
    crs_choices, crs_names = [], []

    def tag_code(tag):
        return {"N": 0, "K": 1}[tag] if isinstance(tag, str) else 2 + gi[tag[1]]

    def base(c):
        # A projected pair's list is of names; a legacy CRS's candidate names the pool operation
        # it goes through, or None.
        if isinstance(c, str):
            return index[c]
        b = c.get("base", c["name"])
        return NONE16 if b is None else index[b]

    def available(tag):
        return set() if tag == "N" else set(gi) if tag == "K" else {tag[1]}

    for a, b, tag, got in projected + string_rows + legacy_rows:
        row = [crs(a), crs(b), tag_code(tag)]
        if got is None or any(not isinstance(c, str) and lacks_grid(c, available(tag), old) for c in got):
            # Through a grid PROJ must have and lacks: GroundTruth refuses the pair.
            crs_choices += row + [NONE16]
            crs_names.append(0)
            continue
        crs_choices += row + [len(got)] + [base(c) for c in got]
        crs_names.append(name_hash([c if isinstance(c, str) else c["name"] for c in got]))
    point_pairs, points, point_ops, point_ok = [], [], [], []
    for a, b, rows in point_rows + legacy_points:
        point_pairs += [crs(a), crs(b), len(rows)]
        pts, ops, ok = point_values(rows, index)
        points += pts
        point_ops += ops
        point_ok += ok
    out = [
        f"// Generated by tools/oracle/gen_datums.py from PROJ {pyproj.proj_version_str}. Do not edit.",
        "//",
        "// PROJ's choice of transformation between datums, and points it shifted, for the tests in",
        "// datum_tests.blood.",
        "namespace gtx.crs",
        "",
        blood_array("T_DATUM_AREAS", "f64", [v for d, _ in DATUMS for v in areas[d]],
                    "The area of use of each datum's geographic CRS, by `DATUM_NAMES`."),
        blood_array("T_CHOICES", "u16", choices,
                    "PROJ's list for each ordered pair of datums, with no grids (0) and with every grid (1):\n"
                    "the datums, 0 or 1, the count, then the transformations by index."),
        blood_array("T_GRID_CHOICES", "u16", grid_choices,
                    "PROJ's list with one grid installed: the grid, the datums, the count, the transformations."),
        blood_array("T_CRS", "str", list(crs.index),
                    "The CRSs the rows below name."),
        blood_array("T_CRS_CHOICES", "u16", crs_choices,
                    "PROJ's transformations between two CRSs, by `T_CRS`: the CRSs; no grids (0), every grid\n"
                    "(1) or grid g alone (2 + g); the count, or `NONE16` where GroundTruth refuses the pair for\n"
                    "a grid it lacks; then the transformation each goes through, or `NONE16` for one of a\n"
                    "legacy CRS's own."),
        blood_array("T_CRS_NAMES", "u32", crs_names,
                    "Each row's names of the transformations, hashed (FNV-1a of the names, a line each)."),
        blood_array("T_POINT_PAIRS", "u16", point_pairs,
                    "Points PROJ shifted with no grids installed: the CRSs and the number of points."),
        blood_array("T_POINTS", "f64", points, "Each point and PROJ's result, x, y, x' and y' (0 where PROJ gives none)."),
        blood_array("T_POINT_OPS", "u16", point_ops,
                    "The transformation each point goes through, or `NONE16`, and whether PROJ gave a result."),
        blood_array("T_POINT_OK", "u8", point_ok, ""),
    ]
    (ROOT / "pkg" / "crs" / "datum_oracle_tests.blood").write_text("\n".join(out))
    print(f"datum_oracle_tests.blood: {len(crs.index)} CRSs, {len(crs_names)} lists between them, "
          f"{len(point_ok)} points")


def write_grid_tests(index, hgrid_rows, case_rows):
    """pkg/raster/grid_oracle_tests.blood."""
    crs = Strings()
    grid_files = list(dict.fromkeys([g for g, _ in hgrid_rows] + [g for _, _, gs, _ in case_rows for g in gs]))
    hrows, hvals, hok = [], [], []
    for g, rows in hgrid_rows:
        hrows += [grid_files.index(g), len(rows)]
        for lon, lat, f, i in rows:
            hvals += [lon, lat] + (list(f) if f else [0.0, 0.0]) + (list(i) if i else [0.0, 0.0])
            hok.append((1 if f else 0) | (2 if i else 0))
    cases, cvals, cnames, cok = [], [], [], []
    names_table = Strings()
    for a, b, gs, rows in case_rows:
        cases += [crs(a), crs(b), len(gs)] + [grid_files.index(g) for g in gs] + [len(rows)]
        for x, y, w, name in rows:
            cvals += [x, y] + (list(w) if w is not None else [0.0, 0.0])
            cok.append(1 if w is not None else 0)
            cnames.append(names_table(name) if name is not None else NONE16)
    out = [
        f"// Generated by tools/oracle/gen_datums.py from PROJ {pyproj.proj_version_str}. Do not edit.",
        "//",
        "// Points PROJ shifted through the grids in tests/fixtures/grids, for the tests in shift_grid_tests.blood.",
        "namespace gtx.raster",
        "",
        blood_array("T_GRID_FILES", "str", grid_files, "The grid files, in tests/fixtures/grids."),
        blood_array("T_HGRID_ROWS", "u16", hrows,
                    "PROJ's hgridshift through each file alone: the file and the number of points."),
        blood_array("T_HGRID", "f64", hvals,
                    "Each point, then forward and inverse, lon and lat in degrees (0 where PROJ gives none)."),
        blood_array("T_HGRID_OK", "u8", hok, "Whether PROJ gave a result, forward (1) and inverse (2)."),
        blood_array("T_CASE_CRS", "str", list(crs.index), "The CRSs of the cases below."),
        blood_array("T_CASES", "u16", cases,
                    "Pairs of CRSs with grids installed: the CRSs, the number of grids, the grids, the number of\n"
                    "points."),
        blood_array("T_CASE_POINTS", "f64", cvals, "Each point and PROJ's result (0 where PROJ gives none)."),
        blood_array("T_CASE_OK", "u8", cok, "Whether PROJ gave a result."),
        blood_array("T_CASE_OP_NAMES", "str", list(names_table.index), "The transformations the points go through."),
        blood_array("T_CASE_OPS", "u16", cnames,
                    "The transformation each point goes through, by `T_CASE_OP_NAMES`, or `NONE16` where only\n"
                    "PROJ's result is checked."),
    ]
    (ROOT / "pkg" / "raster" / "grid_oracle_tests.blood").write_text("\n".join(out))
    print(f"grid_oracle_tests.blood: {len(hok)} hgridshift points, {len(cok)} points in {len(case_rows)} cases")


def write_fixtures(grid_dir: pathlib.Path):
    """tests/fixtures/grids: the fixture grids, the synthetic NTv2 file and a README with the
    grids' licenses."""
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for g in FIXTURE_GRIDS:
        shutil.copyfile(grid_dir / g, FIXTURES / g)
    write_synthetic(FIXTURES / SYNTHETIC)
    lines = ["# Grid files for the datum-shift tests", "",
             "The `.tif` files are PROJ-data's, as `gtx grids fetch` saves them from cdn.proj.org. "
             "`tools/oracle/gen_datums.py` copies them here and writes the synthetic NTv2 file.", "",
             "| File | Bytes | License |", "|---|---|---|"]
    for g in FIXTURE_GRIDS:
        lic = next(v for k, v in FIXTURE_LICENSES.items() if g.startswith(k + "_"))
        lines.append(f"| {g} | {(FIXTURES / g).stat().st_size} | {lic} |")
    lines.append(f"| {SYNTHETIC} | {(FIXTURES / SYNTHETIC).stat().st_size} | Made up by `gen_datums.py`, "
                 "a parent grid and a child grid with invented shifts |")
    (FIXTURES / "README.md").write_text("\n".join(lines) + "\n")


def unique_ops(pairs):
    return list({op["name"]: op for row in pairs.values() for op in row["Npool"] + row["Kpool"]}.values())


def datum_points(ctx, pairs, areas):
    """PROJ's crs_to_crs per point for the pairs of datums and the projected pairs, with no grids,
    against the port's choice. A projected pair's operations are named as the geographic pair's
    with the same steps."""
    bad = total = 0
    out = []
    for (da, db), row in pairs.items():
        a, b = f"EPSG:{DATUMS_CODE[da]}", f"EPSG:{DATUMS_CODE[db]}"
        nb, rows = check_points(ctx, a, b, row["N"], smallest_aoi(areas[da], areas[db]))
        bad += nb
        total += len(rows)
        out.append((a, b, rows))
    for a, b in PROJECTED_PAIRS:
        row = pairs[(datum_of_code(a), datum_of_code(b))]
        by_sig = {tuple(op["signature"]): op["name"] for op in row["Kpool"] + row["Npool"]}
        ops = [op for op in operations(ctx, a, b, GRID_DISCARD) if supported(op)]
        own = {op["name"]: by_sig[tuple(op["signature"])] for op in ops}
        nb, rows = check_points(ctx, a, b, ops, smallest_aoi(crs_area(ctx, a), crs_area(ctx, b)))
        bad += nb
        total += len(rows)
        out.append((a, b, [(x, y, w, own[n] if n is not None else None) for x, y, w, n in rows]))
    print(f"points: {total - bad}/{total} as PROJ shifts them")
    return bad, out


def legacy_by_grid(pairs, areas, extras, grid_dir):
    """check_legacy with each grid alone installed, against the datums whose transformations use
    it; the rows for the fixture grids, tagged with the grid."""
    by_grid = collections.defaultdict(set)
    for d, _ in DATUMS[1:]:
        for key in (("WGS84", d), (d, "WGS84")):
            for op in pairs[key]["Kpool"]:
                for g in op["grids"]:
                    by_grid[g].add(d)
    bad = 0
    out = []
    for g, ds in sorted(by_grid.items()):
        with tempfile.TemporaryDirectory() as tmp:
            os.symlink(grid_dir / g, pathlib.Path(tmp) / g)
            rows = [] if g in FIXTURE_GRIDS else None
            bad += check_legacy(context([tmp]), pairs, areas, extras, {g}, 8, rows, ds)
            out += [(a, b, ("G", g), got) for a, b, _, got in rows or []]
    return bad, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--grids", required=True, help="a folder of the grid files from cdn.proj.org")
    args = ap.parse_args()
    grid_dir = pathlib.Path(args.grids).resolve()
    ctx = context()
    areas = {d: crs_area(ctx, f"EPSG:{c}") for d, c in DATUMS}
    pairs = collect(ctx)
    check_steps(unique_ops(pairs))
    bad = check_geographic(ctx, pairs, areas)
    nb, projected = check_projected(ctx, pairs)
    bad += nb
    extras = legacy_extras(ctx, pairs)
    legacy_rows = []
    bad += check_legacy(ctx, pairs, areas, extras, out=legacy_rows)
    nb, rows = legacy_by_grid(pairs, areas, extras, grid_dir)
    bad += nb
    legacy_rows += rows
    bad += check_legacy_projected(ctx, pairs, extras, out=legacy_rows)
    nb, grid_rows = check_grids(pairs, areas, grid_dir)
    bad += nb
    nb, point_rows = datum_points(ctx, pairs, areas)
    bad += nb
    nb, string_rows, string_points = check_datum_strings(ctx, pairs, areas)
    bad += nb
    nb, legacy_points = check_legacy_transform(ctx, pairs, areas, extras)
    bad += nb
    write_fixtures(grid_dir)
    fctx = context([FIXTURES])
    hgrid_rows = [(g, hgrid_vectors(fctx, g)) for g in FIXTURE_GRIDS + [SYNTHETIC]]
    nb, case_rows = check_grid_cases(pairs, areas)
    bad += nb
    if bad:
        raise SystemExit("the port does not match PROJ")
    recs, index, pools = op_table(pairs, extras)
    grids, old = grid_table(recs, grid_dir)
    write_data(recs, pools, grids, old)
    write_tests(index, pairs, areas, grids, old, projected, grid_rows, legacy_rows, string_rows,
                point_rows + string_points, legacy_points)
    write_grid_tests(index, hgrid_rows, case_rows)


if __name__ == "__main__":
    main()
