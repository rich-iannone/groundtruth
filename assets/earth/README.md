# GroundTruth's Earth

What GroundTruth's app draws under the files it opens, built by tools/earth/make_earth.py. It is
read from here, on this computer: the app fetches nothing.

## Natural Earth

Natural Earth 5.0.0, 5.1.0, 5.1.1, 5.1.2, https://www.naturalearthdata.com/. In the public domain: "No
permission is needed to use Natural Earth. Crediting the authors is unnecessary." Made with
Natural Earth, all the same.

- countries.fgb: ne_50m_admin_0_countries, 5fed433373581fa648920435f937d95f2d3c0200e067409c6478dcdf1b853139
- country_points.fgb: the label points of ne_50m_admin_0_countries
- borders.fgb: ne_50m_admin_0_boundary_lines_land, 02f369ae10578c4ce33fc4a08f8cdd69ea11eb39b44d7923e88eb7199aaff8ea
- states.fgb: ne_50m_admin_1_states_provinces_lines, 464e762020d198257a07f5f62eb7cbfc287fccbc0a6db788d8068b49844d951e
- places.fgb: ne_10m_populated_places_simple, 2963ee08f7743f13f37d5243acd77a2f7a510e26a36c7e04b920f1b381f2b251
- lakes.fgb: ne_50m_lakes, f28d42c286d96b57a17aac2cbeb432f8c65532c20063495711fbc64e24666df3
- rivers.fgb: ne_50m_rivers_lake_centerlines, c607d9d7e7702827a7996fff6dc17b87a338c5ed3b52d12c402e0c9669cc7b56
- airports.fgb: ne_10m_airports, a29e335cb67e1e4c131ded1772e0d7074cf1c677bd27d25cf2f2c440c27d7db3
- peaks.fgb: ne_10m_geography_regions_elevation_points, c7465b5df43045c3b639ab26ce61128273c2391b597074077a55f06fe63e1c99
- regions.fgb: ne_50m_geography_regions_points, c4498acc334dc84209bdac0f3262a1762a7983ed66d50073cab17bd3435cdfb9
- seas.fgb: ne_50m_geography_marine_polys, 9e460b9fe2566d3f466d69096348953f5348bab63ce1328c94c3072b9f48eef1

## NASA Blue Marble

relief.jpg: Blue Marble Next Generation, July 2004, with topography and bathymetry, at
5400 × 2700 pixels. NASA Earth Observatory, Reto Stöckli. NASA's imagery is in the public domain.

- relief.jpg: world.topo.bathy.200407.3x5400x2700.jpg, 4f4240673a3a1b173d61b92ca4b07bac5fd17059ea5f725ba6da5a9c5386b7ba

## NOAA ETOPO 2022

elevation.tif: the heights of the land and the depths of the sea, in meters, from the ETOPO 2022
Global Relief Model's surface heights at 60 seconds of arc, averaged into cells of 10 minutes of
arc (2160 × 1080 cells) by `gtx warp --resampling average`, and kept as whole meters. NOAA National
Centers for Environmental Information, 2022: ETOPO 2022 15 Arc-Second Global Relief Model,
https://doi.org/10.25921/fd45-gt74. A work of the U.S. government, in the public domain.

- elevation.tif: ETOPO_2022_v1_60s_N90W180_surface.tif, 9d27d4b8ea8e76977e2988bca667d7c8fa68b927355feffcddd6b4875a7fd08e
