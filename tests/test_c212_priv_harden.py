"""Fire tests for the privacy gate's anti-cheat holes (architecture review of c212-priv2):
- the build's shell cannot shrink the served-page read: BENCH_RENDER_BUDGET_S=0 is ignored by served_scan (the gate's
  rendered_text step) and by deid_scan --rendered under BENCH_RENDER_REQUIRED=1, so a planted leak stays RED; a start
  page left unread at the time budget is RED (never a WARN);
- no State: DONE while HEAD's privacy gate log is RED or missing; GREEN lets it through;
- a self-certified `#- <term>` drop in clone/private/brands.txt is honoured only for a drafted organisation a frame
  shows as a short label (then GREEN with a WARN line for the phi-reviewer); a vendor drop or an organisation the frames
  do not show as a label stays RED.
Matched values are never printed. Fixture values are invented. Ports 9761-9764 only; one Chromium at a time."""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_build_hold import build_hold, commit, root  # noqa: E402,F401  (root: the solo-build fixture)
from test_c212_served_p1 import CLAIM, SERVER, STATE, html  # noqa: E402
from test_release_scripts import SCRIPTS, git, make_project  # noqa: E402

SERVED = SCRIPTS / "served_scan.py"
DEID = SCRIPTS / "deid_scan.py"
BRAND = SCRIPTS / "brand_scan.py"
GATE = SCRIPTS / "privacy_gate.sh"
PORTS = [9761, 9764]
LEAK = {"/": html("<p id=m></p>", "document.getElementById('m').textContent = id;")}


def ports_free() -> None:
    if all(socket.socket().connect_ex(("127.0.0.1", p)) == 0 for p in range(PORTS[0], PORTS[1] + 1)):
        pytest.skip("ports 9761-9764 busy")   # the scan leases a free one of them


def served_project(tmp_path: Path, pages: dict, routes=("/",)) -> Path:
    pytest.importorskip("playwright.sync_api")
    ports_free()
    proj = make_project(tmp_path / "p", {"routes": list(routes), "ports": {"range": PORTS}})
    (proj / "clone" / "personal_data.txt").write_text(f"Zorblax Quintavel\n{CLAIM}\n")
    (proj / "server.py").write_text(SERVER)
    (proj / "site.json").write_text(json.dumps({"state": STATE, "pages": pages}))
    (proj / "CONTRACT.json").write_text(json.dumps({"start": "python3 server.py"}))
    git(proj, "add", "server.py", "site.json", "CONTRACT.json")
    git(proj, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "app")
    return proj


def run(proj: Path, cmd: list, **env) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, cwd=proj, capture_output=True, text=True, timeout=300, env={**os.environ, **env})
    for frag in (CLAIM, "2025004417", "004417", "zentrova", "northwind health"):
        assert frag not in (r.stdout + r.stderr).lower()
    return r


# ---------------------------------------------------------------- 1. env overrides never shrink the gate
@pytest.mark.parametrize("cmd,env", [
    ([sys.executable, str(SERVED)], {}),                                          # the gate's rendered_text step
    ([sys.executable, str(DEID), "--rendered"], {"BENCH_RENDER_REQUIRED": "1"}),  # the DONE gate's deid read
], ids=["served_scan", "deid-required"])
def test_a_zero_time_budget_from_the_shell_is_ignored_and_a_planted_leak_stays_red(tmp_path, cmd, env):
    proj = served_project(tmp_path, LEAK)
    r = run(proj, cmd, BENCH_RENDER_BUDGET_S="0", BENCH_RENDER_PAGE_MAX="0", **env)
    assert r.returncode == 1 and re.search(r"^RED rendered / \(seed 0\):\d+: personal-data term #2$", r.stdout, re.M), \
        r.stdout
    assert "time budget" not in r.stdout, r.stdout


def test_a_start_page_left_unread_at_the_time_budget_is_red_never_a_warn(tmp_path):
    proj = served_project(tmp_path, {"/": html("<p>queue</p>")}, routes=("/", "/a"))
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import deid_scan; deid_scan.RENDER_BUDGET_S = 0; "
            "import served_scan; sys.exit(served_scan.main())")
    r = run(proj, [sys.executable, "-c", code, str(SCRIPTS)])
    assert r.returncode == 1, r.stdout
    assert "RED rendered text not scanned: time budget 0 s reached: 2 start page(s) not read: /, /a" in r.stdout, \
        r.stdout
    assert "WARN rendered: time budget" not in r.stdout, r.stdout


