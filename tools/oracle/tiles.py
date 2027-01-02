"""Check gtx's vector tiles against the specifications and against GDAL, end to end: `gtx publish`
writes each case's PMTiles archive with build/gtx, GDAL's PMTiles driver writes one of the same
layer, with the same zooms, grid, margin and simplification, and each is read here and by GDAL.

The unit tests in pkg/tiles read what gtx.tiles writes with its own reader. This reads it with
another, written here from the specifications, on Natural Earth's fixtures (tests/fixtures/ne/) at
zooms 0 to 5, and checks:

- spec: each archive, to PMTiles 3's specification: the header's counts, zooms, bounds and center
  against what the directories hold; the root directory within the first 16,384 bytes, and no
  section over another; the entries of the directories in the order of their tile ids, none over
  the next, the root's pointing to leaf directories where it would be too big; the tiles' bytes in
  that order with no gaps, as a clustered archive has them; and the metadata's `vector_layers`,
  naming each layer and field the tiles have, with its type. Each tile, to Mapbox Vector Tile
  2.1's: each layer's version, name and extent, and no two layers of one name; each feature's
  type, tags and geometry; the commands each type may have, no LineTo that does not move, and no
  ring closed on its first point again; each ring's area, not 0, and its winding, exteriors
  positive by the surveyor's formula in the tile's grid and holes negative, a polygon starting with
  an exterior; and each polygon valid, as OGR finds it. Tile ids are turned into zooms, columns and
  rows along the Hilbert curve the specification gives, and the turning is checked both ways for
  every tile to zoom 8.
- read: GDAL opens the archive and finds its layers, with their fields; and at each zoom, the
  features decoded here, with their values, areas, lengths and points.
- fields: each feature of each tile has the fields and values of a feature of the source, and each
  field of the source is in `vector_layers`, with the type of its values.
- shape: at each zoom, the tiles' features, cut to their tiles' edges and put back together, are
  compared to the source's, in Web Mercator, in units of that zoom's grid (4,096 to a tile's side).
  Before the last zoom, gtx simplifies lines and rings by 2 units, and at it keeps them whole; it
  rounds each vertex to the grid, which moves it by at most √½. So a vertex in a tile is within 2
  + √½ of the source's outline before the last zoom, and within √½ at it. For polygons, the area
  between the two outlines over the source's length is how far apart they are on average, and is
  within the same bound; a feature may be left out only where each of its rings is smaller than
  16 square units, before the last zoom, or rounds to nothing, at it. For lines, the source's
  length is within the bound of the tiles' lines, but for the parts shorter than the tolerance
  before the last zoom. For points, at the last zoom, each point is in one tile, within √½ of
  where it is; before it, each is within √½ of a point of the source, and no two are in a tile's
  cell of 16 units.
- site: a web map published in a folder, drawn with docs/user_guide/styles/world.json: its
  data.pmtiles, checked as above, and its countries' labels, each inside the country it labels.

The countries are cut to zoom 8 as well, where the root directory points to leaf directories, for
the spec and read checks. GDAL's archive is checked in the same ways and shown beside gtx's, for
reference; the bar is gtx's, which is every case agreeing, or its difference explained in CAUSES.
The results go to DATA/results.json and DATA/index.html. The status is 1 when a case differs with
no cause.

Usage: python tools/oracle/tiles.py [--data DIR] [-k TEXT] [--gtx PATH]

(with GDAL 3.13's Python bindings and numpy, as conda-forge's gdal has them:
`micromamba create -p /tmp/gdal -c conda-forge gdal`, then /tmp/gdal/bin/python3; and build/gtx,
`blood build gtx.main -o build/gtx`)
"""

import argparse
import collections
import datetime
import gzip
import html
import json
import math
import pathlib
import shutil
import struct
import subprocess
import sys
import time

import numpy as np
from osgeo import gdal, ogr

gdal.UseExceptions()
ogr.UseExceptions()
# GEOS's notes on invalid polygons, which are counted here instead.
gdal.PushErrorHandler("CPLQuietErrorHandler")

ROOT = pathlib.Path(__file__).resolve().parents[2]
GTX = ROOT / "build" / "gtx"
NE = ROOT / "tests" / "fixtures" / "ne"
WORLD_STYLE = ROOT / "docs" / "user_guide" / "styles" / "world.json"

# What gtx.tiles cuts with (pkg/tiles/cut.blood), and GDAL is asked to cut with.
EXTENT = 4096
MARGIN = 64
TOLERANCE = 2.0
ROUNDING = math.sqrt(0.5)
MIN_RING_AREA = 16.0
THIN_CELL = 16
MAX_LAT = 85.0511287798066
# Web Mercator's half side, in meters.
HALF = math.pi * 6378137.0

# The cases: each a layer of the fixtures, cut from zoom 0 to its last; `shape` when the tiles'
# shapes are compared to the source's.
CASES = [
    {"name": "countries", "layer": "countries", "kind": "polygon", "max_zoom": 5, "shape": True},
    {"name": "lakes", "layer": "lakes", "kind": "polygon", "max_zoom": 5, "shape": True},
    {"name": "rivers", "layer": "rivers", "kind": "line", "max_zoom": 5, "shape": True},
    {"name": "places", "layer": "places", "kind": "point", "max_zoom": 5, "shape": True},
    {"name": "countries to zoom 8", "layer": "countries", "kind": "polygon", "max_zoom": 8, "shape": False},
]

# The kinds of layer each source of the site is.
SITE_LAYERS = {"countries": "polygon", "lakes": "polygon", "rivers": "line", "places": "point"}

# What the differences found are, when they were looked into. Each names the cases it explains,
# by a part of the case's name, and the check, and may name a part of the difference as well.
CAUSES = []

CHECKS = ["spec", "read", "fields", "shape"]


def gtx(*args):
    """Runs build/gtx with ARGS, and gives what it said on standard error."""
    cmd = [str(GTX), *map(str, args)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"gtx {' '.join(map(str, args))} failed with status {p.returncode}:\n{p.stderr.strip()[-2000:]}")
    return p.stderr


def gdal_archive(src, dst, name, max_zoom):
    """GDAL's archive of layer NAME from SRC, cut as gtx cuts: a grid of 4096, a margin of 64, and
    simplification of 2 units before the last zoom and none at it."""
    gdal.VectorTranslate(str(dst), str(src), format="PMTiles", layerName=name, datasetCreationOptions=[
        "MINZOOM=0", f"MAXZOOM={max_zoom}", f"EXTENT={EXTENT}", f"BUFFER={MARGIN}", f"SIMPLIFICATION={TOLERANCE:g}",
        "SIMPLIFICATION_MAX_ZOOM=0"])


# --- What is wrong ---------------------------------------------------------------------------

class Findings:
    """The breaks of the specifications found: how many of each kind, and where the first was."""

    def __init__(self):
        self.count = collections.Counter()
        self.first = {}

    def add(self, kind, where, n=1):
        self.count[kind] += n
        self.first.setdefault(kind, where)

    def items(self):
        return [{"kind": k, "count": n, "first": self.first[k]} for k, n in sorted(self.count.items())]

    def text(self):
        return "; ".join(f"{k} ({n:,}, first in {self.first[k]})" for k, n in sorted(self.count.items()))


class Broken(Exception):
    """A break that leaves nothing more to read."""


# --- PMTiles 3 -------------------------------------------------------------------------------

def varint(b, at):
    v = 0
    shift = 0
    while True:
        if at >= len(b):
            raise Broken("a varint runs past the end")
        c = b[at]
        at += 1
        v |= (c & 0x7F) << shift
        if c < 0x80:
            return v, at
        shift += 7
        if shift > 63:
            raise Broken("a varint is longer than 10 bytes")


def unpack(b, compression):
    """Bytes B, unpacked as COMPRESSION (1 for none, 2 for gzip) says."""
    if compression == 1:
        return bytes(b)
    if compression == 2:
        return gzip.decompress(b)
    raise Broken(f"compression {compression} is not read here")


def rotate(n, x, y, rx, ry):
    if ry == 0:
        if rx == 1:
            x = n - 1 - x
            y = n - 1 - y
        x, y = y, x
    return x, y


