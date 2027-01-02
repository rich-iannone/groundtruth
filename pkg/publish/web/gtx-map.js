// The web map `gtx publish` writes, drawn with MapLibre GL JS: the site's tiles in the style it
// was published with, its legend and title, and a feature's fields when it is clicked.
//
// The page holds the map's settings as JSON (`gtx-config`). A site is a folder (the page, the
// style, the tiles in one PMTiles archive, MapLibre, the fonts and pictures), or a single page
// that holds all of them in base64, MapLibre gzipped; this module runs in both. It reads the
// archive itself, over HTTP range requests or from the page, and gives MapLibre each tile.

const config = JSON.parse(document.getElementById("gtx-config").textContent);

// Something to tell whoever opened the page, over the map.
function say(text) {
  const note = document.getElementById("gtx-note");
  note.textContent = text;
  note.hidden = false;
}

// The bytes a page keeps, in base64, in the element with id `id`.
function embedded(id) {
  const text = atob(document.getElementById(id).textContent.trim());
  const out = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) out[i] = text.charCodeAt(i);
  return out;
}

async function gunzip(bytes) {
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

// PMTiles 3 archives: a header, directories of tiles by id (the root one, and leaves it points
// to), and the tiles.

// Tile z/x/y's id: the tiles of the zooms before, then this zoom's along a Hilbert curve.
function tileId(z, x, y) {
  let d = 0;
  for (let s = 2 ** z / 2; s >= 1; s /= 2) {
    const rx = (x & s) > 0 ? 1 : 0;
    const ry = (y & s) > 0 ? 1 : 0;
    d += s * s * ((3 * rx) ^ ry);
    x &= s - 1;
    y &= s - 1;
    if (ry === 0) {
      if (rx === 1) {
        [x, y] = [s - 1 - y, s - 1 - x];
      } else {
        [x, y] = [y, x];
      }
    }
  }
  return (4 ** z - 1) / 3 + d;
}

// A directory: each entry's first tile id, how many tiles in a row it is (0 for a leaf
// directory), and where its bytes are and how many.
function readDirectory(b) {
  let at = 0;
  const varint = () => {
    let v = 0;
    let scale = 1;
    for (;;) {
      const c = b[at++];
      v += (c & 0x7f) * scale;
      if (c < 0x80) return v;
      scale *= 128;
    }
  };
  const n = varint();
  const ids = [];
  const runs = [];
  const lengths = [];
  const offsets = [];
  let id = 0;
  for (let i = 0; i < n; i++) ids.push((id += varint()));
  for (let i = 0; i < n; i++) runs.push(varint());
  for (let i = 0; i < n; i++) lengths.push(varint());
  for (let i = 0; i < n; i++) {
    const v = varint();
    offsets.push(v === 0 && i > 0 ? offsets[i - 1] + lengths[i - 1] : v - 1);
  }
  return { ids, runs, lengths, offsets };
}

// The entry of directory `dir` that holds tile `id`, or -1.
function findEntry(dir, id) {
  let lo = 0;
  let hi = dir.ids.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (dir.ids[mid] < id) lo = mid + 1;
    else if (dir.ids[mid] > id) hi = mid - 1;
    else return mid;
  }
  if (hi >= 0 && (dir.runs[hi] === 0 || id - dir.ids[hi] < dir.runs[hi])) return hi;
  return -1;
}

class Archive {
  // `read(at, length)` gives the archive's bytes from `at`.
  constructor(read) {
    this.read = read;
    this.directories = new Map();
  }

