"""0.53.1 (B27, REACH): c15 PA (0.52.8): fanout --task-units printed task-1 and task-2; the lead deferred them and
spent 20+ minutes repairing the anchors itself while the builders-running line said only "do the lead's work: tasks".
agent_guard now records which brief each task-builder launch reads, and the builders-running text (short and full)
names every printed task-<n> unit that was never launched and has not returned."""
import json
import sys
import time
from pathlib import Path

P = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(P / "hooks"))
sys.path.insert(0, str(P / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
import agent_guard  # noqa: E402
import build_hold  # noqa: E402
import holds  # noqa: E402
import worklist  # noqa: E402
from test_0523_task_units import _proj  # noqa: E402

AGENT = {"id": "a1", "type": "local_agent", "status": "running", "description": "fix-g2"}


def _briefs(r, *units):
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo"}))   # every build has one (clone_root)
    d = r / "clone" / "private" / "fanout"
    d.mkdir(parents=True, exist_ok=True)
    for u in units:
        (d / f"{u}.md").write_text("brief")


def _launch(r, unit):
    prompt = f"Read {r}/clone/private/fanout/{unit}.md and do exactly what it says; it is your whole brief."
    agent_guard._note({"cwd": str(r)}, "bench-clone:task-builder", {"description": unit, "prompt": prompt})


def test_printed_units_stay_named_until_launched_or_returned(tmp_path):
    r = _proj(tmp_path)
    _briefs(r, "task-1", "task-2", "task-10", "task-a-1", "task-critic")   # repair and critic briefs are not units
    assert worklist.unspawned_units(r) == ["task-1", "task-2", "task-10"]
    _launch(r, "task-1")
    assert worklist.unspawned_units(r) == ["task-2", "task-10"]
    rep = r / "clone" / "notes" / "reports" / "task-2.md"
    rep.parent.mkdir(parents=True)
    rep.write_text("done")
    assert worklist.unspawned_units(r) == ["task-10"]


def test_a_brief_rewritten_after_the_launch_is_named_again(tmp_path):
    r = _proj(tmp_path)
    _briefs(r, "task-1")
    _launch(r, "task-1")
    holds.update(r, "spawned:unit:task-1", lambda _: time.time() - 600)   # launched 10 min before the new brief
    assert worklist.unspawned_units(r) == ["task-1"]


def test_the_builders_running_text_names_them_short_and_full(tmp_path):
    r = _proj(tmp_path)
    _briefs(r, "task-1", "task-2")
    line = build_hold.unspawned_line(r)
    assert "Not started yet: task-1, task-2" in line and "bench-clone:task-builder" in line
    _launch(r, "task-1")
    _launch(r, "task-2")
    assert build_hold.unspawned_line(r) == ""
    src = Path(build_hold.__file__).read_text()
    assert src.count("unspawned_line(root)") >= 3   # the short line and the full builder hold both carry it
