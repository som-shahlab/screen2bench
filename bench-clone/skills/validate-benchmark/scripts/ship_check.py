"""The checks of the ship step (ship_check.sh): what a committed clone must never carry.

Usage (from the clone project):
  python3 ship_check.py never_ship        a never-ship path tracked, in history, or on disk and not git-ignored
  python3 ship_check.py frame_copy        a shipped image (tree or history) with the same bytes as a recording frame
  python3 ship_check.py secrets           an API key or private key in the tree or anywhere in the git history
  python3 ship_check.py --secret-selftest exit 0 only if the API-key matcher catches a fake key (git_hooks.py check)
  python3 ship_check.py --staged-secret WORKTREE   the pre-commit hook: an Anthropic API key in what is staged there
  python3 ship_check.py --message-secret FILE      the commit-msg hook: an Anthropic API key in the commit message

never_ship: clone/frames/**, clone/raw/**, clone/private/**, inputs/**, clone/evidence/**, clone/aliases.md, any video
or audio file and any ocr.json are local working material (recordings, frames, raw OCR, the plugin's logs): RED when
git tracks one, when one is in the history, or when one is on disk and not git-ignored (the next `git add -A` ships it).
frame_copy: an image the clone ships (tracked, untracked-not-ignored, or in history) whose bytes equal a frame extracted
from the recordings (clone/frames/**) is a pasted screenshot, not a rebuilt screen.
secrets: seven classes (Anthropic, OpenRouter and other `sk-` API keys, GitHub tokens, AWS keys, Slack tokens, private
keys) in HEAD and in every commit that adds or removes one, plus an Anthropic key in an untracked-not-ignored file or a
commit message. Hits name the place and the class, never the value. Also RED when the project is not its own git
repository or nothing was read. Each check ends with `RESULT: GREEN|RED`.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, Log, _git, die, find_root  # noqa: E402

TEXT_EXT = {".svg", ".html", ".htm", ".json", ".jsonl", ".md", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".py",
            ".css", ".txt", ".csv", ".yaml", ".yml", ".toml"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
SKIP_DIRS = {".git", "node_modules", ".next", "__pycache__", ".trash", ".cache"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi", ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
NEVER_SHIP_DIRS = ("clone/frames/", "clone/raw/", "clone/private/", "inputs/", "clone/evidence/")
GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX")

# An Anthropic API key: paid builds export one into every process, so any file or message may pick it up. The
# per-commit hooks refuse this class; the ship step's secrets check also reads the seven classes in SECRET_CLASSES.
SECRET = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")
SECRET_HIT = "API key (sk-ant-...)"
SECRET_CLASSES = {"anthropic-key": r"sk-ant-[A-Za-z0-9_-]{8,}", "openrouter-key": r"sk-or-[A-Za-z0-9_-]{8,}",
                  "api-key": r"\bsk-[A-Za-z0-9]{24,}", "github-token": r"\bgh[pousr]_[A-Za-z0-9]{20,}",
                  "aws-key": r"\bAKIA[0-9A-Z]{16}\b", "slack-token": r"\bxox[abp]-[A-Za-z0-9-]{10,}",
                  "private-key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----"}


def secret_lines(text: str) -> list[int]:
    """Line numbers (1-based) of the lines holding an API key."""
    return [n for n, ln in enumerate(text.splitlines(), 1) if SECRET.search(ln)]


def as_text(name: str, data: bytes) -> str | None:
    if Path(name).suffix.lower() not in TEXT_EXT and b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", "replace")


def git_files(root: Path, *which: str) -> list[str] | None:
    """Paths (relative to root) git lists with these ls-files flags, or None outside a git repo."""
    r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", *which], capture_output=True, text=True)
    return [p for p in r.stdout.split("\0") if p] if r.returncode == 0 else None


def scope_problems(root: Path, n_files: int) -> list[str]:
    """REDs for a full scan that could not see the project: a project nested untracked inside another repository
    (git would list the outer repo's files and history, so nothing of the project is read), or nothing read at all."""
    red = []
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if r.returncode == 0 and Path(r.stdout.strip()).resolve() != root.resolve():
        red.append(f"the project is not its own git repository (git's top level is {r.stdout.strip()}): run "
                   "`git init` in the project, or the scan reads the outer repository instead of what ships")
    if n_files == 0:
        red.append("nothing scanned: 0 files; a GREEN over nothing would hide every problem")
    return red


def default_files(root: Path, never_ship_checked: bool = False) -> list[Path]:
    """What ships: tracked and untracked-not-ignored files (a git-ignored file never ships and is not read).
    Outside a git repo: everything under clone/. clone/evidence/ (the plugin's own logs and screenshots) is left out
    only in a repo whose never-ship check ran (it REDs an un-ignored evidence folder once, not per screenshot)."""
    ships = git_files(root, "--cached", "--others", "--exclude-standard")
    if ships is None:
        clone = root / "clone"
        return sorted(f for f in clone.rglob("*") if f.is_file() and not SKIP_DIRS & set(f.relative_to(clone).parts))
    return sorted(f for f in {root / p for p in ships if not (never_ship_checked and p.startswith("clone/evidence/"))}
                  if f.is_file())


def never_ship(rel: str, terms_rel: str | None = None) -> str | None:
    """The .gitignore pattern a path falls under if it is local working material that must never ship (frames, raw
    OCR, the build's private files, evidence, videos), else None."""
    p = rel.replace("\\", "/")
    for d in NEVER_SHIP_DIRS:
        if p.startswith(d):
            return d
    if p in ("clone/aliases.md", terms_rel):
        return p
    if Path(p).suffix.lower() in VIDEO_EXT:
        return "*" + Path(p).suffix.lower()
    return "ocr.json" if Path(p).name == "ocr.json" else None


def blob_id(data: bytes) -> str:
    """git's blob id for these bytes, so a file on disk and a blob in history compare directly."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def frame_blobs(root: Path) -> dict[str, str]:
    """{blob id: frame path} for every image extracted from the recordings (clone/frames/**)."""
    d = root / "clone" / "frames"
    return {blob_id(f.read_bytes()): f.relative_to(root).as_posix() for f in (d.rglob("*") if d.is_dir() else ())
            if f.is_file() and f.suffix.lower() in IMAGE_EXT}


def frame_copy_reds(frames: dict[str, str], items, what: str) -> list[str]:
    """RED for each (shown path, blob id) whose bytes equal an extracted recording frame."""
    return [f"{shown}: the same bytes as recording frame {frames[b]} ({what}): a pasted frame is no rebuilt "
            "screen; rebuild it in code" for shown, b in items if b in frames]


def never_ship_reds(paths, what: str, fix: str) -> list[str]:
    """One RED per never-ship pattern among paths ((shown path, path) pairs), with a count and the first one."""
    groups: dict[str, list[str]] = {}
    for shown, p in paths:
        pat = never_ship(p)
        if pat:
            groups.setdefault(pat, []).append(shown)
    return [f"never-ship {pat} {what}: {len(v)} {'path' if 'history' in what else 'file'}(s), first "
            f"{v[0]}: {fix.format(pat=pat)}" for pat, v in groups.items()]


def history_paths(root: Path) -> list[tuple[str, str]]:
    """(shown, path) for every path that ever existed in a commit reachable from any ref (first commit that has it)."""
    if not _git(root, "rev-parse", "--git-dir") or not _git(root, "rev-parse", "--verify", "-q", "HEAD"):
        return []
    spec = ["--", "."] if _git(root, "rev-parse", "--show-prefix") else []  # a project in a subdir: its history only
    r = subprocess.run(["git", "-C", str(root), "log", "--all", "--reverse", "--raw", "--no-renames", "--no-abbrev",
                        "-z", "--relative", "--diff-merges=first-parent", "--format=%x01%H", *spec],
                       capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise BenchError(f"git log failed: {r.stderr.strip()[:200]}")
    paths: dict[str, str] = {}  # path -> first commit that has it
    for chunk in r.stdout.split("\x01")[1:]:
        commit, _, rest = chunk.partition("\0")
        f = rest.lstrip("\n").split("\0")
        for meta, p in zip(f[0::2], f[1::2]):
            if len(meta.lstrip("\n")[1:].split()) >= 5:
                paths.setdefault(p, commit)
    return [(f"commit {c[:12]}:{p}", p) for p, c in paths.items()]


def check_never_ship(root: Path) -> tuple[list[str], int]:
    tracked = git_files(root, "--cached") or []
    others = git_files(root, "--others", "--exclude-standard") or []
    red = never_ship_reds([(p, p) for p in tracked], "tracked", "`git rm -r --cached` it and add {pat} to .gitignore")
    red += never_ship_reds([(p, p) for p in others], "not git-ignored",
                           "the next `git add -A` ships it: add {pat} to .gitignore")
    red += never_ship_reds(history_paths(root), "in history",
                           "rewrite history (git filter-repo --invert-paths --path ...) before anything is pushed")
    return red, len(default_files(root, never_ship_checked=True))


def check_frame_copy(root: Path) -> tuple[list[str], int]:
    rroot = root.resolve()
    files = default_files(root, never_ship_checked=True)
    cur = [f.resolve().relative_to(rroot).as_posix() for f in files if f.resolve().is_relative_to(rroot)]
    frames = frame_blobs(root)
    red = frame_copy_reds(frames, [(r, blob_id((rroot / r).read_bytes())) for r in cur
                                   if Path(r).suffix.lower() in IMAGE_EXT and not never_ship(r)], "shipped")
    objs = (ln.split(" ", 1) for ln in subprocess.run(["git", "-C", str(root), "rev-list", "--objects", "--all"],
                                                       capture_output=True, text=True).stdout.splitlines() if " " in ln)
    red += frame_copy_reds(frames, sorted({(p, b) for b, p in objs if not never_ship(p)
                                           and Path(p).suffix.lower() in IMAGE_EXT}), "in history")
    return red, len(files)


def class_hits(root: Path) -> list[str]:
    """The seven secret classes in HEAD and in every commit whose diff adds or removes one: file:line and class."""
    def git(*a):
        return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, errors="replace").stdout
    hits = []
    for cls, rx in SECRET_CLASSES.items():
        for ln in git("grep", "-nIE", rx, "HEAD", "--").splitlines():
            p = ln.split(":", 3)           # HEAD:path:line:text
            if len(p) >= 3:
                hits.append(f"{p[1]}:{p[2]}, {cls}")
        for c in git("log", "--all", "--format=%h", "-G" + rx).split():
            for ln in git("grep", "-nIE", rx, c, "--").splitlines():
                p = ln.split(":", 3)
                if len(p) >= 3:
                    hits.append(f"{p[1]}, {cls} (git history, commit {c})")
    seen, out = set(), []
    for h in hits:
        k = h.split(",")[0].split(":")[0] + h.split(", ")[1].split(" ")[0]
        if k not in seen:
            seen.add(k)
            out.append(h)
    return out


def check_secrets(root: Path) -> tuple[list[str], int]:
    red = class_hits(root)
    files = default_files(root, never_ship_checked=True)
    untracked = set(git_files(root, "--others", "--exclude-standard") or [])
    rroot = root.resolve()
    for f in files:  # HEAD's files are in class_hits; an untracked file that is not ignored ships at the next add
        rel = f.resolve().relative_to(rroot).as_posix() if f.resolve().is_relative_to(rroot) else str(f)
        if rel not in untracked:
            continue
        try:
            text = as_text(f.name, f.read_bytes())
        except OSError:
            continue
        red += [f"{rel}:{n}: {SECRET_HIT}" for n in secret_lines(text or "")]
    if _git(root, "rev-parse", "--verify", "-q", "HEAD"):
        spec = ["--", "."] if _git(root, "rev-parse", "--show-prefix") else []
        msgs = subprocess.run(["git", "-C", str(root), "log", "--all", "-z", "--format=%H%n%B", *spec],
                              capture_output=True, text=True, errors="replace").stdout.split("\0")
        for m in msgs:
            sha, _, body = m.lstrip("\n").partition("\n")
            if sha and SECRET.search(body):
                red.append(f"commit {sha[:12]} message: {SECRET_HIT}")
    return red, len(files)


def staged_secret(wt: Path, idx: str | None) -> list[str]:
    """An Anthropic API key in what is staged in git worktree wt (read from its index, never from a checkout)."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV}
    if idx:
        env["GIT_INDEX_FILE"] = str(Path(idx) if Path(idx).is_absolute() else wt / idx)

    def g(*args: str, inp: str | None = None) -> str:
        r = subprocess.run(["git", "-C", str(wt), *args], input=inp, capture_output=True, text=True, env=env)
        if r.returncode:
            raise BenchError(f"git {args[0]} in {wt} failed: {r.stderr.strip()}")
        return r.stdout
    rels = [p for p in g("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0") if p]
    hits = []
    with tempfile.TemporaryDirectory(prefix="bc-staged-") as td:
        if rels:
            g("checkout-index", f"--prefix={td}/", "-z", "--stdin", inp="\0".join(rels))
        for rel in rels:
            f = Path(td) / rel
            data = os.readlink(f).encode() if f.is_symlink() else f.read_bytes() if f.is_file() else None
            text = as_text(rel, data) if data is not None else None
            hits += [f"{rel}:{n}: {SECRET_HIT}" for n in secret_lines(text or "")]
    return hits


def selftest() -> bool:
    fake = "const k = '" + "sk-ant-" + "api03-" + "FAKE" * 10 + "';"
    return secret_lines("ok\n" + fake) == [2] and not secret_lines("sk-ant-short")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("check", nargs="?", choices=("never_ship", "frame_copy", "secrets"))
    ap.add_argument("--secret-selftest", action="store_true")
    ap.add_argument("--staged-secret", metavar="WORKTREE", type=Path)
    ap.add_argument("--message-secret", metavar="FILE", type=Path)
    a = ap.parse_args()
    if a.secret_selftest:
        ok = selftest()
        print("RESULT: GREEN — API-key matcher catches a fake key" if ok else "RESULT: RED — API-key matcher missed a fake key")
        return 0 if ok else 1
    if a.message_secret:
        text = a.message_secret.read_text(errors="replace")
        n = len(secret_lines(text))
        print(f"RESULT: RED — commit message: {SECRET_HIT}" if n else "RESULT: GREEN — no API key in the message")
        return 1 if n else 0
    if a.staged_secret:
        idx = os.environ.get("GIT_INDEX_FILE")
        for k in GIT_ENV:  # git's hook variables name the worktree's index; other git calls must not see them
            os.environ.pop(k, None)
        try:
            hits = staged_secret(a.staged_secret.resolve(), idx)
        except BenchError as e:
            die(str(e))
        for h in hits:
            print(f"RED {h}")
        print(f"RESULT: RED — {len(hits)} API key(s) staged" if hits else "RESULT: GREEN — no API key staged")
        return 1 if hits else 0
    if not a.check:
        die("usage: ship_check.py never_ship | frame_copy | secrets | --secret-selftest | --staged-secret WT | "
            "--message-secret FILE")
    try:
        root = find_root()
        red, n = {"never_ship": check_never_ship, "frame_copy": check_frame_copy, "secrets": check_secrets}[a.check](root)
    except BenchError as e:
        die(str(e))
    log = Log(root, f"ship_{a.check}")
    return log.finish(red + scope_problems(root, n), f"{a.check}: {n} shipped file(s) and the git history")


if __name__ == "__main__":
    sys.exit(main())
