"""Session simulator: feed the real hooks the inputs of one solo build in order and check what reaches
the model, and when.

Path: SessionStart startup (playbook + work list) -> 18 parallel sheet and frame Reads (the fidelity guide once, all
18 logged) -> the first app write (goes through: the look is done) -> the workflow types built (the task guide) -> a
stop (the one reminder) -> stops without an app or task change (no reminder) -> a task file (the finish guide) ->
minute 101 of 120: there is no late release, so nothing new is said. A subagent's Read never uses a guide up.
"""
import json
import re
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "bench-clone" / "hooks"
sys.path.insert(0, str(HOOKS))
import guides  # noqa: E402

N_IMAGES = 18


def session_start_commands():
    """The extra arguments of each SessionStart command in hooks.json, in its order (one session_context.py each)."""
    hooks = json.loads((HOOKS / "hooks.json").read_text())["hooks"]["SessionStart"]
    out = []
    for group in hooks:
        for h in group["hooks"]:
            assert "session_context.py" in h["command"], h["command"]
            out.append(h["command"].split('session_context.py"', 1)[1].split())
    return out


def git(root, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=root, capture_output=True,
                          text=True, check=True).stdout.strip()


class Session:
    """A solo clone: 2 type sheets, 2 workflow types and 1 secondary type, 18 images in all, 1 recorded workflow, a
    120-min budget and a clock. Every model-visible hook output is kept as (minute, event, text)."""

    def __init__(self, tmp: Path):
        self.env = {**{k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR")},
                    "HOME": str(tmp / "home"), "XDG_CACHE_HOME": str(tmp / "cache"),
                    "BENCH_CLONE_BUILD_HOLD": "off"}  # the build hold: test_build_hold.py
        self.r = r = tmp / "ws"
        priv = r / "clone" / "private"
        (priv / "sheets").mkdir(parents=True)
        (priv / "brief").mkdir()
        (r / "clone" / "frames" / "v1").mkdir(parents=True)
        (r / "clone" / "evidence").mkdir()
        (r / "app").mkdir()
        (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120}))
        (r / "clone" / ".hooks").mkdir(parents=True, exist_ok=True)   # build-shell has committed (the 0.51 shell hold is open)
        (r / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"open:shell": "build-shell done"}))
        self.images = [f"clone/private/sheets/types_0{k}.jpg" for k in (1, 2)]
        for rel in self.images:
            (r / rel).write_bytes(b"x")
        frames = [f"v1/f{k:02d}" for k in range(1, N_IMAGES - 1)]
        for f in frames:
            (r / "clone" / "frames" / f"{f}.jpg").write_bytes(b"x")
            self.images.append(f"clone/frames/{f}.jpg")
        groups = {"T01": frames[:6], "T02": frames[6:12], "T03": frames[12:]}
        for t, fs in groups.items():
            kind = "workflow" if t != "T03" else "secondary"
            (priv / "brief" / f"{t}.md").write_text("".join(
                f"### s{t}{k} · {kind} · {t} · x · key frames {f}\n" for k, f in enumerate(fs)))
        (priv / "brief.md").write_text(
            "- T01 · workflow · 6 screen(s) · x\n- T02 · workflow · 6 screen(s) · x\n"
            "- T03 · secondary · 4 screen(s) · x\n## Workflows\n- v1 · workflow · 12 steps · clone/private/steps/v1.md\n")
        (r / ".gitignore").write_text("clone/evidence/\nclone/private/\nclone/.hooks/\nclone/frames/\n")
        (r / "STATUS.md").write_text("# Status\n")
        (r / "app" / "app.js").write_text("0\n")
        git(r, "init", "-q")
        git(r, "add", "-A")
        git(r, "commit", "-qm", "template")
        self.tr = tmp / f"{uuid.uuid4().hex[:12]}.jsonl"
        self.tr.write_text("{}\n")
        self.seen, self.minute = [], 0.0

    def at(self, minute):
        self.minute = minute
        (self.r / "clone" / "private" / "build_start").write_text(f"{time.time() - minute * 60:.0f}\n")

    def _payload(self, name, payload):
        return [sys.executable, str(HOOKS / name)], json.dumps({"cwd": str(self.r), "transcript_path": str(self.tr),
                                                                 **payload})

    def _run(self, name, payload):
        cmd, inp = self._payload(name, payload)
        p = subprocess.run(cmd, input=inp, capture_output=True, text=True, env=self.env, timeout=60)
        assert "error" not in p.stderr, p.stderr
        return p

    @staticmethod
    def _ctx(out):
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out.strip() else ""

    def start(self, source="startup"):
        """Every SessionStart command hooks.json wires, started together as Claude Code runs them (the card in
        parts, then the playbook in parts), joined as the session sees them; self.parts keeps each output (each has
        its own 10,000-character limit)."""
        procs = []
        cmd, inp = self._payload("session_context.py", {"hook_event_name": "SessionStart", "source": source})
        f = self.r.parent / f"start-{uuid.uuid4().hex}.json"
        f.write_text(inp)
        for c in session_start_commands():
            with open(f) as fin:
                procs.append(subprocess.Popen(cmd + c, stdin=fin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                              text=True, env=self.env))
        self.parts = []
        for p in procs:
            out, err = p.communicate(timeout=60)
            assert "error" not in err, err
            self.parts.append(self._ctx(out))
        text = "\n\n".join(x for x in self.parts if x)
        self.seen.append((self.minute, "start", text))
        return text

    def reads(self, rels, **extra):
        """Parallel PostToolUse Reads (one process each, started together); returns the context texts."""
        procs = []
        for rel in rels:
            cmd, inp = self._payload("post_tool.py", {"hook_event_name": "PostToolUse", "tool_name": "Read",
                                                      "tool_input": {"file_path": rel}, **extra})
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, env=self.env)
            procs.append(p)
            p.stdin.write(inp)
            p.stdin.close()
        texts = []
        for p in procs:
            out, err = p.stdout.read(), p.stderr.read()
            p.wait(timeout=60)
            assert "error" not in err, err
            texts.append(self._ctx(out))
        self.seen += [(self.minute, "read", t) for t in texts]
        return texts

    def write(self, rel, content):
        """PreToolUse Write, then (when it goes through) the file and its PostToolUse; returns (passed, context)."""
        p = self._run("look_guard.py", {"hook_event_name": "PreToolUse", "tool_name": "Write",
                                        "tool_input": {"file_path": rel, "content": content}})
        self.seen.append((self.minute, f"write {rel}", p.stderr))
        if p.returncode:
            return False, p.stderr
        (self.r / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.r / rel).write_text(content)
        return True, self.tool("Write", {"file_path": rel, "content": content})

    def tool(self, name="Bash", ti=None):
        text = self._ctx(self._run("post_tool.py", {"hook_event_name": "PostToolUse", "tool_name": name,
                                                    "tool_input": ti or {"command": "ls"}}).stdout)
        self.seen.append((self.minute, "tool", text))
        return text

    def commit(self, msg="unit"):
        git(self.r, "add", "-A")
        git(self.r, "commit", "-qm", msg)

    def stop(self, active=False, **extra):
        out = self._run("stop_nudge.py", {"hook_event_name": "Stop", "stop_hook_active": active, **extra}).stdout
        text = json.loads(out)["reason"] if out else ""
        self.seen.append((self.minute, "stop", text))
        return text

    def count(self, needle):
        return sum(needle in t for _, _, t in self.seen)