def tile_id(z, x, y):
    """Tile z/x/y's id: the tiles of the zooms before it, then its place on the zoom's Hilbert curve."""
    n = 1 << z
    d = 0
    s = n >> 1
    while s > 0:
        rx = 1 if x & s else 0
        ry = 1 if y & s else 0
        d += s * s * ((3 * rx) ^ ry)
        x, y = rotate(n, x, y, rx, ry)
        s >>= 1
    return ((1 << (2 * z)) - 1) // 3 + d


def tile_zxy(tid):
    """The zoom, column and row of tile id TID."""
    z = 0
    acc = 0
    while acc + (1 << (2 * z)) <= tid:
        acc += 1 << (2 * z)
        z += 1
    t = tid - acc
    x = y = 0
    s = 1
    while s < (1 << z):
        rx = 1 & (t // 2)
        ry = 1 & (t ^ rx)
        x, y = rotate(s, x, y, rx, ry)
        x += s * rx
        y += s * ry
        t //= 4
        s *= 2
    return z, x, y


def check_tile_ids():
    """Whether tile ids turn both ways for every tile to zoom 8, as the specification's first ids
    have them (1/0/0 is 1, 1/0/1 is 2, 1/1/1 is 3 and 1/1/0 is 4), and every id is a tile's."""
    if [tile_id(1, 0, 0), tile_id(1, 0, 1), tile_id(1, 1, 1), tile_id(1, 1, 0), tile_id(2, 0, 0)] != [1, 2, 3, 4, 5]:
        return False
    seen = set()
    for z in range(9):
        for x in range(1 << z):
            for y in range(1 << z):
                t = tile_id(z, x, y)
                if tile_zxy(t) != (z, x, y):
                    return False
                seen.add(t)
    return seen == set(range((4 ** 9 - 1) // 3))


def read_directory(b, f, where):
    """Directory B's entries: each one's tile id, run, offset and length."""
    n, at = varint(b, 0)
    ids, runs, lengths, offsets = [], [], [], []
    last = 0
    for _ in range(n):
        d, at = varint(b, at)
        last += d
        ids.append(last)
    for _ in range(n):
        r, at = varint(b, at)
        runs.append(r)
    for _ in range(n):
        v, at = varint(b, at)
        lengths.append(v)
    for i in range(n):
        v, at = varint(b, at)
        if v == 0:
            if i == 0:
                f.add("a directory's first offset is 0, which stands for the one after the entry before", where)
                offsets.append(0)
            else:
                offsets.append(offsets[-1] + lengths[i - 1])
        else:
            offsets.append(v - 1)
    if at != len(b):
        f.add("a directory has bytes after its entries", where)
    for i in range(1, n):
        if ids[i] <= ids[i - 1]:
            f.add("a directory's tile ids are not in order", where)
    return list(zip(ids, runs, offsets, lengths))


HEADER = ["root_offset", "root_length", "metadata_offset", "metadata_length", "leaves_offset", "leaves_length",
          "data_offset", "data_length", "addressed", "entries", "contents"]


class Archive:
    """A PMTiles 3 archive, read to its specification: the header, the metadata, each tile's z/x/y
    and the contents it points to, and the breaks found."""

    def __init__(self, path):
        self.path = path
        self.size = path.stat().st_size
        self.f = Findings()
        b = path.read_bytes()
        if len(b) < 127 or b[:7] != b"PMTiles" or b[7] != 3:
            raise Broken("not a PMTiles 3 archive")
        h = {n: struct.unpack_from("<Q", b, 8 + 8 * i)[0] for i, n in enumerate(HEADER)}
        h.update(clustered=b[96], internal=b[97], tile_compression=b[98], tile_type=b[99], min_zoom=b[100], max_zoom=b[101],
                 bounds=[v / 1e7 for v in struct.unpack_from("<iiii", b, 102)], center_zoom=b[118],
                 center=[v / 1e7 for v in struct.unpack_from("<ii", b, 119)])
        self.header = h
        f = self.f
        sections = [("the header", 0, 127), ("the root directory", h["root_offset"], h["root_length"]),
                    ("the metadata", h["metadata_offset"], h["metadata_length"]),
                    ("the leaf directories", h["leaves_offset"], h["leaves_length"]),
                    ("the tile data", h["data_offset"], h["data_length"])]
        for name, at, n in sections:
            if at + n > len(b):
                f.add(f"{name} runs past the end of the file", "the header")
        placed = sorted((at, at + n, name) for name, at, n in sections if n > 0)
        for (_, end, a), (at, _, c) in zip(placed, placed[1:]):
            if at < end:
                f.add("sections overlap", f"{a} and {c}")
        if max(end for _, end, _ in placed) != len(b):
            f.add("the file has bytes no section holds", "the end")
        if h["root_offset"] + h["root_length"] > 16384:
            f.add("the root directory is not within the first 16,384 bytes", "the header")
        if h["internal"] not in (1, 2):
            raise Broken(f"internal compression {h['internal']} is not read here")
        if h["tile_type"] != 1:
            f.add("the tiles are not vector tiles (type 1)", "the header")
        self.entries = []
        self.leaves = 0
        root = unpack(b[h["root_offset"]:h["root_offset"] + h["root_length"]], h["internal"])
        self.walk(b, read_directory(root, f, "the root directory"), 0)
        self.check_entries(b)
        meta = unpack(b[h["metadata_offset"]:h["metadata_offset"] + h["metadata_length"]], h["internal"]) if h["metadata_length"] else b"{}"
        try:
            self.metadata = json.loads(meta)
        except ValueError:
            f.add("the metadata is not JSON", "the metadata")
            self.metadata = {}
        if not isinstance(self.metadata, dict):
            f.add("the metadata is not a JSON object", "the metadata")
            self.metadata = {}
        self.check_metadata()
        # The tiles, each content decoded once.
        self.tiles = []
        decoded = {}
        data = b[h["data_offset"]:h["data_offset"] + h["data_length"]]
        for tid, run, off, n in self.entries:
            if (off, n) not in decoded:
                z, x, y = tile_zxy(tid)
                where = f"tile {z}/{x}/{y}"
                try:
                    raw = unpack(data[off:off + n], h["tile_compression"])
                    decoded[(off, n)] = decode_tile(raw, f, where)
                except (Broken, OSError, EOFError) as e:
                    f.add(f"a tile cannot be read: {e}", where)
                    decoded[(off, n)] = []
            for k in range(run):
                z, x, y = tile_zxy(tid + k)
                self.tiles.append((z, x, y, n, decoded[(off, n)]))
        self.check_layers()

    def walk(self, b, entries, depth):
        h = self.header
        for tid, run, off, n in entries:
            if run > 0:
                self.entries.append((tid, run, off, n))
                continue
            self.leaves += 1
            where = f"the leaf directory at tile id {tid:,}"
            if depth > 0:
                self.f.add("a leaf directory points to another", where)
            if off + n > h["leaves_length"]:
                self.f.add("a leaf directory is not within the leaf directories", where)
                continue
            at = h["leaves_offset"] + off
            leaf = read_directory(unpack(b[at:at + n], h["internal"]), self.f, where)
            if leaf and leaf[0][0] < tid:
                self.f.add("a leaf directory starts before the tile id pointing to it", where)
            self.walk(b, leaf, depth + 1)

    def check_entries(self, b):
        h = self.header
        f = self.f
        es = self.entries
        if not es:
            f.add("the archive has no tiles", "the root directory")
            return
        for (ta, ra, _, _), (tb, _, _, _) in zip(es, es[1:]):
            if tb < ta + ra:
                z, x, y = tile_zxy(tb)
                f.add("an entry's tiles run over the next entry's", f"tile {z}/{x}/{y}")
        for tid, _, off, n in es:
            if n == 0 or off + n > h["data_length"]:
                z, x, y = tile_zxy(tid)
                f.add("a tile is empty or not within the tile data", f"tile {z}/{x}/{y}")
        addressed = sum(r for _, r, _, _ in es)
        contents = len({(off, n) for _, _, off, n in es})
        for name, got in [("addressed", addressed), ("entries", len(es)), ("contents", contents)]:
            if h[name] != got:
                f.add(f"the header's count of {name} tiles is not the directories'", f"the header ({h[name]:,}, not {got:,})")
        if h["clustered"] == 1:
            end = 0
            for tid, _, off, n in es:
                if off == end:
                    end += n
                elif off > end:
                    z, x, y = tile_zxy(tid)
                    f.add("the archive is said to be clustered, and its tiles are not in order with no gaps", f"tile {z}/{x}/{y}")
                    break
            if end != h["data_length"]:
                f.add("the tile data is longer than its tiles", "the tile data")
        zs = [tile_zxy(es[0][0])[0], tile_zxy(es[-1][0] + es[-1][1] - 1)[0]]
        if [h["min_zoom"], h["max_zoom"]] != zs:
            f.add("the header's zooms are not the tiles'", f"the header ({h['min_zoom']}–{h['max_zoom']}, not {zs[0]}–{zs[1]})")
        w, s, e, n = h["bounds"]
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
            f.add("the header's bounds are not a box on the Earth", "the header")
        lon, lat = h["center"]
        if not (w <= lon <= e and s <= lat <= n and h["min_zoom"] <= h["center_zoom"] <= h["max_zoom"]):
            f.add("the header's center is not within its bounds and zooms", "the header")

    def check_metadata(self):
        f = self.f
        vl = self.metadata.get("vector_layers")
        self.declared = {}
        if not isinstance(vl, list):
            f.add("the metadata has no vector_layers", "the metadata")
            return
        for layer in vl:
            if not isinstance(layer, dict) or not isinstance(layer.get("id"), str) or not isinstance(layer.get("fields"), dict):
                f.add("a layer of vector_layers has no id or fields", "the metadata")
                continue
            if layer["id"] in self.declared:
                f.add("vector_layers names a layer twice", f"the metadata ({layer['id']})")
            self.declared[layer["id"]] = layer
            lo, hi = layer.get("minzoom", self.header["min_zoom"]), layer.get("maxzoom", self.header["max_zoom"])
            if not (self.header["min_zoom"] <= lo <= hi <= self.header["max_zoom"]):
                f.add("a layer's zooms in vector_layers are not the archive's", f"the metadata ({layer['id']})")

    def check_layers(self):
        """Whether each layer and field of the tiles is in vector_layers, with the type of its values."""
        f = self.f
        kinds = {"s": "String", "n": "Number", "b": "Boolean"}
        found = set()
        for z, x, y, _, layers in self.tiles:
            for lay in layers:
                found.add(lay["name"])
                d = self.declared.get(lay["name"])
                if d is None:
                    f.add("a layer of the tiles is not in vector_layers", f"tile {z}/{x}/{y} ({lay['name']})")
                    continue
                for k, (t, _) in lay["used"].items():
                    if k not in d["fields"]:
                        f.add("a field of the tiles is not in vector_layers", f"tile {z}/{x}/{y} ({lay['name']}.{k})")
                    elif d["fields"][k] != kinds[t]:
                        f.add("a field's values are not the type vector_layers gives", f"tile {z}/{x}/{y} ({lay['name']}.{k})")
        for name in self.declared:
            if name not in found:
                f.add("vector_layers names a layer no tile has", f"the metadata ({name})")


# --- Mapbox Vector Tile 2.1 --------------------------------------------------------------------

def fields_of(b, start, end):
    """The fields of the protocol buffer message in B[START:END]: each one's number, wire type, and
    value (a number, or the span of its bytes)."""
    at = start
    while at < end:
        key, at = varint(b, at)
        num, wire = key >> 3, key & 7
        if wire == 0:
            v, at = varint(b, at)
        elif wire == 2:
            n, at = varint(b, at)
            v = (at, at + n)
            at += n
        elif wire == 1:
            v = (at, at + 8)
            at += 8
        elif wire == 5:
            v = (at, at + 4)
            at += 4
        else:
            raise Broken(f"wire type {wire}")
        if at > end:
            raise Broken("a field runs past its message")
        yield num, wire, v


def packed(b, span):
    out = []
    at, end = span
    while at < end:
        v, at = varint(b, at)
        out.append(v)
    if at != end:
        raise Broken("a packed field runs past its end")
    return out


def unzig(n):
    return (n >> 1) ^ -(n & 1)


def norm(v):
    """A value, as a key compares it: a string, a number or a boolean, with its kind."""
    if isinstance(v, bool):
        return ("b", v)
    if isinstance(v, (int, float)):
        return ("n", float(v))
    if isinstance(v, str):
        return ("s", v)
    return ("s", json.dumps(v, separators=(",", ":")))


def key_of(props):
    """The fields and values PROPS has, with none of the fields gtx adds (`gtx:`), as a key."""
    return tuple(sorted((k, norm(v) if not isinstance(v, tuple) else v) for k, v in props.items()
                        if v is not None and not k.startswith("gtx:") and k != "mvt_id"))


def decode_value(b, span, f, where):
    set_ = []
    for num, wire, v in fields_of(b, *span):
        if num == 1 and wire == 2:
            set_.append(("s", b[v[0]:v[1]].decode("utf-8", errors="replace")))
        elif num == 2 and wire == 5:
            set_.append(("n", struct.unpack_from("<f", b, v[0])[0]))
        elif num == 3 and wire == 1:
            set_.append(("n", struct.unpack_from("<d", b, v[0])[0]))
        elif num == 4 and wire == 0:
            set_.append(("n", float(v - (1 << 64) if v >= 1 << 63 else v)))
        elif num == 5 and wire == 0:
            set_.append(("n", float(v)))
        elif num == 6 and wire == 0:
            set_.append(("n", float(unzig(v))))
        elif num == 7 and wire == 0:
            set_.append(("b", v != 0))
        else:
            f.add("a value has a field the specification does not", where)
    if len(set_) != 1:
        f.add("a value does not have exactly one of its fields", where)
    return set_[0] if set_ else ("s", "")


def decode_tile(raw, f, where):
    """Tile RAW's layers, each with its name, extent, the fields its features use and their
    features, each with its id, type, key and geometry."""
    layers = []
    for num, wire, v in fields_of(raw, 0, len(raw)):
        if num == 3 and wire == 2:
            layers.append(decode_layer(raw, v, f, where))
        else:
            f.add("a tile has a field other than its layers", where)
    if not layers:
        f.add("a tile is empty", where)
    names = [lay["name"] for lay in layers]
    if len(set(names)) != len(names):
        f.add("a tile has two layers of one name", where)
    return layers


def decode_layer(b, span, f, where):
    version = None
    name = None
    extent = None
    feats, keys, values, raw_values = [], [], [], []
    for num, wire, v in fields_of(b, *span):
        if num == 15 and wire == 0:
            version = v
        elif num == 1 and wire == 2:
            name = b[v[0]:v[1]].decode("utf-8", errors="replace")
        elif num == 2 and wire == 2:
            feats.append(v)
        elif num == 3 and wire == 2:
            keys.append(b[v[0]:v[1]].decode("utf-8", errors="replace"))
        elif num == 4 and wire == 2:
            values.append(decode_value(b, v, f, where))
            raw_values.append(bytes(b[v[0]:v[1]]))
        elif num == 5 and wire == 0:
            extent = v
        else:
            f.add("a layer has a field the specification does not", where)
    where = f"{where} ({name})"
    if version != 2:
        f.add("a layer's version is not 2", where)
    if not name:
        f.add("a layer has no name", where)
    if extent is None:
        f.add("a layer has no extent", where)
    elif extent != EXTENT:
        f.add(f"a layer's extent is not {EXTENT}", where)
    if not feats:
        f.add("a layer has no features", where)
    # The specification asks that no two keys be the same bytes, and no two values of one type:
    # a value message is its type and its bytes, so 5 as a whole number and 5 as a double differ.
    if len(set(keys)) != len(keys):
        f.add("a layer has a key twice", where)
    if len(set(raw_values)) != len(raw_values):
        f.add("a layer has a value twice", where)
    out = {"name": name or "", "extent": extent or EXTENT, "features": [], "used": {}}
    ids = set()
    for span in feats:
        feat = decode_feature(b, span, keys, values, f, where)
        if feat is None:
            continue
        if feat["id"] is not None:
            if feat["id"] in ids:
                f.add("a layer has two features of one id", where)
            ids.add(feat["id"])
        for k, v in feat["props"].items():
            out["used"][k] = v
        out["features"].append(feat)
    return out


def decode_feature(b, span, keys, values, f, where):
    fid = None
    tags = []
    kind = None
    geom = None
    for num, wire, v in fields_of(b, *span):
        if num == 1 and wire == 0:
            fid = v
        elif num == 2 and wire == 2:
            tags += packed(b, v)
        elif num == 2 and wire == 0:
            tags.append(v)
        elif num == 3 and wire == 0:
            kind = v
        elif num == 4 and wire == 2:
            geom = packed(b, v)
        else:
            f.add("a feature has a field the specification does not", where)
    if geom is None:
        f.add("a feature has no geometry", where)
        return None
    if kind not in (1, 2, 3):
        f.add("a feature's type is not point, line or polygon", where)
        return None
    props = {}
    if len(tags) % 2:
        f.add("a feature has an odd number of tags", where)
    for i in range(0, len(tags) - 1, 2):
        if tags[i] >= len(keys) or tags[i + 1] >= len(values):
            f.add("a tag is not a key or value of the layer", where)
            continue
        if keys[tags[i]] in props:
            f.add("a feature has a key twice", where)
        props[keys[tags[i]]] = values[tags[i + 1]]
    parts = decode_geometry(geom, kind, f, where)
    return {"id": fid, "type": kind, "props": props, "key": key_of(props), **parts}


def decode_geometry(ints, kind, f, where):
    """The points, lines or polygons of geometry INTS, in the tile's grid, with the commands checked
    as feature type KIND may have them."""
    x = y = 0
    cmds = []
    parts = []
    i = 0
    while i < len(ints):
        c, count = ints[i] & 7, ints[i] >> 3
        i += 1
        if c not in (1, 2, 7):
            f.add("a geometry has a command other than MoveTo, LineTo and ClosePath", where)
            return {"points": [], "lines": [], "polygons": []}
        cmds.append((c, count))
        if c == 7:
            if count != 1:
                f.add("a ClosePath's count is not 1", where)
            continue
        if count == 0:
            f.add("a MoveTo or LineTo's count is 0", where)
        if i + 2 * count > len(ints):
            f.add("a geometry's command runs past its end", where)
            return {"points": [], "lines": [], "polygons": []}
        for _ in range(count):
            dx, dy = unzig(ints[i]), unzig(ints[i + 1])
            i += 2
            if c == 2 and dx == 0 and dy == 0:
                f.add("a LineTo does not move", where)
            x += dx
            y += dy
            if c == 1:
                parts.append([(x, y)])
            elif parts:
                parts[-1].append((x, y))
            else:
                f.add("a LineTo comes before any MoveTo", where)
    for p in parts:
        for px, py in p:
            if not (-MARGIN <= px <= EXTENT + MARGIN and -MARGIN <= py <= EXTENT + MARGIN):
                f.add("a geometry reaches past the tile's margin", where)
                break
    if kind == 1:
        if len(cmds) != 1 or cmds[0][0] != 1:
            f.add("a point's geometry is not one MoveTo", where)
        return {"points": [p[0] for p in parts], "lines": [], "polygons": []}
    if kind == 2:
        ok = len(cmds) % 2 == 0 and all(cmds[k] == (1, 1) and cmds[k + 1][0] == 2 and cmds[k + 1][1] >= 1 for k in range(0, len(cmds), 2))
        if not ok:
            f.add("a line's geometry is not MoveTo and LineTo, over and over", where)
        return {"points": [], "lines": [p for p in parts if len(p) >= 2], "polygons": []}
    ok = len(cmds) % 3 == 0 and all(cmds[k] == (1, 1) and cmds[k + 1][0] == 2 and cmds[k + 1][1] >= 2 and cmds[k + 2][0] == 7
                                    for k in range(0, len(cmds), 3))
    if not ok:
        f.add("a polygon's geometry is not MoveTo, LineTo and ClosePath, over and over", where)
    polygons = []
    for ring in parts:
        if len(ring) >= 2 and ring[-1] == ring[0]:
            f.add("a ring ends on its first point", where)
        a = surveyor(ring)
        if a == 0:
            f.add("a ring's area is 0", where)
            continue
        if a > 0:
            polygons.append([ring])
        elif not polygons:
            f.add("a polygon starts with a hole", where)
        else:
            polygons[-1].append(ring)
    for poly in polygons:
        if not ogr.CreateGeometryFromWkb(wkb_polygon([np.array(r, dtype=float) for r in poly])).IsValid():
            f.add("a polygon is not valid", where)
    return {"points": [], "lines": [], "polygons": polygons}


def surveyor(ring):
    """Ring RING's area by the surveyor's formula, in the tile's grid: positive when it turns as an
    exterior ring does."""
    a = 0
    n = len(ring)
    for i in range(n):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return a / 2


# --- Geometry --------------------------------------------------------------------------------

def closed(r):
    return r if len(r) and tuple(r[0]) == tuple(r[-1]) else np.vstack([r, r[:1]])


def wkb_polygon(rings):
    out = [struct.pack("<BII", 1, 3, len(rings))]
    for r in rings:
        r = closed(np.asarray(r, dtype=float))
        out.append(struct.pack("<I", len(r)))
        out.append(np.ascontiguousarray(r, dtype="<f8").tobytes())
    return b"".join(out)


def wkb_line(pts):
    pts = np.asarray(pts, dtype=float)
    return struct.pack("<BII", 1, 2, len(pts)) + np.ascontiguousarray(pts, dtype="<f8").tobytes()


def multi(kind, parts):
    """An OGR geometry of PARTS: polygons (lists of rings), lines or points."""
    if kind == "polygon":
        b = struct.pack("<BII", 1, 6, len(parts)) + b"".join(wkb_polygon(p) for p in parts)
    elif kind == "line":
        b = struct.pack("<BII", 1, 5, len(parts)) + b"".join(wkb_line(p) for p in parts)
    else:
        b = struct.pack("<BII", 1, 4, len(parts)) + b"".join(struct.pack("<BIdd", 1, 1, x, y) for x, y in parts)
    return ogr.CreateGeometryFromWkb(b)


def dissolved(polygons):
    """POLYGONS as one geometry, with those that touch or overlap put together."""
    g = multi("polygon", polygons)
    if g.IsValid():
        return g
    try:
        return g.UnionCascaded()
    except RuntimeError:
        return g.MakeValid(["METHOD=STRUCTURE"])


def parts_of(g):
    """The polygons, lines and points of OGR geometry G, each polygon a list of rings, as arrays."""
    out = {"polygon": [], "line": [], "point": []}
    if g is None or g.IsEmpty():
        return out
    b = g.ExportToIsoWkb()

    def one(at):
        e = "<" if b[at] == 1 else ">"
        t = struct.unpack_from(e + "I", b, at + 1)[0] % 1000
        at += 5
        if t == 1:
            x, y = struct.unpack_from(e + "dd", b, at)
            if not (math.isnan(x) or math.isnan(y)):
                out["point"].append((x, y))
            return at + 16
        if t == 2:
            n = struct.unpack_from(e + "I", b, at)[0]
            out["line"].append(np.frombuffer(b, dtype=e + "f8", count=2 * n, offset=at + 4).reshape(n, 2).copy())
            return at + 4 + 16 * n
        if t == 3:
            rings = []
            k = struct.unpack_from(e + "I", b, at)[0]
            at += 4
            for _ in range(k):
                n = struct.unpack_from(e + "I", b, at)[0]
                rings.append(np.frombuffer(b, dtype=e + "f8", count=2 * n, offset=at + 4).reshape(n, 2).copy())
                at += 4 + 16 * n
            out["polygon"].append(rings)
            return at
        if t in (4, 5, 6, 7):
            n = struct.unpack_from(e + "I", b, at)[0]
            at += 4
            for _ in range(n):
                at = one(at)
            return at
        raise ValueError(f"WKB type {t} is not read here")

    one(0)
    return out


def segments(parts, kind):
    """The segments of the outlines of PARTS, each x0, y0, x1, y1."""
    segs = []
    if kind == "polygon":
        for poly in parts:
            for r in poly:
                r = closed(r)
                segs.append(np.hstack([r[:-1], r[1:]]))
    else:
        for line in parts:
            segs.append(np.hstack([line[:-1], line[1:]]))
    return np.vstack(segs) if segs else np.zeros((0, 4))


def farthest(points, segs):
    """The largest distance of POINTS from the nearest of segments SEGS."""
    if len(points) == 0:
        return 0.0
    if len(segs) == 0:
        return math.inf
    a = segs[:, 0:2]
    d = segs[:, 2:4] - a
    dd = (d * d).sum(1)
    dd[dd == 0] = 1.0
    worst = 0.0
    step = max(1, 4_000_000 // len(segs))
    for i in range(0, len(points), step):
        p = points[i:i + step, None, :]
        t = np.clip(((p - a) * d).sum(2) / dd, 0.0, 1.0)
        q = a + t[..., None] * d
        worst = max(worst, float(((p - q) ** 2).sum(2).min(1).max()))
    return math.sqrt(worst)


def nearest(points, to):
    """The distance of each of POINTS from the nearest of points TO."""
    if len(to) == 0:
        return np.full(len(points), math.inf)
    to = np.asarray(to, dtype=float)
    out = []
    for i in range(0, len(points), 1024):
        p = np.asarray(points[i:i + 1024], dtype=float)[:, None, :]
        out.append(np.sqrt(((p - to) ** 2).sum(2).min(1)))
    return np.concatenate(out) if out else np.zeros(0)


def mercator(lonlat):
    """Longitudes and latitudes as fractions of Web Mercator's square, from its top left corner."""
    lon = lonlat[:, 0]
    phi = np.radians(np.clip(lonlat[:, 1], -MAX_LAT, MAX_LAT))
    u = (lon + 180.0) / 360.0
    v = (1.0 - np.log(np.tan(phi) + 1.0 / np.cos(phi)) / math.pi) / 2.0
    return np.column_stack([u, v])


def read_source(path, kind):
    """The features of GeoJSON file PATH, each with its key and its parts, cut to Web Mercator's
    square and turned into fractions of it; and the source's fields, with the kinds of their values."""
    j = json.loads(path.read_text())
    lat = MAX_LAT
    box = ogr.CreateGeometryFromWkt(f"POLYGON ((-180 {-lat}, 180 {-lat}, 180 {lat}, -180 {lat}, -180 {-lat}))")
    fields = {}
    feats = []
    for feat in j["features"]:
        props = feat.get("properties") or {}
        for k, v in props.items():
            if v is not None:
                fields.setdefault(k, set()).add(norm(v)[0])
        if not feat.get("geometry"):
            continue
        g = ogr.CreateGeometryFromJson(json.dumps(feat["geometry"]))
        valid = g.IsValid()
        if kind == "polygon" and not valid:
            g = g.MakeValid()
        if kind != "point":
            g = g.Intersection(box)
        parts = parts_of(g)[kind]
        if kind == "polygon":
            parts = [[mercator(r) for r in poly] for poly in parts]
        elif kind == "line":
            parts = [mercator(line) for line in parts]
        else:
            parts = [tuple(mercator(np.array([p]))[0]) for p in parts if abs(p[1]) <= lat and -180 <= p[0] < 180]
        feats.append({"key": key_of(props), "props": props, "parts": parts, "valid": valid})
    return feats, fields


def scaled(parts, kind, k):
    if kind == "polygon":
        return [[r * k for r in poly] for poly in parts]
    if kind == "line":
        return [line * k for line in parts]
    return [(x * k, y * k) for x, y in parts]


def grid_parts(feat, kind, z, x, y):
    """Tile feature FEAT's parts in the grid of zoom Z, placed by its tile's column X and row Y."""
    ox, oy = x * EXTENT, y * EXTENT
    if kind == "polygon":
        return [[np.array(r, dtype=float) + (ox, oy) for r in poly] for poly in feat["polygons"]]
    if kind == "line":
        return [np.array(line, dtype=float) + (ox, oy) for line in feat["lines"]]
    return [(px + ox, py + oy) for px, py in feat["points"]]


def inside(px, py):
    return 0 < px < EXTENT and 0 < py < EXTENT


# --- Reading with GDAL -----------------------------------------------------------------------

def read_with_gdal(archive, layer, kind, fields, subset=False):
    """How GDAL's reading of LAYER of ARCHIVE differs from what is decoded here, or None; and the
    fields GDAL finds: FIELDS, or, when SUBSET, some of them, with those gtx adds (`gtx:`)."""
    try:
        ds = gdal.OpenEx(str(archive.path), gdal.OF_VECTOR, open_options=[f"ZOOM_LEVEL={archive.header['max_zoom']}"])
    except RuntimeError as e:
        return f"GDAL cannot open it: {e}", []
    names = [ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())]
    if layer not in names:
        return f"GDAL finds the layers {', '.join(names)}, not {layer}", []
    defn = ds.GetLayerByName(layer).GetLayerDefn()
    found = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
    found = [n for n in found if n != "mvt_id" and not n.startswith("gtx:")]
    if not set(found) <= set(fields) if subset else set(found) != set(fields):
        return f"GDAL finds the fields {', '.join(found)}", found
    ds = None
    for z in range(archive.header["min_zoom"], archive.header["max_zoom"] + 1):
        ds = gdal.OpenEx(str(archive.path), gdal.OF_VECTOR, open_options=[f"ZOOM_LEVEL={z}", "CLIP=NO"])
        lyr = ds.GetLayerByName(layer)
        theirs = collections.Counter()
        total = 0.0
        for feat in lyr:
            props = {k: v for k, v in feat.items().items() if k != "mvt_id"}
            theirs[key_of(props)] += 1
            g = feat.GetGeometryRef()
            total += measure_ogr(g, kind)
        mine = collections.Counter()
        m_total = 0.0
        cell = 2 * HALF / (EXTENT * (1 << z))
        for tz, x, y, _, layers in archive.tiles:
            if tz != z:
                continue
            for lay in layers:
                if lay["name"] != layer:
                    continue
                for feat in lay["features"]:
                    mine[feat["key"]] += 1
                    parts = grid_parts(feat, kind, z, x, y)
                    m_total += measure_ogr(multi(kind, parts), kind) * (cell * cell if kind == "polygon" else cell if kind == "line" else 1)
        if mine != theirs:
            return f"at zoom {z}, GDAL reads {sum(theirs.values()):,} features, and {sum(mine.values()):,} are decoded here", found
        if abs(total - m_total) > 1e-9 * max(abs(total), 1.0):
            what = {"polygon": "area", "line": "length", "point": "points"}[kind]
            return f"at zoom {z}, GDAL reads an {what} of {total:.12g}, and {m_total:.12g} is decoded here", found
    return None, found


def measure_ogr(g, kind):
    if g is None:
        return 0.0
    if kind == "polygon":
        return g.GetArea()
    if kind == "line":
        return g.Length()
    return float(max(g.GetGeometryCount(), 1)) if not g.IsEmpty() else 0.0


# --- Fields ----------------------------------------------------------------------------------

TYPES = {"s": "String", "n": "Number", "b": "Boolean"}


def check_fields(archive, layer, source, fields, subset=False):
    """How the fields of LAYER's features differ from those of SOURCE's features, or None: each
    feature's are a source feature's, or, when SUBSET, some of them; and vector_layers has each of
    the source's, with its type."""
    keys = {s["key"] for s in source}
    sets = [set(k) for k in keys]
    d = archive.declared.get(layer, {}).get("fields", {})
    d = {k: v for k, v in d.items() if not k.startswith("gtx:")}
    why = []
    if not subset:
        missing = [k for k in fields if k not in d]
        extra = [k for k in d if k not in fields]
        if missing or extra:
            why.append(f"vector_layers lacks {', '.join(missing) or 'no field'} and adds {', '.join(extra) or 'none'}")
        typed = [k for k, kinds in fields.items() if k in d and len(kinds) == 1 and d[k] != TYPES[next(iter(kinds))]]
        if typed:
            why.append(f"vector_layers gives {', '.join(typed)} another type")
    bad = 0
    n = 0
    for _, _, _, _, layers in archive.tiles:
        for lay in layers:
            if lay["name"] != layer:
                continue
            for feat in lay["features"]:
                n += 1
                if subset:
                    if not any(set(feat["key"]) <= s for s in sets):
                        bad += 1
                elif feat["key"] not in keys:
                    bad += 1
    if bad:
        why.append(f"{bad:,} of {n:,} features have fields no source feature has")
    return "; ".join(why) or None, n


# --- Shapes ----------------------------------------------------------------------------------

def shape_zoom(archive, layer, kind, source, z, last):
    """How the tiles of zoom Z put together differ from SOURCE, or None, and what was measured."""
    k = EXTENT * (1 << z)
    bound = ROUNDING if last else TOLERANCE + ROUNDING
    pieces = collections.defaultdict(list)
    vertices = collections.defaultdict(list)
    cells = collections.Counter()
    invalid = 0
    for tz, x, y, _, layers in archive.tiles:
        if tz != z:
            continue
        box = ogr.CreateGeometryFromWkb(wkb_polygon([np.array([(x * EXTENT, y * EXTENT), ((x + 1) * EXTENT, y * EXTENT),
                                                                ((x + 1) * EXTENT, (y + 1) * EXTENT), (x * EXTENT, (y + 1) * EXTENT)], dtype=float)]))
        for lay in layers:
            if lay["name"] != layer:
                continue
            for feat in lay["features"]:
                parts = grid_parts(feat, kind, z, x, y)
                if kind == "point":
                    for px, py in feat["points"]:
                        if 0 <= px < EXTENT and 0 <= py < EXTENT:
                            vertices[feat["key"]].append((px + x * EXTENT, py + y * EXTENT))
                            cells[(x, y, px // THIN_CELL, py // THIN_CELL)] += 1
                    continue
                rings = [r for poly in feat["polygons"] for r in poly] if kind == "polygon" else feat["lines"]
                for r in rings:
                    for px, py in r:
                        if inside(px, py):
                            vertices[feat["key"]].append((px + x * EXTENT, py + y * EXTENT))
                g = multi(kind, parts)
                if kind == "polygon" and not g.IsValid():
                    invalid += 1
                    g = g.MakeValid()
                pieces[feat["key"]] += parts_of(g.Intersection(box))[kind]
    by_key = collections.defaultdict(list)
    for s in source:
        by_key[s["key"]].append(s)
    m = {"features": sum(len(v) for v in pieces.values()) if kind != "point" else sum(len(v) for v in vertices.values()),
         "bound": bound, "invalid": invalid}
    unknown = [key for key in set(pieces) | set(vertices) if key not in by_key]
    why = []
    if unknown:
        why.append(f"{len(unknown)} features have fields no source feature has")
    if kind == "point":
        return point_zoom(by_key, vertices, cells, k, last, m, why)
    worst = 0.0
    apart_area = 0.0
    outline = 0.0
    covered = 0.0
    length = 0.0
    short = 0.0
    left_out = []
    for key, feats in by_key.items():
        src_parts = [p for s in feats for p in scaled(s["parts"], kind, k)]
        if not src_parts:
            continue
        segs = segments(src_parts, kind)
        worst = max(worst, farthest(np.array(vertices.get(key, []), dtype=float).reshape(-1, 2), segs))
        src = multi(kind, src_parts)
        if kind == "polygon":
            src = dissolved(src_parts)
            got = pieces.get(key)
            if not got:
                rings = [r for p in src_parts for r in p]
                if last and any(rounded_area(r) != 0 for r in rings) or not last and any(abs(ring_area(r)) >= MIN_RING_AREA for r in rings):
                    left_out.append(f"{name_of(feats[0]['props'])} ({src.GetArea():,.1f} square units)")
                apart_area += src.GetArea()
                outline += src.Boundary().Length()
                continue
            union = dissolved(got)
            apart_area += src.SymDifference(union).GetArea()
            outline += src.Boundary().Length()
        else:
            got = pieces.get(key, [])
            whole = src.Length()
            length += whole
            near = multi("line", got).Buffer(bound + 1e-6, 4) if got else None
            c = src.Intersection(near).Length() if near else 0.0
            covered += c
            # Before the last zoom, parts shorter than the tolerance are left out.
            if not last:
                short += sum(seg_length(p) for p in src_parts if seg_length(p) < TOLERANCE)
    m["farthest"] = worst
    if worst > bound + 1e-9:
        why.append(f"a vertex is {worst:.3f} units from the source's outline, past {bound:.3f}")
    if kind == "polygon":
        m["apart"] = apart_area / outline if outline else 0.0
        if m["apart"] > bound:
            why.append(f"the outlines are {m['apart']:.3f} units apart on average, past {bound:.3f}")
        if left_out:
            why.append(f"left out: {', '.join(left_out[:5])}")
        m["left_out"] = len(left_out)
    else:
        m["coverage"] = covered / length if length else 1.0
        m["uncovered"] = length - covered
        m["short"] = short
        if length - covered > short + 1e-6 * length:
            why.append(f"{length - covered:,.1f} units of the source's {length:,.0f} are not within {bound:.3f} of the tiles' lines, "
                       f"and {short:,.1f} are in parts shorter than the tolerance")
    return "; ".join(why) or None, m


def point_zoom(by_key, vertices, cells, k, last, m, why):
    worst = 0.0
    counts = 0
    wrong = 0
    shown = 0
    for key, feats in by_key.items():
        src = [p for s in feats for p in scaled(s["parts"], "point", k)]
        got = vertices.get(key, [])
        shown += len(got)
        counts += len(src)
        if got:
            worst = max(worst, float(nearest(got, src).max()))
        if last and len(got) != len(src):
            wrong += 1
    m["farthest"] = worst
    m["shown"] = shown
    m["points"] = counts
    crowded = sum(1 for n in cells.values() if n > 1)
    m["crowded"] = crowded
    if worst > ROUNDING + 1e-9:
        why.append(f"a point is {worst:.3f} units from the source's, past √½")
    if wrong:
        why.append(f"{wrong} points are not in one tile each")
    if not last and crowded:
        why.append(f"{crowded:,} cells of 16 units hold more than one point")
    return "; ".join(why) or None, m


def ring_area(r):
    x, y = r[:, 0], r[:, 1]
    return float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum() / 2)


def rounded_area(r):
    """Ring R's area when its vertices are rounded to the grid, halves up, as gtx rounds them."""
    return ring_area(np.floor(r + 0.5))


def seg_length(line):
    return float(np.sqrt((np.diff(line, axis=0) ** 2).sum(1)).sum())


def name_of(props):
    for k in ["NAME", "name", "NAME_EN", "name_en"]:
        v = props.get(k)
        if v:
            return str(v[1] if isinstance(v, tuple) else v)
    return json.dumps(props)[:40]


# --- The cases -------------------------------------------------------------------------------

def zoom_rows(archive, layer):
    """Each zoom's tiles, bytes and features of LAYER in ARCHIVE."""
    rows = {}
    for z, _, _, n, layers in archive.tiles:
        r = rows.setdefault(z, {"tiles": 0, "bytes": 0, "features": 0})
        r["tiles"] += 1
        r["bytes"] += n
        for lay in layers:
            if lay["name"] == layer:
                r["features"] += len(lay["features"])
    return rows


def bounds_cover(archive, source, kind):
    """Whether ARCHIVE's bounds hold SOURCE's features, to 1e-7°."""
    w, s, e, n = archive.header["bounds"]
    pts = []
    for feat in source:
        if kind == "polygon":
            pts += [r for poly in feat["parts"] for r in poly]
        elif kind == "line":
            pts += feat["parts"]
        else:
            pts += [np.array([p]) for p in feat["parts"]]
    if not pts:
        return True
    a = np.vstack(pts)
    lon = a[:, 0] * 360 - 180
    lat = np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * a[:, 1]))))
    return lon.min() >= w - 1e-7 and lon.max() <= e + 1e-7 and lat.min() >= s - 1e-7 and lat.max() <= n + 1e-7


