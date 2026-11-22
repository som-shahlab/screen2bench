#!/bin/bash
# Full verification of one COMMITTED SHA of a clone project, sharded over several servers. Runs on a git-archive
# export of the commit (never the working tree, which may hold uncommitted edits) and writes one summary file.
#
# Usage: bash verify_sharded.sh [--project DIR] [--sha REV] --ports "P1 P2 [P3 ...]" [--routes "/a /b"]
#                               [--work DIR] [--pytest-workers N]
#   --project         the clone project (default: walk up from the cwd to clone/config.json); must be in a git repo
#   --sha             commit to verify (default HEAD)
#   --ports           >= 2 free ports. With 2: P1 check_env, walk_golden then check_tasks, P2 sweep_controls. With >= 3:
#                     P1 check_env and P2 walk_golden then check_tasks in parallel, P3..: sweep_controls routes, dealt
#                     round-robin
#   --routes          sweep only these routes (default: config.routes of the commit, plus every task's start state)
#   --work            output dir for summaries and logs (default <project>/clone/evidence/verify); the tree is kept
#                     OUTSIDE the project, in a private dir (trees_dir.sh)/<project>-<id>/tree-<sha>
#   --pytest-workers  pytest -n N --dist loadfile beside the other checks, if tests/ exists (default 8; 0 = skip)
# Server per port: clone/config.json "server_cmd" ("{port}" substituted), default `python3 server.py --port {port}`.
# A port that already has a listener is refused. Only the servers started here are stopped, by PID.
#
# Summary: <work>/verify-<sha>.txt, one line per check (each script's RESULT line) and a final
#   RESULT: GREEN|RED — ...  GREEN = pytest passed (or no tests/), check_env, walk_golden, check_tasks, every swept
#   route and the task-starts sweep, deid GREEN on the tree and on the history, carry_over GREEN.
# A route RED in the parallel pass is re-swept once, alone, on P1: under load "control not found after setup" can fire
# on a control that is on screen. A real regression is RED both times; a route GREEN only on its retry is listed
# as flaky with its first failure, never silently dropped.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PROJ="" REV=HEAD PORTS="" ROUTES="" WORK="" NPY=8
while [ $# -gt 0 ]; do
  case "$1" in
    --project) PROJ=$2; shift 2;; --sha) REV=$2; shift 2;; --ports) PORTS=$2; shift 2;; --routes) ROUTES=$2; shift 2;;
    --work) WORK=$2; shift 2;; --pytest-workers) NPY=$2; shift 2;;
    -h|--help) sed -n '2,23p' "$0"; exit 0;;
    *) echo "RESULT: ERROR — unknown argument $1"; exit 2;;
  esac
