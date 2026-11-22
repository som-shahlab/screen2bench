#!/usr/bin/env bash
# Commit one finished unit's own files, and nothing else, in the shared checkout (no worktrees, no branches).
#
# Usage: bash commit_units.sh <unit-id> <owned-path>...     (from anywhere inside the clone's repo)
#        bash commit_units.sh --claim <unit-id> <owned-path>...  (before a builder starts: its files are its own)
#        bash commit_units.sh --final <unit-id> <owned-path>...  (a builder's last commit: ends its claim)
#
# Claims: a claim (<git dir>/bench-units/claims/<id>) marks paths a running builder owns. Another unit's commit
# leaves claimed files out (named on a `bench-clone: left out` line), so a broad `commit_units.sh review app` never
# sweeps in a builder's half-written screen. Each commit of the claiming unit renews the claim; it ends at that unit's
# `--final` commit (COMMITTED or NOTHING), CLAIM_TTL seconds after its last renewal (a builder that died never holds
# files for long), or once the build's finish clock has started (clone/.hooks/holds.json finish_at: the close-out
# commits everything).
#
# Holds an exclusive lock on <git dir>/bench-units.lock for the whole call, so parallel units commit one at a time.
# Stages only the changed files under the owned paths (new, modified, deleted; git-ignored files never) and commits
# them as `unit:<id>` with `git commit --only`, so a file anyone else staged stays staged and out of the commit
# (logged). The personal-data pre-commit and commit-msg hooks run as on any commit (never --no-verify).
# Refuses, with nothing committed and the index left as it was found:
#   - an owned path outside the repo, or the repo root itself (name the unit's own files or folders);
#   - core.hooksPath outside the repo's git dir, or hooks that differ from what `git_hooks.py install` writes;
#   - a conflict marker in a line being committed;
#   - a commit the hooks block: personal data or an Anthropic API key (sk-ant-...); the RED line names the file and
#     line, never the value.
# Runs git with GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE and every GIT_CONFIG* variable unset. The lock is checked on
# the lock file itself (an inherited BENCH_UNITS_LOCKED is not trusted).
# Prints ONE verdict line, last, and exits: `COMMITTED <sha> <n> files` 0 · `NOTHING <id>` 0 (no change under the owned
# paths) · `REFUSED <reason>` 1 (2 for bad usage). Before COMMITTED, when the pre-commit scrub replaced a recorded value,
# its lines (`bench-clone: scrub: <file>:<line>: recorded <class> replaced`, never the value; the file on disk holds
# the committed text). Git's own output goes to <git dir>/bench-units/<id>.log, never shipped.
set -uo pipefail

refuse() { echo "REFUSED $1"; exit "${2:-1}"; }
HERE=$(cd "$(dirname "$0")" && pwd)
ORIG=$(pwd)

# git sees only this repo and its own config: no inherited repo, index or config overrides
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES \
  GIT_NAMESPACE GIT_CEILING_DIRECTORIES GIT_DISCOVERY_ACROSS_FILESYSTEM
for v in $(env | sed -n 's/^\(GIT_CONFIG[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done

COMMON=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || refuse "not inside a git repo ($(pwd))" 2
LOCK=$COMMON/bench-units.lock
# the lock is held only if the descriptor named in BENCH_UNITS_LOCKED is that lock file and this process holds its
# flock (flock on the same open file succeeds; any other open of a held lock would fail); an env var alone proves nothing
held() {
  [ -n "${BENCH_UNITS_LOCKED:-}" ] && python3 - "$LOCK" "$BENCH_UNITS_LOCKED" <<'PY'
import fcntl, os, sys
try:
    fd = int(sys.argv[2])
    if os.fstat(fd).st_ino != os.stat(sys.argv[1]).st_ino:
        sys.exit(1)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except (ValueError, OSError):
    sys.exit(1)
PY
}
if ! held; then
  exec python3 - "$COMMON/bench-units.lock" "${BENCH_UNITS_LOCK_TIMEOUT:-900}" "$0" "$@" <<'PY'
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)
deadline = time.monotonic() + float(sys.argv[2])
while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        if time.monotonic() > deadline:
            print(f"REFUSED lock {sys.argv[1]} still held after {sys.argv[2]} s: another commit_units call is stuck")
            sys.exit(1)
        time.sleep(0.05)
