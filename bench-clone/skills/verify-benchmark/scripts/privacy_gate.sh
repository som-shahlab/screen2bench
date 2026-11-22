#!/bin/bash
# privacy_gate.sh PROJECT [--fast]: the one personal-data gate to run before a push, a deploy or a release.
# Runs, in order: deid_scan (full tree + git history), carry_over, brand_scan (real company/product names), the
# surrogate-origin check, a secrets scan
# (API keys in the tree and the history), and rendered_text (served_scan.py: the text each served page of the clone
# shows after a seeded reset, its links followed, and its /__bench/state, on a server of its own it starts and stops,
# matched against the personal-data terms, every identifier the recording frames show and the brand names; a page it
# could not read is RED, so the gate is never GREEN on unread pages). Prints one line per check, `gate: GREEN|RED`, then `RESULT: GREEN|RED log <path>`; exit 0 only
# on GREEN. It never prints a matched value: only the check's verdict, then file:line and class for each problem.
# --fast: the files and history checks only (no server, no browser), printed and never logged: the check to run early
# in a build; the served-page scan runs in the full gate (gates.py), and only a full gate's log counts for DONE.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
if [ $# -eq 2 ] && [ "$2" = "--fast" ]; then BENCH_PRIVACY_GATE_FAST=1; export BENCH_PRIVACY_GATE_FAST; set -- "$1"; fi
[ $# -eq 1 ] && [ -f "$1/clone/config.json" ] || { echo "usage: privacy_gate.sh PROJECT [--fast] (a folder with clone/config.json)" >&2; exit 2; }
cd "$1" || exit 2
# The outer call runs the checks into clone/evidence/privacy-<HEAD>.log (never shipped; it holds verdicts, places and
# classes, never values), appends `RESULT: GREEN|RED log <path>` (the line next.py and the check workflow read), and
# prints the log. Each run writes a temp file of its own and renames it onto the log when it finishes, so two runs at
# once never mix their lines, and a run cut off before its RESULT line leaves the last finished log in place.
if [ -z "${BENCH_PRIVACY_GATE_INNER:-}" ]; then
  if [ -n "${BENCH_PRIVACY_GATE_FAST:-}" ]; then
    BENCH_PRIVACY_GATE_INNER=1 bash "$0" "$PWD" 2>&1; rc=$?
    if [ $rc -eq 0 ]; then r=GREEN; else r=RED; fi
    echo "RESULT: $r (--fast: files and history only, not logged; the full gate, which gates.py runs, also scans the served pages)"
    exit $rc
  fi
  mkdir -p clone/evidence || exit 2
  LOG="$PWD/clone/evidence/privacy-$(git rev-parse --short HEAD 2>/dev/null || echo nohead).log"
  PART=$(mktemp "$LOG.part.XXXXXX") || exit 2
  BENCH_PRIVACY_GATE_INNER=1 bash "$0" "$PWD" > "$PART" 2>&1; rc=$?
  if [ $rc -eq 0 ]; then r=GREEN; else r=RED; fi
  echo "RESULT: $r log $LOG" >> "$PART"
  cat "$PART"
  mv -f "$PART" "$LOG" || exit 2
  exit $rc
fi
SG="$HERE/../../build-environment/scripts/surrogates.py"
bad=0

# a check's RED lines name a place and a class; each is cut to 160 characters
show() { grep -E '^(RED|fix:)' | cut -c1-160 | head -8 | sed 's/^/    /'; }  # a fix: line says what to do
run() {  # name, command...
  local name=$1; shift
  local out; out=$("$@" 2>&1); local rc=$?
  if [ $rc -eq 0 ] && printf '%s\n' "$out" | grep -q '^RESULT: GREEN'; then
    echo "$name: GREEN"
    printf '%s\n' "$out" | grep -E '^WARN rendered:' | cut -c1-200 | head -4 | sed 's/^/    /'  # what was left unread
    printf '%s\n' "$out" | grep -E '^WARN brand drop honoured:' | cut -c1-200 | head -8 | sed 's/^/    /'  # for the phi-reviewer
  else
    echo "$name: RED"; bad=1
    printf '%s\n' "$out" | show
    printf '%s\n' "$out" | grep -q '^RED' || printf '%s\n' "$out" | grep '^RESULT' | cut -c1-120 | sed 's/^/    /'
  fi
}

run deid_scan python3 "$HERE/deid_scan.py"
run carry_over python3 "$HERE/carry_over.py"
run brand_scan python3 "$HERE/brand_scan.py"
run surrogate_origin python3 "$SG" check-origin "$PWD"

# secrets: file:line and key class only
sec=$(python3 - <<'PY'
import subprocess
PAT = {"anthropic-key": r"sk-ant-[A-Za-z0-9_-]{8,}", "openrouter-key": r"sk-or-[A-Za-z0-9_-]{8,}",
       "api-key": r"\bsk-[A-Za-z0-9]{24,}", "github-token": r"\bgh[pousr]_[A-Za-z0-9]{20,}",
       "aws-key": r"\bAKIA[0-9A-Z]{16}\b", "slack-token": r"\bxox[abp]-[A-Za-z0-9-]{10,}",
       "private-key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----"}
def git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True, errors="replace").stdout
hits = []
for cls, rx in PAT.items():
    for ln in git("grep", "-nIE", rx, "HEAD", "--").splitlines():
        p = ln.split(":", 3)           # HEAD:path:line:text
        if len(p) >= 3:
            hits.append(f"RED {p[1]}:{p[2]}, {cls}")
    for c in git("log", "--all", "--format=%h", "-G" + rx).split():
        for ln in git("grep", "-nIE", rx, c, "--").splitlines():
            p = ln.split(":", 3)
            if len(p) >= 3:
                hits.append(f"RED {p[1]}, {cls} (git history, commit {c})")
seen, out = set(), []
for h in hits:
    k = h.split(",")[0].split(":")[0] + h.split(", ")[1].split(" ")[0]
    if k not in seen:
        seen.add(k); out.append(h)
print("\n".join(out))
PY
)
if [ -z "$sec" ]; then echo "secrets: GREEN"; else echo "secrets: RED"; bad=1; printf '%s\n' "$sec" | head -8 | sed 's/^/    /'; fi

# a screen can show a value no file holds whole (built by JS from parts, rendered from a seed, fetched from an API)
if [ -n "${BENCH_PRIVACY_GATE_FAST:-}" ]; then
  echo "rendered_text: SKIPPED (--fast)"
else
  run rendered_text python3 "$HERE/served_scan.py"
fi

if [ $bad -eq 0 ]; then echo "gate: GREEN"; exit 0; fi
echo "gate: RED"; exit 1
