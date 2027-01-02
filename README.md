<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/groundtruth-logo-dark.svg">
    <img src="assets/logo/groundtruth-logo.svg" width="440" alt="GroundTruth">
  </picture>
</p>

<p align="center">
  <strong>A fast, dependency-free GIS for the desktop and the command line.</strong><br>
  Explore the Earth and your own geodata in GroundTruth, a desktop app that opens onto a globe, or
  open, check, transform and map it from a shell with <code>gtx</code>. One engine drives both, for
  people and for agents, and <code>gtx</code> records every step, so that the work can be replayed
  and trusted.
</p>

<p align="center">
  <a href="#the-desktop-app"><img
    src="https://img.shields.io/badge/desktop_app-GroundTruth-0b1f33?logo=apple&logoColor=white"
    alt="The GroundTruth desktop app"></a>
  <a href="LICENSE"><img
    src="https://img.shields.io/badge/License-MIT-blue.svg" alt="MIT license"></a>
  <a href="#stability"><img
    src="https://img.shields.io/badge/version-0.1.0-0e7490" alt="Version 0.1.0"></a>
  <a href="https://www.repostatus.org/#wip"><img
    src="https://www.repostatus.org/badges/latest/wip.svg"
    alt="Project status: WIP, initial development is in progress"></a>
  <a href="https://github.com/anomalyco/blood"><img
    src="https://img.shields.io/badge/written_in-Blood_0.0.25-a3122b" alt="Written in Blood 0.0.25"></a>
  <a href="#installation"><img
    src="https://img.shields.io/badge/dependencies-none-2ea44f"
    alt="Dependency-free"></a>
</p>

<p align="center">
  <a href="#tested-and-validated"><img
    src="https://img.shields.io/badge/tests-974_passing-2ea44f" alt="974 tests, all passing"></a>
  <a href="#tested-and-validated"><img
    src="https://img.shields.io/badge/GDAL_oracle-1%2C025_checks-5a9b3e" alt="1,025 checks against GDAL"></a>
  <a href="#tested-and-validated"><img
    src="https://img.shields.io/badge/round_trips_with_GDAL-100%25_agree-5a9b3e"
    alt="Round trips through GDAL agree on 100% of cells"></a>
  <a href="#coordinate-reference-systems"><img
    src="https://img.shields.io/badge/checked_against-PROJ_9.8.1-5a9b3e"
    alt="Projections checked against PROJ 9.8.1"></a>
  <a href="#tested-and-validated"><img
    src="https://img.shields.io/badge/checked_against-GEOS_3.14.1-5a9b3e"
    alt="Geometry checked against GEOS 3.14.1"></a>
  <a href="#the-op-log"><img
    src="https://img.shields.io/badge/deterministic-82%2F82_commands-0e7490"
    alt="82 of 82 commands give the same bytes every run"></a>
</p>

<p align="center">
  <a href="#formats"><img
    src="https://img.shields.io/badge/formats-14%2C_read_and_written-0e7490"
    alt="Fourteen formats, read and written"></a>
  <a href="#operations"><img
    src="https://img.shields.io/badge/operations-52-0e7490" alt="Fifty-two operations"></a>
  <a href="#coordinate-reference-systems"><img
    src="https://img.shields.io/badge/CRSs-39_%2B_UTM_%2B_PROJ_strings-0e7490"
    alt="39 named CRSs, the UTM zones and PROJ strings"></a>
  <a href="#coordinate-reference-systems"><img
    src="https://img.shields.io/badge/projection_methods-14-0e7490" alt="Fourteen projection methods"></a>
  <a href="#performance"><img
    src="https://img.shields.io/badge/vs_ogr2ogr-54%2F54_jobs_within_2%C3%97-f5a524"
    alt="All 54 benchmark jobs within twice ogr2ogr's time"></a>
</p>

<p align="center">
  <a href="https://rich-iannone.github.io/groundtruth/playground/"><img
    src="https://img.shields.io/badge/playground-in_the_browser-654ff0?logo=webassembly&logoColor=white"
    alt="The playground, gtx in WebAssembly"></a>
  <a href="https://rich-iannone.github.io/groundtruth/"><img
    src="https://img.shields.io/badge/docs-project_website-blue.svg" alt="Documentation"></a>
  <a href="https://rich-iannone.github.io/groundtruth/user-guide/introduction.html"><img
    src="https://img.shields.io/badge/User_Guide-17_chapters-blue" alt="User Guide"></a>
  <a href="https://github.com/rich-iannone/groundtruth/commits/main"><img
    src="https://img.shields.io/github/last-commit/rich-iannone/groundtruth" alt="Last commit"></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/hero.dark.svg">
    <img src="assets/readme/hero.light.svg" width="100%" alt="The world's countries, colored by GDP per person in six classes, morphing from one coordinate reference system to the next as the command that makes each one types in: gtx reproject world.geojson world.gpkg --to OGC:CRS84 (longitude and latitude, as the data came), then EPSG:8857 (Equal Earth, equal-area), ESRI:54030 (Robinson, a compromise) and ESRI:54009 (Mollweide, equal-area). The graticule and the edge of the world bend with the countries, and the world's cities of ten million people or more are marked in amber. Under each map, gtx reports: wrote world.gpkg (177 features).">
  </picture>
</p>

---

## Why GroundTruth

