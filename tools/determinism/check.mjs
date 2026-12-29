// Checks that gtx makes the same bytes wherever it runs: natively, twice, and as WebAssembly,
// in the build the playground loads.
//
// Each command below is run on the fixtures by build/gtx, in a directory of their copies, twice,
// and by build/gtx.wasm, through docs/playground/assets/gtx.js, on the same files held in
// memory. Its exit status, what it printed, and every file it wrote must be the same, byte for
// byte, each time. The commands convert between every format gtx writes, reproject to a CRS of
// each method it has, run each operation, draw maps in SVG and PNG, and write an op log in
// deterministic mode.
//
// The native runs are in deterministic mode (GTX_DETERMINISTIC=1). The playground has no
// environment and no clock, so its op log says that each operation ran at 1970-01-01T00:00:00Z,
// in 0 ms, as deterministic mode does; it has no directory to record, so `cwd` is left out of
// the native log's lines before they are compared.
//
// The results go to OUT/results.json and OUT/index.html. The status is 1 when any command
// differs.
//
// Usage: node tools/determinism/check.mjs [--gtx PATH] [--wasm PATH] [--out DIR] [-k TEXT]
//
// Needs build/gtx (`blood build gtx.main -o build/gtx`) and build/gtx.wasm (`web/build.sh`).

import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

function options() {
  const o = { gtx: path.join(ROOT, "build/gtx"), wasm: path.join(ROOT, "build/gtx.wasm"), out: path.join(ROOT, "build/determinism"), only: "" };
  const argv = process.argv.slice(2);
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const value = () => {
      if (i + 1 >= argv.length) fail(`${a} needs a value`);
      return argv[++i];
    };
    if (a === "--gtx") o.gtx = path.resolve(value());
    else if (a === "--wasm") o.wasm = path.resolve(value());
    else if (a === "--out") o.out = path.resolve(value());
    else if (a === "-k") o.only = value();
    else if (a === "-h" || a === "--help") {
      console.log("Usage: node tools/determinism/check.mjs [--gtx PATH] [--wasm PATH] [--out DIR] [-k TEXT]");
      process.exit(0);
    } else fail(`there is no option ${a}`);
  }
  return o;
}

function fail(message) {
  console.error(`check: ${message}`);
  process.exit(2);
}

// The files the commands read, by the name they have in the working directory, and where each
// is in the repository.
const FIXTURES = {
  "countries.geojson": "tests/fixtures/ne/countries.geojson",
  "lakes.geojson": "tests/fixtures/ne/lakes.geojson",
  "rivers.geojson": "tests/fixtures/ne/rivers.geojson",
  "places.geojson": "tests/fixtures/ne/places.geojson",
  "places.csv": "tests/fixtures/ne/places.csv",
  "lakes.parquet": "tests/fixtures/geoparquet/lakes-2.0.0.parquet",
  "lakes.arrow": "tests/fixtures/arrow/lakes-geoarrow.arrow",
  "world.json": "docs/user_guide/styles/world.json",
};
for (const ext of ["shp", "shx", "dbf", "prj", "cpg"]) FIXTURES[`countries.${ext}`] = `tests/fixtures/gdal/countries.${ext}`;
FIXTURES["countries.fgb"] = "tests/fixtures/gdal/countries.fgb";
// Layers with Z and M.
FIXTURES["polygons-zm.parquet"] = "tests/fixtures/gdal/polygons-zm.parquet";
FIXTURES["points-z.arrow"] = "tests/fixtures/gdal/points-z.arrow";
for (const ext of ["shp", "shx", "dbf", "prj", "cpg"]) FIXTURES[`lines-m.${ext}`] = `tests/fixtures/gdal/lines-m.${ext}`;

const WRITES = ["geojson", "geojsonl", "csv", "shp", "fgb", "parquet", "arrow"];

// One CRS for each method gtx has, and a PROJ string.
const CRSS = [
  "EPSG:3857", "EPSG:3395", "EPSG:32633", "EPSG:3035", "EPSG:5070", "EPSG:2154", "EPSG:3413",
  "EPSG:3031", "EPSG:8857", "ESRI:54009", "ESRI:54030", "ESRI:54077", "EPSG:4087", "EPSG:6933", "EPSG:4258",
  "+proj=ortho +lat_0=40 +lon_0=-100",
];

