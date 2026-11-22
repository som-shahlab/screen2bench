"""Run ONE agent episode against the clone and write its trajectory.

usage: python3 run_episode.py TASK_ID --model SLUG --arm ARM [--rep N] [--base-url URL] [--max-tokens N]
                              [--step-timeout S] [--allow-unverified]
  --model scripted:golden  replays the task's golden steps as screen-coordinate actions (harness check: must score 1.0)
  --model scripted:noop    does nothing, then done() (must score 0 unless the reset state already satisfies the evals)
  --model <slug>           OpenAI-compatible chat completions at $OPENAI_BASE_URL (default https://openrouter.ai/api/v1)
                           with $OPENROUTER_API_KEY; one fresh call per step: system prompt (goal, exact screenshot size,
                           action grammar) + compact history of the last 10 actions + the screenshot as PNG.
                           Checked-build gate: refused (ERROR) unless clone/evidence/ci/<HEAD sha>.txt (ci_watch.sh)
                           starts with "RESULT: GREEN". --allow-unverified overrides; the override is written to the
                           episode log and to trajectory.json "ci_gate". scripted:* agents are never gated.
Episode: Env.start -> open the task start page (the only navigation) -> per step: screenshot, reply, act at screen
px -> stop on done()/max_steps/error -> evaluate state. Actions: click(x,y) double_click(x,y) right_click(x,y) type("text") key("Enter")
scroll(x, y, dy) [or scroll(dy): wheel at the pointer] done(); hover(x,y) and drag(x1,y1,x2,y2) are always executed but
listed in the prompt only when clone/config.json "agent_actions" names them; an unparseable reply is a noop step. Empty content +
finish_reason=length: retry once at 2x --max-tokens; empty content otherwise (provider error): retry 3x with backoff.
Writes clone/runs/<task>__<arm>__<rep>/trajectory.json + shots/NNN.png; refuses to overwrite an existing run dir.
Each step records "t" (s since start) and "model_s" (agent call latency, retries included); a task with milestones
also gets trajectory "milestones": which hold at each screenshot and at the end (milestones.py report reads it).

GREEN: the episode ran to a stop (any score; the score is printed). RED: harness failure, e.g. the server is down
(start it, check --base-url), the model API failed (key, slug, 4xx/5xx), the browser crashed, or a golden step could
not be resolved to a visible, unoccluded target of >= min_target_px (fix the app or the task's golden steps).
Fix "run dir exists" by passing a new --rep or moving the old dir away.
--replay RUN_DIR [--step N] (auditors): fresh env with the run's seed/task, re-executes its actions at the same px and
probes every click (or step N): element hit, nearest control <= 48 px, screen/state changed. Verdicts: hit-and-responded
| hit-no-response | covered | missed-target | not-interactive -> RUN_DIR/replay.json. GREEN = the replay ran.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import milestones  # noqa: E402
from bench_common import (build_note, RECT_SCALE_JS, BenchError, Env, Log, die, evaluate, find_root, load_config, load_tasks,  # noqa: E402
                          state_hash, task_clock)

ACTIONS = ("click", "double_click", "right_click", "type", "key", "scroll", "done", "hover", "drag")
CLICKS = ("click", "double_click", "right_click")
POINTS = CLICKS + ("hover",)  # one (x, y)
SELECT_ALL = "Meta+a" if sys.platform == "darwin" else "Control+a"
FIELD_ROLES = ("textbox", "combobox", "searchbox", "spinbutton")
PROBE = """(el, zoom) => { const s = """ + RECT_SCALE_JS + """(zoom), b = el.getBoundingClientRect();
  const r = {left: b.left * s, top: b.top * s, width: b.width * s, height: b.height * s}, cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  const hit = document.elementFromPoint(cx, cy);
  const ok = !!hit && (hit === el || el.contains(hit) || hit.control === el || (el.labels && [...el.labels].includes(hit)));
  return {x: r.left, y: r.top, w: r.width, h: r.height, ok, hit: hit ? hit.outerHTML.slice(0, 80) : '<nothing>',
          filled: (el.value || '').length > 0, focused: document.activeElement === el, native: el.tagName === 'SELECT'}; }"""


CTL = ("a,button,input,select,textarea,summary,label,[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],"
       "[role=radio],[role=option],[role=combobox],[onclick],[tabindex]:not([tabindex='-1'])")
HIT = """([x, y, r, sel, zoom]) => { const s = """ + RECT_SCALE_JS + """(zoom), d = n => n && {tag: n.tagName.toLowerCase(), role: n.getAttribute('role') || '',
    name: (n.getAttribute('aria-label') || (n.labels && n.labels[0] && n.labels[0].innerText) || n.innerText || n.value || n.placeholder || '').trim().replace(/\\s+/g, ' ').slice(0, 60)};
  const hit = document.elementFromPoint(x, y), ctl = hit && hit.closest(sel);
  const under = ctl ? null : document.elementsFromPoint(x, y).map(e => e.closest(sel)).find(Boolean);
  let near = null, best = r;
  if (!ctl) for (const e of document.querySelectorAll(sel)) { const q = e.getBoundingClientRect();
    const b = {left: q.left * s, right: q.right * s, top: q.top * s, bottom: q.bottom * s, width: q.width * s, height: q.height * s};
    const dd = Math.hypot(Math.max(b.left - x, 0, x - b.right), Math.max(b.top - y, 0, y - b.bottom));
    if (b.width && b.height && dd <= best) { best = dd; near = {...d(e), px: Math.round(dd)}; } }
  return {hit: d(hit), control: d(ctl), under: d(under), near}; }"""


OUTAGE_WAIT = 600  # seconds a network outage may last before the episode ends as a harness failure


class HarnessError(Exception):
    """Model API, browser or golden-resolution failure: the episode is not evidence."""


# ---------------------------------------------------------------- parsing
def parse_action(raw: str, vw: int, vh: int) -> tuple[dict | None, str, str | None]:
    """(action, thought, error). Accepts `click(x, y)`-style calls or a JSON object {"thought", "action": {...}}."""
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S)
    m = re.search(r"(?:thought|thinking)\s*:\s*(.+?)(?:\n|$)", text, re.I)
    thought = m.group(1).strip() if m else ""
    act, dec = None, json.JSONDecoder()
    for jm in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[jm.start():])
        except ValueError:
            continue
        if isinstance(obj, dict):
            thought = str(obj.get("thought") or thought)
            a = obj.get("action")
            a = a if isinstance(a, dict) else {**obj, "type": a or obj.get("type")}
            act = {"type": str(a.get("type") or "").lower(), "x": a.get("x"), "y": a.get("y"), "text": a.get("text"),
                   "key": a.get("key"), "dy": a.get("dy"), "x2": a.get("x2"), "y2": a.get("y2")}
            break
    if act is None:
        calls = list(re.finditer(r"""\b(double_click|right_click|click|hover|drag|type|key|scroll|done)\s*\(((?:"[^"]*"|'[^']*'|[^()'"])*)\)""", text))
        if not calls:
            return None, thought or text.strip()[:500], "no action in model output"
        c = calls[-1] if re.search(r"action\s*:", text, re.I) is None else next(
            (k for k in calls if k.start() > re.search(r"action\s*:", text, re.I).start()), calls[-1])
        name, args = c.group(1), c.group(2).strip()
        nums = re.findall(r"-?\d+(?:\.\d+)?", args) + [None] * 4
        act = {"type": name, "x": nums[0], "y": nums[1], "dy": nums[0], "x2": nums[2], "y2": nums[3]}
        if name == "scroll":  # scroll(dy) or scroll(x, y, dy)
            act = {"type": name, "x": nums[0], "y": nums[1], "dy": nums[2]} if nums[2] is not None else {
                "type": name, "x": None, "y": None, "dy": nums[0]}
        if name in ("type", "key"):
            s = re.match(r"""\s*(?:\w+\s*=\s*)?(["'])(.*)\1\s*$""", args, re.S)
            act["text" if name == "type" else "key"] = s.group(2) if s else args
    t, out = act["type"], {"type": act["type"]}
    if t not in ACTIONS:
        return None, thought, f"unknown action type {t!r}"
    try:
        if t in POINTS or t == "drag":
            pts = [("x", "y")] + ([("x2", "y2")] if t == "drag" else [])
            for kx, ky in pts:
                out[kx], out[ky] = int(round(float(act[kx]))), int(round(float(act[ky])))
                if not (0 <= out[kx] < vw and 0 <= out[ky] < vh):
                    return None, thought, f"({out[kx]},{out[ky]}) is outside the {vw}x{vh} screenshot"
        elif t == "scroll":
            out["dy"] = int(round(float(act["dy"])))
            if act.get("x") is not None and act.get("y") is not None:
                out["x"], out["y"] = int(round(float(act["x"]))), int(round(float(act["y"])))
                if not (0 <= out["x"] < vw and 0 <= out["y"] < vh):
                    return None, thought, f"({out['x']},{out['y']}) is outside the {vw}x{vh} screenshot"
    except (TypeError, ValueError):
        return None, thought, f"non-numeric argument in {act!r}"
    f = {"type": "text", "key": "key"}.get(t)
    if f:
        out[f] = str(act.get(f) or "")
        if not out[f]:
            return None, thought, f"{t} action without {f}"
    return out, thought, None


# ---------------------------------------------------------------- agents
def system_prompt(task: dict, vw: int, vh: int, extra: tuple | list = ()) -> str:
    """The prompt lists hover/drag only when the clone offers them (config agent_actions), so clones without them
    keep the prompt every earlier episode saw."""
    return "\n".join([
        "You operate a web application through screenshots to complete a task.",
        f"GOAL: {task['goal']}",
        f"You have at most {task['max_steps']} steps.",
        f"The screenshot is exactly {vw}x{vh} pixels; x grows right, y grows down; (0,0) is the top-left corner. "
        "Coordinates are screenshot pixels.",
        "Reply with one line `Thought: ...` then one line `Action: ...`, where the action is exactly one of:",
        "  click(x, y)   double_click(x, y)   right_click(x, y)   type(\"text\") (types into the focused field)   key(\"Enter\")",
        "  scroll(x, y, dy) (mouse wheel at x,y; dy pixels, positive = down)   done() (when the task is complete)",
    ] + (["  hover(x, y) (move the mouse there without clicking)"] if "hover" in extra else [])
      + (["  drag(x1, y1, x2, y2) (press at x1,y1, move to x2,y2, release)"] if "drag" in extra else []))


class ModelAgent:
    reasoning_effort: str | None = None

    def __init__(self, task: dict, model: str, vw: int, vh: int, max_tokens: int, timeout: float,
                 reasoning_effort: str | None = None, extra: tuple | list = ()):
        self.reasoning_effort = reasoning_effort
        self.url = os.environ.get("OPENAI_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/") + "/chat/completions"
        self.key, self.model, self.max_tokens, self.timeout = os.environ.get("OPENROUTER_API_KEY"), model, max_tokens, timeout
        self.system, self.max_steps, self.events = system_prompt(task, vw, vh, extra), task["max_steps"], []
        try:
            import ssl
            import certifi
            self.ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            self.ctx = None

    def _post(self, body: dict, step: int = -1) -> dict:
        # A transport failure (read timeout, connection error, HTTP 429/5xx) is retried 3x with backoff before it ends
        # the episode: two free-model episodes died on a single
        # 60 s read timeout. Other HTTP errors (401/402/404...) and an unparsable body stay fatal at once.
        # A network outage (DNS failure, connection refused: no HTTP code) waits up to OUTAGE_WAIT s in total, so a
        # laptop losing Wi-Fi for a few minutes pauses the episode instead of ending it.
        hdr = {"Content-Type": "application/json", **({"Authorization": f"Bearer {self.key}"} if self.key else {})}
        data = json.dumps(body).encode()
        attempt = waited = 0
        while True:
            try:
                with urllib.request.urlopen(urllib.request.Request(self.url, data=data, headers=hdr),
                                            timeout=self.timeout, context=self.ctx) as r:
                    # the socket timeout is per read, so a provider trickling keep-alive bytes holds it open forever
                    # (9+ min on one step of one episode): the whole body gets 5x the timeout
                    deadline, buf = time.monotonic() + 5 * self.timeout, b""
                    while chunk := r.read(65536):
                        buf += chunk
                        if time.monotonic() > deadline:
                            raise TimeoutError(f"response body still streaming after {5 * self.timeout:.0f} s")
                    return json.loads(buf)
            # http.client.HTTPException covers a body cut off mid-read (IncompleteRead: crs-medium-7 ep 54 died on one at
            # step 22); it is not an OSError, so it escaped the retry
            except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:  # HTTPError: keep its body
                code = getattr(e, "code", None)
                body = e.read() if isinstance(e, urllib.error.HTTPError) else b""
                e.read = lambda b=body: b  # the RED message below reads it again
                # OpenRouter's 400 "Provider returned error" is the upstream provider failing a valid request (an
                # episode died at step 32 on one): retried like a 5xx; any other 400 is our bug, fatal
                upstream = code == 400 and b"Provider returned error" in body
                transient = not isinstance(e, ValueError) and (code is None or code == 429 or code >= 500 or upstream)
                outage = transient and code is None and not isinstance(e, http.client.HTTPException)
                give_up = waited >= OUTAGE_WAIT if outage else attempt >= 3
                if not transient or give_up:
                    raise HarnessError(f"model API request failed: {e} {getattr(e, 'read', lambda: b'')()[:200]!r}") from e
                attempt += 1
                delay = min(60, 10 * attempt)
                self.events.append({"event": "transport_retry", "step": step, "attempt": attempt, "error": str(e)[:200]})
                time.sleep(delay)
                waited += delay

    def act(self, page, png: bytes, i: int, past: list[dict]) -> tuple[str, dict]:
        text = f"Step {i} of {self.max_steps}."
        if past:
            text += "\nYour last actions:\n" + "\n".join(
                f"{s['i']}: {json.dumps(s['action'])}{' ERROR ' + s['error'] if s.get('error') else ''}" for s in past[-10:])
        msgs = [{"role": "system", "content": self.system},
                {"role": "user", "content": [{"type": "text", "text": text}, {"type": "image_url", "image_url": {
                    "url": "data:image/png;base64," + base64.b64encode(png).decode()}}]}]
        mt, usage = self.max_tokens, {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}
        # usage.include asks OpenRouter for the billed cost; other providers ignore it. Empty content with
        # finish_reason=length = truncated reasoning: retry once at 2x max_tokens. Empty content with any other
        # finish_reason (null = provider error, the body's `error` is logged) is retried up to 3x with backoff, so a
        # provider hiccup does not cost the agent a step.
        truncated = provider_empty = 0
        while True:
            req = {"model": self.model, "messages": msgs, "max_tokens": mt, "temperature": 0, "usage": {"include": True}}
            if self.reasoning_effort:  # OpenRouter's unified reasoning knob; unset = the provider's default
                req["reasoning"] = {"effort": self.reasoning_effort}
            resp = self._post(req, i)
            ch = (resp.get("choices") or [{}])[0]
            content, u = (ch.get("message") or {}).get("content") or "", resp.get("usage") or {}
            for k, src in (("prompt_tokens", "prompt_tokens"), ("completion_tokens", "completion_tokens"), ("cost_usd", "cost")):
                usage[k] += float(u.get(src) or 0) if k == "cost_usd" else int(u.get(src) or 0)
            fr = ch.get("finish_reason")
            if content.strip():
                if fr == "length":  # cut off mid-reply: often no parseable action, so the audit must see why
                    self.events.append({"event": "truncated_output", "step": i, "max_tokens": mt, "chars": len(content)})
                return content, usage
            self.events.append({"event": "empty_output", "step": i, "finish_reason": fr,
                                "error": str(resp.get("error") or ch.get("error") or "")[:300]})
            if fr == "length" and truncated < 1:
                truncated += 1
                self.events.append({"event": "truncated_reasoning", "step": i, "max_tokens": mt, "retry_max_tokens": mt * 2})
                mt *= 2
            elif fr != "length" and provider_empty < 3:
                provider_empty += 1
                self.events.append({"event": "provider_empty_retry", "step": i, "attempt": provider_empty})
                time.sleep(5 * provider_empty)
            else:
                return content, usage


POINTER_ROLES = ("button", "link", "menuitem", "tab")


def step_locators(page, g: dict) -> list[tuple[str, object]]:
    """The lookups the scripted golden tries for a step, in order, as (how, locator): by role and exact accessible
    name, then by exact label, then (a click with no role) by exact visible text. The first with a visible match is
    the step's target (names.py lists a page's controls through this same function)."""
    name = next(g[k] for k in ("click", "fill", "select", "hover", "drag") if k in g)
    pointer = any(k in g for k in ("click", "hover", "drag"))
    roles = [g["role"]] if g.get("role") else (POINTER_ROLES if pointer else FIELD_ROLES)
    return [(f"role {r}", page.get_by_role(r, name=name, exact=True)) for r in roles] + \
        [("label", page.get_by_label(name, exact=True))] + \
        ([("text", page.get_by_text(name, exact=True))] if pointer and not g.get("role") else [])


class ScriptedAgent:
    """scripted:noop -> done(). scripted:golden -> each golden step resolved on the LIVE page to screen px (agent-
    faithful: visible, >= min_px, elementFromPoint(centre) inside it), then emitted as coordinate actions."""

    def __init__(self, golden: list[dict], zoom: float, min_px: int):
        self.golden, self.zoom, self.min_px, self.queue = list(golden), zoom, min_px, []

    def _locate(self, page, g: dict) -> tuple[float, float, dict]:
        for _ in range(30):
            for _by, loc in step_locators(page, g):
                vis = [loc.nth(k) for k in range(loc.count()) if loc.nth(k).is_visible()]
                if not vis:
                    continue
                n = int(g.get("nth", 0))
                if n >= len(vis) or ("nth" not in g and len(vis) > 1):
                    raise HarnessError(f"golden step {g}: {len(vis)} visible matches")
                vis[n].scroll_into_view_if_needed(timeout=3000)  # below the fold: scrolled to, as an agent scrolls
                page.wait_for_timeout(300)
                p = vis[n].evaluate(PROBE, float(self.zoom or 1))
                x, y, w, h = p["x"], p["y"], p["w"], p["h"]
                if min(w, h) < self.min_px:
                    raise HarnessError(f"golden step {g}: target {w:g}x{h:g} px < min_target_px {self.min_px}")
                if not p["ok"]:
                    raise HarnessError(f"golden step {g}: centre is covered by {p['hit']}")
                return round(x + w / 2), round(y + h / 2), p
            page.wait_for_timeout(100)
        raise HarnessError(f"golden step {g}: target not found on {page.url}")

    def act(self, page, png: bytes, i: int, past: list[dict]) -> tuple[str, dict]:
        while not self.queue and self.golden:
            g = self.golden.pop(0)
            if "key" in g:
                self.queue.append({"type": "key", "key": g["key"]})
                continue
            if "scroll" in g:
                self.queue.append({"type": "scroll", "dy": float(g["scroll"]),
                                   **({"x": g["x"], "y": g["y"]} if "x" in g else {})})
                continue
            x, y, p = self._locate(page, g)
            if "hover" in g:
                self.queue.append({"type": "hover", "x": x, "y": y})
                continue
            if "drag" in g:  # target: {"drag": source, "to": target, "to_role", "to_nth"}
                to = {"click": g["to"], **({"role": g["to_role"]} if g.get("to_role") else {}),
                      **({"nth": g["to_nth"]} if "to_nth" in g else {})}
                x2, y2, _ = self._locate(page, to)
                self.queue.append({"type": "drag", "x": x, "y": y, "x2": x2, "y2": y2})
                continue
            if not (p["focused"] and "fill" in g):  # only a focused TEXT field needs no click; a focused button/list still does
                self.queue.append({"type": "right_click" if g.get("button") == "right" else "click", "x": x, "y": y})
            if "fill" in g:
                self.queue += ([{"type": "key", "key": SELECT_ALL}] if p["filled"] else []) + [{"type": "type", "text": str(g.get("text", ""))}]
            elif "select" in g and p.get("native"):  # native popup never shows in a screenshot: click, wait out type-ahead, type, Enter
                self.queue += [{"type": "type", "text": str(g["option"]), "wait_ms": 1100}, {"type": "key", "key": "Enter"}]
            elif "select" in g:  # an in-page list: its option is located once the click has opened it
                self.queue.append({"type": "_option", "name": str(g["option"])})
        a = self.queue.pop(0) if self.queue else {"type": "done"}
        if a["type"] == "_option":
            page.wait_for_timeout(300)
            x, y, _ = self._locate(page, {"click": a["name"], "role": "option"})
            a = {"type": "click", "x": x, "y": y}
        page.wait_for_timeout(a.pop("wait_ms", 0))
        return json.dumps({"thought": "scripted", "action": a}), {}


# ---------------------------------------------------------------- episode
def host_key(key: str) -> str:
    """Models press Windows-style Ctrl+A/C/V/X/Z; on a macOS host Chromium binds those to Cmd (Ctrl+A = line start),
    so remap them there to keep editing host-independent. Other keys pass through unchanged."""
    parts = key.replace(" ", "").split("+")
    if sys.platform == "darwin" and len(parts) == 2 and parts[0].lower() in ("control", "ctrl") and parts[1].lower() in ("a", "c", "v", "x", "z"):
        return "Meta+" + parts[1].lower()
    return key


def drag(page, x1, y1, x2, y2) -> None:
    """Press, move in 12 steps (drag-and-drop libraries need intermediate moves), release."""
    page.mouse.move(x1, y1)
    page.mouse.down()
    page.mouse.move(x2, y2, steps=12)
    page.mouse.up()


def execute(page, a: dict) -> None:
    {"hover": lambda: page.mouse.move(a["x"], a["y"]), "drag": lambda: drag(page, a["x"], a["y"], a["x2"], a["y2"]),
     "click": lambda: page.mouse.click(a["x"], a["y"]), "double_click": lambda: page.mouse.dblclick(a["x"], a["y"]),
     "right_click": lambda: page.mouse.click(a["x"], a["y"], button="right"),
     "type": lambda: page.keyboard.type(a["text"]), "key": lambda: page.keyboard.press(host_key(a["key"])),
     "scroll": lambda: (page.mouse.move(a["x"], a["y"]) if "x" in a else None, page.mouse.wheel(0, a["dy"]))}[a["type"]]()


def settle(page, inflight: set, cap_ms: int = 5000) -> None:
    """Wait before an observation until the app's requests are done (quiet for 200 ms), capped. A fixed 300 ms was
    too short for a code entry (POST /api/act, then the next screen's fetches): crs-expert-1 ep 35 step 4 showed
    the pre-Enter screen, and the agent re-entered and deleted codes it had already committed."""
    page.wait_for_timeout(300)
    waited, quiet = 300, 0
    while quiet < 2 and waited < cap_ms:
        quiet = 0 if inflight else quiet + 1
        page.wait_for_timeout(100)
        waited += 100


def ci_gate(root: Path, allow: bool) -> dict:
    """The checked-build gate for model episodes: HEAD's ci_watch result must be GREEN, unless overridden."""
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True)
    head = r.stdout.strip() if r.returncode == 0 else None
    f = root / "clone" / "evidence" / "ci" / f"{head}.txt"
    first = (f.read_text().splitlines() or [""])[0] if head and f.is_file() else ""
    ok = first.startswith("RESULT: GREEN")
    if not ok and not allow:
        why = f"its check says: {first[:160]}" if first else f"no check result at {f.relative_to(root) if head else 'clone/evidence/ci/'}"
        die(f"HEAD {head or '(not a git repo)'} is not a checked build ({why}); model episodes run only on a GREEN "
            "ci_watch result. Wait for it, or pass --allow-unverified (recorded in the episode)")
    return {"head": head, "ci_result": first or None, "allow_unverified": not ok}


