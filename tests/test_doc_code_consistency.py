"""Doc/code consistency:
- no wrap-up, deadline or "stop re-running" text survives in what the model reads (hooks, scripts, references, agents);
- every script SKILL.md and the references name exists, and every flag they pass it is one it takes;
- every hook's output stays under Claude Code's ~10,000-character hook limit and never carries a line the build driver
  reads as the DONE marker (holds.DONE_RE, or the near-DONE form): the model may copy hook text into STATUS.md.
"""
import ast
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
HOOKS = PLUGIN / "hooks"
sys.path.insert(0, str(HOOKS))
import holds  # noqa: E402

WRAP = re.compile(r"(?i)wrap-up|RELEASE_FRAC|time is short|70% of the stated time|same REDs twice|stop re-running|"
                  r"if it lands in time|finish deadline|the release \(minute")
# names the docs use that are not plugin scripts
NOT_PLUGIN = {
    "Next.js": "a web framework",
    "healthcare_hints.py": "the upstream HealthAdminBench harness's hint file",
    "make_seed.py": "a seed script the build may write in its own project",
    "chart.js": "an example app file in a diff-list line",
}
# (script, flag) pairs the docs may name ahead of the code (an open TODO each); none now
TODO_FLAGS: dict = {}
DOCS = sorted(PLUGIN.glob("skills/*/SKILL.md")) + sorted(PLUGIN.glob("skills/*/references/*.md"))


def _strings(f: Path):
    """Model-facing string literals of a Python file (docstrings and comments are not model text)."""
    tree = ast.parse(f.read_text())
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            yield n.lineno, n.value
        elif isinstance(n, ast.JoinedStr):
            yield n.lineno, "".join(v.value for v in n.values if isinstance(v, ast.Constant))


def test_no_wrap_up_or_deadline_text_reaches_the_model():
    found = []
    for f in sorted(PLUGIN.rglob("*")):
        if not f.is_file() or "__pycache__" in f.parts:
            continue
        if f.suffix == ".py":
            found += [f"{f.relative_to(PLUGIN)}:{k}" for k, s in _strings(f) if WRAP.search(s)]
        elif f.suffix in (".md", ".js", ".mjs", ".sh", ".json"):
            found += [f"{f.relative_to(PLUGIN)}:{k}" for k, ln in
                      enumerate(f.read_text(errors="replace").splitlines(), 1) if WRAP.search(ln)]
    assert found == []


def test_every_script_the_docs_name_exists():
    have = {f.name for f in PLUGIN.rglob("*") if f.is_file()}
    named = {}
    for d in DOCS:
        for m in re.finditer(r"(?<![\w.-])([A-Za-z_][\w-]*\.(?:py|sh|mjs|js))\b", d.read_text()):
            named.setdefault(m.group(1), set()).add(str(d.relative_to(PLUGIN)))
    missing = {n: sorted(w) for n, w in named.items() if n not in have and n not in NOT_PLUGIN}
    assert missing == {}
    assert "scoreboard.py" in named and (PLUGIN / "skills" / "clone-from-videos" / "scripts" / "scoreboard.py").is_file()


def test_every_flag_the_docs_pass_a_script_is_one_it_takes():
    src = {f.name: f.read_text(errors="replace") for f in PLUGIN.rglob("*.py")}
    pairs = set()
    for d in DOCS:
        for span in re.findall(r"`([^`\n]+)`", d.read_text()):
            m = re.search(r"\b([\w-]+\.py)\b(.*)", span)
            if m and m.group(1) in src:
                pairs |= {(m.group(1), f) for f in re.findall(r"(?<![\w-])(--[a-z][a-z0-9-]*)", m.group(2))}
    missing = sorted(p for p in pairs if f'"{p[1]}"' not in src[p[0]] and f"'{p[1]}'" not in src[p[0]])
    assert [p for p in missing if p not in TODO_FLAGS] == []
    assert len(pairs) >= 10 and ("compare_sheet.py", "--pair") in pairs   # the scan found the docs' commands


# ---------------------------------------------------------------- hook output: size and the DONE marker
def _git(r, *a):
    subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *a], cwd=r, check=True, capture_output=True)