- **A desktop app that is easy from the first minute, and goes deep.** GroundTruth opens onto
  the Earth, a globe to turn, with nothing to set up: type a place to go there, zoom into its
  streets, point at anything for its fields. Drop your own files on it and they are layers to
  style, query, select, measure, check and transform, with a table, a legend, a command palette
  and every operation a click away. Each tool shows the `gtx` command that does the same, so a
  script or an agent can take up what was tried in the window. Undo anything, and keep the map as
  a project, a folder of text to open again, diff or share. See
  [The desktop app](#the-desktop-app).
- **Dependency-free.** `gtx` is one executable and the app is one application, each with all it
  needs built in, down to the font that labels the maps and, in the app, the Earth. There is
  nothing else to install.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-app.dark.webp">
    <img src="assets/readme/why-app.light.webp" width="49%" alt="GroundTruth's window on the globe over Southeast Asia, on NASA's Blue Marble imagery, with its countries, cities and seas named. The layers panel on the left keeps three bookmarks, The Great Lakes, The Alps and Southeast Asia, each with Go to, Rename and Delete, and a card over the map offers to open a file to see it over the Earth. The Inspector on the right says to point at a feature to see its fields.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-one-file.dark.webp">
    <img src="assets/readme/why-one-file.light.webp" width="49%" alt="Two cards. gtx: one executable, 9.8 MB, with 49 operations, 14 formats read and written, 39 named CRSs and PROJ strings, a geometry engine and the font that labels maps built in, and linking to libSystem alone: macOS's system library, and nothing else, no GDAL, PROJ or GEOS. GroundTruth: one application, 24 MB, with every operation in a form, the Earth offline, a globe and any projection, a table, a legend and a layout, and projects, undo and history built in, and linking to AppKit, Metal and 14 more, all 16 of them part of macOS.">
  </picture>
</p>

- **It checks your data, and it is checked.** `gtx validate` tests every geometry against the
  OGC Simple Features rules and for coordinates that are suspect without being invalid, and
  `gtx doctor` works out when a layer's CRS is wrong, and how to fix it. Every format is checked
  against GDAL, every projection against PROJ, the geometry engine against GEOS, and the checks
  against Pointblank's. See [Tested and validated](#tested-and-validated).
- **Every step is recorded.** Set `GTX_LOG` and each operation adds a line to an op log: the
  command, who ran it, when, where, and the BLAKE3 hash of every file it read and wrote.
  `gtx replay --check` runs the log again and shows that each step still makes what it made. A
  project made in the app keeps the op log of its tools, and `gtx project --replay` checks it.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-health.dark.webp">
    <img src="assets/readme/why-health.light.webp" width="49%" alt="The app's Layer view, at Info, for swapped, a layer of 243 points whose x and y were swapped: x runs from -41.29207 to 64.14346 and y from -175.22056 to 179.21665. Under Health, all 243 geometries are valid and 50 have out-of-range warnings, and the CRS check says, in red, that x and y look swapped: every x is within -90..90, as latitudes are, and y runs from -175.220564 to 179.216647, as only longitudes do. A Swap x and y button is under it. On the map beside it, the places are drawn in red where the swapped coordinates put them, far from the cities they name.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-op-log.dark.webp">
    <img src="assets/readme/why-op-log.light.webp" width="49%" alt="Four files, each with its size and its BLAKE3 hash, joined by the gtx commands that made each from the one before: countries.geojson, 310 kB; gtx filter where CONTINENT = 'Africa' made africa.gpkg, 90.1 kB; gtx area --unit km2 made africa.parquet, 30.2 kB; and gtx reproject to +proj=laea +lat_0=5 +lon_0=20 made africa.fgb, 54.9 kB. Beside them is Africa in that projection, its countries shaded by their area. Under them, gtx replay ops.jsonl --check reports: checked 3 operations of ops.jsonl: each still reads what it read, and makes what it made.">
  </picture>
</p>

- **Made for scripts and agents as well as people.** Every operation has a name, a version and
  a JSON Schema for its parameters, with hints (read-only, destructive, idempotent,
  deterministic). `gtx ops --json` lists them all, `--json` gives any report as data, and every
  error has a code that does not change.
- **Fourteen formats, read and written.** GeoJSON and GeoJSON sequences, CSV and TSV,
  shapefiles, FlatGeobuf, GeoPackage, GeoParquet, Arrow IPC files and streams, KML and KMZ, and
  GPX, with Z and M values kept wherever the format has room for them; and GeoTIFF for rasters,
  written as COGs.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-ops-json.dark.webp">
    <img src="assets/readme/why-ops-json.light.webp" width="49%" alt="A terminal. gtx ops buffer --json prints the operation as JSON, in part: its key, vector.buffer@1; its hints, deterministic true among them; and its parameters as JSON Schema, where distance is a string or a number, with the examples 25 m, 10 km, 500 ft and 2 mi, join is one of round, miter and bevel, and distance is required. Then gtx buffer rivers.geojson near.fgb with the distance 5 furlongs fails with error[param-invalid]: buffer distance is a distance, such as 25 m, 10 km, 500 ft or 2 mi, or a number in the layer's units, not 5 furlongs; and run gtx help buffer for usage.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-formats.dark.webp">
    <img src="assets/readme/why-formats.light.webp" width="49%" alt="A bar chart of the world's 177 countries in each format, written by gtx and read back with all 177 and their 17 fields, by size: KML, 403 kB; GeoJSON and GeoJSON sequence, 310 kB; GeoPackage, 274 kB; CSV and TSV, 251 kB; FlatGeobuf, 238 kB; Shapefile, a .shp and 4 more files, 227 kB; Arrow IPC file, 219 kB; Arrow IPC stream, 215 kB; GeoParquet, in amber, 125 kB; and KMZ, 96.7 kB. Under it: and GPX for points, routes and tracks, and GeoTIFF for rasters, as COGs.">
  </picture>
</p>

- **Rasters and terrain.** `gtx` warps rasters to another CRS or grid, clips them, calculates
  with their cells, reclassifies them, summarizes them within polygons, samples them at points,
  and turns them into polygons and back, and draws hillshades, slopes, aspects and contours from
  heights, each checked against GDAL. The Earth's elevation is built in, so every terrain tool
  runs with no file of your own, in a shell or in the app.
- **It reads only what it needs.** A bounding box of a FlatGeobuf file is read through its
  spatial index, and of GeoParquet through its row-group statistics, on disk or over https. A
  corner of a 14 MB file on the web costs 1.5 MB. A COG is read by the tiles a window needs, or
  from one of its overviews.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-terrain.dark.webp">
    <img src="assets/readme/why-terrain.light.webp" width="49%" alt="The western United States in an Albers projection, from the Pacific to the Great Plains: the land tinted by height from green through tan to brown, the highest ground white, and hillshaded as if lit from the northwest, with contours every 1,000 m, state lines, lakes and rivers, and Vancouver, San Francisco, Los Angeles and Denver marked. Under it are the four commands that made it: gtx raster-clip elevation.tif west.tif --bbox -134,22,-86,56; gtx warp west.tif albers.tif --to EPSG:5070 --resampling cubic; gtx hillshade albers.tif shade.tif --z 8 --edges; and gtx contour west.tif contours.geojson --interval 1000.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-remote.dark.webp">
    <img src="assets/readme/why-remote.light.webp" width="49%" alt="North America in light gray, in an equal-area projection, with New York's counties and its neighbors' in teal inside an amber box: 173 of 3,221 counties, the ones that meet the box, read through the file's spatial index. Under it is the command, gtx clip https://flatgeobuf.org/test/data/UScounties.fgb ny.fgb --bbox -80,40,-72,45, and a bar of what it fetched: 1.5 MB of 14.1 MB, in 6 requests.">
  </picture>
</p>

- **Maps in any projection, pages to print, and web maps.** `gtx render` draws SVG and PNG,
  styled with a subset of the MapLibre style specification, in any of 39 named CRSs, any UTM zone
  or any PROJ string of 14 methods. `gtx layout` lays maps out on a page, with a title, a legend, a
  scale bar, a north arrow and an inset, as a PDF with its fonts embedded, an SVG or a PNG.
  `gtx publish` cuts the same layers into vector tiles, in one PMTiles archive, with a page that
  draws them in the browser as the style says, flat or on a globe, to put on any web server or to
  open as one file.
- **It runs in a browser too.** The [Playground](https://rich-iannone.github.io/groundtruth/playground/)
  is `gtx` compiled to WebAssembly, with nothing to install.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-page.dark.webp">
    <img src="assets/readme/why-page.light.webp" width="49%" alt="Two printed pages that gtx layout drew, laid at an angle as if on a desk: Africa, a map of its countries with their names, a legend and an inset; and The Two Hemispheres, the western and the eastern hemisphere as seen from far out in space, with cities, rivers and lakes, and a legend. Under them, gtx layout hemispheres.json -o hemispheres.pdf reports: wrote hemispheres.pdf: an A4 page on its side, 297 × 210 mm, 2 maps, the first in +proj=ortho +lat_0=0 +lon_0=-80 +x_0=0 +y_0=0 +ellps=GRS80 +units=m.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/why-playground.dark.webp">
    <img src="assets/readme/why-playground.light.webp" width="49%" alt="The Playground in a browser, at rich-iannone.github.io/groundtruth/playground/: a world map with the boxes of a spatial index drawn over it, and Japan picked among Europe, Southern Africa, South America and The whole world. Beside the map: 5 of 177 countries read, the ones whose boxes touch the area; 45 of 190 boxes checked in the index, level by level from the top (1 + 12 + 32); and 21 KB of 238 KB read from the file, 9%. Found: China, Japan, North Korea, Russia and South Korea.">
  </picture>
</p>

## Installation

GroundTruth is built from source with the [Blood](https://github.com/anomalyco/blood) toolchain,
and its workspace pins Blood 0.0.25. Blood's installer puts that version in `~/.blood`, checking
the download against the release's SHA-256 sums before it unpacks anything:

```bash
curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version 0.0.25
export PATH="$HOME/.blood/bin:$PATH"
```

Add the `export` line to your shell's profile to keep it. If you have Blood already, at another
version, add this one with `blood toolchain install 0.0.25`.

Then clone the repository, fetch the Blood packages it depends on, and build `gtx`:

```bash
git clone https://github.com/rich-iannone/groundtruth.git
cd groundtruth
blood pkg fetch
blood build gtx.main -o build/gtx
export PATH="$PWD/build:$PATH"
gtx --version
```

```text
gtx 0.1.0
```

`blood pkg fetch` is needed once, after cloning. It downloads the 24 packages that `package.lock`
names, all from Blood's own repository at its 0.0.25 release, and checks each one against the hash
recorded there.

The desktop app, GroundTruth, is built the same way:

```bash
blood build gtx.app.main -o build/GroundTruth
```

It opens onto the Earth, which comes with the repository in `assets/earth`: about 12 MB of
Natural Earth's layers, NASA's Blue Marble and the heights and depths of NOAA's ETOPO 2022, all in
the public domain. The app reads it from the disk, online or not; only the street map, closer in,
is fetched. `tools/earth/make_earth.py` made it,
downloading each file and checking it against its recorded SHA-256, and makes it again, as from a
new release of Natural Earth.

On a Mac, there are three ways to install it, and each one builds it first:

```bash
app/install.sh            # into /Applications; --user installs into ~/Applications instead
app/dmg.sh --open         # a disk image, build/GroundTruth-0.1.0.dmg: drag the app onto Applications
app/bundle.sh --open      # just the app, build/GroundTruth.app, to put wherever you like
```

The disk image is the one to give to others. It is signed ad hoc unless `GROUNDTRUTH_SIGN_ID`
names a Developer ID, and notarized when `GROUNDTRUTH_NOTARY_PROFILE` names a `notarytool`
profile too. The app needs a Mac with Apple silicon and macOS 15 or later. The
[installation guide](https://rich-iannone.github.io/groundtruth/user-guide/installation.html)
covers each way in turn, how to install from the disk image in a terminal, and what to do when
macOS asks about an app from the internet.

Shell completions for bash, zsh and fish come from `gtx --completions SHELL`, and the
installation guide says where each one goes.

## The desktop app

GroundTruth is the same engine in a window, where the data can be seen, explored and worked on
further. It opens onto the Earth, as a globe to turn: Natural Earth's countries, cities, seas,
lakes and rivers over NASA's Blue Marble, all on the disk, with nothing fetched. Click a country
to see its fields, or type a place's name to go there.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-globe.dark.webp">
    <img src="assets/readme/app-globe.light.webp" width="100%" alt="GroundTruth's window, opened with no file, showing the Earth as a globe facing Europe and Africa: the Blue Marble's relief, with the borders of the countries and the names of countries, cities and seas over it. Egypt is locked in the Inspector by a click and outlined in orange, and the Inspector, picked at the toolbar's far right, gives its 22 fields from Natural Earth, such as its population, GDP, economy and income group, with buttons to zoom to it, to add it to the layers, or to add all the countries. A card in the lower left corner, under the scale bar, offers to open a file or to go to a place.">
  </picture>
</p>

Open a few files and they are layers over it, on a map drawn by GroundTruth's own renderer, in
any CRS it knows:

```bash
build/GroundTruth tests/fixtures/ne/{countries,lakes,rivers,places}.geojson
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-map.dark.webp">
    <img src="assets/readme/app-map.light.webp" width="100%" alt="GroundTruth's window. The layers panel on the left lists countries, lakes, rivers and places, with the countries' legend of five population classes under their name. The map in the middle shows the world in Equal Earth, the countries colored by population estimate in Viridis, with the places marked and labeled. The Layer view on the right, picked at the toolbar's far right and showing its Style, holds the color swatches, the field to color by, the number of classes, quantile, equal or natural breaks, six color ramps, the legend, the opacity, the labels and a filter. The status bar says how many features were drawn, and how fast.">
  </picture>
</p>

- **The Earth, built in.** Natural Earth's world at 1:50 million, with 7,342 cities and towns,
  airports, peaks, seas, lakes and rivers, under the files, over the Blue Marble or as an
  atlas's map, and its heights and depths, as a raster to add. About 12 MB, read from the disk,
  so it is all there offline.
- **The streets, down to the doorways.** Zoom in on a region and OpenStreetMap's map comes in,
  from [OpenFreeMap](https://openfreemap.org): roads by class with their names, buildings, parks,
  water and rail, then shops, cafés, stations, schools and clinics with their icons, and house
  numbers up close. Point at any of them for its fields, or add them to the layers. The tiles
  fetched are kept on the disk, and **Work Offline** draws only what is kept.
- **The basemap is data.** Point at a country, a city or a shop to see its fields in the
  Inspector, click to lock it there, and **Add to the layers** opens it, or the whole of its
  layer, as a layer of its own, to style, clip, join or export. Zoomed in, the pointer passes
  over the countries, seas and lakes much larger than the view, so Toronto's empty streets aren't
  "Canada"; small countries such as the Vatican are still found, and the Map menu turns it off.
- **Download an area.** ⌘⇧D, or a right-click, keeps an area on the computer: the view, a city
  or country from a list, or a box drawn on the map. It gets the street map as PMTiles, to zoom
  14, which the map then draws offline, and Overture's places, buildings, roads and addresses as
  GeoParquet, each ready to open as a layer.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-streets.dark.webp">
    <img src="assets/readme/app-streets.light.webp" width="49%" alt="GroundTruth's window over downtown Toronto at zoom 16, with OpenStreetMap's street map from OpenFreeMap: buildings, Front Street West and the Gardiner Expressway, the rail lines into Union Station, parks, and shops, restaurants, stations and schools marked with icons and named. The CN Tower is locked in the Inspector by a click, and the Inspector on the right gives its fields from OpenStreetMap, its class, subclass, name and rank, with buttons to zoom to it, to add it to the layers, or to add the points of interest in view. The credit in the map's corner names OpenStreetMap, OpenMapTiles and OpenFreeMap, beside a Work offline switch.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-download.dark.webp">
    <img src="assets/readme/app-download.light.webp" width="49%" alt="The Download an area sheet over Toronto at zoom 12. The area is the view, about 20 km by 14 km, named Around Toronto. Street map, Places, Buildings, and Roads and paths are switched on, and Addresses off, each with a line saying what it is. The sheet says the street map is about 11.3 MB in 174 tiles, that Overture's data is sized once its catalog is read and is at most 150 MB of each kind, and whose data each is, with the folder the areas go to and the Close and Download buttons.">
  </picture>
</p>

- **A globe to turn.** G shows the map as the globe, or flat again: drag to turn it, pinch to come
  closer, with a halo of air if you like. Selecting, measuring, the tools and exporting work on
  it as on the flat map.
- **Move around as on any map.** Drag, pinch, double-click or ⇧-drag a box to zoom, with
  buttons over the map to zoom in, out and to fit, a scale bar, and Back and Forward (⌘[ and ⌘])
  through the views moved to.
- **Go anywhere.** ⌘L takes a place's name, such as `Nairobi`, `Lake Victoria` or `LHR`, and
  goes there; or a latitude and longitude as people write them, `48.8566, 2.3522` or
  `48°51′24″N 2°21′08″E`, and centers the map there with a pin; or a scale, such as `1:50,000`.
- **Search everything.** ⌘K or `/` opens a palette that finds commands, layers, files opened
  lately, tools, projections, features, the Earth's places, and the streets and places nearby by
  name, and reads coordinates and scales to go to.
- **Bookmark a view.** ⌘D keeps the view by name, the globe or the flat map at its place and
  zoom, to go back to from the layers panel, the Map menu or the palette, from one run to the
  next.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-alps.dark.webp">
    <img src="assets/readme/app-alps.light.webp" width="49%" alt="GroundTruth's window on the flat map, in Equal Earth, over the Alps at zoom 6, the second of three bookmarks kept: the Blue Marble's relief, with the snow of the Alps from Geneva to Carinthia and the Po valley from Milan to Venice, the borders of countries and regions, the main roads of OpenStreetMap's street map in orange, and the names of countries, regions and cities, from Frankfurt and Munich down to Genoa and Florence. The layers panel on the left lists the three bookmarks under Bookmarks: The Great Lakes, on the globe at zoom 5.2, at 44.50, -83.50; The Alps, on the map at zoom 6, at 46.40, 9.50; and Southeast Asia, on the globe at zoom 3.6, at 8.00, 110.00. Each has Go to, Rename and Delete buttons.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-palette.dark.webp">
    <img src="assets/readme/app-palette.light.webp" width="49%" alt="GroundTruth's window with countries, lakes, rivers and places open over the world in Equal Earth, and the command palette open over the map with lake typed in it. The first result, picked, is Zoom to lakes, the layer of 24 areas. Then come the Earth's places: cities named for lakes, each with its state or province and country, Lakeville in Minnesota, Lake Charles in Louisiana, Lake Havasu City in Arizona, Lake City in Florida, Lake Louise in Alberta and Lake Minchumina in Alaska, and then lakes, Pukaki, Ohau, Tekapo, Taupo and Eyre South. At its foot the palette says the arrow keys choose, Enter runs and Esc closes, and that 32 more are below.">
  </picture>
</p>

- **Open files your way.** Pick them, drop them on the window, paste them with ⌘V, open them
  from the Finder, or pick one from **Open Recent** or the list the window starts with. ⌘⇧O
  opens a layer at a public https URL, such as a FlatGeobuf file on the web.
- **Style by any field.** Color a layer by a field, in three to seven classes by quantile,
  equal or natural breaks, from six ramps, with the legend drawn for it; size circles at the
  middles of its features by a field of numbers, their areas in proportion; set its opacity and
  its labels.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-url.dark.webp">
    <img src="assets/readme/app-url.light.webp" width="49%" alt="GroundTruth's window with one layer, UScounties, read from FlatGeobuf's test data at https://flatgeobuf.org/test/data/UScounties.fgb, over the southern and central United States at zoom 4.4. The counties are outlined and named, and those of six states are colored by STATE_FIPS: Texas in blue, Kansas in orange, Missouri in light blue, Kentucky in pink, Virginia in green and Georgia in gold, with the rest in gray. The legend in the layers panel lists the six codes and 'and 1 more'. The Layer view's Info on the right gives the layer's URL under its name, its 3,221 areas, its CRS, EPSG:4269 (NAD83), its extent, a Check button for its health, and its six fields.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-sized.dark.webp">
    <img src="assets/readme/app-sized.light.webp" width="49%" alt="GroundTruth's window with Natural Earth's countries in Equal Earth, drawn in sand, with a circle at the middle of each, colored by its continent and sized by its population estimate: China's and India's are the largest, in orange for Asia, and the United States', Indonesia's, Brazil's, Nigeria's and the rest are smaller. The Layer view's Style on the right has Color by set to CONTINENT, and under SIZE, Size by set to POP_EST and Largest to Medium, with the note that each circle's area is in proportion to the number, and that the areas are drawn in one color under them. The legend, here and in the layers panel, gives the continents' colors and three circles, for 1.4B, 300M and 90M.">
  </picture>
</p>

- **Rasters, colored.** A GeoTIFF opens as a layer too: one band over a color ramp, stretched
  from its lowest value to its highest, between percentiles, by standard deviations or over a
  range; three bands as red, green and blue; or the file's own palette; shaded as relief if you
  like, with its legend. Point at a cell for its values, and export a raster as a COG.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-elevation.dark.webp">
    <img src="assets/readme/app-elevation.light.webp" width="49%" alt="GroundTruth's window with the Earth's elevation open as a raster named elevation, over Central and South Asia at zoom 4, in EPSG:4326: the Tibetan Plateau and the Himalaya in white, the Tarim Basin in tan, the plains of India, Pakistan and Bangladesh in greens, and the Bay of Bengal and the Arabian Sea in blues by their depth, all shaded as the sun would light them from the northwest. The Layer view's Style on the right has Elevation, in meters picked among the nine ramps, with the note that heights are colored as they are, the same on any raster; Shading at 60%; and the legend, from 6,259 m down to -10,082 m, which the layers panel shows too. Under Drawing, Opacity is 100% and Smooth between cells is on.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-terrain.dark.webp">
    <img src="assets/readme/app-terrain.light.webp" width="49%" alt="GroundTruth's window over the same part of Asia, with two layers: the Earth's elevation, and elevation-contour, the 22,993 lines gtx contour drew on it every 1,000 m over the whole Earth, drawn in blue. They follow the coasts at 0 m, ring the Tibetan Plateau, the Tian Shan and the Tarim Basin, and trace the sea floor of the Bay of Bengal. The Tools view on the right has the Terrain group open, among the names of the nine groups, and Contours picked among its four tools: Hillshade, Slope, Aspect and Contours. Its form gives band 1, interval 1000, no levels, base 0 and the field elev, and over it a note says the tool runs on a raster, while elevation-contour, the layer now active, is a layer of features, with a button to run it on elevation.">
  </picture>
</p>

- **Point, click, select.** Point at a feature to see its fields in the Inspector; click to lock
  it there and select it, shift-click to add more, ⌘-drag a box over some, ⌥⌘-drag a lasso
  around them, or select every feature that meets a condition such as
  `POP_EST > 10000000 and CONTINENT = 'Africa'`. Selected features are drawn in front, labels
  and all.
- **The attribute table.** Every feature and field, page by page, with the selection shown in
  it; copy the selected rows as TSV, ready for a spreadsheet.
- **Measure, and keep the measurements.** Click out a line to measure its length along great
  circles, or an area and its perimeter. A double-click on the last point keeps it, as do Return
  and **Done**, or a click on an area's first point; it is named, drawn on the map and shown in the
  Measure view, where its points can be typed in as a latitude and longitude, added to, moved or
  taken out. Keep as many as you like, then rename, hide, zoom to, copy or delete them, or add
  one as a layer to export. They are kept between runs, as GeoJSON.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-table.dark.webp">
    <img src="assets/readme/app-table.light.webp" width="49%" alt="GroundTruth with Africa's 51 countries selected by the condition CONTINENT = 'Africa' and drawn in blue on the map. The attribute table under the map lists all 177 countries, with the selected rows highlighted. The Inspector on the right says how to inspect a feature, and shows the selection, with buttons to zoom to it, show it in the table, copy, export, run a tool on it or clear it.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-measure.dark.webp">
    <img src="assets/readme/app-measure.light.webp" width="49%" alt="GroundTruth's window over downtown Toronto at zoom 14, on OpenStreetMap's street map, with three measurements kept and drawn in violet, each labeled with its name and what it measures: Yonge Street from Front Street to Bloor Street, 2.78 km; the CN Tower to Union Station, 600 m; and Queen's Park, an area of 12.1 ha, which is picked and drawn bolder, with its points marked. The Measure view on the right, picked at the toolbar's far right, shows Queen's Park: its name to edit, whether it measures a line or an area, its area and perimeter, and its six points as latitudes and longitudes to edit, each with a button to take it out, and a field to add another. Under them are buttons to zoom to it, hide it, add points, copy it, add it as a layer or delete it, and the list of the three measurements kept, each with a button to hide it.">
  </picture>
</p>

- **Every operation is a tool.** The Tools view runs `gtx`'s fifty-two operations on a layer or
  a raster, in ten groups: overlaying it with another layer, joining by location, buffering it at
  one distance or several, finding the nearest features, drawing hulls, Voronoi polygons and
  Delaunay triangles, splitting it by polygons, summarizing what is within them or tabulating it
  by class, covering it with H3 cells or counting it in them, dissolving, calculating a field and
  repairing geometry among them, and for rasters, warping, clipping, calculating, zonal
  statistics, hillshades, slopes and contours. Each has a form for its
  parameters, with the other layer picked from the files open or the Earth's own, and the raster
  from those open or the Earth's elevation, and shows the `gtx` command that does the same from a
  shell, for a script or an agent to take up.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-tools.dark.webp">
    <img src="assets/readme/app-tools.light.webp" width="100%" alt="GroundTruth's window, taller than the others here, with places, rivers and countries open, over Europe, Africa and Asia. Seventeen of the 243 places are selected, those within 100 km of a river, and those in view are ringed in blue: Vienna, Bratislava, Budapest, Belgrade and Bucharest on the Danube, Cairo, Khartoum, Juba and Kampala on the Nile, Kinshasa and Brazzaville on the Congo, Dhaka on the Brahmaputra, and Vientiane and Phnom Penh on the Mekong, with the rivers drawn in blue under them. The Tools view on the right has the Proximity group open, among the names of the nine groups, and Select by location picked among its six tools, with its form under them: with set to rivers, picked from the three files open or, under Natural Earth, the Earth's own layers; the relation intersects, among the ten; and the distance 100 km. Under Run and Copy command is the same, in a shell: the gtx spatial-filter command for the places, with rivers.geojson and the distance 100 km. The status bar says 17 selected.">
  </picture>
</p>

- **Check a layer's health.** A layer's info checks its geometry and whether its coordinates fit
  its CRS, as `gtx validate` and `gtx doctor` do, and opens the tool that fixes what it finds,
  such as repairing the geometry or swapping x and y, ready to run.
- **Undo anything.** ⌘Z and ⌘⇧Z undo and redo whatever changed the map: a layer opened, a
  style, a tool run, a measurement or a bookmark. The History view lists the steps, to go back
  to any with a click, with the `gtx` command under each tool run, and copies the operations as
  a script.
- **Keep the map as a project.** ⌘S saves it as a folder of text, such as `Atlas.gt`: its layers
  by their paths, each with its style, those the tools made in its `data/` with the op log of
  how, and its view, bookmarks and measurements. Share it as a `.gtz`, a zip with the files it
  reads, and check it from a shell with `gtx project`, which can run its op log again.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-health.dark.webp">
    <img src="assets/readme/app-health.light.webp" width="49%" alt="GroundTruth's window with a layer named swapped: Natural Earth's 243 places with x and y swapped by gtx swap-xy, so that they are drawn in a tall strip from the Arctic to Antarctica, with New York and Chicago down by the Weddell Sea. The Layer view on the right shows its Info: 243 points in OGC:CRS84, x from -41.29 to 64.14 and y from -175.22 to 179.22. Under Health, Geometry says all 243 are valid, Warnings says 50 have out-of-range, and CRS says, in red, that x and y look swapped, as every x is within -90..90, as latitudes are, and y runs from -175.22 to 179.22, as only longitudes do, with a Swap x and y button under it. Under them are the Check again, Geometry report and CRS report buttons, and then the layer's 13 fields.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-project.dark.webp">
    <img src="assets/readme/app-project.light.webp" width="49%" alt="GroundTruth's window with a project, Atlas, opened over Africa in Equal Earth: the countries colored by population estimate in Viridis, the rivers, lakes and their buffers, which are hidden, and the rivers' buffers of 50 km dissolved into one area, which is the active layer. A measurement kept, Cairo to Cape Town, 7,239 km, is drawn in violet, and the layers panel lists the bookmark kept, Africa. The History view on the right, picked at the toolbar's far right, has Undo and Redo at its top, and lists how the map began, Open “Atlas”, picked, with the note that nothing has been done to it since. Under OPERATIONS 2 are the two commands of the project's op log, gtx buffer ../rivers.geojson data/rivers-buffer.geojson --distance '50 km' and gtx dissolve data/rivers-buffer.geojson data/rivers-buffer-dissolve.geojson, with a Copy as Script button, and the hint that ⌘Z undoes the last step and ⌘⇧Z redoes it. The status bar says opened “Atlas”.">
  </picture>
</p>

- **Change the projection.** On the flat map, pick any of the CRSs GroundTruth knows, or type a
  PROJ string, and the map redraws in it, the Earth too, with the world's edge and graticule.
- **Export.** Save a layer, or just the selected features, in any of twelve formats, a raster as a
  COG, or the map as a PNG; or copy the map as a picture with ⌥⌘C.
- **Lay out a page to print.** The Layout view frames the map on a page, A5 to A0 or Letter to
  Tabloid, with a title, a credit, a legend, a scale bar, a north arrow and an inset map, shows a
  preview of it, and exports it as a PDF with its fonts in it, an SVG or a PNG, as `gtx layout`
  draws its standard page.
- **Publish a web map.** **File ▸ Publish as Web Map…** makes the map a web map, as `gtx publish`
  does: its layers shown, as the window draws them, with its title and legend, over the Earth or
  not, flat or on a globe, as a folder for GitHub Pages or object storage, or as one page.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-projection.dark.webp">
    <img src="assets/readme/app-projection.light.webp" width="49%" alt="GroundTruth's window with no file open, showing the Earth on the flat map in a Lambert azimuthal equal-area projection centered on Europe, typed as the PROJ string +proj=laea +lat_0=52 +lon_0=10: the Blue Marble from Greenland and the Barents Sea down to the Sahara, with Scandinavia, the Mediterranean and the Black Sea, the borders of the countries, the graticule curving over it, and the names of countries, cities and seas. The foot of the layers panel and the status bar give the projection, and a card in the lower left corner offers to open a file or to go to a place.">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/app-layout.dark.webp">
    <img src="assets/readme/app-layout.light.webp" width="49%" alt="GroundTruth's window with a project, Africa, opened over Africa in an equal-area projection centered on it: the countries colored by population estimate in Viridis, with the rivers, lakes and places over them. A frame over the map holds Africa, from the Mediterranean to the Cape, and the map outside it is dimmed. The Layout view on the right, picked at the toolbar's far right, shows a preview of the page: 'Africa' in bold across its top, the map of the frame under it, with an inset of the whole hemisphere in its top right corner, and to its right the legend, of Places, Rivers, Lakes and the five classes of Countries by POP_EST, with a scale bar and a north arrow under it. Under the preview it says 1:54,600,000 at the map's center · 297 × 210 mm. Under PAGE, A4 and Landscape are picked; under TEXT, the title is Africa and the credit Data: Natural Earth; under ON THE PAGE, Legend, Scale bar, North arrow and Inset map are all on; and under EXPORT, 150 dpi is picked, over the buttons Export PDF…, SVG… and PNG….">
  </picture>
</p>

- **A Mac app.** Its own menus in the menu bar, a menu at the pointer on a right-click, pinch and
  smart zoom on the trackpad, and **Open With** from the Finder. The toolbar shows its tools as
  SF Symbols with their names under them, or as icons alone in rounded groups, or as text. A
  right-click on it picks which, and a tooltip names each tool and its key, or, for one grayed
  out, says why it can't be used yet. At its far right, **Inspector**, **Measure**, **Layer**,
  **Tools**, **History** and **Layout** pick what the panel at the right shows; picking the one
  shown, or ⌥⌘I, hides the panel.
- **Light and dark.** The window opens in the system's appearance, or as `--theme` says, and a
  button switches it. The map stays paper-white either way, as a printed map would.
- **Smooth with big layers.** The map is drawn a strip at a time, the strips of a slice in
  parallel, between events, so the window keeps answering while a large layer draws.

<p align="center">
  <img src="assets/readme/app-theme.light.webp" width="49%" alt="GroundTruth's window in the light theme, with the toolbar's tools as icons alone in rounded groups, over Paris at zoom 15.6 on OpenStreetMap's street map: the Louvre, the Tuileries, the Palais Royal and the Seine, with its quays and bridges, and the places of interest marked with icons and named. The Louvre Pyramid is locked in the Inspector on the right, an attraction among OpenStreetMap's points of interest, with buttons to zoom to it, to add it to the layers, or to add the points of interest in view, and its fields: class, subclass, name, Pyramide du Louvre, name_en, rank and layer.">
  <img src="assets/readme/app-theme.dark.webp" width="49%" alt="The same window in the dark theme: the toolbar, the panels and the status bar are dark, and the street map of Paris is drawn just as it is in the light theme.">
</p>

<details>
<summary>Keyboard shortcuts</summary>

| Key | Action |
|---|---|
| ⌘K or / | Search commands, layers, tools, projections, features and places |
| ⌘O | Open files, or a project |
| ⌘⇧O | Open a layer at a URL |
| ⌘V | Open the files on the clipboard |
| ⌘Z and ⌘⇧Z | Undo, and redo |
| ⌘S and ⌘⇧S | Save the map as a project, or as another |
| ⌘N | Start a new map |
| ⌘⇧D | Download an area |
| ⌘0 or 0 | Fit the map to the layers |
| ⌘= and ⌘−, or + and − | Zoom in and out |
| ⌘[ and ⌘] | Back to the view before, and forward again |
| ⌘L | Go to a place by name, or a latitude and longitude, or zoom to a scale |
| G | Show the globe, or the map flat |
| Arrow keys | Pan |
| Drag | Pan, or turn the globe |
| Click | Select a feature, and lock it in the Inspector |
| ⇧-click | Add a feature to the selection, or take it out |
| Double-click | Zoom in there; with ⌥, out; measuring, keep the measurement |
| ⇧-drag | Zoom to the box drawn |
| ⌘-drag | Select what the box drawn touches; with ⇧ too, add it |
| ⌥⌘-drag | Select what the loop drawn touches, a lasso; with ⇧ too, add it |
| Right-click | What can be done there |
| ⌘A | Select every feature of the active layer |
| ⌘C | Copy the selection as TSV |
| ⌥⌘C | Copy the map as a picture |
| Esc | Close a panel, stop measuring, let go of what the Inspector locked, or clear the selection |
| T | Show or hide the table |
| M | Measure |
| Delete | Take back the last measured point |
| Return | Keep the measurement, in the Measure view and on the map |
| ⌘1 and ⌘2 | Show the Inspector, or the Measure view |
| ⌘3, ⌘4 and ⌘5 | Show the active layer's style and info, the tools, or the history |
| ⌘6 | Lay out a page to print |
| ⌥⌘I | Show or hide the panel at the right |
| L | Show or hide the labels |
| P | Pick a projection, on the flat map |
| ⌘E | Export the layer |
| ⌘⇧E | Save the map as a picture |
| ⌘P | Export the page as PDF |
| ? | Show the shortcuts |
| ⌘Q | Quit |

</details>

<details>
<summary>The app's command line</summary>

The options open the window as they say, which is handy for scripts, for agents and for
screenshots; `--screenshot` draws the window to a PNG without showing it.

```text
usage: GroundTruth [OPTIONS] [FILE...]
       GroundTruth --screenshot PNG [--size WxH] [OPTIONS] [FILE...]
       GroundTruth --bench [--live] [--size WxH] [--points N] [FILE...]
       GroundTruth --bench --at LON,LAT,ZOOM [--live] [--size WxH] [--globe|--flat]
       GroundTruth --version
       GroundTruth --help
options, to start the window so:
  --crs CODE, --globe, --flat, --basemap imagery|map|none, --color-by FIELD,
  --where COND (select the top file's features), --pin LON,LAT,
  --at LON,LAT,ZOOM (go there, at a web map's zoom), --offline, --download, --publish,
  --elevation, --table, --health (check the top file),
  --panel inspector|measure|style|info|tools|history|layout|hidden,
  --size-by FIELD, --palette TEXT, --tool COMMAND (choose a tool), --param NAME=VALUE,
  --run (run it on the top file), --measure LON,LAT/..., --measure-area,
  --measurement N (pick the Nth measurement kept), --bookmark N, --shortcuts,
  --toolbar icon-and-text|icon-only|text-only, --large-areas skipped|found,
  --theme light|dark
A FILE is a layer's file or a GeoTIFF raster; a project, a .gt folder or the .gtz it is shared
as, which is opened alone; or the public https URL of a layer, read with no credentials, as Open
URL reads it.
```

The pictures above were taken that way, by `tools/brand/readme.py`, each twice, with
`--theme light` and `--theme dark`:

```bash
GroundTruth --screenshot app-globe.png --size 1280x800 --globe --pin 30,26
GroundTruth --screenshot app-map.png --size 1280x800 --crs EPSG:8857 --color-by POP_EST \
  --panel style places.geojson rivers.geojson lakes.geojson countries.geojson
GroundTruth --screenshot app-streets.png --size 1280x800 --basemap map \
  --at -79.3862,43.6436,16.3 --pin -79.38709,43.64256
GroundTruth --screenshot app-download.png --size 1280x800 --at -79.38,43.66,12 \
  --panel hidden --download
GroundTruth --screenshot app-alps.png --size 1280x800 --bookmark 2
GroundTruth --screenshot app-palette.png --size 1280x800 --crs EPSG:8857 --palette lake \
  places.geojson rivers.geojson lakes.geojson countries.geojson
GroundTruth --screenshot app-url.png --size 1280x800 --at -90,35,4.4 \
  --color-by STATE_FIPS --panel info https://flatgeobuf.org/test/data/UScounties.fgb
GroundTruth --screenshot app-sized.png --size 1280x800 --crs EPSG:8857 \
  --color-by CONTINENT --size-by POP_EST --panel style countries.geojson
GroundTruth --screenshot app-elevation.png --size 1280x800 --elevation --at 84,31,4 \
  --panel style
GroundTruth --screenshot app-terrain.png --size 1280x800 --elevation --at 84,31,4 \
  --tool contour --param interval=1000 --run
GroundTruth --screenshot app-table.png --size 1280x800 --where "CONTINENT = 'Africa'" \
  --table places.geojson lakes.geojson countries.geojson
GroundTruth --screenshot app-measure.png --size 1280x800 --basemap map \
  --at -79.3860,43.6560,13.9 --measurement 2
GroundTruth --screenshot app-tools.png --size 1280x1000 --at 45,-1,2.0 \
  --tool spatial-filter --param with=rivers --param "distance=100 km" --run \
  countries.geojson rivers.geojson places.geojson
GroundTruth --screenshot app-health.png --size 1280x800 --health swapped.geojson
GroundTruth --screenshot app-project.png --size 1280x800 --panel history Atlas.gt
GroundTruth --screenshot app-projection.png --size 1280x800 --flat \
  --crs "+proj=laea +lat_0=52 +lon_0=10" --at 15,53,3.3
GroundTruth --screenshot app-layout.png --size 1280x800 --panel layout Africa.gt
GroundTruth --screenshot app-theme.png --size 1280x800 --toolbar icon-only --basemap map \
  --at 2.3370,48.8610,15.6 --pin 2.33585,48.86100
```

For the measurements and the bookmarks, `readme.py` first keeps three of each in the home it
gives the app. A screenshot reads the measurements and bookmarks kept but never writes them. For
the health check, it runs `gtx swap-xy places.geojson swapped.geojson`. For the project, it runs
`gtx buffer` and `gtx dissolve` into `Atlas.gt/data` with the project's op log, and writes its
`project.json`; for the page, it writes `Africa.gt/project.json`, with the page set up.

</details>

The app goes online for public data alone, and sends no credentials: the street map's tiles from
OpenFreeMap, an area's data from Overture's public release, and the layers opened at public https
URLs, which may not carry a password, a key or a token. The
map's corner names where the streets come from, beside a **Work offline** switch. Offline, or
started with `--offline`, it draws the streets only from the tiles it has kept (up to 500 MB) and
the areas downloaded, and the Earth is always on the disk, in the app. It runs on macOS today;
Linux needs testing, and there the keys, the buttons and the palette stand in for the Mac's menus
and gestures.

## A 60-second tour

The repository's `tests/fixtures/ne` holds Natural Earth's 1:110m countries, places, lakes and
rivers, which are in the public domain, and the user guide has two map styles for them. Copy them
all to a scratch directory, and record what is done there in an op log:

```bash
mkdir ~/gt-tour
cp tests/fixtures/ne/*.geojson docs/user_guide/styles/*.json ~/gt-tour/
cd ~/gt-tour
export GTX_LOG=ops.jsonl
```

Take a first look:

```bash
gtx info countries.geojson
```

```text
countries
  features  177
  geometry  Polygon 148, MultiPolygon 29
  crs       OGC:CRS84 (WGS 84 (CRS84)), in degrees
  extent    -180, -90, 180, 83.64513
  fields    NAME        string
            NAME_LONG   string
            ADM0_A3     string
            ISO_A2      string
            ISO_A3      string
            CONTINENT   string
            REGION_UN   string
            SUBREGION   string
            POP_EST     float
            GDP_MD      int
            ECONOMY     string
            INCOME_GRP  string
            MAPCOLOR7   int
            MAPCOLOR9   int
            LABELRANK   int
            LABEL_X     float
            LABEL_Y     float
```

Check it before trusting it. Natural Earth's countries have two real flaws, and `gtx validate`
says where they are (and exits with status 1, so a script can stop there):

```bash
gtx validate countries.geojson
```

```text
countries: 177 features, 2 with errors, 177 with warnings
errors
  feature 4 "United States of America": self-intersection: a ring crosses or touches itself at -140.986, 69.712
  feature 14 "Sudan": self-intersection: a ring crosses or touches itself at 33.963393, 9.464285
warnings
  wrong-orientation: the shell runs clockwise; RFC 7946 wants counterclockwise: 177 features, the first feature 0 "Fiji"
  duplicate-points: consecutive positions repeat: 4 features, the first feature 4 "United States of America"
  wrong-orientation: a hole runs counterclockwise; RFC 7946 wants clockwise: feature 25 "South Africa"
```

Keep Africa's countries, as a GeoPackage. Measure their areas on the globe, into GeoParquet.
Then reproject them to a Lambert azimuthal equal-area projection centered on Africa, as
FlatGeobuf. Each command reads the last one's file:

```bash
gtx filter countries.geojson africa.gpkg --where "CONTINENT = 'Africa'"
gtx area africa.gpkg africa.parquet --unit km2
gtx reproject africa.parquet africa.fgb --to "+proj=laea +lat_0=5 +lon_0=20"
```

```text
kept 51 of 177 features
wrote africa.gpkg (51 features)
added `area` (km2, geodesic); the total is 30042768.91 km2
wrote africa.parquet (51 features)
wrote africa.fgb (51 features)
```

Draw it, with the lakes and rivers, which are still in longitude and latitude. The map is drawn
in the first layer's CRS:

```bash
gtx render africa.fgb lakes.geojson rivers.geojson -o africa.svg --bbox -20,-36,52,38 --width 600
```

```text
read africa.fgb: the 51 of 51 features that meet the box, all 54.9 kB of it
wrote africa.svg: 600 × 644 px, in +proj=laea +lat_0=5 +lon_0=20 +x_0=0 +y_0=0 +ellps=GRS80 +units=m
```

<p align="center">
  <img src="assets/readme/africa.svg" width="600" alt="A map of Africa's 51 countries in a Lambert azimuthal equal-area projection centered at 5° N, 20° E, each country labeled, with the Nile, the Congo and the great lakes (Victoria, Tanganyika, Malawi and Tana) drawn in blue, as gtx render drew it.">
</p>

The op log has recorded every operation, with a BLAKE3 hash of each file it read and wrote.
(`gtx render` draws a picture and is not an operation, so it is not logged.)

```bash
gtx log ops.jsonl
```

```text
ops.jsonl: 4 operations

1. gtx validate countries.geojson
   2026-12-29T21:55:15.748Z, by user, in 3 ms
   ran in /home/ana/gt-tour
   read countries.geojson: 309.9 kB, blake3 236a2661

2. gtx filter countries.geojson africa.gpkg --where 'CONTINENT = '\''Africa'\'''
   2026-12-29T21:55:15.76Z, by user, in 1 ms
   ran in /home/ana/gt-tour
   read countries.geojson: 309.9 kB, blake3 236a2661
   wrote africa.gpkg: 90.1 kB, blake3 5edc019e

3. gtx area africa.gpkg africa.parquet --unit km2
   2026-12-29T21:55:15.77Z, by user, in 0 ms
   ran in /home/ana/gt-tour
   read africa.gpkg: 90.1 kB, blake3 5edc019e
   wrote africa.parquet: 30.2 kB, blake3 46c6eeb9

4. gtx reproject africa.parquet africa.fgb --to '+proj=laea +lat_0=5 +lon_0=20'
   2026-12-29T21:55:15.78Z, by user, in 0 ms
   ran in /home/ana/gt-tour
   read africa.parquet: 30.2 kB, blake3 46c6eeb9
   wrote africa.fgb: 54.9 kB, blake3 c3faba28
```

The times will be your own, and so will `africa.gpkg`'s hash, since a GeoPackage records when its
table last changed, which is when the operation ran; the other hashes are the same on any
computer. (The op log pictured under [Why GroundTruth](#why-groundtruth) was kept in
deterministic mode, with `GTX_DETERMINISTIC=1`, which dates every step 1970-01-01T00:00:00Z, so
its `africa.gpkg` is `069a6b0e`.)

A month from now, replay it to show that the work still holds: each step reads the same bytes,
and makes the same bytes, the GeoPackage too, since a replay gives each step the time its line
says.

```bash
gtx replay ops.jsonl --check
```

```text
checked 1: gtx validate countries.geojson
checked 2: gtx filter countries.geojson africa.gpkg --where 'CONTINENT = '\''Africa'\'''
checked 3: gtx area africa.gpkg africa.parquet --unit km2
checked 4: gtx reproject africa.parquet africa.fgb --to '+proj=laea +lat_0=5 +lon_0=20'
checked 4 operations of ops.jsonl: each still reads what it read, and makes what it made
```

## Use cases

### Check a dataset before you trust it

`gtx validate` finds what breaks spatial operations downstream: self-intersections, rings that
cross or do not close, holes outside their shells or inside other holes, rings that touch so as to
cut a polygon in pieces, overlapping parts, too few points and coordinates that are NaN or
infinite. It warns of longitudes and latitudes out of
range, features at (0, 0), lines that jump across the antimeridian, features stacked at the same
place, repeated points and rings wound the wrong way. When asked, it checks the geometry types,
the orientation, the precision of the coordinates, how many features may share a place, and that
they are within the area of use of the CRS. Errors give status 1 and warnings give 0, so it can
guard a pipeline:

```bash
gtx validate parcels.gpkg --types Polygon,MultiPolygon --crs-area --json > parcels-report.json || echo "fix the parcels first"
```

`gtx repair` then makes every geometry valid. It puts right rings left open or wound the wrong
way, repeated and non-finite positions, lines and rings too small to keep, and spikes, and
rebuilds what is still invalid, such as a ring that crosses itself or parts that overlap, as
valid shapes over the same ground. Natural Earth's two flaws are spikes, and it cuts them:

```bash
gtx repair countries.geojson fixed.geojson
```

```text
changed 177 of 177 features
  duplicate-points: dropped 5 repeated positions
  wrong-orientation: turned 289 rings round
  self-intersection: cut 3 spikes
wrote fixed.geojson (177 features)
```

### Fix a file whose CRS is wrong

Some software writes GeoJSON in Web Mercator with no word of it, and some writes latitude
first. `gtx doctor` sees that the coordinates do not fit the CRS, works out the likely cause from
the numbers, and gives the command that fixes the layer:

```bash
gtx doctor web.geojson
gtx set-crs web.geojson web-3857.fgb --crs EPSG:3857
```

`set-crs` says which CRS the coordinates are in without moving them, and `swap-xy` puts x and y
the right way round.

### Read a corner of a big file on the web

A FlatGeobuf file carries a spatial index, and `gtx` reads a box of it through that index, in
HTTP range requests. Here are New York's counties from a 14 MB file of every US county:

```bash
gtx clip https://flatgeobuf.org/test/data/UScounties.fgb ny.fgb --bbox -80,40,-72,45
```

```text
note: GroundTruth fetches https URLs with Blood's own TLS, which has not been audited; it reads only public data that way, and sends no credentials
read https://flatgeobuf.org/test/data/UScounties.fgb: the 173 of 3221 features that meet the box, fetching 1.5 MB of 14.1 MB in 6 requests
kept 172 of 173 features; cut 37 features at the box's edge
wrote ny.fgb (172 features)
```

GeoParquet works the same way, through its row groups' statistics. `gtx` reads public data over
https only: it sends no credentials, and refuses URLs with them.

### Pipe one command into the next

`-` reads standard input or writes standard output, so commands chain like any Unix tools:

```bash
gtx filter places.geojson --where "pop_max > 5e6" | gtx reproject - big.fgb --to EPSG:8857
```

```text
kept 38 of 243 features
wrote big.fgb (38 features)
```

### Give an agent the operations as data

`gtx ops --json` describes every operation, with its parameters as JSON Schema, its hints and
worked examples, so a program or an LLM agent can call `gtx` without scraping its help. Here is
the first, cut short:

```text
{"id": "layer.info", "version": 1, "key": "layer.info@1", "command": "info",
 "summary": "Describes a layer: its features, geometry types and ordinates, extent, CRS and fields.",
 "output": "report",
 "hints": {"readOnly": true, "destructive": false, "idempotent": true, "deterministic": true},
 "params": {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "layer.info@1", ...},
 "examples": [{"description": "Describe the countries.", "command": "gtx info countries.geojson", ...}]}
```

Every report has a `--json` form, as in `gtx simplify countries.geojson simple.fgb --tolerance 0.1 --json`:

```json
{"op":"vector.simplify@1","features_in":177,"features_out":177,"positions_in":10654,"positions_out":8417}
```

## Operations

| Command | Operation | What it does |
|---|---|---|
| [`info`](https://rich-iannone.github.io/groundtruth/operations/info.html) | `layer.info@1` | Describes a layer: its features, geometry types and ordinates, extent, CRS and fields |
| [`convert`](https://rich-iannone.github.io/groundtruth/operations/convert.html) | `layer.convert@1` | Copies a layer unchanged, so that it can be written in another format |
| [`reproject`](https://rich-iannone.github.io/groundtruth/operations/reproject.html) | `crs.reproject@1` | Transforms coordinates to another coordinate reference system |
| [`filter`](https://rich-iannone.github.io/groundtruth/operations/filter.html) | `table.filter@1` | Keeps the features for which a condition holds |
| [`select`](https://rich-iannone.github.io/groundtruth/operations/select.html) | `table.select@1` | Keeps only the named fields, in the order given |
| [`clip`](https://rich-iannone.github.io/groundtruth/operations/clip.html) | `vector.clip@1` | Keeps the parts of features inside a bounding box, or inside the polygons of another layer |
| [`simplify`](https://rich-iannone.github.io/groundtruth/operations/simplify.html) | `vector.simplify@1` | Simplifies lines and polygons, by Douglas-Peucker or Visvalingam-Whyatt |
| [`validate`](https://rich-iannone.github.io/groundtruth/operations/validate.html) | `vector.validate@1` | Checks every geometry against the OGC Simple Features rules and for suspect coordinates, and, when asked, their types, orientation, precision, stacking and area of use |
| [`centroid`](https://rich-iannone.github.io/groundtruth/operations/centroid.html) | `vector.centroid@1` | Replaces each geometry with its centroid |
| [`area`](https://rich-iannone.github.io/groundtruth/operations/area.html) | `vector.area@1` | Adds a field with the area of each feature |
| [`length`](https://rich-iannone.github.io/groundtruth/operations/length.html) | `vector.length@1` | Adds a field with the length of each feature's lines, or the perimeter of its polygons |
| [`doctor`](https://rich-iannone.github.io/groundtruth/operations/doctor.html) | `crs.doctor@1` | Checks that a layer's coordinates fit its CRS, and when they do not, finds the likely cause and the CRSs they would fit |
| [`set-crs`](https://rich-iannone.github.io/groundtruth/operations/set-crs.html) | `layer.set_crs@1` | Says which CRS a layer's coordinates are in, without moving them |
| [`swap-xy`](https://rich-iannone.github.io/groundtruth/operations/swap-xy.html) | `vector.swap_xy@1` | Swaps the x and y of every position, for data written latitude first |
| [`repair`](https://rich-iannone.github.io/groundtruth/operations/repair.html) | `vector.repair@2` | Makes every geometry valid: closes and rewinds rings, drops repeated positions, parts too small to keep and spikes, then rebuilds what is still invalid as valid shapes over the same ground |
| [`explode`](https://rich-iannone.github.io/groundtruth/operations/explode.html) | `vector.explode@1` | Splits each multipart feature into a feature for each part, with the same fields |
| [`calc`](https://rich-iannone.github.io/groundtruth/operations/calc.html) | `table.calculate@1` | Sets a field to the value of an expression for each feature, adding it when the layer has none |
| [`buffer`](https://rich-iannone.github.io/groundtruth/operations/buffer.html) | `vector.buffer@1` | Replaces each geometry with the area within a distance of it, measured on the ground, or shrinks polygons by it |
| [`erase`](https://rich-iannone.github.io/groundtruth/operations/erase.html) | `vector.erase@1` | Takes away the parts of features inside the polygons of another layer |
| [`dissolve`](https://rich-iannone.github.io/groundtruth/operations/dissolve.html) | `vector.dissolve@1` | Merges the features that share the values of some fields into one each, with sums, means and other statistics of their fields |
| [`spatial-filter`](https://rich-iannone.github.io/groundtruth/operations/spatial-filter.html) | `vector.spatial_filter@1` | Keeps the features that meet, lie within or have another spatial relation to a feature of another layer, or are within a distance of one |
| [`intersect`](https://rich-iannone.github.io/groundtruth/operations/intersect.html) | `vector.intersect@1` | Cuts the features into the pieces where they meet the features of another layer, each piece with the fields of both |
| [`union`](https://rich-iannone.github.io/groundtruth/operations/union.html) | `vector.union@1` | Overlays two layers of polygons, keeping the pieces where they overlap, with the fields of both, and the rest of each |
| [`identity`](https://rich-iannone.github.io/groundtruth/operations/identity.html) | `vector.identity@1` | Cuts the features by the polygons of another layer and keeps them all, the pieces inside a polygon with its fields too |
| [`symmetric-difference`](https://rich-iannone.github.io/groundtruth/operations/symmetric-difference.html) | `vector.symmetric_difference@1` | Keeps the parts of two layers of polygons that the other does not cover |
| [`spatial-join`](https://rich-iannone.github.io/groundtruth/operations/spatial-join.html) | `vector.spatial_join@1` | Adds to each feature the fields of the features of another layer it meets, lies within, contains or is nearest to, or summaries of them |
| [`ring-buffer`](https://rich-iannone.github.io/groundtruth/operations/ring-buffer.html) | `vector.ring_buffer@1` | Draws rings round each feature at several distances |
| [`near`](https://rich-iannone.github.io/groundtruth/operations/near.html) | `vector.near@1` | Adds to each feature the row of the nearest feature of another layer, and how far it is |
| [`near-table`](https://rich-iannone.github.io/groundtruth/operations/near-table.html) | `vector.near_table@1` | Makes a line from each feature to each of its nearest features in another layer, with their rank and distance |
| [`voronoi`](https://rich-iannone.github.io/groundtruth/operations/voronoi.html) | `vector.voronoi@1` | Draws the Voronoi (Thiessen) polygon of each point, cut to a box or to a layer's polygons |
| [`delaunay`](https://rich-iannone.github.io/groundtruth/operations/delaunay.html) | `vector.delaunay@1` | Joins the positions of the features into Delaunay triangles, or their edges |
| [`hull`](https://rich-iannone.github.io/groundtruth/operations/hull.html) | `vector.hull@1` | Replaces each feature, each group of them or all of them with their convex or concave hull |
| [`split`](https://rich-iannone.github.io/groundtruth/operations/split.html) | `vector.split@1` | Splits a layer by the polygons of another, into a layer for each value of a field of theirs |
| [`summarize-within`](https://rich-iannone.github.io/groundtruth/operations/summarize-within.html) | `vector.summarize_within@1` | Adds to each polygon the number of features of another layer that meet it, their length or area inside it, and summaries of their fields |
| [`tabulate-intersection`](https://rich-iannone.github.io/groundtruth/operations/tabulate-intersection.html) | `vector.tabulate_intersection@1` | Tabulates how much of another layer is inside each polygon, by class: the area, length or number of its features there, and the percent that is |
| [`boundary`](https://rich-iannone.github.io/groundtruth/operations/boundary.html) | `vector.boundary@1` | Replaces polygons with their outlines, or makes each edge between them, or theirs alone, a line with the polygons on either side |
| [`h3-grid`](https://rich-iannone.github.io/groundtruth/operations/h3-grid.html) | `vector.h3_grid@1` | Covers a layer with the hexagons of the H3 grid at a resolution, each with its index |
| [`h3-bin`](https://rich-iannone.github.io/groundtruth/operations/h3-bin.html) | `vector.h3_bin@1` | Counts the features in each cell of the H3 grid at a resolution, with summaries of their fields |
| [`raster-info`](https://rich-iannone.github.io/groundtruth/operations/raster-info.html) | `raster.info@1` | Describes a raster: its size, cell type and bands, CRS, extent and cell size, nodata value, each band's statistics, and how its file is laid out |
| [`raster-convert`](https://rich-iannone.github.io/groundtruth/operations/raster-convert.html) | `raster.convert@1` | Copies a raster, with its cells as another type, some of its bands, or another nodata value; written as a GeoTIFF, it is a COG |
| [`raster-clip`](https://rich-iannone.github.io/groundtruth/operations/raster-clip.html) | `raster.clip@1` | Cuts a raster to a bounding box, or to the polygons of a layer, whose outside cells are left with no value |
| [`warp`](https://rich-iannone.github.io/groundtruth/operations/warp.html) | `raster.warp@1` | Draws a raster again in another CRS, at another cell size or over another box, resampling its cells |
| [`hillshade`](https://rich-iannone.github.io/groundtruth/operations/hillshade.html) | `raster.hillshade@1` | Shades a raster of heights as the sun would light it, as `uint8` cells from 1, the darkest, to 255; 0 marks cells with no value |
| [`slope`](https://rich-iannone.github.io/groundtruth/operations/slope.html) | `raster.slope@1` | Finds how steep a raster of heights is at each cell, in degrees from level or as a percent, as `float32`; -9999 marks cells with no value |
| [`aspect`](https://rich-iannone.github.io/groundtruth/operations/aspect.html) | `raster.aspect@1` | Finds which way a raster of heights faces at each cell, in degrees clockwise from north, as `float32`; -9999 marks cells with no value, and level ones |
| [`contour`](https://rich-iannone.github.io/groundtruth/operations/contour.html) | `raster.contour@1` | Draws lines along a raster's heights, every interval or at the levels given, each line with its height in a field |
| [`raster-calc`](https://rich-iannone.github.io/groundtruth/operations/raster-calc.html) | `raster.calculate@1` | Works out each cell's value from an expression of the cells of rasters on one grid: `A`, the input's, and `B`, `C` and so on, those given `with` |
| [`reclassify`](https://rich-iannone.github.io/groundtruth/operations/reclassify.html) | `raster.reclassify@1` | Gives the cells of a band new values by ranges of their old ones |
| [`zonal-stats`](https://rich-iannone.github.io/groundtruth/operations/zonal-stats.html) | `raster.zonal_stats@1` | Adds to each feature statistics of a raster's cells under it: those whose centers a polygon holds, or that a line or point passes through |
| [`sample`](https://rich-iannone.github.io/groundtruth/operations/sample.html) | `raster.sample@1` | Adds to each point the values of a raster's bands there, each a field named for its band |
| [`polygonize`](https://rich-iannone.github.io/groundtruth/operations/polygonize.html) | `raster.polygonize@1` | Turns each run of cells of one value into a polygon with the value in a field; cells with no value are left out |
| [`rasterize`](https://rich-iannone.github.io/groundtruth/operations/rasterize.html) | `raster.rasterize@1` | Burns a layer's features into a new raster: each sets the cells it covers to a value or to that of a field, the later over the earlier |

Besides these, `render` draws maps, `log` and `replay` read and check op logs, `ops` lists the
operations as data, `crs` lists or describes coordinate reference systems, and `help` explains any
command. `--where`, and `calc`'s `--expr`, take a small SQL-like language: comparisons,
`and`/`or`/`not`, `in`, `between`, `like`, `is null`, arithmetic and functions of the geometry.
`raster-calc`'s `--expr` is written as SQL writes an expression too, over the cells of its
rasters, with `if()`, `null` and the usual functions of numbers.

## Formats

Every format is read and written, from files, standard input and output, or (to read) public
https URLs.

| Format | Extensions | Notes |
|---|---|---|
| GeoJSON | `.geojson`, `.json` | RFC 7946; `--rewind` winds polygons as it asks |
| GeoJSON sequence | `.geojsonl`, `.geojsons`, `.ndjson`, `.jsonl` | RFC 8142, one feature a line; what `-` reads and writes when no format is named |
| CSV and TSV | `.csv`, `.tsv` | Geometry in a WKT column or in coordinate columns such as `longitude` and `latitude` |
| Shapefile | `.shp` | With its `.shx`, `.dbf`, `.prj` and `.cpg` |
| FlatGeobuf | `.fgb` | Written with a packed Hilbert R-tree; a box is read through the index |
| GeoPackage | `.gpkg` | The SQLite file read and written without SQLite |
| GeoParquet | `.parquet` | Read in every version from 0.1 to 2.0, in WKB and GeoArrow's encodings, and in every Parquet encoding and codec that writers use; a box is read through row-group statistics |
| Arrow IPC file | `.arrow`, `.feather` | Feather v2, with GeoArrow geometry |
| Arrow IPC stream | `.arrows` | With GeoArrow geometry |
| KML and KMZ | `.kml`, `.kmz` | Placemarks with their folders, times and `ExtendedData`; a KMZ's network links to KML in the same zip are followed, and no others |
| GPX | `.gpx` | Versions 1.0 and 1.1, read; waypoints, routes and tracks, with elevations as Z and times as M, and other fields as extensions; written as 1.1, without polygons |
| GeoTIFF | `.tif`, `.tiff` | Rasters: classic TIFF or BigTIFF, in strips or tiles, compressed with LZW, DEFLATE, PackBits, ZSTD, JPEG or WebP, or not; read in windows, from overviews, and over https by the tiles needed; written as a COG, with DEFLATE, LZW, ZSTD or no compression |

Z (height) and M (measure) values are kept by every vector format with a place for them, which is
all of them but GeoJSON's and KML's M; GPX's M is its times. `--format` names the format when a file's name does not say.

## Coordinate reference systems

`gtx` knows 39 CRSs by their EPSG, ESRI and OGC codes, makes any UTM zone on request
(EPSG:32601–32660, 32701–32760, 25828–25838 and 26901–26923), and reads PROJ strings, WKT 1 and 2,
and PROJJSON for 14 projection methods:

| Method | Named CRSs |
|---|---|
| Longitude and latitude | OGC:CRS84, EPSG:4326, 4979, 4258, 4269, 4171, 4283, 4167, 4619 |
| Mercator | EPSG:3857, EPSG:3395, ESRI:102100 |
| Transverse Mercator | EPSG:3067, 3006, 2193, and the UTM zones |
| Lambert azimuthal equal-area | EPSG:3035, 6931, 6932 |
| Albers equal-area | EPSG:5070, 3338, 3577, ESRI:102003, 102008 |
| Lambert conformal conic | EPSG:3034, 2154, 3978, 3112 |
| Polar stereographic | EPSG:3413, 3995, 3031, 3976 |
| Equal Earth, Mollweide, Natural Earth, Robinson | EPSG:8857, ESRI:54009, ESRI:54077, ESRI:54030 |
| Equidistant cylindrical | EPSG:4087, ESRI:54001, 54002 |
| Cylindrical equal-area | EPSG:6933 |
| Orthographic | as a PROJ string, such as `+proj=ortho +lat_0=30 +lon_0=10` |

`gtx crs CODE` describes any of them: its method, datum, ellipsoid, unit, area of use and PROJ
string. Every projection is checked against PROJ 9.8.1, on a grid of points across each CRS's
area of use, forward and inverse.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/projections.dark.svg">
    <img src="assets/readme/projections.light.svg" width="100%" alt="Six maps that gtx render drew of the same Natural Earth layers, each in another CRS: the world in Equal Earth (EPSG:8857), the globe seen from above Europe in an orthographic projection (+proj=ortho +lat_0=30 +lon_0=10), the Arctic in polar stereographic (EPSG:3995), Europe in Lambert azimuthal equal-area (EPSG:3035), the United States in Conus Albers (EPSG:5070) and Australia in Australian Albers (EPSG:3577).">
  </picture>
</p>

## Maps

`gtx render` draws one or more layers as SVG or PNG, in the first layer's CRS or any other given
with `--crs`, framed by `--bbox` or fitted to the layers. A style in the
[MapLibre style specification](https://maplibre.org/maplibre-style-spec/) sets how each layer
looks. GroundTruth reads a subset of it: background, fill, line, circle and symbol layers,
filters, and expressions such as `match`, `case`, `step` and `interpolate`. Labels are placed by
rank, and a label that would overlap another is left out. The tour's directory has the guide's
world style:

```bash
gtx render --style world.json -o world.png --crs EPSG:8857 --width 2000
```

Without a style, `gtx render` picks quiet colors for each layer and labels what has a name. The
[map styles guide](https://rich-iannone.github.io/groundtruth/user-guide/map-styles.html) covers
the rest.

`gtx layout` lays a map out on a page to print, A4 on its side unless it says, with a title, a
legend of what the style draws, a scale bar, a north arrow and an inset, and draws it as a PDF
with its fonts embedded and its text kept as text, an SVG or a PNG:

```bash
gtx layout --style world.json -o africa.pdf --title "Africa" \
  --crs "+proj=laea +lat_0=0 +lon_0=17" --bbox -20,-36,55,38 --inset
```

A layout file, in JSON, places any number of maps, titles, text, legends, scale bars, north arrows
and boxes on a page, each in its frame. The
[print layouts guide](https://rich-iannone.github.io/groundtruth/user-guide/print-layouts.html)
describes them.

`gtx publish` makes a web map of the same layers and style: the layers cut into vector tiles
(MVT 2.1) in one PMTiles archive, and the style rewritten for MapLibre GL JS, which is built in,
with the map's title, its legend, and a feature's fields on a click. No program runs behind it, so
a folder of it goes on GitHub Pages or object storage as it is, and a name that ends in `.html`
gets it all in one page, to open from the disk:

```bash
gtx publish --style world.json -o world --title "The World" --credit "Data: Natural Earth"
```

The [web maps guide](https://rich-iannone.github.io/groundtruth/user-guide/web-maps.html) says how
the tiles are cut, at which zooms, and what of a style a web map draws.

## The op log

With `GTX_LOG` set to a file, each operation appends one JSON line to it: the command as given,
the directory it ran in, who ran it (`GTX_ACTOR`, or `user`), when, how long it took, the
operation's id and version, its parameters, and the size and BLAKE3 hash of each file it read and
wrote. The log is opened before the operation reads anything, so a log that cannot be added to
stops the operation before it makes anything.

- `gtx log ops.jsonl` shows it, as in the [tour](#a-60-second-tour).
- `gtx replay ops.jsonl` runs every operation again, in the directory it ran in, and writes its
  files again.
- `gtx replay ops.jsonl --check` runs them without writing anything. It checks that each file an
  operation reads holds what it held, and that each file it makes, and its report, are what they
  were. The first that differs stops the replay with status 1, and says how it differs.
- `gtx project Atlas.gt --replay` does the same for a project the app saved, from its folder, and
  checks its layers too; `--zip Atlas.gtz` writes it to a zip to share, with the files it reads.

Nothing `gtx` writes varies from run to run but the times in the log (and the time a GeoPackage
records). Set `GTX_DETERMINISTIC=1` and those are fixed too, or taken from `SOURCE_DATE_EPOCH`,
so the same commands give the same bytes, log and all. That is checked: 82 commands, run twice
natively and once as WebAssembly, give the same output, byte for byte, every file of it.

## Performance

`gtx convert` and `gtx reproject` were timed against GDAL's `ogr2ogr` on 54 jobs, between the
formats, with Natural Earth's 1:10m layers and a million points, on an Apple M3 Pro. Each job's
two outputs were read back by `ogrinfo`, and had to have the same features:

- **All 54 jobs finished within twice `ogr2ogr`'s time**, and the geometric mean of `gtx`'s time
  over `ogr2ogr`'s was 0.32, about three times as fast.
- The slowest, compared, was reprojecting a million points in GeoParquet to Equal Earth, at 1.23
  times `ogr2ogr`'s time.
- `gtx` does not stream yet, so its peak memory can be up to ten times `ogr2ogr`'s. Streaming is
  next on the list.

The analysis commands were timed too, against GDAL and GeoPandas, with h3-py for the H3 cells,
on 24 jobs with the same layers and Natural Earth's lakes, by `tools/bench/analysis_bench.py`:

- **All 24 jobs took less than one and a half times the faster tool's time**, and the geometric
  mean of `gtx`'s time over the faster's was 0.39.
- Intersecting the 56,600 roads with the countries, finding their identity, splitting them by
  continent and summarizing them within the countries took 1.6 to 3.4 s each, where GDAL and
  GeoPandas took 53 to 397 s: `gtx` nodes each road only against the parts of the countries near
  it.
- The slowest, compared, were the ring buffers, the near table and the borders found with their
  neighbors, at 1.26 to 1.43 times GeoPandas's time.

The raster commands were timed against GDAL's, on 27 jobs with the Earth's elevation, Europe cut
from ETOPO 2022 at a minute of arc, and the whole of ETOPO at a minute, 21,600 × 10,800 cells, by
`tools/bench/raster_bench.py`:

- **`gtx` was as fast or faster on 20 of the 27 jobs**, and the geometric mean of its time over
  GDAL's was 0.76.
- The slowest, compared, were on the whole of ETOPO: warping it to cells of 10′, at 1.53 times
  GDAL's time, and its zonal statistics for the countries, at 1.37.
- Its peak memory was 0.85 of GDAL's as a geometric mean, and within twice GDAL's on 25 jobs; the
  two over were polygonizing classes and sampling at points, at 134 MB and 152 MB to GDAL's 44 MB
  and 60 MB.

`gtx publish` was timed against GDAL's PMTiles driver, cutting Natural Earth's 1:10m countries,
states, roads and places, and a million points, into vector tiles at zooms 0 to 7, by
`tools/bench/tiles_bench.py`:

- **`gtx` was faster on all five jobs**, and the geometric mean of its time over GDAL's was 0.06.
  The million points took 5.2 s, where GDAL took 315 s.
- At the last zoom, the two had the same tiles and features for the polygons and the lines. For
  the points, `gtx` had each point once, where GDAL has it again in each tile whose margin it is
  in.
- Its peak memory was 0.84 of GDAL's as a geometric mean, and within twice GDAL's on four of the
  jobs; the million points took 1.6 GB to GDAL's 471 MB, as `gtx` does not stream yet.

[How Fast](https://rich-iannone.github.io/groundtruth/user-guide/analysis.html#how-fast) has every
analysis job. The bench for converting is `tools/bench/bench.py`; the app has its own,
`tools/bench/app_bench.py`.

## Tested and validated

- **974 tests** in Blood, across the geometry, CRS, expression, table, index, format, tiles,
  raster, render, layout, publish, ops and validation packages, the command line and the app,
  all passing.
- **876 checks against GDAL, pyarrow, geopandas and DuckDB** (`tools/oracle/formats.py`), both
  ways: the shapefiles, FlatGeobuf files, GeoPackages, GeoParquet and Arrow that `gtx` writes are
  read back by them, the files they write are read by `gtx`, and GDAL queries the FlatGeobuf
  files `gtx` writes through their spatial index.
- **Round trips through GDAL 3.13** (`tools/oracle/roundtrip.py`): 294 trips of 14 layers through
  the 10 formats of features, written by `gtx` and by GDAL. All 207,441 cells (every geometry, with
  its Z and M, and every field's value) agree, to the last bit. Four trips were refused, by GDAL or
  by `gtx`, for reasons the report gives, such as a shapefile's room for one geometry type only.
- **Projections against PROJ 9.8.1** (`tools/oracle/crs_grid.py`, through pyproj 3.8.0): 30,575
  of 30,625 forward and 29,699 of 29,958 inverse points agree, and every difference is explained,
  such as the poles of Mercator, where `gtx` refuses and PROJ answers with 171,751 km.
- **CRS definitions generated from PROJ**: every named CRS's parameters, WKT and PROJJSON come
  from PROJ's own database, and parsing them is tested against what PROJ says they mean.
- **Checks against Pointblank** (`tools/oracle/pointblank_parity.py`): 32 checks on a corpus of
  layers in `tests/fixtures/checks`, run by `gtx validate` and by Pointblank's `col_vals_geo_*()`
  steps. They agree on every feature but 11, and the corpus explains each of those: Pointblank
  rounds differently before comparing, by the kind of column.
- **Geometry against GEOS 3.14.1** (`tools/oracle/geos.py`, through shapely 2.2.0): 81,592 cases
  of spatial relations, overlay, buffers, validity, making geometry valid, boundaries, hulls,
  Delaunay triangles, Voronoi polygons and distances, on Natural Earth, the built-in Earth and
  shapes made to be awkward. All agree but 38, and each of those is explained. Three are DE-9IM
  matrices: two where GEOS misses a point of the boundary of lines that meet end to end, and one
  of two stars 10⁻¹⁵ apart. The other 35 are triangulations, and the Voronoi polygons and concave
  hulls made from them, where the in-circle test worked exactly shows GEOS's has edges that are
  not Delaunay, or where four points on one circle let either diagonal be right.
- **H3 against h3-py 4.5.1** (`tools/oracle/h3_grid.py`), which is H3 4.5.0, its own C
  library: the cells of 5,000 positions at each of the 16 resolutions, with the number in each,
  and the 56,173 cells' corners to 10⁻⁹ degrees; every cell of the Earth at resolutions 0, 1 and
  2, once each; and the cells that cover the lakes and the countries, in each of the three ways
  of covering, 18 cases. All agree. Two kinds of cover H3 cannot judge, Antarctica's ring along
  the south pole and a cell the antimeridian cuts with a part in each of Russia's polygons either
  side, are judged with shapely instead.
- **Rasters against GDAL 3.13.4** (`tools/oracle/raster.py`): 149 cases of the 14 raster
  commands, on the repository's raster fixtures and the whole of the Earth's elevation, each run
  by `gtx` and by GDAL and read back by GDAL. 101 agree in every cell, or in every feature, value
  and point, and the script records why each of the other 48 differs: 26 terrain cases by the
  last bit of an arctangent, or a hillshade's shade at an exact half; 12 by a nodata value the new
  type cannot hold, or one GDAL writes unasked; 4 by the order FlatGeobuf's index leaves features
  at one place in; 5 warps where GDAL takes 180° around to -180°, takes a cell past 180° as the
  whole row, or rounds an exact half the other way; and 1 read where GDAL gives 1-bit cells a
  palette the file does not have.
- **Vector tiles against their specifications and GDAL** (`tools/oracle/tiles.py`): the PMTiles
  archives `gtx publish` writes of Natural Earth's countries, lakes, rivers and places, and of a
  web map's folder, read by a reader written from the PMTiles 3 and MVT 2.1 specifications, and
  by GDAL. All 6 cases agree: every header, directory and tile is as the specifications say, each
  polygon is valid and wound as they ask, each feature has its source's fields, and at each zoom
  each shape is within what simplifying and rounding to the tile's grid allow.
- **KML, KMZ and GPX against GDAL 3.13.4** (`tools/oracle/kml_gpx.py`): 216 checks, both ways.
  GDAL's LIBKML, KML and GPX drivers read the Natural Earth layers `gtx` writes, with the same
  features, fields, values and geometry, and GPX that keeps to GPX 1.1's schema; `gtx` reads the
  same from the KML, KMZ and GPX that GDAL writes, with times, elevations and altitudes; and KML
  and GPX written from EPSG:3035 are within 1e-9° of PROJ. GDAL takes some of GPX's text
  extensions for numbers, as it does in the GPX it writes, so those values are checked in the XML.
- **Determinism** (`tools/determinism/check.mjs`): 82 commands, byte for byte.

## What's inside

<details>
<summary>The packages</summary>

GroundTruth is a Blood workspace of 29 packages, about 82,000 lines of code and 20,000 of tests.
Blood code can use any of the libraries directly; the
[Reference](https://rich-iannone.github.io/groundtruth/reference/) documents their APIs.

| Package | What it holds |
|---|---|
| `gtx.geom` | Geometry types, measures, validity and repair, spatial relations, overlay, buffers and WKT |
| `gtx.h3` | The H3 grid: the cell of a position, a cell's center and corners, and the cells that cover a shape, as H3's own library finds them |
| `gtx.crs` | CRS parsing, from codes, PROJ strings, WKT and PROJJSON, the registry and the projections |
| `gtx.table` | Layers: features, fields and their types |
| `gtx.expr` | The expression language of `--where` |
| `gtx.index` | The packed Hilbert R-tree that FlatGeobuf, and overlay with another layer, use |
| `gtx.vfs` | Where a layer's bytes come from: a file, memory or an https URL, read in spans |
| `gtx.net` | The network: public data over HTTPS, by byte ranges for `gtx.vfs` and whole for tiles and catalogs, with no credentials |
| `gtx.tiles` | Web map tiles: vector tiles (MVT 2.1) read into layers and cut from them, PMTiles archives read and written, and the OpenMapTiles schema |
| `gtx.parquet` | Apache Parquet, read in every encoding and codec that writers use, and written |
| `gtx.io.geojson` | GeoJSON and GeoJSON sequences |
| `gtx.io.csv` | CSV and TSV layers |
| `gtx.io.shapefile` | Shapefiles: the `.shp`, `.shx`, `.dbf`, `.prj` and `.cpg` |
| `gtx.io.flatgeobuf` | FlatGeobuf, read whole or by box through its index |
| `gtx.io.geopackage` | GeoPackages: the SQLite database read and written without SQLite |
| `gtx.io.geoparquet` | GeoParquet, of every version from 0.1 to 2.0 |
| `gtx.io.arrow` | Arrow IPC files and streams, with GeoArrow geometry |
| `gtx.io.kml` | KML and KMZ: placemarks, their folders, times and `ExtendedData` |
| `gtx.io.gpx` | GPX 1.0 and 1.1: waypoints, routes and tracks |
| `gtx.io.markup` | The XML that KML and GPX are read from, with no DTD or external entity ever loaded |
| `gtx.raster` | Rasters: GeoTIFF and COG reading and writing, warping, map algebra, zonal statistics, terrain and contours, and the colors they are drawn in |
| `gtx.ops` | The registry of operations and their JSON Schemas |
| `gtx.validate` | The checks of `gtx validate`, after Pointblank's, and the CRS doctor |
| `gtx.render` | Maps from MapLibre styles, as SVG and PNG, with the Maki icons, their legends, pages as PDF with their fonts in them, and the app's live map |
| `gtx.layout` | Print layouts: the page, its maps, title, text, legends, scale bars, north arrows and insets, kept as a layout file |
| `gtx.publish` | Web maps: a style rewritten for MapLibre GL JS, the layers it cuts into tiles, and the page that draws them, as a folder or one file, with MapLibre GL JS 6.23.1 in it |
| `gtx.project` | Projects: `project.json`, the layers' paths, and the zip a project is shared as |
| `cli` | The `gtx` command line |
| `bin/gtx` | Its entry point, which gives it the network |
| `web` | The command line in a web page, as WebAssembly, for the Playground |
| `app` | GroundTruth, the desktop app, with its street map and area downloads |
| `gtx.app.native` | What the app takes from macOS beyond its window: pinches, dropped files, the menus and Recent Items |
| `gtx.geomcheck` | The geometry engine's side of the GEOS oracle, in `tools/oracle/geomcheck` |

</details>

## Documentation

The [documentation site](https://rich-iannone.github.io/groundtruth/) has a User Guide of 20
chapters, from installation and a quickstart through each kind of operation, analysis, coordinate
reference systems, rasters and terrain, drawing maps and writing styles, print layouts and web
maps, scripting, the op log, the app and projects. There is a page for
every operation, with its parameters and examples, an API reference for every library, and the
[Playground](https://rich-iannone.github.io/groundtruth/playground/), which runs `gtx` in the
browser.

## Stability

GroundTruth is at version 0.1.0 and in early development. Its commands, options, formats and
APIs may change before 1.0. Operations are versioned (`table.filter@1`), so a change to what one
does will come as a new version, and op logs name the version they ran.

Not there yet: raster formats other than GeoTIFF, datum shifts, other vector formats such as GML and File
Geodatabases, streaming of large files, routing and address search in the app, and the app on Linux and Windows.

## License

GroundTruth is licensed under the MIT License. See [LICENSE](LICENSE) for details.

© 2026 Richard Iannone
