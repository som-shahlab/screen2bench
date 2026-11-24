#!/bin/bash
# ship_check.sh PROJECT [--fast]: the ship step, the check to run before a push, a deploy, a release or DONE.
# Runs, in order: never_ship (a recordings, frames, raw OCR, private or evidence path tracked, in history or not
# git-ignored), frame_copy (a shipped image with the same bytes as a recording frame) and secrets (API keys and private
# keys in the tree and the git history); each is ship_check.py <check>. Prints one line per check, `gate: GREEN|RED`,
# then `RESULT: GREEN|RED log <path>`; exit 0 only on GREEN. It never prints a matched value: only the check's verdict,
# then the place and class for each problem.
# --fast: the same checks, printed and never logged; only a full run's log counts for DONE.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
if [ $# -eq 2 ] && [ "$2" = "--fast" ]; then BENCH_SHIP_CHECK_FAST=1; export BENCH_SHIP_CHECK_FAST; set -- "$1"; fi
[ $# -eq 1 ] && [ -f "$1/clone/config.json" ] || { echo "usage: ship_check.sh PROJECT [--fast] (a folder with clone/config.json)" >&2; exit 2; }
cd "$1" || exit 2
# The outer call runs the checks into clone/evidence/ship-<HEAD>.log (never shipped; it holds verdicts, places and
# classes, never values), appends `RESULT: GREEN|RED log <path>` (the line next.py and the check workflow read), and
# prints the log. Each run writes a temp file of its own and renames it onto the log when it finishes, so two runs at
# once never mix their lines, and a run cut off before its RESULT line leaves the last finished log in place.
if [ -z "${BENCH_SHIP_CHECK_INNER:-}" ]; then
  if [ -n "${BENCH_SHIP_CHECK_FAST:-}" ]; then
    BENCH_SHIP_CHECK_INNER=1 bash "$0" "$PWD" 2>&1; rc=$?
    if [ $rc -eq 0 ]; then r=GREEN; else r=RED; fi
    echo "RESULT: $r (--fast: not logged; the full run, which gates.py runs, is the one DONE reads)"
    exit $rc
  fi
  mkdir -p clone/evidence || exit 2
  LOG="$PWD/clone/evidence/ship-$(git rev-parse --short HEAD 2>/dev/null || echo nohead).log"
  PART=$(mktemp "$LOG.part.XXXXXX") || exit 2
  BENCH_SHIP_CHECK_INNER=1 bash "$0" "$PWD" > "$PART" 2>&1; rc=$?
  if [ $rc -eq 0 ]; then r=GREEN; else r=RED; fi
  echo "RESULT: $r log $LOG" >> "$PART"
  cat "$PART"
  mv -f "$PART" "$LOG" || exit 2
  exit $rc
fi
bad=0

# a check's RED lines name a place and a class; each is cut to 160 characters
show() { grep -E '^(RED|fix:)' | cut -c1-160 | head -8 | sed 's/^/    /'; }  # a fix: line says what to do
run() {  # name, command...
  local name=$1; shift
  local out; out=$("$@" 2>&1); local rc=$?
  if [ $rc -eq 0 ] && printf '%s\n' "$out" | grep -q '^RESULT: GREEN'; then
    echo "$name: GREEN"
  else
    echo "$name: RED"; bad=1
    printf '%s\n' "$out" | show
    printf '%s\n' "$out" | grep -q '^RED' || printf '%s\n' "$out" | grep '^RESULT' | cut -c1-120 | sed 's/^/    /'
  fi
}

run never_ship python3 "$HERE/ship_check.py" never_ship
run frame_copy python3 "$HERE/ship_check.py" frame_copy
run secrets python3 "$HERE/ship_check.py" secrets

if [ $bad -eq 0 ]; then echo "gate: GREEN"; exit 0; fi
echo "gate: RED"; exit 1
