"""Builders decide the recording-faithful default instead of returning "partial" with questions; --fix gives a type
with no code a build item and a coded type no walk reaches a reach item, in its owner's fix brief."""
import json
import sys
from pathlib import Path

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
import fanout  # noqa: E402
from test_fanout import git, proj  # noqa: E402,F401  (fixture)


def test_the_builder_brief_and_agent_say_when_partial_applies_and_what_to_decide():
    for fix in (False, True):
        b = fanout.brief(Path("/w"), "build-g1", [], {}, {}, {}, 9121, fix, d={})
        assert '"decided"' in b and '"seed"' in b
        assert "`partial` ONLY when a type of yours has no code" in b
        assert "a missing seed field (the recorded value, verbatim)" in b and "field, screen and frame" in b
    md = (BC / "agents" / "builder.md").read_text()
    assert "`partial` only when a type of yours has no code" in md and "`decided`" in md and "`seed`" in md


def test_fix_briefs_get_a_build_item_for_a_type_with_no_code_and_a_reach_item_for_an_unreached_one(proj, capsys):
    fanout.main([str(proj)])
    groups = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text())
    own = {t: g for g, ts in groups.items() for t in ts}
    # T02 is registered in its owner's file; T01 has no code anywhere
    (proj / "app" / "screens" / f"{own['T02']}.js").write_text(
        "// T02\nbench.screen({path: '/pb', title: 'B', render: () => '<h1>B</h1>'});\n")
    git(proj, "add", "-A")
    git(proj, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "t02")
    head = git(proj, "rev-parse", "HEAD")
    ev = proj / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"built-{head}.json").write_text(json.dumps({"head": head, "types": {
        f"T{t:02d}": {"built": t > 2, "share": 1.0 if t > 2 else 0.0} for t in range(1, 7)}}))
    assert fanout.main([str(proj), "--fix"]) == 0
    b1 = (proj / "clone" / "private" / "fanout" / f"fix-{own['T01']}.md").read_text()
    b2 = (proj / "clone" / "private" / "fanout" / f"fix-{own['T02']}.md").read_text()
    assert "Build T01 (s001)" in b1 and "has no code" in b1
    assert "Reach T02 (s002)" in b2 and "no recorded entry" in b2  # the fixture records no step into s002
    assert "Build T02" not in b2 and "Reach T01" not in b1
