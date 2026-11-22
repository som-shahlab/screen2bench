#!/bin/bash
# Release the newest checked commit and prove every step from its result (never from a command's exit code alone).
#
# Usage: bash release_chain.sh [--project DIR] [--rev REV] [--max-walk 200] [--ready-timeout S]
#   --project        the clone project (default: walk up from the cwd to clone/config.json)
#   --rev            walk first-parent history from here (default HEAD) for the newest commit whose
#                    clone/evidence/ci/<sha>.txt (ci_watch.sh) starts with "RESULT: GREEN" and has no failing fidpack
#                    line; refuses (RED) if none of the last --max-walk commits qualifies
#   --ready-timeout  seconds to wait for the deployment's health to report the commit (default release.ready_timeout_s
#                    or 300)
# Config, clone/config.json "release":
#   sync_cmd       optional shell command (e.g. copy the tree to the demo repo and push)
#   deploy_cmd     required shell command that deploys
#   public_url     required; the URL users open
#   health_path    default /__bench/health; GET public_url+health_path must report the commit's sha
#   login_markers  optional extra strings that mark a login wall (see done_check.py)
#   Both commands run with bash in the project dir. "{sha}", "{full_sha}" and "{tree}" are substituted, and
#   RELEASE_SHA, RELEASE_FULL_SHA, RELEASE_TREE are exported; {tree} is a fresh `git archive` of the commit (ship
#   that, never the working tree).
# Steps, each verified: resolve GREEN commit -> export tree -> deid_scan.py --export of that tree (before
#   anything leaves the machine) -> sync -> deploy -> health reports the commit -> no-login
#   GET of public_url is 200 (not a 401, not an SSO/login wall) -> deid_scan.py --url public_url is GREEN.
# Output: one line per step, then RESULT: GREEN|RED — ... and log: <project>/clone/evidence/release/release-<sha>-<utc>.log
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
PROJ="" REV=HEAD MAXWALK=200 READY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --project) PROJ=$2; shift 2;;
    --rev) REV=$2; shift 2;;
    --max-walk) MAXWALK=$2; shift 2;;
    --ready-timeout) READY=$2; shift 2;;
    -h|--help) sed -n '2,22p' "$0"; exit 0;;
    *) echo "RESULT: ERROR — unknown argument $1"; exit 2;;
  esac
done
if [ -z "$PROJ" ]; then
  PROJ=$(python3 -c "import sys; sys.path.insert(0, sys.argv[1]); from bench_common import find_root; print(find_root())" "$HERE") \
    || { echo "RESULT: ERROR — no clone/config.json here or above; pass --project"; exit 2; }
fi
PROJ=$(cd "$PROJ" && pwd)
cd "$PROJ"
cfg() {  # cfg KEY DEFAULT: clone/config.json release.KEY as a string
  python3 -c 'import json, sys; r = json.load(open("clone/config.json")).get("release") or {}; v = r.get(sys.argv[1]); print(sys.argv[2] if v in (None, "") else v)' "$1" "$2"
}
SYNC=$(cfg sync_cmd "") DEPLOY=$(cfg deploy_cmd "") PUBLIC=$(cfg public_url "") HPATH=$(cfg health_path /__bench/health)
READY=${READY:-$(cfg ready_timeout_s 300)}
[ -n "$DEPLOY" ] || { echo "RESULT: ERROR — clone/config.json release.deploy_cmd is unset"; exit 2; }
[ -n "$PUBLIC" ] || { echo "RESULT: ERROR — clone/config.json release.public_url is unset"; exit 2; }
git -C "$PROJ" rev-parse -q --verify "$REV^{commit}" >/dev/null || { echo "RESULT: ERROR — no commit $REV"; exit 2; }
CI=$PROJ/clone/evidence/ci OUT=$PROJ/clone/evidence/release
mkdir -p "$OUT"
LOG=$OUT/release-pending-$(date -u +%Y%m%dT%H%M%SZ)-$$.log
: > "$LOG"
say() { printf '%s\n' "$*" | tee -a "$LOG"; }
fail() { say "RESULT: RED — $*"; echo "log: $LOG"; exit 1; }

# 1. newest GREEN commit on the first-parent line
SHA="" FULL="" n=0
while IFS= read -r c; do
  s=$(git -C "$PROJ" rev-parse --short=7 "$c"); f=$CI/$s.txt
  first=$( [ -f "$f" ] && sed -n 1p "$f" || true )
  if [[ "$first" == "RESULT: GREEN"* ]] && ! grep -qE '^fidpack.*RESULT: RED' "$f"; then SHA=$s FULL=$c; break; fi
  n=$((n+1)); [ "$n" -gt 5 ] || say "skip $s: ${first:-no check result}"