def check_archive(path, layer, kind, source, fields, shape, subset=False):
    """Every check of LAYER in the archive at PATH: each check's difference or None, and the measures
    of each zoom."""
    out = {"checks": {}, "zooms": {}}
    try:
        a = Archive(path)
    except Broken as e:
        out["checks"]["spec"] = f"cannot be read: {e}"
        return out, None
    if not bounds_cover(a, source, kind):
        a.f.add("the header's bounds do not hold the source", "the header")
    out["checks"]["spec"] = a.f.text() or None
    out["findings"] = a.f.items()
    out["size"] = a.size
    out["leaves"] = a.leaves
    out["tiles"] = len(a.tiles)
    rows = zoom_rows(a, layer)
    why, _ = read_with_gdal(a, layer, kind, list(fields), subset)
    out["checks"]["read"] = why
    why, _ = check_fields(a, layer, source, fields, subset)
    out["checks"]["fields"] = why
    if shape:
        whys = []
        for z in range(a.header["min_zoom"], a.header["max_zoom"] + 1):
            w, m = shape_zoom(a, layer, kind, source, z, z == a.header["max_zoom"])
            rows.setdefault(z, {}).update(m)
            if w:
                whys.append(f"zoom {z}: {w}")
        out["checks"]["shape"] = "; ".join(whys) or None
    out["zooms"] = rows
    return out, a


