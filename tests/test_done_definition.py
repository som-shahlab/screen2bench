"""ONE definition of done, word for word the same everywhere the model reads it, and no plugin text that contradicts
it (such as "the build is not done" on every gate line, "write State: ACTIVE" in stage 1 with DONE only in stage 5, or
a build deadline at minute 75; mixed signals leave the model asking the user instead of deciding). Python is checked
by its string literals (comments and docstrings are not model text), Markdown and JS by every line.
"""
import ast
import json
import re
import subprocess
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
HOOKS = PLUGIN / "hooks"
SKILL = PLUGIN / "skills" / "clone-from-videos"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(SKILL / "scripts"))
import guides  # noqa: E402
import holds  # noqa: E402
import session_context  # noqa: E402

CONTRADICTS = re.compile(r"not done|State: ACTIVE|minute 75", re.I)
# the interactive (non-solo) NOW.md template: its own state vocabulary, never shown to a solo build
NOW_TEMPLATE = {SKILL / "references" / "intake.md", SKILL / "scripts" / "status.py"}


def _solo(tmp_path, minute=101.0):
    r = tmp_path / "ws"
    (r / "clone" / "private").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120}))
    (r / "clone" / "private" / "brief.md").write_text("- T01 · workflow · 1 screen(s) · x\n")
    (r / "clone" / "private" / "build_start").write_text(f"{time.time() - minute * 60:.0f}\n")
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    return r


def test_the_done_definition_is_word_identical_everywhere(tmp_path):
    r = _solo(tmp_path)
    where = {
        "SKILL.md": (SKILL / "SKILL.md").read_text(),
        "playbook": guides.playbook(),
        # the card and the playbook are separate outputs; the playbook goes out in RULES_PARTS outputs
        "session card": session_context.card(r, "startup") + "".join(
            session_context.rules_card(r, k) for k in range(1, session_context.RULES_PARTS + 1)),
        "finish guide": guides.finish_text(r),
        "stage-5.md": (SKILL / "references" / "stage-5.md").read_text(),
    }
    flat = {k: " ".join(v.split()) for k, v in where.items()}
    # the definition (DONE) and how to write it (DONE_HOW) are word identical; between them each place says
    # when to stop in its own words (the scoreboard shows no gap you can still close). No release text: no wrap-up.
    missing = [k for k, v in flat.items() if guides.DONE not in v or guides.DONE_HOW not in v]
    assert missing == [], missing
    assert all(v.index(guides.DONE) < v.index(guides.DONE_HOW) for v in flat.values())
    assert guides.STOPPING in flat["finish guide"] and guides.STOPPING in flat["stage-5.md"]
    assert not any(re.search(r"wrap-up|70% of the stated time|time is short", v) for v in flat.values())


def _strings(f: Path):
    tree = ast.parse(f.read_text())
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            yield n.lineno, n.value
        elif isinstance(n, ast.JoinedStr):
            yield n.lineno, "".join(v.value for v in n.values if isinstance(v, ast.Constant))


def test_no_plugin_text_contradicts_the_done_definition():
    found = []
    for f in sorted(PLUGIN.rglob("*")):
        if not f.is_file() or "__pycache__" in f.parts or f in NOW_TEMPLATE:
            continue
        if f.suffix == ".py":
            found += [f"{f.relative_to(PLUGIN)}:{k}" for k, s in _strings(f) if CONTRADICTS.search(s)]
        elif f.suffix in (".md", ".js", ".sh", ".json"):
            found += [f"{f.relative_to(PLUGIN)}:{k}" for k, ln in
                      enumerate(f.read_text(errors="replace").splitlines(), 1) if CONTRADICTS.search(ln)]
    assert found == []


def test_no_question_hold_and_one_sentence_on_questions():
    assert not hasattr(holds, "QUESTION_TEXT") and not hasattr(holds, "asks_user")
    assert guides.playbook().count("Nobody answers questions: decide and note it under Open questions") == 1
    stage1 = (SKILL / "references" / "stage-1.md").read_text()
    assert "Nobody answers questions" not in stage1
