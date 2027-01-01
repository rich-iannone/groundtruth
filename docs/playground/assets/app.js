// The playground. Each section runs `gtx` in its own workspace of files, all in memory.

import { Gtx, Run, command, quote } from "./gtx.js";

const $ = id => document.getElementById(id);
const enc = new TextEncoder();
const dec = new TextDecoder();

const DATA = [
  "countries.geojson", "lakes.geojson", "rivers.geojson", "places.geojson", "places.csv",
  "world.json", "crs/finland.json", "crs/pacific.json", "crs/europe.wkt", "crs/conus.wkt",
];

// ------------------------------------------------------------------------------------------------
// Helpers

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "style") node.style.cssText = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c !== null && c !== undefined && c !== false) node.append(c);
  }
  return node;
}

function size(n) {
  if (n < 1000) return `${n} bytes`;
  if (n < 1e6) return `${(n / 1e3).toFixed(n < 1e4 ? 1 : 0)} KB`;
  return `${(n / 1e6).toFixed(n < 1e7 ? 2 : 1)} MB`;
}

const number = n => n.toLocaleString("en-US");
const count = (n, one, many = `${one}s`) => `${number(n)} ${n === 1 ? one : many}`;
const extOf = path => (path.match(/\.([^./]+)$/)?.[1] ?? "").toLowerCase();
const baseOf = path => path.slice(path.lastIndexOf("/") + 1);
const stemOf = path => baseOf(path).replace(/\.[^.]+$/, "");
const nextFrame = () => new Promise(resolve => requestAnimationFrame(() => setTimeout(resolve, 0)));

/** Calls `fn` at most once a frame, however often the result is called. */
function throttle(fn) {
  let queued = false;
  return () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; fn(); });
  };
}

const MIME = {
  svg: "image/svg+xml", png: "image/png", geojson: "application/geo+json", json: "application/json",
  csv: "text/csv", zip: "application/zip", txt: "text/plain",
};

function blobURL(bytes, path) {
  return URL.createObjectURL(new Blob([bytes], { type: MIME[extOf(path)] ?? "application/octet-stream" }));
}

/** Shows the image in `bytes` (an SVG or PNG named `path`) in `img`. */
function showImage(img, bytes, path) {
  const old = img.dataset.url;
  img.dataset.url = blobURL(bytes, path);
  img.src = img.dataset.url;
  if (old) setTimeout(() => URL.revokeObjectURL(old), 2000);
}

function download(name, bytes) {
  const a = el("a", { href: blobURL(bytes, name), download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

function concat(parts) {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** A .zip of `entries`, `[name, bytes]` pairs, stored without compression. */
function zip(entries) {
  const parts = [];
  const central = [];
  let offset = 0;
  for (const [name, data] of entries) {
    const n = enc.encode(name);
    const crc = crc32(data);
    const local = new DataView(new ArrayBuffer(30));
    local.setUint32(0, 0x04034b50, true);
    local.setUint16(4, 20, true);
    local.setUint16(6, 0x0800, true);
    local.setUint16(12, 0x21, true);
    local.setUint32(14, crc, true);
    local.setUint32(18, data.length, true);
    local.setUint32(22, data.length, true);
    local.setUint16(26, n.length, true);
    parts.push(new Uint8Array(local.buffer), n, data);
    const entry = new DataView(new ArrayBuffer(46));
    entry.setUint32(0, 0x02014b50, true);
    entry.setUint16(4, 20, true);
    entry.setUint16(6, 20, true);
    entry.setUint16(8, 0x0800, true);
    entry.setUint16(14, 0x21, true);
    entry.setUint32(16, crc, true);
    entry.setUint32(20, data.length, true);
    entry.setUint32(24, data.length, true);
    entry.setUint16(28, n.length, true);
    entry.setUint32(42, offset, true);
    central.push(new Uint8Array(entry.buffer), n);
    offset += 30 + n.length + data.length;
  }
  const directory = concat(central);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, entries.length, true);
  end.setUint16(10, entries.length, true);
  end.setUint32(12, directory.length, true);
  end.setUint32(16, offset, true);
  return concat([...parts, directory, new Uint8Array(end.buffer)]);
}

/** The files in the .zip `bytes`, as `[name, bytes]` pairs. */
async function unzip(bytes) {
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let end = -1;
  for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 65557); i--) {
    if (dv.getUint32(i, true) === 0x06054b50) { end = i; break; }
  }
  if (end < 0) throw new Error("it is not a .zip file");
  const files = [];
  let at = dv.getUint32(end + 16, true);
  for (let k = dv.getUint16(end + 10, true); k > 0; k--) {
    if (dv.getUint32(at, true) !== 0x02014b50) throw new Error("its list of files is damaged");
    const method = dv.getUint16(at + 10, true);
    const packed = dv.getUint32(at + 20, true);
    const nameLen = dv.getUint16(at + 28, true);
    const local = dv.getUint32(at + 42, true);
    const name = dec.decode(bytes.subarray(at + 46, at + 46 + nameLen));
    at += 46 + nameLen + dv.getUint16(at + 30, true) + dv.getUint16(at + 32, true);
    if (name.endsWith("/") || name.startsWith("__MACOSX/") || baseOf(name).startsWith(".")) continue;
    const start = local + 30 + dv.getUint16(local + 26, true) + dv.getUint16(local + 28, true);
    const raw = bytes.subarray(start, start + packed);
    if (method === 0) {
      files.push([name, raw.slice()]);
    } else if (method === 8) {
      const stream = new Blob([raw]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
      files.push([name, new Uint8Array(await new Response(stream).arrayBuffer())]);
    } else {
      throw new Error(`${name} is compressed in a way this page cannot read`);
    }
  }
  return files;
}

/** Whether `bytes` are binary rather than text. */
function isBinary(bytes) {
  if (bytes.subarray(0, 4096).includes(0)) return true;
  try { new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, 4096)); } catch { return true; }
  return false;
}

/** A `<pre>` of what a command wrote to standard error, with errors and warnings marked. */
function stderrLines(text, classes = { error: "gp-e", warning: "gp-w" }) {
  return text.split("\n").filter(Boolean).map(line => {
    const kind = line.startsWith("error") ? classes.error : line.startsWith("warning") ? classes.warning : classes.other;
    return el("span", { class: kind }, line, "\n");
  });
}

function chips(container, items, label, onpick) {
  const buttons = items.map(item => el("button", {
    type: "button", class: "gp-chip", "aria-pressed": "false", onclick: () => pick(item),
  }, label(item)));
  function pick(item) {
    buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(items[i] === item)));
    onpick(item);
  }
  container.replaceChildren(...buttons);
  return pick;
}