def run_episode(cfg: dict, task: dict, agent, model: str, arm: str, rep: int, d: Path, sha: str, log,
                meta: dict | None = None) -> dict:
    from playwright.sync_api import sync_playwright
    vw, vh = cfg["viewport"]
    env = Env(cfg["base_url"])
    traj = {"task": task["id"], "arm": arm, "model": model, "rep": rep, "health_sha": sha,
            "base_url": cfg["base_url"], "viewport": [vw, vh], "zoom": cfg["zoom"], "seed": task["seed"],
            "max_steps": task["max_steps"], "stop_reason": "max_steps", "harness_error": None, "steps": [],
            "final_state": None, "score": None, "evals": [], "usage": {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}}
    traj.update(meta or {})
    track = bool(task.get("milestones"))
    if track:  # per observation (start page, after each action, end): which milestones hold; see milestones.py
        traj["milestones"] = {"hash": milestones.ms_hash(task), "names": [m["name"] for m in task["milestones"]],
                              "vectors": [], "t": [], "errors": 0}
    t0, model_s = time.time(), 0.0

    def mark(page) -> None:
        if not track:
            return
        try:
            v = milestones.vector(task, milestones.observe(page, env, task))
        except Exception:  # noqa: BLE001 — a failed read must not end the episode; counted, read as not holding
            v, traj["milestones"]["errors"] = [False] * len(task["milestones"]), traj["milestones"]["errors"] + 1
        traj["milestones"]["vectors"].append(v)
        traj["milestones"]["t"].append(round(time.time() - t0, 2))
    (d / "shots").mkdir(parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": vw, "height": vh})
            from walk_golden import track_requests
            track_requests(page)
            inflight = page._inflight
            env.start(task["seed"], task["id"], task_clock(cfg, task))
            page.goto(cfg["base_url"].rstrip("/") + task["start"], wait_until="load")
            for i in range(1, task["max_steps"] + 1):
                settle(page, inflight)
                shot = f"shots/{i:03d}.png"
                png = page.screenshot(path=str(d / shot))
                mark(page)  # what this screenshot shows = the state after i - 1 actions
                step = {"i": i, "url": page.url, "screenshot": shot, "action": None, "thought": "", "raw": "", "error": None,
                        "t": round(time.time() - t0, 2)}
                traj["steps"].append(step)
                ta = time.time()
                raw, usage = agent.act(page, png, i, traj["steps"][:-1])
                step["model_s"] = round(time.time() - ta, 2)
                model_s += step["model_s"]
                traj["usage"] = {k: v + (usage or {}).get(k, 0) for k, v in traj["usage"].items()}
                act, thought, err = parse_action(raw, vw, vh)
                step.update(raw=raw, thought=thought, error=err, action=act or {"type": "noop"})
                log(f"step {i}: {json.dumps(step['action'])}" + (f" error={err}" if err else ""))
                if act and act["type"] == "done":
                    traj["stop_reason"] = "done"
                    break
                if act:
                    try:
                        execute(page, act)
                    except Exception as e:  # noqa: BLE001 — a failed action is recorded; a dead page ends the episode
                        step["error"] = f"{type(e).__name__}: {e}"[:300]
                        if "closed" in str(e).lower() or "crash" in str(e).lower():
                            raise HarnessError(step["error"]) from e
            page.wait_for_timeout(300)
            if track:
                settle(page, inflight)
                mark(page)
            traj["final_state"] = env.state()
        except Exception as e:  # noqa: BLE001 — model API, server, golden resolution, browser crash
            traj["stop_reason"], traj["harness_error"] = "error", f"{type(e).__name__}: {e}"[:500]
        finally:
            browser.close()
    traj["events"] = getattr(agent, "events", [])
    traj["wall_s"], traj["model_s"] = round(time.time() - t0, 2), round(model_s, 2)
    if traj["final_state"] is not None:
        res = evaluate(task, traj["final_state"])
        traj["score"], traj["evals"] = res["score"], res["evals"]
    (d / "trajectory.json").write_text(json.dumps(traj, indent=1))
    return traj


def replay(cfg: dict, d: Path, only: int | None, log) -> list[dict]:
    """Re-execute a trajectory's actions on a fresh env and probe each click; writes d/replay.json."""
    from io import BytesIO
    from playwright.sync_api import sync_playwright
    from PIL import Image, ImageChops
    traj = json.loads((d / "trajectory.json").read_text())
    task, (vw, vh), z = load_tasks(find_root(), [traj["task"]])[0], traj["viewport"], float(traj.get("zoom") or 1)
    env, rows = Env(cfg["base_url"]), []
    changed = lambda a, b: sum(ImageChops.difference(*(Image.open(BytesIO(p)).convert("L") for p in (a, b)))
                               .histogram()[17:])  # pixels whose grey level moved > 16
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": vw, "height": vh})
            env.start(traj["seed"], traj["task"], task_clock(cfg, task))
            page.goto(cfg["base_url"].rstrip("/") + task["start"], wait_until="load")
            tag = ""
            for s in traj["steps"]:
                a = s.get("action") or {}
                if a.get("type") == "done" or (only and s["i"] > only):
                    break
                if a.get("type") not in ACTIONS:
                    continue
                page.wait_for_timeout(1400 if a["type"] == "type" and tag == "select" else 300)  # select type-ahead
                if a["type"] in CLICKS:
                    page.mouse.move(a["x"], a["y"])  # hover first so a hover style is not counted as a response
                    page.wait_for_timeout(200)
                    p = page.evaluate(HIT, [a["x"], a["y"], 48, CTL, z])  # screen px: elementFromPoint takes them as-is
                    tag, before, st0 = (p["control"] or {}).get("tag"), page.screenshot(), state_hash(env.state())
                execute(page, a)
                if a["type"] not in CLICKS or (only and s["i"] != only):
                    continue
                page.wait_for_timeout(500)
                px, st = changed(before, page.screenshot()), state_hash(env.state()) != st0
                verdict = (("hit-and-responded" if px > 50 or st else "hit-no-response") if p["control"] else
                           "covered" if p["under"] else "missed-target" if p["near"] else "not-interactive")
                rows.append({"i": s["i"], "x": a["x"], "y": a["y"], "verdict": verdict, "hit": p["hit"], "near": p["near"],
                             "control": p["control"] or p["under"], "pixels_changed": px, "state_changed": st})
        finally:
            browser.close()
    (d / "replay.json").write_text(json.dumps({"run": d.name, "base_url": cfg["base_url"], "health_sha":
                                               env.health().get("sha"), "steps": rows}, indent=1))
    log(f"{'step':>4}  {'x,y':>9}  {'verdict':<18} {'px':>6}  hit / nearest control")
    for r in rows:
        el, n = r["control"] or r["hit"] or {}, r["near"]
        log(f"{r['i']:>4}  {r['x']:>4},{r['y']:<4}  {r['verdict']:<18} {r['pixels_changed']:>6}  {el.get('tag', '-')}"
            f"[{el.get('role', '')}] {el.get('name', '')!r}" + (f"  near: {n['tag']} {n['name']!r} {n['px']}px" if n else ""))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("task_id", nargs="?")
    ap.add_argument("--model")
    ap.add_argument("--arm")
    ap.add_argument("--replay", type=Path, help="RUN_DIR to replay and probe (ignores the model args)")
    ap.add_argument("--step", type=int, help="with --replay: probe only this step")
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--base-url")
    ap.add_argument("--max-tokens", type=int, default=2048)
    ap.add_argument("--step-timeout", type=float, default=60.0)
    ap.add_argument("--reasoning-effort", choices=["low", "medium", "high"],
                    help="send reasoning.effort (cuts cost on reasoning models; record it with the arm, it changes the agent)")
    ap.add_argument("--allow-unverified", action="store_true",
                    help="run a model episode on a HEAD without a GREEN ci_watch result (recorded in the episode)")
    a = ap.parse_args()
    try:
        root = find_root()
        cfg = load_config(root)
        task = None if a.replay else load_tasks(root, [a.task_id])[0]
    except BenchError as e:
        die(str(e))
    if a.base_url:
        cfg["base_url"] = a.base_url
    if a.replay:
        log = Log(root, f"run_episode-replay-{a.replay.resolve().name}")
        try:
            rows = replay(cfg, a.replay.resolve(), a.step, log)
        except Exception as e:  # noqa: BLE001 — server down, browser crash, unknown task: the replay did not run
            return log.finish([f"replay failed: {type(e).__name__}: {e}"[:300]], "")
        return log.finish([], f"replayed {a.replay.name}: {len(rows)} click(s) probed -> {a.replay / 'replay.json'}")
    if not (a.task_id and a.model and a.arm):
        die("TASK_ID, --model and --arm are required (or use --replay RUN_DIR)")
    if not re.fullmatch(r"[\w.-]+", a.arm):
        die(f"--arm {a.arm!r}: use letters, digits, '.', '_' or '-'")
    d = root / "clone" / "runs" / f"{task['id']}__{a.arm}__{a.rep}"
    if d.exists():
        die(f"{d.relative_to(root)} already exists; pass a new --rep or move it away")
    meta = None
    if a.model == "scripted:noop":
        agent = ScriptedAgent([], cfg["zoom"], cfg["min_target_px"])
    elif a.model == "scripted:golden":
        if not task.get("golden"):
            die(f"task {task['id']} has no golden steps")
        agent = ScriptedAgent(task["golden"], float(cfg["zoom"]), int(cfg["min_target_px"]))
    elif a.model.startswith("scripted:"):
        die(f"unknown scripted agent {a.model!r} (scripted:golden | scripted:noop)")
    else:
        meta = {"ci_gate": ci_gate(root, a.allow_unverified), "reasoning_effort": a.reasoning_effort}
        agent = ModelAgent(task, a.model, *cfg["viewport"], a.max_tokens, a.step_timeout, a.reasoning_effort,
                           cfg["agent_actions"])
    log = Log(root, f"run_episode-{task['id']}")
    if meta:
        g = meta["ci_gate"]
        log(f"WARN --allow-unverified: HEAD {g['head']} has no GREEN check ({g['ci_result'] or 'no result'}); this "
            "episode does not measure a checked build" if g["allow_unverified"] else f"ci gate: HEAD {g['head']} {g['ci_result']}")
    try:
        sha = Env(cfg["base_url"]).health().get("sha")
    except BenchError as e:
        return log.finish([f"server not reachable: {e} (start it, or pass --base-url)"], "")
    log(build_note(root, {"sha": sha}))
    t0 = time.time()
    traj = run_episode(cfg, task, agent, a.model, a.arm, a.rep, d, sha, log, meta)
    for r in traj["evals"]:
        log(f"eval {r['i']} {'PASS' if r['ok'] else 'SKIP' if r['ok'] is None else 'FAIL'} {r['desc']} got={r['got']!r}")
    log(f"score={traj['score']} steps={len(traj['steps'])} stop={traj['stop_reason']} usage={traj['usage']} "
        f"wall={time.time() - t0:.1f}s -> {d.relative_to(root)}/trajectory.json")
    red = [f"harness failure: {traj['harness_error']}"] if traj["harness_error"] else []
    return log.finish(red, f"{task['id']} {a.arm} rep {a.rep}: score {traj['score']} in {len(traj['steps'])} steps "
                           f"({traj['stop_reason']})" + (" [UNVERIFIED build]" if meta and meta["ci_gate"]["allow_unverified"] else ""))


if __name__ == "__main__":
    sys.exit(main())