@pytest.fixture
def s(tmp_path):
    return Session(tmp_path)


def test_one_build_from_start_to_the_old_release_minute(s):
    s.at(0)
    card = s.start()
    assert "## Playbook" in card and guides.DONE in card and "Work list" in card
    s.at(3)
    s.reads(s.images)                                                # 18 parallel Reads
    assert s.count(guides.FIDELITY) == 1                             # the fidelity guide, once
    logged = json.loads((s.r / "clone" / ".hooks" / "looked.json").read_text())
    assert len(logged) == N_IMAGES                                   # none lost to a race
    s.at(5)
    ok, ctx = s.write("app/index.html", "<!-- T01 --><div></div>")
    assert ok and guides.TASKS not in ctx                            # the look is done: no refusal; 2a still open
    ok, ctx = s.write("app/screens.js", "// T02\n")
    assert ok and guides.TASKS in ctx                                # 2a done (unverified markers): the task guide
    s.commit("screens")
    s.at(20)
    first = s.stop()
    assert "work-list item(s) are open" in first and "[ ] 3" in first
    assert [s.stop(active=k % 2 == 1) for k in range(4)] == [""] * 4  # no app or task change: no block
    (s.r / "STATUS.md").write_text("# Status\nState: DONE\n")       # DONE with items open: shown once, not argued
    s.commit("status")
    on_done = s.stop()
    assert "work-list item(s) are open" in on_done and "not done" not in on_done.lower()
    assert s.stop() == ""
    (s.r / "STATUS.md").write_text("# Status\n\n## Task inventory\n- option a: frame f001, record R1\n- option b: frame f002, record R2\n")
    s.commit("status back")
    s.at(40)
    (s.r / "clone" / "trace").mkdir(parents=True, exist_ok=True)   # tasks wait for a screens.md list
    (s.r / "clone" / "trace" / "screens.md").write_text("s001 | / | home\n")
    task = {"id": "wf-1", "workflow": "v1", "goal": "Open the record and save the note.",   # names its workflow
            "golden": [{"click": "Next"}] * 20, "evals": []}
    ok, ctx1 = s.write("clone/tasks/wf-1.json", json.dumps(task))  # one task per workflow closes item 3
    assert ok
    ok, ctx = s.write("clone/tasks/wf-2.json", json.dumps({**task, "id": "wf-2"}))
    assert ok
    (s.r / "clone" / "notes" / "reports").mkdir(parents=True, exist_ok=True)   # 0.52.1: the workflow's task unit
    (s.r / "clone" / "notes" / "reports" / "task-1.md").write_text("done\n")   # returned (worklist.unit_ran)
    s.commit("task")
    fin = ctx1 + ctx + s.tool()                                      # no task_lint wait: a goal that gives nothing away
    assert "finish guide" in fin and guides.DONE in fin              # items 1-3 done: the finish guide
    assert s.tool() == ""                                            # once
    again = s.stop()                                                 # tasks changed: one reminder (2b, 4 still open)
    assert "[x] 3" in again and "[ ] 2b" in again
    assert s.stop() == ""                                            # no commit since: nothing holds
    s.at(101)
    assert s.stop() == "" and s.stop(active=True) == ""              # no release block; the clock changes nothing
    assert s.count(guides.TASKS) == 1 and s.count("finish guide") == 1
    stops = [t for _, e, t in s.seen if e == "stop" and t]
    assert len(stops) == 3             # first stop, the DONE state, one real task change (no release)


