#!/bin/bash
# layz/visual is a copy of FRIDA's flow/visual: its drawing code (the figure notation and its SVG and
# PDF writers, the palette, tables, layout drawings, the report page, schematics, KLayout layer
# files), which imports nothing else of FRIDA. Its tests are not copied. layz/visual/SOURCE names
# the FRIDA commit copied.
#
#   install/drawing.sh <frida checkout>            copy the folder from that checkout
#   install/drawing.sh --check <frida checkout>    say whether the copy equals that checkout's
set -euo pipefail

check=0
if [ "${1:-}" = "--check" ]; then
    check=1
    shift
fi
frida=${1:?usage: install/drawing.sh [--check] <frida checkout>}
here=$(cd "$(dirname "$0")/.." && pwd)
skipped=('test_*.py' __pycache__ SOURCE)

if [ "$check" = 1 ]; then
    excludes=()
    for name in "${skipped[@]}"; do excludes+=(-x "$name"); done
    diff -r "${excludes[@]}" "$frida/flow/visual" "$here/layz/visual"
    echo "layz/visual equals $frida/flow/visual"
    exit 0
fi
excludes=()
for name in "${skipped[@]}"; do excludes+=(--exclude "$name"); done
rsync -a --delete "${excludes[@]}" "$frida/flow/visual/" "$here/layz/visual/"
git -C "$frida" rev-parse HEAD > "$here/layz/visual/SOURCE"
echo "copied from $frida at $(cat "$here/layz/visual/SOURCE")"
