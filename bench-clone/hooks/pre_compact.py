#!/usr/bin/env python3
"""PreCompact hook for bench-clone solo builds: tells the compaction what the build must still know afterwards.

Claude Code appends this hook's stdout (exit 0) to the compaction instructions. A solo build's summaries kept what it
had thought and dropped what it had written (at the first compaction mostly thinking and
images, with little of the app on disk), so this lists what to keep: the work list and phase, where the layout lives,
the screens and files written, and the open REDs, one line each. Raw check output and file contents are dropped: the
files hold them. Silent outside a solo clone. Always exits 0 and prints at most MAX_CHARS. Each run leaves a marker
line in clone/private/hook_marks.log (compactions are invisible in the stream; the build telemetry counts them).
"""
import json
import subprocess
import sys
import time
from pathlib import Path

MAX_CHARS = 9000
SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "clone-from-videos" / "scripts"


def _git(root: Path, *args) -> str:
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=20)
    return r.stdout.strip() if r.returncode == 0 else ""


def keep_list(root: Path) -> str:
    sys.path.insert(0, str(SCRIPTS))
    import stage  # noqa: PLC0415
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import worklist  # noqa: PLC0415
    its = worklist.items(root)
    lines = ["bench-clone: when you summarise, keep these facts and drop raw check output and file contents (the "
             "files on disk hold them):",
             f"- The build is in its {worklist.phase(its)} phase; the work list (the session card re-shows it):"]
    lines += [f"  {x}" for x in worklist.render(root, its).splitlines()[1:]]
    lines += [
             f"- After compaction, `python3 {SCRIPTS / 'stage.py'} {root}` prints the current stage's text.",
             f"- The shared layout (colours, sizes, regions) is in {root / 'clone' / 'private' / 'layout.md'}: re-read it "
             "before writing or fixing a screen."]
    screens = [p for p in _git(root, "ls-files", "app").splitlines() if p.endswith((".js", ".html", ".css"))]
    if screens:
        lines.append(f"- App files committed ({len(screens)}): " + ", ".join(screens[:60]))
    dirty = _git(root, "status", "--porcelain", "--untracked-files=all", "--", ".", ":!clone/private").splitlines()
    if dirty:
        lines.append(f"- Changed and not committed ({len(dirty)}): " + ", ".join(d[3:] for d in dirty[:40]))
    cover = stage.cover(root)
    if cover is not None:
        reds = [k for k, v in stage.verdicts(cover).items() if v == "RED"]
        lines.append(f"- Full quick_check on HEAD ({cover.relative_to(root)}): "
                     + (f"RED {', '.join(reds)}" if reds else "all steps GREEN"))
    else:
        lines.append("- No full quick_check covers HEAD yet.")
    lines.append("- Which recorded screens are done and which are left; decisions made and why (they go under Open "
                 "questions in STATUS.md).")
    return "\n".join(lines)[:MAX_CHARS]


def main() -> int:
    try:
        data = json.load(sys.stdin)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from session_context import clone_root  # noqa: PLC0415
        root = clone_root(data.get("cwd", ""))
        if root is None or json.loads((root / "clone" / "config.json").read_text()).get("build_mode") != "solo":
            return 0
        try:
            mark = root / "clone" / "private" / "hook_marks.log"
            mark.parent.mkdir(parents=True, exist_ok=True)
            with mark.open("a") as fh:
                fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} precompact {data.get('trigger', '')}\n")
        except OSError:
            pass
        print(keep_list(root))
    except Exception as e:  # noqa: BLE001 - a compaction must never fail because of this hook
        print(f"bench-clone pre_compact error (ignored): {type(e).__name__}: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
