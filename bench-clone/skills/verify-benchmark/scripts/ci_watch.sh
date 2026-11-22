#!/bin/bash
# Always-on CI for a clone project: every new HEAD of the default branch gets the full sharded verify
# (verify_sharded.sh) plus, if a baseline is given, the fidelity regression pack diffed against it.
# Docs-only commits (*.md) inherit the last result once deid_scan and carry_over pass on them. Results are cached per SHA, so a fix never re-runs a "base"
# suite: read <work>/<base-sha>.txt instead. Tests only the newest HEAD; skipped commits are covered by the next run.
# Idle until the project is ready: no full run before some clone/tasks/*.json at HEAD has both "evals" and "golden"
# (the first screens and tasks exist; earlier runs are RED by construction). Runs start at least --min-gap apart,
# and never while another watcher's run on the same --work is unfinished, so a burst of merges is tested once.
#
# Usage: nohup bash ci_watch.sh [--project DIR] [--branch B] [--work DIR] [--ports "P1 P2 ..."] [--pytest-workers N]
#          [--fp-base RUN --fp-glob G [--fp-noise RUN] [--fp-port 4950] [--fp-workers 4]]
#          [--max-mem-pct 70] [--min-cpu-idle 10] [--min-gap 600] [--interval 60] [--infra-wait 30] [--once]
#          > <work>/watch.log 2>&1 & echo $! > <work>/watch.pid
#   --branch        default: origin's HEAD branch, else main
#   --work          default <project>/clone/evidence/ci
#   --ports         verify_sharded ports (default "4951 4952 4953 4954 4955": check_env, walk_golden, then 3 sweep shards)
#   --fp-base       a `fidpack.py run` of the baseline tree; each SHA's tree is replayed and diffed against it
#   --max-mem-pct   start a run only while machine memory in use (app + wired + compressed, as Activity Monitor
#                   counts it; MemAvailable on Linux) is at or under this % of RAM
#   --min-cpu-idle  start a run only with at least this % CPU idle (a run adds about --pytest-workers cores). Idle is
#                   100 - 100 x (1-min load average / cores), read with sysctl (macOS) or /proc/loadavg: no setuid
#                   tool such as top or ps, which a sandbox-exec profile refuses ("Operation not permitted")
#   --min-gap       seconds between the starts of two full runs (default 600; 0 = none)
#   --infra-wait    seconds before retrying a verify that exited 3 (infrastructure: busy port, dead server, foreign
#                   listener); retried twice, then recorded as RESULT: ERROR, which a later pass retries (never cached RED)
#   --once          exit after one pass: a SHA has a result, or the log says why it is waiting (for testing)
# Results: <work>/<sha>.txt (RESULT line first, then the verify summary, fidpack diff, failing test ids);
#          <work>/LATEST holds the sha of the newest finished result (GREEN or RED; never ERROR). Stop it only by its PID file.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PROJ="" BRANCH="" CI="" VPORTS="4951 4952 4953 4954 4955" NPY=8 FP_BASE="" FP_GLOB="" FP_NOISE="" FP_PORT=4950 FP_WORKERS=4
MAXMEM=70 MINIDLE=10 MINGAP=600 INTERVAL=60 ONCE=0 INFRA_WAIT=30
while [ $# -gt 0 ]; do
  case "$1" in
    --project) PROJ=$2; shift 2;; --branch) BRANCH=$2; shift 2;; --work) CI=$2; shift 2;; --ports) VPORTS=$2; shift 2;;
    --pytest-workers) NPY=$2; shift 2;; --fp-base) FP_BASE=$2; shift 2;; --fp-glob) FP_GLOB=$2; shift 2;;
    --fp-noise) FP_NOISE=$2; shift 2;; --fp-port) FP_PORT=$2; shift 2;; --fp-workers) FP_WORKERS=$2; shift 2;;
    --max-mem-pct) MAXMEM=$2; shift 2;; --min-cpu-idle) MINIDLE=$2; shift 2;; --min-gap) MINGAP=$2; shift 2;; --interval) INTERVAL=$2; shift 2;;
    --once) ONCE=1; shift;;
    --infra-wait) INFRA_WAIT=$2; shift 2;;
    -h|--help) sed -n '2,28p' "$0"; exit 0;;
    *) echo "unknown argument $1"; exit 2;;
  esac
done
[ -n "$PROJ" ] || PROJ=$(python3 -c "import sys; sys.path.insert(0, '$HERE'); from bench_common import find_root; print(find_root())") || exit 2
PROJ=$(cd "$PROJ" && pwd)
[ -n "$BRANCH" ] || BRANCH=$(git -C "$PROJ" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's|^origin/||')
BRANCH=${BRANCH:-main}
[ -z "$FP_BASE" ] || [ -n "$FP_GLOB" ] || { echo "--fp-base needs --fp-glob"; exit 2; }
CI=${CI:-$PROJ/clone/evidence/ci}; mkdir -p "$CI"; CI=$(cd "$CI" && pwd)

