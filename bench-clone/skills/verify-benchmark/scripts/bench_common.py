"""Shared helpers for the verify-benchmark scripts: project config, environment contract client, eval scoring,
and the RESULT line every script ends with. Standard library only, except `jmespath` for evals.

Project layout (inside the user's clone project, found by walking up to a `clone/config.json`):
  clone/config.json      {"base_url": "http://127.0.0.1:3012", "viewport": [1280, 720], "zoom": 1.0,
                          "min_target_px": 16, "clock": "2026-01-15T09:00:00Z", "routes": ["/", ...],
                          "source_globs": ["app/**/*.js"], "personal_data_file": "clone/personal_data.txt",
                          "task_source": "inputs/tasks"   (port/hybrid: the input task JSONs; see task_modes)}
  clone/tasks/<id>.json  {"id", "goal", "start": "/path", "seed": 7, "max_steps": 20,
                          "origin": "port" | "create", "evals": [...], "golden": [step, ...]}
  clone/evidence/        every script writes its full log here

Evals use one JSON shape, so ported tasks keep their evals byte-identical:
  {"type": "jmespath", "query": "...", "expected_value": X}   or   {"type": "jmespath", "query": "...", "contains_value": X}
  (queries may also call lower(s) and norm(s): lower-case, whitespace collapsed; for text an agent types)
  {"type": "llm_judge", ...}  is reported as skipped (no rubric model here) and left out of the score's denominator.
Golden steps: {"click": "<accessible name>", "role": "button", "nth": 0} | {"fill": "<field name>", "text": "..."}
  | {"key": "Enter"} | {"select": "<native select name>", "option": "..."}

Environment contract v1 (the app must serve these):
  GET /__bench/health -> {"contract": "1", "sha": ...}     GET /__bench/state -> whole app state (what evals read)
  (health "demo": true marks a stateless demo server whose state lives in the client; every verifier refuses it)
  POST /__bench/reset {"seed": int, "task_id": str|null}   POST /__bench/clock {"iso": "..."}
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# python.org builds of Python ship without the system CA store, so every HTTPS probe (public demo, live de-id scan)
# failed certificate verification unless the caller exported SSL_CERT_FILE. OpenSSL reads it when a context is made.
if not os.environ.get("SSL_CERT_FILE"):
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    except ImportError:
        pass

DEFAULT_CLOCK = "2026-01-15T09:00:00Z"
DEFAULTS = {"viewport": [1280, 720], "zoom": 1.0, "min_target_px": 16, "clock": DEFAULT_CLOCK, "routes": ["/"],
            "source_globs": [], "agent_actions": []}
# Actions beyond click/double_click/right_click/type/key/scroll/done that a clone offers its agents (config
# "agent_actions"); a golden step may use one only if the agent is given it.
EXTRA_ACTIONS = ("hover", "drag")


# JS: factor from getBoundingClientRect() units to screen (viewport) px for a page with CSS zoom `z` (config "zoom").
# Chromium < 128 reports rects in unzoomed layout px; Chromium >= 128 (standardized CSS zoom) reports them already
# zoomed. elementFromPoint and mouse clicks use screen px in both. html's rect/offsetWidth ratio says which one runs.
RECT_SCALE_JS = "(z => { const h = document.documentElement, w = h.offsetWidth, r = h.getBoundingClientRect().width;" \
                " return w && r ? z * w / r : z; })"


class BenchError(Exception):
    pass


# ---------------------------------------------------------------- project
def find_root(start: Path | None = None) -> Path:
    p = (start or Path.cwd()).resolve()
    for d in (p, *p.parents):
        if (d / "clone" / "config.json").exists():
            return d
    raise BenchError("no clone/config.json in this directory or its parents (see build-environment skill, step 1)")


def _git(root: Path, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


_FULL_LOCK: list[int] = []   # the held descriptor: the lock lives until this process exits
# a full check waits for another one as long as that one's process lives, printing a line every
# FULL_CHECK_LOCK_NOTE_S; past FULL_CHECK_LOCK_WAIT_S (BENCH_FULL_CHECK_LOCK_TIMEOUT) the holder is taken as stuck
FULL_CHECK_LOCK_WAIT_S = 1800.0
FULL_CHECK_LOCK_NOTE_S = 60.0


def _lock_holder(fd: int) -> tuple[int | None, str]:
    """(pid, HH:MM it started) written in the lock file; (None, '?') when unreadable or not written yet."""
    try:
        held = os.pread(fd, 200, 0).decode(errors="replace").split()
        return int(held[0]), time.strftime("%H:%M", time.localtime(float(held[1])))
    except (OSError, ValueError, OverflowError, IndexError):
        return None, "?"


def _alive(pid: int | None) -> bool:
    if pid is None:
        return True   # not written yet: the holder has just taken it
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def full_check_lock(root: Path, name: str) -> bool:
    """Full task checks of one repo run one at a time (several units starting full replays at once overrun the
    laptop). Holds an exclusive flock on <git common dir>/bench-full-check.lock until this process exits, with its pid
    and start time written in it; when another full check holds it, prints that this one is waiting and waits while
    the holder's process lives, with a line every FULL_CHECK_LOCK_NOTE_S. A lock whose holder pid has ended (a child
    of the dead check kept the file locked) is taken over: the file is replaced. Past FULL_CHECK_LOCK_WAIT_S of
    waiting it prints a RESULT: ERROR telling what to do and exits 2. True when it waited.
    A child of a full check that holds it (BENCH_FULL_CHECK_LOCKED), a project outside git and any check past the
    finish clock (holds.past_finish: the close-out's foreground check runs under a 600 s cap) take no lock."""
    if os.environ.get("BENCH_FULL_CHECK_LOCKED") or _FULL_LOCK:
        return False
    try:   # past the finish clock the close-out never waits on another check
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hooks"))
        import holds  # noqa: PLC0415
        if holds.past_finish(Path(root)):
            print(f"{name}: past the finish clock, so it takes no lock and runs now, beside any other full check",
                  flush=True)
            return False
    except Exception:  # noqa: BLE001 - no clock read: take the lock as before
        pass
    common = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return False
    import fcntl
    path = Path(common) / "bench-full-check.lock"
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return False
    try:
        wait_s = float(os.environ.get("BENCH_FULL_CHECK_LOCK_TIMEOUT") or FULL_CHECK_LOCK_WAIT_S)
    except ValueError:
        wait_s = FULL_CHECK_LOCK_WAIT_S
    waited, start = False, time.monotonic()
    note = start + FULL_CHECK_LOCK_NOTE_S
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            pid, hhmm = _lock_holder(fd)
            if not _alive(pid):
                print(f"{name}: the full task check that held the lock (pid {pid}, started {hhmm}) has ended; this "
                      "one takes the lock over", flush=True)
                try:   # replace the file unless another waiter already did, then try again on the new one
                    if os.fstat(fd).st_ino == os.stat(path).st_ino:
                        path.unlink()
                except OSError:
                    pass
                os.close(fd)
                try:
                    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
                except OSError:
                    return waited
                continue
            now = time.monotonic()
            if not waited:
                print(f"{name}: waiting: another full task check of this repo is running (pid {pid}, started {hhmm}, "
                      f"lock {path}); this one runs when it ends", flush=True)
                waited = True
            elif now >= note:
                print(f"{name}: still waiting for the full task check pid {pid} (started {hhmm}): "
                      f"{int(now - start)} s so far", flush=True)
                note = now + FULL_CHECK_LOCK_NOTE_S
            if now - start >= wait_s:
                print(f"RESULT: ERROR the full task check pid {pid} (started {hhmm}) still holds the lock after "
                      f"{int(wait_s // 60) or 1} min of waiting. If it is stuck, stop it (kill {pid}); otherwise let it "
                      "finish. Then run this check again", flush=True)
                os.close(fd)
                sys.exit(2)
            time.sleep(0.5)
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, f"{os.getpid()} {time.time():.0f}\n".encode(), 0)
    except OSError:
        pass
    _FULL_LOCK.append(fd)
    os.environ["BENCH_FULL_CHECK_LOCKED"] = "1"
    return waited