/** The commands: each a name, its arguments, and, for one that reads a pipe, the job whose
 * standard output is its standard input. Each writes only in out/ID/. */
function jobs() {
  const out = [];
  let n = 0;
  const add = (name, args, stdin) => {
    const id = String(++n).padStart(3, "0");
    out.push({ id, name, args: args.map(a => a.replaceAll("@", `out/${id}/`)), stdin });
    return id;
  };
  for (const src of ["countries.geojson", "countries.shp", "countries.fgb", "lakes.parquet", "lakes.arrow", "places.csv", "rivers.geojson",
                     "polygons-zm.parquet", "points-z.arrow", "lines-m.shp"]) {
    const from = src.split(".").pop();
    for (const to of WRITES) {
      if (to !== from) add(`convert ${src} to .${to}`, ["convert", src, `@x.${to}`]);
    }
  }
  for (const crs of CRSS) add(`reproject countries.geojson to ${crs}`, ["reproject", "countries.geojson", "@x.fgb", "--to", crs]);
  add("reproject rivers.geojson to EPSG:8857", ["reproject", "rivers.geojson", "@x.geojson", "--to", "EPSG:8857"]);
  add("reproject places.csv to EPSG:3857", ["reproject", "places.csv", "@x.parquet", "--to", "EPSG:3857"]);
  add("reproject lakes.parquet to EPSG:3035", ["reproject", "lakes.parquet", "@x.geojson", "--to", "EPSG:3035"]);
  add("clip countries.geojson to Europe", ["clip", "countries.geojson", "@x.geojson", "--bbox", "-25,34,45,72"]);
  add("clip countries.fgb to Europe, from its index", ["clip", "countries.fgb", "@x.fgb", "--bbox", "-25,34,45,72"]);
  add("simplify countries.geojson", ["simplify", "countries.geojson", "@x.geojson", "--tolerance", "0.1"]);
  add("simplify rivers.geojson", ["simplify", "rivers.geojson", "@x.geojson", "--tolerance", "0.05"]);
  add("simplify countries.geojson by Visvalingam", ["simplify", "countries.geojson", "@x.geojson", "--tolerance", "0.1", "--method", "visvalingam"]);
  add("reproject polygons-zm.parquet to EPSG:3035", ["reproject", "polygons-zm.parquet", "@x.parquet", "--to", "EPSG:3035"]);
  add("centroid countries.geojson", ["centroid", "countries.geojson", "@x.geojson"]);
  add("area of countries in km²", ["area", "countries.geojson", "@x.csv", "--unit", "km2"]);
  add("length of rivers in km", ["length", "rivers.geojson", "@x.csv", "--unit", "km"]);
  add("filter places.csv", ["filter", "places.csv", "@x.geojson", "--where", "pop_max > 1e6 and adm0name = 'China'"]);
  add("select fields of countries.shp", ["select", "countries.shp", "@x.csv", "--fields", "NAME, POP_EST"]);
  add("validate countries.geojson, as JSON", ["validate", "countries.geojson", "--json"]);
  add("info countries.fgb, as JSON", ["info", "countries.fgb", "--json"]);
  add("info lakes.parquet", ["info", "lakes.parquet"]);
  add("info polygons-zm.parquet", ["info", "polygons-zm.parquet"]);
  add("an error: reproject to a CRS gtx does not know", ["reproject", "countries.geojson", "@x.geojson", "--to", "EPSG:9999"]);
  add("an error: filter on a field there is not", ["filter", "places.csv", "@x.csv", "--where", "popmax > 1"]);
  const piped = add("filter places.csv to standard output", ["filter", "places.csv", "--where", "pop_max > 5e6", "--quiet"]);
  add("reproject standard input to EPSG:8857", ["reproject", "-", "@x.geojson", "--to", "EPSG:8857"], piped);
  add("render countries and lakes as SVG", ["render", "countries.geojson", "lakes.geojson", "-o", "@map.svg", "--crs", "EPSG:8857"]);
  add("render the world style as SVG, with labels as paths", ["render", "--style", "world.json", "-o", "@map.svg", "--width", "800", "--text", "paths"]);
  add("render the world style as PNG", ["render", "--style", "world.json", "-o", "@map.png", "--width", "800"]);
  add("render Europe as PNG, in its own CRS", ["render", "countries.fgb", "rivers.geojson", "-o", "@map.png", "--crs", "EPSG:3035", "--bbox", "-25,34,45,72", "--width", "600"]);
  add("render an orthographic globe as PNG", ["render", "countries.geojson", "-o", "@map.png", "--crs", "+proj=ortho +lat_0=40 +lon_0=-100", "--width", "500"]);
  return out;
}