def test_the_first_app_write_before_the_survey_is_refused_names_the_images_and_passes_after_it(s):
    """The survey hold refuses the first app write until every sheet and key frame is read, then lets it through."""
    import opening
    s.at(2)
    ok, err = s.write("app/index.html", "<!-- T01 -->")
    assert not ok and "images unread" in err and "clone/private/sheets/types_01.jpg" in err
    s.reads([str(Path(x).relative_to(s.r)) if Path(x).is_absolute() else x for x in opening.survey_paths(s.r)])
    ok, _ = s.write("app/index.html", "<!-- T01 -->")
    assert ok


def test_a_subagent_read_does_not_use_a_guide_up(s):
    s.at(2)
    assert s.reads(["clone/private/sheets/types_01.jpg"], agent_id="sub-1") == [""]
    assert s.reads(["clone/private/sheets/types_02.jpg"]) == [guides.FIDELITY]


def test_subagents_did_the_looking_the_main_thread_gets_the_guide_at_its_first_app_write(s):
    s.at(2)
    assert set(s.reads(s.images, agent_id="sub-1")) == {""}
    ok, ctx = s.write("app/index.html", "<!-- T01 -->")
    assert ok and guides.FIDELITY in ctx
    ok, ctx = s.write("app/b.js", "// T02")
    assert ok and guides.FIDELITY not in ctx


