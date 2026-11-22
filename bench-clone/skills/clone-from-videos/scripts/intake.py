"""intake.py: one idempotent command that does the mechanical half of intake.

Usage: python3 intake.py --project DIR [--config clone/config.json] [--mode create|port|hybrid] [--base-url URL]
         [--viewport WxH] [--zoom Z] [--clock ISO] [--budget-usd N] [--concurrency N] [--real-people true|false]
         [--personal-data-file PATH|none] [--task-source DIR] [--min-target-px N] [--route R]... [--source-glob G]...
         [--debug-param P]... [--set KEY=JSON]...

It (a) writes or merges clone/config.json (a flag overrides; every other existing value is kept), (b) writes the
never-ship .gitignore entries (frames, raw, evidence, private, NOW.md, notes, inputs, recordings, videos, the
personal-data file), (c) installs the personal-data git hooks and RUNS `git_hooks.py check`, exiting non-zero unless
it is GREEN (a build once shipped because the hooks were never installed), (d) commits config + .gitignore, and
(e) prints a short summary. A second run changes nothing and exits 0. No identifier is ever read, written or printed.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

GIT_HOOKS = Path(__file__).resolve().parents[2] / "verify-benchmark" / "scripts" / "git_hooks.py"
VIDEO = ("mp4", "mov", "webm", "mkv", "m4v", "avi", "mp3", "wav", "m4a")
NEVER_SHIP = ["clone/frames/", "clone/raw/", "clone/evidence/", "clone/private/", "clone/NOW.md", "clone/notes/",
              "inputs/", "recordings/", ".trash/", "__pycache__/", "*.pyc", *[f"*.{e}" for e in VIDEO]]
COMMIT_MSG = "intake: config and .gitignore"  # intake's own commit; quick_prepare folds only commits with it
DEFAULTS = {"base_url": "http://127.0.0.1:3012", "viewport": [1280, 720], "zoom": 1, "min_target_px": 16,
            "clock": "2026-01-15T09:00:00Z", "routes": ["/"], "source_globs": ["app/**/*.js", "server.py"],
            "personal_data_file": "clone/personal_data.txt", "debug_params": ["debug=1"], "mode": "create",
            "budget_usd": 0, "concurrency": 8, "real_people": True,
            "release": {"sync_cmd": "", "deploy_cmd": "", "public_url": "", "health_path": "/__bench/health"}}


def git_ident(root) -> list[str]:
    """`-c` options for a commit bench-clone makes on the user's behalf: only the part of the identity git has no
    value for (a fresh container or CI runner has neither), never over a configured or environment identity."""
    import os  # noqa: PLC0415

    def cfg(*a: str) -> str:
        return subprocess.run(["git", "config", *a], cwd=root, capture_output=True, text=True).stdout.strip()

    def has(key: str, envs: tuple[str, ...]) -> bool:   # the author's and the committer's both, or the config's
        return all(os.environ.get(e) for e in envs[:2]) or (len(envs) > 2 and bool(os.environ.get(envs[2]))) \
            or bool(cfg(key))
    # git reads EMAIL only when it may guess (user.useConfigOnly unset)
    mail_env = ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL") + (() if cfg("--bool", "user.useConfigOnly") == "true"
                                                              else ("EMAIL",))
    return ((["-c", "user.name=bench-clone"] if not has("user.name", ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME")) else [])
            + (["-c", "user.email=bench-clone@example.invalid"] if not has("user.email", mail_env) else []))


def sh(cwd: Path, *cmd: str, ok: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, timeout=300)
    if ok and r.returncode != 0:
        raise SystemExit(f"intake: `{' '.join(cmd[:3])}` failed: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def boolean(s: str) -> bool:
    if s.lower() not in ("true", "false"):
        raise argparse.ArgumentTypeError("true or false")
    return s.lower() == "true"


def flags() -> dict:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--project", required=True, type=Path)
    ap.add_argument("--config", default="clone/config.json")
    ap.add_argument("--mode", choices=("create", "port", "hybrid"))
    ap.add_argument("--base-url")
    ap.add_argument("--viewport", help="WIDTHxHEIGHT")
    ap.add_argument("--zoom", type=float)
    ap.add_argument("--clock")
    ap.add_argument("--budget-usd", type=float)
    ap.add_argument("--concurrency", "--agent-cap", dest="concurrency", type=int,
                    help="units the build and check workflows run at once (next.py --workflow-args cap)")
    ap.add_argument("--real-people", type=boolean)
    ap.add_argument("--personal-data-file")
    ap.add_argument("--task-source")
    ap.add_argument("--min-target-px", type=int)
    ap.add_argument("--route", action="append")
    ap.add_argument("--source-glob", action="append")
    ap.add_argument("--debug-param", action="append")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=JSON")
    a = ap.parse_args()
    over = {}
    for k in ("mode", "base_url", "zoom", "clock", "concurrency", "real_people", "personal_data_file", "task_source",
              "min_target_px"):
        if getattr(a, k) is not None:
            over[k] = getattr(a, k)
    if a.budget_usd is not None:
        over["budget_usd"] = int(a.budget_usd) if a.budget_usd == int(a.budget_usd) else a.budget_usd
    if a.viewport:
        try:
            over["viewport"] = [int(x) for x in a.viewport.lower().split("x")]
            assert len(over["viewport"]) == 2
        except (ValueError, AssertionError):
            ap.error("--viewport is WIDTHxHEIGHT")
    for k, v in (("routes", a.route), ("source_globs", a.source_glob), ("debug_params", a.debug_param)):
        if v:
            over[k] = v
    for kv in a.set:
        k, _, v = kv.partition("=")
        try:
            over[k] = json.loads(v)
        except ValueError:
            over[k] = v
    return {"a": a, "over": over}


def merge_config(path: Path, over: dict) -> bool:
    cur = json.loads(path.read_text()) if path.is_file() else {}
    new = {**DEFAULTS, **cur, **over}
    if isinstance(DEFAULTS["release"], dict) and isinstance(new.get("release"), dict):
        new["release"] = {**DEFAULTS["release"], **new["release"]}
    if cur.get("real_people") is not None and "real_people" not in over:
        new["real_people"] = cur["real_people"]
    text = json.dumps(new, indent=1) + "\n"
    if path.is_file() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def merge_gitignore(path: Path, entries: list[str]) -> int:
    have = path.read_text().splitlines() if path.is_file() else []
    add = [e for e in entries if e not in {h.strip() for h in have}]
    if add:
        text = "\n".join(have) + ("\n" if have else "")
        path.write_text(text + "# never ship (bench-clone intake)\n" * (not any("bench-clone intake" in h for h in have))
                        + "\n".join(add) + "\n")
    return len(add)


def main() -> int:
    f = flags()
    a, over = f["a"], f["over"]
    proj = a.project.resolve()
    proj.mkdir(parents=True, exist_ok=True)
    if sh(proj, "git", "rev-parse", "--show-toplevel", ok=False).returncode != 0:
        sh(proj, "git", "init", "-q", "-b", "main")
    cfg_path = proj / a.config
    if cfg_path.resolve() != (proj / "clone" / "config.json").resolve():
        raise SystemExit("intake: the config must be clone/config.json (the checks find the project by it)")
    changed = merge_config(cfg_path, over)
    cfg = json.loads(cfg_path.read_text())
    pd = cfg.get("personal_data_file")
    has_pd = bool(pd) and str(pd).lower() != "none"
    added = merge_gitignore(proj / ".gitignore", NEVER_SHIP + ([str(pd)] if has_pd else []))
    if has_pd and not (proj / pd).exists():  # git-ignored: the user lists the recorded terms here
        (proj / pd).parent.mkdir(parents=True, exist_ok=True)
        (proj / pd).write_text("# one recorded term per line (name, phone, ID, birth date, address); never committed\n")

    def hooks(cmd: str) -> subprocess.CompletedProcess:
        return sh(proj, sys.executable, str(GIT_HOOKS), cmd, ok=False)

    if "RESULT: GREEN" not in hooks("check").stdout:
        r = hooks("install")
        if r.returncode != 0:
            print(f"intake: RED: git hooks could not be installed: {(r.stderr or r.stdout).strip()[-200:]}")
            return 1
    chk = hooks("check")
    if "RESULT: GREEN" not in chk.stdout:
        print("intake: RED: git_hooks.py check is not GREEN after install; no commit was made. "
              + " ".join(ln for ln in chk.stdout.splitlines() if ln.startswith("RED"))[:300])
        return 1

    rel = [a.config, ".gitignore"]
    dirty = sh(proj, "git", "status", "--porcelain", "--", *rel).stdout.strip()
    if dirty:
        sh(proj, "git", "add", "--", *rel)
        ident = git_ident(proj)
        # --no-verify: this commit holds config + .gitignore only, and the pre-commit gate would RED it because the
        # personal-data file has no terms yet (real_people is true); every later commit runs the hooks
        r = sh(proj, "git", *ident, "commit", "-q", "--no-verify", "-m", COMMIT_MSG, "--only", "--", *rel, ok=False)
        if r.returncode != 0:
            print("intake: RED: first commit refused: " + (r.stderr or r.stdout).strip()[-300:])
            return 1
    sha = sh(proj, "git", "rev-parse", "--short=9", "HEAD", ok=False).stdout.strip() or "none"
    print(f"intake: GREEN  project {proj.name}  config {a.config} ({'written' if changed else 'unchanged'})")
    print(f"  mode {cfg.get('mode')} | real_people {str(cfg.get('real_people')).lower()} | budget ${cfg.get('budget_usd')} "
          f"| concurrency {cfg.get('concurrency')} | viewport {'x'.join(map(str, cfg.get('viewport', [])))}")
    print(f"  .gitignore: {added} entr{'y' if added == 1 else 'ies'} added, {len(NEVER_SHIP)} never-ship patterns in force")
    print("  git hooks: pre-commit and commit-msg installed, git_hooks.py check GREEN")
    print(f"  commit: {sha}" + (" (new)" if dirty else " (no change)"))
    print("  next: run the prep step, then copy its draft (clone/private/pd_draft.txt) into the personal-data file" if has_pd else
          "  next: personal-data file is none (real_people false); run the prep step")
    return 0


if __name__ == "__main__":
    sys.exit(main())
