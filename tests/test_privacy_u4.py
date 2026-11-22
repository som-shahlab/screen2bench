"""intake.py (hooks installed and checked, never-ship .gitignore, idempotent), privacy_gate.sh, and the
surrogate-origin check. Fixture values are invented."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_release_scripts import SCRIPTS, git, make_project  # noqa: E402

SKILLS = SCRIPTS.parent.parent
INTAKE = SKILLS / "clone-from-videos" / "scripts" / "intake.py"
GATE = SCRIPTS / "privacy_gate.sh"
SG = SKILLS / "build-environment" / "scripts" / "surrogates.py"
NEVER = ["clone/frames/", "clone/raw/", "clone/evidence/", "clone/private/", "clone/NOW.md", "clone/notes/", "inputs/",
         "recordings/", ".trash/", "*.mp4", "*.mov", "*.webm", "clone/personal_data.txt"]
MRN = "MRN-0047291883"
KEY = "sk-ant-api03-" + "Zq7Lm" * 8


def run(cmd, cwd, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=300, **kw)


def intake(proj: Path, *args: str) -> subprocess.CompletedProcess:
    return run([sys.executable, INTAKE, "--project", proj, *args], proj.parent)


@pytest.fixture
def fresh(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    git(p, "init", "-q", "-b", "main")
    return p


# ------------------------------------------------------------------ intake
def test_intake_installs_hooks_checks_them_and_is_idempotent(fresh):
    r = intake(fresh, "--mode", "create", "--budget-usd", "0", "--real-people", "true")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(r.stdout.strip().splitlines()) <= 10
    chk = run([sys.executable, SCRIPTS / "git_hooks.py", "check"], fresh)
    assert "RESULT: GREEN" in chk.stdout, chk.stdout
    ignore = (fresh / ".gitignore").read_text().splitlines()
    assert [e for e in NEVER if e not in ignore] == []
    cfg = json.loads((fresh / "clone" / "config.json").read_text())
    assert cfg["mode"] == "create" and cfg["real_people"] is True and cfg["budget_usd"] == 0
    assert git(fresh, "ls-files").split() == [".gitignore", "clone/config.json"]  # the first commit: nothing else
    head, files = git(fresh, "rev-parse", "HEAD"), {p: p.read_bytes() for p in (fresh / ".gitignore",
                                                                               fresh / "clone" / "config.json")}
    r2 = intake(fresh, "--mode", "create", "--budget-usd", "0", "--real-people", "true")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert git(fresh, "rev-parse", "HEAD") == head
    assert files == {p: p.read_bytes() for p in files}
    assert git(fresh, "status", "--porcelain", "--untracked-files=no") == ""


def test_intake_keeps_existing_config_values_and_binds_real_people_once(fresh):
    assert intake(fresh, "--real-people", "false", "--concurrency", "5").returncode == 0
    assert intake(fresh, "--mode", "port").returncode == 0
    cfg = json.loads((fresh / "clone" / "config.json").read_text())
    assert (cfg["concurrency"], cfg["mode"], cfg["real_people"]) == (5, "port", False)


def test_the_concurrency_intake_writes_is_the_cap_the_workflows_get(fresh, tmp_path):
    """The defaults' Workflow concurrency goes through intake into config.json and comes out of next.py as the build
    workflow's cap, also after prompt_intake.py merges a request that names no limit (its default 8 never overrides)."""
    assert intake(fresh, "--real-people", "false", "--concurrency", "4").returncode == 0
    req = tmp_path / "request.txt"
    req.write_text("Clone the app in recordings/tour.webm.\n")
    nxt = INTAKE.parent / "next.py"
    pi = run([sys.executable, INTAKE.parent / "prompt_intake.py", req, "--project", fresh,
              "--config", fresh / "clone" / "config.json"], fresh)
    assert pi.returncode == 0, pi.stdout + pi.stderr
    r = run([sys.executable, nxt, fresh, "--workflow-args"], fresh)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["cap"] == 4
    assert intake(fresh, "--agent-cap", "2").returncode == 0      # the 0.6.0 flag name sets the same key
    assert json.loads((fresh / "clone" / "config.json").read_text())["concurrency"] == 2


