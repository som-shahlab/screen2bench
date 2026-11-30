"""walk_golden's screen coverage: a built screen a workflow recording goes through must be on some golden path."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench-clone" / "skills" / "validate-benchmark" / "scripts"))
import walk_golden as wg  # noqa: E402


@pytest.mark.parametrize("url,shape", [
    ("http://h/patient/P15/review/doc-2025-12-20?x=1", "/patient/*/review/*"),
    ("/patient/:id/coverage", "/patient/*/coverage"),
    ("http://h/#/invoice/CLM-1/remit", "/invoice/*/remit"),
    ("http://h/", "/"),
    ("`/orders`", "/orders"),
])
def test_route_shape_wildcards_record_ids(url, shape):
    assert wg.route_shape(url) == shape


TABLE = "| Screen | Type | Route |\n|---|---|---|\n| s001 | Worklist | `/` |\n| s007 | Diagnoses | `/patient/:id/diagnoses` |\n" \
        "| s017 | Variant | not built as a separate route |\n"
LINES = "s001 | / | worklist\ns003 | /patient/P15/review | chart review\n"


def project(tmp_path, screens, status="", tasks=(), seed=None):
    (tmp_path / "clone" / "trace").mkdir(parents=True)
    (tmp_path / "clone" / "trace" / "screens.md").write_text(screens)
    st = tmp_path / "clone" / "private" / "steps"
    st.mkdir(parents=True)
    (st / "S2_workflow_1.md").write_text("# S2_workflow_1 (workflow recording): its steps\n"
                                        "1. t=1s · s001 · - · starts on s001\n2. t=4s · s007 · - · opened s007\n"
                                        "3. t=6s · s017 · - · opened s017\n4. t=8s · s003 · - · opened s003\n")
    (st / "S1_tour.md").write_text("# S1_tour (tour recording): its steps\n1. t=1s · s009 · - · opened s009\n")
    (tmp_path / "STATUS.md").write_text(status)
    (tmp_path / "clone" / "tasks").mkdir()
    for t in tasks:
        (tmp_path / "clone" / "tasks" / f"{t['id']}.json").write_text(json.dumps(t))
    if seed is not None:
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "seed.json").write_text(json.dumps(seed))
    return tmp_path


@pytest.mark.parametrize("screens,visited,status,missing", [
    (TABLE, ["/"], "", ["s007"]),                                   # built, walked by the recording, no task
    (TABLE, ["/", "/patient/*/diagnoses"], "", []),
    (TABLE, ["/"], "- s007 left out: the recording only glances at it\n", []),  # named with a reason
    (LINES, ["/"], "", ["s003"]),                                   # 'sNNN | route | ...' format, example id in route
    (LINES, ["/", "/patient/*/review"], "", []),
])
def test_screen_coverage_reds_each_built_workflow_screen_no_golden_path_shows(tmp_path, screens, visited, status,
                                                                             missing):
    root = project(tmp_path, screens, status)
    red = wg.screen_coverage(root, {"t1": visited, "t2": ["/"]}, lambda *_: None)
    assert [r.split()[2] for r in red] == missing, red


DIALOG = TABLE.replace("`/patient/:id/diagnoses`", "`/patient/:id/diagnoses/add` (dialog)")
SLUG = TABLE.replace("`/patient/:id/diagnoses`", "`/payer/:slug/claims`")
NAMED = SLUG.replace("`/payer/:slug/claims`", "`/patient/jdoe/diagnoses`")
SEED = {"patients": {"jdoe": {"id": "jdoe"}, "asmith": {"id": "asmith"}}}
GOLD = [{"id": "t1", "golden": [{"click": "Diagnoses"}, {"click": "Add", "milestone": "Add a code"}],
         "milestones": [{"name": "Add a code", "kind": "path",
                         "trace": {"video": "S2_workflow_1", "frame": "x_t00050"}}]}]


@pytest.mark.parametrize("screens,visited,tasks,seed,missing", [
    (TABLE.replace("`/patient/:id/diagnoses`", "`/patient/:id/diagnoses` (tab)"), ["/", "/patient/*/diagnoses"], (),
     None, []),                                                     # a note after the route cell
    (SLUG, ["/", "/payer/aetna/claims"], (), None, []),            # a slug the golden path's record uses
    (SLUG, ["/", "/payer/new/claims"], (), None, []),
    (SLUG.replace("| s001 | Worklist | `/` |", "| s001 | Worklist | `/payer/new/claims` |"), ["/payer/new/claims"],
     (), None, ["s007"]),                                           # a word another screen routes is no record
    (NAMED, ["/", "/patient/asmith/diagnoses"], (), SEED, []),     # listed with one record, walked on another
    (NAMED, ["/", "/patient/asmith/diagnoses"], (), None, ["s007"]),
    (DIALOG, ["/", "/patient/*/diagnoses"], GOLD, None, []),       # a dialog the click opens without its URL: trace
    (DIALOG, ["/", "/patient/*/diagnoses"], [{**GOLD[0], "milestones": [{"name": "s007 open"}]}], None, []),
    (DIALOG, ["/", "/patient/*/diagnoses"], [{**GOLD[0], "id": "t9"}], None, ["s007"]),  # an unwalked task's
])
def test_screen_coverage_counts_what_the_golden_walk_shows(tmp_path, screens, visited, tasks, seed, missing):
    root = project(tmp_path, screens, tasks=tasks, seed=seed)
    red = wg.screen_coverage(root, {"t1": visited, "t2": ["/"]}, lambda *_: None)
    assert [r.split()[2] for r in red] == missing, red


def test_screen_coverage_waits_for_a_full_walk_and_skips_projects_without_a_trace(tmp_path):
    root = project(tmp_path, TABLE)
    assert wg.screen_coverage(root, {"t1": ["/"], "t2": None}, lambda *_: None) == []
    assert wg.screen_coverage(tmp_path / "clone", {"t1": ["/"]}, lambda *_: None) == []