/** The op log jobs: operations that each add a line to out/ID/ops.jsonl. */
function logJobs(start) {
  const id = String(start).padStart(3, "0");
  const log = `out/${id}/ops.jsonl`;
  return {
    id,
    name: "an op log of five operations, in deterministic mode",
    log,
    steps: [
      ["clip", "countries.geojson", `out/${id}/europe.geojson`, "--bbox", "-25,34,45,72", "--log", log],
      ["reproject", `out/${id}/europe.geojson`, `out/${id}/europe.fgb`, "--to", "EPSG:3035", "--log", log],
      ["area", `out/${id}/europe.fgb`, `out/${id}/areas.parquet`, "--unit", "km2", "--log", log],
      ["validate", "countries.shp", "--log", log],
      ["info", `out/${id}/areas.parquet`, "--json", "--log", log],
    ],
  };
}

/** Every file under `dir`, by its path relative to `base`, with its bytes. */
function filesUnder(base, dir) {
  const found = new Map();
  const walk = d => {
    if (!fs.existsSync(d)) return;
    for (const e of fs.readdirSync(d, { withFileTypes: true }).sort((a, b) => a.name < b.name ? -1 : 1)) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else found.set(path.relative(base, p).split(path.sep).join("/"), fs.readFileSync(p));
    }
  };
  walk(dir);
  return found;
}

/** The environment native runs have: deterministic mode, and nothing of this one's that gtx
 * reads. */
function nativeEnv() {
  return { PATH: process.env.PATH, HOME: process.env.HOME, GTX_DETERMINISTIC: "1" };
}

function runNative(gtx, work, args, stdin) {
  const p = spawnSync(gtx, args, { cwd: work, input: stdin ?? Buffer.alloc(0), env: nativeEnv(), maxBuffer: 1 << 30 });
  if (p.error) throw p.error;
  return { status: p.status, stdout: p.stdout, stderr: p.stderr.toString() };
}

function runWasm(g, args, stdin) {
  const r = g.run(args, stdin ?? new Uint8Array());
  return { status: r.status, stdout: Buffer.from(r.stdout), stderr: r.stderr };
}

/** The first place `a` and `b` differ, as words. */
function difference(a, b) {
  if (a.status !== b.status) return `the status is ${a.status}, and ${b.status}`;
  if (Buffer.compare(a.stdout, b.stdout) !== 0) return `standard output differs ${where(a.stdout, b.stdout)}`;
  if (a.stderr !== b.stderr) return `standard error differs: ${JSON.stringify(a.stderr.slice(0, 200))}, and ${JSON.stringify(b.stderr.slice(0, 200))}`;
  const names = new Set([...a.files.keys(), ...b.files.keys()]);
  for (const name of [...names].sort()) {
    const x = a.files.get(name);
    const y = b.files.get(name);
    if (!x) return `${name} is only written the second time`;
    if (!y) return `${name} is only written the first time`;
    if (Buffer.compare(x, y) !== 0) return `${name} differs ${where(x, y)}`;
  }
  return null;
}

function where(a, b) {
  let i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  return `from byte ${i} (${a.length} and ${b.length} bytes)`;
}

/** A log's lines without `cwd`, which a run in memory has none of. */
function withoutCwd(bytes) {
  return Buffer.from(bytes.toString().replace(/,"cwd":"(?:[^"\\]|\\.)*"/g, ""));
}

