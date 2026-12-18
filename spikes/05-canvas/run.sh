#!/bin/sh
# Run one spike configuration in a native window, screenshot it, print the results.
# Usage: ./run.sh konva|fabric label|sheet OUTDIR
cd "$(dirname "$0")"
log="$3/$1_$2.log"
timeout 90 ../../.venv/bin/python app.py "$1" "$2" $4 > "$log" 2>&1 &
for i in $(seq 1 60); do grep -q '^RESULTS' "$log" && break; sleep 1; done
wid=$(xwininfo -root -tree | grep "\"spike5 $1\"" | head -1 | awk '{print $1}')
[ -n "$wid" ] && import -window "$wid" "$3/$1_$2.png"
wait
grep '^RESULTS' "$log" | cut -c9-
