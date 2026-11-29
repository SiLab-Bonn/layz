#!/bin/bash
# layz/plot and layz/report are copies of FRIDA's flow/plot and flow/report: its drawing code (the
# figure notation and its SVG and PDF writers, the palette, tables, layout drawings, the report
# page), which imports nothing else of FRIDA. The flow's own files there (block.py, __main__.py,
# instance.py) and the tests are not copied. layz/plot/SOURCE names the FRIDA commit copied.
#
#   install/drawing.sh <frida checkout>            copy the two folders from that checkout
#   install/drawing.sh --check <frida checkout>    say whether the copies equal that checkout's
set -euo pipefail

check=0
if [ "${1:-}" = "--check" ]; then
    check=1
    shift
fi
frida=${1:?usage: install/drawing.sh [--check] <frida checkout>}
here=$(cd "$(dirname "$0")/.." && pwd)
flows_own=(block.py __main__.py instance.py 'test_*.py' __pycache__ SOURCE)

status=0
for part in plot report; do
    if [ "$check" = 1 ]; then
        excludes=()
        for name in "${flows_own[@]}"; do excludes+=(-x "$name"); done
        diff -r "${excludes[@]}" "$frida/flow/$part" "$here/layz/$part" || status=1
    else
        excludes=()
        for name in "${flows_own[@]}"; do excludes+=(--exclude "$name"); done
        rsync -a --delete "${excludes[@]}" "$frida/flow/$part/" "$here/layz/$part/"
    fi
done
if [ "$check" = 1 ]; then
    [ "$status" = 0 ] && echo "layz/plot and layz/report equal $frida/flow/plot and flow/report"
    exit "$status"
fi
git -C "$frida" rev-parse HEAD > "$here/layz/plot/SOURCE"
echo "copied from $frida at $(cat "$here/layz/plot/SOURCE")"
