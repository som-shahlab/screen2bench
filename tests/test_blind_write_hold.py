"""Outcome rule: a Bash write the hook cannot read before it runs (python/node, sed -i, cp/mv, a redirect of a
file) is assessed on the files as they are; once shared app code shows 2+ types, the next such lead write to ANY app
file outside app/screens is refused, not only a write to a file that already shows one of them."""
import pytest

from test_fanout_hold_shared_file import look_guard, proj, ui  # noqa: F401  (fixture: solo build, 4 types, shell app.js)




def _blind(proj, kind, rel):
    f = proj / rel
    TMP = proj / 'probe_view.js'
    TMP.write_text('// probe\n')
    return {
        "python": f"python3 - <<'EOF'\nfrom pathlib import Path\nPath('{f}').write_text(open('{TMP}').read())\nEOF",
        "node": f"node -e \"require('fs').writeFileSync('{f}', require('fs').readFileSync('{TMP}', 'utf8'))\"",
        "cp": f"cp {TMP} {f}",
        "redirect": f"cat {TMP} > {f}",
        "sed": f"sed -i '' 's/shell/shell/' {f}",
    }[kind]


@pytest.mark.parametrize("kind", ["python", "node", "cp", "redirect", "sed"])
def test_blind_write_after_two_types_on_disk_is_refused_on_any_shared_file(proj, kind):
    # step 1: a blind write leaves T01+T02 screen code in app/app.js; judged on the file as it was (shell only): allowed
    assert look_guard.bash_refusal(_blind(proj, "python", "app/app.js"), str(proj), proj) is None
    (proj / "app" / "app.js").write_text(ui(1, 2))  # what it wrote
    (proj / "app" / "index.html").write_text("<!-- shell -->\n")
    # step 2: the next lead screen write goes to a NEW file (or one that shows no type yet): must be refused
    rel = "app/index.html" if kind == "sed" else "app/views.js"
    why = look_guard.bash_refusal(_blind(proj, kind, rel), str(proj), proj)
    assert why and "T01, T02" in why and "fanout.py" in why


@pytest.mark.parametrize("kind", ["python", "cp", "sed"])
def test_blind_write_with_one_type_on_disk_stays_open(proj, kind):
    (proj / "app" / "app.js").write_text(ui(1))  # a small app's home screen in the shell is allowed
    (proj / "app" / "index.html").write_text("<!-- shell -->\n")
    rel = "app/index.html" if kind == "sed" else "app/views.js"
    assert look_guard.bash_refusal(_blind(proj, kind, rel), str(proj), proj) is None
    assert look_guard.bash_refusal(_blind(proj, kind, rel), str(proj), proj, subagent=True) is None