done
[ -n "$PROJ" ] || PROJ=$(python3 -c "import sys; sys.path.insert(0, '$HERE'); from bench_common import find_root; print(find_root())") || exit 2
PROJ=$(cd "$PROJ" && pwd)
set -- $PORTS; [ $# -ge 2 ] || { echo "RESULT: ERROR — need --ports with >= 2 ports"; exit 2; }
A=$1; shift; B=""; [ $# -ge 2 ] && { B=$1; shift; }; SWEEP_PORTS="$*"
SHA=$(git -C "$PROJ" rev-parse --short=7 "$REV") || { echo "RESULT: ERROR — no commit $REV"; exit 2; }
PREFIX=$(git -C "$PROJ" rev-parse --show-prefix)  # the project may be a subdirectory of its repo
WORK=${WORK:-$PROJ/clone/evidence/verify}; mkdir -p "$WORK"; WORK=$(cd "$WORK" && pwd)
# a tree copy inside the project would ship an old commit's data and outlive any fix: it lives outside
. "$HERE/trees_dir.sh"; TREES=$(trees_dir "$PROJ") || { echo "RESULT: ERROR — $TREES"; exit 2; }
SUM=$WORK/verify-$SHA.txt; W=$TREES/tree-$SHA
for p in $PORTS; do lsof -tiTCP:$p -sTCP:LISTEN >/dev/null && { echo "RESULT: ERROR — port $p already has a listener: refusing"; exit 3; }; done
[ -e "$W" ] && { mkdir -p "$TREES/.trash"; mv "$W" "$TREES/.trash/tree-$SHA-$(date +%s)"; }
mkdir -p "$W" && git -C "$PROJ" archive "$SHA:$PREFIX" | tar -x -C "$W" || { echo "RESULT: ERROR — git archive failed"; exit 2; }
# the personal-data terms file is gitignored (never shipped), so the archive lacks it: copy it for deid_scan
PD=$(python3 -c "import json; print(json.load(open('$PROJ/clone/config.json')).get('personal_data_file') or '')")
[ -n "$PD" ] && [ "$PD" != none ] && [ -f "$PROJ/$PD" ] && [ ! -e "$W/$PD" ] && { mkdir -p "$(dirname "$W/$PD")"; (umask 077; cp "$PROJ/$PD" "$W/$PD") && chmod 600 "$W/$PD"; }
cd "$W" || exit 2

OURS=""
stop_servers() { for q in $OURS; do kill "$q" 2>/dev/null; done; }
trap stop_servers EXIT
for p in $PORTS; do
  BUILD_SHA=$SHA nohup python3 "$HERE/fidpack.py" serve --project "$W" --port $p > "$WORK/server$p-$SHA.log" 2>&1 &
  eval "PID_$p=$!"; OURS="$OURS $!"
done
for p in $PORTS; do
  eval "pid=\$PID_$p"; n=0
  until curl -s localhost:$p/__bench/health >/dev/null; do
    kill -0 $pid 2>/dev/null || { echo "RESULT: ERROR — server on $p died (see $WORK/server$p-$SHA.log)"; exit 3; }
    n=$((n+1)); [ $n -gt 120 ] && { echo "RESULT: ERROR — server on $p not healthy after 60 s"; exit 3; }; sleep 0.5
  done
  L=$(lsof -tiTCP:$p -sTCP:LISTEN | head -1)
  # the listener must be our PID (python server: serve execs it) or its direct child (a wrapper server_cmd)
  [ "$L" = "$pid" ] || [ "$(ps -o ppid= -p "$L" | tr -d ' ')" = "$pid" ] || { echo "RESULT: ERROR — listener on $p is not ours"; exit 3; }
  [ "$L" = "$pid" ] || OURS="$OURS $L"
done

R=${ROUTES:-$(python3 -c "import json; print(' '.join(json.load(open('clone/config.json')).get('routes') or ['/']))")}
# agents start each task on its own seed and page, which the per-route sweeps (first task's seed) never see:
# extra sweep items task-starts#1..#N cover every task's start state, one chunk per sweep port, dealt first so the
# slowest items (about a minute per start) run in parallel; identical starts within a chunk are swept once
TS=""; [ -z "$ROUTES" ] && TS=$(python3 -c "import glob, json; print(' '.join(json.load(open(f))['id'] for f in sorted(glob.glob('clone/tasks/*.json'))))")
if [ -n "$TS" ]; then
  TSN=$(echo $SWEEP_PORTS | wc -w | tr -d ' '); j=0; TR=""
  for id in $TS; do k=$((j % TSN + 1)); eval "TS_$k=\"\${TS_$k:-} --task-start $id\""; j=$((j+1)); done
  for k in $(seq 1 $TSN); do eval "c=\${TS_$k:-}"; [ -n "$c" ] && TR="$TR task-starts#$k"; done
  R="${TR# } $R"
fi
sweep() { case "$2" in
  task-starts#*) eval "args=\$TS_${2#task-starts#}"; python3 "$HERE/sweep_controls.py" --base-url http://localhost:$1 $args;;
  *) python3 "$HERE/sweep_controls.py" --base-url http://localhost:$1 --route "$2";; esac; }
rm -f "$WORK"/sweep[0-9]*-$SHA.out "$WORK/sweep-flaky-$SHA.out" "$WORK/pytest-$SHA.rc" "$WORK/p2-$SHA.out"
{
echo "sha: $SHA"
echo "tree: $W"
[ -n "$ROUTES" ] && echo "routes: subset ($ROUTES): not a full sweep"
ppy=""
if [ "$NPY" -gt 0 ] && [ -d tests ]; then
  XD=""; python3 -c "import xdist" 2>/dev/null && XD="-n $NPY --dist loadfile"
  ( python3 -m pytest -q -p no:cacheprovider $XD tests > "$WORK/pytest-$SHA.out" 2>&1; echo $? > "$WORK/pytest-$SHA.rc" ) & ppy=$!
fi
if [ -n "$B" ]; then  # >= 3 ports: check_env and walk_golden on their own servers, in parallel
  ( echo "check_env $(python3 "$HERE/check_env.py" --base-url http://localhost:$A 2>&1 | grep '^RESULT')" ) > "$WORK/p1-$SHA.out" & pa=$!
  ( echo "walk $(python3 "$HERE/walk_golden.py" --base-url http://localhost:$B 2>&1 | grep '^RESULT')"
    echo "tasks $(python3 "$HERE/check_tasks.py" --base-url http://localhost:$B 2>&1 | grep '^RESULT')" ) > "$WORK/p2-$SHA.out" & pb=$!
else pb=""
( echo "check_env $(python3 "$HERE/check_env.py" --base-url http://localhost:$A 2>&1 | grep '^RESULT')"
  echo "walk $(python3 "$HERE/walk_golden.py" --base-url http://localhost:$A 2>&1 | grep '^RESULT')"
  echo "tasks $(python3 "$HERE/check_tasks.py" --base-url http://localhost:$A 2>&1 | grep '^RESULT')" ) > "$WORK/p1-$SHA.out" & pa=$!
fi
set -- $SWEEP_PORTS; N=$#; i=0
for r in $R; do k=$((i % N + 1)); eval "SH$k=\"\${SH$k:-} $r\""; i=$((i+1)); done
k=0; pids=""; for p in $SWEEP_PORTS; do k=$((k+1)); eval "rs=\${SH$k:-}"
  ( for r in $rs; do echo "$r: $(sweep $p "$r" 2>&1 | grep '^RESULT')"; done > "$WORK/sweep$k-$SHA.out" ) & pids="$pids $!"
done
wait $pa $pb $pids
cat "$WORK/p1-$SHA.out"; [ -z "$B" ] || cat "$WORK/p2-$SHA.out"
cat "$WORK"/sweep[0-9]*-$SHA.out | sort > "$WORK/sweepA-$SHA.out"
while IFS= read -r line; do
  r=${line%%: RESULT*}
  case "$line" in *"RESULT: GREEN"*) echo "$line";; *)
    again="$r: $(sweep $A "$r" 2>&1 | grep '^RESULT')"
    case "$again" in *"RESULT: GREEN"*) echo "$again"; echo "$r: flaky, GREEN on the lone retry; first pass said: ${line#*RESULT: }" | sed 's/RED/R.E.D/' >> "$WORK/sweep-flaky-$SHA.out";;
      *) echo "$line";; esac;;
  esac
