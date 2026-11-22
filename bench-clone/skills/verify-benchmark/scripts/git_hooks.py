"""Install git hooks that keep personal data out of every commit, whoever makes it (Claude, a subagent, the user).

Usage (from the clone project): python3 git_hooks.py install | check

  pre-commit   scrub.py --staged (surrogates in), then deid_scan.py --staged on the files staged in the worktree being committed (contents, file names,
               image text, any Anthropic API key), read from its index; config and terms come from the main
               worktree, then (in the main worktree) carry_over.py on the staged paths: a recorded ID, name or
               organisation nobody listed. RED blocks it; an organisation (brand) is reported, never blocks (a commit
               keeps going; the privacy gate before DONE holds on it). `check` also runs the scanner's --secret-selftest on a fake key.
  commit-msg   deid_scan.py on the commit message. RED blocks the commit.
These run inside git, so they hold even when a Claude Code hook fails open. They fail closed: if deid_scan.py has
moved (plugin updated), the commit is refused with "re-run git_hooks.py install". A hook already present that is not
ours is kept as <hook>.local and runs first. `check` is RED unless both hooks are byte-for-byte what `install`
writes for this project and point at an existing deid_scan.py. Bypassing them (`git commit --no-verify`) is the user's choice; the full deid_scan in CI still runs.
"""
from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, Log, _git, die, find_root  # noqa: E402

MARK = "# bench-clone personal-data gate"
SCAN = Path(__file__).resolve().parent / "deid_scan.py"
SCRUB = Path(__file__).resolve().parents[2] / "clone-from-videos" / "scripts" / "scrub.py"  # auto-scrub before the scan
CARRY = Path(__file__).resolve().parent / "carry_over.py"  # recorded values nobody listed, before they reach history

PRE = """#!/bin/sh
{mark} (installed by git_hooks.py)
S="{scan}"; P="{proj}"
[ -x "$0.local" ] && {{ "$0.local" "$@" || exit $?; }}
[ -f "$S" ] || {{ echo "bench-clone: $S is missing (plugin moved?): re-run git_hooks.py install" >&2; exit 1; }}
W=$(pwd)
[ -f "{scrub}" ] && python3 "{scrub}" --staged "$P" "$W"
cd "$P" || exit 1
out=$(python3 "$S" --staged "$W" 2>&1)
bad=$(printf '%s\\n' "$out" | grep '^RESULT' | grep -v 'RESULT: GREEN')
# fail closed: no GREEN line (a crash, a traceback) blocks like a RED one
if [ -n "$bad" ] || ! printf '%s\\n' "$out" | grep -q '^RESULT: GREEN'; then
  printf '%s\\n' "$out" | grep -E '^(RED|RESULT)' >&2
  echo "bench-clone: commit blocked: staged files hold personal data (lines above name the place, never the value)" >&2
  exit 1
fi
# values nobody listed: an ID, name or organisation the recordings show (carry_over), refused before it reaches history
if [ -f "{carry}" ] && [ "$(cd "$W" && pwd -P)" = "$(pwd -P)" ] && ls clone/frames/*/index.json >/dev/null 2>&1; then
  staged=$(git diff --cached --name-only --diff-filter=ACMR)
  if [ -n "$staged" ]; then
    # carry_over reads the working copies, so they must be what is committed: a partly staged file is refused
    part=$(git diff --cached --name-only -z --diff-filter=ACMR | xargs -0 git diff --name-only --)
    if [ -n "$part" ]; then
      printf '%s\\n' "$part" | sed 's/^/  partly staged: /' >&2
      echo "bench-clone: commit blocked: these files differ from what is staged; stage each whole file (git add <file>) and commit again" >&2
      exit 1
    fi
    co=$(git diff --cached --name-only -z --diff-filter=ACMR | xargs -0 python3 "{carry}" --brands-report-only 2>&1)
    # fail closed: anything but a GREEN result (RED, a crash, no RESULT line) blocks
    if printf '%s\\n' "$co" | grep '^RESULT' | grep -qv 'RESULT: GREEN' || ! printf '%s\\n' "$co" | grep -q '^RESULT: GREEN'; then
      printf '%s\\n' "$co" | grep -E '^ *RED|^RESULT|Error' >&2
      echo "bench-clone: commit blocked: a staged file holds a value the recordings show (a real ID or name; lines above name the place), or the check did not finish. Replace the value with an invented one and commit again" >&2
      exit 1
    fi
    printf '%s\\n' "$co" | grep -E '^(BRAND|ID) ' | sed -e 's/^BRAND /bench-clone: brand: /' -e 's/^ID /bench-clone: id: /' >&2
  fi
fi
exit 0
"""
MSG = """#!/bin/sh
{mark} (installed by git_hooks.py)
S="{scan}"; P="{proj}"
[ -x "$0.local" ] && {{ "$0.local" "$@" || exit $?; }}
[ -f "$S" ] || {{ echo "bench-clone: $S is missing (plugin moved?): re-run git_hooks.py install" >&2; exit 1; }}
M=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
cd "$P" || exit 1
out=$(python3 "$S" "$M" 2>&1)
printf '%s\\n' "$out" | grep -q '^RESULT: GREEN' && exit 0
printf '%s\\n' "$out" | grep -E '^RESULT' >&2
echo "bench-clone: commit blocked: the commit message holds personal data" >&2
exit 1
"""


