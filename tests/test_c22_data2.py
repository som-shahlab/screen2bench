"""c22 data2: intake, quick_prepare, seed_check, fanout, next and status with the identifier-hiding machinery removed.
Every recorded value ships verbatim; the extra rows (c19's spare people) and every non-hiding check stay."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "bench-clone" / "skills"
CFV = SKILLS / "clone-from-videos" / "scripts"
XR = SKILLS / "build-environment" / "scripts"
sys.path[:0] = [str(CFV), str(XR), str(SKILLS / "validate-benchmark" / "scripts")]

RECORDS = [{"name": "Quillon Parkerson"}, {"name": "Dana Price"}, {"account": "40081234"}, {"account": "40095511"},
           {"account": "ZX-77812"}, {"phone": "(650) 321-4567"}, {"organization": "Thessaly Health"},
           {"dates": {"d1": "08/23/1962", "d2": "2025-01-14", "d3": "Mar 3, 1971"}}]


def _c19_spare_json(seed, avoid) -> str:
    """c89eaef's Surrogates(...).run(RECORDS) then spare(RECORDS), computed in a subprocess on a git archive of c89eaef's
    scripts (its surrogates.py imports deid_scan/carry_over, which c22 deleted; a subprocess keeps them off this
    process's import path)."""
    import tempfile
    d = Path(tempfile.mkdtemp())
    arch = subprocess.run(["git", "-C", str(ROOT), "archive", "c89eaef", "bench-clone/skills"], capture_output=True)
    if arch.returncode != 0:
        pytest.skip("c89eaef not in this repository")
    subprocess.run(["tar", "-x", "-C", str(d)], input=arch.stdout, check=True)
    s = d / "bench-clone" / "skills"
    code = ("import sys, json, datetime as dt; sys.path[:0] = [%r, %r]; import surrogates as s19; "
            "R = json.loads(sys.argv[1]); sg = s19.Surrogates(int(sys.argv[2]), dt.date(2026, 1, 15), "
            "avoid=set(json.loads(sys.argv[3]))); sg.run(R); print(json.dumps(sg.spare(R), indent=1))"
            ) % (str(s / "build-environment" / "scripts"), str(s / "validate-benchmark" / "scripts"))
    r = subprocess.run([sys.executable, "-c", code, json.dumps(RECORDS), str(seed), json.dumps(sorted(avoid))],
                       capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
                                                            "PYTHONHASHSEED": "0"})
    assert r.returncode == 0, r.stderr[-800:]
    return r.stdout.strip()


@pytest.mark.parametrize("seed, avoid", [(0, set()), (0, {"james", "smith", "mary"}), (7, {"garcia"})])
def test_extra_rows_spare_is_byte_identical_to_c19_spare(seed, avoid):
    import datetime as dt
    import extra_rows
    want = _c19_spare_json(seed, avoid)
    assert json.dumps(extra_rows.spare(RECORDS, avoid, seed), indent=1) == want


def test_extra_rows_write_from_record_terms_keeps_rows_distinct_from_recorded_ones(tmp_path):
    import extra_rows
    priv = tmp_path / "clone" / "private"
    priv.mkdir(parents=True)
    terms = {"Mary Smith": {"category": "names in person context", "frames": 2, "first_frame": "v/f1", "review": False},
             "40081234": {"category": "ids", "frames": 1, "first_frame": "v/f1", "review": False},
             "08/23/1962": {"category": "dates", "frames": 1, "first_frame": "v/f1", "review": False},
             "Plan Type": {"category": "organisations", "frames": 3, "first_frame": "v/f1", "review": True}}
    (priv / "record_terms.json").write_text(json.dumps(terms))
    recs = extra_rows.records_of(terms)
    assert {"name": "Mary Smith"} in recs and {"account": "40081234"} in recs
    assert not any("Plan Type" in json.dumps(r) for r in recs)   # a reviewed organisation is an interface label
    assert extra_rows.write(tmp_path) == 30
    rows = json.loads((priv / "spare_people.json").read_text())
    assert len(rows) == 30 and all(r["spare"] for r in rows)
    assert not any(w in ("mary", "smith") for r in rows for w in r["name"].lower().split())
    assert all(len(r["mrn"]) == 8 and r["mrn"] != "40081234" and r["dob"] != "1962-08-23" for r in rows)


def test_surrogate_scrub_and_privacy_fix_modules_are_gone():
    for f in (XR / "surrogates.py", CFV / "scrub.py", CFV / "privacy_fix.py"):
        assert not f.exists(), f


def _task_project(tmp_path: Path) -> Path:
    (tmp_path / "clone" / "private").mkdir(parents=True)
    (tmp_path / "tasks").mkdir()
    goal = "Open Quillon Parkerson (MRN 40081234, DOB 08/23/1962) and approve the 2025-01-14 request."
    (tmp_path / "tasks" / "t1.json").write_text(json.dumps({"id": "t1", "goal": goal}))
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"task_source": "tasks", "clock": "2026-01-15T09:00:00Z"}))
    return tmp_path


def test_write_goals_writes_each_goal_exactly_as_given(tmp_path):
    import quick_prepare
    root = _task_project(tmp_path)
    goals, given = quick_prepare.write_goals(root)
    src = json.loads((root / "tasks" / "t1.json").read_text())["goal"]
    assert given and goals == {"t1": src}
    assert json.loads((root / "clone" / "private" / "goals.json").read_text()) == {"t1": src}
    assert not (root / "clone" / "private" / "date_shift.json").exists()