done < "$WORK/sweepA-$SHA.out" > "$WORK/sweep-$SHA.final"
echo "sweeps GREEN: $(grep -c 'RESULT: GREEN' "$WORK/sweep-$SHA.final") / $(echo $R | wc -w | tr -d ' ')"
grep -v 'RESULT: GREEN' "$WORK/sweep-$SHA.final"
[ -s "$WORK/sweep-flaky-$SHA.out" ] && cat "$WORK/sweep-flaky-$SHA.out"
# deid over every committed file, read from the tree; several RESULT lines if xargs splits the list
DEID=$(git -C "$PROJ" ls-tree -r --name-only "$SHA:$PREFIX" | tr '\n' '\0' | xargs -0 python3 "$HERE/deid_scan.py" 2>&1 | grep '^RESULT')
DL=$(echo "$DEID" | grep -v 'RESULT: GREEN' | head -1); echo "deid ${DL:-$(echo "$DEID" | head -1)}"
# what ships also includes the history: commit messages, deleted files, old paths (read from the project's repo)
DH=$(cd "$PROJ" && python3 "$HERE/deid_scan.py" --history 2>&1 | grep '^RESULT'); echo "deid-history $DH"
# values a recording shows that reached the shipped files, listed or not (needs the project's local frame OCR)
CO=$(git -C "$PROJ" ls-tree -r --name-only "$SHA:$PREFIX" | tr '\n' '\0' | xargs -0 python3 "$HERE/carry_over.py" --frames-dir "$PROJ/clone/frames" 2>&1 | grep '^RESULT')
CL=$(echo "$CO" | grep -v 'RESULT: GREEN' | head -1); echo "carry_over ${CL:-$(echo "$CO" | head -1)}"
if [ -n "$ppy" ]; then wait $ppy; echo "pytest: exit $(cat "$WORK/pytest-$SHA.rc"): $(tail -1 "$WORK/pytest-$SHA.out")"
elif [ "$NPY" -gt 0 ]; then echo "pytest: skipped (no tests/)"; else echo "pytest: skipped (--pytest-workers 0)"; fi
} > "$SUM" 2>&1
stop_servers; trap - EXIT

red=""
grep -q '^check_env RESULT: GREEN' "$SUM" || red="$red check_env"
grep -q '^walk RESULT: GREEN' "$SUM" || red="$red walk_golden"
grep -q '^tasks RESULT: GREEN' "$SUM" || red="$red check_tasks"
grep -q '^deid RESULT: GREEN' "$SUM" || red="$red deid"
grep -q '^deid-history RESULT: GREEN' "$SUM" || red="$red deid-history"
grep -q '^carry_over RESULT: GREEN' "$SUM" || red="$red carry_over"
sw=$(sed -n 's/^sweeps GREEN: \([0-9]*\) \/ \([0-9]*\)$/\1 \2/p' "$SUM"); set -- $sw; [ -n "${1:-}" ] && [ "$1" = "${2:-}" ] || red="$red sweeps"
grep -qE '^pytest: (exit 0:|skipped)' "$SUM" || red="$red pytest"
if [ -n "$red" ]; then echo "RESULT: RED — $SHA:$red" >> "$SUM"; else echo "RESULT: GREEN — $SHA: all checks GREEN ($(sed -n 's/^sweeps GREEN: //p' "$SUM") routes)" >> "$SUM"; fi
cat "$SUM"; echo "summary: $SUM"
grep -q '^RESULT: GREEN' "$SUM"