  async open() {
    const head = await this.read(0, 16384);
    if (head.length < 127 || new TextDecoder().decode(head.subarray(0, 7)) !== "PMTiles" || head[7] !== 3) {
      throw new Error("the tiles are not a PMTiles 3 archive");
    }
    const v = new DataView(head.buffer, head.byteOffset, head.byteLength);
    const u64 = (at) => v.getUint32(at, true) + v.getUint32(at + 4, true) * 4294967296;
    this.rootAt = u64(8);
    this.rootLength = u64(16);
    this.leavesAt = u64(40);
    this.dataAt = u64(56);
    this.packedDirectories = head[97] === 2;
    this.packedTiles = head[98] === 2;
    this.minZoom = head[100];
    this.maxZoom = head[101];
    const degrees = (at) => v.getInt32(at, true) / 1e7;
    this.bounds = [degrees(102), degrees(106), degrees(110), degrees(114)];
    if (this.rootAt + this.rootLength <= head.length) {
      const root = head.slice(this.rootAt, this.rootAt + this.rootLength);
      this.directories.set(this.rootAt, this.unpackDirectory(root));
    }
  }

  async unpackDirectory(bytes) {
    return readDirectory(this.packedDirectories ? await gunzip(bytes) : bytes);
  }

  directory(at, length) {
    let dir = this.directories.get(at);
    if (!dir) {
      dir = this.read(at, length).then((b) => this.unpackDirectory(b));
      this.directories.set(at, dir);
    }
    return dir;
  }

  // Tile z/x/y's bytes, unpacked, or null when the archive has none.
  async tile(z, x, y) {
    const id = tileId(z, x, y);
    let at = this.rootAt;
    let length = this.rootLength;
    for (let depth = 0; depth < 4; depth++) {
      const dir = await this.directory(at, length);
      const i = findEntry(dir, id);
      if (i < 0) return null;
      if (dir.runs[i] > 0) {
        const bytes = await this.read(this.dataAt + dir.offsets[i], dir.lengths[i]);
        return this.packedTiles ? gunzip(bytes) : bytes.slice();
      }
      at = this.leavesAt + dir.offsets[i];
      length = dir.lengths[i];
    }
    return null;
  }
}

// Reading a file on a web server a part at a time; all of it, the first time, from a server
// that sends the whole file when asked for a part.
function rangeReader(url) {
  let whole = null;
  return async (at, length) => {
    if (whole) return whole.subarray(at, at + length);
    const r = await fetch(url, { headers: { Range: `bytes=${at}-${at + length - 1}` } });
    if (!r.ok) throw new Error(`${url} could not be read (${r.status} ${r.statusText})`);
    const bytes = new Uint8Array(await r.arrayBuffer());
    if (r.status === 200) {
      whole = bytes;
      return whole.subarray(at, at + length);
    }
    return bytes;
  };
}

// Icons: Maki's, drawn when MapLibre first asks for one. An icon's name in the style is
// `gtx:NAME|COLOR|DISK|DISK_WIDTH|EDGE` when it is on a disk `DISK_WIDTH` past it, in `DISK`
// edged in `EDGE`, or Maki's name alone, in black.
function drawIcon(map, id) {
  const [name, color = "#000", disk = "", diskWidth = "0", edge = ""] = id.startsWith("gtx:") ? id.slice(4).split("|") : [id];
  const path = config.icons?.[name] ?? config.icons?.[name.replace(/_/g, "-")];
  const ratio = 2;
  if (!path) {
    map.addImage(id, { width: 1, height: 1, data: new Uint8Array(4) });
    return;
  }
  const across = 15 + 2 * Math.max(Number(diskWidth) || 0, 0);
  const side = Math.ceil((across + 2) * ratio);
  const canvas = document.createElement("canvas");
  canvas.width = side;
  canvas.height = side;
  const g = canvas.getContext("2d");
  g.scale(ratio, ratio);
  const c = side / ratio / 2;
  const clear = !disk || disk === "transparent" || /^rgba\(.*,\s*0(\.0*)?\)$/.test(disk);
  if (across > 15 && !clear) {
    g.beginPath();
    g.arc(c, c, across / 2, 0, 2 * Math.PI);
    g.fillStyle = disk;
    g.fill();
    if (edge) {
      g.lineWidth = 1;
      g.strokeStyle = edge;
      g.stroke();
    }
  }
  g.translate(c - 7.5, c - 7.5);
  g.fillStyle = color || "#000";
  g.fill(new Path2D(path));
  map.addImage(id, g.getImageData(0, 0, side, side), { pixelRatio: ratio });
}