def cause_for(case, check, why):
    found = []
    for c in CAUSES:
        if c["case"] in case and c["check"] == check and c.get("why", "") in why:
            found.append(c["title"])
    return "; ".join(found) or None


def verdict(name, checks):
    """Whether every check agrees, and the causes of those that differ."""
    causes = {}
    for check, why in checks.items():
        if why:
            causes[check] = cause_for(name, check, why)
    return all(v is None for v in checks.values()), causes


def run_case(c, work):
    src = NE / f"{c['layer']}.geojson"
    source, fields = read_source(src, c["kind"])
    stem = c["name"].replace(" ", "-")
    g = work / f"{stem}.gtx.pmtiles"
    w = work / f"{stem}.gdal.pmtiles"
    # Named as the layer is, so that gtx names the layer after it.
    lay = work / stem
    lay.mkdir(exist_ok=True)
    shutil.copy(src, lay / src.name)
    start = time.perf_counter()
    gtx("publish", lay / src.name, "-o", g, "--max-zoom", c["max_zoom"], "--quiet")
    gtx_s = time.perf_counter() - start
    start = time.perf_counter()
    gdal_archive(src, w, c["layer"], c["max_zoom"])
    gdal_s = time.perf_counter() - start
    mine, _ = check_archive(g, c["layer"], c["kind"], source, fields, c["shape"])
    theirs, _ = check_archive(w, c["layer"], c["kind"], source, fields, c["shape"])
    mine["seconds"], theirs["seconds"] = gtx_s, gdal_s
    agree, causes = verdict(c["name"], mine["checks"])
    return {"name": c["name"], "kind": c["kind"], "max_zoom": c["max_zoom"], "shape": c["shape"], "features": len(source),
            "gtx": mine, "gdal": theirs, "agree": agree, "causes": causes}


