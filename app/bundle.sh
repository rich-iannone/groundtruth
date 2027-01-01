#!/usr/bin/env bash
# Builds GroundTruth as a Mac app: build/GroundTruth.app, with its icon, ready to drag to
# /Applications or to open with `open build/GroundTruth.app`.
#
# The app is the binary `blood build gtx.app.main` makes, in a bundle with assets/app's icon and
# an Info.plist. It is signed ad hoc, which is enough to run it on the Mac that built it; to give it
# to others, app/dmg.sh makes a disk image of it, signed with a Developer ID and notarized if it is
# given them. app/install.sh installs it.
#
# Files given with `open build/GroundTruth.app --args FILE...` open with it, as do those opened
# with it from the Finder or dropped on its icon. The Info.plist names the kinds of file it reads,
# for Open With, ranked Alternate so that it takes no kind from the app that opens it now.
#
# Usage: app/bundle.sh [--no-build] [--open]
#   --no-build  bundle build/GroundTruth as it is, without building it first
#   --open      open the app when it is built
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
app="$root/build/GroundTruth.app"
build=1
open_it=0
for arg in "$@"; do
  case "$arg" in
    --no-build) build=0 ;;
    --open) open_it=1 ;;
    *) echo "usage: app/bundle.sh [--no-build] [--open]" >&2; exit 2 ;;
  esac
done

if [[ "$(uname -s)" != Darwin ]]; then
  echo "error: a Mac app is built on a Mac" >&2
  exit 1
fi

cd "$root"
if [[ $build == 1 ]]; then
  blood build gtx.app.main -o build/GroundTruth
fi
if [[ ! -x build/GroundTruth ]]; then
  echo "error: build/GroundTruth is missing; build it with \`blood build gtx.app.main -o build/GroundTruth\`" >&2
  exit 1
fi

version="$(sed -n 's/^pub const VERSION: str = "\(.*\)"$/\1/p' app/main.blood)"
# The oldest macOS the binary runs on, as its linker recorded it.
minimum="$(otool -l build/GroundTruth | awk '/LC_BUILD_VERSION/ { found = 1 } found && $1 == "minos" { print $2; exit }')"

rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp build/GroundTruth "$app/Contents/MacOS/GroundTruth"
cp assets/app/GroundTruth.icns "$app/Contents/Resources/GroundTruth.icns"
# The Earth the app opens onto, kept in assets/earth (tools/earth/make_earth.py made it). Without
# it the app opens onto an empty map, as before.
if [[ -d assets/earth ]]; then
  cp -R assets/earth "$app/Contents/Resources/earth"
else
  echo "note: assets/earth is missing, so the app has no Earth; make it with \`python3 tools/earth/make_earth.py\`" >&2
fi
cat > "$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleDocumentTypes</key>
  <array>
    <dict>
      <key>CFBundleTypeName</key>
      <string>Geospatial data</string>
      <key>CFBundleTypeRole</key>
      <string>Viewer</string>
      <key>LSHandlerRank</key>
      <string>Alternate</string>
      <key>CFBundleTypeExtensions</key>
      <array>
        <string>geojson</string>
        <string>geojsonl</string>
        <string>geojsons</string>
        <string>json</string>
        <string>shp</string>
        <string>gpkg</string>
        <string>fgb</string>
        <string>parquet</string>
        <string>geoparquet</string>
        <string>arrow</string>
        <string>arrows</string>
        <string>feather</string>
        <string>csv</string>
        <string>tsv</string>
        <string>tif</string>
        <string>tiff</string>
      </array>
    </dict>
  </array>
  <key>CFBundleDisplayName</key>
  <string>GroundTruth</string>
  <key>CFBundleExecutable</key>
  <string>GroundTruth</string>
  <key>CFBundleIconFile</key>
  <string>GroundTruth</string>
  <key>CFBundleIdentifier</key>
  <string>io.github.rich-iannone.groundtruth</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>GroundTruth</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>$version</string>
  <key>CFBundleVersion</key>
  <string>$version</string>
  <key>LSApplicationCategoryType</key>
  <string>public.app-category.productivity</string>
  <key>LSMinimumSystemVersion</key>
  <string>${minimum:-15.0}</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSHumanReadableCopyright</key>
  <string>© 2026 Richard Iannone. MIT License.</string>
  <key>NSSupportsAutomaticGraphicsSwitching</key>
  <true/>
</dict>
</plist>
EOF
plutil -lint -s "$app/Contents/Info.plist"
codesign --force --sign - "$app" 2> /dev/null
# Finder caches icons by path; touching the bundle has it look again.
touch "$app"
echo "built $app (GroundTruth $version, macOS ${minimum:-15.0} or later)"

if [[ $open_it == 1 ]]; then
  open "$app"
fi