// The legend: each group's title and keys, each key a swatch drawn as the map draws it.
function swatch(key) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", "22");
  svg.setAttribute("height", "16");
  svg.setAttribute("viewBox", "0 0 22 16");
  let shape;
  const width = Math.min(key.width, 6);
  if (key.kind === "line") {
    shape = document.createElementNS(ns, "line");
    shape.setAttribute("x1", "2");
    shape.setAttribute("y1", "8");
    shape.setAttribute("x2", "20");
    shape.setAttribute("y2", "8");
    shape.setAttribute("stroke", key.stroke);
    shape.setAttribute("stroke-width", String(Math.max(width, 1)));
    if (key.dash.length) shape.setAttribute("stroke-dasharray", key.dash.join(" "));
  } else {
    if (key.kind === "circle") {
      shape = document.createElementNS(ns, "circle");
      shape.setAttribute("cx", "11");
      shape.setAttribute("cy", "8");
      shape.setAttribute("r", String(Math.min(Math.max(key.radius, 2), 7)));
    } else {
      shape = document.createElementNS(ns, "rect");
      shape.setAttribute("x", "2");
      shape.setAttribute("y", "2");
      shape.setAttribute("width", "18");
      shape.setAttribute("height", "12");
      shape.setAttribute("rx", "2");
    }
    shape.setAttribute("fill", key.fill);
    if (key.width > 0) {
      shape.setAttribute("stroke", key.stroke);
      shape.setAttribute("stroke-width", String(Math.max(width, 1)));
    }
  }
  svg.appendChild(shape);
  return svg;
}

function element(tag, className, text) {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = text;
  return e;
}

function legendCard(groups) {
  const card = element("details", "gtx-card gtx-legend");
  card.open = !matchMedia("(max-width: 600px)").matches;
  card.appendChild(element("summary", "", "Legend"));
  for (const group of groups) {
    const block = element("div", "gtx-group");
    if (group.title) block.appendChild(element("div", "gtx-group-title", group.title));
    for (const key of group.keys) {
      const row = element("div", "gtx-key");
      row.appendChild(swatch(key));
      row.appendChild(element("span", "", key.label));
      block.appendChild(row);
    }
    card.appendChild(block);
  }
  return card;
}

// A feature's fields, as a table under its layer's title.
function fieldsTable(f) {
  const box = element("div", "gtx-fields");
  box.appendChild(element("div", "gtx-fields-title", config.titles?.[f.layer.id] ?? f.sourceLayer ?? f.layer.id));
  const table = element("table");
  for (const [k, v] of Object.entries(f.properties)) {
    if (k.startsWith("gtx:")) continue;
    const row = element("tr");
    row.appendChild(element("th", "", k));
    row.appendChild(element("td", "", typeof v === "number" ? v.toLocaleString() : String(v)));
    table.appendChild(row);
  }
  if (!table.rows.length) box.appendChild(element("div", "gtx-fields-none", "No fields"));
  else box.appendChild(table);
  return box;
}

