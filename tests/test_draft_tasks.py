import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import draft_tasks as dt  # noqa: E402

HEAD = "# {v} ({k} recording): its steps in order, from consecutive-frame OCR changes. t · screen · control · what\n"


def steps_md(v="Flow A", kind="workflow", n_values=20):
    lines = ["1. t=0s · Worklist · - · starts on Worklist",
             "2. t=3s · Record · - · opened Record · steps_flow-a_01.jpg #1",
             "3. t=5s · Record · - · a dialog or panel appeared 'Add note'"]
    k = 4
    for i in range(n_values):
        what = (f"Field {i} got free text (9 words) 'the patient reports blurred vision in the left eye'" if i == 0 else
                f"Field {i} got the option or text 'Approved'" if i == 1 else f"Field {i} got a date '01/{i:02d}/2025'")
        lines.append(f"{k}. t={k * 2}s · Record · Field {i} · {what}")
        k += 1
    lines += [f"{k}. t={k * 2}s · Record · - · a dialog or panel closed",
              f"{k + 1}. t={k * 2 + 2}s · Worklist · - · opened Worklist",
              f"{k + 2}. t={k * 2 + 4}s · Worklist · Referrals · 'Referrals' fell by 1: a row left the list"]
    return HEAD.format(v=v, k=kind) + "\n".join(lines) + "\n"


def project(tmp_path, files):
    d = tmp_path / "clone" / "private" / "steps"
    d.mkdir(parents=True)
    for name, body in files.items():
        (d / name).write_text(body)
    return tmp_path


def test_one_golden_and_one_cited_line_per_recorded_step(tmp_path):
    root = project(tmp_path, {"flow-a.md": steps_md()})
    assert dt.main([str(root)]) == 0
    d = json.loads((root / "clone" / "private" / "drafts" / "wf-flow-a.json").read_text())
    assert d["recorded_steps"] == 26 and len(d["step_by_step"]) == 26
    assert d["golden_actions"] == len(d["golden"]) == 25            # the start step is no action
    assert d["provenance"] == list(range(1, 27))                       # one cited step per step_by_step line
    assert not any("recorded step" in t for t in d["step_by_step"])     # agents read step_by_step: no meta text
    assert [g["trace_step"] for g in d["golden"]] == list(range(2, 27))
    assert all(e["type"] in ("jmespath", "llm_judge") for e in d["evals"])   # an eval without a type is never scored
    assert d["origin"] == "create" and {"seed", "tier", "max_steps"} <= set(d)
    assert 20 <= d["golden_actions"] <= 80
    for g in d["golden"]:   # placeholders only: the trace cannot say HOW a step was done
        assert set(g) >= {"todo", "hint", "trace_step"} and not set(g) & {"click", "fill", "select", "key", "hover", "scroll", "drag"}


def test_eval_stubs_rubric_option_and_wrong_record(tmp_path):
    d = dt.draft("Flow A", dt.parse(steps_md())[2], "x")
    kinds = [e["type"] for e in d["evals"]]
    assert kinds.count("llm_judge") == 1                               # 9-word free text gets a rubric
    assert any(g.get("option") == "Approved" and g["field"] == "Field 1" and "native <select>" in g["hint"] and "click on the option" in g["hint"] for g in d["golden"])
    assert d["row_actions_trace_steps"] == [26]
    assert any("wrong record" in e["why"] for e in d["evals"])


def test_a_fill_todo_names_the_recorded_value_and_stays_a_placeholder(tmp_path):
    d = dt.draft("Flow A", dt.parse(steps_md())[2], "x")
    fills = [g for g in d["golden"] if g["hint"] == "fill"]
    assert fills and all("the recorded value" in g["todo"] and "text" not in g for g in fills)
    assert any("a date '01/02/2025' in Field 2" in g["todo"] for g in fills)  # the value as the steps recorded it


def test_tours_skipped_existing_draft_kept_and_drafts_outside_tasks(tmp_path):
    root = project(tmp_path, {"flow-a.md": steps_md(), "tour.md": steps_md("Tour", "tour")})
    dt.main([str(root)])
    out = root / "clone" / "private" / "drafts" / "wf-flow-a.json"
    out.write_text('{"edited": true}')
    dt.main([str(root)])
    assert json.loads(out.read_text()) == {"edited": True}
    assert sorted(p.name for p in (root / "clone" / "private" / "drafts").iterdir()) == ["wf-flow-a.json"]
    assert not (root / "clone" / "tasks").exists()
    dt.main([str(root), "--force"])
    assert json.loads(out.read_text())["draft"] is True


