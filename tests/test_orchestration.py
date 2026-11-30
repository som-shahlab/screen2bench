"""Orchestration: the build/check workflow scripts (parse + no-model dry run through wf_dryrun.mjs) and the
fallback next.py / status.py on fixture projects."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
WF = PLUGIN / "workflows"
SCRIPTS = PLUGIN / "skills" / "clone-from-videos" / "scripts"
DRY = SCRIPTS / "wf_dryrun.mjs"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")


def dry(script, args, tmp_path, fixture=None):
    a = tmp_path / "args.json"
    a.write_text(json.dumps(args))
    cmd = [NODE, str(DRY), str(WF / script), str(a)]
    if fixture is not None:
        f = tmp_path / "fixture.json"
        f.write_text(json.dumps(fixture))
        cmd += ["--fixture", str(f)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr + p.stdout[-2000:]
    return json.loads(p.stdout)


def base(label):
    """unit id without retry / fix-round suffixes: the owner of a file across its rounds."""
    return label.replace(" (retry)", "").rsplit("-r", 1)[0] if label.rsplit("-r", 1)[-1].isdigit() else label.replace(" (retry)", "")


ARGS = {"project": "/p/proj", "plugin": "/p/plug", "videos": ["tour", "flow_a", "flow_b"], "cap": 3, "n_tasks": 4}
CATALOG = {"unit": "catalog", "status": "committed", "sha": "c0ffee1", "questions": [], "notes": "",
           "groups": [{"id": "Work list", "screens": [{"id": "worklist", "route": "/worklist"}, {"id": "detail", "route": "/r/1"}]},
                      {"id": "fax", "screens": [{"id": "fax_send", "route": "/fax"}]}],
           "tasks": [{"id": "T1", "recorded": True, "video": "flow_a", "t_start": 3, "t_end": 40, "screens": ["worklist", "detail"]},
                     {"id": "T2", "recorded": False, "screens": ["fax_send"]},
                     {"id": "T3", "recorded": False, "screens": ["worklist", "fax_send"]},
                     {"id": "T4", "recorded": True, "video": "flow_b", "t_start": 0, "t_end": 20, "screens": ["fax_send"]}]}


@needs_node
@pytest.mark.parametrize("script", sorted(p.name for p in WF.glob("*.js")))
def test_workflow_parses_and_meta_is_literal(script):
    p = subprocess.run([NODE, str(DRY), str(WF / script), "--check"], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0 and "PARSE OK" in p.stdout, p.stderr


@needs_node
def test_dryrun_rejects_a_script_that_reads_the_clock(tmp_path):
    bad = tmp_path / "bad.js"
    bad.write_text("export const meta = { name: 'bad', description: 'x' }\nreturn Date.now()\n")
    p = subprocess.run([NODE, str(DRY), str(bad), "/dev/null"], capture_output=True, text=True, timeout=30)
    assert p.returncode == 1 and "Date.now() is unavailable" in p.stdout


@needs_node
def test_build_dry_run_order_ports_ownership_and_cap(tmp_path):
    out = dry("build.js", ARGS, tmp_path, {"catalog": CATALOG})
    calls = {c["label"]: c for c in out["calls"]}
    assert out["error"] is None and out["result"]["status"] == "built"
    assert out["max_active"] <= ARGS["cap"]
    # wave 1: shell + one inventory per video; catalog after every inventory
    invs = [f"inv-{v.replace('_', '_')}" for v in ARGS["videos"]]
    assert set(invs) <= set(calls) and "shell" in calls
    assert all(calls["catalog"]["start"] > calls[i]["end"] for i in invs)
    # screens after catalog and shell
    for s in ("screen-work-list", "screen-fax"):
        assert calls[s]["start"] > calls["catalog"]["end"] and calls[s]["start"] > calls["shell"]["end"]
    # one golden + one validator per task (not per flow)
    for t in ("t1", "t2", "t3", "t4"):
        assert f"golden-{t}" in calls and f"verify-{t}" in calls
        assert calls[f"verify-{t}"]["start"] > calls[f"golden-{t}"]["end"]
        assert calls[f"verify-{t}"]["agentType"] == "bench-clone:validator"
        assert calls[f"golden-{t}"]["agentType"] == "bench-clone:builder"
        assert calls[f"golden-{t}"]["effort"] == "medium" and calls[f"verify-{t}"]["effort"] is None
    # construction units run at medium effort; the validator keeps the session effort
    assert {c["effort"] for c in out["calls"] if c["agentType"] == "bench-clone:builder"} == {"medium"}
    # recorded goldens start right after the catalog; unrecorded ones wait for their screens
    assert calls["golden-t2"]["start"] > calls["screen-fax"]["end"]
    assert calls["golden-t3"]["start"] > max(calls["screen-fax"]["end"], calls["screen-work-list"]["end"])
    assert calls["verify-t1"]["start"] > calls["screen-work-list"]["end"]
    # ledger after every screen
    assert calls["ledger"]["start"] > max(calls["screen-fax"]["end"], calls["screen-work-list"]["end"])
    # no file has two owners; no port is shared by two units
    owner = {}
    for c in out["calls"]:
        for f in c["owns"]:
            assert owner.setdefault(f, base(c["label"])) == base(c["label"]), f"{f}: {owner[f]} and {c['label']}"
    # the seed is its own unit after the catalog (each stays under a 100k-token prompt); screens wait for it
    assert calls["seed"]["owns"] == ["data/seed.json"] and "data/seed.json" not in calls["catalog"]["owns"]
    assert calls["seed"]["start"] > calls["catalog"]["end"]
    assert all(calls[s]["start"] > calls["seed"]["end"] for s in ("screen-work-list", "screen-fax"))
    ports = {}
    for c in out["calls"]:
        if c["port"]:
            assert ports.setdefault(c["port"], base(c["label"])) == base(c["label"])
    assert out["result"]["tasks_total"] == 4 and out["result"]["failed"] == []


@needs_node
def test_build_prompts_are_resume_safe_and_commit_through_commit_units(tmp_path):
    a = dry("build.js", ARGS, tmp_path, {"catalog": CATALOG})
    b = dry("build.js", ARGS, tmp_path, {"catalog": CATALOG})
    # same args -> same ports and prompt sizes per unit, whatever the timing (the resume cache keys on prompts)
    key = lambda o: sorted((c["label"], c["port"], c["prompt_chars"]) for c in o["calls"])  # noqa: E731
    assert key(a) == key(b)


@needs_node
def test_build_golden_fault_round_and_retry(tmp_path):
    fx = {"catalog": CATALOG,
          "verify-t1": {"unit": "verify-t1", "status": "committed", "sha": "1", "questions": [], "notes": "",
                        "walk": "RED", "golden_fault": "step 3: no control named Send"},
          "screen-fax": [None, {"unit": "screen-fax", "status": "committed", "sha": "2", "questions": ["q?"], "notes": "",
                                "fix_rounds": 1, "missing_lines": 0}]}
    out = dry("build.js", ARGS, tmp_path, fx)
    labels = [c["label"] for c in out["calls"]]
    assert "golden-t1-r1" in labels and "verify-t1-r1" in labels
    assert "screen-fax (retry)" in labels and "q?" in out["result"]["questions"]


@needs_node
def test_build_stops_when_catalog_fails(tmp_path):
    out = dry("build.js", ARGS, tmp_path, {"catalog": [None, None]})
    assert out["result"]["status"] == "failed" and out["result"]["failed"] == ["catalog"]
    assert not [c for c in out["calls"] if c["label"].startswith(("screen-", "golden-"))]


@needs_node
@pytest.mark.parametrize("script,args,field", [
    ("build.js", None, "project"),
    ("build.js", {k: v for k, v in ARGS.items() if k != "project"}, "project"),
    ("build.js", {k: v for k, v in ARGS.items() if k != "videos"}, "videos"),
    ("build.js", {**ARGS, "project": "relative/dir"}, "project"),
    ("build.js", {k: v for k, v in ARGS.items() if k != "plugin"}, "plugin"),
    ("check.js", None, "project"),
])
def test_workflow_fails_fast_on_missing_args(tmp_path, script, args, field):
    """A resume without args (as a sandbox test sends it) must stop before any agent, with one line naming the field."""
    a = tmp_path / "args.json"
    a.write_text(json.dumps(args) if args is not None else "")
    p = subprocess.run([NODE, str(DRY), str(WF / script), str(a)], capture_output=True, text=True, timeout=30)
    out = json.loads(p.stdout)
    assert p.returncode == 1 and out["calls"] == []
    assert out["error"].startswith(f"{script[:-3]}: args missing") and field in out["error"] and "\n" not in out["error"]


def resume_cmd(prompt):
    return prompt.split("Resume check, before anything else: `", 1)[1].split("`. If it prints", 1)[0]


@needs_node
def test_resume_check_counts_only_committed_units(tmp_path):
    """Every unit's resume check prints a sha only once its unit commit exists; uncommitted files are redone. An
    inventory (git-ignored output) also needs the committed hash marker to still match its file."""
    proj = tmp_path / "proj"
    proj.mkdir()
    git(proj, "init", "-q")
    git(proj, "commit", "-q", "--allow-empty", "-m", "init")
    out = dry("build.js", {**ARGS, "project": str(proj)}, tmp_path, {"catalog": CATALOG})
    prompts = {c["label"]: c["prompt"] for c in out["calls"]}
    sh = lambda u: subprocess.run(["bash", "-c", resume_cmd(prompts[u])], capture_output=True, text=True).stdout.strip()  # noqa: E731
    for u in prompts:  # nothing committed yet: every unit is redone
        assert sh(u) == "", u
    (proj / "server.py").write_text("half-written")  # a crashed shell left files, no commit
    assert sh("shell") == ""
    git(proj, "add", "server.py")
    git(proj, "commit", "-q", "-m", "shell: built\n\nunit:shell")
    assert len(sh("shell")) >= 7 and sh("screen-work-list") == ""
    inv = proj / "clone" / "private" / "inv"
    inv.mkdir(parents=True)
    (inv / "tour.json").write_text('{"video": "tour"}')
    (proj / "clone" / "units").mkdir()
    subprocess.run(["bash", "-c", "shasum -a 256 clone/private/inv/tour.json > clone/units/inv-tour.sha256"], cwd=proj, check=True)
    assert sh("inv-tour") == ""  # marker on disk but not committed
    git(proj, "add", "clone/units/inv-tour.sha256")
    git(proj, "commit", "-q", "-m", "inv\n\nunit:inv-tour")
    assert len(sh("inv-tour")) >= 7
    (inv / "tour.json").write_text('{"video": "tour", "changed": 1}')  # output no longer matches its commit
    assert sh("inv-tour") == ""


@needs_node
def test_check_dry_run_groups_fixes_by_file(tmp_path):
    red = lambda fs: {"result": "RED", "sha": "abc1234", "log": "x.log", "findings": fs}  # noqa: E731
    fx = {"ship-gate": red([{"file": "data/seed.json", "line": 4, "check": "ship", "what": "secrets: anthropic-key"}]),
          "full-check-gate": red([{"file": "app/screens/fax.js", "check": "ci:sweep", "what": "DEAD Send"},
                                  {"file": "clone/tasks/t1.json", "check": "ci:walk_golden", "what": "wrong answer passes"}]),
          "audit": red([{"file": "app/screens/fax.js", "check": "audit", "what": "missing header"}])}
    out = dry("check.js", ARGS, tmp_path, fx)
    fixes = [c for c in out["calls"] if c["label"].startswith("fix1-")]
    assert sorted(c["label"] for c in fixes) == ["fix1-app-screens-fax-js", "fix1-clone-tasks-t1-json", "fix1-data-seed-json"]
    assert {c["label"]: c["agentType"] for c in fixes}["fix1-clone-tasks-t1-json"] == "bench-clone:validator"
    assert out["result"]["gate"] == "GREEN"  # the canned re-check is GREEN
    assert all(c["start"] > max(x["end"] for x in out["calls"] if x["phase"] == "Gate") for c in fixes)


@needs_node
def test_check_skips_fixes_when_everything_is_green(tmp_path):
    out = dry("check.js", ARGS, tmp_path)
    assert not [c for c in out["calls"] if c["label"].startswith("fix")]
    assert out["result"]["gate"] == "GREEN"


# ------------------------------------------------------------------------------------------ next.py / status.py
def run(script, *args, cwd=None):
    p = subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True, text=True, timeout=60, cwd=cwd)
    assert p.returncode == 0, p.stderr
    return p.stdout


def git(root, *a):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True, env=env)


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "proj"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / "config.json").write_text(json.dumps({"videos": ["tour.mp4", "flow_a.mov"]}))
    git(root, "init", "-q")
    git(root, "add", "clone/config.json")
    git(root, "commit", "-q", "--no-verify", "-m", "intake")
    return root


def prep(root):
    (root / "clone" / "private" / "packets" / "worklist").mkdir(parents=True)
    (root / "clone" / "private" / "packets" / "index.json").write_text("{}\n")


def commit_unit(root, uid, path="f"):
    p = root / f"{path}-{uid}"
    p.write_text(uid)
    git(root, "add", p.name)
    git(root, "commit", "-q", "--no-verify", "-m", f"{uid}: built\n\nunit:{uid}")


def test_next_steps_through_intake_prep_and_wave1(proj):
    out = run("next.py", str(proj))
    assert len(out.splitlines()) <= 15 and out.startswith("STEP: 2 prep")
    prep(proj)
    out = run("next.py", str(proj))
    assert "STEP: 3 build" in out and "READY (3): shell, inv-tour, inv-flow_a" in out
    assert "catalog<-inv-tour,inv-flow_a" in out
    (proj / "clone" / "private" / "inv").mkdir()
    for v in ("tour", "flow_a"):
        (proj / "clone" / "private" / "inv" / f"{v}.json").write_text("{}")
    commit_unit(proj, "shell")
    f = json.loads(run("next.py", str(proj), "--json"))
    # inventory files with no commit are not trusted: still ready, catalog still blocked
    assert f["ready"] == ["inv-tour", "inv-flow_a"] and "shell" in f["done"]
    commit_unit(proj, "inv-tour")
    commit_unit(proj, "inv-flow_a")
    (proj / "clone" / "private" / "inv" / "flow_a.json").unlink()  # committed marker, output gone: redo
    f = json.loads(run("next.py", str(proj), "--json"))
    assert f["ready"] == ["inv-flow_a"] and "inv-tour" in f["done"]


def test_next_reads_units_json_and_unit_tokens_exactly(proj):
    prep(proj)
    (proj / "clone" / "private" / "inv").mkdir()
    for v in ("tour", "flow_a"):
        (proj / "clone" / "private" / "inv" / f"{v}.json").write_text("{}")
    for u in ("shell", "catalog", "screen-g1", "inv-tour", "inv-flow_a"):
        commit_unit(proj, u)
    (proj / "clone" / "units.json").write_text(json.dumps({"units": [
        {"id": "screen-g1", "kind": "screen", "deps": ["shell", "catalog"]},
        {"id": "screen-g10", "kind": "screen", "deps": ["shell", "catalog"]},
        {"id": "golden-t1", "kind": "golden", "deps": ["catalog"]},
        {"id": "verify-t1", "kind": "verify", "deps": ["golden-t1", "screen-g1"]}]}))
    f = json.loads(run("next.py", str(proj), "--json"))
    assert "screen-g1" in f["done"] and "screen-g10" not in f["done"]  # unit:screen-g1 is not unit:screen-g10
    assert f["ready"] == ["screen-g10", "golden-t1"] and f["blocked"] == ["verify-t1<-golden-t1"]


def test_next_check_and_contract_steps(proj):
    prep(proj)
    (proj / "clone" / "private" / "inv").mkdir()
    for v in ("tour", "flow_a"):
        (proj / "clone" / "private" / "inv" / f"{v}.json").write_text("{}")
    for u in ("shell", "catalog", "inv-tour", "inv-flow_a"):
        commit_unit(proj, u)
    head = subprocess.run(["git", "-C", str(proj), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert "STEP: 4 check" in run("next.py", str(proj))
    ci = proj / "clone" / "evidence" / "ci"
    ci.mkdir(parents=True)
    (ci / f"{head}.txt").write_text("RESULT: GREEN — all checks\n")
    (proj / "clone" / "evidence" / f"ship-{head}.log").write_text("x\nRESULT: GREEN — clean\n")
    assert "STEP: 5 contract" in run("next.py", str(proj))
    (proj / "CONTRACT.json").write_text("{}")
    (proj / "clone" / "REPORT.md").write_text("# r\n")
    assert "STEP: 6 done" in run("next.py", str(proj))


def test_workflow_args_resolve_plugin_paths(proj):
    a = json.loads(run("next.py", str(proj), "--workflow-args", "--cap", "5"))
    assert a["project"] == str(proj.resolve()) and a["videos"] == ["tour", "flow_a"] and a["cap"] == 5
    assert a["plugin"] == str(PLUGIN) and Path(a["scripts"]["verify"]).is_dir()
    assert a["n_tasks"] == 15 and set(a["scripts"]) >= {"commit_units", "ship_check", "prep", "intake"}
    assert "privacy_gate" not in a["scripts"] and "surrogates" not in a["scripts"]
    assert "kit" not in a["scripts"]  # the kit was deferred (never shipped): no unit may be pointed at it


def test_status_rewrites_only_status_and_running(proj):
    prep(proj)
    now = proj / "clone" / "NOW.md"
    now.write_text("# x: now\nState: ACTIVE\n## Status\nold status\n## Running\n- old\n## Next\n- [ ] keep me\n"
                   "## Decisions\n- d1\n")
    line = run("status.py", str(proj), "--spent", "$0.40").strip()
    text = now.read_text()
    assert line.startswith("Step 3 build") and "$0.40 spent" in line
    assert "old status" not in text and "- old" not in text and "- none" in text
    assert "- [ ] keep me" in text and "- d1" in text and "State: ACTIVE" in text


def test_status_creates_now_md(proj):
    run("status.py", str(proj))
    text = (proj / "clone" / "NOW.md").read_text()
    assert "State: ACTIVE" in text and "## Next" in text and "Step 2 prep" in text


# ------------------------------------------------------------------------------------------ intake from the request
REQUEST = Path(__file__).resolve().parent / "fixtures" / "request_plugin_quick.txt"  # a development request, not the paper's construction request


def test_prompt_intake_derives_config_from_the_request_alone(proj):
    (proj / "inputs" / "tasks").mkdir(parents=True)
    for t in ("fax-easy-1", "fax-easy-2", "fax-medium-1"):
        (proj / "inputs" / "tasks" / f"{t}.json").write_text(json.dumps({"id": t, "difficulty": "easy", "goal": "g"}))
    cfg_path = proj / "clone" / "config.json"
    cfg_path.write_text(json.dumps({"real_people": True, "personal_data_file": "clone/private/pd.txt"}))
    ans = json.loads(run("prompt_intake.py", str(REQUEST), "--project", str(proj), "--config", str(cfg_path)))
    assert ans["assumed"] == []
    expect = {"interactive": False, "mode": "port", "task_source": "inputs/tasks",
              "evals_given": False, "episodes": False, "release": False, "viewport": [1280, 720], "zoom": 1,
              "concurrency": 8, "ports": {"main": 9012, "range": [9101, 9140]}, "n_tasks": 3,
              "videos": ["S1_tour_part1.webm", "S2_workflow_fax-easy-1.webm"], "contract_file": "CONTRACT.json",
              "status_file": "STATUS.md", "done_file": "STATUS.md"}
    assert {k: ans[k] for k in expect} == expect
    cfg = json.loads(cfg_path.read_text())
    assert cfg["personal_data_file"] == "clone/private/pd.txt" and cfg["ports"]["range"] == [9101, 9140]
    # the workflows get the request's limits: 8 at once, ports inside 9101-9140, exactly the 3 given tasks
    a = json.loads(run("next.py", str(proj), "--workflow-args"))
    assert (a["cap"], a["port_base"], a["port_hi"], a["n_tasks"], a["task_source"]) == (8, 9101, 9140, 3, "inputs/tasks")
    assert a["videos"] == ["S1_tour_part1", "S2_workflow_fax-easy-1"]


def test_prompt_intake_reads_a_port_and_a_range_named_together(proj, tmp_path):
    """A prompt that says "only loopback ports 12090 and 12001-12040 work" moves the build off the default
    3100/3101-3199, ports that do not work there."""
    req = tmp_path / "req.txt"
    req.write_text("Clone the app in ./recordings. Environment: only loopback ports 12090 and 12001-12040 work on this "
                   "machine; do not run model episodes.")
    ans = json.loads(run("prompt_intake.py", str(req), "--project", str(proj)))
    assert ans["ports"] == {"main": 12090, "range": [12001, 12040]} and "ports" not in ans["assumed"]


@pytest.mark.parametrize("text,budget", [
    ("Build it within 120 minutes.", 120), ("The build has 120 minutes of wall-clock time.", 120), ("You have 2 hours for the build.", 120), ("Time budget of 90 min.", 90),
    ("The recording is 5 minutes long; at most 8 agents.", None),  # a video's length is no budget
    # a recording's length never reads as the budget, and of several stated limits the largest is the build's
    ("Each recording is under 3 minutes. You have 120 minutes.", 120), ("The recording is under 3 minutes.", None),
    ("The session has 2 hours of video.", None), ("Each step has a time limit of 5 minutes; the build has 2 hours.", 120),
])
def test_prompt_intake_reads_a_stated_time_budget_only(proj, tmp_path, text, budget):
    """A budget the ask states sets stage.py's deadlines; an ask with none gets none."""
    req = tmp_path / "req.txt"
    req.write_text(text)
    assert json.loads(run("prompt_intake.py", str(req), "--project", str(proj))).get("budget_min") == budget