# A change to these never changes what a task's golden replay does (a task's own file is judged by its mtime), so
# they never make a build line dirty or a task check stale: notes, logs, evidence and drafts are edited all through a
# build, and counting them kept every check of one build stale (no task ever parked).
NOT_APP = ("clone/tasks/", "clone/evidence/", "clone/private/", "clone/trace/")
NOT_APP_SUFFIX = (".md", ".log", ".out")
DIRTY_NOTE = " (uncommitted changes: commit before citing this log)"
# The one build line a check log names when it tested a build, and its one reader (build_hold._task_fresh).
BUILD_RE = re.compile(r"(?m)^build: ([0-9a-f]{7,40})(\S*)(.*)$")


def wf_key(w) -> str:
    """A task's `workflow` as a comparable key (case, spacing and the wf- prefix aside); '' for none."""
    # the recording's file stem ("S2_workflow_1") names the same workflow as its key ("wf-s2-workflow-1"): c14 leads
    # wrote the stem, and a key-only match read their tasks as naming no recorded workflow
    return "-".join(str(w or "").strip().casefold().replace("_", " ").replace("-", " ").split()).removeprefix("wf-")


def build_snapshot(root: Path) -> tuple[str, tuple] | None:
    """(HEAD, app files that differ from it) now; None when git cannot tell. check_tasks takes one before its replays
    and one at log time: a commit or an app edit in between means the log cannot name either build as clean."""
    if not _git(root, "ls-files", "--", "clone/config.json"):
        return None
    head = _git(root, "rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        return None
    changed = app_changed(root, head)
    return None if changed is None else (head, tuple(sorted(changed)))


def app_changed(root: Path, sha: str) -> list[str] | None:
    """App files (NOT_APP and notes aside) that differ between commit `sha` and the working tree; None when git
    cannot tell."""
    if not re.fullmatch(r"[0-9a-f]{7,40}", str(sha or "")):   # a commit id, never an option-shaped value
        return None
    try:
        r = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "--end-of-options", sha, "--", "."],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return [f for f in r.stdout.splitlines() if f and not f.startswith(NOT_APP) and not f.endswith(NOT_APP_SUFFIX)]