async function start() {
  let maplibregl;
  let archive;
  const base = document.baseURI;
  if (config.single) {
    const lib = URL.createObjectURL(new Blob([await gunzip(embedded("gtx-lib"))], { type: "text/javascript" }));
    maplibregl = await import(lib);
    maplibregl.setWorkerUrl(URL.createObjectURL(new Blob([await gunzip(embedded("gtx-worker"))], { type: "text/javascript" })));
    const bytes = embedded("gtx-tiles");
    archive = new Archive(async (at, length) => bytes.subarray(at, at + length));
    maplibregl.addProtocol("gtx", async (params) => {
      const id = config.files[params.url.slice("gtx://".length)];
      if (!id) throw new Error(`${params.url} is not in the page`);
      return { data: embedded(id).buffer };
    });
  } else {
    maplibregl = await import(new URL("maplibre-gl.mjs", import.meta.url).href);
    archive = new Archive(rangeReader(new URL("data.pmtiles", base).href));
  }
  await archive.open();
  // `pmtiles://data.pmtiles` is the archive, as TileJSON, and `pmtiles://data.pmtiles/z/x/y` a
  // tile of it, as the PMTiles project's own protocol has them.
  maplibregl.addProtocol("pmtiles", async (params) => {
    const m = /\/(\d+)\/(\d+)\/(\d+)$/.exec(params.url);
    if (!m) {
      return {
        data: {
          tilejson: "3.0.0",
          scheme: "xyz",
          tiles: [`${params.url}/{z}/{x}/{y}`],
          minzoom: archive.minZoom,
          maxzoom: archive.maxZoom,
          bounds: archive.bounds,
        },
      };
    }
    const bytes = await archive.tile(Number(m[1]), Number(m[2]), Number(m[3]));
    return { data: bytes ? bytes.buffer : new ArrayBuffer(0) };
  });

  // The style, in the page or beside it (`style.json`, to change there), and its own files
  // (fonts and pictures), from the same place.
  let style = config.style;
  if (!style) {
    const r = await fetch(new URL("style.json", base).href);
    if (!r.ok) throw new Error(`style.json could not be read (${r.status} ${r.statusText})`);
    style = await r.json();
  }
  const place = (url) => (/^[a-z][a-z0-9+.-]*:/i.test(url) ? url : config.single ? `gtx://${url}` : new URL(url, base).href);
  for (const faces of Object.values(style["font-faces"] ?? {})) {
    for (const face of faces) face.url = place(face.url);
  }
  for (const source of Object.values(style.sources)) {
    if (source.type === "image") source.url = place(source.url);
  }

  // The map opens on its data, unless the style or the address says where to look.
  document.title = config.title || document.title;
  const fitted = !style.center && !location.hash;
  const map = new maplibregl.Map({
    container: "map",
    style,
    bounds: style.center ? undefined : config.bounds,
    fitBoundsOptions: { padding: 40, maxZoom: config.maxzoom },
    hash: true,
    attributionControl: false,
  });
  // A globe opens no smaller than one that nearly fills the window: fitted to data that spans
  // the world, it would be a small ball. Its radius is the width of the world over 2π.
  if (fitted && style.projection?.type === "globe") {
    const box = map.getContainer();
    const filling = Math.log2((0.85 * Math.min(box.clientWidth, box.clientHeight) * Math.PI) / 512);
    if (map.getZoom() < filling) map.setZoom(filling);
  }
  map.addControl(new maplibregl.NavigationControl(), "top-right");
  map.addControl(new maplibregl.GlobeControl(), "top-right");
  map.addControl(new maplibregl.FullscreenControl(), "top-right");
  map.addControl(new maplibregl.ScaleControl(), "bottom-right");
  map.addControl(new maplibregl.AttributionControl({ compact: true, customAttribution: config.attribution || undefined }), "bottom-right");
  map.on("styleimagemissing", (e) => drawIcon(map, e.id));

  const shell = document.getElementById("gtx-shell");
  if (config.title) {
    const card = element("div", "gtx-card gtx-title");
    card.appendChild(element("h1", "", config.title));
    shell.appendChild(card);
  }
  if (config.legend?.length) shell.appendChild(legendCard(config.legend));

  // Clicking a feature shows its fields; the pointer shows what can be clicked.
  const popup = new maplibregl.Popup({ maxWidth: "320px", className: "gtx-popup" });
  const near = (p) => [
    [p.x - 4, p.y - 4],
    [p.x + 4, p.y + 4],
  ];
  const pickable = () => (config.pick ?? []).filter((id) => map.getLayer(id));
  map.on("click", (e) => {
    const found = map.queryRenderedFeatures(near(e.point), { layers: pickable() });
    if (found.length) popup.setLngLat(e.lngLat).setDOMContent(fieldsTable(found[0])).addTo(map);
  });
  map.on("mousemove", (e) => {
    const found = map.queryRenderedFeatures(near(e.point), { layers: pickable() });
    map.getCanvas().style.cursor = found.length ? "pointer" : "";
  });
  map.on("error", (e) => console.warn(e.error?.message ?? e));
  window.gtxMap = map;
}

start().catch((e) => say(`The map could not be drawn: ${e.message}`));