def test_the_brief_type_file_is_the_fidelity_guides_fallback_trigger(s):
    s.at(2)
    for f in (s.r / "clone" / "private" / "sheets").glob("*.jpg"):
        f.rename(f.with_suffix(".bak"))
    assert s.reads(["clone/private/brief/T01.md"]) == [guides.FIDELITY]


def test_resume_and_compact_show_the_playbook_work_list_and_phase_guide(s):
    s.at(0)
    s.start()
    compact = s.start("compact")                                     # look phase: the playbook's survey order
    assert "## Playbook" in compact and "Fidelity to the recording first" in compact
    s.reads(s.images)
    for rel in ("app/a.js", "app/b.js"):
        s.write(rel, "// T01\n// T02\n")
    card = s.start("resume")
    whole = re.sub(r"\n\nbench-clone session card \(part \d+ of \d+, continued from part \d+\):\n", "", card)
    assert guides.TASKS in whole and "Work list" in card and "## Playbook" in card   # a long guide may span two parts


@pytest.mark.parametrize("source", ["startup", "compact", "resume"])
def test_session_cards_fit_the_hook_output_limit(s, source):
    """No word cap on the guides. The one hard limit is Claude Code's: hook output over ~10,000 characters is
    replaced by a preview, which would empty a startup card."""
    import session_context as sc
    s.at(0)
    s.start(source)
    assert s.parts and all(sc.u16(x) <= sc.HOOK_LIMIT for x in s.parts)


def opening_left(s):
    import opening
    import look_guard
    return look_guard.unread(s.r, opening.survey_paths(s.r))


@pytest.mark.parametrize("read, unread", [
    ((), ("sheet_1", "sheet_2")),                                    # type sheets only, then the first write
    (("sheet_2",), ("sheet_1",)),
    (("sheet_1", "sheet_2"), ()),                                    # all read: no note
])
def test_the_first_app_write_names_the_unread_timeline_sheets_once(s, read, unread):
    for k in (1, 2):
        (s.r / "clone" / "frames" / "v1" / f"sheet_{k}.jpg").write_bytes(b"x")
    s.at(2)
    s.reads(s.images[:2] + [f"clone/frames/v1/{n}.jpg" for n in read])
    sub = s._run("post_tool.py", {"hook_event_name": "PostToolUse", "tool_name": "Write", "agent_id": "sub-1",
                                  "tool_input": {"file_path": "app/b.js", "content": "// T02"}})
    assert sub.stdout == ""                                          # a subagent's write never uses the note up
    ok, ctx = s.write("app/index.html", "<!-- T01 -->")
    # an unread timeline sheet holds the write (the survey), and the refusal names it
    assert ok == (not unread and not opening_left(s)) or not ok
    for n in unread:
        assert not ok and f"clone/frames/v1/{n}.jpg" in ctx


@pytest.mark.parametrize("text", [guides.playbook(), guides.FIDELITY])
def test_the_look_order_is_timeline_sheets_then_type_sheets_then_frames(text):
    i = text.index("Before any app write") if "Before any app write" in text else text.index("Fidelity to the recording")
    frames = "full-size frames" if "full-size frames" in text[i:] else "at full size"  # per type, after the shell
    order = [text.index(k, i) for k in ("clone/frames/<recording>/sheet_*.jpg", "type sheets", frames)]
    assert order == sorted(order)
    assert "Read its type sheet and" not in text and "subagent starts cold" not in text


