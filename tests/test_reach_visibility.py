"""Visibility class, Fix first, recorded fold and the reach reuse key in reach.py, built.py, same_run.py.

The archive replays walk a copy of an archived build tree (never the archive itself) with the pinned browser; they are
skipped when the archive or the browser is missing. Set REACH_0480_WALKS=<dir> to read walks already run there
(<dir>/<name>/clone/evidence/built-*.json and <dir>/<name>.reach.out) instead of walking again.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import built  # noqa: E402
import reach  # noqa: E402
import same_run  # noqa: E402

# BENCH_CLONE_ARCHIVE: a directory of archived builds (build-a, build-b, build-c, each with its ws/); the tests
# that read one skip when the variable is unset or the build is missing.
ARCHIVE = Path(os.environ.get("BENCH_CLONE_ARCHIVE") or "/nonexistent")
PW_EXE = Path.home() / "Library/Caches/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-mac-arm64/chrome-headless-shell"
# BENCH_CLONE_PYSHIM: an optional PYTHONPATH directory for the archived build's server; unset = the current one.
PYSHIM = os.environ.get("BENCH_CLONE_PYSHIM")
# a Fix-first line never proposes moving recorded rows or adding an entry the recording lacks
FORBIDDEN = re.compile(r"\breorder|\bmove (the )?rows?\b|\badd (a |an )?(new )?(entry|link|control)\b", re.I)


def _rec(tmp: Path, first: bool) -> Path:
    """A project whose steps open s025 from s004, and s004's packet shows the entry's label above the fold on its
    first frame (first=True) or only on a later frame, below the first 720 px (scrolled to)."""
    root = tmp / "proj"
    (root / "clone" / "private" / "steps").mkdir(parents=True)
    (root / "clone" / "private" / "steps" / "S1_flow.md").write_text(
        "# S1_flow\n1. t=1s · s001 · - · starts on s001\n2. t=4s · s004 · - · opened s004\n"
        "3. t=9s · s025 · - · opened s025\n")
    pk = root / "clone" / "private" / "packets" / "s004"
    pk.mkdir(parents=True)
    later = "S1_flow/S1_flow_t00080"
    pk.joinpath("packet.json").write_text(json.dumps({"seen_in": {"S1_flow": [[4.0, 9.0]]}, "checklist": [
        {"text": "Coverage", "box": [10, 40, 90, 60], "frame": "S1_flow/S1_flow_t00040", "kind": "ui"},
        {"text": "Open payer portal", "box": [400, 310, 520, 330] if first else [400, 760, 520, 780],
         "frame": "S1_flow/S1_flow_t00040" if first else later, "kind": "ui"}]}))
    return root


ROWS = [("s001", "/"), ("s004", "/rec/r1/coverage"), ("s025", "/portal")]
TYPES = {"T01": {"screens": ["s001"], "workflow": True}, "T03": {"screens": ["s004"], "workflow": True},
         "T11": {"screens": ["s025"], "workflow": True}}


def _graph():
    """The worklist opens records at rows 1-7; each record's page links the sign-in below the fold (long content):
    a row's place never makes it visible, only an entry above the fold does."""
    e = []
    for k, r in enumerate(["r1", "r2", "r3", "r4", "r5", "r6", "r7"]):
        e.append(("/", f"/rec/{r}/coverage", False, k, 50 + 30 * k, r, False))
        e.append((f"/rec/{r}/coverage", "/portal", True, -1, 800, "Open payer portal", False))
    return e


@pytest.mark.parametrize("first, fix_first", [(True, True), (False, False)])
def test_r17_shape_not_visible_fix_first_by_recorded_fold(tmp_path, first, fix_first):
    root = _rec(tmp_path, first)
    v = reach.visibility(ROWS, TYPES, _graph(), "/", {}, (), root)
    assert v["screens"]["s025"]["class"] == "below the fold"
    assert v["screens"]["s004"]["class"] == "visible"
    item = next(it for it in v["items"] if it["sids"] == ["s025"])
    assert item["fold"]["y"] == 800 and item["fold"]["recorded"] == ("above" if first else "later")
    assert item["types"] == ["T11"]
    line = reach.fix_first_line(v)
    if fix_first:
        assert line.startswith("RED Fix first: (1) s025 at /portal")
        assert "move the recorded entry above the fold" in line and "y≈310" in line and "y=800" in line
        assert not FORBIDDEN.search(line)
    else:
        assert line == "" and v["fix_first"] == []          # recorded below the fold: WARN, never Fix first
        assert item["line"].startswith("WARN ")