@pytest.mark.parametrize("n_values", [5, 20])
def test_no_length_note(tmp_path, capsys, n_values):
    root = project(tmp_path, {"flow-a.md": steps_md(n_values=n_values)})
    dt.main([str(root)])
    out = capsys.readouterr().out
    assert "under 20" not in out and "over 80" not in out and "thinned" not in out


def test_thinned_trace_is_named(tmp_path, capsys):
    root = project(tmp_path, {"flow-a.md": steps_md(n_values=34)})     # 40 recorded steps: the trace's cap
    dt.main([str(root)])
    assert "thinned" in capsys.readouterr().out


def test_control_holding_the_separator_and_missing_screen():
    md = HEAD.format(v="F", k="workflow") + "\n".join([
        "1. t=0s · Chart · - · starts on Chart",
        "2. t=4s · Chart · Dx · Code · Dx · Code got an ICD-10 code",
        "3. t=6s · ? · - · downloaded a document"]) + "\n"
    _, _, steps = dt.parse(md)
    assert steps[1]["control"] == "Dx · Code" and steps[1]["what"].startswith("Dx · Code got ")
    d = dt.draft("F", steps, "x")
    assert d["golden"][0]["field"] == "Dx · Code"
    assert d["step_by_step"][2].startswith("On Chart:")                 # no screen named: the previous one


@pytest.mark.parametrize("lines,rows,golden", [
    # same frame: screen change + list falling = one removal; a later frame's fall is a second one
    (["2. t=2s · Item · - · opened Item; 1 line(s) gone (a row left the list)",
      "3. t=2s · Item · Rows · 'Rows' fell by 1: a row left the list",
      "4. t=40s · List · Rows · 'Rows' fell by 1: a row left the list"], [2, 4], 2),
    # adjacent after thinning but a different frame: two removals
    (["2. t=12s · Item · - · opened Item; 1 line(s) gone (a row left the list)",
      "3. t=40s · Item · Rows · 'Rows' fell by 1: a row left the list"], [2, 3], 2),
    # a plain screen change and the fall in its frame: the eval goes on the screen change, no extra golden step
    (["2. t=5s · Item · - · opened Item",
      "3. t=5s · Item · Rows · 'Rows' fell by 1: a row left the list"], [2], 1),
    # one removal seen in two lists in one frame
    (["2. t=7s · List · Ref · 'Ref' fell by 1: a row left the list",
      "3. t=7s · List · Mine · 'Mine' fell by 1: a row left the list"], [2], 1),
])
def test_removal_counted_once_per_frame(lines, rows, golden):
    md = HEAD.format(v="F", k="workflow") + "\n".join(["1. t=0s · List · - · starts on List"] + lines) + "\n"
    d = dt.draft("F", dt.parse(md)[2], "x")
    assert d["row_actions_trace_steps"] == rows and len(d["golden"]) == golden
    assert sorted(e["trace_step"] for e in d["evals"] if "wrong record" in e["why"]) == rows


def test_dialog_title_holding_the_separator():
    md = HEAD.format(v="F", k="workflow") + "1. t=0s · s1 · - · starts on s1\n" + \
        "2. t=1s · s1 · Pt · Summary · a dialog or panel appeared 'Pt · Summary'\n"
    _, _, steps = dt.parse(md)
    assert steps[1]["control"] == "Pt · Summary" and steps[1]["what"].startswith("a dialog or panel appeared")


def test_search_box_gets_no_eval_stub_and_the_note_reads_as_draft():
    md = HEAD.format(v="F", k="workflow") + "1. t=0s · List · - · starts on List\n" + \
        "2. t=3s · List · Search patients · Search patients got free text (2 words)\n" + \
        "3. t=5s · List · Reason · Reason got free text (2 words)\n"
    d = dt.draft("F", dt.parse(md)[2], "x")
    assert [e["trace_step"] for e in d["evals"]] == [3]               # the query box is no saved state
    assert len(d["golden"]) == 2 and d["golden"][0]["hint"] == "fill"
    assert d["note"].startswith("TODO:")                               # a note left in a finished task is caught


def test_search_branch_only_for_a_free_text_query_label():
    md = HEAD.format(v="F", k="workflow") + "1. t=0s · List · - · starts on List\n" + \
        "2. t=3s · List · Filter by status · Filter by status got the option or text 'Open'\n" + \
        "3. t=5s · List · Saved search name · Saved search name got free text (2 words)\n"
    d = dt.draft("F", dt.parse(md)[2], "x")
    assert [e["trace_step"] for e in d["evals"]] == [2, 3] and "option" in d["golden"][0]