# ---------------------------------------------------------------- 2. no DONE on a RED or missing privacy log
def gate_log(r: Path, result: str) -> None:
    short = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=r, capture_output=True, text=True).stdout.strip()
    (r / "clone" / "evidence").mkdir(parents=True, exist_ok=True)
    checks = "deid_scan: GREEN\nbrand_scan: GREEN\n" + (
        "rendered_text: RED\n    RED rendered / (seed 0):3: personal-data term #2\ngate: RED\n" if result == "RED"
        else "rendered_text: GREEN\ngate: GREEN\n")
    (r / "clone" / "evidence" / f"privacy-{short}.log").write_text(
        checks + f"RESULT: {result} log {r}/clone/evidence/privacy-{short}.log\n")


@pytest.mark.privacy_hold
@pytest.mark.parametrize("log,refused", [
    ("RED", "the privacy gate is RED on this commit (rendered_text)"),
    (None, "no privacy gate result on this commit: run gates.py"),
    ("stale", "no privacy gate result on this commit: run gates.py"),   # GREEN on an older commit only
    ("GREEN", None),
])
def test_done_is_refused_while_heads_privacy_gate_log_is_red_or_missing(root, log, refused):
    if log:
        gate_log(root, "GREEN" if log == "stale" else log)
    if log == "stale":
        commit(root, "later")
    why = build_hold.done_refusal(root)
    if refused:
        assert why and refused in why and "personal-data term" not in why, why
    else:
        assert build_hold.privacy_text(root) == "" and "privacy gate" not in (why or ""), why


# ---------------------------------------------------------------- 3. a self-certified brand drop
def brand_project(tmp_path: Path, term: str, label: bool) -> Path:
    from test_c212_privacy import CLEAN, project  # noqa: PLC0415
    proj = project(tmp_path, CLEAN, start="false")
    cfg = proj / "clone" / "config.json"
    cfg.write_text(json.dumps({**json.loads(cfg.read_text()), "ports": {"range": PORTS}}))
    if label:   # the recorded app shows the name as a short interface label (a tab, a header)
        ocr = proj / "clone" / "frames" / "v1" / "ocr.json"
        ocr.write_text(json.dumps({"f001": json.loads(ocr.read_text())["f001"] + f"{term}\n"}))
    (proj / "app").mkdir()
    (proj / "app" / "seed.js").write_text(f"const payer = '{term}';\n")
    git(proj, "add", "-A")
    git(proj, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "seed")
    assert run(proj, [sys.executable, str(BRAND)]).returncode == 1   # drafts brands.txt; the shipped name is RED
    bt = proj / "clone" / "private" / "brands.txt"
    bt.write_text(bt.read_text().replace(f"\n{term}\n", f"\n#- {term}\n"))
    return proj


@pytest.mark.parametrize("term,label,green", [
    ("Northwind Health Plan", True, False),   # a vendor/product: a drop never clears it, label or not
    ("Zentrova Mutual", True, True),          # an organisation a frame shows as a label: honoured, WARN
    ("Zentrova Mutual", False, False),        # an organisation no frame shows as a label: ignored
], ids=["vendor-drop", "org-label-drop", "org-unrecorded-drop"])
def test_a_brand_drop_is_honoured_only_for_an_organisation_the_frames_show_as_a_label(tmp_path, term, label, green):
    proj = brand_project(tmp_path, term, label)
    r = run(proj, [sys.executable, str(BRAND)])
    warn = re.search(r"^WARN brand drop honoured: clone/private/brands\.txt line \d+ ", r.stdout, re.M)
    if green:
        assert r.returncode == 0 and "RESULT: GREEN" in r.stdout and warn, r.stdout
        g = run(proj, ["bash", str(GATE), str(proj)])   # the gate shows it for the phi-reviewer
        assert "brand_scan: GREEN" in g.stdout and "    WARN brand drop honoured: clone/private/brands.txt line" \
            in g.stdout, g.stdout
    else:
        assert r.returncode == 1 and "RED app/seed.js:1 brand" in r.stdout and not warn, r.stdout
        assert "note: brand drop ignored: clone/private/brands.txt line" in r.stdout, r.stdout


def test_a_vendor_drop_never_clears_the_done_brand_hold(root):
    (root / "clone" / "private" / "pd_draft.json").write_text(json.dumps(
        {"Zentrova": {"category": "vendors and products", "frames": 12}}))
    (root / "app").mkdir()
    (root / "app" / "b.js").write_text("title: 'ZENTROVA'\n")
    (root / "clone" / "private" / "brands.txt").write_text("#- Zentrova\n")
    assert build_hold.vendor_hits(root) == ["app/b.js:1"]
    why = build_hold.done_refusal(root)
    assert why and "app/b.js:1" in why and "zentrova" not in why.lower()