def run_site(work):
    """The site: the fixtures drawn with the world's style, published in a folder."""
    src = work / "site-source"
    src.mkdir(exist_ok=True)
    for name in SITE_LAYERS:
        shutil.copy(NE / f"{name}.geojson", src / f"{name}.geojson")
    shutil.copy(WORLD_STYLE, src / "style.json")
    site = work / "site"
    shutil.rmtree(site, ignore_errors=True)
    start = time.perf_counter()
    gtx("publish", "--style", src / "style.json", "-o", site, "--max-zoom", 5, "--quiet")
    seconds = time.perf_counter() - start
    path = site / "data.pmtiles"
    results = []
    archive = None
    for name, kind in SITE_LAYERS.items():
        source, fields = read_source(NE / f"{name}.geojson", kind)
        out, a = check_archive(path, name, kind, source, fields, shape=False, subset=True)
        archive = archive or a
        out["seconds"] = seconds
        out["checks"].pop("shape", None)
        results.append({"layer": name, "kind": kind, **out})
    # The labels: each within its country, to the rounding, at every zoom it is in.
    countries, _ = read_source(NE / "countries.geojson", "polygon")
    why = labels_inside(archive, countries) if archive else "the archive cannot be read"
    checks = {}
    # One archive holds the layers, so its breaks of the specifications are its first layer's.
    for r in results[1:]:
        r["checks"]["spec"] = None
    for r in results:
        for k, v in r["checks"].items():
            if v:
                checks[k] = "; ".join(x for x in [checks.get(k), f"{r['layer']}: {v}"] if x)
            else:
                checks.setdefault(k, None)
    checks["labels"] = why[0] if isinstance(why, tuple) else why
    agree, causes = verdict("site", checks)
    return {"name": "site", "layers": results, "checks": checks, "labels": why[1] if isinstance(why, tuple) else {},
            "agree": agree, "causes": causes, "seconds": seconds, "size": sum(p.stat().st_size for p in site.rglob("*") if p.is_file()),
            "files": sum(1 for p in site.rglob("*") if p.is_file())}