done < <(git -C "$PROJ" rev-list --first-parent --max-count="$MAXWALK" "$REV")
[ -n "$SHA" ] || fail "no GREEN commit in the last $MAXWALK first-parent commits of $REV (see $CI); nothing released"
NEWLOG=$OUT/release-$SHA-${LOG##*/release-pending-}; mv "$LOG" "$NEWLOG"; LOG=$NEWLOG
HEADS=$(git -C "$PROJ" rev-parse --short=7 "$REV")
say "1 commit: $SHA $(sed -n 1p "$CI/$SHA.txt" | cut -c1-120)"
[ "$SHA" = "$HEADS" ] || say "  note: $REV is $HEADS ($n newer commit(s) without a GREEN check); releasing $SHA"

# 2. the tree of exactly that commit
# outside the project, as verify_sharded.sh keeps its trees: a tree copy inside it would ship an old commit's data
. "$HERE/trees_dir.sh"; TREES=$(trees_dir "$PROJ") || fail "$TREES"
TREE=$TREES/release-$SHA
PREFIX=$(git -C "$PROJ" rev-parse --show-prefix)
if [ -e "$TREE" ]; then mkdir -p "$TREES/.trash"; mv "$TREE" "$TREES/.trash/release-$SHA-$(date +%s)"; fi
mkdir -p "$TREE"
git -C "$PROJ" archive "$FULL:$PREFIX" | tar -x -C "$TREE" || fail "git archive of $SHA failed"
say "2 tree: $TREE"
export RELEASE_SHA=$SHA RELEASE_FULL_SHA=$FULL RELEASE_TREE=$TREE

# 2b. nothing ships before the exported tree (text, file names, image text) and the history it carries are scanned
D0=$(python3 "$HERE/deid_scan.py" --export "$TREE" 2>&1 | tee -a "$LOG" | grep '^RESULT' || true)
say "2b deid-export: ${D0:-no RESULT line}"
[[ "$D0" == "RESULT: GREEN"* ]] || fail "personal-data scan of the export (before deploy): ${D0#RESULT: RED — }"

run_cmd() {  # run_cmd STEP NAME CMD
  local c
  c=$(python3 -c 'import sys; print(sys.argv[1].replace("{full_sha}", sys.argv[2]).replace("{sha}", sys.argv[3]).replace("{tree}", sys.argv[4]))' "$3" "$FULL" "$SHA" "$TREE")
  printf '%s\n' "--- $2: $c" >> "$LOG"
  if bash -c "$c" >> "$LOG" 2>&1; then say "$1 $2: exit 0"; else
    local rc=$?; tail -5 "$LOG"; fail "$2 command exited $rc: $c"; fi
}
# 3-4. sync and deploy
if [ -n "$SYNC" ]; then run_cmd 3 sync "$SYNC"; else say "3 sync: release.sync_cmd unset, skipped"; fi
run_cmd 4 deploy "$DEPLOY"

# 5. the deployment reports the commit (a no-op deploy leaves the old sha here)
H=$(python3 "$HERE/done_check.py" --probe-health "${PUBLIC%/}$HPATH" "$SHA" --wait "$READY" 2>&1 | grep '^RESULT' || true)
say "5 health: ${H:-no RESULT line}"
[[ "$H" == "RESULT: GREEN"* ]] || fail "health: ${H#RESULT: RED — }"

# 6. no-login 200
P=$(python3 "$HERE/done_check.py" --probe-public "$PUBLIC" 2>&1 | grep '^RESULT' || true)
say "6 public: ${P:-no RESULT line}"
[[ "$P" == "RESULT: GREEN"* ]] || fail "public: ${P#RESULT: RED — }"

# 7. live personal-data scan
D=$(python3 "$HERE/deid_scan.py" --url "$PUBLIC" 2>&1 | tee -a "$LOG" | grep '^RESULT' || true)
say "7 deid-live: ${D:-no RESULT line}"
[[ "$D" == "RESULT: GREEN"* ]] || fail "live personal-data scan: ${D#RESULT: RED — }"

say "RESULT: GREEN — released $SHA to $PUBLIC: health reports it, no-login 200, live scan clean"
echo "log: $LOG"