async function main() {
  const o = options();
  for (const [p, how] of [[o.gtx, "blood build gtx.main -o build/gtx"], [o.wasm, "web/build.sh"]]) {
    if (!fs.existsSync(p)) fail(`there is no ${p}; build it with \`${how}\``);
  }
  const { Gtx } = await import(pathToFileURL(path.join(ROOT, "docs/playground/assets/gtx.js")).href);
  const g = await Gtx.load(new Uint8Array(fs.readFileSync(o.wasm)));

  const work = fs.mkdtempSync(path.join(os.tmpdir(), "gtx-determinism-"));
  for (const [name, from] of Object.entries(FIXTURES)) {
    const bytes = fs.readFileSync(path.join(ROOT, from));
    fs.writeFileSync(path.join(work, name), bytes);
    g.put(name, new Uint8Array(bytes));
  }

  const version = runNative(o.gtx, work, ["--version"]).stdout.toString().trim();
  const all = jobs();
  const results = [];
  const stdouts = new Map();
  const record = (job, args, native, again, wasm) => {
    const differs = difference(native, again) ?? null;
    const across = differs ? null : difference(native, wasm);
    let bytes = native.stdout.length;
    for (const b of native.files.values()) bytes += b.length;
    const digest = createHash("sha256");
    digest.update(native.stdout);
    for (const [name, b] of [...native.files].sort()) digest.update(name).update(b);
    const r = {
      id: job.id,
      name: job.name,
      command: args,
      status: native.status,
      files: [...native.files.keys()],
      bytes,
      sha256: digest.digest("hex"),
      runs: differs,
      targets: across,
    };
    results.push(r);
    const mark = differs || across ? "!!" : "  ";
    console.log(`${mark} ${job.id} ${job.name.padEnd(56)} ${String(native.status).padStart(2)} ${String(bytes).padStart(9)} bytes  ${differs ?? across ?? "same"}`);
  };

  for (const job of all) {
    if (!job.name.includes(o.only)) continue;
    const stdin = job.stdin ? stdouts.get(job.stdin) : undefined;
    const dir = path.join(work, "out", job.id);
    const native = [];
    for (let i = 0; i < 2; i++) {
      fs.rmSync(dir, { recursive: true, force: true });
      const r = runNative(o.gtx, work, job.args, stdin);
      r.files = filesUnder(work, dir);
      native.push(r);
    }
    const wasm = runWasm(g, job.args, stdin);
    wasm.files = new Map();
    for (const [p, b] of g.files) {
      if (p.startsWith(`out/${job.id}/`)) {
        wasm.files.set(p, Buffer.from(b));
        g.remove(p);
      }
    }
    stdouts.set(job.id, native[0].stdout);
    record(job, ["gtx", ...job.args], native[0], native[1], wasm);
  }

  const lj = logJobs(all.length + 1);
  if (lj.name.includes(o.only)) {
    const dir = path.join(work, "out", lj.id);
    const native = [];
    for (let i = 0; i < 2; i++) {
      fs.rmSync(dir, { recursive: true, force: true });
      const runs = lj.steps.map(args => runNative(o.gtx, work, args));
      const files = filesUnder(work, dir);
      files.set(lj.log, withoutCwd(files.get(lj.log) ?? Buffer.alloc(0)));
      native.push({ status: Math.max(...runs.map(r => r.status)), stdout: Buffer.concat(runs.map(r => r.stdout)), stderr: runs.map(r => r.stderr).join(""), files });
    }
    const runs = lj.steps.map(args => runWasm(g, args));
    const files = new Map();
    for (const [p, b] of g.files) {
      if (p.startsWith(`out/${lj.id}/`)) {
        files.set(p, Buffer.from(b));
        g.remove(p);
      }
    }
    const wasm = { status: Math.max(...runs.map(r => r.status)), stdout: Buffer.concat(runs.map(r => r.stdout)), stderr: runs.map(r => r.stderr).join(""), files };
    record(lj, lj.steps.map(a => ["gtx", ...a].join(" ")), native[0], native[1], wasm);
  }

  fs.rmSync(work, { recursive: true, force: true });
  fs.mkdirSync(o.out, { recursive: true });
  const meta = {
    gtx: version,
    native: `${os.type()} ${os.release()} ${os.arch()}${os.cpus()[0] ? `, ${os.cpus()[0].model}` : ""}`,
    wasm: `wasm32, in Node ${process.version}`,
    at: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
  };
  fs.writeFileSync(path.join(o.out, "results.json"), JSON.stringify({ meta, results }, null, 2) + "\n");
  fs.writeFileSync(path.join(o.out, "index.html"), page(meta, results));
  console.error(`check: wrote ${path.join(o.out, "index.html")}`);
  process.exit(results.some(r => r.runs || r.targets) ? 1 : 0);
}

