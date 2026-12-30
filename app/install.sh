#!/usr/bin/env bash
# Builds GroundTruth and installs it: in /Applications, or in ~/Applications with --user, which
# needs no administrator. A copy there already is replaced; one that is open keeps running as it
# was until it is quit.
#
# Usage: app/install.sh [--user] [--no-build] [--open]
#   --user      install in ~/Applications, for this user alone
#   --no-build  bundle build/GroundTruth as it is, without building it first
#   --open      open the app when it is installed
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
dir=/Applications
bundle_args=()
open_it=0
for arg in "$@"; do
  case "$arg" in
    --user) dir="$HOME/Applications" ;;
    --no-build) bundle_args+=(--no-build) ;;
    --open) open_it=1 ;;
    *) echo "usage: app/install.sh [--user] [--no-build] [--open]" >&2; exit 2 ;;
  esac
done

if [[ "$(uname -s)" != Darwin ]]; then
  echo "error: a Mac app is installed on a Mac" >&2
  exit 1
fi

"$root/app/bundle.sh" "${bundle_args[@]+"${bundle_args[@]}"}"
mkdir -p "$dir"
if [[ ! -w $dir ]]; then
  echo "error: cannot write to $dir; install with --user, in ~/Applications, or as an administrator" >&2
  exit 1
fi
target="$dir/GroundTruth.app"
if [[ -e $target ]]; then
  rm -rf "$target"
fi
ditto "$root/build/GroundTruth.app" "$target"
echo "installed $target"

if [[ $open_it == 1 ]]; then
  open "$target"
fi
