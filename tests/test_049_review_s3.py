"""Fanout --fix reads `// Tnn` code markers across all of app/ (as the scoreboard does), and
gives a Reach item a place only when the recording shows an entry; with none it says "no recorded entry" and asks for
no invented control."""
import json
import sys
from pathlib import Path

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
import fanout  # noqa: E402
from test_fanout import git, proj  # noqa: E402,F401  (fixture)


def _fix_briefs(proj, steps: str | None) -> tuple[str, str]:
    fanout.main([str(proj)])
    groups = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text())
    own = {t: g for g, ts in groups.items() for t in ts}
    (proj / "app" / "shared.js").write_text("// T01\nbench.screen({path: '/pa', render: () => '<h1>A</h1>'});\n")
    (proj / "app" / "screens" / f"{own['T02']}.js").write_text(
        "// T02\nbench.screen({path: '/pb', title: 'B', render: () => '<h1>B</h1>'});\n")
    if steps is not None:
        (proj / "clone" / "private" / "steps").mkdir(parents=True, exist_ok=True)
        (proj / "clone" / "private" / "steps" / "v1.md").write_text(steps)
    git(proj, "add", "-A")
    git(proj, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "t")
    head = git(proj, "rev-parse", "HEAD")
    ev = proj / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"built-{head}.json").write_text(json.dumps({"head": head, "types": {
        f"T{t:02d}": {"built": t > 2, "share": 1.0 if t > 2 else 0.0} for t in range(1, 7)}}))
    assert fanout.main([str(proj), "--fix"]) == 0
    rd = lambda t: (proj / "clone" / "private" / "fanout" / f"fix-{own[t]}.md").read_text()  # noqa: E731
    return rd("T01"), rd("T02")


def test_a_type_coded_in_a_shared_file_gets_no_build_item(proj):
    b1, _ = _fix_briefs(proj, None)
    assert "Build T01" not in b1  # old: "Build T01 ... no code in app/screens/<g>.js" though app/shared.js codes it


def test_a_reach_item_names_the_recorded_entry_or_says_there_is_none(proj):
    _, b2 = _fix_briefs(proj, None)
    assert "Reach T02 (s002)" in b2 and "no recorded entry" in b2
    assert "Add a working link" not in b2  # old: asked for an entry with no place to put it


def test_a_reach_item_with_a_recorded_entry_names_it(proj):
    _, b2 = _fix_briefs(proj, "1. t=0:01 · s001 · open list\n2. t=0:03 · s002 · open record\n")
    assert "Reach T02 (s002)" in b2 and "Add a working link or entry from where the recording enters it" in b2
    assert "s001" in b2.split("Reach T02", 1)[1].split("\n", 1)[0]
