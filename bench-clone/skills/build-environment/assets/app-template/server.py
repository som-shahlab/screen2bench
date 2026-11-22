"""Static-stack clone server (stdlib only) implementing bench-clone environment contract v1.

    python3 server.py --port 3012

Contract: GET /__bench/health, GET /__bench/state (header X-Bench: 1), POST /__bench/reset {"task_id", "seed"},
POST /__bench/clock {"iso"}. The UI reads GET /api/state and mutates through POST /api/act {type, ...}.
Screens are app/screens/<id>.js (+ optional .css) and their actions actions/<id>.py: one file each, found
automatically, so screen builders never edit this file. Seeded data for every screen lives in seeded_state().
Rules: state lives here, never in the browser; reset is a pure function of the seed; time comes only from the clock.
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import datetime as _dt
import json
import os
import random
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

APP = Path(__file__).resolve().parent / "app"
APP_NAME = "my-clone"          # TODO: your app name


def _git_sha() -> str:
    """HEAD of the project (+dirty with uncommitted changes), read once at startup; "dev" outside git."""
    here = str(Path(__file__).resolve().parent)
    def run(*args):
        return subprocess.run(["git", "-C", here, *args], capture_output=True, text=True, timeout=10).stdout.strip()

    try:
        if not run("ls-files", "--", Path(__file__).name):  # not tracked here (an exported tree): git is not ours
            return "dev"
        sha = run("rev-parse", "HEAD")
        dirty = run("status", "--porcelain", "--untracked-files=no", "--", ".")
        return (sha + ("+dirty" if dirty else "")) if sha else "dev"
    except (OSError, subprocess.SubprocessError):
        return "dev"


BUILD_SHA = os.environ.get("BUILD_SHA") or _git_sha()  # every check log names the build it tested
DEFAULT_TODAY = "2026-01-15"
TYPES = {".js": "application/javascript", ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml",
         ".woff2": "font/woff2", ".json": "application/json"}
NAMES = ["Avery Lin", "Blake Moreno", "Casey Novak", "Devon Price", "Emery Quinn", "Finley Reyes"]  # synthetic only


def load_actions() -> dict:
    """Every actions/<screen>.py's ACTIONS, merged; read at startup, so restart the server after adding one."""
    out = {}
    for f in sorted((Path(__file__).resolve().parent / "actions").glob("*.py")):
        spec = importlib.util.spec_from_file_location(f"actions_{f.stem}", f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        clash = set(out) & set(mod.ACTIONS)
        if clash:
            raise SystemExit(f"action type(s) {sorted(clash)} defined twice (second in {f.name})")
        out.update(mod.ACTIONS)
    return out


ACTIONS = load_actions()


RESERVED = {"app", "seed", "today"}   # state keys the server sets on every reset
SEED_FILE = Path(__file__).resolve().parent / "data" / "seed.json"  # the seed's records (formats.md, data/seed.json)


def seeded_state(seed: int, today: str) -> dict:
    """The whole initial state: data/seed.json's top-level keys, read on every reset. Use only `rng` for variation:
    never time, never unseeded random. The inline sample stands in until data/seed.json exists."""
    rng = random.Random(seed)
    if SEED_FILE.is_file():
        try:
            records = json.loads(SEED_FILE.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ValueError(f"data/seed.json is not valid JSON ({e}): fix that file, the server cannot reset") from None
        if not isinstance(records, dict):
            raise ValueError(f"data/seed.json holds a JSON {type(records).__name__}: it must hold one JSON object, "
                             "whose top-level keys become the state (e.g. {\"patients\": [...]})")
        taken = sorted(k for k in set(records) & RESERVED if isinstance(records[k], (list, dict)))
        if taken:   # a record set under a key the server sets would vanish without a word; a scalar there is replaced
            raise ValueError(f"data/seed.json holds records under top-level key(s) {taken}, which the server sets "
                             "itself: rename them")
    else:
        records = {"items": [{"id": f"I{i + 1}", "name": n, "status": "open"}
                             for i, n in enumerate(rng.sample(NAMES, 3))]}
    return {**records, "app": APP_NAME, "seed": seed, "today": today}



def public(o):
    """The state without eval-only keys (any key starting with "_", at any depth): what the page may see."""
    if isinstance(o, dict):
        return {k: public(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, list):
        return [public(v) for v in o]
    return o

class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.today = DEFAULT_TODAY
        self.state = seeded_state(0, self.today)

    def reset(self, seed: int) -> None:
        with self.lock:
            self.state = seeded_state(seed, self.today)

    def clock(self, iso: str) -> None:
        day = _dt.date.fromisoformat(iso[:10]).isoformat()
        with self.lock:
            self.today = self.state["today"] = day

    def snapshot(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.state)

    def act(self, body: dict) -> dict:
        with self.lock:
            if body.get("type") == "view":  # kept for apps built before 0.53.2; the template posts no view (app.js)
                route = body.get("route")
                if not isinstance(route, str) or not route.startswith("/"):
                    raise ValueError(f"bad view route {route!r}")
                self.state.setdefault("signals", {}).setdefault("viewed", {})[route] = True
                return copy.deepcopy(self.state)
            fn = ACTIONS.get(body.get("type"))
            if fn is None:
                raise ValueError(f"unknown action type {body.get('type')!r}")
            fn(self.state, body)
            return copy.deepcopy(self.state)


def make_handler(store: Store):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj, sort_keys=True).encode(), "application/json")

        def do_GET(self):  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/__bench/health":
                return self._json({"contract": "1", "sha": BUILD_SHA, "app": APP_NAME})
            if path == "/__bench/state":
                # the checks' view, whole. Only a request with the X-Bench header gets it: an agent's browser cannot
                # set a header by typing a URL, so it cannot read what grades it (a required-documents list, the
                # correct choice) at this address
                if self.headers.get("X-Bench") != "1":
                    return self._json({"error": "not found"}, 404)
                return self._json(store.snapshot())
            if path == "/api/state":  # the UI's view: keys starting with "_" (check-only facts) never reach the page
                return self._json(public(store.snapshot()))
            if path == "/assets/screens.json":  # every app/screens/*.js, so adding a screen edits no shared file
                return self._json([{"id": p.stem, "css": p.with_suffix(".css").exists()}
                                   for p in sorted((APP / "screens").glob("*.js"))])
            if path.startswith("/assets/"):
                f = (APP / path[8:]).resolve()
                if APP in f.parents and f.is_file() and f.suffix in TYPES:
                    return self._send(200, f.read_bytes(), TYPES[f.suffix])
            if path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if path.startswith(("/__bench/", "/api/", "/assets/")):
                return self._json({"error": "not found"}, 404)
            return self._send(200, (APP / "index.html").read_bytes(), "text/html; charset=utf-8")  # SPA fallback

        def do_POST(self):  # noqa: N802
            path = urlsplit(self.path).path
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if path == "/__bench/reset":
                    store.reset(int(body.get("seed", 0)))
                    return self._json({"ok": True})
                if path == "/__bench/clock":
                    store.clock(str(body["iso"]))
                    return self._json({"ok": True})
                if path == "/api/act":  # the page's view, like /api/state: check-only keys never reach it
                    return self._json(public(store.act(body)))
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                return self._json({"error": str(e)}, 400)
            return self._json({"error": "not found"}, 404)

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=3012)
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(Store()))
    print(f"{APP_NAME} on http://{a.host}:{a.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