def hooks_dir(root: Path) -> Path:
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-path", "hooks"], capture_output=True, text=True)
    if r.returncode != 0:
        raise BenchError(f"not a git repository: {root}")
    d = Path(r.stdout.strip())
    return d if d.is_absolute() else (root / d).resolve()


def main_project(root: Path) -> Path:
    """The project in the repository's main worktree (where the git-ignored terms file lives), even when this runs
    in a linked worktree; root itself if git cannot say."""
    common = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = Path(common).parent / _git(root, "rev-parse", "--show-prefix") if common.endswith("/.git") else root
    return main if (main / "clone" / "config.json").is_file() else root


def install(root: Path, log: Log) -> list[str]:
    d, root = hooks_dir(root), main_project(root)
    d.mkdir(parents=True, exist_ok=True)
    for name, tmpl in (("pre-commit", PRE), ("commit-msg", MSG)):
        h = d / name
        if h.exists() and MARK not in h.read_text(errors="replace"):
            local = d / f"{name}.local"
            if local.exists():
                return [f"{h} is not ours and {local} already exists: merge them by hand, then re-run"]
            h.rename(local)
            log(f"kept the existing {name} as {local.name}; it runs first")
        h.write_text(tmpl.format(mark=MARK, scan=SCAN, proj=root, scrub=SCRUB, carry=CARRY))
        h.chmod(h.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        log(f"installed {h}")
    return check(root, log)


def check(root: Path, log: Log) -> list[str]:
    d, bad = hooks_dir(root), []
    proj = main_project(root)
    for name, tmpl in (("pre-commit", PRE), ("commit-msg", MSG)):
        h = d / name
        text = h.read_text(errors="replace") if h.exists() else ""
        if MARK not in text:
            bad.append(f"{name} hook not installed: run git_hooks.py install")
        elif text != tmpl.format(mark=MARK, scan=SCAN, proj=proj, scrub=SCRUB, carry=CARRY):  # an edited hook can skip the scan
            bad.append(f"{name} hook differs from what git_hooks.py installs (edited, or an older plugin): "
                       "run git_hooks.py install")
        elif not h.stat().st_mode & stat.S_IXUSR:
            bad.append(f"{name} hook is not executable")
        else:
            scan = next((ln.split('"')[1] for ln in text.splitlines() if ln.startswith('S="')), "")
            if not Path(scan).is_file():
                bad.append(f"{name} hook points at a missing {scan}: run git_hooks.py install")
            elif name == "pre-commit" and subprocess.run([sys.executable, scan, "--secret-selftest"], capture_output=True,
                                                         timeout=60).returncode:
                bad.append(f"the API-key matcher in {scan} missed a fake key (--secret-selftest): fix or reinstall it")
    return bad


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("install", "check"):
        die("usage: git_hooks.py install | check")
    try:
        root = find_root()
        log = Log(root, "git_hooks")
        bad = install(root, log) if sys.argv[1] == "install" else check(root, log)
    except BenchError as e:
        die(str(e))
    return log.finish(bad, "pre-commit and commit-msg run deid_scan.py on every commit")


if __name__ == "__main__":
    sys.exit(main())