def labels_inside(archive, countries):
    """How the countries' labels differ from being inside their countries, or None, and what was
    measured."""
    polys = [(set(c["key"]), c["parts"]) for c in countries]
    n = 0
    outside = []
    worst = 0.0
    zooms = set()
    for z, x, y, _, layers in archive.tiles:
        k = EXTENT * (1 << z)
        for lay in layers:
            if lay["name"] != "countries:labels":
                continue
            for feat in lay["features"]:
                key = set(feat["key"])
                for px, py in feat["points"]:
                    n += 1
                    zooms.add(z)
                    gx, gy = px + x * EXTENT, py + y * EXTENT
                    best = math.inf
                    for ck, parts in polys:
                        if not key <= ck:
                            continue
                        g = multi("polygon", scaled(parts, "polygon", k))
                        p = ogr.CreateGeometryFromWkb(struct.pack("<BIdd", 1, 1, gx, gy))
                        best = min(best, 0.0 if g.Contains(p) else g.Distance(p))
                    worst = max(worst, best)
                    if best > ROUNDING + 1e-9:
                        outside.append(f"{name_of(feat['props'])} at {z}/{x}/{y}")
    m = {"labels": n, "farthest": worst, "zooms": sorted(zooms)}
    if n == 0:
        return "the site has no countries' labels", m
    if outside:
        return f"{len(outside):,} of {n:,} labels are outside their countries: {', '.join(outside[:5])}", m
    return None, m