@needs_node
def test_build_ports_stay_inside_the_allowed_range(tmp_path):
    many = {**CATALOG, "tasks": [{"id": f"T{i}", "recorded": False, "screens": ["fax_send"]} for i in range(30)]}
    out = dry("build.js", {**ARGS, "port_base": 9101, "port_hi": 9140, "n_tasks": 30, "task_source": "inputs/tasks"},
              tmp_path, {"catalog": many})
    ports = [c["port"] for c in out["calls"] if c["port"]]
    assert ports and all(9101 <= p <= 9140 for p in ports)
    assert "inputs/tasks/*.json: the same ids, each goal verbatim" in next(c["prompt"] for c in out["calls"] if c["label"] == "catalog")
    out = dry("check.js", {**ARGS, "port_base": 9101, "port_hi": 9140}, tmp_path)
    assert all(9101 <= int(p) <= 9140 for c in out["calls"] for p in __import__("re").findall(r"\b(9\d{3})\b", c["prompt"]))


def test_next_done_only_with_state_done_in_the_status_file(proj):
    cfg = json.loads((proj / "clone" / "config.json").read_text())
    (proj / "clone" / "config.json").write_text(json.dumps({**cfg, "release": False, "status_file": "STATUS.md"}))
    prep(proj)
    (proj / "clone" / "private" / "inv").mkdir()
    for v in ("tour", "flow_a"):
        (proj / "clone" / "private" / "inv" / f"{v}.json").write_text("{}")
    for u in ("shell", "catalog", "inv-tour", "inv-flow_a"):
        commit_unit(proj, u)
    head = subprocess.run(["git", "-C", str(proj), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True).stdout.strip()
    (proj / "clone" / "evidence" / "ci").mkdir(parents=True)
    (proj / "clone" / "evidence" / "ci" / f"{head}.txt").write_text("RESULT: GREEN\n")
    (proj / "clone" / "evidence" / f"ship-{head}.log").write_text("RESULT: GREEN\n")
    (proj / "CONTRACT.json").write_text("{}")
    (proj / "clone" / "REPORT.md").write_text("# r\n")
    assert "write the line State: DONE in STATUS.md" in run("next.py", str(proj))  # no release: no done_check needed
    (proj / "STATUS.md").write_text("# status\nState: DONE\n")
    assert run("next.py", str(proj)).startswith("STEP: DONE")


def test_next_solo_mode_points_at_the_current_stage_until_done(proj):
    """A solo build is staged; next.py names the stage and the stage.py command, never a workflow unit."""
    prep(proj)
    cfg = json.loads((proj / "clone" / "config.json").read_text())
    (proj / "clone" / "config.json").write_text(json.dumps({**cfg, "build_mode": "solo"}))
    step = lambda: json.loads(run("next.py", str(proj), "--json"))  # noqa: E731
    f = step()
    assert f["step"] == "stage 1" and "stage.py" in f["action"] and f["units_total"] == 0 and f["ready"] == []
    assert "workflow" not in f["action"]
    (proj / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (proj / "clone" / "private" / "stage").write_text("3\n")
    assert step()["step"] == "stage 3" and "(tasks)" in step()["action"]
    (proj / "STATUS.md").write_text("# status\nState: DONE\n")
    assert step()["step"] != "stage 3"           # DONE ends the staged path


@needs_node
def test_default_dryrun_catalog_matches_the_task_keys_build_reads(tmp_path):
    # the no-fixture catalog must carry the keys build.js reads (t_start/t_end): a stale key prints "undefined"
    out = dry("build.js", ARGS, tmp_path)
    assert out["calls"] and not [c["label"] for c in out["calls"] if "undefined" in c["prompt"]]
