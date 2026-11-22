"""A plugin change without a version bump never reaches users: `claude plugin update` keys its cache on the version
(the installed 0.3.0 cache kept the Oct 4 copy, missing three hooks and three scripts). Fail until it is bumped."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "bench-clone" / ".claude-plugin" / "plugin.json"
MARKET = REPO / ".claude-plugin" / "marketplace.json"


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True).stdout.strip()


def test_marketplace_matches_plugin_version():
    assert json.loads(MARKET.read_text())["metadata"]["version"] == json.loads(PLUGIN.read_text())["version"]


def test_changed_plugin_has_bumped_version():
    top = _git("rev-parse", "--show-toplevel")
    last = _git("log", "-G\"version\"", "--format=%H", "-1", "--", str(PLUGIN)) if top else ""
    if not last:
        pytest.skip("no git history for plugin.json (shallow or exported copy)")
    rel = str(PLUGIN.relative_to(Path(top)))
    then = json.loads(_git("show", f"{last}:{rel}"))["version"]
    now = json.loads(PLUGIN.read_text())["version"]
    if now != then:
        return  # bumped (committed or not)
    changed = [p for p in _git("diff", "--name-only", last, "--", str(PLUGIN.parents[1])).splitlines() if p != rel]
    changed += [p for p in _git("ls-files", "--others", "--exclude-standard", str(PLUGIN.parents[1])).splitlines()]
    assert not changed, (f"bench-clone changed since version {then} was set ({len(changed)} file(s), e.g. "
                         f"{changed[:3]}): bump version in plugin.json and marketplace.json, then users run "
                         "`claude plugin update bench-clone@bench-clone`")
