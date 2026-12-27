# Natural Earth fixtures

These are the 1:110m [Natural Earth](https://www.naturalearthdata.com/) layers, trimmed to a few
attribute columns so the files stay small enough to read in a diff. The geometry is exactly as
published, including its flaws: the countries layer has two self-intersecting polygons, so
`gtx validate countries.geojson` reports errors and exits with status 1.

| File                | Features | Geometry              | From                              |
|---------------------|---------:|-----------------------|-----------------------------------|
| `countries.geojson` |      177 | Polygon, MultiPolygon | `ne_110m_admin_0_countries`       |
| `places.geojson`    |      243 | Point                 | `ne_110m_populated_places`        |
| `places.csv`        |      243 | `longitude, latitude` | the same places, as CSV           |
| `lakes.geojson`     |       24 | Polygon               | `ne_110m_lakes`                   |
| `rivers.geojson`    |       13 | LineString            | `ne_110m_rivers_lake_centerlines` |

`tools/fixtures/make_ne_fixtures.py` builds them from the GeoJSON exports in
[nvkelso/natural-earth-vector](https://github.com/nvkelso/natural-earth-vector/tree/master/geojson).

Natural Earth data is in the public domain; see its
[terms of use](https://www.naturalearthdata.com/about/terms-of-use/).
