// The GroundTruth command line, `gtx`, built for WebAssembly and run on files held in memory.
//
// Nothing leaves the page: the files a command can see are in a workspace's `files`, and the
// files a command writes come back into it. `web/web.blood` describes the request and response
// that pass between this file and `gtx.wasm`.

const enc = new TextEncoder();
const dec = new TextDecoder();

/** One command that ran: its exit status, what it printed, and the files it wrote or removed. */
export class Run {
  constructor(args, status, stdout, stderr, written = [], removed = [], ms = 0) {
    this.args = args;
    this.status = status;
    this.stdout = stdout;
    this.stderr = stderr;
    this.written = written;
    this.removed = removed;
    this.ms = ms;
  }
  get ok() { return this.status === 0; }
  get text() { return dec.decode(this.stdout); }
  json() { return JSON.parse(this.text); }
}

/** The compiled module, and the instance commands run in. */
class Engine {
  constructor(module) {
    this.module = module;
    this.start();
  }

  start() {
    this.exports = new WebAssembly.Instance(this.module, {}).exports;
    if (this.exports.__wasm_call_ctors) this.exports.__wasm_call_ctors();
  }

  /** Runs one request and gives the response's bytes; a trap restarts the instance and throws. */
  exec(request) {
    const e = this.exports;
    try {
      const p = e.blood_alloc(Math.max(request.length, 1), 16) >>> 0;
      new Uint8Array(e.memory.buffer, p, request.length).set(request);
      const handle = e.gtx_run(p, request.length);
      e.blood_free(p, Math.max(request.length, 1));
      if (handle === 0n) throw new Error("gtx could not read the request");
      const n = e.gtx_response_len(handle) >>> 0;
      const q = e.blood_alloc(Math.max(n, 1), 16) >>> 0;
      e.gtx_response_take(handle, q, n);
      const response = new Uint8Array(e.memory.buffer, q, n).slice();
      e.blood_free(q, Math.max(n, 1));
      return response;
    } catch (err) {
      // A trap leaves the instance in an unknown state, so the next command gets a fresh one.
      this.start();
      throw err;
    }
  }
}

export class Gtx {
  /** Fetches and compiles `gtx.wasm` from a URL, or compiles it from its bytes. */
  static async load(source) {
    let bytes = source;
    if (!(source instanceof Uint8Array || source instanceof ArrayBuffer)) {
      const res = await fetch(source);
      if (!res.ok) throw new Error(`${res.status} ${res.statusText} for ${res.url}`);
      bytes = await res.arrayBuffer();
    }
    return new Gtx(new Engine(await WebAssembly.compile(bytes)));
  }

  constructor(engine) {
    this.engine = engine;
    /** @type {Map<string, Uint8Array>} the files commands see, by path */
    this.files = new Map();
  }

  /** A new workspace with no files, which runs commands in the same instance. */
  workspace() { return new Gtx(this.engine); }

  /** Adds or replaces a file; `data` is bytes or text. */
  put(path, data) { this.files.set(path, typeof data === "string" ? enc.encode(data) : data); }
  get(path) { return this.files.get(path); }
  text(path) { const b = this.files.get(path); return b === undefined ? undefined : dec.decode(b); }
  remove(path) { this.files.delete(path); }

  /**
   * Runs `gtx` with the arguments `args` (without `gtx` itself) and `stdin` as its standard
   * input, and keeps the files it writes.
   */
  run(args, stdin = new Uint8Array()) {
    if (typeof stdin === "string") stdin = enc.encode(stdin);
    const t0 = performance.now();
    let response;
    try {
      response = this.engine.exec(pack(args, stdin, this.files));
    } catch (err) {
      const message = `error: gtx stopped unexpectedly (${err.message})\n`;
      return new Run(args, 101, new Uint8Array(), message, [], [], performance.now() - t0);
    }
    const ms = performance.now() - t0;
    const { status, stdout, stderr, files } = unpack(response);
    const written = [];
    const seen = new Set();
    for (const [path, bytes] of files) {
      seen.add(path);
      if (bytes !== null) {
        this.files.set(path, bytes);
        written.push(path);
      }
    }
    const removed = [...this.files.keys()].filter(path => !seen.has(path));
    for (const path of removed) this.files.delete(path);
    return new Run(args, status, stdout, dec.decode(stderr), written, removed, ms);
  }