def test_quick_prepare_has_no_hiding_steps():
    import quick_prepare
    for name in ("personal_data", "fold_intake_config", "SURR"):
        assert not hasattr(quick_prepare, name), name
    src = (CFV / "quick_prepare.py").read_text()
    assert "extra_rows.py" in src and "spare_people.json" in src and "pd_draft" not in src
    assert "packets\" / \"index.json\"" in src or "packets / \"index.json\"" in src


def test_prompt_intake_no_longer_reads_real_people():
    import prompt_intake
    a = prompt_intake.parse("Clone it. Real people in the recordings: yes.")
    assert "real_people" not in a and "real_people" not in a["assumed"]


def test_intake_writes_config_and_never_ship_ignore_and_no_personal_data_file(tmp_path):
    r = subprocess.run([sys.executable, str(CFV / "intake.py"), "--project", str(tmp_path), "--clock",
                        "2026-02-01T09:00:00Z"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    cfg = json.loads((tmp_path / "clone" / "config.json").read_text())
    assert "real_people" not in cfg and "personal_data_file" not in cfg
    assert cfg["clock"] == "2026-02-01T09:00:00Z"   # the clock stays exactly what intake wrote
    ign = (tmp_path / ".gitignore").read_text().splitlines()
    assert {"clone/private/", "clone/frames/", "recordings/"} <= set(ign)
    assert not (tmp_path / "clone" / "personal_data.txt").exists()
    assert "real_people" not in r.stdout and "personal-data" not in r.stdout
    log = subprocess.run(["git", "-C", str(tmp_path), "log", "--format=%s"], capture_output=True, text=True).stdout
    assert log.strip() == "intake: config and .gitignore"
    bad = subprocess.run([sys.executable, str(CFV / "intake.py"), "--project", str(tmp_path), "--real-people", "true"],
                         capture_output=True, text=True)
    assert bad.returncode == 2


def test_next_prep_is_done_when_the_packets_index_lands(tmp_path):
    import next as nxt
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "clone" / "private" / "packets" / "s001").mkdir(parents=True)
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"videos": ["a.mp4"]}))
    subprocess.run(["git", "-C", str(tmp_path), "add", "clone/config.json"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                    "-qm", "intake"], check=True)
    assert nxt.facts(tmp_path)["step"] == "2 prep"
    (tmp_path / "clone" / "private" / "packets" / "index.json").write_text("{}")
    f = nxt.facts(tmp_path)
    assert f["step"] != "2 prep" and "privacy" not in f
    assert not any("PRIVACY" in ln for ln in nxt.summary(f))


def test_a_data_value_is_no_longer_a_reason_to_close_a_critic_item():
    import next as nxt
    assert nxt.item_open("- [-] data value: the clone shows another name")
    assert nxt.item_open("- [-] data differs")
    assert not nxt.item_open("- [-] already right")
    assert not nxt.item_open("- [-] not in the recording")


def test_workflow_args_name_the_ship_check_script():
    import next as nxt
    f = {"project": "/x", "videos": []}
    s = nxt.workflow_args(f, 4, 3101, 3199, {})["scripts"]
    assert s["ship_check"].endswith("ship_check.sh")   # check.js reads scripts.ship_check
    assert "privacy_gate" not in s and "surrogates" not in s


def test_status_line_has_no_privacy_field():
    import status
    f = {"step": "3 build", "head": "abc1234", "units_done": 1, "units_total": 2, "check": None, "action": "go",
         "ready": [], "privacy": "RESULT: GREEN"}
    assert "privacy" not in status.status_block(f, None, None)[0]


def _state(n_dobs: int) -> dict:
    return {"patients": [{"id": f"P{i:03d}", "name": f"Row {i}", "dob": f"19{50 + i}-0{1 + i % 9}-1{i % 9}",
                          "orders": [{"code": "A"}] if i else []} for i in range(n_dobs)]}


def test_seed_check_has_no_invented_date_pool_and_says_copy_from_the_recorded_records():
    import seed_check
    for name in ("POOL_MAX", "POOL_WARN", "date_pool", "surrogate_days", "task_days", "date_kind"):
        assert not hasattr(seed_check, name), name
    red, warn = seed_check.check(_state(8), None, [], "")
    text = "\n".join(warn)
    assert "orders is empty on row(s) 1" in text            # the first-rows check survives
    assert "copied from the recorded records" in text and "surrogate" not in text


def test_seed_check_main_never_warns_about_invented_dates(tmp_path, capsys):
    import seed_check
    st = tmp_path / "state.json"
    st.write_text(json.dumps(_state(8)))
    seed_check.main(["--state", str(st)])
    out = capsys.readouterr().out
    assert "distinct invented" not in out and "pool of" not in out and "RESULT:" in out


def test_fanout_has_no_privacy_or_phi_review_units():
    import fanout
    for name in ("privacy_unit", "privacy_brief", "phi_spawn", "phi_due", "_personal_terms", "PRIVACY_UNIT"):
        assert not hasattr(fanout, name), name
    for flag in ("--privacy", "--phi-review"):
        with pytest.raises(SystemExit) as e:
            fanout.main(["/nonexistent", flag])
        assert e.value.code == 2


def test_fanout_texts_copy_recorded_values_and_the_recorded_mark():
    src = (CFV / "fanout.py").read_text()
    assert "recorded header and product mark text" in src and "neutral wordmark" not in src
    assert "render the recorded value verbatim" in src and "a missing seed field (the recorded" in src
    assert "surrogate" not in src.lower() and "privacy" not in src.lower()
    assert "names, ids and dates copied from the recorded records" in src
