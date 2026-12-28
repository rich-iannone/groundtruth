#!/usr/bin/env bash
# Builds the playground: gtx for WebAssembly (build/gtx.wasm, copied to docs/playground/assets),
# the playground's data from the fixtures, and a standalone preview of the page in web/out.
#
# Building for WebAssembly needs a clang and a wasm-ld that target wasm32. Set BLOOD_CC and
# BLOOD_WASM_LD to them, or have a wasi-sdk in /opt/wasi-sdk or /tmp/wasi-sdk-*, or Homebrew's
# llvm and lld (`brew install llvm lld`).
#
# Usage: web/build.sh [--open]
#   --open  serve web/out at http://127.0.0.1:8417 (or $PORT) and open it in the browser; Ctrl-C
#           stops the server
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
page="$root/docs/playground"
out="$root/web/out"
port="${PORT:-8417}"

find_tool() {
  local name="$1" dir
  for dir in /opt/wasi-sdk/bin /tmp/wasi-sdk-*/bin; do
    if [[ -x "$dir/$name" ]]; then echo "$dir/$name"; return; fi
  done
  if command -v brew > /dev/null; then
    for dir in "$(brew --prefix llvm 2> /dev/null)/bin" "$(brew --prefix lld 2> /dev/null)/bin"; do
      if [[ -x "$dir/$name" ]]; then echo "$dir/$name"; return; fi
    done
  fi
}

export BLOOD_CC="${BLOOD_CC:-$(find_tool clang)}"
export BLOOD_WASM_LD="${BLOOD_WASM_LD:-$(find_tool wasm-ld)}"
if [[ -z "$BLOOD_CC" || -z "$BLOOD_WASM_LD" ]]; then
  echo "error: no clang and wasm-ld for wasm32 found; set BLOOD_CC and BLOOD_WASM_LD" >&2
  exit 1
fi

echo "building build/gtx.wasm" >&2
(cd "$root" && blood build gtx.web --emit cdylib --target wasm32-unknown-unknown -o build/gtx.wasm)
cp "$root/build/gtx.wasm" "$page/assets/gtx.wasm"

# The data the page loads. The CRS samples in data/crs are kept as they are.
mkdir -p "$page/data/crs"
cp "$root"/tests/fixtures/ne/{countries,lakes,rivers,places}.geojson "$root/tests/fixtures/ne/places.csv" \
  "$root/docs/user_guide/styles/world.json" "$page/data/"

# The standalone preview: the page's HTML, without its front matter and fence, in a plain shell.
rm -rf "$out/playground"
mkdir -p "$out/playground"
cp -R "$page/assets" "$page/data" "$out/playground/"
front() { awk '/^---$/ { n++; next } n == 1' "$page/index.html" | sed -n "s/^$1: *//p" | head -1; }
{
  cat <<EOF
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>$(front title): $(front subtitle)</title>
<style>
  body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; color: #1f2328; background: #fff; }
  main { max-width: 1100px; margin: 0 auto; padding: 2rem 1.25rem 4rem; }
  h1 { margin: 0; font-size: 2.2rem; }
  .subtitle { margin: 0.25rem 0 1.5rem; font-size: 1.2rem; color: #626b76; }
  a { color: #a93a2c; }
</style>
</head>
<body>
<main>
<h1>$(front title)</h1>
<p class="subtitle">$(front subtitle)</p>
EOF
  awk '/^---$/ && n < 2 { n++; next } n >= 2' "$page/index.html" | grep -v -e '^```{=html}$' -e '^```$'
  printf '</main>\n</body>\n</html>\n'
} > "$out/playground/index.html"
echo "wrote web/out/playground/index.html" >&2

if [[ "${1:-}" == "--open" ]]; then
  url="http://127.0.0.1:$port/playground/"
  echo "serving web/out at $url (Ctrl-C stops it)" >&2
  opener="$(command -v open || command -v xdg-open || true)"
  if [[ -n "$opener" ]]; then (sleep 1 && "$opener" "$url") & fi
  cd "$out" && exec python3 -m http.server "$port" --bind 127.0.0.1
fi