@pytest.mark.parametrize("pad", [0, 60, 900])   # 60: a real 25-type work list's size (~2,500 characters);
# 900: past every card part, where the trimming starts
def test_a_25_type_work_list_card_keeps_the_guide_and_drops_whole_lines_with_a_pointer(tmp_path, monkeypatch, pad):
    """With a 25-type work list the card is never cut mid-line at the end: the stage text goes first, then whole
    layout and ledger lines with a pointer, never the work list, the rules or the guide. Real sizes, synthetic
    content."""
    import session_context as sc
    r = tmp_path / "ws"
    (r / "clone").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (r / "clone" / ".hooks").mkdir(parents=True, exist_ok=True)   # build-shell has committed (the 0.51 shell hold is open)
    (r / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"open:shell": "build-shell done"}))
    wl = ["Work list (25 recorded types):"] + [f"- [ ] T{i:02d} · workflow · build s{i:03d} from its key frames"
                                               + " w" * (pad // 2) for i in range(1, 26)]
    monkeypatch.setattr(sc, "work", lambda root, source="": (wl, ["", guides.FIDELITY]))
    ledger = [f"s{i:03d} | T{i:02d} | screen {i} written" for i in range(1, 41)]
    monkeypatch.setattr(sc, "solo_card", lambda root: ["", "Stage 3 text. " * 150, "", "Your shared layout:",
                                                       "z" * 300, "", "Screens written so far (40):"] + ledger)
    out = sc.card(r, "compact")
    # the playbook is its own SessionStart output, so the card keeps the whole work list and the whole guide
    assert len(out) <= sc.MAX_SOLO_CHARS and all(ln in out for ln in wl) and guides.FIDELITY in out
    last = out.splitlines()[-1]
    assert last == "  ... (rest: stage.py, clone/private/layout.md, clone/trace/screens.md)" or last in ledger
    assert all(ln in ledger for ln in out.splitlines()[-30:-1] if ln.startswith("s0"))   # whole lines only


@pytest.mark.parametrize("where,has,lacks", [
    ("fidelity", ["--pair", "references/screen-loop.md", "order Next names", "commit_units.sh at milestones"],
     ["worst score first"]),
    # a solo build commits the first pass once, then at milestones, never per screen
    ("skill", ["`commit_units.sh` (the first pass once, then at milestones)"], ["as it closes"]),
    ("loop", ["a person notices the layout first", "then the text"], ["noticeable", '"the same screen']),
])
def test_the_guides_follow_next_through_the_loop_and_commit_each_unit_as_it_closes(where, has, lacks):
    """The fidelity guide's look step names the pair and the loop in Next's order, not the sheets worst score first;
    a solo build commits at milestones; screen-loop.md describes what a person notices first."""
    skill = ROOT / "bench-clone" / "skills" / "clone-from-videos"
    text = {"fidelity": guides.FIDELITY, "skill": (skill / "SKILL.md").read_text(),
            "loop": (skill / "references" / "screen-loop.md").read_text()}[where]
    text = text.replace("\n", " ")
    assert all(h in text for h in has) and not any(x in text for x in lacks), where


def test_the_leads_app_write_waits_for_build_shell_then_passes(s):
    """0.51: with the shell hold closed, the lead's first app write after the survey is refused until build-shell's
    stop records green; then the same write passes (the survey and the other holds follow unchanged)."""
    import holds
    holds.update(s.r, "open:shell", lambda _: None)
    s.at(3)
    s.reads(s.images)
    s.at(5)
    ok, err = s.write("server.py", "x = 1\n")
    assert not ok and "before unit build-shell has committed" in err and "SURVEY" not in err
    holds.update(s.r, "shell_unit", lambda _: {"ends": ["green"]})
    ok, _ = s.write("server.py", "x = 1\n")
    assert ok