# --- The report ------------------------------------------------------------------------------

def fmt_bytes(n):
    return f"{n / 1e6:.2f} MB" if n >= 1e6 else f"{n / 1e3:.1f} kB"


def num(v, digits=3):
    if v is None:
        return "—"
    if isinstance(v, float):
        return "∞" if math.isinf(v) else f"{v:.{digits}f}"
    return f"{v:,}"


def mark(why, cause):
    if not why:
        return "<span class='ok'>agrees</span>"
    if cause:
        return f"<span class='explained'>explained</span>"
    return "<span class='bad'>differs</span>"


def zoom_table(r):
    kind = r["kind"]
    g, w = r["gtx"]["zooms"], r["gdal"]["zooms"]
    head = ["Zoom", "Tiles", "Bytes", "Features"]
    if r["shape"]:
        if kind == "polygon":
            head += ["Apart on average", "Farthest vertex", "Bound", "Invalid", "Left out"]
        elif kind == "line":
            head += ["Within the bound", "Farthest vertex", "Bound"]
        else:
            head += ["Points shown", "Farthest", "Crowded cells"]
    rows = []
    for z in sorted(set(g) | set(w)):
        a, b = g.get(z, {}), w.get(z, {})

        def both(key, fmt=num):
            return f"<td class='n'>{fmt(a.get(key))}</td><td class='n dim'>{fmt(b.get(key))}</td>"

        cells = f"<td class='n'>{z}</td>" + both("tiles") + both("bytes", lambda v: fmt_bytes(v) if v is not None else "—") + both("features")
        if r["shape"]:
            if kind == "polygon":
                cells += both("apart") + both("farthest") + f"<td class='n'>{num(a.get('bound'))}</td>" + both("invalid") + both("left_out")
            elif kind == "line":
                cells += both("coverage", lambda v: f"{100 * v:.3f}%" if v is not None else "—") + both("farthest") + f"<td class='n'>{num(a.get('bound'))}</td>"
            else:
                cells += both("shown") + both("farthest") + both("crowded")
        rows.append(f"<tr>{cells}</tr>")
    ths = "".join(f"<th colspan='2'>{h}</th>" if h not in ("Zoom", "Bound") else f"<th>{h}</th>" for h in head)
    sub = "".join("<th>gtx</th><th class='dim'>GDAL</th>" if h not in ("Zoom", "Bound") else "<th></th>" for h in head)
    return f"<table><thead><tr>{ths}</tr><tr>{sub}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def report(data, meta, results, site):
    passed = True
    rows = []
    sections = []
    for r in results:
        ok = r["agree"] or all(r["causes"].get(k) for k, v in r["gtx"]["checks"].items() if v)
        passed &= ok
        g, w = r["gtx"], r["gdal"]
        cells = "".join(f"<td>{mark(g['checks'].get(k), r['causes'].get(k))}</td>" if k in g["checks"] else "<td class='dim'>—</td>" for k in CHECKS)
        rows.append(f"<tr class='{'' if ok else 'bad'}'><td>{html.escape(r['name'])}</td><td>{r['kind']}</td><td class='n'>0–{r['max_zoom']}</td>"
                    f"<td class='n'>{g.get('tiles', 0):,}</td><td class='n'>{fmt_bytes(g.get('size', 0))}</td><td class='n'>{g['seconds']:.2f}</td>"
                    f"<td class='n dim'>{w.get('tiles', 0):,}</td><td class='n dim'>{fmt_bytes(w.get('size', 0))}</td><td class='n dim'>{w['seconds']:.2f}</td>{cells}</tr>")
        notes = []
        for k in CHECKS:
            why = g["checks"].get(k)
            if why:
                c = r["causes"].get(k)
                notes.append(f"<li><b>{k}</b>: {html.escape(why)}{' — explained: ' + html.escape(c) if c else ''}</li>")
        ref = [f"<li><b>{k}</b>: {html.escape(v)}</li>" for k, v in w["checks"].items() if v]
        leaves = f" The root directory points to {g['leaves']:,} leaf directories." if g.get("leaves") else ""
        sections.append(
            f"<h2>{html.escape(r['name'])}</h2><p>{r['features']:,} features of the source, cut to zooms 0–{r['max_zoom']}.{leaves}</p>"
            + (f"<ul>{''.join(notes)}</ul>" if notes else "<p>gtx's archive agrees in every check.</p>")
            + (f"<p class='dim'>GDAL's archive, checked the same way:</p><ul class='dim'>{''.join(ref)}</ul>" if ref else "<p class='dim'>GDAL's archive agrees in every check too.</p>")
            + zoom_table(r))
    site_ok = site["agree"] or all(site["causes"].get(k) for k, v in site["checks"].items() if v)
    passed &= site_ok
    site_notes = "".join(f"<li><b>{k}</b>: {html.escape(v)}</li>" for k, v in site["checks"].items() if v)
    lab = site["labels"]
    site_rows = "".join(
        f"<tr><td>{html.escape(x['layer'])}</td><td>{x['kind']}</td>"
        + "".join(f"<td>{mark(x['checks'].get(k), None)}</td>" for k in ["spec", "read", "fields"]) + "</tr>" for x in site["layers"])
    causes = "".join(f"<li><b>{html.escape(c['title'])}.</b> {html.escape(c['text'])}</li>" for c in CAUSES)
    agree = sum(r["agree"] for r in results) + site["agree"]
    total = len(results) + 1
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Vector tiles against the specifications and GDAL</title>
<style>
body {{ font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 84rem; color: #1f2328; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: .2rem; }}
h2 {{ font-size: 1.15rem; margin-top: 2rem; }}
p.meta {{ color: #59636e; margin-top: 0; }}
table {{ border-collapse: collapse; width: 100%; margin: .5rem 0; }}
th, td {{ padding: .3rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; white-space: nowrap; vertical-align: top; }}
th {{ font-weight: 600; background: #f6f8fa; }}
td.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
.dim {{ color: #59636e; }}
tr.bad td:first-child, .bad {{ color: #cf222e; font-weight: 600; }}
.ok {{ color: #1a7f37; }}
.explained {{ color: #9a6700; }}
li {{ margin-bottom: .4rem; }}
.verdict {{ font-size: 1.1rem; margin: 1rem 0; }}
</style></head><body>
<h1>Vector tiles against the specifications and GDAL</h1>
<p class="meta">build/gtx · GDAL {html.escape(meta['gdal'])} (GEOS {html.escape(meta['geos'])}) · {html.escape(meta['at'])}</p>
<p class="verdict">{agree} of {total} cases agree, and the bar, every case agreeing or its difference explained, is <b>{'met' if passed else 'not met'}</b>.
Tile ids and z/x/y turn both ways for every tile to zoom 8: <b>{'yes' if meta['tile_ids'] else 'no'}</b>.</p>
<table><thead><tr><th>Case</th><th>Kind</th><th>Zooms</th><th>gtx tiles</th><th>gtx size</th><th>gtx s</th>
<th class='dim'>GDAL tiles</th><th class='dim'>GDAL size</th><th class='dim'>GDAL s</th>{''.join(f'<th>{k}</th>' for k in CHECKS)}</tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p>Each archive is read by a reader and decoder written here from PMTiles 3's and Mapbox Vector Tile 2.1's specifications, and by
GDAL's PMTiles driver. <b>spec</b> is every rule of both specifications; <b>read</b>, GDAL reading the layer, its fields and, at each
zoom, the features decoded here; <b>fields</b>, each feature's fields a source feature's; and <b>shape</b>, the tiles' shapes put
back together against the source's, in units of each zoom's grid (4,096 to a tile). A vertex is to be within the bound of the source's
outline: 2 + √½ before the last zoom, where gtx simplifies by 2 units and rounds to the grid, and √½ at it, where it only rounds.
<i>Apart on average</i> is the area between a polygon's outline and the source's over the source's length. GDAL's archive, written with
the same grid, margin and simplification, is shown beside gtx's in gray, for reference. The source is Natural Earth's layers at 1:110m,
in tests/fixtures/ne/.</p>
<h2>What the differences are</h2>
<ul>{causes or '<li>There are none to explain.</li>'}</ul>
<h2>The site</h2>
<p>The fixtures drawn with docs/user_guide/styles/world.json, published in a folder of {site['files']} files ({fmt_bytes(site['size'])}) in
{site['seconds']:.2f} s, and its data.pmtiles checked as above: each feature's fields some of its source feature's, as a site keeps
the fields its style and popups use. {lab.get('labels', 0):,} countries' labels, at zooms {', '.join(map(str, lab.get('zooms', [])))}:
the farthest is {num(lab.get('farthest'))} units from its country, where 0 is inside it.</p>
<table><thead><tr><th>Layer</th><th>Kind</th><th>spec</th><th>read</th><th>fields</th></tr></thead><tbody>{site_rows}</tbody></table>
{'<ul>' + site_notes + '</ul>' if site_notes else '<p>The site agrees in every check.</p>'}
{''.join(sections)}
</body></html>
"""
    (data / "index.html").write_text(page)
    return passed


def main():
    global GTX
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=str(ROOT / "build" / "tiles-check"), help="where the results go")
    ap.add_argument("-k", default="", help="only the cases whose names hold TEXT")
    ap.add_argument("--gtx", default=str(GTX), help="the gtx to check")
    args = ap.parse_args()
    GTX = pathlib.Path(args.gtx)
    if not GTX.exists():
        sys.exit(f"tiles: there is no {GTX}; build it with `blood build gtx.main -o build/gtx`")
    if tuple(int(x) for x in gdal.__version__.split(".")[:2]) < (3, 13):
        sys.exit(f"tiles: GDAL {gdal.__version__} is too old; this needs 3.13")
    data = pathlib.Path(args.data)
    work = data / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    ids = check_tile_ids()
    results = []
    for c in CASES:
        if args.k not in c["name"]:
            continue
        start = time.perf_counter()
        r = run_case(c, work)
        s = time.perf_counter() - start
        m = "ok" if r["agree"] else ("explained" if all(r["causes"].values()) else "DIFFERS")
        print(f"  {c['name']:24s} {m} ({s:.1f} s)", file=sys.stderr)
        for k, v in r["gtx"]["checks"].items():
            if v:
                print(f"      {k}: {v[:600]}", file=sys.stderr)
        results.append(r)
    site = run_site(work)
    m = "ok" if site["agree"] else ("explained" if all(site["causes"].values()) else "DIFFERS")
    print(f"  {'site':24s} {m}", file=sys.stderr)
    for k, v in site["checks"].items():
        if v:
            print(f"      {k}: {v[:600]}", file=sys.stderr)
    meta = {"gdal": gdal.__version__, "geos": f"{ogr.GetGEOSVersionMajor()}.{ogr.GetGEOSVersionMinor()}.{ogr.GetGEOSVersionMicro()}",
            "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "tile_ids": ids}
    (data / "results.json").write_text(json.dumps({"meta": meta, "cases": results, "site": site}, indent=1, default=str) + "\n")
    passed = report(data, meta, results, site) and ids
    agree = sum(r["agree"] for r in results) + site["agree"]
    print(f"tiles: {agree} of {len(results) + 1} cases agree; wrote {data / 'index.html'}", file=sys.stderr)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