def test_rank_sign_in_redirects_and_tie_break(tmp_path):
    """A route whose render was sent to a sign-in counts toward that sign-in's entry; a row's place and a sign-in's
    typing are no part of a screen's class or its fix (an agent opens any row and types)."""
    root = _rec(tmp_path, True)
    rows = ROWS + [("s012", "/rec/r1/doc"), ("s026", "/portal/submit"), ("s027", "/portal/submit#cpt")]
    types = {**TYPES, "T15": {"screens": ["s012"], "workflow": False},
             "T12": {"screens": ["s026"], "workflow": True}, "T13": {"screens": ["s027"], "workflow": True}}
    e = [("/", f"/rec/{r}/coverage", False, k, 50, r, False) for k, r in enumerate(["r1", "r2", "r3", "r4", "r5", "r6", "r7"])]
    e += [("/rec/r7/coverage", "/portal", True, -1, 800, "Open payer portal", False)]   # seed-gated, below the fold
    e += [(f"/rec/{r}/coverage", f"/rec/{r}/doc", True, -1, 805, "Open payer portal", False) for r in ("r1", "r2")]
    redirects = {"/portal/submit": {"to": "/portal", "sign_in": True}, "/portal/submit#cpt": {"to": "/portal", "sign_in": True}}
    v = reach.visibility(rows, types, e, "/", redirects, ["/portal"], root)
    assert v["screens"]["s025"]["class"] == "below the fold" and v["screens"]["s025"]["needs"] == ["fold"]
    top = v["fix_first"][0]
    assert top["sids"] == ["s025"] and top["n"] == 3 and top["types"] == ["T11", "T12", "T13"]
    assert top["parts"] == ["fold"]
    assert "for every record" not in top["line"]
    assert [it["sids"] for it in v["fix_first"]][:2] == [["s025"], ["s012"]]
    assert not any(FORBIDDEN.search(it["line"]) for it in v["fix_first"])


def test_built_merge_keeps_verdict(tmp_path):
    p = built.write(tmp_path, {"T01": {"built": True, "share": 1.0}}, sha="abc")
    built.merge(tmp_path, "abc", "visibility", {"fix_first_line": ""})
    doc = json.loads(p.read_text())
    assert doc["types"]["T01"]["built"] and doc["visibility"] == {"fix_first_line": ""}


def _git(root: Path, *a):
    subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)


@pytest.mark.parametrize("change, same", [
    ("task_text", True),       # a tasks-only commit reuses the walk
    ("golden_fill", False),    # the text a golden path types at a sign-in changed: walk again
    ("app", False),
])
def test_reach_reuse_key(tmp_path, change, same):
    root = tmp_path / "p"
    (root / "clone" / "tasks").mkdir(parents=True)
    (root / "app").mkdir()
    (root / "app" / "a.js").write_text("x")
    task = {"goal": "g", "golden": [{"fill": "User", "text": "abc"}]}
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps(task))
    _git(root, "init", "-q")
    k0 = reach.reuse_key(root, "http://127.0.0.1:1")
    if change == "task_text":
        (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({**task, "goal": "other"}))
        (root / "clone" / "tasks" / "t2.json").write_text(json.dumps({"goal": "new"}))
    elif change == "golden_fill":
        (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({**task, "golden": [{"fill": "User", "text": "z"}]}))
    else:
        (root / "app" / "a.js").write_text("y")
    assert (reach.reuse_key(root, "http://127.0.0.1:1") == k0) is same
    assert "timeout" not in reach.reuse_key.__doc__.split("(never")[0]


# ---- archive replays (live walks on copies) ----