os.set_inheritable(fd, True)  # the lock lives as long as this descriptor: through exec, until bash exits
os.environ["BENCH_UNITS_LOCKED"] = str(fd)
os.execvp("bash", ["bash", *sys.argv[3:]])
PY
fi

CLAIM=0; FINAL=0
if [ "${1:-}" = "--claim" ]; then CLAIM=1; shift; elif [ "${1:-}" = "--final" ]; then FINAL=1; shift; fi
ID=${1:-}
[ $# -ge 2 ] || refuse "usage: commit_units.sh [--claim|--final] <unit-id> <owned-path>..." 2
shift
[[ "$ID" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || refuse "unit id '$ID': use letters, digits, '.', '_' or '-'" 2

TOP=$(git rev-parse --show-toplevel 2>/dev/null) || refuse "not inside a git work tree ($(pwd))" 2
COMMON=$(git rev-parse --path-format=absolute --git-common-dir)
# owned paths, relative to the repo root (relative arguments resolve against the caller's folder)
OWNED_TXT=$(python3 - "$TOP" "$@" <<'PY'
import os, sys
top = os.path.realpath(sys.argv[1])
for a in sys.argv[2:]:
    ab = os.path.abspath(a)
    p = os.path.join(os.path.realpath(os.path.dirname(ab)), os.path.basename(ab)) if ab != os.sep else ab
    if os.path.realpath(p) == top:
        print(f"owned path '{a}' is the whole repo: name the unit's own files or folders"); sys.exit(1)
    if not p.startswith(top + os.sep):
        print(f"owned path '{a}' is outside the repo {top}"); sys.exit(1)
    print(os.path.relpath(p, top))
PY
) || refuse "$(printf '%s\n' "$OWNED_TXT" | tail -1)"
cd "$TOP" || refuse "cannot enter $TOP"
OWNED=()
while IFS= read -r l; do [ -n "$l" ] && OWNED+=("$l"); done <<< "$OWNED_TXT"

LOGDIR=$COMMON/bench-units
mkdir -p "$LOGDIR"
LOG=$LOGDIR/$ID.log
printf '\n== %s commit_units %s:%s\n' "$(date -u +%FT%TZ)" "$ID" "$(printf ' %s' "${OWNED[@]}")" >> "$LOG"

CLAIMS=$LOGDIR/claims
CLAIM_TTL=${BENCH_UNITS_CLAIM_TTL:-1200}
if [ "$CLAIM" = 1 ]; then
  mkdir -p "$CLAIMS"
  # a live claim of another unit on the same paths is that builder's work in progress: refuse rather than take it
  # (only a lapsed claim, or any claim once the finish clock runs, is taken over: a unit that never returned)
  LIVE_TXT=$(python3 "$HERE/unit_claims.py" --overlap "$CLAIMS" "$ID" "$CLAIM_TTL" "$TOP" "${OWNED[@]}") \
    || refuse "cannot read the live claims in $CLAIMS"
  LIVE=$(printf '%s\n' "$LIVE_TXT" | grep '^#' | sed 's/^#//')
  [ -z "$LIVE" ] || refuse "$LIVE; wait for its report (or its claim to lapse) before claiming these paths"
  { date +%s; printf '%s\n' "${OWNED[@]}"; } > "$CLAIMS/$ID.tmp" && mv -f "$CLAIMS/$ID.tmp" "$CLAIMS/$ID" \
    || refuse "cannot write the claim $CLAIMS/$ID"
  for c in "$CLAIMS"/*; do
    [ -f "$c" ] || continue; u=$(basename "$c"); [ "$u" = "$ID" ] && continue
    case "$u" in .*|*.tmp) continue;; esac
    for o in "${OWNED[@]}"; do
      if tail -n +2 "$c" | grep -qxF -- "$o"; then mv -f "$c" "$CLAIMS/.taken-$u"; echo "bench-clone: lapsed claim of $u taken over"; break; fi
    done
  done
  echo "CLAIMED $ID ${#OWNED[@]} paths"; exit 0
fi
release() {  # --final ends the claim; any other commit of the unit renews it (its paths, a fresh stamp)
  [ -f "$CLAIMS/$ID" ] || return 0
  if [ "$FINAL" = 1 ]; then mv -f "$CLAIMS/$ID" "$CLAIMS/.released-$ID"
  else { date +%s; tail -n +2 "$CLAIMS/$ID"; } > "$CLAIMS/$ID.tmp" && mv -f "$CLAIMS/$ID.tmp" "$CLAIMS/$ID"; fi
  return 0
}

owned() {  # owned <path>: is it one of the owned paths or under one of them?
  local o
  for o in "${OWNED[@]}"; do
    [ "$1" = "$o" ] && return 0
    case "$1" in "$o"/*) return 0;; esac
  done
  return 1
}
nul_paths() { printf '%s\0' "$@"; }
unstage() {  # put the index back for the given paths
  if git rev-parse -q --verify HEAD >/dev/null; then
    nul_paths "$@" | git --literal-pathspecs reset -q --pathspec-from-file=- --pathspec-file-nul >> "$LOG" 2>&1
  else
    nul_paths "$@" | git --literal-pathspecs rm -r -q --cached --ignore-unmatch --pathspec-from-file=- \
      --pathspec-file-nul >> "$LOG" 2>&1
  fi
}

# 1. every commit goes through the personal-data hooks: in this repo's git dir, byte-for-byte what git_hooks.py writes
HOOKS=$(git rev-parse --path-format=absolute --git-path hooks)
case "$HOOKS/" in
  "$COMMON"/*) ;;
  *) refuse "core.hooksPath points outside the repo's git dir ($HOOKS): unset it, then run git_hooks.py install";;
esac
HC=$(cd "$ORIG" && python3 "$HERE/git_hooks.py" check 2>&1)
printf '%s\n' "$HC" | grep -q '^RESULT: GREEN' || {
  printf '%s\n' "$HC" >> "$LOG"
  refuse "personal-data git hooks are not installed as git_hooks.py writes them: run python3 $HERE/git_hooks.py install in the clone ($(printf '%s\n' "$HC" | grep -m1 '^RESULT' | cut -c1-120))"
}

# 2. files someone else staged stay staged and out of this commit (commit --only below); logged, not refused
FOREIGN=0
while IFS= read -r -d '' f; do owned "$f" || { FOREIGN=$((FOREIGN + 1)); echo "left staged, not this unit's: $f" >> "$LOG"; }
done < <(git diff --cached --name-only -z --no-renames)

# 3. the unit's changed files
CHANGED=()
while IFS= read -r -d '' e; do CHANGED+=("${e:3}"); done \
  < <(git --literal-pathspecs status --porcelain=v1 -z --untracked-files=all --no-renames -- "${OWNED[@]}")
[ "${#CHANGED[@]}" -gt 0 ] || { release; echo "NOTHING $ID"; exit 0; }
for f in "${CHANGED[@]}"; do owned "$f" || refuse "git listed $f, which is not under an owned path (unexpected)"; done
# files another unit's live claim covers stay out of this commit (that builder commits them itself)
if [ "${#CHANGED[@]}" -gt 0 ] && [ -d "$CLAIMS" ]; then
  KEEP=$(python3 "$HERE/unit_claims.py" "$CLAIMS" "$ID" "$CLAIM_TTL" "$TOP" "${CHANGED[@]}") \
    || refuse "unit_claims.py failed: nothing committed ($(printf '%s\n' "$KEEP" | tail -1 | cut -c1-120))"
  CHANGED=()
  while IFS= read -r l; do
    case "$l" in "#"*) echo "${l#\#}"; echo "${l#\#}" >> "$LOG";; "") ;; *) CHANGED+=("$l");; esac
  done <<< "$KEEP"
fi
[ "${#CHANGED[@]}" -gt 0 ] || { release; echo "NOTHING $ID"; exit 0; }

# stage them: a path on disk or still in the index (a deletion already staged needs nothing, and git would refuse it)
INDEXED=$(git --literal-pathspecs ls-files --cached -z -- "${CHANGED[@]}" | tr '\0' '\n')  # ls-files has no --pathspec-from-file
ADD=()
for f in "${CHANGED[@]}"; do
  if [ -e "$f" ] || [ -L "$f" ] || grep -qxF -- "$f" <<< "$INDEXED"; then ADD+=("$f"); fi
done
if [ "${#ADD[@]}" -gt 0 ]; then
  nul_paths "${ADD[@]}" | git --literal-pathspecs add -A --pathspec-from-file=- --pathspec-file-nul >> "$LOG" 2>&1 \
    || { unstage "${CHANGED[@]}"; refuse "git add failed (log: $LOG)"; }
fi

# 4. no conflict markers in the lines being committed
MARKERS=$(git --literal-pathspecs diff --cached --no-color --no-ext-diff -U0 -- "${CHANGED[@]}" | awk '
  /^\+\+\+ / { f = substr($0, 7); next }
  /^\+(<<<<<<<|>>>>>>>|\|\|\|\|\|\|\|)( |$)/ || /^\+=======$/ { print f; exit }')
if [ -n "$MARKERS" ]; then
  unstage "${CHANGED[@]}"
  refuse "conflict marker in $MARKERS: resolve it, then call again"
fi

# 5. commit only these paths (--only: a file another process staged is never swept in); the hooks run inside git
N=$(wc -l < "$LOG")
commit_only() { nul_paths "${CHANGED[@]}" | git --literal-pathspecs commit -q --only -m "unit:$ID" \
  --pathspec-from-file=- --pathspec-file-nul >> "$LOG" 2>&1; }
# Another process's `git status` can hold index.lock for a moment; one retry, never a REFUSED for that alone
if ! commit_only && ! { tail -n "+$((N + 1))" "$LOG" | grep -q "index.lock" && sleep 2 && commit_only; }; then
  unstage "${CHANGED[@]}"
  THIS=$(tail -n "+$((N + 1))" "$LOG")
  if printf '%s\n' "$THIS" | grep -q "commit blocked"; then
    RED=$(printf '%s\n' "$THIS" | grep -E '^RED' | head -1 | cut -c1-160)
    refuse "personal-data hook blocked the commit${RED:+: $RED} (log: $LOG)"
  fi
  refuse "git commit failed: $(printf '%s\n' "$THIS" | tail -1 | cut -c1-160) (log: $LOG)"
fi
# git commit --only builds the commit in a temporary index, so a hook's fixes (the de-identification scrub) reach the
# commit and the working tree but the real index keeps the copy staged before the hook ran: `git status` would show
# the unscrubbed text staged against HEAD. The commit is the truth, so the index takes it.
unstage "${CHANGED[@]}"
# the hook's scrub names each value it replaced (file:line and class, never the value), so a value the unit never wrote
# is no mystery; the files on disk already hold the committed text. At most 30 lines, then the count; the verdict last.
SCRUB=$(tail -n "+$((N + 1))" "$LOG" | grep -E '^bench-clone: (scrub: |replaced recorded personal data)')
if [ -n "$SCRUB" ]; then
  K=$(printf '%s\n' "$SCRUB" | wc -l | tr -d ' ')
  printf '%s\n' "$SCRUB" | head -30
  [ "$K" -gt 30 ] && echo "bench-clone: scrub: $((K - 30)) more line(s) in $LOG"
fi
# A recorded brand (organisation) is reported at commit, never refused; the privacy gate holds DONE on it
BRAND=$(tail -n "+$((N + 1))" "$LOG" | grep -E '^bench-clone: brand: ')
if [ -n "$BRAND" ]; then
  printf '%s\n' "$BRAND" | head -10
  echo "bench-clone: brand: replace each with an invented name before DONE (the privacy gate holds DONE on it)"
fi
release
echo "COMMITTED $(git rev-parse --short=7 HEAD) ${#CHANGED[@]} files"
