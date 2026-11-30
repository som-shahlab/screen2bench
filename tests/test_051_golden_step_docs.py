"""The builders' reference for golden steps (formats.md, tasks.md) states the rules the
walker enforces: a copy hidden only visually, inert included, is a twin; one enabled control among disabled twins
resolves with a WARN; select names an option by its shown label; fill types key by key (a rewritten value WARNs, a
segmented native date or time input is RED)."""
import re
from pathlib import Path

BC = Path(__file__).resolve().parents[1] / "bench-clone"
WALKER = (BC / "skills" / "validate-benchmark" / "scripts" / "walk_golden.py").read_text()
FORMATS = (BC / "skills" / "clone-from-videos" / "references" / "formats.md").read_text()
TASKS = (BC / "skills" / "build-environment" / "references" / "tasks.md").read_text()


def flat(s):
    return " ".join(s.split())


def section():
    m = re.search(r"^## How the replay reads a golden step.*?\n(.*?)(?=^## |\Z)", FORMATS, re.M | re.S)
    assert m
    return flat(m.group(1))


def test_hidden_copies_are_twins_in_the_walker_and_the_references():
    s = section()
    assert "inert is not enough" in WALKER and "inert is not enough" in s and "inert ones included" in s
    assert "are not counted" not in s and "are not counted" not in flat(TASKS)
    assert "inert, is a twin too" in flat(TASKS)


def test_one_enabled_control_among_disabled_twins_resolves_with_a_warn():
    assert "the step resolves to the one enabled control" in WALKER
    assert "exactly one of them is enabled and the rest are disabled twins, the step resolves to the enabled one with a WARN" in section()


def test_select_and_typed_input_rules():
    s = section()
    assert "picks an option by the text it shows: the label, never the value" in WALKER
    assert "names the option by the label it shows, never the value behind it" in s
    kinds = re.search(r"^SEGMENTED = \((.*)\)$", WALKER, re.M).group(1)
    for k in re.findall(r"'([\w-]+)'", kinds):
        assert k in s
    assert "splits its value into segments" in WALKER and "splits its value into segments" in s
    assert "the field changed the typed text" in WALKER and "other text than the golden's prints a WARN" in s