@pytest.fixture
def big(tmp_path):
    """A solo build with 120 recorded screens (40 on workflows), a brand hit, every evidence kind, and a DONE line."""
    r = tmp_path / "ws"
    (r / "clone" / "private" / "brief").mkdir(parents=True)
    (r / "clone" / "evidence").mkdir()
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120}))
    (r / "clone" / "private" / "build_start").write_text(f"{time.time() - 30 * 60:.0f}\n")
    (r / ".gitignore").write_text("clone/private/\nclone/evidence/\n")
    lines = []
    for i in range(1, 100):
        t, s, kind = f"T{i:02d}", f"s{i:03d}", "workflow" if i <= 40 else "secondary"
        lines.append(f"- {t} · {kind} · 1 screen(s) · x\n")
        (r / "clone" / "private" / "brief" / f"{t}.md").write_text(f"# {t}\n\n### {s} · {kind} · key frames V1/a\n")
    (r / "clone" / "private" / "brief.md").write_text("".join(lines))
    (r / "clone" / "private" / "goals.json").write_text(json.dumps({f"wf-{i}": "g" for i in range(12)}))
    (r / "clone" / "private" / "pd_draft.json").write_text(json.dumps({"Zentrova": {"category": "vendors and products"}}))
    (r / "app").mkdir()
    (r / "app" / "a.js").write_text("// T01\n" + "const p = 'Zentrova';\n" * 40)
    (r / "STATUS.md").write_text("# Status\nState: DONE\n")
    _git(r, "init", "-q")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "x")
    return r


def _run(hook, payload, tmp):
    env = {**{k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR",
                                                               "BENCH_CLONE_BUILD_HOLD")},
           "HOME": str(tmp / "home"), "XDG_CACHE_HOME": str(tmp / "cache")}
    p = subprocess.run([sys.executable, str(HOOKS / hook)], input=json.dumps(payload), capture_output=True, text=True,
                       env=env, timeout=120)
    assert p.returncode in (0, 2), (hook, p.stderr)
    return p.stdout + p.stderr


def _texts(out):
    yield out
    try:
        d = json.loads(out)
    except ValueError:
        return
    stack = [d]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            stack += list(x.values())
        elif isinstance(x, list):
            stack += x
        elif isinstance(x, str):
            yield x


def test_every_hook_output_fits_the_limit_and_never_carries_the_done_marker(big, tmp_path):
    cwd, tr = str(big), tmp_path / "t.jsonl"
    tr.write_text(json.dumps({"timestamp": "2026-11-11T00:00:00Z"}) + "\n")
    base = {"cwd": cwd, "transcript_path": str(tr)}
    calls = [("session_context.py", {"hook_event_name": "SessionStart", "source": s}) for s in
             ("startup", "resume", "compact")]
    calls += [("read_guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Read",
                                 "tool_input": {"file_path": f"{cwd}/clone/private/brief.md"}}),
              ("guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                            "tool_input": {"command": "sleep 300; rm -rf app", "timeout": 600000}}),
              ("look_guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Write",
                                 "tool_input": {"file_path": f"{cwd}/STATUS.md", "content": "State: DONE\n"}}),
              ("agent_guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                                  "tool_input": {"prompt": "build T01", "subagent_type": "bench-clone:builder"}}),
              ("post_tool.py", {"hook_event_name": "PostToolUse", "tool_name": "Write",
                                "tool_input": {"file_path": f"{cwd}/app/b.js", "content": "x"}}),
              ("pre_compact.py", {"hook_event_name": "PreCompact", "trigger": "auto"})]
    calls += [("stop_nudge.py", {"hook_event_name": "Stop", "stop_hook_active": i > 0}) for i in range(6)]
    seen = 0
    for hook, payload in calls:
        out = _run(hook, {**base, **payload}, tmp_path)
        # Claude Code's limit is on each text field the hook returns (additionalContext, reason, systemMessage: a JS
        # string length), not on the JSON-escaped stdout around it
        fields = [t for t in list(_texts(out))[1:] if isinstance(t, str)] or [out]
        assert max(len(t.encode('utf-16-le')) // 2 for t in fields) < 10_000, (hook, len(out))
        for text in _texts(out):
            bad = [ln for ln in text.splitlines() if holds.DONE_RE.match(ln) or holds.NEAR_DONE_RE.match(ln)]
            assert bad == [], (hook, bad)
        seen += bool(out.strip())
    assert seen >= 5   # most hooks said something, so the checks above looked at real text
    # brand fixed and DONE taken back: the stops now carry the scoreboard (with DONE kept, its one re-prompt may
    # already be spent above, and DONE then stands with no text)
    (big / "app" / "a.js").write_text("// T01\n")
    (big / "STATUS.md").write_text("# Status\nState: building\n")
    _git(big, "commit", "-qam", "fix")
    outs = [_run("stop_nudge.py", {**base, "hook_event_name": "Stop"}, tmp_path) for _ in range(2)]
    assert any("Scoreboard (HEAD" in o for o in outs) and all(len(o) < 10_000 for o in outs)
    for o in outs:
        for text in _texts(o):
            assert not [ln for ln in text.splitlines() if holds.DONE_RE.match(ln) or holds.NEAR_DONE_RE.match(ln)]