mem_pct() {
  if command -v vm_stat >/dev/null; then
    vm_stat | awk -v T="$(sysctl -n hw.memsize)" '/page size of/ {P=$8} /Anonymous pages/ {gsub("\\.","",$3); a=$3}
      /Pages purgeable/ {gsub("\\.","",$3); p=$3} /Pages wired down/ {gsub("\\.","",$4); w=$4}
      /Pages occupied by compressor/ {gsub("\\.","",$5); c=$5} END {printf "%d\n", (a-p+w+c)*P*100/T}'
  else awk '/MemTotal/ {t=$2} /MemAvailable/ {v=$2} END {printf "%d\n", (t-v)*100/t}' /proc/meminfo; fi
}
cpu_idle() {
  local L N
  if [ "$(uname)" = Darwin ]; then L=$(sysctl -n vm.loadavg | tr -d '{}' | awk '{print $1}'); N=$(sysctl -n hw.ncpu)
  else L=$(cut -d' ' -f 1 /proc/loadavg); N=$(getconf _NPROCESSORS_ONLN); fi
  awk -v l="$L" -v n="$N" 'BEGIN {i = 100 - 100 * l / n; printf "%d\n", (i < 0 ? 0 : i)}'
}
# ready <sha>: some clone/tasks/*.json at that commit has a non-empty "evals" and "golden"
ready() {
  python3 - "$PROJ" "$1" <<'PY'
import json, subprocess, sys
proj, sha = sys.argv[1:3]
git = lambda *a: subprocess.run(["git", "-C", proj, *a], capture_output=True, text=True).stdout
for name in git("ls-tree", "--name-only", f"{sha}:clone/tasks").split():
    try:
        t = json.loads(git("show", f"{sha}:clone/tasks/{name}")) if name.endswith(".json") else None
    except ValueError:
        continue
    if isinstance(t, dict) and t.get("evals") and t.get("golden"):
        sys.exit(0)
sys.exit(1)
PY
}
# wait_pass <reason>: log why this pass starts no run, then sleep (or exit, with --once)
wait_pass() { echo "$(date +%T) $SHA waiting: $1"; [ "$ONCE" = 1 ] && exit 0; sleep "$INTERVAL"; }