const SHAPES = {
  Point: ["point", "points"],
  MultiPoint: ["group of points", "groups of points"],
  LineString: ["line", "lines"],
  MultiLineString: ["group of lines", "groups of lines"],
  Polygon: ["area (polygon)", "areas (polygons)"],
  MultiPolygon: ["group of areas (multipolygon)", "groups of areas (multipolygons)"],
  GeometryCollection: ["mixed shape", "mixed shapes"],
};

/** What `gtx info --json` says about a layer, in plain words. */
function facts(info, one, many) {
  const shapes = Object.entries(info.geometry ?? {})
    .map(([type, n]) => (SHAPES[type] ? count(n, ...SHAPES[type]) : `${number(n)} ${type}`))
    .join(", ") || "none";
  let where = "not given";
  if (info.crs) {
    const crs = [info.crs.name, info.crs.code].filter(Boolean).join(", ");
    where = info.crs.geographic
      ? `longitude and latitude, in degrees (${crs})`
      : `x and y on a flat map, in ${info.crs.unit}s (${crs})`;
  }
  return [
    el("div", { class: "gp-big" }, count(info.features, one, many)),
    el("dl", {},
      el("dt", {}, "Shapes"), el("dd", {}, shapes),
      el("dt", {}, "Coordinates"), el("dd", {}, where),
      el("dt", {}, `Facts about each one: ${count(info.fields.length, "field")}`),
      el("dd", { class: "gp-fields" }, info.fields.map(f => el("code", { title: f.type }, f.name)))),
  ];
}

/** How the layer `after` differs from `before`, both as `gtx info --json` gives them. */
function differences(before, after) {
  const d = [];
  if (before.features !== after.features) d.push(`${number(after.features)} features, not ${number(before.features)}`);
  if (JSON.stringify(before.geometry) !== JSON.stringify(after.geometry)) {
    d.push(`the shapes read back as ${Object.entries(after.geometry).map(([t, n]) => `${n} ${t}`).join(", ")}`);
  }
  const types = new Map(after.fields.map(f => [f.name, f.type]));
  const names = new Set(before.fields.map(f => f.name));
  for (const f of before.fields) {
    if (!types.has(f.name)) d.push(`no field ${f.name}`);
    else if (types.get(f.name) !== f.type) d.push(`${f.name} is ${types.get(f.name)}, not ${f.type}`);
  }
  for (const f of after.fields) if (!names.has(f.name)) d.push(`a new field ${f.name}`);
  return d;
}

// ------------------------------------------------------------------------------------------------
// Loading

const status = $("gp-status");
function setStatus(kind, ...content) {
  status.className = `gp-status ${kind}`;
  status.lastElementChild.replaceChildren(...content);
}

let gtx;
const data = {};
try {
  const t0 = performance.now();
  const fetchData = async name => {
    const res = await fetch(new URL(`../data/${name}`, import.meta.url));
    if (!res.ok) throw new Error(`${res.status} ${res.statusText} for data/${name}`);
    data[name] = new Uint8Array(await res.arrayBuffer());
  };
  [gtx] = await Promise.all([Gtx.load(new URL("gtx.wasm", import.meta.url)), ...DATA.map(fetchData)]);
  const version = gtx.workspace().run(["--version"]).text.trim();
  const ms = performance.now() - t0;
  const took = ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
  setStatus("is-ready", el("code", {}, version), ` is ready, loaded in ${took}.`);
} catch (err) {
  const hint = location.protocol === "file:"
    ? " Browsers do not load WebAssembly from a file opened directly: serve the page, as web/build.sh --open does."
    : " If you built the docs yourself, run web/build.sh first: it builds gtx.wasm.";
  setStatus("is-error", `gtx did not load (${err.message}).${hint}`);
  throw err;
}

// ------------------------------------------------------------------------------------------------
// 1. One map, many kinds of file

const LAYERS = [
  { file: "countries.geojson", label: "Countries", one: "country", many: "countries" },
  { file: "rivers.geojson", label: "Rivers", one: "river", many: "rivers" },
  { file: "lakes.geojson", label: "Lakes", one: "lake", many: "lakes" },
  { file: "places.geojson", label: "Cities", one: "city", many: "cities" },
];

const FORMATS = [
  {
    ext: "geojson", name: "GeoJSON",
    about: "Text that people can read, and that nearly every web map understands. It is big, because every coordinate is written out in digits.",
  },
  {
    ext: "shp", name: "Shapefile",
    about: "The classic format from the 1990s, and still the one most often shared. A shapefile is really several files that go together: the shapes (.shp), a table of facts (.dbf), an index (.shx), the coordinate system (.prj) and the text encoding (.cpg). It downloads as a .zip of them all.",
  },
  {
    ext: "fgb", name: "FlatGeobuf",
    about: "Compact and binary, made for speed. It starts with a spatial index, so a program can go straight to the features in one area without reading the rest: see the next section.",
  },
  {
    ext: "gpkg", name: "GeoPackage",
    about: "A small database in one file, and the format QGIS saves in. It is the modern replacement for the shapefile: one file rather than five, with no limits on field names or file size.",
  },
  {
    ext: "parquet", name: "GeoParquet",
    about: "The table format of data tools such as pandas, DuckDB and Spark. It keeps each column together and compresses it, which usually makes it the smallest.",
  },
  {
    ext: "arrow", name: "Arrow file",
    about: "Data laid out the way analysis programs hold it in memory, so it loads with almost no work. Also known as Feather.",
  },
  {
    ext: "arrows", name: "Arrow stream",
    about: "Arrow written as a stream, which a program can read as it arrives, without waiting for the end. That suits a pipe between two commands.",
  },
  {
    ext: "csv", name: "CSV",
    about: "A plain table that any spreadsheet opens. Points go in coordinate columns, and other shapes are written out as text (WKT) in a column.",
  },
];

function formats() {
  const ws = gtx.workspace();
  for (const layer of LAYERS) ws.put(layer.file, data[layer.file]);
  chips($("gp-fmt-layers"), LAYERS, layer => layer.label, layer => {
    const log = [];
    const run = args => { log.push(command(args)); return ws.run(args); };
    for (const path of [...ws.files.keys()]) if (path.startsWith("out/")) ws.remove(path);

    if (run(["render", layer.file, "-o", "map.svg", "--crs", "EPSG:8857", "--width", "760"]).ok) {
      showImage($("gp-fmt-map"), ws.get("map.svg"), "map.svg");
    }
    const info = run(["info", layer.file, "--json"]).json();
    $("gp-fmt-facts").replaceChildren(...facts(info, layer.one, layer.many));

    const rows = FORMATS.map(format => {
      const out = `out/${stemOf(layer.file)}.${format.ext}`;
      const made = run(["convert", layer.file, out]);
      const parts = made.written.map(path => [path, ws.get(path)]);
      const bytes = parts.reduce((n, [, b]) => n + b.length, 0);
      const back = made.ok ? run(["info", out, "--json"]) : made;
      return { format, out, made, parts, bytes, back, info };
    });
    const most = Math.max(...rows.map(r => r.bytes));
    const least = Math.min(...rows.filter(r => r.made.ok).map(r => r.bytes));
    $("gp-fmt-list").replaceChildren(...rows.map(r => formatRow(r, most, least, layer)));
    $("gp-fmt-cmd").textContent = log.join("\n");
  })(LAYERS[0]);
}

