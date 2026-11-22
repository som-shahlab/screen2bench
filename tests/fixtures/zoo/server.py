"""Referral Desk: the bench-clone defect zoo (stdlib only, environment contract v1).

    python3 server.py --port 8765 --defects ""            # clean
    python3 server.py --port 8765 --defects dead_button,nan_date

Planted defects are switched on only when named. In app/*.js and app/*.css a defect lives between
`/*D:name*/ ... /*/D*/` (in index.html: `<!--D:name--> ... <!--/D-->`); blocks for disabled defects are
stripped before serving, so the clean build never ships the defective code. See DEFECTS.md.
"""
from __future__ import annotations

import argparse
import copy
import datetime as _dt
import json
import os
import random
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

APP = Path(__file__).resolve().parent / "app"
DEFECTS = {
    "dead_button", "toast_stub", "occluded", "tiny_target", "url_only", "prefill_param", "reset_satisfied",
    "nan_date", "console_error", "wallclock", "seed_leak", "dup_ids", "invented_page", "fidelity_shift",
    "off_path_cancel", "native_select",
}
NAMES = ["Avery Lin", "Blake Moreno", "Casey Novak", "Devon Price", "Emery Quinn", "Finley Reyes",
         "Harper Stone", "Jordan Vale", "Kai Whitlock", "Logan Yates", "Morgan Ash", "Parker Dunn"]
INSURERS = ["Payer A Commercial", "Payer A Medicaid", "Payer B Medicare", "Payer B PPO"]
DEFAULT_TODAY = "2026-01-15"
ASSETS = {"app.js": "application/javascript", "app.css": "text/css"}
_BLOCK_JS = re.compile(r"/\*D:([a-z_]+)\*/(.*?)/\*/D\*/", re.S)
_BLOCK_HTML = re.compile(r"<!--D:([a-z_]+)-->(.*?)<!--/D-->", re.S)


def strip_defects(text: str, enabled: set[str]) -> str:
    keep = lambda m: m.group(2) if m.group(1) in enabled else ""  # noqa: E731
    return _BLOCK_HTML.sub(keep, _BLOCK_JS.sub(keep, text))


def seeded_state(seed: int, today: str) -> dict:
    rng = random.Random(seed)
    patients = rng.sample(NAMES, 4)
    faxes = rng.sample(range(100), 4)
    referrals = []
    for i in range(4):
        received = _dt.date(2026, 1, 1) + _dt.timedelta(days=rng.randint(0, 13))
        referrals.append({
            "id": f"R{i + 1}",
            "patient": patients[i],
            "insurance": rng.choice(INSURERS),
            "fax_on_file": f"555-01{faxes[i]:02d}",
            "received": received.isoformat(),
            "status": "reviewed" if i == 3 else "pending",
            "sent_to": None,
            "cover_note": None,
            "notes": [],
        })
    return {"app": "referral-desk", "seed": seed, "today": today, "referrals": referrals,
            "fax_log": [], "ui": {"density": "comfortable"}}


class Store:
    def __init__(self, defects: set[str]):
        self.defects = defects
        self.lock = threading.Lock()
        self.today = DEFAULT_TODAY
        self.state = seeded_state(0, self.today)

    def reset(self, seed: int) -> None:
        with self.lock:
            new = seeded_state(seed, self.today)
            if "seed_leak" in self.defects:
                old = {r["id"]: r for r in self.state["referrals"]}
                for r in new["referrals"]:
                    if r["id"] in old:
                        for k in ("status", "sent_to", "cover_note", "notes"):
                            r[k] = old[r["id"]][k]
                new["fax_log"] = self.state["fax_log"]
            if "reset_satisfied" in self.defects:
                r2 = new["referrals"][1]
                r2["status"], r2["sent_to"] = "sent", r2["fax_on_file"]
            if "wallclock" in self.defects:
                new["generated_at"] = time.time()
            self.state = new

    def clock(self, iso: str) -> None:
        day = _dt.date.fromisoformat(iso[:10]).isoformat()
        with self.lock:
            self.today = day
            self.state["today"] = day

    def snapshot(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.state)

    def act(self, body: dict) -> dict:
        t = body.get("type")
        with self.lock:
            st = self.state
            if t == "set_density":
                if body.get("density") not in ("comfortable", "compact"):
                    raise ValueError("density must be comfortable or compact")
                st["ui"]["density"] = body["density"]
                return copy.deepcopy(st)
            ref = next((r for r in st["referrals"] if r["id"] == body.get("id")), None)
            if ref is None:
                raise ValueError(f"unknown referral {body.get('id')!r}")
            if t == "send_fax":
                fax = str(body.get("fax") or "").strip()
                if not fax:
                    raise ValueError("fax number is required")
                note = str(body.get("cover_note") or "")
                ref.update(status="sent", sent_to=fax, cover_note=note)
                st["fax_log"].append({"id": ref["id"], "to": fax, "cover_note": note, "date": st["today"]})
            elif t == "add_note":
                text = str(body.get("text") or "").strip()
                if not text:
                    raise ValueError("note text is required")
                ref["notes"].append(text)
            else:
                raise ValueError(f"unknown action type {t!r}")
            return copy.deepcopy(st)


def make_handler(store: Store):
    enabled = store.defects

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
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

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("body must be a JSON object")
            return data

        def do_GET(self):  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/__bench/health":
                return self._json({"contract": "1", "sha": os.environ.get("BUILD_SHA", "zoo"), "app": "referral-desk",
                                   "defects": sorted(enabled)})
            if path in ("/__bench/state", "/api/state"):
                return self._json(store.snapshot())
            if path.startswith("/assets/") and path[8:] in ASSETS:
                text = strip_defects((APP / path[8:]).read_text(), enabled)
                return self._send(200, text.encode(), ASSETS[path[8:]] + "; charset=utf-8")
            if path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if path.startswith(("/__bench/", "/api/", "/assets/")):
                return self._json({"error": "not found"}, 404)
            html = strip_defects((APP / "index.html").read_text(), enabled)
            return self._send(200, html.encode(), "text/html; charset=utf-8")

        def do_POST(self):  # noqa: N802
            path = urlsplit(self.path).path
            try:
                body = self._body()
                if path == "/__bench/reset":
                    store.reset(int(body.get("seed", 0)))
                    return self._json({"ok": True})
                if path == "/__bench/clock":
                    store.clock(str(body["iso"]))
                    return self._json({"ok": True})
                if path == "/api/act":
                    return self._json(store.act(body))
            except (ValueError, KeyError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
            return self._json({"error": "not found"}, 404)

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--defects", default="", help="comma-separated defect names; empty = clean")
    a = ap.parse_args()
    defects = {d.strip() for d in a.defects.split(",") if d.strip()}
    unknown = defects - DEFECTS
    if unknown:
        ap.error(f"unknown defects: {', '.join(sorted(unknown))}; known: {', '.join(sorted(DEFECTS))}")
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(Store(defects)))
    print(f"referral-desk on http://{a.host}:{a.port} defects={sorted(defects) or 'none'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
