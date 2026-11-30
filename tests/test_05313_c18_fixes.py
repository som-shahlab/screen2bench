"""0.53.20 (0.53.2 + the two c18 defect fixes): the two c18 defects. (A) the workspace's tasks link went uncommitted and was moved away, so graders read no
tasks: quick_prepare commits it with the scaffold and the guard refuses moving or removing it. (B) no screen was
registered at /, so the start page showed the router's fallback and the crawler reached one state: check_env always
renders / and reds the fallback page."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(PLUGIN / "hooks"))
sys.path.insert(0, str(PLUGIN / "skills" / "validate-benchmark" / "scripts"))
import check_env  # noqa: E402
import guard  # noqa: E402

TASKS_WHY = "tasks link"


# ---------------------------------------------------------------- (A) guard: the tasks link stays

@pytest.mark.parametrize("cmd", ["mv tasks .trash/tasks-old", "mv ./tasks/ elsewhere", "unlink tasks",
                                 "git status && mv -f tasks /tmp/x"])
def test_moving_or_unlinking_the_tasks_link_is_refused(cmd):
    why = guard.check(cmd, background=True)
    assert why and TASKS_WHY in why, why


@pytest.mark.parametrize("cmd", ["rm tasks", "ln -sfn elsewhere tasks", "ln --force -s x tasks"])
def test_removing_or_replacing_it_is_refused_with_the_tasks_advice(cmd):
    assert TASKS_WHY in (guard.check(cmd, background=True) or "")   # never the delete rule's "mv it to .trash/"


def test_creating_a_missing_link_is_allowed():
    assert guard.check("ln -s clone/tasks tasks", background=True) is None


@pytest.mark.parametrize("cmd", ["mv clone/tasks/a.json clone/tasks/b.json", "mv tasks/a.json .trash/",
                                 "ls tasks", "git mv tasks2 tasks3", "cat tasks/a.json"])
def test_task_files_and_other_paths_are_not_the_link(cmd):
    why = guard.check(cmd, background=True)
    assert not (why and TASKS_WHY in why), why


def test_the_rule_kept_the_delete_and_attribution_rules_in_their_slots():
    """check() treats two RULES positions specially (rm under .trash/ and git rm pass; attribution is matched
    case-insensitively in the whole command, heredocs included). A rule inserted ahead of them broke both."""
    assert "git\\s+clean" in guard.RULES[guard.RM_RULE][0]
    assert "Co-Authored-By" in guard.RULES[guard.ATTRIBUTION_RULE][0]
    assert guard.check("rm -rf .trash/old-screen", background=True) is None
    assert guard.check("git rm app/old.js", background=True) is None
    msg = "git commit -F - <<'EOF'\nfix\n\nco-authored-by: claude <x@y>\nEOF"
    assert "attribution" in (guard.check(msg, background=True) or "")


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def test_a_committed_tasks_link_is_stored_as_a_link(tmp_path):
    """What quick_prepare's scaffold commit adds: `tasks` -> clone/tasks, stored as a symlink (mode 120000), so a
    fresh checkout and every grader read the task files through it."""
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    (tmp_path / "tasks").symlink_to("clone/tasks")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "--", "tasks")
    assert _git(tmp_path, "ls-files", "-s", "tasks").startswith("120000 ")


def test_quick_prepare_commits_the_tasks_link_with_the_scaffold():
    src = (PLUGIN / "skills" / "clone-from-videos" / "scripts" / "quick_prepare.py").read_text()
    # only the LINK: a given tasks/ folder holds the request's raw task files and never enters history
    assert 'paths += ["tasks"] if (root / "tasks").is_symlink() else []' in src
    line = next(ln for ln in src.splitlines() if 'paths = [p for p in ("server.py"' in ln)
    assert '"tasks"' not in line


# ---------------------------------------------------------------- (B) check_env: / renders a screen

def test_the_start_page_is_always_rendered_first():
    assert check_env.start_first(["/cases", "/cases/:id"]) == ["/", "/cases", "/cases/:id"]
    assert check_env.start_first(["/cases", "/"]) == ["/", "/cases"]
    assert check_env.start_first([]) == ["/"]


def test_the_fallback_text_matches_the_app_template_verbatim():
    app = (PLUGIN / "skills" / "build-environment" / "assets" / "app-template" / "app" / "app.js").read_text()
    assert check_env.NOT_FOUND in app and check_env.NOT_FOUND_LINK in app


def _routes(monkeypatch, tmp_path, text: str) -> list[str]:
    def load(*_a, **k):
        k["timing"].update(cold=1.0, warm=1.0)
        return {"text": text, "overflow": (100, 100), "dups": []}, []
    monkeypatch.setattr(check_env, "load", load)
    return check_env.routes_check(None, {}, None, [], lambda *_: None, ["/"], tmp_path / "shots")


def test_the_routers_fallback_page_is_red(monkeypatch, tmp_path):
    red = _routes(monkeypatch, tmp_path, "Page not found\nBack to home")
    assert len(red) == 1 and red[0].startswith("route /: the router's fallback page"), red


def test_a_real_start_screen_passes(monkeypatch, tmp_path):
    assert _routes(monkeypatch, tmp_path, "Work queue\nOpen cases 12\nBack to home") == []
