"""c212 hold and fairness fixes, each watched to fire:

- the shipped plugin names no evaluator path, scorer, scoring crawler or scored column, and carries no click-reach
  crawl or hold;
- past the finish clock a DONE that says `Complete: no` and names the open brand or privacy item goes through; before
  it, it is refused; a privacy log with no RESULT line is "not finished", not RED; two privacy_gate runs never share a
  half-written log, and --fast scans files only and writes no log;
- clone/private/pd_draft.json: a write that drops a vendor or product term is refused;
- the privacy guide runs the served scan only at the gates (--fast early).
No browser, no server, no network. Fixture terms are invented."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "bench-clone"
SCRIPTS = PLUGIN / "skills" / "clone-from-videos" / "scripts"
HOOKS = PLUGIN / "hooks"
for p in (str(SCRIPTS), str(HOOKS)):
    if p not in sys.path:
        sys.path.insert(0, p)


# ---------------------------------------------------------------- P0-2: no scorer knowledge ships
# files another branch edits in parallel (their own audit covers them)
OTHERS = ("skills/write-tasks/", "agents/task-", "skills/build-environment/references/tasks.md", "task_lint.py",
          "check_tasks.py")
SCORER = re.compile(r"judge_reach|judge-reach|click_reach|click-reach|clickreach|judge crawl|scoring crawler|crawl\.py|score_v\d|bench-clone-paper|"
                    r"vlm-fidelity|visual preference|visual similarity|scores? zero|visual columns?|"
                    r"the judge(?:'s)? crawler|text match\b", re.I)


def test_fire_no_scorer_or_evaluator_reference_ships():
    hits = []
    for f in sorted(PLUGIN.rglob("*")):
        rel = f.relative_to(PLUGIN).as_posix()
        if not f.is_file() or "__pycache__" in rel or any(o in rel for o in OTHERS):
            continue
        if f.suffix not in (".py", ".md", ".sh", ".mjs", ".json", ".txt"):
            continue
        for n, ln in enumerate(f.read_text(errors="replace").splitlines(), 1):
            if SCORER.search(ln) and "Visual similarity to the recordings is reviewed by a verifier" not in ln:
                hits.append(f"{rel}:{n}")
    assert not hits, hits


# ---------------------------------------------------------------- fixtures
def _git(root: Path, *a: str) -> str:
    return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def _project(tmp_path: Path, screens_md: str = "s001 | / | worklist\ns002 | /denials/D-1001 | detail\n") -> Path:
    root = tmp_path / "p"
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text(screens_md)
    (root / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("// T01\n")
    (root / ".gitignore").write_text("clone/evidence/\nclone/private/\nclone/.hooks/\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")
    return root


@pytest.fixture
def hooks(monkeypatch):
    monkeypatch.delenv("BENCH_CLONE_BUILD_HOLD", raising=False)
    import build_hold
    import holds
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: None)
    return build_hold, holds


# ---------------------------------------------------------------- P1-2: DONE refusals past the finish clock
VENDOR = "Quorvantix"


def _brand_project(tmp_path: Path) -> Path:
    root = _project(tmp_path)
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "pd_draft.json").write_text(json.dumps(
        {VENDOR: {"category": "vendors and products"}}))
    (root / "app" / "b.js").write_text(f"// {VENDOR} header\n")
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "y")
    return root


DONE_NO = "State: DONE\nComplete: no: {item} is still open\n\n## Open questions\n- see the gate log\n"


def _refusal(build_hold, root, text):
    return build_hold.done_refusal(root, "", text)


@pytest.mark.privacy_hold
@pytest.mark.parametrize("item,words", [("brand", "the brand term in app/b.js"),
                                        ("privacy", "the privacy gate (not run on HEAD)")])
def test_fire_past_the_finish_a_done_naming_the_open_item_with_complete_no_goes_through(tmp_path, hooks, monkeypatch,
                                                                                       item, words):
    build_hold, holds = hooks
    root = _brand_project(tmp_path) if item == "brand" else _project(tmp_path)
    for name in ("floor_open", "tasks_text", "seed_text", "work_text", "_park_hold"):
        monkeypatch.setattr(build_hold, name, lambda *a, **k: None if name in ("floor_open", "_park_hold") else "")
    if item == "brand":
        monkeypatch.setattr(build_hold, "privacy_text", lambda r: "")
    text = DONE_NO.format(item=words)
    before = _refusal(build_hold, root, text)
    assert before, "before the finish clock the hold refuses"
    monkeypatch.setattr(holds, "past_finish", lambda *a, **k: (95.0, 100.0))
    assert _refusal(build_hold, root, "State: DONE\nComplete: yes\n"), "Complete: yes past the finish is refused"
    assert _refusal(build_hold, root, "State: DONE\nComplete: no\n- tasks open\n"), "not naming the item: refused"
    assert _refusal(build_hold, root, text) is None


@pytest.mark.privacy_hold
def test_fire_a_privacy_log_with_no_result_line_is_not_finished_not_red(tmp_path, hooks):
    build_hold, _ = hooks
    root = _project(tmp_path)
    head = _git(root, "rev-parse", "--short=7", "HEAD")
    (root / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "evidence" / f"privacy-{head}.log").write_text("deid_scan: GREEN\ncarry_over: GREEN\n")
    t = build_hold.privacy_text(root)
    assert "not finished" in t and "background" in t and "RED" not in t, t


def _stub_gate(tmp_path: Path, sleep_s: float) -> tuple[Path, Path]:
    """privacy_gate.sh in a copy of its folder layout whose checks are stubs (each sleeps, then prints GREEN)."""
    base = tmp_path / "plug"
    v = base / "skills" / "verify-benchmark" / "scripts"
    s = base / "skills" / "build-environment" / "scripts"
    v.mkdir(parents=True)
    s.mkdir(parents=True)
    shutil.copy(PLUGIN / "skills" / "verify-benchmark" / "scripts" / "privacy_gate.sh", v / "privacy_gate.sh")
    stub = f"import time, sys\ntime.sleep({sleep_s})\nprint('RESULT: GREEN')\n"
    for name in ("deid_scan.py", "carry_over.py", "brand_scan.py", "served_scan.py"):
        (v / name).write_text(stub)
    (s / "surrogates.py").write_text("print('RESULT: GREEN')\n")
    root = _project(tmp_path / "proj")
    return v / "privacy_gate.sh", root


def test_fire_a_running_privacy_gate_never_leaves_a_half_written_log(tmp_path):
    gate, root = _stub_gate(tmp_path, 1.0)
    head = _git(root, "rev-parse", "--short", "HEAD")
    log = root / "clone" / "evidence" / f"privacy-{head}.log"
    a = subprocess.Popen(["bash", str(gate), str(root)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    time.sleep(2.0)
    b = subprocess.Popen(["bash", str(gate), str(root)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    mid = []
    while b.poll() is None or a.poll() is None:
        if log.is_file():
            mid.append(log.read_text())
        time.sleep(0.2)
    assert a.returncode == 0 and b.returncode == 0
    assert all(t.count("RESULT:") == 1 for t in mid), [t.count("RESULT:") for t in mid]   # never partial or mixed
    final = log.read_text()
    assert final.count("RESULT: GREEN") == 1 and final.count("rendered_text: GREEN") == 1, final


def test_fire_privacy_gate_fast_scans_files_only_and_writes_no_log(tmp_path):
    gate, root = _stub_gate(tmp_path, 0)
    r = subprocess.run(["bash", str(gate), str(root), "--fast"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "rendered_text: SKIPPED" in r.stdout and "RESULT: GREEN" in r.stdout
    assert not list((root / "clone" / "evidence").glob("privacy-*.log")) if (root / "clone" / "evidence").is_dir() \
        else True


def test_the_privacy_guide_runs_the_served_scan_only_at_the_gates():
    import guides
    assert "--fast" in guides.PRIVACY and "gates.py" in guides.PRIVACY


# ---------------------------------------------------------------- P2: pd_draft.json write guard
def test_fire_a_write_that_drops_a_drafted_vendor_term_is_refused(tmp_path):
    import look_guard
    root = _brand_project(tmp_path)
    f = root / "clone" / "private" / "pd_draft.json"
    drop = look_guard.tool_refusal("Write", {"file_path": str(f), "content": "{}"}, str(root), root)
    assert drop and "pd_draft.json" in drop
    keep = json.dumps({VENDOR: {"category": "vendors and products"}, "Zelmora": {"category": "organisations"}})
    assert look_guard.tool_refusal("Write", {"file_path": str(f), "content": keep}, str(root), root) is None
    edit = {"file_path": str(f), "old_string": '"vendors and products"', "new_string": '"organisations"'}
    assert look_guard.tool_refusal("Edit", edit, str(root), root)
    assert look_guard.bash_refusal("rm clone/private/pd_draft.json", str(root), root)
    assert look_guard.bash_refusal("echo '{}' > clone/private/pd_draft.json", str(root), root)
    assert look_guard.bash_refusal("cat clone/private/pd_draft.json", str(root), root) is None
