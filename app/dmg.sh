#!/usr/bin/env bash
# Makes a disk image to install GroundTruth from: build/GroundTruth-VERSION.dmg, holding
# GroundTruth.app beside a link to /Applications, to drag it onto, with the app's icon as the
# volume's.
#
# The app is the one app/bundle.sh makes, signed ad hoc: enough for the Mac that built it, but a
# Mac it is downloaded to asks before opening it the first time (see the user guide's
# Installation). To sign it so that no Mac asks, give a Developer ID, and to have Apple notarize
# it, a notarytool profile:
#
#   GROUNDTRUTH_SIGN_ID="Developer ID Application: NAME (TEAM)"
#       signs the app, with the hardened runtime, and the image with this identity
#   GROUNDTRUTH_NOTARY_PROFILE=NAME
#       sends the image to be notarized with the credentials that
#       `xcrun notarytool store-credentials NAME` keeps, waits, and staples the ticket to it
#
# Usage: app/dmg.sh [--no-build] [--open]
#   --no-build  bundle build/GroundTruth as it is, without building it first
#   --open      open the image when it is made
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
bundle_args=()
open_it=0
for arg in "$@"; do
  case "$arg" in
    --no-build) bundle_args+=(--no-build) ;;
    --open) open_it=1 ;;
    *) echo "usage: app/dmg.sh [--no-build] [--open]" >&2; exit 2 ;;
  esac
done

if [[ "$(uname -s)" != Darwin ]]; then
  echo "error: a Mac disk image is made on a Mac" >&2
  exit 1
fi
sign_id="${GROUNDTRUTH_SIGN_ID:-}"
notary="${GROUNDTRUTH_NOTARY_PROFILE:-}"
if [[ -n $notary && -z $sign_id ]]; then
  echo "error: notarizing needs a Developer ID: set GROUNDTRUTH_SIGN_ID too" >&2
  exit 2
fi

cd "$root"
app/bundle.sh "${bundle_args[@]+"${bundle_args[@]}"}"
app="$root/build/GroundTruth.app"
version="$(sed -n 's/^pub const VERSION: str = "\(.*\)"$/\1/p' app/main.blood)"
volume="GroundTruth $version"
dmg="$root/build/GroundTruth-$version.dmg"
stage="$root/build/dmg"
draft="$root/build/dmg-draft.dmg"
mount="$(mktemp -d /tmp/groundtruth-dmg.XXXXXX)"

if [[ -n $sign_id ]]; then
  codesign --force --options runtime --timestamp --sign "$sign_id" "$app"
  codesign --verify --strict "$app"
fi

rm -rf "$stage" "$draft" "$dmg"
mkdir -p "$stage"
ditto "$app" "$stage/GroundTruth.app"
ln -s /Applications "$stage/Applications"

# Made writable first, to give the volume its icon, then compressed.
hdiutil create -quiet -volname "$volume" -srcfolder "$stage" -fs HFS+ -format UDRW -ov "$draft"
hdiutil attach -quiet -nobrowse -noautoopen -mountpoint "$mount" "$draft"
cp assets/app/GroundTruth.icns "$mount/.VolumeIcon.icns"
if command -v SetFile > /dev/null; then
  SetFile -a C "$mount"
fi
hdiutil detach -quiet "$mount"
hdiutil convert -quiet "$draft" -format UDZO -imagekey zlib-level=9 -o "$dmg"
rm -rf "$stage" "$draft"
rmdir "$mount" 2> /dev/null || true

if [[ -n $sign_id ]]; then
  codesign --force --timestamp --sign "$sign_id" "$dmg"
fi
if [[ -n $notary ]]; then
  xcrun notarytool submit "$dmg" --keychain-profile "$notary" --wait
  xcrun stapler staple "$dmg"
fi
hdiutil verify -quiet "$dmg"

size="$(du -h "$dmg" | cut -f1 | tr -d ' ')"
sum="$(shasum -a 256 "$dmg" | cut -d ' ' -f1)"
how="signed ad hoc"
if [[ -n $notary ]]; then how="signed and notarized"; elif [[ -n $sign_id ]]; then how="signed, not notarized"; fi
echo "made ${dmg#"$root/"} ($size, $how)"
echo "sha256 $sum"

if [[ $open_it == 1 ]]; then
  open "$dmg"
fi
