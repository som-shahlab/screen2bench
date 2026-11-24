"""stage.py and next.py read quick_check's step lines as text. These tests pin that format so a reworded or renamed
step can never be misread silently (a line the reader cannot parse fails open)."""
import importlib.util
import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
QC = PLUGIN / "skills" / "clone-from-videos" / "scripts" / "quick_check.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _emitted_steps() -> set:
    """Every step name quick_check can put in its results, read from its source."""
    src = QC.read_text()
    names = set(re.findall(r'results\["([a-z_]+)"\]', src))
    names |= set(re.findall(r'timed\("([a-z_]+)"', src))
    names |= set(re.findall(r'"([a-z_]+)": \("RED"', src))  # screens_step's returns
    names |= set(re.findall(r'secs\["([a-z_]+)"\]', src))
    names |= {"ship"} if "results[stage.SHIP_STEP]" in src else set()  # the one step-name constant (stage.SHIP_STEP)
    return names


def test_every_step_quick_check_emits_has_a_summary_order():
    """The step list is read from quick_check's source, not a constant only this test used."""
    order = _load(QC, "qc_order").ORDER
    assert {"stub", "look", "style", "reach", "states", "walk_golden", "ship"} <= _emitted_steps()
    assert not _emitted_steps() - set(order), sorted(_emitted_steps() - set(order))




def test_quick_check_summary_line_format_is_pinned():
    # the one formatter the gate depends on; changing it requires changing stop_nudge.gate_lines in the same commit
    assert 'f"{k}: {v}" + (f" ({secs[k]:.0f}s)" if k in secs else "")' in QC.read_text()