function formatRow(r, most, least, layer) {
  const { format, made, parts, bytes, back, info } = r;
  let check;
  if (!made.ok || !back.ok) {
    check = el("span", { class: "gp-warn" }, (made.ok ? back : made).stderr.trim());
  } else {
    const d = differences(info, back.json());
    check = d.length === 0
      ? el("span", { class: "gp-ok" }, `✓ Read back the same: ${count(info.features, layer.one, layer.many)}, ${count(info.fields.length, "field")}.`)
      : el("span", { class: "gp-warn" }, `Read back with changes: ${d.join("; ")}.`);
  }
  const warnings = made.stderr.split("\n").filter(line => line.startsWith("warning"));
  const listed = parts.length > 1 ? parts.map(([p, b]) => `.${extOf(p)} ${size(b.length)}`).join(" · ") : null;
  const pieces = listed ? el("small", {}, listed) : null;
  const save = () => {
    if (parts.length > 1) download(`${stemOf(r.out)}-${format.ext}.zip`, zip(parts.map(([p, b]) => [baseOf(p), b])));
    else download(baseOf(r.out), parts[0][1]);
  };
  return el("div", { class: "gp-fmt" },
    el("div", { class: "gp-fmt-name" },
      el("b", {}, format.name, made.ok && bytes === least ? el("span", { class: "gp-tag" }, "smallest") : null),
      el("code", {}, `.${format.ext}`)),
    el("div", { class: "gp-fmt-bar gp-bar" },
      el("span", { style: `width: ${Math.max(1.5, (bytes / most) * 100)}%` }),
      el("em", { title: made.ok ? listed : null }, made.ok ? size(bytes) : "failed", pieces)),
    el("button", { type: "button", class: "gp-btn gp-fmt-save", disabled: !made.ok, onclick: save }, "Download"),
    el("p", { class: "gp-fmt-about" }, format.about, " ", check,
      warnings.length ? [" ", el("span", { class: "gp-warn" }, warnings.join(" "))] : null));
}

// ------------------------------------------------------------------------------------------------
// 2. Finding things fast: the index of a FlatGeobuf file

/** The packed Hilbert R-tree at the start of the FlatGeobuf file `bytes`. */
function readIndex(bytes) {
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const magic = [0x66, 0x67, 0x62];
  if (!magic.every((b, i) => bytes[i] === b)) throw new Error("not a FlatGeobuf file");
  const headerLen = dv.getUint32(8, true);
  const table = 12 + dv.getUint32(12, true);
  const vtable = table - dv.getInt32(table, true);
  const vtableLen = dv.getUint16(vtable, true);
  const field = i => (4 + 2 * i < vtableLen ? dv.getUint16(vtable + 4 + 2 * i, true) : 0);
  const items = field(8) ? Number(dv.getBigUint64(table + field(8), true)) : 0;
  const nodeSize = field(9) ? dv.getUint16(table + field(9), true) : 16;
  if (nodeSize === 0) throw new Error("the file has no index");

  // The number of nodes on each level, from the leaves up, and where each level starts.
  const perLevel = [items];
  let n = items;
  do { n = Math.ceil(n / nodeSize); perLevel.push(n); } while (n !== 1);
  const total = perLevel.reduce((a, b) => a + b, 0);
  const levels = [];
  let end = total;
  for (const k of perLevel) { levels.push([end - k, end]); end -= k; }

  const indexStart = 12 + headerLen;
  const nodes = [];
  for (let i = 0; i < total; i++) {
    const at = indexStart + 40 * i;
    nodes.push({
      minX: dv.getFloat64(at, true), minY: dv.getFloat64(at + 8, true),
      maxX: dv.getFloat64(at + 16, true), maxY: dv.getFloat64(at + 24, true),
      offset: Number(dv.getBigUint64(at + 32, true)),
    });
  }
  return { items, nodeSize, levels, nodes, headerBytes: indexStart, featuresStart: indexStart + 40 * total, size: bytes.length };
}

const meets = (n, q) => n.minX <= q.maxX && n.maxX >= q.minX && n.minY <= q.maxY && n.maxY >= q.minY;

/** Searches `tree` for the box `q` the way a FlatGeobuf reader does, level by level. */
function search(tree, q) {
  const top = tree.levels.length - 1;
  const checked = new Array(tree.levels.length).fill(0);
  const touched = new Set();
  const seen = new Set();
  const todo = [[0, top]];
  while (todo.length) {
    const [first, level] = todo.pop();
    const end = Math.min(first + tree.nodeSize, tree.levels[level][1]);
    for (let pos = first; pos < end; pos++) {
      checked[level]++;
      seen.add(pos);
      if (!meets(tree.nodes[pos], q)) continue;
      touched.add(pos);
      if (level > 0) todo.push([tree.nodes[pos].offset, level - 1]);
    }
  }
  return { checked, touched, seen };
}

const PLACES = [
  { label: "Japan", box: [128, 30, 146, 46] },
  { label: "Europe", box: [-25, 34, 45, 72] },
  { label: "Southern Africa", box: [10, -36, 41, -16] },
  { label: "South America", box: [-82, -56, -34, 13] },
  { label: "The whole world", box: [-180, -90, 180, 90] },
];

