"""sweep_controls NAMED: a control whose aria-label differs from its own visible text or <label> text is RED.

    python3 -m pytest -q tests/test_051_checks_names.py
"""
from __future__ import annotations

import re

import pytest

from test_check_scripts import dev_task, needs_zoo, project, result, run, serve, zoo_copy

import sweep_controls as swc  # noqa: E402  (scripts dir is on sys.path via test_check_scripts)

NAV = '      <a href="/settings" data-nav id="nav-settings">Settings</a>\n'
ON = "onclick=\"this.dataset.n=(+this.dataset.n||0)+1;document.getElementById('nm-out').textContent='clicked '+this.dataset.n\""


@pytest.mark.parametrize("al, own, named", [
    ("Alpha", "* Alpha Beta", True),       # a shorter aria-label than the field's <label>
    ("Alpha Beta", "* Alpha Beta", False),  # a lone required '*' aside, equal
    ("Alpha Beta", "Alpha Beta:", False),   # a trailing ':' aside
    ("Alpha Beta", "Alpha Beta *", False),
    ("Save", "SAVE", False),                # case aside
    ("Save", "  Save \n", False),           # spacing aside
    ("Close", "x", False),                  # a glyph names nothing: icon-only
    ("Close", "×", False),
    ("Next", "→", False),
    ("More", "...", False),
    ("Print", "", False),                   # no own text: icon-only
    ("", "Save", False),                    # no aria-label: one name
    ("Open record", "Open", True),          # differs: two names
])
def test_name_split_rule(al, own, named):
    row = {"route": "/", "state": "clean", "control": al or own, "role": "button", "label": "ANSWERED", "detail": "",
           "aria": "button", "al": al, "own": own}
    got = swc.name_split(row)
    assert (got is not None) == named, got
    if named:
        assert got["label"] == "NAMED" and "NAMED" in swc.RED_LABELS
        assert got["detail"].startswith("named twice: remove the aria-label or make it equal the visible text")


def test_rows_without_a_found_control_are_never_named():
    assert swc.name_rows({"route": "/", "state": "clean", "control": "X", "label": "ERROR", "detail": ""}) == []


@needs_zoo
def test_sweep_reds_a_field_named_twice_and_nothing_else(tmp_path):
    extra = (
        '      <label for="nm-a"><span>*</span> Alpha Beta</label><select id="nm-a" aria-label="Alpha">'
        '<option>one</option><option>two</option></select>\n'
        '      <label for="nm-b"><span>*</span> Gamma Delta</label><select id="nm-b"><option>one</option></select>\n'
        f'      <button type="button" id="nm-print" aria-label="Print" {ON}>'
        '<span aria-hidden="true">&#9113;</span></button>\n'
        f'      <button type="button" id="nm-close" aria-label="Close" {ON}>x</button>\n'
        f'      <button type="button" id="nm-save" aria-label="Save" {ON}>SAVE</button>\n'
        # icon buttons whose tooltip text sits under a hidden or transparent ancestor: not visible text
        f'      <button type="button" id="nm-del" aria-label="Delete" {ON}><span aria-hidden="true">&#10005;</span>'
        '<span hidden><span>Delete this record permanently</span></span></button>\n'
        f'      <button type="button" id="nm-arc" aria-label="Archive" {ON}><span aria-hidden="true">&#9636;</span>'
        '<span style="display:none"><b>Archive this record now</b></span></button>\n'
        f'      <button type="button" id="nm-pin" aria-label="Pin" {ON}><span aria-hidden="true">&#9679;</span>'
        '<span style="opacity:0"><i>Pin this record to the top</i></span></button>\n'
        '      <span id="nm-out"></span>\n')
    zoo = zoo_copy(tmp_path, {"app/index.html": [(NAV, NAV + extra)]})
    root = project(tmp_path, [dev_task("zoo-easy-1")])
    with serve(zoo) as base:
        rc, out = run("sweep_controls.py", root, base, "--route", "/settings")
    named = [ln for ln in out.splitlines() if re.match(r"^\S+\s+NAMED\s", ln)]   # the rows table
    # fires: the select whose aria-label is shorter than its <label> text; RESULT RED
    assert rc != 0 and result(out).startswith("RESULT: RED"), out
    assert any("Alpha" in ln and "'* Alpha Beta'" in ln for ln in named), out
    # no NAMED for the field without an aria-label, the icon button, 'x' read as Close, Save on SAVE, or the icon
    # buttons whose only text is a hidden ([hidden], display:none) or transparent tooltip
    assert len(named) == 1 and "named twice: 1" in out, named
    for nm in ("Gamma Delta", "Print", "Close", "Save", "Delete", "Archive", "Pin"):
        assert not any(nm in ln for ln in named), (nm, named)