def blob_hash(data: bytes) -> str:
    """git's blob id of these raw bytes (what `git hash-object --no-filters` prints; plain `git hash-object` differs
    for a CRLF file under core.autocrlf or an eol attribute), computed here with no git process: check_tasks logs it
    per task file it read, and the hooks hash the raw file now the same way and compare."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def clean_build(text: str) -> str | None:
    """The sha of the clean build a check log names (a `build: <sha>` line with nothing after it), else None."""
    b = BUILD_RE.search(text or "")
    return b.group(1) if b and not b.group(2) and not b.group(3).strip() else None


def build_note(root: Path, health: dict | None) -> str:
    """The log line naming the build a check tested; a WARN when the server names none or serves another commit.
    Dirty means an app file differs from HEAD (app_changed): a note or evidence edit never makes it dirty."""
    sha = str((health or {}).get("sha") or "").strip()
    # git only speaks for this project if its config is tracked there (an exported tree under clone/evidence is not)
    tracked = bool(_git(root, "ls-files", "--", "clone/config.json"))
    head = _git(root, "rev-parse", "HEAD") if tracked else ""
    if not sha or sha == "dev":
        return (f"WARN build: the server reports no build sha ({sha or 'none'}), so this log names no build; start it "
                "with BUILD_SHA=$(git rev-parse HEAD) or from the app template, which reads git itself")
    base = sha.split("+")[0]
    if head and not (len(base) >= 7 and head.startswith(base)):
        return (f"WARN build: the server serves {sha} but the project HEAD is {head[:12]}: restart the server on HEAD, "
                "or this log tests a different build")
    if not tracked:   # no git to ask: the server's own mark is all there is
        return f"build: {base}" + (DIRTY_NOTE if "+" in sha else "")
    # the server's "+dirty" mark counts any tracked change at its start (a STATUS.md edit too): the app files decide
    changed = app_changed(root, head)
    return f"build: {base}" + (DIRTY_NOTE if changed is None or changed else "")


def tree_build_note(root: Path, start: tuple[str, tuple] | None = None) -> str | None:
    """The build line for a check whose every replay ran on servers started from the working tree: HEAD, dirty when
    an app file differs from it. With `start` (build_snapshot before the replays): when HEAD moved or the app diff
    changed during the check, `build: <start HEAD>` with the dirty note (the replays never ran on the later commit).
    None when git cannot name HEAD."""
    now = build_snapshot(root)
    if now is None:
        return None
    if start is not None and start != now:
        return f"build: {start[0][:12]}" + DIRTY_NOTE
    return f"build: {now[0][:12]}" + (DIRTY_NOTE if now[1] else "")


def load_config(root: Path) -> dict:
    cfg = {**DEFAULTS, **json.loads((root / "clone" / "config.json").read_text())}
    if not cfg.get("base_url"):
        raise BenchError("clone/config.json has no base_url")
    return cfg


def real_people(root: Path, cfg: dict) -> tuple[bool, str | None]:
    """config "real_people" as the intake bound it: its value in the first commit that holds clone/config.json (the
    working tree's outside git; unset means true), plus a RED when a later commit or the working tree changes it."""
    seen = []
    for sha in _git(root, "log", "--reverse", "--format=%H", "--", "clone/config.json").split():
        try:
            seen.append((f"commit {sha[:12]}", json.loads(_git(root, "show", f"{sha}:clone/config.json"))))
        except ValueError:
            continue
    seen.append(("the working tree", cfg))
    get = lambda c: c.get("real_people", True) if isinstance(c, dict) else True  # noqa: E731
    bound = get(seen[0][1])
    if bound not in (True, False):
        return True, f"config.real_people is {bound!r} in {seen[0][0]}: it must be true or false"
    for where, c in seen[1:]:
        if get(c) is not bound:
            return bound, (f"config.real_people is {str(bound).lower()} at intake ({seen[0][0]}) but {where} has "
                           f"{json.dumps(get(c))}: the intake answer is binding; restore it")
    return bound, None


def load_tasks(root: Path, only: list[str] | None = None) -> list[dict]:
    tasks = [json.loads(p.read_text()) for p in sorted((root / "clone" / "tasks").glob("*.json"))]
    if only:
        missing = set(only) - {t["id"] for t in tasks}
        if missing:
            raise BenchError(f"unknown task id(s): {sorted(missing)}")
        tasks = [t for t in tasks if t["id"] in only]
    return tasks


def task_modes(root: Path, cfg: dict, tasks: list[dict]) -> dict[str, tuple[bool, str]]:
    """{task id: (port, note)}, inferred from the inputs, never from a declaration: a task is ported only when the
    input task file with its id under config `task_source` (a directory of task JSONs, searched recursively) has
    evals and they equal the clone task's. Anything else is authored (create rules): goals given with evals the build
    wrote are the build's own evals, whatever `origin` or the config `mode` says. note says why."""
    src = cfg.get("task_source")
    index: dict[str, tuple[Path, dict]] = {}
    d = (Path(src) if Path(src).is_absolute() else root / src) if src else None
    for f in sorted(d.rglob("*.json")) if d and d.is_dir() else []:
        try:
            j = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(j, dict) and isinstance(j.get("id"), str):
            index.setdefault(j["id"], (f, j))
    out = {}
    for t in tasks:
        declared = t.get("origin") == "port" or cfg.get("mode") == "port"
        f, j = index.get(t["id"], (None, {}))
        if j.get("evals") and j["evals"] == t.get("evals"):
            out[t["id"]] = (True, f"port: evals equal to input {f.name}")
            continue
        why = ("no task_source in clone/config.json" if not src else f"no input task with this id under {src}"
               if f is None else f"no input evals in {f.name}" if not j.get("evals") else f"evals differ from {f.name}")
        out[t["id"]] = (False, f"mode declared port, inferred authored: {why}" if declared else "")
    return out


def task_clock(cfg: dict, task: dict | None = None) -> str:
    return (task or {}).get("clock") or cfg.get("clock") or DEFAULT_CLOCK


# ---------------------------------------------------------------- contract client
class Env:
    def __init__(self, base_url: str, timeout: float = 10):
        self.base, self.timeout = base_url.rstrip("/"), timeout

    def _call(self, method: str, path: str, body: dict | None = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"X-Bench": "1", **({"Content-Type": "application/json"} if data else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read() or b"null")
        except (urllib.error.URLError, OSError) as e:
            raise BenchError(f"{method} {self.base}{path} failed: {e}") from e

    def health(self) -> dict:
        h = self._call("GET", "/__bench/health")
        if isinstance(h, dict) and h.get("demo") is True:  # /__bench/state there is the default state: every eval reads 0
            raise BenchError(f"{self.base} is a stateless demo server (health demo: true); run verifiers against a "
                             "stateful (non-demo) server")
        return h

    def state(self) -> dict:
        return self._call("GET", "/__bench/state")

    def reset(self, seed: int, task_id: str | None = None) -> None:
        r = self._call("POST", "/__bench/reset", {"seed": int(seed), "task_id": task_id})
        if not (isinstance(r, dict) and r.get("ok")):
            raise BenchError(f"reset returned {r!r}, expected {{\"ok\": true}}")

    def clock(self, iso: str) -> None:
        self._call("POST", "/__bench/clock", {"iso": iso})

    def start(self, seed: int, task_id: str | None, clock: str) -> None:
        """How every episode, golden walk and check begins: clock, reset, clock (works whether the app seeds
        from the clock or its reset restores a clock)."""
        self.clock(clock)
        self.reset(seed, task_id)
        self.clock(clock)


def state_hash(state: Any) -> str:
    return hashlib.sha256(json.dumps(state, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def diff_keys(a: Any, b: Any, prefix: str = "", out: list | None = None, limit: int = 8) -> list[str]:
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            diff_keys(a.get(k), b.get(k), f"{prefix}.{k}" if prefix else str(k), out, limit)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            diff_keys(x, y, f"{prefix}[{i}]", out, limit)
    elif a != b:
        out.append(prefix or "<root>")
    return out


# ---------------------------------------------------------------- evals
_JP_OPTIONS = None


def _jp_options():
    """jmespath plus two string functions for typed text an agent may enter in any case or spacing:
    lower(s) and norm(s) (lower-case, runs of whitespace as one space, trimmed). An eval compares a typed value as
    `norm(body)` with a normalised expected value; exact comparison stays the default where case matters."""
    global _JP_OPTIONS
    if _JP_OPTIONS is None:
        import jmespath
        from jmespath import functions

        class _Fns(functions.Functions):
            @functions.signature({"types": ["string"]})
            def _func_lower(self, s):
                return s.lower()

            @functions.signature({"types": ["string"]})
            def _func_norm(self, s):
                return " ".join(s.lower().split())

        _JP_OPTIONS = jmespath.Options(custom_functions=_Fns())
    return _JP_OPTIONS


def _search(query: str, state: Any) -> Any:
    import jmespath
    try:
        return jmespath.search(query, state, options=_jp_options())
    except Exception:  # noqa: BLE001 — a missing or ill-typed path is None, never a crash
        return None


def values_match(actual: Any, expected: Any) -> bool:
    if actual is None or expected is None:
        return actual is None and expected is None
    if isinstance(expected, bool):
        if isinstance(actual, bool):
            return actual == expected
        return isinstance(actual, str) and actual.lower() == ("true" if expected else "false")
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)) and not isinstance(actual, bool):
        return abs(actual - expected) < 1e-9
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(values_match(a, e) for a, e in zip(actual, expected))
    if isinstance(expected, dict) and isinstance(actual, dict):
        return set(expected) == set(actual) and all(values_match(actual[k], v) for k, v in expected.items())
    return actual == expected


def evaluate(task: dict, state: dict) -> dict:
    """{"score": passed points / scored points (each eval's "points", default 1) or None, "evals": [{"i", "ok" (None = skipped), "got", "expect", "desc"}]}"""
    rows = []
    for i, e in enumerate(task.get("evals") or []):
        desc = e.get("description") or e.get("query") or e.get("type")
        if e.get("type") != "jmespath":
            rows.append({"i": i, "ok": None, "got": None, "expect": None, "desc": f"skipped ({e.get('type')}): {desc}"})
            continue
        got = _search(e.get("query", ""), state)
        if "expected_value" in e:
            ok, expect = values_match(got, e["expected_value"]), e["expected_value"]
        elif "contains_value" in e:
            expect = e["contains_value"]
            try:
                ok = got is not None and expect in got
            except TypeError:
                ok = False
        else:
            ok, expect = False, None
        rows.append({"i": i, "ok": bool(ok), "got": got, "expect": expect, "desc": desc})
    pts = [float(e.get("points", 1)) for e in task.get("evals") or []]  # evals are weighted by points
    scored = [(r, pts[r["i"]]) for r in rows if r["ok"] is not None]
    total = sum(w for _, w in scored)
    score = sum(w for r, w in scored if r["ok"]) / total if total else None
    return {"score": score, "evals": rows}


# ---------------------------------------------------------------- output
class Log:
    """Prints and keeps every line; finish() writes clone/evidence/<name>-<utc>.log and the RESULT line."""

    def __init__(self, root: Path, name: str):
        self.root, self.name, self.lines = root, name, []

    def __call__(self, msg: str = "") -> None:
        print(msg, flush=True)
        self.lines.append(msg)

    def finish(self, red: list[str], green_summary: str) -> int:
        for r in red:
            self(f"RED {r}")
        result = f"RESULT: RED — {len(red)} problem(s); first: {red[0][:200]}" if red else f"RESULT: GREEN — {green_summary}"
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = self.root / "clone" / "evidence" / f"{self.name}-{stamp}-{os.getpid()}.log"  # pid: parallel runs
        out.parent.mkdir(parents=True, exist_ok=True)
        self.lines.append(result)  # kept with the lines: a reused run (same_run) replays it verbatim
        out.write_text("\n".join(self.lines) + "\n")
        print(result)
        print(f"log: {out.relative_to(self.root)}")
        return 1 if red else 0


def die(msg: str) -> None:
    print(f"RESULT: ERROR — {msg}")
    sys.exit(2)
