"""Port lease shared by every check that starts an app server: walk_golden's replay servers, validate.py
and quick_check/compare_sheet/gates/review_pairs (free_port). Two checks run at once in one build (the lead's
foreground check, a background walk); each tested a port free and then started its server, so both could pick the same
port and one server failed to start or, worse, served the other check's state.

A lease is an exclusive flock on <root>/.git/bench-ports/<port>.lock (inside .git so git status and the build's
progress key never see it; the system temp dir when the root has no .git dir), held until this process exits, so the
OS releases it even after a crash. A port is leased only when its lock is free AND the port tests free now."""
from __future__ import annotations

import errno
import fcntl
import socket
import tempfile
from pathlib import Path

_HELD: dict[int, object] = {}


def _git_dir(root) -> Path | None:
    """The repository's common git dir: <root>/.git, or for a worktree (.git is a file) the main checkout's, so the lead
    and a builder in a linked worktree lease from one place."""
    g = Path(root) / ".git"
    if g.is_dir():
        return g
    try:
        line = g.read_text().strip() if g.is_file() else ""
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    wt = (Path(root) / line.split(":", 1)[1].strip()).resolve()
    common = wt / "commondir"
    try:
        return (wt / common.read_text().strip()).resolve() if common.is_file() else wt
    except OSError:
        return wt


def _dir(root) -> Path:
    g = _git_dir(root)
    d = g / "bench-ports" if g is not None and g.is_dir() else Path(tempfile.gettempdir()) / "bench-clone-ports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def bind_free(p: int) -> bool:
    with socket.socket() as so:
        try:
            so.bind(("127.0.0.1", p))
            return True
        except OSError:
            return False


def connect_free(p: int) -> bool:
    """Nothing listens and the sandbox lets us reach it (a refused connect)."""
    s = socket.socket()
    s.settimeout(0.3)
    try:
        return s.connect_ex(("127.0.0.1", p)) == errno.ECONNREFUSED
    finally:
        s.close()


def lease(root, candidates, n: int = 1, free=bind_free) -> list[int]:
    """Up to n ports from candidates, each locked for the rest of this process."""
    d, out = _dir(root), []
    for p in candidates:
        if len(out) >= n:
            break
        if p in _HELD:  # this process already holds it: another server of ours runs there
            continue
        f = open(d / f"{int(p)}.lock", "a")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            continue
        if not free(p):
            fcntl.flock(f, fcntl.LOCK_UN)
            f.close()
            continue
        _HELD[p] = f
        out.append(p)
    return out


def release(p: int) -> None:
    f = _HELD.pop(p, None)
    if f is not None:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()
