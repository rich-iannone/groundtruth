"""Do one job of tools/bench/analysis_bench.py as GeoPandas does it, and print the seconds it took.

The time is taken after the imports, from reading the inputs to writing the output, and printed
as JSON: {"seconds": S}, or {"unsupported": WHY} for a job GeoPandas cannot do. The bench times
the whole process as well.

Usage: python tools/bench/analysis_gpd.py JOB OUTPUT INPUT...
"""

import json
import pathlib
import sys
import time

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely


def read(path):
    return gpd.read_file(path, engine="pyogrio", use_arrow=True)


def write(df, path):
    df.to_file(path, driver="FlatGeobuf", engine="pyogrio")


def overlay(how):
    def job(out, a, b):
        write(gpd.overlay(read(a), read(b), how=how, keep_geom_type=True), out)

    return job


def sjoin_within(out, places, states):
    j = gpd.sjoin(read(places), read(states), how="left", predicate="within")
    write(j[~j.index.duplicated()].drop(columns="index_right"), out)


def sjoin_stats(out, countries, places):
    c = read(countries)
    p = read(places)[["POP_MAX", "geometry"]]
    j = gpd.sjoin(c, p, how="left", predicate="contains")
    c["POP_MAX_sum"] = j.groupby(level=0)["POP_MAX"].sum(min_count=1)
    write(c, out)


def nearest(places, roads):
    p = read(places)
    r = read(roads)[["geometry"]]
    j = gpd.sjoin_nearest(p, r, how="left", distance_col="near_dist")
    return j[~j.index.duplicated()], r


def near(out, places, roads):
    j, _ = nearest(places, roads)
    write(j.rename(columns={"index_right": "near_row"}), out)


def near_table(out, places, roads):
    j, r = nearest(places, roads)
    lines = shapely.shortest_line(j.geometry.values, r.geometry.values[j["index_right"].to_numpy()])
    t = gpd.GeoDataFrame({"in_row": j.index.to_numpy(), "near_row": j["index_right"].to_numpy(), "near_rank": 1, "near_dist": j["near_dist"].to_numpy()}, geometry=lines, crs=j.crs)
    write(t, out)


DISTANCES = [10_000, 25_000, 50_000]


def ring_buffer(out, places):
    p = read(places)
    disks = [p.geometry.buffer(d, quad_segs=8) for d in DISTANCES]
    frames = []
    for k, d in enumerate(DISTANCES):
        ring = disks[k] if k == 0 else disks[k].difference(disks[k - 1])
        f = p.copy()
        f["distance"] = d / 1000
        f.geometry = ring
        frames.append(f)
    write(pd.concat(frames, ignore_index=True), out)


def ring_buffer_dissolve(out, places):
    p = read(places)
    rows = []
    prev = None
    for d in DISTANCES:
        disk = p.geometry.buffer(d, quad_segs=8).union_all()
        rows.append(disk if prev is None else disk.difference(prev))
        prev = disk
    write(gpd.GeoDataFrame({"distance": [d / 1000 for d in DISTANCES]}, geometry=rows, crs=p.crs), out)


def voronoi(out, places):
    p = read(places)
    pts = shapely.get_coordinates(p.geometry.values)
    # The box gtx fills by default: the points' box, grown on each side by its larger side.
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    grow = max(x1 - x0, y1 - y0)
    box = shapely.box(x0 - grow, y0 - grow, x1 + grow, y1 + grow)
    cells = shapely.get_parts(shapely.voronoi_polygons(shapely.multipoints(pts), extend_to=box, ordered=True))
    cells = shapely.intersection(cells, box)
    if len(cells) == len(p):
        write(p.set_geometry(gpd.GeoSeries(cells, crs=p.crs, index=p.index)), out)
    else:
        write(gpd.GeoDataFrame(geometry=cells, crs=p.crs), out)


def delaunay(edges):
    def job(out, places):
        p = read(places)
        parts = shapely.get_parts(shapely.delaunay_triangles(shapely.multipoints(shapely.get_coordinates(p.geometry.values)), only_edges=edges))
        write(gpd.GeoDataFrame(geometry=parts, crs=p.crs), out)

    return job


def hull(kind):
    def job(out, states):
        s = read(states)
        s.geometry = s.geometry.convex_hull if kind == "convex" else s.geometry.concave_hull(ratio=0.3)
        write(s, out)

    return job


def hull_by(out, states):
    s = read(states)
    groups = s.groupby("admin", sort=True)
    hulls = groups.geometry.agg(lambda g: shapely.convex_hull(shapely.multipoints(shapely.get_coordinates(g.values))))
    df = gpd.GeoDataFrame({"admin": hulls.index, "count": groups.size().to_numpy()}, geometry=hulls.to_numpy(), crs=s.crs)
    write(df, out)


def split(out, roads, countries):
    r = read(roads)
    c = read(countries)
    folder = pathlib.Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    for value in sorted(c["CONTINENT"].dropna().unique()):
        part = gpd.clip(r, c[c["CONTINENT"] == value])
        if len(part):
            write(part, folder / f"{value}.fgb")