function index() {
  const ws = gtx.workspace();
  ws.put("countries.geojson", data["countries.geojson"]);
  const steps = [["convert", "countries.geojson", "countries.fgb"], ["convert", "countries.fgb", "countries-in-file-order.geojson"]];
  for (const args of steps) ws.run(args);
  $("gp-idx-cmd").textContent = steps.map(command).join("\n");

  const bytes = ws.get("countries.fgb");
  const tree = readIndex(bytes);
  const features = JSON.parse(ws.text("countries-in-file-order.geojson")).features;
  const [leafStart, leafEnd] = tree.levels[0];
  const top = tree.levels.length - 1;

  // The features are in the file in the order of their leaves' offsets.
  const leaves = [];
  for (let pos = leafStart; pos < leafEnd; pos++) leaves.push(pos);
  leaves.sort((a, b) => tree.nodes[a].offset - tree.nodes[b].offset);
  const featureOf = new Map(leaves.map((pos, k) => [pos, k]));
  const featureBytes = leaves.map((pos, k) => {
    const next = k + 1 < leaves.length ? tree.nodes[leaves[k + 1]].offset : tree.size - tree.featuresStart;
    return next - tree.nodes[pos].offset;
  });

  // Each node below the root belongs to the group of the root's child above it.
  const group = new Int32Array(tree.nodes.length).fill(0);
  const mark = (pos, level, g) => {
    group[pos] = g;
    if (level === 0) return;
    const first = tree.nodes[pos].offset;
    const end = Math.min(first + tree.nodeSize, tree.levels[level - 1][1]);
    for (let c = first; c < end; c++) mark(c, level - 1, g);
  };
  const groupLevel = Math.max(top - 1, 0);
  const [groupStart, groupEnd] = tree.levels[groupLevel];
  for (let pos = groupStart; pos < groupEnd; pos++) mark(pos, groupLevel, pos - groupStart);
  const hue = g => (g * 137.508 + 20) % 360;
  const color = (g, a = 1) => `hsl(${hue(g)} 62% 42% / ${a})`;

  const paths = features.map(f => {
    const p = new Path2D();
    const g = f.geometry;
    const polygons = !g ? [] : g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
    for (const ring of polygons.flat()) {
      ring.forEach(([x, y], i) => (i ? p.lineTo(x + 180, 90 - y) : p.moveTo(x + 180, 90 - y)));
      p.closePath();
    }
    return p;
  });

  const canvas = $("gp-idx-canvas");
  const ctx = canvas.getContext("2d");
  const showLeaves = $("gp-idx-leaves");
  let query = null;
  let result = null;

  function draw() {
    const dpr = window.devicePixelRatio || 1;
    const w = Math.round(canvas.clientWidth * dpr);
    if (w === 0) return;
    if (canvas.width !== w) { canvas.width = w; canvas.height = Math.round(w / 2); }
    const s = canvas.width / 360;
    const px = dpr / s;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = "#e9f0f4";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.setTransform(s, 0, 0, s, 0, 0);
    const hit = pos => result?.touched.has(pos);

    // Each country is in its group's color: strong when it was read, faint when it was not.
    paths.forEach((p, k) => {
      const pos = leaves[k];
      ctx.fillStyle = color(group[pos], !result ? 0.42 : hit(pos) ? 0.78 : 0.16);
      ctx.fill(p, "evenodd");
    });
    ctx.lineWidth = 0.6 * px;
    ctx.strokeStyle = "#ffffff";
    for (const p of paths) ctx.stroke(p);

    const box = n => ctx.rect(n.minX + 180, 90 - n.maxY, n.maxX - n.minX, n.maxY - n.minY);
    if (showLeaves.checked || result) {
      for (let pos = leafStart; pos < leafEnd; pos++) {
        if (!showLeaves.checked && !hit(pos)) continue;
        ctx.beginPath();
        box(tree.nodes[pos]);
        ctx.lineWidth = (hit(pos) ? 1.3 : 0.8) * px;
        ctx.strokeStyle = color(group[pos], hit(pos) || !result ? 0.9 : 0.35);
        ctx.stroke();
      }
    }
    for (let level = Math.max(groupLevel, 1); level <= top; level++) {
      const [start, end] = tree.levels[level];
      for (let pos = start; pos < end; pos++) {
        const isRoot = level === top && top > groupLevel;
        ctx.beginPath();
        box(tree.nodes[pos]);
        if (isRoot) {
          ctx.setLineDash([6 * px, 4 * px]);
          ctx.lineWidth = 1.5 * px;
          ctx.strokeStyle = "#3b4045";
        } else {
          const on = !result || hit(pos);
          ctx.setLineDash(on ? [] : [4 * px, 3 * px]);
          ctx.lineWidth = (result && on ? 2.6 : on ? 1.8 : 1.2) * px;
          ctx.strokeStyle = color(group[pos], on ? 0.95 : 0.5);
        }
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }
    if (query) {
      ctx.beginPath();
      if (query.minX === query.maxX && query.minY === query.maxY) {
        ctx.arc(query.minX + 180, 90 - query.minY, 5 * px, 0, 2 * Math.PI);
      } else {
        box(query);
      }
      ctx.fillStyle = "rgba(169, 58, 44, 0.10)";
      ctx.fill();
      ctx.lineWidth = 3.5 * px;
      ctx.strokeStyle = "rgba(255, 255, 255, 0.9)";
      ctx.stroke();
      ctx.lineWidth = 2 * px;
      ctx.setLineDash([5 * px, 3 * px]);
      ctx.strokeStyle = "#a93a2c";
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }

  function update() {
    result = query ? search(tree, query) : null;
    if (result) {
      const found = [...result.touched].filter(pos => pos >= leafStart).map(pos => featureOf.get(pos));
      const boxesChecked = result.checked.reduce((a, b) => a + b, 0);
      const read = tree.headerBytes + 40 * boxesChecked + found.reduce((n, k) => n + featureBytes[k], 0);
      const share = (read / tree.size) * 100;
      const levels = [...result.checked].reverse().join(" + ");
      $("gp-idx-stats").replaceChildren(
        el("div", { class: "gp-stat" }, el("b", {}, `${number(found.length)} of ${number(tree.items)}`),
          el("span", {}, "countries read: the ones whose boxes touch the area")),
        el("div", { class: "gp-stat" }, el("b", {}, `${number(boxesChecked)} of ${number(tree.nodes.length)}`),
          el("span", {}, `boxes checked in the index, level by level from the top (${levels})`)),
        el("div", { class: "gp-stat" }, el("b", {}, `${size(read)} of ${size(tree.size)}`),
          el("span", {}, `read from the file: ${share < 1 ? share.toFixed(1) : Math.round(share)}%`),
          el("div", { class: "gp-meter" }, el("span", { style: `width: ${Math.min(100, share)}%` }))));
      const names = found.map(k => features[k].properties.NAME).sort((a, b) => a.localeCompare(b));
      const shown = names.slice(0, 24).map(n => el("b", {}, n));
      const list = shown.flatMap((b, i) => (i ? [", ", b] : [b]));
      $("gp-idx-found").replaceChildren(names.length ? "Found: " : "Nothing there: no box touches the area.",
        ...list, names.length > 24 ? `, and ${names.length - 24} more.` : names.length ? "." : "");
    } else {
      $("gp-idx-stats").replaceChildren();
      $("gp-idx-found").replaceChildren();
    }
    draw();
  }

  const pickPlace = chips($("gp-idx-presets"), PLACES, p => p.label, p => {
    const [minX, minY, maxX, maxY] = p.box;
    query = { minX, minY, maxX, maxY };
    update();
  });

  const at = e => {
    const r = canvas.getBoundingClientRect();
    const x = Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1);
    const y = Math.min(Math.max((e.clientY - r.top) / r.height, 0), 1);
    return [x * 360 - 180, 90 - y * 180];
  };
  let from = null;
  canvas.addEventListener("pointerdown", e => {
    canvas.setPointerCapture(e.pointerId);
    from = at(e);
    for (const b of $("gp-idx-presets").children) b.setAttribute("aria-pressed", "false");
  });
  canvas.addEventListener("pointermove", e => {
    if (!from) return;
    const to = at(e);
    query = {
      minX: Math.min(from[0], to[0]), minY: Math.min(from[1], to[1]),
      maxX: Math.max(from[0], to[0]), maxY: Math.max(from[1], to[1]),
    };
    update();
  });
  const stop = e => {
    if (!from) return;
    const to = at(e);
    if (Math.abs(to[0] - from[0]) < 0.5 && Math.abs(to[1] - from[1]) < 0.5) {
      query = { minX: to[0], minY: to[1], maxX: to[0], maxY: to[1] };
      update();
    }
    from = null;
  };
  canvas.addEventListener("pointerup", stop);
  canvas.addEventListener("pointercancel", () => { from = null; });
  showLeaves.addEventListener("change", draw);
  new ResizeObserver(draw).observe(canvas);
  pickPlace(PLACES[0]);
}

// ------------------------------------------------------------------------------------------------
// 3. Passing data from one command to the next

const THRESHOLDS = [100e3, 250e3, 500e3, 1e6, 2e6, 5e6, 10e6, 20e6];

const PIPE_FORMATS = [
  { format: "geojson", name: "GeoJSON", mark: 1, starts: "GeoJSON is text, and starts with {" },
  { format: "fgb", name: "FlatGeobuf", mark: 3, starts: "FlatGeobuf starts with the letters fgb" },
  { format: "gpkg", name: "GeoPackage", mark: 6, starts: "A GeoPackage is a SQLite database, and starts with the words SQLite format 3" },
  { format: "parquet", name: "GeoParquet", mark: 4, starts: "GeoParquet starts with the letters PAR1" },
  { format: "arrows", name: "Arrow stream", mark: 4, starts: "An Arrow stream starts with the bytes FF FF FF FF" },
];

const people = n => (n >= 1e6 ? `${n / 1e6} million` : `${number(n)}`);

function hex(bytes, mark) {
  const cells = [...bytes.subarray(0, 10)].map(b => b.toString(16).padStart(2, "0").toUpperCase());
  const text = [...bytes.subarray(0, 10)].map(b => (b >= 32 && b < 127 ? String.fromCharCode(b) : "·")).join("");
  return [
    el("span", { class: "gp-hex" }, el("mark", {}, cells.slice(0, mark).join(" ")), " ", cells.slice(mark).join(" "), " …"),
    el("span", { class: "gp-hex" }, el("mark", {}, text.slice(0, mark)), text.slice(mark), "…"),
  ];
}

function pipes() {
  const ws = gtx.workspace();
  ws.put("places.geojson", data["places.geojson"]);
  ws.put("countries.geojson", data["countries.geojson"]);
  const slider = $("gp-pipe-n");
  let format = PIPE_FORMATS.find(f => f.format === "parquet");

  function update() {
    const n = THRESHOLDS[Number(slider.value)];
    $("gp-pipe-n-out").textContent = `${people(n)} people`;
    const where = `pop_max > ${n}`;
    const filter = ["filter", "places.geojson", "--where", where, "--format", format.format];
    const render = ["render", "countries.geojson", "-", "-o", "map.svg", "--crs", "EPSG:8857", "--width", "1000"];
    const first = ws.run(filter);
    const second = first.ok ? ws.run(render, first.stdout) : first;
    if (second.ok) showImage($("gp-pipe-map"), ws.get("map.svg"), "map.svg");

    const kept = first.stderr.match(/kept (\d+) of (\d+)/);
    $("gp-pipe").replaceChildren(
      el("div", { class: "gp-step" }, el("code", {}, command(filter)),
        el("small", {}, kept ? `Kept ${number(+kept[1])} of ${number(+kept[2])} cities, and printed them as ${format.name}.` : first.stderr)),
      el("div", { class: "gp-flow" },
        el("span", { class: "gp-arrow", "aria-hidden": "true" }, "→"),
        el("b", {}, `${size(first.stdout.length)} of ${format.name}`),
        hex(first.stdout, format.mark).flatMap((h, i) => (i ? [el("br"), h] : [h])),
        el("br"), el("small", {}, format.starts)),
      el("div", { class: "gp-step" }, el("code", {}, command(render)),
        el("small", {}, second.ok ? "Read the cities from the pipe (that is what - means), told their format from the first bytes, and drew them over the countries." : second.stderr)));

    const sizes = PIPE_FORMATS.map(f => [f, ws.run(["filter", "places.geojson", "--where", where, "--format", f.format]).stdout.length]);
    const most = Math.max(...sizes.map(([, b]) => b));
    $("gp-pipe-sizes").replaceChildren(
      el("div", { class: "gp-sizes-h" }, `The same ${kept ? number(+kept[1]) : ""} cities in each format:`),
      ...sizes.flatMap(([f, b]) => [
        el("span", { class: f === format ? "is-current" : "" }, f.name),
        el("div", { class: "gp-bar" }, el("span", { style: `width: ${Math.max(1.5, (b / most) * 100)}%` }), el("em", {}, size(b))),
      ]));
    $("gp-pipe-cmd").textContent = `${command(filter)} \\\n  | ${command(render)}`;
  }

  chips($("gp-pipe-formats"), PIPE_FORMATS, f => f.name, f => { format = f; update(); })(format);
  slider.addEventListener("input", throttle(update));
}

// ------------------------------------------------------------------------------------------------
// 4. Flattening the globe

const CRS_PRESETS = [
  { label: "Equal Earth", kind: "code", text: "EPSG:8857" },
  { label: "Natural Earth", kind: "PROJ string", text: "+proj=natearth +datum=WGS84" },
  { label: "Europe", kind: "WKT", file: "crs/europe.wkt" },
  { label: "The United States", kind: "WKT", file: "crs/conus.wkt" },
  { label: "The Pacific", kind: "PROJJSON", file: "crs/pacific.json" },
  { label: "Centered on Finland", kind: "PROJJSON", file: "crs/finland.json" },
];

function kindOf(text) {
  const t = text.trim();
  if (t.startsWith("{")) return "PROJJSON";
  if (t.startsWith("+")) return "PROJ string";
  if (/^[A-Za-z_]+\s*\[/.test(t)) return "WKT";
  if (/^[A-Za-z]+:\d+$/.test(t)) return "code";
  return "";
}

function projections() {
  const ws = gtx.workspace();
  for (const f of ["countries.geojson", "lakes.geojson", "rivers.geojson", "places.geojson", "world.json"]) ws.put(f, data[f]);

  // The globe
  const img = $("gp-globe");
  const lonInput = $("gp-globe-lon");
  const latInput = $("gp-globe-lat");
  let lon = Number(lonInput.value);
  let lat = Number(latInput.value);
  const wrap = x => ((((x + 180) % 360) + 360) % 360) - 180;
  const degrees = (x, pos, neg) => `${Math.abs(Math.round(x))}° ${x >= 0 ? pos : neg}`;

  function globe() {
    const crs = `+proj=ortho +lat_0=${Math.round(lat)} +lon_0=${Math.round(lon)}`;
    const args = ["render", "--style", "world.json", "-o", "globe.svg", "--crs", crs, "--width", "520", "--height", "520"];
    if (ws.run(args).ok) showImage(img, ws.get("globe.svg"), "globe.svg");
    lonInput.value = Math.round(lon);
    latInput.value = Math.round(lat);
    $("gp-globe-lon-out").textContent = degrees(lon, "east", "west");
    $("gp-globe-lat-out").textContent = degrees(lat, "north", "south");
    $("gp-globe-crs").textContent = crs;
    $("gp-globe-cmd").textContent = command(args);
  }
  const redraw = throttle(globe);
  lonInput.addEventListener("input", () => { lon = Number(lonInput.value); redraw(); });
  latInput.addEventListener("input", () => { lat = Number(latInput.value); redraw(); });

  let drag = null;
  img.addEventListener("pointerdown", e => {
    img.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, lon, lat };
    spin(false);
  });
  img.addEventListener("pointermove", e => {
    if (!drag) return;
    const k = 180 / img.clientWidth;
    lon = wrap(drag.lon - (e.clientX - drag.x) * k);
    lat = Math.max(-90, Math.min(90, drag.lat + (e.clientY - drag.y) * k));
    redraw();
  });
  const release = () => { drag = null; };
  img.addEventListener("pointerup", release);
  img.addEventListener("pointercancel", release);

  const spinButton = $("gp-globe-spin");
  let spinning = false;
  let visible = true;
  function turn() {
    if (!spinning || !visible) return;
    lon = wrap(lon + 4);
    globe();
    requestAnimationFrame(turn);
  }
  function spin(on) {
    spinning = on;
    spinButton.textContent = on ? "Stop" : "Spin it";
    if (on) requestAnimationFrame(turn);
  }
  spinButton.addEventListener("click", () => spin(!spinning));
  new IntersectionObserver(entries => {
    visible = entries[0].isIntersecting;
    if (visible && spinning) requestAnimationFrame(turn);
  }).observe(img);
  globe();

  // Four ways to write a CRS
  const textarea = $("gp-crs-text");
  const kind = $("gp-crs-kind");
  let preset = null;
  const presetText = p => (p.file ? dec.decode(data[p.file]) : p.text);

  function draw() {
    const text = textarea.value.trim();
    if (!text) return;
    const long = text.includes("\n") || text.length > 60;
    const file = preset?.file ? baseOf(preset.file) : `my-crs.${kindOf(text) === "PROJJSON" ? "json" : "txt"}`;
    const shown = long ? `"$(cat ${file})"` : quote(text);
    const describe = ws.run(["crs", text]);
    const lines = [`gtx crs ${shown}`];
    const out = $("gp-crs-out");
    if (!describe.ok) {
      out.replaceChildren(...stderrLines(describe.stderr));
      $("gp-crs-cmd").textContent = lines.join("\n");
      return;
    }
    const args = ["render", "--style", "world.json", "-o", "map.svg", "--crs", text, "--width", "760", "--height", "460"];
    const map = ws.run(args);
    lines.push(`gtx render --style world.json -o map.svg --crs ${shown} --width 760 --height 460`);
    if (long) lines.push("", `# ${file} holds the text in the box above.`);
    out.replaceChildren(el("span", { class: "gp-small" }, "What gtx understood:\n"), describe.text, ...stderrLines(map.stderr.replace(/^wrote .*\n?/m, "")));
    if (map.ok) showImage($("gp-crs-map"), ws.get("map.svg"), "map.svg");
    $("gp-crs-cmd").textContent = lines.join("\n");
  }

  const pickPreset = chips($("gp-crs-presets"), CRS_PRESETS, p => [p.label, el("small", {}, p.kind)], p => {
    preset = p;
    textarea.value = presetText(p);
    kind.textContent = kindOf(textarea.value);
    draw();
  });
  textarea.addEventListener("input", () => {
    preset = null;
    for (const b of $("gp-crs-presets").children) b.setAttribute("aria-pressed", "false");
    kind.textContent = kindOf(textarea.value);
  });
  textarea.addEventListener("keydown", e => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) draw(); });
  $("gp-crs-go").addEventListener("click", draw);
  pickPreset(CRS_PRESETS[4]);
}

