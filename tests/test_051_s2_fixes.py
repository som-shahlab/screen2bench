"""A base server that does not answer, or an explicit --base-url that
serves an older commit, is never replayed on (replays run on servers started from the working tree and the log names
HEAD); the seed lives in data/ (data/seed.json read by server.py's seeded_state()) and the shell unit's stop scans
cover every seed module the server imports; deid_scan on a directory skips what never ships unless asked."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BC = ROOT / "bench-clone"
V = BC / "skills" / "verify-benchmark" / "scripts"
sys.path.insert(0, str(V))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import walk_golden as wg  # noqa: E402
from test_051_walker_parity import _health_server, _spy_spawns, project  # noqa: E402,F401
from test_051_fanout_shell import (git, privacy_project, proj, shell_commit, stop,  # noqa: E402,F401
                                   transcript, SERVER)


# ---------------------------------------------------------------- C3: the base server the replays run on
def _dead_url():
    import socket
    with socket.socket() as so:
        so.bind(('127.0.0.1', 0))
        return f'http://127.0.0.1:{so.getsockname()[1]}'   # closed again: nothing answers there


def test_a_base_server_that_does_not_answer_is_never_replayed_on(project, monkeypatch):
    root, _, head = project
    dead = _dead_url()
    cfg = json.loads((root / 'clone' / 'config.json').read_text())
    (root / 'clone' / 'config.json').write_text(json.dumps({**cfg, 'base_url': dead}))
    lines, served = [], {}
    started = _spy_spawns(monkeypatch)
    rows = wg.check_counterexamples(root, [], lines.append, served=served)
    assert not [r for r in rows if r['verdict'] == 'RED'], rows
    assert len(started) == 2 and wg._LIVE == [], started
    assert served['working_tree'] is True and dead not in served['urls'], served
    text = '\n'.join(lines)
    assert 'replaying only on servers started from the working tree' in text and 'does not answer' in text, text
    assert f'replay build: {head} on 2 server(s)' in text, text


def test_an_explicit_base_url_on_an_older_commit_is_replaced_by_working_tree_servers(project, monkeypatch):
    root, _, head = project
    unit, url = _health_server('feedface00+dirty')   # the verifier's server, started before the units committed
    try:
        lines, served = [], {}
        started = _spy_spawns(monkeypatch)
        rows = wg.check_counterexamples(root, [], lines.append, base_url=url, served=served)
        assert not [r for r in rows if r['verdict'] == 'RED'], rows
        assert len(started) == 2 and wg._LIVE == []
        assert served['working_tree'] is True and url not in served['urls'], served
        text = '\n'.join(lines)
        assert f'serves feedface00+dirty, not HEAD {head[:12]}' in text, text
        assert f'replay build: {head} on 2 server(s)' in text and 'feedface00' not in text.split('replay build:')[1]
    finally:
        unit.shutdown()


def test_check_tasks_names_head_when_the_base_server_is_dead(project, monkeypatch):
    import check_tasks
    root, _, head = project
    served = {'working_tree': True}
    assert check_tasks.tested_build(root, _dead_url(), True, served) == f'build: {head[:12]}'


# ---------------------------------------------------------------- the seed's place: data/, read by seeded_state()
SEED_MOD_SERVER = SERVER.replace('import json\n', 'import json\nimport seedmod  # noqa: F401\n', 1)


def test_the_shell_stop_scans_a_seed_module_the_server_imports(proj):
    privacy_project(proj)
    shell_commit(proj, {"records": [{"id": f"R{k}", "name": f"Row {k}", "notes": [{"text": "n"}]} for k in range(1, 5)]})
    (proj / "seedmod.py").write_text("PEOPLE = ['Quillborne Zarathex']\n")   # written and committed by the lead
    git(proj, "add", "seedmod.py")
    git(proj, "commit", "-q", "-m", "lead: seed module")
    (proj / "server.py").write_text(SEED_MOD_SERVER)
    git(proj, "commit", "-q", "-am", "unit:build-shell")
    out = stop(proj, transcript(proj, "build-shell"))
    assert out and out["decision"] == "block", out
    assert "deid_scan:" in out["reason"] and "seedmod.py" in out["reason"], out["reason"]
    assert "Quillborne" not in out["reason"]


def test_a_shell_with_no_data_seed_json_is_held(proj):
    privacy_project(proj)   # every other check passes: the missing seed file alone holds
    shell_commit(proj, {"records": [{"id": f"R{k}", "name": f"Row {k}", "notes": [{"text": "n"}]} for k in range(1, 5)]})
    (proj / "server.py").write_text(SERVER.replace(
        'json.loads((Path(__file__).parent / "data" / "seed.json").read_text())',
        '{"records": [{"id": f"R{k}", "name": f"Row {k}", "notes": [{"text": "n"}]} for k in range(1, 5)]}'))
    git(proj, "rm", "-q", "data/seed.json")
    git(proj, "commit", "-q", "-am", "unit:build-shell")
    out = stop(proj, transcript(proj, "build-shell"))
    assert out and out["decision"] == "block", out
    assert "data/seed.json" in out["reason"], out["reason"]


def test_one_seed_convention_in_the_shell_brief_and_v14(proj, capsys):
    import fanout
    import check_tasks
    assert fanout.main([str(proj)]) == 0
    capsys.readouterr()
    assert "data" in fanout.SHELL_OWN and "server.py" in fanout.SHELL_OWN
    brief = (proj / "clone" / "private" / "fanout" / "build-shell.md").read_text()
    assert brief.count(fanout.SEED_HOME) == 2   # the deliverable line and the formats.md seed section it carries
    assert "data/seed.json" in fanout.SEED_HOME and "seeded_state()" in fanout.SEED_HOME
    fmt = (BC / "skills" / "clone-from-videos" / "references" / "formats.md").read_text()
    assert fanout.SEED_HOME in fmt
    import inspect
    assert "'data' / 'seed.json'" in inspect.getsource(check_tasks.load_seed)


# ---------------------------------------------------------------- deid_scan on a directory
@pytest.fixture
def scanproj(tmp_path):
    r = tmp_path / "p"
    (r / "clone" / "private").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9", "real_people": True,
                                                         "personal_data_file": "clone/private/pd.txt"}))
    (r / "clone" / "private" / "pd.txt").write_text("Quillborne Zarathex\n")
    (r / "clone" / "private" / "raw.txt").write_text("Quillborne Zarathex\n")   # private by design
    (r / "recordings").mkdir()
    (r / "recordings" / "notes.txt").write_text("Quillborne Zarathex\n")
    (r / "app").mkdir()
    (r / "app" / "a.js").write_text("const x = 1;\n")
    (r / ".gitignore").write_text("clone/private/\nrecordings/\nclone/evidence/\n")
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    subprocess.run(["git", "add", "-A"], cwd=r, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], cwd=r, check=True)
    return r


def _deid(r, *args):
    return subprocess.run([sys.executable, str(V / "deid_scan.py"), *args], cwd=r, capture_output=True, text=True,
                          timeout=120)


def test_deid_scan_of_a_directory_skips_what_never_ships(scanproj):
    p = _deid(scanproj, ".")
    assert "RESULT: GREEN" in p.stdout, p.stdout + p.stderr
    assert "clone/private" in p.stdout and "--include-unshipped" in p.stdout   # the skip is named, never silent
    assert "Quillborne" not in p.stdout


def test_deid_scan_include_unshipped_scans_them(scanproj):
    p = _deid(scanproj, ".", "--include-unshipped")
    assert "RESULT: RED" in p.stdout and "raw.txt" in p.stdout and "notes.txt" in p.stdout, p.stdout
    assert "Quillborne" not in p.stdout


def test_deid_scan_of_a_named_private_dir_still_scans_it(scanproj):
    p = _deid(scanproj, "clone/private")
    assert "RESULT: RED" in p.stdout and "raw.txt" in p.stdout, p.stdout


def _template_server(tmp_path, seed_json=None):
    import importlib.util
    import shutil
    tpl = Path(__file__).resolve().parents[1] / "bench-clone/skills/build-environment/assets/app-template"
    dst = tmp_path / "app"
    shutil.copytree(tpl, dst)
    if seed_json is not None:
        (dst / "data").mkdir(exist_ok=True)
        (dst / "data" / "seed.json").write_text(json.dumps(seed_json))
    spec = importlib.util.spec_from_file_location("tpl_server_s2", dst / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_template_seeded_state_reads_data_seed_json(tmp_path):
    mod = _template_server(tmp_path, {"patients": [{"id": "P1"}], "app": "ignored"})
    st = mod.seeded_state(0, "2026-01-15")
    assert st["patients"] == [{"id": "P1"}] and "items" not in st
    assert st["app"] == mod.APP_NAME and st["seed"] == 0 and st["today"] == "2026-01-15"


def test_template_seeded_state_without_seed_json_keeps_sample(tmp_path):
    mod = _template_server(tmp_path)
    assert len(mod.seeded_state(0, "2026-01-15")["items"]) == 3


def test_template_seed_json_that_is_not_an_object_names_the_file(tmp_path):
    mod = _template_server(tmp_path, [{"id": "P1"}])   # a list, not an object
    with pytest.raises(ValueError, match="data/seed.json"):
        mod.seeded_state(0, "2026-01-15")


def _commit_all(r):
    subprocess.run(["git", "add", "-A"], cwd=r, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "y"], cwd=r, check=True)


def test_deid_scan_reads_a_tracked_file_under_a_never_ship_dir(scanproj):
    (scanproj / "inputs").mkdir()
    (scanproj / "inputs" / "list.txt").write_text("Quillborne Zarathex\n")   # tracked: it ships
    _commit_all(scanproj)
    p = _deid(scanproj, ".")
    assert "RESULT: RED" in p.stdout and "list.txt" in p.stdout and "never-ship inputs/" in p.stdout, p.stdout
    assert "Quillborne" not in p.stdout


def test_deid_scan_reads_a_tracked_symlink_into_clone_private(scanproj):
    (scanproj / "app" / "seed.json").symlink_to("../clone/private/raw.txt")   # the app serves the private file's text
    _commit_all(scanproj)
    p = _deid(scanproj, "app")
    assert "RESULT: RED" in p.stdout and "seed.json" in p.stdout, p.stdout
    assert "Quillborne" not in p.stdout


def test_the_shell_stop_never_scans_a_git_ignored_seed_source(proj):
    privacy_project(proj)
    (proj / ".gitignore").write_text("data/recorded_seed.json\nclone/private/\nclone/frames/\n")
    shell_commit(proj, {"records": [{"id": f"R{k}", "name": f"Row {k}", "notes": [{"text": "n"}]} for k in range(1, 5)]})
    (proj / "data" / "recorded_seed.json").write_text(json.dumps({"who": "Quillborne Zarathex"}))   # never ships
    assert stop(proj, transcript(proj, "build-shell")) is None


def test_walker_main_on_a_dead_base_url_replays_on_head_and_stops_its_server(project):
    import os
    import re
    root, _, head = project
    (root / 'clone' / 'tasks').mkdir()
    dead = _dead_url()
    p = subprocess.run([sys.executable, str(V / 'walk_golden.py'), '--base-url', dead], cwd=root, capture_output=True,
                       text=True, timeout=300)
    out = p.stdout + p.stderr
    assert f'build: {head[:12]}' in out, out
    assert f'WARN * V16: the server at {dead} does not answer' in out, out
    pids = [int(x) for x in re.findall(r'pids \[(\d+)', out)]
    assert pids, out
    for pid in pids:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_a_dead_explicit_base_url_is_a_warn_row(project, monkeypatch):
    root, _, head = project
    dead = _dead_url()
    _spy_spawns(monkeypatch)
    rows = wg.check_counterexamples(root, [], lambda _l: None, base_url=dead, served={})
    assert [r for r in rows if r['check'] == 'V16' and r['verdict'] == 'WARN' and dead in r['msg']], rows


def test_a_slow_live_base_is_not_called_dead(project, monkeypatch):
    root, base, head = project
    calls = []
    real = wg.Env.health

    def slow_once(self):
        calls.append(self)
        if len(calls) == 1:
            raise wg.BenchError('GET /__bench/health failed: timed out')
        return {'sha': head}
    monkeypatch.setattr(wg.Env, 'health', slow_once)
    cfg = json.loads((root / 'clone' / 'config.json').read_text())
    assert wg._stale_base(root, cfg) is None and len(calls) == 2
    monkeypatch.setattr(wg.Env, 'health', real)


def test_deid_scan_reads_tracked_files_beside_a_gitlinked_nested_repo(scanproj):
    (scanproj / ".gitignore").write_text("recordings/\nclone/evidence/\n")   # clone/private becomes a gitlink
    g = lambda *a, cwd: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd,  # noqa: E731
                                       check=True, capture_output=True)
    g("init", "-q", cwd=scanproj / "clone" / "private")
    g("add", "-A", cwd=scanproj / "clone" / "private")
    g("commit", "-qm", "n", cwd=scanproj / "clone" / "private")
    (scanproj / "inputs").mkdir()
    (scanproj / "inputs" / "list.txt").write_text("Quillborne Zarathex\n")   # tracked: it ships
    _commit_all(scanproj)
    p = _deid(scanproj, ".")
    assert "RESULT: RED" in p.stdout and "list.txt" in p.stdout, p.stdout
    assert "Quillborne" not in p.stdout


def test_deid_scan_outside_git_says_it_skipped_by_pattern(tmp_path):
    r = tmp_path / "p"
    (r / "clone" / "private").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"base_url": "http://127.0.0.1:9", "real_people": True,
                                                         "personal_data_file": "clone/private/pd.txt"}))
    (r / "clone" / "private" / "pd.txt").write_text("Quillborne Zarathex\n")
    (r / "clone" / "private" / "raw.txt").write_text("Quillborne Zarathex\n")
    (r / "app").mkdir()
    (r / "app" / "a.js").write_text("const x = 1;\n")
    p = _deid(r, ".")
    assert "by never-ship pattern (no git repository)" in p.stdout and "git-ignored" not in p.stdout, p.stdout


def test_deid_scan_reds_a_directory_link_into_clone_private(scanproj):
    (scanproj / "app" / "data").symlink_to("../clone/private")   # the server serves the private files through it
    _commit_all(scanproj)
    p = _deid(scanproj, "app")
    assert "RESULT: RED" in p.stdout and "app/data" in p.stdout and "symlink" in p.stdout, p.stdout
    assert "Quillborne" not in p.stdout


def test_template_sample_screens_tolerate_a_seed_without_items():
    tpl = BC / "skills" / "build-environment" / "assets" / "app-template"
    assert "state.items." not in (tpl / "app" / "screens" / "home.js").read_text()
    assert "state.items." not in (tpl / "app" / "screens" / "item.js").read_text()
    assert 'state["items"]' not in (tpl / "actions" / "home.py").read_text()


def test_deid_scan_reads_a_tracked_file_whose_name_is_decomposed(scanproj):
    # git (core.precomposeunicode, the macOS default) lists the name composed while the walk returns it as written
    (scanproj / "inputs").mkdir()
    (scanproj / "inputs" / "listé.txt").write_text("Quillborne Zarathex\n")   # tracked: it ships
    _commit_all(scanproj)
    p = _deid(scanproj, ".")
    assert "RESULT: RED" in p.stdout and "never-ship inputs/" in p.stdout, p.stdout
    assert "Quillborne" not in p.stdout