def summarize(out, countries, roads):
    c = read(countries)
    r = read(roads)[["geometry"]]
    r["road"] = np.arange(len(r))
    cut = gpd.overlay(r, c[["geometry"]].reset_index(names="country"), how="intersection", keep_geom_type=True)
    c["count"] = cut.groupby("country")["road"].nunique().reindex(c.index, fill_value=0)
    c["length"] = (cut.length / 1000).groupby(cut["country"]).sum().reindex(c.index, fill_value=0.0)
    write(c, out)


def boundary(out, states):
    s = read(states)
    s.geometry = s.geometry.boundary
    write(s, out)


def boundary_neighbors(out, states):
    # The common recipe: the edges two neighbors share, from their boundaries' intersection.
    s = read(states)[["geometry"]]
    pairs = gpd.sjoin(s, s, predicate="intersects")
    pairs = pairs[pairs.index < pairs["index_right"]]
    b = s.geometry.boundary.values
    left = pairs.index.to_numpy()
    right = pairs["index_right"].to_numpy()
    shared = shapely.line_merge(shapely.intersection(b[left], b[right]))
    df = gpd.GeoDataFrame({"left_row": left, "right_row": right}, geometry=shared, crs=s.crs)
    keep = df.geometry.geom_type.isin(["LineString", "MultiLineString"])
    write(df[keep], out)


def tabulate(out, countries, lakes):
    c = read(countries)
    # The lakes as one, so where two overlap the ground is counted once.
    lakes = gpd.GeoDataFrame(geometry=[read(lakes).geometry.union_all()], crs=c.crs)
    zones = c[["geometry"]].reset_index(names="zone_row")
    cut = gpd.overlay(lakes, zones, how="intersection", keep_geom_type=True)
    # Lambert's cylindrical equal-area projection of gtx's sphere, in km².
    sphere = "+proj=cea +R=6371008.8 +units=m +no_defs"
    area = (cut.to_crs(sphere).area / 1e6).groupby(cut["zone_row"]).sum()
    area = area[area > 0]
    zone_area = zones.to_crs(sphere).area.to_numpy() / 1e6
    rows = area.index.to_numpy()
    t = pd.DataFrame({"zone_row": rows, "area": area.to_numpy(), "percent": 100 * area.to_numpy() / zone_area[rows]})
    gpd.GeoDataFrame(t, geometry=[None] * len(t), crs=c.crs).to_file(out, driver="FlatGeobuf", engine="pyogrio", SPATIAL_INDEX="NO")


def cells_frame(cells, columns, crs):
    """The cells, each drawn as a ring of H3's corners, with COLUMNS."""
    import h3

    rings = [shapely.Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in cells]
    return gpd.GeoDataFrame({"h3": cells, **columns}, geometry=rings, crs=crs)


def h3_grid(contain, res):
    def job(out, layer):
        import h3

        df = read(layer)
        cells = set()
        for g in df.geometry.values:
            if g is not None and not g.is_empty:
                cells.update(h3.h3shape_to_cells_experimental(h3.geo_to_h3shape(g), res, contain=contain))
        write(cells_frame(sorted(cells), {}, df.crs), out)

    return job


def h3_bin(out, places):
    import h3

    p = read(places)
    xy = shapely.get_coordinates(shapely.centroid(p.geometry.values))
    p["h3"] = [h3.latlng_to_cell(y, x, 4) for x, y in xy]
    g = p.groupby("h3", sort=True).agg(count=("h3", "size"), POP_MAX_sum=("POP_MAX", "sum"))
    write(cells_frame(list(g.index), {"count": g["count"].to_numpy(), "POP_MAX_sum": g["POP_MAX_sum"].to_numpy()}, p.crs), out)


def unsupported(why):
    def job(*_):
        raise NotImplementedError(why)

    return job


JOBS = {
    "intersect": overlay("intersection"),
    "identity": overlay("identity"),
    "union": overlay("union"),
    "symmetric-difference": overlay("symmetric_difference"),
    "spatial-join within": sjoin_within,
    "spatial-join stats": sjoin_stats,
    "near": near,
    "near-table": near_table,
    "ring-buffer": ring_buffer,
    "ring-buffer dissolve": ring_buffer_dissolve,
    "voronoi": voronoi,
    "delaunay": delaunay(False),
    "delaunay edges": delaunay(True),
    "hull convex": hull("convex"),
    "hull concave": hull("concave"),
    "hull by": hull_by,
    "split": split,
    "summarize-within": summarize,
    "boundary": boundary,
    "boundary neighbors": boundary_neighbors,
    "tabulate-intersection": tabulate,
    "h3-grid": h3_grid("overlap", 5),
    "h3-grid center": h3_grid("center", 4),
    "h3-bin": h3_bin,
}


def main():
    job, out, *inputs = sys.argv[1:]
    start = time.perf_counter()
    try:
        JOBS[job](out, *inputs)
    except NotImplementedError as e:
        print(json.dumps({"unsupported": str(e)}))
        return
    print(json.dumps({"seconds": time.perf_counter() - start}))


if __name__ == "__main__":
    main()