  /**
   * Runs a command line such as `gtx filter a.geojson --where "x > 1" | gtx render - -o map.svg`.
   * Each command of a pipe reads what the one before it printed, and the pipe stops at a command
   * that fails. `builtins` maps other command names to functions `(args, stdin) => Run`.
   */
  sh(line, builtins = {}) {
    const runs = [];
    let stdin = new Uint8Array();
    for (const words of Gtx.words(line)) {
      const [name, ...args] = words;
      let run;
      if (name === "gtx") {
        run = this.run(args, stdin);
      } else if (Object.hasOwn(builtins, name)) {
        run = builtins[name](args, stdin);
      } else {
        const message = `${name}: not a command here; commands start with \`gtx\` (try \`help\`)\n`;
        run = new Run(words, 127, new Uint8Array(), message);
      }
      runs.push(run);
      if (!run.ok) break;
      stdin = run.stdout;
    }
    return runs;
  }

  /**
   * Splits a command line into the commands of its pipe, and each command into words, the way a
   * shell does with quotes ('…' as it is, "…" with \" and \\) and a backslash outside them.
   */
  static words(line) {
    const pipeline = [];
    let words = [];
    let word = null;
    const end = () => { if (word !== null) { words.push(word); word = null; } };
    const pipe = () => {
      end();
      if (words.length === 0) throw new SyntaxError("a pipe needs a command on each side of `|`");
      pipeline.push(words);
      words = [];
    };
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (c === "'") {
        const close = line.indexOf("'", i + 1);
        if (close < 0) throw new SyntaxError("a ' quote is not closed");
        word = (word ?? "") + line.slice(i + 1, close);
        i = close;
      } else if (c === '"') {
        let s = "";
        for (i++; i < line.length && line[i] !== '"'; i++) {
          if (line[i] === "\\" && i + 1 < line.length && '"\\$`'.includes(line[i + 1])) i++;
          s += line[i];
        }
        if (i >= line.length) throw new SyntaxError('a " quote is not closed');
        word = (word ?? "") + s;
      } else if (c === "\\" && i + 1 < line.length) {
        word = (word ?? "") + line[++i];
      } else if (c === "|") {
        pipe();
      } else if (/\s/.test(c)) {
        end();
      } else {
        word = (word ?? "") + c;
      }
    }
    end();
    if (words.length > 0) pipeline.push(words);
    else if (pipeline.length > 0) throw new SyntaxError("a pipe needs a command on each side of `|`");
    return pipeline;
  }
}

/** `word` as a shell would need it written: as it is, or in single quotes. */
export function quote(word) {
  return /^[\w@%+=:,./-]+$/.test(word) ? word : `'${word.replaceAll("'", `'\\''`)}'`;
}

/** A command line for the arguments `args`. */
export function command(args) {
  return ["gtx", ...args].map(quote).join(" ");
}

function pack(args, stdin, files) {
  const parts = [];
  let len = 0;
  const u32 = n => {
    const b = new Uint8Array(4);
    new DataView(b.buffer).setUint32(0, n, true);
    parts.push(b);
    len += 4;
  };
  const chunk = b => { u32(b.length); parts.push(b); len += b.length; };
  u32(args.length);
  for (const a of args) chunk(enc.encode(a));
  chunk(stdin);
  u32(files.size);
  for (const [path, bytes] of files) { chunk(enc.encode(path)); chunk(bytes); }
  const out = new Uint8Array(len);
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

function unpack(res) {
  const dv = new DataView(res.buffer, res.byteOffset, res.byteLength);
  let at = 0;
  const u32 = () => { const v = dv.getUint32(at, true); at += 4; return v; };
  const chunk = () => { const n = u32(); const b = res.slice(at, at + n); at += n; return b; };
  const status = u32();
  const stdout = chunk();
  const stderr = chunk();
  const files = [];
  for (let i = u32(); i > 0; i--) {
    const path = dec.decode(chunk());
    const written = res[at++] === 1;
    files.push([path, written ? chunk() : null]);
  }
  return { status, stdout, stderr, files };
}