def test_intake_exits_nonzero_when_hooks_cannot_be_installed(fresh):
    hooks = fresh / ".git" / "hooks"
    hooks.chmod(0o555)
    try:
        r = intake(fresh)
    finally:
        hooks.chmod(0o755)
    assert r.returncode != 0, r.stdout
    assert "GREEN" not in r.stdout.splitlines()[0]
    assert run(["git", "rev-parse", "--verify", "-q", "HEAD"], fresh).returncode != 0  # no commit without hooks


# ------------------------------------------------------------------ privacy_gate.sh
def gate(proj: Path) -> subprocess.CompletedProcess:
    return run(["bash", GATE, proj], proj)


def commit_file(p: Path, name: str, text: str) -> None:
    (p / name).write_text(text)
    git(p, "add", "--", name)
    git(p, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "add " + name)


# the clone's own server: the gate's rendered_text step (served_scan.py) reads every served page and is RED without one
BENCH_SERVER = r'''import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, body, ctype="application/json"):
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path.startswith("/__bench/"): self._send(b"{\"ok\": true}")
        else: self._send(open("index.html", "rb").read(), "text/html")
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0)); self._send(b"{\"ok\": true}")
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


@pytest.fixture
def clean(tmp_path):
    p = make_project(tmp_path / "g", {"routes": ["/"], "ports": {"range": [9741, 9744]}})
    commit_file(p, "server.py", BENCH_SERVER)
    commit_file(p, "CONTRACT.json", json.dumps({"start": "python3 server.py"}))
    v = p / "clone" / "frames" / "rec1"  # carry_over compares against extracted frames; an invented OCR text
    v.mkdir(parents=True)
    (v / "index.json").write_text(json.dumps([{"frame": "rec1_t00000", "t": 0.0}]))
    (v / "ocr.json").write_text(json.dumps({"rec1_t00000": "Patient: Zorblax Quintavel\nChart open\n"}))
    with (p / ".gitignore").open("a") as fh:
        fh.write("clone/frames/\n")
    commit_file(p, ".gitignore", (p / ".gitignore").read_text())
    commit_file(p, "index.html", "<p>Synthetic patient, Doe</p>\n")
    return p


def test_gate_green_on_a_clean_project(clean):
    r = gate(clean)
    assert r.returncode == 0, r.stdout
    lines = r.stdout.strip().splitlines()
    assert lines[-2] == "gate: GREEN" and lines[-1].startswith("RESULT: GREEN log ")
    log = Path(lines[-1].split(" log ", 1)[1])  # the log next.py reads: clone/evidence/privacy-<sha>.log
    assert log.parent == clean / "clone" / "evidence" and log.name.startswith("privacy-")
    assert log.read_text().strip().splitlines()[-1] == lines[-1]
    assert [ln.split(":")[0] for ln in r.stdout.splitlines()[:5]] == ["deid_scan", "carry_over", "brand_scan",
                                                                     "surrogate_origin", "secrets"]


@pytest.mark.parametrize("name,text,leak,cls", [
    ("notes.md", f"call about {MRN} today\n", MRN, "deid_scan"),
    ("config_dump.txt", f"ANTHROPIC_API_KEY={KEY}\n", KEY, "secrets"),
    ("payers.js", "const payer = 'Zentrova Mutual';\n", "Zentrova Mutual", "brand_scan"),
])
def test_gate_red_on_planted_identifier_and_never_echoes_it(clean, name, text, leak, cls):
    (clean / "clone" / "personal_data.txt").write_text(f"Zorblax Quintavel\n{MRN}\n")
    (clean / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (clean / "clone" / "private" / "brands.txt").write_text("Zentrova Mutual\n")   # a project's own list
    commit_file(clean, name, text)
    r = gate(clean)
    out = r.stdout + r.stderr
    assert r.returncode != 0 and r.stdout.strip().splitlines()[-2] == "gate: RED", out
    assert r.stdout.strip().splitlines()[-1].startswith("RESULT: RED log ")
    assert f"{cls}: RED" in r.stdout
    assert name in out
    for frag in (leak, leak[4:], leak[-12:], "0047291883"):
        assert frag not in out


def test_gate_red_when_the_key_is_only_in_history(clean):
    commit_file(clean, "tmp.txt", f"{KEY}\n")
    git(clean, "-c", "core.hooksPath=/dev/null", "rm", "-q", "tmp.txt")
    git(clean, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "drop it")
    r = gate(clean)
    assert "secrets: RED" in r.stdout and "history" in r.stdout and KEY[-12:] not in r.stdout


# ------------------------------------------------------------------ surrogate origin
def origin(proj: Path) -> subprocess.CompletedProcess:
    return run([sys.executable, SG, "check-origin", proj], proj)


def seed(proj: Path, records: list[dict]) -> None:
    (proj / "app" / "state").mkdir(parents=True, exist_ok=True)
    (proj / "app" / "state" / "seed.json").write_text(json.dumps(records, indent=2) + "\n")


INVENTED = {"name": "Quentin Fairweather", "dob": "1958-04-17", "mrn": "MRN-31415926", "member_id": "WQX271828182",
            "phone": "(312) 134-8810"}


def test_origin_green_on_invented_identifiers_red_on_recorded_ones_and_their_variants(clean):
    """The origin check is not an allow-list: an invented MRN, phone, DOB or member ID need not come from the surrogate
    map. Only a value the recordings show is RED (a
    personal-data term, a draft record value), also in another format, order or punctuation; never echoed."""
    (clean / "clone" / "personal_data.txt").write_text(
        "Zorblax Quintavel\nMRN-0047291883\n03/14/1962\n(415) 167-2309\n")
    (clean / "clone" / "private").mkdir(parents=True)
    (clean / "clone" / "private" / "pd_draft_records.json").write_text(json.dumps([{"account": "HXP55872013"}]))
    seed(clean, [INVENTED])
    r = origin(clean)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout
    seed(clean, [{**INVENTED, "name": "QUINTAVEL, Zorblax"}, {**INVENTED, "mrn": "0047291883"},
                 {**INVENTED, "dob": "1962-03-14"}, {**INVENTED, "phone": "415.167.2309"},
                 {**INVENTED, "member_id": "hxp-55872013"}])
    r = origin(clean)
    assert r.returncode == 1, r.stdout
    for line, cls in ((3, "name"), (12, "mrn"), (18, "dob"), (28, "phone"), (34, "member_id")):
        assert f"value the recordings show (app/state/seed.json:{line}, {cls})" in r.stdout, (line, cls, r.stdout)
    assert r.stdout.count("RED value the recordings show (") == 5, r.stdout
    for frag in ("Zorblax", "Quintavel", "0047291883", "1962", "167", "55872013"):
        assert frag not in r.stdout


def test_origin_reads_a_member_id_as_its_own_class_never_as_an_mrn():
    """The MRN pattern does not match member_id keys, so a member ID RED never reads "mrn"."""
    sys.path.insert(0, str(SG.parent))
    import surrogates  # noqa: PLC0415
    import tempfile  # noqa: PLC0415
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "seed.json"
        f.write_text('{"member_id": "WQX271828182",\n "memberId": "WQX271828183",\n "mrn": "MRN-31415926"}\n'
                     "Member ID: WQX271828184\n")
        hits = surrogates._origin_hits(f, Path(d))
    assert [(ln, cls) for ln, cls, _ in hits] == [(1, "member_id"), (2, "member_id"), (3, "mrn"), (4, "member_id")]


def test_origin_green_on_a_seed_made_by_surrogates(clean):
    real = clean / "clone" / "private" / "real.json"
    real.parent.mkdir(parents=True)
    real.write_text(json.dumps([{"name": "QUILLBROOK, REBECCA A.", "dob": "08/23/1962", "mrn": "MRN-0084213377",
                                 "phone": "(415) 167-2309", "provider": "Dr. Alan Grant"}]))
    out = clean / "app" / "state" / "seed.json"
    out.parent.mkdir(parents=True)
    m = run([sys.executable, SG, "map", real, out, "--seed", "3"], clean)
    assert m.returncode == 0, m.stdout
    assert json.loads(out.read_text())[0]["name"] != "QUILLBROOK, REBECCA A."
    r = origin(clean)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout
    # a hand-edited invented value passes; the real value copied back in is RED (the map's real side counts)
    recs = json.loads(out.read_text())
    recs[0]["mrn"] = "MRN-0099001122"
    out.write_text(json.dumps(recs, indent=2))
    assert origin(clean).returncode == 0
    recs[0]["mrn"] = "MRN-0084213377"
    out.write_text(json.dumps(recs, indent=2))
    r = origin(clean)
    assert r.returncode == 1 and "mrn)" in r.stdout and "84213377" not in r.stdout


def test_origin_red_on_name_dob_pair_from_the_ocr_draft(clean):
    (clean / "clone" / "private").mkdir(parents=True)
    (clean / "clone" / "private" / "surrogates-seed.json").write_text(json.dumps(
        {"maps": {"id": {"R1": "MRN-5550001"}, "name": {}, "fullname": {}}, "dates": [[0, "dob", "x", "03/14/1971"]]}))
    seed(clean, [{"name": "James Smith", "dob": "03/14/1971", "mrn": "MRN-5550001"}])
    assert origin(clean).returncode == 0
    (clean / "clone" / "private" / "pd_draft.txt").write_text("Patient Smith, James\nDOB 03/14/1971\nsome line\n")
    r = origin(clean)
    assert r.returncode == 1 and "(name, dob) pair matches the personal-data draft" in r.stdout
    assert "Smith" not in r.stdout and "1971" not in r.stdout


def test_origin_green_on_spare_people_and_spares_share_no_real_token(clean):
    """Rows beyond what the recordings show (a longer worklist) take the spare people `map` writes; an invented name
    stays RED (test above)."""
    real = clean / "clone" / "private" / "real.json"
    real.parent.mkdir(parents=True)
    real.write_text(json.dumps([{"name": "QUILLBROOK, REBECCA A.", "dob": "08/23/1962", "mrn": "MRN-0084213377",
                                 "phone": "(415) 167-2309"}]))
    out = clean / "clone" / "private" / "surrogate_records.json"
    m = run([sys.executable, SG, "map", real, out, "--seed", "3"], clean)
    assert m.returncode == 0, m.stdout
    spare = json.loads((clean / "clone" / "private" / "spare_people.json").read_text())
    assert len(spare) >= 20 and all({"name", "dob", "mrn", "phone"} <= set(p) for p in spare)
    assert not any(t in json.dumps(spare).lower() for t in ("quillbrook", "rebecca", "84213377", "167-2309"))
    assert "1962-08-23" not in {p["dob"] for p in spare} and len({p["mrn"] for p in spare}) == len(spare)
    seed(clean, json.loads(out.read_text()) + spare[:5])
    r = origin(clean)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout


def test_draft_dates_fill_the_maps_dates_table_so_a_shifted_dob_passes_and_the_real_one_is_red(clean):
    """prep's draft map holds dates, so the map's `dates` table is not empty and a seed DOB can pass. The draft's dates
    go through the map as one record (one shift, intervals hold): the table holds each recorded date
    and its shifted form; the shifted DOB passes and the recorded one is RED in any format."""
    import importlib.util  # noqa: PLC0415
    spec = importlib.util.spec_from_file_location("prep_dates", SKILLS / "trace-recordings" / "scripts" / "prep.py")
    prep = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prep)
    cfg = clean / "clone" / "config.json"
    cfg.write_text(json.dumps({**json.loads(cfg.read_text()), "clock": "2026-02-02T09:00:00Z"}))
    (clean / "clone" / "private").mkdir(parents=True)
    found = {k.lower(): {"term": k, "cat": c, "frames": ["f1"]} for k, c in [
        ("Zorblax Quintavel", prep.CATS[0]), ("03/14/1962", "dates"), ("2026-01-20", "dates"), ("Jan 27, 2026", "dates"),
        ("Q4 2026", "dates")]}
    assert prep.surrogate_map(clean, found)
    table = json.loads((clean / "clone" / "private" / "surrogates-pd_draft_surrogates.json").read_text())["dates"]
    assert sorted(r[2] for r in table) == sorted(["03/14/1962", "2026-01-20", "Jan 27, 2026"])
    shifts = {(surrogates_date(r[3]) - surrogates_date(r[2])).days for r in table}
    assert len(shifts) == 1 and 0 not in shifts  # one shift for the draft's dates, never 0
    shifted_dob = next(r[3] for r in table if r[2] == "03/14/1962")
    seed(clean, [{**INVENTED, "dob": shifted_dob}])
    r = origin(clean)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout
    seed(clean, [{**INVENTED, "dob": "1962-03-14"}])
    r = origin(clean)
    assert r.returncode == 1 and "(app/state/seed.json:4, dob)" in r.stdout and "1962" not in r.stdout, r.stdout


def surrogates_date(s: str):
    sys.path.insert(0, str(SG.parent))
    import surrogates  # noqa: PLC0415
    return surrogates.dates_in(s)[0]


@pytest.mark.parametrize("real_people, red", [(None, True), (True, True), (False, False)])
def test_origin_cannot_verify_while_real_people_may_be_on_screen_and_nothing_recorded_is_listed(clean, real_people, red):
    """Fail closed: with no personal-data term, draft record or surrogate map there is nothing to compare the seed
    against. That is RED "cannot verify" unless the config says no real people (real_people false); an unset key
    counts as real people."""
    cfg_p = clean / "clone" / "config.json"
    cfg = json.loads(cfg_p.read_text())
    cfg.pop("real_people", None)
    if real_people is not None:
        cfg["real_people"] = real_people
    cfg_p.write_text(json.dumps(cfg))
    pd = clean / "clone" / "personal_data.txt"
    if pd.exists():
        pd.unlink()
    seed(clean, [INVENTED])
    r = origin(clean)
    assert (r.returncode == 1 and "cannot verify" in r.stdout) if red else (r.returncode == 0), r.stdout


def test_origin_never_red_on_a_surrogate_maps_own_output(clean):
    """deid_scan's fuzzy, inside-word match can read the plugin's own surrogates as recorded names ("Teresa Anderson"
    for a recorded "Zanderson", "Edward" for "Dwar"); check-origin must not tell the agent to replace its surrogate. A value on a surrogate map's output side is never RED; the real side still is."""
    (clean / "clone" / "personal_data.txt").write_text("Quorin Zanderson\nZanderson\nBrix Dwar\nDwar\n")
    (clean / "clone" / "private").mkdir(parents=True)
    (clean / "clone" / "private" / "surrogates-records.json").write_text(json.dumps({"maps": {
        "fullname": {"Quorin Zanderson": "Teresa Anderson", "Brix Dwar": "Edward Guzman"},
        "name": {"quorin": "teresa", "zanderson": "anderson", "brix": "edward", "dwar": "guzman"}}, "dates": []}))
    seed(clean, [{**INVENTED, "name": "Teresa Anderson"}, {**INVENTED, "name": "Edward Guzman"}])
    r = origin(clean)
    assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout
    seed(clean, [{**INVENTED, "name": "Quorin Zanderson"}])
    r = origin(clean)
    assert r.returncode == 1 and "name)" in r.stdout and "Zanderson" not in r.stdout, r.stdout


@pytest.mark.parametrize("rec,label,red", [
    ({"payer_name": "Bright Horizon"}, False, "organisation"),        # an invented name of two dictionary words
    ({"facility": "Lakeport Health Plan"}, False, "organisation"),   # a place-like word inside an invented name
    ({"city": "Lakeport"}, False, "place"),
    ({"supplier": "Bright Horizon"}, True, None),                    # a label the app's own code carries
    ({"payer_name": "draw:payer", "supplierName": "draw:supplier", "plan": "draw:plan", "city": "draw:city",
      "address": "draw:address", "dept": "Cardiology", "plan_type": "PPO", "payer_id": "PYR-0042"}, False, None),
])
def test_origin_org_and_place_values_come_from_the_surrogate_pool(clean, rec, label, red):
    """Organisation and place names in seed data come from `surrogates.py draw`: an invented real-looking name can
    equal the original app's data although no recording shows it. Type words, ids, codes and recorded labels the app
    carries as literals pass; the value is never echoed."""
    sys.path.insert(0, str(SG.parent))
    import surrogates  # noqa: PLC0415
    (clean / "clone" / "personal_data.txt").write_text("Zorblax Quintavel\n")
    rec = {k: surrogates.draw(v[5:], 1, 0)[0] if v.startswith("draw:") else v for k, v in rec.items()}
    if label:
        (clean / "app" / "screens").mkdir(parents=True, exist_ok=True)
        (clean / "app" / "screens" / "vendors.js").write_text("export const title = 'Bright Horizon';\n")
    seed(clean, [{**INVENTED, **rec}])
    r = origin(clean)
    if red:
        assert r.returncode == 1 and f"RED {red} not from the surrogate pool (app/state/seed.json:" in r.stdout, r.stdout
        assert "surrogates.py draw" in r.stdout and "Horizon" not in r.stdout and "Lakeport" not in r.stdout
    else:
        assert r.returncode == 0 and "RESULT: GREEN" in r.stdout, r.stdout