echo "$(date +%T) watching $PROJ $BRANCH -> $CI"
while true; do
  SHA=$(git -C "$PROJ" rev-parse --short=7 "$BRANCH")
  LAST=$(cat "$CI/LATEST" 2>/dev/null)
  # an ERROR (infrastructure) result is not a result: move it aside so this pass retries the SHA
  if [ -e "$CI/$SHA.txt" ] && sed -n 1p "$CI/$SHA.txt" | grep -q '^RESULT: ERROR'; then
    mkdir -p "$CI/.trash"; mv "$CI/$SHA.txt" "$CI/.trash/$SHA.error-$(date +%s).txt"; echo "$(date +%T) $SHA retrying after ERROR"
  fi
  # docs-only commits inherit the last tested result instead of a full rerun, once the privacy scans (cheap, on the
  # checkout) pass: a recorded name in REPORT.md must not ride in on an inherited GREEN
  if [ ! -e "$CI/$SHA.txt" ] && [ -n "$LAST" ] && [ -e "$CI/$LAST.txt" ] && \
     [ -z "$(git -C "$PROJ" diff --name-only "$LAST" "$SHA" -- . | grep -v '\.md$')" ]; then
    DD=$(cd "$PROJ" && python3 "$HERE/deid_scan.py" 2>&1 | grep '^RESULT' | tail -1)
    DC=$(cd "$PROJ" && python3 "$HERE/carry_over.py" 2>&1 | grep '^RESULT' | tail -1)
    PRIV="deid ${DD#RESULT: }; carry_over ${DC#RESULT: }"
    if [ "$(printf '%s\n%s\n' "$DD" "$DC" | grep -c '^RESULT: GREEN')" = 2 ]; then
      { sed -n 1p "$CI/$LAST.txt" | sed "s/^RESULT: \([A-Z]*\) $LAST/RESULT: \1 $SHA (docs-only since $LAST, inherited; deid GREEN, carry_over GREEN)/"; tail -n +2 "$CI/$LAST.txt"; } > "$CI/$SHA.txt"
      echo "$SHA" > "$CI/LATEST"
    else  # not LATEST: the md commit that fixes it inherits the last verify again
      { echo "RESULT: RED $SHA (docs-only since $LAST: $PRIV)"; tail -n +2 "$CI/$LAST.txt"; } > "$CI/$SHA.txt"
    fi
    echo "$(date +%T) $SHA docs-only: $PRIV; inherited $LAST"
  fi
  if [ ! -e "$CI/$SHA.txt" ]; then
    if ! ready "$SHA"; then wait_pass "not ready: no clone/tasks/*.json with evals and a golden path yet"; continue; fi
    OTHER=$(cat "$CI/.running" 2>/dev/null)
    if [ -n "$OTHER" ] && [ "$OTHER" != $$ ] && kill -0 "$OTHER" 2>/dev/null; then
      wait_pass "watcher $OTHER has a run in progress"; continue; fi
    GAP=$(( $(date +%s) - $(cat "$CI/.last_start" 2>/dev/null || echo 0) ))
    if [ "$GAP" -lt "$MINGAP" ]; then wait_pass "previous run started ${GAP}s ago < --min-gap ${MINGAP}s"; continue; fi
    MEM=$(mem_pct)
    if [ "$MEM" -gt "$MAXMEM" ]; then wait_pass "memory ${MEM}% > ${MAXMEM}%"; continue; fi
    IDLE=$(cpu_idle)
    if [ "${IDLE:-0}" -lt "$MINIDLE" ]; then wait_pass "cpu idle ${IDLE}% < ${MINIDLE}%"; continue; fi
    echo "$(date +%T) $SHA start (memory ${MEM}%, cpu idle ${IDLE}%)"
    S0=$(date +%s); echo "$S0" > "$CI/.last_start"; echo $$ > "$CI/.running"
    V=$CI/verify/verify-$SHA.txt
    # a finished verify of this SHA (it ends with its RESULT line) is reused, not redone
    # exit 3 = infrastructure (busy port, dead server, foreign listener), not a verdict on the SHA: retried twice
    VRC=0; TRY=1
    while ! grep -q '^RESULT: ' "$V" 2>/dev/null; do
      VRC=0; bash "$HERE/verify_sharded.sh" --project "$PROJ" --sha "$SHA" --ports "$VPORTS" \
        --pytest-workers "$NPY" --work "$CI/verify" > "$CI/$SHA.verify.log" 2>&1 || VRC=$?
      [ "$VRC" = 3 ] && [ "$TRY" -lt 3 ] || break
      echo "$(date +%T) $SHA verify infrastructure error, try $TRY/3: $(grep '^RESULT' "$CI/$SHA.verify.log" | tail -1); retry in ${INFRA_WAIT}s"
      cp "$CI/$SHA.verify.log" "$CI/$SHA.verify.try$TRY.log"; TRY=$((TRY+1)); sleep "$INFRA_WAIT"
    done
    if [ "$VRC" = 3 ]; then
      { echo "RESULT: ERROR $SHA (infrastructure: $(grep '^RESULT' "$CI/$SHA.verify.log" | tail -1 | sed 's/^RESULT: ERROR — //'); $TRY tries; retried on a later pass)"
        echo "see $CI/$SHA.verify.log"; } > "$CI/$SHA.txt.tmp" && mv "$CI/$SHA.txt.tmp" "$CI/$SHA.txt"
      : > "$CI/.running"; echo "$(date +%T) $SHA done: ERROR (infrastructure, $TRY tries)"
      [ "$ONCE" = 1 ] && exit 0
      sleep "$INTERVAL"; continue
    fi
    S1=$(date +%s)
    R=RED; grep -q '^RESULT: GREEN' "$V" 2>/dev/null && R=GREEN
    FPL="fidpack: not run (no --fp-base)"; FPD=""
    T=$(sed -n 's/^tree: //p' "$V" 2>/dev/null | head -1)  # verify_sharded keeps the tree outside the project
    if [ -n "$FP_BASE" ] && [ -n "$T" ] && [ -d "$T" ]; then
      python3 "$HERE/fidpack.py" run --project "$T" --glob "$FP_GLOB" --out "$CI/fp-$SHA" \
        --workers "$FP_WORKERS" --port "$FP_PORT" > "$CI/$SHA.fidpack.log" 2>&1
      FPL="fidpack ($(( $(date +%s) - S1 )) s): $(grep '^RESULT' "$CI/$SHA.fidpack.log" | tail -1)"
      FPD=$(python3 "$HERE/fidpack.py" diff --base "$FP_BASE" --new "$CI/fp-$SHA" ${FP_NOISE:+--noise "$FP_NOISE"} 2>&1 | grep '^RESULT' | tail -1)
    fi
    {
      echo "RESULT: $R $SHA verify ($((S1-S0)) s): $(grep '^pytest: ' "$V" 2>/dev/null | head -1)"
      grep -v '^RESULT' "$V" 2>/dev/null || echo "verify did not finish: see $CI/$SHA.verify.log"
      echo "$FPL"; [ -n "$FPD" ] && echo "fidpack diff $FPD"
      grep -E "^(FAILED|ERROR) " "$CI/verify/pytest-$SHA.out" 2>/dev/null | head -50
    } > "$CI/$SHA.txt.tmp" && mv "$CI/$SHA.txt.tmp" "$CI/$SHA.txt"
    echo "$SHA" > "$CI/LATEST"
    : > "$CI/.running"; echo "$(date +%T) $SHA done: $R"
  fi
  [ "$ONCE" = 1 ] && exit 0
  sleep "$INTERVAL"
done
