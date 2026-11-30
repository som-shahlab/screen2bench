"""Install git hooks that keep API keys out of every commit, whoever makes it (Claude, a subagent, the user).

Usage (from the clone project): python3 git_hooks.py install | check

  pre-commit   ship_check.py --staged-secret on the files staged in the worktree being committed, read from its index:
               an Anthropic API key (sk-ant-...) blocks the commit. Nothing is rewritten; staged files commit as they are.
  commit-msg   ship_check.py --message-secret on the commit message: an Anthropic API key blocks the commit.
These run inside git, so they hold even when a Claude Code hook fails open. They fail closed: if ship_check.py has
moved (plugin updated), the commit is refused with "re-run git_hooks.py install". A hook already present that is not
ours is kept as <hook>.local and runs first. `check` is RED unless both hooks are byte-for-byte what `install`
writes for this project and point at an existing ship_check.py, and it runs the matcher's --secret-selftest on a fake
key. Bypassing them (`git commit --no-verify`) is the user's choice; the ship step (ship_check.sh) still reads the
whole tree and history for seven secret classes.
"""
from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, Log, _git, die, find_root  # noqa: E402

MARK = "# bench-clone secrets gate"
OLD_MARK = "# bench-clone personal-data gate"  # an earlier plugin's hook: replaced, never kept as .local
SCAN = Path(__file__).resolve().parent / "ship_check.py"

PRE = """#!/bin/sh
{mark} (installed by git_hooks.py)
S="{scan}"; P="{proj}"
[ -x "$0.local" ] && {{ "$0.local" "$@" || exit $?; }}
[ -f "$S" ] || {{ echo "bench-clone: $S is missing (plugin moved?): re-run git_hooks.py install" >&2; exit 1; }}
out=$(python3 "$S" --staged-secret "$(pwd)" 2>&1)
# fail closed: no GREEN line (a crash, a traceback) blocks like a RED one
if printf '%s\\n' "$out" | grep '^RESULT' | grep -qv 'RESULT: GREEN' || ! printf '%s\\n' "$out" | grep -q '^RESULT: GREEN'; then
  printf '%s\\n' "$out" | grep -E '^(RED|RESULT)' >&2
  echo "bench-clone: commit blocked: a staged file holds an API key (lines above name the place, never the value)" >&2
  exit 1
fi
exit 0
"""
MSG = """#!/bin/sh
{mark} (installed by git_hooks.py)
S="{scan}"; P="{proj}"
[ -x "$0.local" ] && {{ "$0.local" "$@" || exit $?; }}
[ -f "$S" ] || {{ echo "bench-clone: $S is missing (plugin moved?): re-run git_hooks.py install" >&2; exit 1; }}
M=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
out=$(python3 "$S" --message-secret "$M" 2>&1)
printf '%s\\n' "$out" | grep -q '^RESULT: GREEN' && exit 0
printf '%s\\n' "$out" | grep -E '^RESULT' >&2
echo "bench-clone: commit blocked: the commit message holds an API key" >&2
exit 1
"""


def hooks_dir(root: Path) -> Path:
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-path", "hooks"], capture_output=True, text=True)
    if r.returncode != 0:
        raise BenchError(f"not a git repository: {root}")
    d = Path(r.stdout.strip())
    return d if d.is_absolute() else (root / d).resolve()


def main_project(root: Path) -> Path:
    """The project in the repository's main worktree, even when this runs in a linked worktree; root itself if git
    cannot say."""
    common = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = Path(common).parent / _git(root, "rev-parse", "--show-prefix") if common.endswith("/.git") else root
    return main if (main / "clone" / "config.json").is_file() else root


def install(root: Path, log: Log) -> list[str]:
    d, root = hooks_dir(root), main_project(root)
    d.mkdir(parents=True, exist_ok=True)
    for name, tmpl in (("pre-commit", PRE), ("commit-msg", MSG)):
        h = d / name
        if h.exists() and not {MARK, OLD_MARK} & {m for m in (MARK, OLD_MARK) if m in h.read_text(errors="replace")}:
            local = d / f"{name}.local"
            if local.exists():
                return [f"{h} is not ours and {local} already exists: merge them by hand, then re-run"]
            h.rename(local)
            log(f"kept the existing {name} as {local.name}; it runs first")
        h.write_text(tmpl.format(mark=MARK, scan=SCAN, proj=root))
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
        elif text != tmpl.format(mark=MARK, scan=SCAN, proj=proj):  # an edited hook can skip the scan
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
    return log.finish(bad, "pre-commit and commit-msg run ship_check.py's API-key check on every commit")


if __name__ == "__main__":
    sys.exit(main())
