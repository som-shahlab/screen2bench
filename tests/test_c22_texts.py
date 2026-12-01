"""0.59.0 texts: the plugin's agents, skills, references, workflows and README carry no rule that hides, invents,
masks, shifts, aliases or neutralises a recorded value; each such rule now reads copy-as-recorded. The repository README
describes the plugin rather than instructing builders, so it is checked for the statement that values are copied
as recorded instead. The survivor asserts fail if the kept guidance is deleted."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "bench-clone"
WF = PLUGIN / "workflows"
DRY = PLUGIN / "skills" / "clone-from-videos" / "scripts" / "wf_dryrun.mjs"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")

TEXTS = (sorted(PLUGIN.glob("agents/*.md")) + sorted(PLUGIN.glob("skills/*/SKILL.md"))
         + sorted(PLUGIN.glob("skills/*/references/*.md")) + [WF / "build.js", WF / "check.js", PLUGIN / "README.md",
                                                               PLUGIN / "defaults.example.md"])
HIDING = re.compile(r"(?i)surrogat|scrub|alias|de-?identif|\bdeid|personal[ -]data|privacy|brand_scan|orgword|"
                    r"wordmark|neutral (logo|name|mark)|written new|differ by design|\"data value\"|pd_draft|<PD>|"
                    r"phi-reviewer|carry_over|real (name|people)")
COPY = "copy every recorded"
CRITIC = "a recorded value the clone shows differently; rows added after the recorded ones and task-seeded records are not defects"


def _text(p: Path) -> str:
    return " ".join(p.read_text().split())


def test_no_text_hides_a_recorded_value():
    hits = [f"{p.relative_to(REPO)}:{k}: {m.group(0)}" for p in TEXTS
            for k, ln in enumerate(p.read_text().splitlines(), 1) for m in [HIDING.search(ln)] if m]
    assert hits == []


def test_the_readme_says_values_are_copied_as_recorded():
    assert "does not de-identify, mask or replace them" in _text(REPO / "README.md")


def test_the_phi_reviewer_agent_is_gone():
    assert not (PLUGIN / "agents" / "phi-reviewer.md").exists()
    assert (PLUGIN / "agents" / "task-builder.md").is_file() and (PLUGIN / "agents" / "task-critic.md").is_file()


def test_builders_and_the_seed_copy_recorded_values():
    for p in (PLUGIN / "agents" / "builder.md", WF / "build.js",
              PLUGIN / "skills" / "clone-from-videos" / "references" / "lessons.md"):
        t = _text(p).lower()
        assert COPY in t and "invent only rows that no recording shows" in t, p
    formats = _text(PLUGIN / "skills" / "clone-from-videos" / "references" / "formats.md")
    assert "the first rows the first screen lists copy its recorded rows exactly" in formats
    assert "extra rows go after the recorded rows" in formats
    # survivor: the People line (recorded people, then extra rows) stays word for word
    assert "People: the brief's list (recorded people in order, then extra rows), copied exactly." in formats
    skill = _text(PLUGIN / "skills" / "clone-from-videos" / "SKILL.md")
    assert skill.count("the recorded header and product mark text") == 2
    assert "Port goals** stay verbatim (intake question 1)." in _text(
        PLUGIN / "skills" / "build-environment" / "references" / "healthcare.md")


def test_critics_list_recorded_values_and_data_value_closes_nothing():
    refs = PLUGIN / "skills" / "clone-from-videos" / "references"
    for p in (PLUGIN / "agents" / "critic.md", refs / "fidelity_review.md", refs / "screen-loop.md"):
        assert CRITIC in _text(p), p
    fr = _text(refs / "fidelity_review.md")
    close = fr[fr.index("the reasons that close an item:"):fr.index("Any other reason leaves the item open")]
    assert "data value" not in close and '"already right"' in close and '"frame pairing defect"' in close


def _dry(script, tmp_path, fixture=None):
    a = tmp_path / "args.json"
    a.write_text(json.dumps({"project": "/p/proj", "plugin": "/p/plug", "videos": ["tour"], "cap": 3, "n_tasks": 1}))
    cmd = [NODE, str(DRY), str(WF / script), str(a)]
    if fixture is not None:
        f = tmp_path / "fixture.json"
        f.write_text(json.dumps(fixture))
        cmd += ["--fixture", str(f)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr + p.stdout[-2000:]
    return json.loads(p.stdout)


@needs_node
def test_the_check_workflow_runs_the_ship_check(tmp_path):
    out = _dry("check.js", tmp_path)
    labels = [c["label"] for c in out["calls"]]
    assert "ship-gate" in labels and not any("privacy" in x for x in labels)
    ship = next(c for c in out["calls"] if c["label"] == "ship-gate")
    blob = json.dumps(ship)
    assert "/p/plug/skills/validate-benchmark/scripts/ship_check.sh" in blob and "privacy" not in blob.lower()
    assert out["result"]["ship"].startswith("GREEN") and "privacy" not in out["result"]


@needs_node
def test_no_build_unit_is_told_to_hide_values(tmp_path):
    catalog = {"unit": "catalog", "status": "committed", "sha": "c0ffee1", "questions": [], "notes": "",
               "groups": [{"id": "g", "screens": [{"id": "s1", "route": "/"}]}],
               "tasks": [{"id": "T1", "recorded": False, "screens": ["s1"]}]}
    out = _dry("build.js", tmp_path, {"catalog": catalog})
    blob = json.dumps(out["calls"])
    assert not HIDING.search(blob)
    seed = next(c for c in out["calls"] if c["label"] == "seed")
    assert "every recorded value copied exactly as the frame shows it" in json.dumps(seed)


def test_version_and_descriptions():
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    assert plugin["version"] == market["metadata"]["version"] == "0.59.3"
    assert "de-identified" not in plugin["description"] and "de-identified" not in json.dumps(market)
    raw = (REPO / "CHANGELOG.md").read_text()
    assert re.search(r"^## (\S+)", raw, re.M).group(1) == "0.59.3"
    log = " ".join(raw.split())
    assert "with the personal-data hiding removed: recorded values ship verbatim." in log
    for change in ("the DONE hold reads the gates result (server, check_env, ship)", '"data value" is no longer a critic close reason',
                   "the privacy-reviewer item and its DONE reason are gone", "compares values as one token"):
        assert change in log