def _walk(tmp: Path, name: str, src: Path, rev: str) -> tuple[dict, list[str]]:
    pre = os.environ.get("REACH_0480_WALKS")
    if pre:
        d = Path(pre)
        f = max((d / name / "clone" / "evidence").glob("built-*.json"), key=lambda p: p.stat().st_mtime)
        out = (d / f"{name}.reach.out").read_text().splitlines()
        return json.loads(f.read_text()), [x for x in out if not x.startswith("rc=")]  # the runner's exit-code line
    if not src.is_dir() or not PW_EXE.is_file():
        pytest.skip("BENCH_CLONE_ARCHIVE not set or the archived build is missing, or the pinned browser is missing")
    t = tmp / name
    subprocess.run(["git", "clone", "-q", str(src), str(t)], check=True)
    _git(t, "checkout", "-q", rev)
    (t / "clone" / "private").mkdir(parents=True, exist_ok=True)
    for part in ("packets", "steps", "brief"):
        subprocess.run(["cp", "-R", str(src / "clone" / "private" / part), str(t / "clone" / "private" / part)], check=True)
    if (src / "clone" / "frames").is_dir():  # untracked like private/: reach reads them to tell a loaded frame
        subprocess.run(["cp", "-R", str(src / "clone" / "frames"), str(t / "clone" / "frames")], check=True)
    env = {**os.environ, **({"PYTHONPATH": PYSHIM} if PYSHIM else {}), "PW_EXE": str(PW_EXE)}
    import socket  # noqa: PLC0415
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=t, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        import time  # noqa: PLC0415
        import urllib.request  # noqa: PLC0415
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.5)
        r = subprocess.run([sys.executable, str(SCRIPTS / "reach.py"), str(t), "--base-url", f"http://127.0.0.1:{port}",
                            "--again"], env=env, capture_output=True, text=True, timeout=900)
    finally:
        srv.terminate()
        srv.wait(timeout=10)
    f = max((t / "clone" / "evidence").glob("built-*.json"), key=lambda p: p.stat().st_mtime)
    return json.loads(f.read_text()), r.stdout.splitlines()


def test_archived_build_fix_first_is_the_sign_in_entry(tmp_path):
    """An archived build at the tree a walk ran on (6c203da): Fix first (1) is the payer sign-in's entry screen, with
    3 types (its own and the two the sign-in sends back), as one merged fix (fold + one-record link + typing)."""
    doc, out = _walk(tmp_path, "p2", ARCHIVE / "build-b" / "ws", "6c203da")
    vis = doc["visibility"]
    top = vis["fix_first"][0]
    assert top["sids"] == ["s025"] and top["n"] == 3, [(i["sids"], i["n"]) for i in vis["fix_first"]]
    assert out[-1].startswith("RED Fix first: (1) s025 ")
    assert vis["screens"]["s025"]["class"] != "visible"
    assert not FORBIDDEN.search(vis["fix_first_line"])


def test_archived_final_tree_recorded_fold_and_no_reorder(tmp_path):
    """An archived build's final tree: its start-page group (one control below the fold opening two types) is RED only
    when the recording shows that control in the start page's first frame; no Fix-first line proposes a row reorder or
    an entry the recording lacks."""
    doc, out = _walk(tmp_path, "p1", ARCHIVE / "build-a" / "ws", "HEAD")
    vis = doc["visibility"]
    for ln in out:
        if ln.startswith("RED Fix first") or ln.startswith("RED below the fold"):
            assert not FORBIDDEN.search(ln), ln
    for it in vis["fix_first"]:
        f = it.get("fold")
        if f and f.get("page") == "/":
            assert f["recorded"] == "above" or any(p != "fold" for p in it["parts"]), it
    fold_lines = [ln for ln in out if "below the fold:" in ln and " from / through" in ln]
    for ln in fold_lines:
        assert ln.startswith("WARN") or "the recording shows it at y≈" in ln, ln


def test_fix_first_line_reaches_the_reach_log_scoreboard_reads(tmp_path, monkeypatch):
    """The Fix-first line is printed before the reach log is written, so scoreboard.fix_first reads it there."""
    import scoreboard  # noqa: PLC0415
    root = tmp_path
    (root / "clone" / "evidence").mkdir(parents=True)

    def fake_check(r, base, out, crawl_log, timeout):
        out.append("RED reach: 1 screen not visible")
        reach.FIX_FIRST[:] = ["RED Fix first: (1) s007 is below the fold"]
        return 1
    monkeypatch.setattr(reach, "_check", fake_check)
    monkeypatch.setattr(reach, "reuse_key", lambda r, b: None)
    monkeypatch.setattr(same_run, "load", lambda *a, **k: None)

    class A:
        again, timeout = True, 60.0
    assert reach._main(root, "http://127.0.0.1:1", A()) == 1
    ff = scoreboard.fix_first(root)
    assert ff.get("item") == "s007", ff
    assert ff["walks"] == 1