const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

function shell(args) {
  if (typeof args[0] === "string" && args[0].includes(" ")) return args.join("\n");
  return args.map(a => /^[\w@%+=:,./-]+$/.test(a) ? a : `'${a.replaceAll("'", "'\\''")}'`).join(" ");
}

function page(meta, results) {
  const same = results.filter(r => !r.runs && !r.targets).length;
  const kb = n => n < 1000 ? `${n} B` : n < 1e6 ? `${(n / 1e3).toFixed(1)} kB` : `${(n / 1e6).toFixed(2)} MB`;
  const rows = results.map(r => {
    const ok = !r.runs && !r.targets;
    return `<tr class="${ok ? "ok" : "bad"}"><td class="n">${r.id}</td><td>${esc(r.name)}<pre>${esc(shell(r.command))}</pre></td>` +
      `<td class="n">${r.status}</td><td>${r.files.map(f => esc(f.replace(/^out\/\d+\//, ""))).join("<br>") || "<span class=dim>standard output</span>"}</td>` +
      `<td class="n">${kb(r.bytes)}</td><td><code>${r.sha256.slice(0, 16)}</code></td>` +
      `<td>${r.runs ? esc(r.runs) : "same"}</td><td>${r.runs ? "" : r.targets ? esc(r.targets) : "same"}</td></tr>`;
  }).join("\n");
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>gtx makes the same bytes</title>
<style>
body { font: 14px/1.45 -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 76rem; color: #1f2328; padding: 0 1rem; }
h1 { font-size: 1.5rem; margin-bottom: .2rem; }
p.meta { color: #59636e; margin-top: 0; }
table { border-collapse: collapse; width: 100%; }
th, td { padding: .35rem .5rem; border-bottom: 1px solid #d1d9e0; text-align: left; vertical-align: top; }
th { font-weight: 600; background: #f6f8fa; position: sticky; top: 0; }
td.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
pre { margin: .2rem 0 0; font-size: 12px; color: #59636e; white-space: pre-wrap; }
code { font-size: 12px; }
tr.bad td { background: #ffebe9; }
tr.ok td:nth-last-child(-n+2) { color: #1a7f37; }
.dim { color: #8c959f; }
.verdict { font-size: 1.1rem; margin: 1rem 0; }
</style></head><body>
<h1>gtx makes the same bytes</h1>
<p class="meta">${esc(meta.gtx)} · native: ${esc(meta.native)} · ${esc(meta.wasm)} · ${esc(meta.at)}</p>
<p class="verdict"><b>${same} of ${results.length}</b> commands made the same bytes each time they ran natively, and the same again as WebAssembly.</p>
<p>Each command ran twice natively in deterministic mode, and once in the playground's WebAssembly build on the same files in memory.
Its status, standard output, standard error and every file it wrote are compared byte for byte; the hash is of what it printed and wrote.
The op log's lines are compared without <code>cwd</code>, as a run in memory has no directory to record.</p>
<table><thead><tr><th></th><th>Command</th><th>Status</th><th>Wrote</th><th>Bytes</th><th>SHA-256</th><th>Native, twice</th><th>Native and WebAssembly</th></tr></thead>
<tbody>
${rows}
</tbody></table>
</body></html>
`;
}

await main();