// ------------------------------------------------------------------------------------------------
// 5. Open your own file

const READS = ["shp", "geojson", "json", "geojsonl", "geojsons", "geojsonseq", "ndjson", "jsonl", "fgb", "gpkg", "parquet", "geoparquet", "arrow", "feather", "ipc", "arrows", "csv", "tsv", "txt"];

function yours() {
  const ws = gtx.workspace();
  const drop = $("gp-drop");
  const input = $("gp-drop-input");
  const out = $("gp-yours-out");
  const log = $("gp-yours-log");

  function problem(...message) {
    out.hidden = false;
    out.querySelector(".gp-split").hidden = true;
    $("gp-yours-save").parentElement.hidden = true;
    log.hidden = false;
    log.replaceChildren(...message);
  }

  async function open(list) {
    if (!list.length) return;
    const entries = [];
    try {
      for (const file of list) {
        const bytes = new Uint8Array(await file.arrayBuffer());
        if (extOf(file.name) === "zip") entries.push(...(await unzip(bytes)).map(([name, b]) => [baseOf(name), b]));
        else entries.push([file.name, bytes]);
      }
    } catch (err) {
      problem(`That file could not be opened: ${err.message}.`);
      return;
    }
    ws.files.clear();
    for (const [name, bytes] of entries) ws.put(name, bytes);
    const names = entries.map(([name]) => name);
    const main = names.find(n => extOf(n) === "shp") ?? names.find(n => READS.includes(extOf(n)));
    if (!main) {
      problem(`GroundTruth does not read ${names.map(n => `.${extOf(n) || n}`).join(", ")} files. It reads GeoJSON, CSV, shapefiles, FlatGeobuf, GeoPackages, GeoParquet and Arrow.`);
      return;
    }
    drop.querySelector("strong").textContent = `Reading ${main}…`;
    await nextFrame();
    show(main);
    drop.querySelector("strong").textContent = "Drop other files here, or click to choose them";
  }

  function show(main) {
    const commands = [];
    const run = args => { commands.push(command(args)); return ws.run(args); };
    const info = run(["info", main, "--json"]);
    if (!info.ok) {
      problem(...stderrLines(info.stderr));
      $("gp-yours-cmd").textContent = commands.join("\n");
      return;
    }
    const facts_ = facts(info.json(), "feature", "features");
    $("gp-yours-facts").replaceChildren(el("div", { class: "gp-small" }, main), ...facts_);
    const map = run(["render", main, "-o", "map.svg", "--width", "760"]);
    out.hidden = false;
    out.querySelector(".gp-split").hidden = false;
    $("gp-yours-save").parentElement.hidden = false;
    $("gp-yours-map").hidden = !map.ok;
    if (map.ok) showImage($("gp-yours-map"), ws.get("map.svg"), "map.svg");
    const notes = [info.stderr, map.ok ? map.stderr.replace(/^wrote .*\n?/m, "") : map.stderr].join("");
    log.hidden = !notes.trim();
    log.replaceChildren(...stderrLines(notes));
    $("gp-yours-cmd").textContent = commands.join("\n");

    chips($("gp-yours-save"), FORMATS, f => f.name, f => {
      const target = `converted/${stemOf(main)}.${f.ext}`;
      const made = run(["convert", main, target]);
      $("gp-yours-cmd").textContent = commands.join("\n");
      log.hidden = !made.stderr.trim();
      log.replaceChildren(...stderrLines(made.stderr));
      for (const b of $("gp-yours-save").children) b.setAttribute("aria-pressed", "false");
      if (!made.ok) return;
      const parts = made.written.map(p => [baseOf(p), ws.get(p)]);
      if (parts.length > 1) download(`${stemOf(main)}-${f.ext}.zip`, zip(parts));
      else download(parts[0][0], parts[0][1]);
    });
  }

  input.addEventListener("change", () => { open([...input.files]); input.value = ""; });
  drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("is-over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("is-over"));
  drop.addEventListener("drop", e => {
    e.preventDefault();
    drop.classList.remove("is-over");
    open([...e.dataTransfer.files]);
  });
}

// ------------------------------------------------------------------------------------------------
// 6. The command line

const TERMINAL_FILES = {
  "countries.geojson": "countries.geojson", "lakes.geojson": "lakes.geojson", "rivers.geojson": "rivers.geojson",
  "places.geojson": "places.geojson", "places.csv": "places.csv", "world.json": "world.json",
  "pacific.json": "crs/pacific.json",
};

const EXAMPLES = [
  "gtx info countries.geojson",
  "gtx convert countries.geojson countries.parquet",
  "gtx info countries.parquet",
  "gtx filter places.csv --where \"pop_max > 10e6\" --format arrows | gtx info -",
  "gtx filter countries.geojson --where \"CONTINENT = 'Africa'\" --format fgb | gtx render - -o africa.svg --crs EPSG:8857",
  "gtx render --style world.json -o globe.png --crs '+proj=ortho +lat_0=40 +lon_0=-30' --width 500 --height 500",
  "gtx crs \"$(cat pacific.json)\"",
  "gtx --help",
];

const HELP = `Commands that work here:
  gtx ...             GroundTruth; try gtx --help, or gtx help COMMAND
  ls                  list the files
  cat FILE            print a file
  head [-n N] [FILE]  print the first lines of a file, or of what is piped in
  echo TEXT           print text
  rm FILE...          remove files
  open FILE           show a map, or print a file
  download FILE       save a file to your computer
  clear               clear the screen
  reset               put the files back as they were

A pipe (|) passes what one command prints to the next, and > FILE saves it.
Quotes work as in a shell, and "$(cat FILE)" stands for the text of FILE.
The files are in memory: they go when you leave the page.
`;

const TEXT_SHOWN = 20000;

function terminal() {
  const ws = gtx.workspace();
  const reset = () => {
    ws.files.clear();
    for (const [name, source] of Object.entries(TERMINAL_FILES)) ws.put(name, data[source]);
  };
  reset();

  const out = $("gp-term-out");
  const input = $("gp-term-input");
  const list = $("gp-term-files");
  const history = [];
  let back = 0;
  let fresh = new Set();
  let opened = null;

  const ok = (args, text) => new Run(args, 0, enc.encode(text), "");
  const fail = (args, message) => new Run(args, 1, new Uint8Array(), `${message}\n`);
  const missing = (name, path) => fail([name, path], `${name}: ${path}: no such file`);
  const shown = [];

  const builtins = {
    help: args => ok(args, HELP),
    ls: args => {
      const names = [...ws.files.keys()].sort();
      const width = Math.max(...names.map(n => n.length), 0);
      return ok(args, names.map(n => `${n.padEnd(width)}  ${size(ws.get(n).length)}\n`).join(""));
    },
    cat: (args, stdin) => {
      if (!args.length) return new Run(args, 0, stdin, "");
      for (const path of args) if (!ws.files.has(path)) return missing("cat", path);
      return new Run(args, 0, concat(args.map(path => ws.get(path))), "");
    },
    head: (args, stdin) => {
      let n = 10;
      const rest = [...args];
      if (rest[0] === "-n") { n = Number(rest[1]); rest.splice(0, 2); }
      else if (/^-\d+$/.test(rest[0] ?? "")) n = Number(rest.shift().slice(1));
      if (!Number.isInteger(n) || n < 0) return fail(["head", ...args], "head: give the number of lines as -n N");
      let bytes = stdin;
      if (rest.length) {
        if (!ws.files.has(rest[0])) return missing("head", rest[0]);
        bytes = ws.get(rest[0]);
      }
      let at = 0;
      for (let k = 0; k < n && at < bytes.length; k++) {
        const nl = bytes.indexOf(10, at);
        at = nl < 0 ? bytes.length : nl + 1;
      }
      return new Run(args, 0, bytes.subarray(0, at), "");
    },
    echo: args => ok(args, `${args.join(" ")}\n`),
    rm: args => {
      for (const path of args) if (!ws.files.has(path)) return missing("rm", path);
      for (const path of args) ws.remove(path);
      return ok(args, "");
    },
    open: args => {
      const path = args[0];
      if (!ws.files.has(path)) return missing("open", path);
      if (["svg", "png"].includes(extOf(path))) {
        shown.push(path);
        return ok(args, "");
      }
      return new Run(args, 0, ws.get(path), "");
    },
    download: args => {
      for (const path of args) if (!ws.files.has(path)) return missing("download", path);
      for (const path of args) download(baseOf(path), ws.get(path));
      return ok(args, args.length ? "" : "download: name a file\n");
    },
    reset: args => { reset(); return ok(args, "The files are back as they were.\n"); },
  };

  /** Puts the text of the file in each `$(cat FILE)`. */
  function substitute(line) {
    return line.replace(/"\$\(cat\s+([^)\s]+)\s*\)"|\$\(cat\s+([^)\s]+)\s*\)/g, (_, a, b) => {
      const path = a ?? b;
      if (!ws.files.has(path)) throw new SyntaxError(`cat: ${path}: no such file`);
      return quote(dec.decode(ws.get(path)));
    });
  }

  function print(...nodes) { out.append(...nodes); }

  function printOutput(bytes) {
    if (!bytes.length) return;
    if (isBinary(bytes)) {
      print(el("pre", { class: "gp-t-dim" }, `(${size(bytes.length)} of binary data. A terminal cannot show it: give gtx an output file, or pipe it to another command.)`));
      return;
    }
    const text = dec.decode(bytes.subarray(0, TEXT_SHOWN));
    print(el("pre", {}, text));
    if (bytes.length > TEXT_SHOWN) print(el("pre", { class: "gp-t-dim" }, `… and ${size(bytes.length - TEXT_SHOWN)} more. Save it with > FILE, or give gtx an output file.`));
  }

  function printImage(path) {
    const img = el("img", { alt: path });
    img.addEventListener("load", () => { out.scrollTop = out.scrollHeight; }, { once: true });
    showImage(img, ws.get(path), path);
    print(img);
  }

  function execute(line) {
    const typed = line.trim();
    if (!typed) return;
    if (history.at(-1) !== typed) history.push(typed);
    back = 0;
    print(el("pre", { class: "gp-t-cmd" }, typed));
    if (typed === "clear") { out.replaceChildren(); return; }

    let runs;
    let target = null;
    try {
      let rest = typed;
      const redirect = rest.match(/\s>\s*([^\s'"|>]+)\s*$/);
      if (redirect) { target = redirect[1]; rest = rest.slice(0, redirect.index); }
      shown.length = 0;
      runs = ws.sh(substitute(rest), builtins);
    } catch (err) {
      print(el("pre", { class: "gp-t-err" }, `${err.message}`));
      return finish([]);
    }
    for (const r of runs) {
      if (r.stderr) print(el("pre", {}, stderrLines(r.stderr, { error: "gp-t-err", warning: "gp-t-warn", other: "gp-t-dim" })));
    }
    const last = runs.at(-1);
    const written = new Set(runs.flatMap(r => r.written));
    if (last?.ok && target) {
      ws.put(target, last.stdout);
      written.add(target);
    } else if (last) {
      printOutput(last.stdout);
    }
    for (const path of shown) printImage(path);
    for (const path of written) {
      if (["svg", "png"].includes(extOf(path))) printImage(path);
    }
    if (written.size) {
      print(el("pre", { class: "gp-t-dim" }, "Saved: ",
        [...written].map(path => el("button", { type: "button", title: `Download ${path}`, onclick: () => download(baseOf(path), ws.get(path)) }, `${path} ↓`))));
    }
    finish(written);
  }

  function finish(written) {
    fresh = new Set(written);
    files();
    out.scrollTop = out.scrollHeight;
  }

  function act(line) {
    input.value = "";
    execute(line);
    input.focus({ preventScroll: true });
  }

  function files() {
    const names = [...ws.files.keys()].sort();
    list.replaceChildren(...names.map(name => {
      const isLayer = READS.includes(extOf(name)) && name !== "world.json" && name !== "pacific.json";
      const actions = [
        isLayer ? ["Describe", () => act(`gtx info ${quote(name)}`)] : null,
        ["svg", "png"].includes(extOf(name)) ? ["Show", () => act(`open ${quote(name)}`)] : null,
        !isLayer && !["svg", "png"].includes(extOf(name)) ? ["Show", () => act(`head -n 40 ${quote(name)}`)] : null,
        ["Download", () => download(baseOf(name), ws.get(name))],
        ["Remove", () => act(`rm ${quote(name)}`)],
      ].filter(Boolean);
      const item = el("li", { class: [fresh.has(name) ? "is-new" : "", opened === name ? "is-open" : ""].join(" ").trim() || null },
        el("button", {
          type: "button", "aria-expanded": String(opened === name),
          onclick: () => { opened = opened === name ? null : name; files(); },
        }, el("span", {}, name), el("span", {}, size(ws.get(name).length))),
        opened === name ? el("div", { class: "gp-file-actions" }, actions.map(([label, fn]) => el("button", { type: "button", onclick: fn }, label))) : null);
      return item;
    }));
  }

  function complete() {
    const value = input.value.slice(0, input.selectionStart);
    const word = value.match(/[^\s'"|]*$/)[0];
    const names = [...ws.files.keys()].filter(n => n.startsWith(word));
    if (!names.length) return;
    let common = names[0];
    for (const n of names) while (!n.startsWith(common)) common = common.slice(0, -1);
    if (common.length > word.length) {
      input.setRangeText(common.slice(word.length) + (names.length === 1 ? " " : ""), input.selectionStart, input.selectionStart, "end");
    } else if (names.length > 1) {
      print(el("pre", { class: "gp-t-dim" }, names.join("  ")));
      out.scrollTop = out.scrollHeight;
    }
  }

  $("gp-term-form").addEventListener("submit", e => {
    e.preventDefault();
    act(input.value);
  });
  input.addEventListener("keydown", e => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      if (!history.length) return;
      e.preventDefault();
      back = Math.max(0, Math.min(history.length, back + (e.key === "ArrowUp" ? 1 : -1)));
      input.value = back ? history[history.length - back] : "";
    } else if (e.key === "Tab" && input.value.trim()) {
      e.preventDefault();
      complete();
    }
  });
  out.addEventListener("click", e => {
    if (e.target === out && !getSelection().toString()) input.focus({ preventScroll: true });
  });

  $("gp-term-examples").replaceChildren(...EXAMPLES.map(line => el("button", {
    type: "button", class: "gp-chip", onclick: () => act(line),
  }, line)));

  print(el("pre", { class: "gp-t-help" }, "This is gtx, running in your browser. Click an example above, or type a command; help lists them."));
  execute("ls");
}

// ------------------------------------------------------------------------------------------------

for (const section of [formats, index, pipes, projections, yours, terminal]) {
  await nextFrame();
  try {
    section();
  } catch (err) {
    console.error(err);
  }
}
