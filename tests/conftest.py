import pytest


@pytest.fixture(autouse=True)
def _launcher_block_cap(monkeypatch):
    """Tests model a launched build: the build launcher sets CLAUDE_CODE_STOP_HOOK_BLOCK_CAP=30 (the hook reads it,
    build_hold.block_cap); a test of the CLI default deletes it."""
    monkeypatch.setenv("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP", "30")


@pytest.fixture(autouse=True)
def _one_hook_process():
    """A test is one hook process: build_hold's freshness budget (VERDICTS_BUDGET_S) runs from its first _verdicts
    walk in the process, so each test starts its own clock."""
    import sys
    for m in list(sys.modules.values()):
        if isinstance(getattr(m, "_VERDICTS_T0", None), list):
            m._VERDICTS_T0.clear()


def pytest_configure(config):
    config.addinivalue_line("markers", "gates_hold: keep build_hold's hard-gate DONE hold (HEAD's gates result) on")


@pytest.fixture(autouse=True)
def _gates_green(request, monkeypatch):
    """Tests of the other DONE holds model a build whose hard gates are GREEN on HEAD (build_hold.gates_text);
    the gates hold's own tests carry @pytest.mark.gates_hold and read real results."""
    if request.node.get_closest_marker("gates_hold"):
        return
    import sys
    from pathlib import Path
    hooks = str(Path(__file__).resolve().parents[1] / "bench-clone" / "hooks")
    if hooks not in sys.path:
        sys.path.insert(0, hooks)
    import build_hold
    # gates_text takes privacy_text's slot (c22); before the hooks change merges, the old name is the one there
    name = "gates_text" if hasattr(build_hold, "gates_text") else "privacy_text"
    monkeypatch.setattr(build_hold, name, lambda *a, **k: "")
