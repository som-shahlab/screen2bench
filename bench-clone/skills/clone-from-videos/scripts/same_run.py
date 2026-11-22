"""A check run again on the same files prints its last result instead of running again.

Why: a check takes 1-5 minutes, and with no file change since the run before its result cannot change. The key is the content of every file git sees
(tracked or untracked, not ignored) except notes (stage.NOTES: *.md but screens.md, clone/evidence, clone/private,
NOW, README), the checker's own code and its arguments. `--again` runs the check anyway. Fails soft: no key, no reuse.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage  # noqa: E402


def _files(root: Path) -> list[str] | None:
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard"], capture_output=True,
                           text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return sorted({f for f in r.stdout.splitlines() if f.strip() and not f.endswith(".pyc") and not stage.NOTES.search(f)})


def key(root: Path, name: str, args: list, code: list[Path], exclude: tuple[str, ...] = ()) -> str | None:
    """`exclude`: path prefixes this check does not read (e.g. reach reads the tasks only for the text their
    golden paths type at a sign-in, which it passes in `args` instead, so a tasks-only commit reuses its walk)."""
    files = _files(root)
    if files is None:
        return None
    files = [f for f in files if not f.startswith(tuple(exclude))] if exclude else files
    h = hashlib.sha256(json.dumps([name, [str(a) for a in args]]).encode())
    for label, p in [(f, root / f) for f in files] + [(f"<checker>/{c.name}", c) for c in code]:
        try:
            data = p.read_bytes() if p.is_file() else b"<none>"
        except OSError:
            data = b"<unreadable>"
        h.update(label.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


def _path(root: Path, name: str) -> Path:
    return root / "clone" / "evidence" / f"last-{name}.json"


def load(root: Path, name: str, k: str | None) -> dict | None:
    """The last run's record when its key is k: {"key", "rc", "lines", "at", ...}."""
    if not k:
        return None
    try:
        d = json.loads(_path(root, name).read_text())
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("key") == k and isinstance(d.get("lines"), list) else None


def save(root: Path, name: str, k: str | None, rc: int, lines: list[str], **extra) -> None:
    if not k:
        return
    import datetime as _dt
    try:
        p = _path(root, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"key": k, "rc": rc, "lines": lines,
                                 "at": _dt.datetime.now(_dt.timezone.utc).strftime("%H:%M UTC"), **extra}) + "\n")
    except OSError:
        pass


def note(name: str, d: dict) -> str:
    return (f"same files: {name} ran at {d.get('at', '?')} on exactly these files (notes aside), so it was not run "
            f"again; its result is above. Change the app, the seed or the tasks to check again, or pass --again.")
