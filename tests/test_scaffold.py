"""scaffold.py lays down the template, the replay tools and the contract; tools/contract.py serves the external
contract (reset / eval / golden) against the template server with no model-written code."""
import json
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "bench-clone"
SCAFFOLD = PLUGIN / "skills" / "clone-from-videos" / "scripts" / "scaffold.py"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def project(tmp_path, port):
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / "config.json").write_text(json.dumps({"base_url": f"http://127.0.0.1:{port}"}))
    return tmp_path


def run(*args, cwd):
    return subprocess.run([sys.executable, *map(str, args)], cwd=cwd, capture_output=True, text=True, timeout=60)


def test_scaffold_writes_template_tools_and_contract_and_keeps_existing_files(tmp_path):
    root = project(tmp_path, 1)
    (root / "server.py").write_text("# the build's own server\n")
    r = run(SCAFFOLD, root, cwd=root)
    assert r.returncode == 0, r.stderr
    assert (root / "server.py").read_text() == "# the build's own server\n"  # never overwritten
    for f in ("app/app.js", "tools/contract.py", "tools/walk_golden.py", "tools/agent_view.py", "tools/bench_common.py",
              "tools/milestones.py"):
        assert (root / f).is_file(), f
    contract = json.loads((root / "CONTRACT.json").read_text())
    assert set(contract) == {"start", "reset", "golden", "eval"}
    assert "git add" in r.stdout and "server.py" not in r.stdout.split("git add", 1)[1].split()
    again = run(SCAFFOLD, root, cwd=root)
    assert again.returncode == 0 and "wrote 0" in again.stdout


@pytest.mark.parametrize("own", [False, True])
def test_scaffold_links_the_contract_tasks_folder_to_clone_tasks(tmp_path, own):
    """The benchmark contract (HealthAdminBench's layout) reads tasks/<id>.json at the root and every check reads
    clone/tasks: one folder under both names. A build's own tasks folder is never replaced."""
    root = project(tmp_path, 1)
    if own:
        (root / "tasks").mkdir()
        (root / "tasks" / "mine.json").write_text("{}")
    r = run(SCAFFOLD, root, cwd=root)
    assert r.returncode == 0, r.stderr
    if own:
        assert not (root / "tasks").is_symlink() and (root / "tasks" / "mine.json").is_file()
        assert "tasks" not in r.stdout.split("git add", 1)[1].split()
    else:
        assert (root / "tasks").is_symlink() and (root / "tasks").resolve() == (root / "clone" / "tasks").resolve()
        (root / "clone" / "tasks" / "t.json").write_text("{}")
        assert (root / "tasks" / "t.json").is_file()
        assert "tasks" in r.stdout.split("git add", 1)[1].split()


def test_scaffold_refuses_a_project_without_intake(tmp_path):
    r = run(SCAFFOLD, tmp_path, cwd=tmp_path)
    assert r.returncode != 0 and "intake" in (r.stderr + r.stdout)


def test_contract_reset_and_eval_judge_the_live_state(tmp_path):
    port = free_port()
    root = project(tmp_path, port)
    assert run(SCAFFOLD, root, cwd=root).returncode == 0
    (root / "clone" / "tasks").mkdir(exist_ok=True)  # scaffold made it (and links tasks to it)
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1", "goal": "close I1", "evals": [
        {"type": "jmespath", "query": "items[?id=='I1'].status | [0]", "expected_value": "done"}]}))
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        contract = ["tools/contract.py"]
        assert run(*contract, "reset", base, cwd=root).returncode == 0
        r = run(*contract, "eval", base, cwd=root)
        assert r.returncode == 0 and r.stdout.strip() == "t1 FAIL", r.stdout + r.stderr
        req = urllib.request.Request(base + "/api/act", data=json.dumps({"type": "mark_done", "id": "I1"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        assert run(*contract, "reset", base, cwd=root).returncode == 0
        urllib.request.urlopen(req)
        assert run(*contract, "eval", base, cwd=root).stdout.strip() == "t1 PASS"
        assert run(*contract, "reset", base, cwd=root).returncode == 0
        assert run(*contract, "eval", base, cwd=root).stdout.strip() == "t1 FAIL"
        assert run(*contract, "bogus", cwd=root).returncode == 2
        # an agent's browser cannot read what grades it: /__bench/state answers only the X-Bench header the tools send
        try:
            urllib.request.urlopen(base + "/__bench/state", timeout=5)
            raise AssertionError("/__bench/state answered a request without X-Bench")
        except urllib.error.HTTPError as e:
            assert e.code == 404
        hdr = urllib.request.Request(base + "/__bench/state", headers={"X-Bench": "1"})
        assert "items" in json.loads(urllib.request.urlopen(hdr, timeout=5).read())
    finally:
        srv.terminate()
        srv.wait(5)
    # and the page's /api/state never carries eval-only keys ("_required": the answer)
    import importlib.util
    spec = importlib.util.spec_from_file_location("tmpl_server", root / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.public({"a": 1, "_req": [1], "o": [{"_x": 1, "y": 2}]}) == {"a": 1, "o": [{"y": 2}]}


def test_contract_golden_leaves_the_golden_final_state(tmp_path):
    """contract.py golden replays only the golden path (walk_golden --golden-only): the state it leaves is the golden
    final state, so `eval` right after it passes. 0.10.x ran the full check, whose later walks reset and left other
    states, and builders wrote their own replay wrappers (KIT_EVIDENCE rank 2)."""
    port = free_port()
    root = project(tmp_path, port)
    assert run(SCAFFOLD, root, cwd=root).returncode == 0
    (root / "clone" / "tasks").mkdir(exist_ok=True)
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({
        "id": "t1", "goal": "close I1", "start": "/", "seed": 0, "max_steps": 20,
        "golden": [{"click": "Mark I1 done", "role": "button"}],
        "evals": [{"type": "jmespath", "query": "items[?id=='I1'].status | [0]", "expected_value": "done"}]}))
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        g = subprocess.run([sys.executable, "tools/contract.py", "golden", "t1", base], cwd=root, capture_output=True,
                           text=True, timeout=120)
        assert g.returncode == 0, g.stdout + g.stderr
        assert "t1 golden ok score 1.000" in g.stdout, g.stdout
        assert run("tools/contract.py", "eval", base, cwd=root).stdout.strip() == "t1 PASS"
        # a golden path that does not reach the goal exits 1 and names the failing eval
        (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({
            "id": "t1", "goal": "close I1", "start": "/", "seed": 0, "max_steps": 20,
            "golden": [{"click": "Mark I2 done", "role": "button"}],
            "evals": [{"type": "jmespath", "query": "items[?id=='I1'].status | [0]", "expected_value": "done",
                       "description": "I1 done"}]}))
        g = subprocess.run([sys.executable, "tools/contract.py", "golden", "t1", base], cwd=root, capture_output=True,
                           text=True, timeout=120)
        assert g.returncode == 1 and "failing: ['I1 done']" in g.stdout, g.stdout + g.stderr
    finally:
        srv.terminate()
        srv.wait(5)


def test_compare_sheet_pairs_each_screen_with_its_recording_and_can_check_chosen_screens(tmp_path):
    from PIL import Image
    port = free_port()
    root = project(tmp_path, port)
    cfg = json.loads((root / "clone" / "config.json").read_text())
    cfg["ports"] = {"range": [port, port]}
    (root / "clone" / "config.json").write_text(json.dumps(cfg))
    assert run(SCAFFOLD, root, cwd=root).returncode == 0
    (root / "clone" / "trace").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "trace" / "screens.md").write_text(
        "# Screens\ns001 | / | v1 f1 | items list\ns002 | /patient/:pid | v1 f2 | a param route\n")
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "brief.md").write_text("### s001 · tile 1 · key frames v1/f1\n### s002 · key frames v1/f2\n")
    (root / "clone" / "frames" / "v1").mkdir(parents=True)
    Image.new("RGB", (1280, 720), "navy").save(root / "clone" / "frames" / "v1" / "f1.jpg")
    cs = PLUGIN / "skills" / "clone-from-videos" / "scripts" / "compare_sheet.py"
    r = run(cs, root, cwd=root)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "clone/private/compare/sheet_01.jpg: s001, s002" in r.stdout
    assert "could not open s002: route has a :param" in r.stdout
    assert "reach: 1/2 screens reachable by clicking from /; link these where the recording does: s002" in r.stdout
    sheet = Image.open(root / "clone" / "private" / "compare" / "sheet_01.jpg")
    assert sheet.size == (1600, 2 * (450 + 22))  # 800 px a side: labels stay legible when the sheet is Read
    left = sheet.getpixel((300, 22 + 225))
    assert left[2] > 100 and left[0] < 60  # the recording side is the navy frame
    right = sheet.getpixel((800 + 300, 22 + 225))
    assert right != left  # the clone side is the clone's render, not the frame
    one = run(cs, root, "--screens", "s001", cwd=root)  # an early look at one screen
    assert one.returncode == 0 and "sheet_01.jpg: s001\n" in one.stdout
    third = run(cs, root, cwd=root)  # advice, not a refusal: a build still fixing the look keeps checking
    assert third.returncode == 0 and "sheet_01.jpg" in third.stdout and "note:" not in third.stdout


def test_reach_lists_each_screen_no_click_from_the_start_page_reaches(tmp_path):
    """A clone can list many screens while its nav items go nowhere and the start page is nearly empty, so an agent
    starting from / sees only a few of them. reach.py clicks from / and
    names each listed screen no click reaches: RED for a screen a workflow video shows, WARN for the others."""
    reach = PLUGIN / "skills" / "clone-from-videos" / "scripts" / "reach.py"
    port = free_port()
    root = project(tmp_path, port)
    assert run(SCAFFOLD, root, cwd=root).returncode == 0
    scr = root / "app" / "screens"
    # a button that re-renders the page must not wipe reach's tags (every later click would fail: Open); a
    # worklist of fifteen patients spent the page budget before the seeded patient's deeper screen (P001 is last)
    rows = "".join(f"<a href=\\\"/p/P0{k:02d}/board\\\" data-nav>Row {k}</a>" for k in [*range(2, 16), 1])
    (scr / "home.js").write_text(
        "bench.screen({id: 'home', path: '/', title: 'Home', render(root) {"
        " const draw = () => { root.innerHTML = '<a href=\"/linked\" data-nav>Referrals</a>"
        "<button id=\"rf\">Refresh</button><button id=\"op\">Open</button>" + rows +
        "<form id=\"si\"><input name=\"u\"><input type=\"password\" name=\"p\"><button>Sign in</button></form>';"
        " root.querySelector('#si').addEventListener('submit', (e) => { e.preventDefault();"
        " if (e.target.u.value && e.target.p.value) bench.navigate('/portal'); });"
        " root.querySelector('#rf').addEventListener('click', draw);"
        " root.querySelector('#op').addEventListener('click', () => bench.navigate('/clicked')); };"
        " draw(); }});\n")
    (scr / "board.js").write_text(
        "bench.screen({id: 'board', path: '/p/:id/board', title: 'Board', render(root, params) {"
        " root.innerHTML = '<a href=\"' + location.pathname.replace('board', 'deep') + '\" data-nav>Deep</a>'; }});\n")
    (scr / "deep.js").write_text("bench.screen({id: 'deep', path: '/p/:id/deep', title: 'Deep', render(root) {"
                                 " root.innerHTML = '<h1>deep</h1>'; }});\n")
    (scr / "clicked.js").write_text("bench.screen({id: 'clicked', path: '/clicked', title: 'Clicked', render(root) {"
                                    " root.innerHTML = '<h1>clicked</h1>'; }});\n")
    for sid, path in (("linked", "/linked"), ("orphan", "/orphan"), ("side", "/side"), ("portal", "/portal")):
        (scr / f"{sid}.js").write_text(f"bench.screen({{id: '{sid}', path: '{path}', title: '{sid}', "
                                       f"render(root) {{ root.innerHTML = '<h1>{sid}</h1>'; }}}});\n")
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text(
        "s001 | / | home\ns002 | /linked | referrals\ns003 | /orphan | workflow screen\ns004 | /side | tour only\n"
        "s005 | /p/P001/deep | seeded patient\ns006 | /clicked | button\ns007 | /portal | behind a sign-in\n")
    (root / "clone" / "frames" / "S2_workflow_1").mkdir(parents=True)
    (root / "clone" / "frames" / "S2_workflow_1" / "index.json").write_text("[]")
    for sid, video in (("s002", "S2_workflow_1"), ("s003", "S2_workflow_1"), ("s004", "S1_tour")):
        (root / "clone" / "private" / "packets" / sid).mkdir(parents=True)
        (root / "clone" / "private" / "packets" / sid / "packet.json").write_text(
            json.dumps({"id": sid, "seen_in": {video: [[0.0, 1.0]]}}))
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        r = subprocess.run([sys.executable, str(reach), str(root), "--base-url", base], cwd=root, capture_output=True,
                           text=True, timeout=300)
        out = r.stdout + r.stderr
        assert r.returncode == 1 and "reach: 5/7 listed screens" in out, out  # the sign-in opens /portal
        assert "RED type s003 (s003)" in out and "WARN s004 /side" in out and "s002" not in out, out
        assert "a screen counts when a click lands on its screens.md route" in out, out
        # every recorded screen type must be reached, a tour-only one too; a type is reached when any of its
        # screens is
        brief = root / "clone" / "private" / "brief"
        brief.mkdir(parents=True)
        (brief / "T01.md").write_text("### s002 · workflow · T01 · x · key frames v/f\n"
                                      "### s003 · workflow · T01 · x · key frames v/f\n")
        (brief / "T02.md").write_text("### s004 · secondary · T02 · x · key frames v/f\n")
        (brief / "T03.md").write_text("### s008 · secondary · T03 · x · key frames v/f\n")
        r = subprocess.run([sys.executable, str(reach), str(root), "--base-url", base], cwd=root, capture_output=True,
                           text=True, timeout=300)
        out = r.stdout + r.stderr
        assert r.returncode == 1 and "RED type T02 (s004) has no listed screen a click from / reaches" in out, out
        assert "RED type T03 (s008) has no line in clone/trace/screens.md" in out, out
        assert "type T01" not in out and "WARN s003 /orphan" in out, out
    finally:
        srv.terminate()
        srv.wait(5)


def test_reach_signs_in_behind_a_reset_explores_deep_routes_first_and_always_logs(tmp_path, monkeypatch, capsys):
    """A portal behind a sign-in that checks the password, with a reset before every page that signs reach out:
    reach and the stub render sign in with the password the golden path types (typing `reach` into empty fields would
    leave them on the sign-in page), reach explores deep routes first so a page budget spent on patients' tabs still
    reaches the only way to a new-fax page, and reach always writes its log. Invented app: a sign-in that takes only the
    password the golden path types, a page and form behind it that send a signed-out visitor to it, and a new-fax
    page under a fax page under each patient's five tabs, with the page budget cut to 8."""
    sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
    import compare_sheet  # noqa: PLC0415
    import reach  # noqa: PLC0415
    port = free_port()
    root = project(tmp_path, port)
    assert run(SCAFFOLD, root, cwd=root).returncode == 0
    (root / "actions" / "vault.py").write_text(
        "def sign_in(state, body):\n    if body.get('password') != 'pass-for-test-77':\n"
        "        raise ValueError('sign-in failed')\n    state['signed_in'] = True\n\nACTIONS = {'sign_in': sign_in}\n")
    scr = root / "app" / "screens"
    gate = "if (!bench.state.signed_in) { bench.navigate('/login'); return; } "
    pats = "".join(f"<a href=\\\"/p/P{k}/a\\\" data-nav>Patient {k}</a>" for k in (1, 2))
    screens = {
        "home": ("/", f"root.innerHTML = '<a href=\"/login\" data-nav>Portal</a>{pats}';"),
        "login": ("/login", "root.innerHTML = '<form><label>User ID <input id=\"u\" value=\"clerk\"></label>"
                            "<label>Password <input id=\"p\" type=\"password\"></label>"
                            "<button type=\"button\" id=\"go\">Sign In</button></form>';"
                            " root.querySelector('#go').addEventListener('click', async () => {"
                            " if (await bench.act({type: 'sign_in', password: root.querySelector('#p').value}))"
                            " bench.navigate('/vault'); });"),
        "vault": ("/vault", gate + "root.innerHTML = '<a href=\"/vault/form\" data-nav>New request</a>';"),
        "form": ("/vault/form", gate + "root.innerHTML = '<h1>Request form</h1><p>Member eligibility section</p>"
                                "<button id=\"nx\">Next</button>';"
                                " root.querySelector('#nx').addEventListener('click', () => bench.navigate('/vault/done'));"),
        "done": ("/vault/done", "root.innerHTML = '<h1>done</h1>';"),
        "pa": ("/p/:id/a", "root.innerHTML = ['b', 'c', 'd', 'e'].map((t) => '<a href=\"/p/' + params.id + '/t/' + t"
                           " + '\" data-nav>' + t + '</a>').join('') + '<a href=\"/f/' + params.id + '\" data-nav>Fax</a>';"),
        "tab": ("/p/:id/t/:tab", "root.innerHTML = '<h1>tab</h1>';"),
        "fax": ("/f/:id", "root.innerHTML = '<a href=\"/f/' + params.id + '/new\" data-nav>New fax</a>';"),
        "new": ("/f/:id/new", "root.innerHTML = '<h1>new fax</h1>';"),
    }
    for sid, (path, body) in screens.items():
        (scr / f"{sid}.js").write_text(f"bench.screen({{id: '{sid}', path: '{path}', title: '{sid}', "
                                       f"render(root, params) {{ {body} }}}});\n")
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text(
        "s001 | / | home\ns002 | /p/P1/a | patient\ns003 | /p/P2/a | patient\ns004 | /f/P1/new | new fax\n"
        "s005 | /login | sign-in\ns006 | /vault/form | behind the sign-in\ns007 | /vault/done | after its button\n")
    brief = root / "clone" / "private" / "brief"
    brief.mkdir(parents=True)
    for t, sid in (("T01", "s004"), ("T02", "s006"), ("T03", "s007")):
        (brief / f"{t}.md").write_text(f"### {sid} · workflow · {t} · x · key frames v/f\n")
    (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "tasks" / "t1.json").write_text(json.dumps({"id": "t1", "golden": [
        {"click": "Portal", "role": "link"}, {"fill": "Password", "text": "pass-for-test-77"},
        {"click": "Sign In", "role": "button"}]}))
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        monkeypatch.setattr(reach, "MAX_PAGES", 8)  # first-in-first-out opens /f/P1 and /vault/form after page 8
        rc = reach.main([str(root), "--base-url", base])
        out = capsys.readouterr().out
        # everything is reached, the password-checking sign-in included (an agent types the password): no RED
        assert rc == 0 and "reach: 7/7 listed screens" in out and "RESULT: GREEN" in out, out
        assert not [ln for ln in out.splitlines() if ln.startswith("RED ")], out
        assert "WARN page limit: MAX_PAGES=8" in out, out
        log = root / out.split("log: ", 1)[1].split()[0]
        text = log.read_text()
        assert "RESULT: GREEN" in text and "sign-in: /vault/form sent to the sign-in at /login: signed in" in text, text
        assert "page limit:" in text and "page 1 /:" in text, text
        # the page limit, or a walk that fails outright, still leaves its log
        monkeypatch.setattr(reach, "crawl", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("browser gone")))
        try:
            reach.main([str(root), "--base-url", base])
        except RuntimeError:
            pass
        logs = sorted((root / "clone" / "evidence").glob("reach-*.log"), key=lambda f: f.stat().st_mtime)
        assert "reach stopped: RuntimeError: browser gone" in logs[-1].read_text()
        # the stub render signs in too: the form, not the sign-in page, is what it scores
        shots = compare_sheet.shoot(base, [("s006", "/vault/form")], tmp_path, root)
        assert "Member eligibility section" in shots["s006"]["text"], shots
        signed_out = compare_sheet.shoot(base, [("s006", "/vault/form")], tmp_path)  # no golden text: `reach` fails
        assert "Member eligibility section" not in signed_out["s006"]["text"], signed_out
    finally:
        srv.terminate()
        srv.wait(5)


@pytest.mark.parametrize("below", [True, False])
def test_reach_flags_a_screen_opened_only_from_below_the_fold(tmp_path, monkeypatch, capsys, below):
    """The only button into a record sits at y=2072 under a 48-row table. reach's click scrolls to it, but an agent
    that never scrolls finds only the pages above the fold.
    The same button above the table, or a long form's submit below the fold, is fine."""
    sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
    import reach  # noqa: PLC0415
    port = free_port()
    root = project(tmp_path, port)
    assert run(SCAFFOLD, root, cwd=root).returncode == 0
    rows = "".join(f"<tr><td>Row {k}</td></tr>" for k in range(48))
    btn = "<button id=\\\"op\\\">Open record</button>"
    form = "<form id=\\\"f\\\"><input name=\\\"q\\\"><button>Submit</button></form>"
    body = (f"<table>{rows}</table>{btn}" if below else f"{btn}<table>{rows}</table>") + form
    (root / "app" / "screens" / "home.js").write_text(
        "bench.screen({id: 'home', path: '/', title: 'Home', render(root) {"
        f" root.innerHTML = '{body}';"
        " root.querySelector('#op').addEventListener('click', () => bench.navigate('/rec'));"
        " root.querySelector('#f').addEventListener('submit', (e) => { e.preventDefault(); bench.navigate('/sent'); });"
        " }});\n")
    # the record's tab back to itself is in view: not counted; its other tab opens in view from the hidden record,
    # so it is hidden by the same control and named on the same line
    for sid, path, to in (("rec", "/rec", "/tab"), ("tab", "/tab", "/rec"), ("sent", "/sent", "/sent")):
        (root / "app" / "screens" / f"{sid}.js").write_text(
            f"bench.screen({{id: '{sid}', path: '{path}', title: '{sid}', render(root) {{"
            f" root.innerHTML = '<a href=\\\"{to}\\\" data-nav>{sid}</a>'; }}}});\n")
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text("s001 | / | home\ns002 | /rec | record\ns003 | /sent | sent\n"
                                                         "s004 | /tab | record tab\n")
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        rc = reach.main([str(root), "--base-url", base])
        out = capsys.readouterr().out
        assert "reach: 4/4 listed screens" in out, out
        if below:
            # no frame shows the entry's place as loaded, so below the fold is a WARN that keeps it
            assert rc == 0 and "WARN below the fold: s002" in out and "through a control at y=" in out, out
            assert "leave the entry where it is" in out and "s003" not in out.split("WARN below the fold")[1].split("\n")[0], out
            y = int(re.match(r"\d+", out.split("control at y=")[1]).group())
            assert y >= 720, out  # the button's own position under the 48 rows, as loaded
        else:
            assert rc == 0 and "below the fold" not in out and "RESULT: GREEN" in out, out
    finally:
        srv.terminate()
        srv.wait(5)


def test_reach_measures_the_control_it_clicks_after_a_click_changed_the_page(tmp_path, capsys):
    """A click that leaves the page can also change what it lists; the page is re-tagged on the way back and the
    next index can name a different control, so the below-the-fold button's screen must not be recorded with an
    in-view control's place. Here the first button hides itself (server state) and leaves;
    the hidden record must still be RED at the button's own y."""
    sys.path.insert(0, str(PLUGIN / "skills" / "clone-from-videos" / "scripts"))
    import reach  # noqa: PLC0415
    port = free_port()
    root = project(tmp_path, port)
    assert run(SCAFFOLD, root, cwd=root).returncode == 0
    (root / "actions" / "drift.py").write_text("ACTIONS = {'dismiss': lambda s, b: s.__setitem__('dismissed', True)}\n")
    rows = "".join(f"<tr><td>Row {k}</td></tr>" for k in range(48))
    (root / "app" / "screens" / "home.js").write_text(
        "bench.screen({id: 'home', path: '/', title: 'Home', render(root) {"
        " root.innerHTML = (bench.state.dismissed ? '' : '<button id=\\\"al\\\">Open alerts</button>')"
        f" + '<button id=\\\"cl\\\">Closed</button><table>{rows}</table><button id=\\\"op\\\">Open record</button>';"
        " const al = root.querySelector('#al');"
        " if (al) al.addEventListener('click', async () => { await bench.act({type: 'dismiss'}); bench.navigate('/a'); });"
        " root.querySelector('#cl').addEventListener('click', () => bench.navigate('/c'));"
        " root.querySelector('#op').addEventListener('click', () => bench.navigate('/rec'));"
        " }});\n")
    for sid, path in (("rec", "/rec"), ("a", "/a"), ("c", "/c")):
        (root / "app" / "screens" / f"{sid}.js").write_text(
            f"bench.screen({{id: '{sid}', path: '{path}', title: '{sid}', render(root) {{"
            f" root.innerHTML = '<p>{sid}</p>'; }}}});\n")
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text("s001 | / | home\ns002 | /rec | record\ns003 | /a | alerts\n"
                                                         "s004 | /c | closed\n")
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        rc = reach.main([str(root), "--base-url", base])
        out = capsys.readouterr().out
        assert "reach: 4/4 listed screens" in out, out
        # with no frame of the screen as loaded the verdict is a WARN that keeps the entry; the y measured
        # is still the button's own
        assert "WARN below the fold: s002 open only from / through a control at y=" in out, out
        assert int(re.match(r"\d+", out.split("control at y=")[1]).group()) >= 720, out
        assert "s003" not in out.split("WARN below the fold")[1].split("\n")[0], out
    finally:
        srv.terminate()
        srv.wait(5)


def test_template_routes_a_screen_type_for_every_record_and_prescribes_no_style(tmp_path):
    """A tab must not be drawn once per filmed patient and greyed out on every other one, and the template must not
    inflate recorded rows (as `a {min-height: 20px}` would). The template's example is a screen type routed by record id
    (/items/:id), so it opens for a record no screens.md line names, and its stylesheet holds no rule."""
    from playwright.sync_api import sync_playwright
    port = free_port()
    root = project(tmp_path, port)
    assert run(SCAFFOLD, root, cwd=root).returncode == 0
    css = (root / "app" / "app.css").read_text()
    assert "{" not in css, css
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=root,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/__bench/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        items = json.loads(urllib.request.urlopen(base + "/api/state", timeout=5).read())["items"]
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            for item in items:  # every record, not one filmed example
                page.goto(f"{base}/items/{item['id']}", wait_until="load")
                page.wait_for_selector("h1")
                assert page.inner_text("h1") == item["name"], item
            for item in items:  # every worklist row opens its own record
                page.goto(base + "/", wait_until="load")
                page.click(f"text={item['name']}")
                page.wait_for_url(f"**/items/{item['id']}")
                page.wait_for_selector("h1")
                assert page.inner_text("h1") == item["name"], item
            browser.close()
    finally:
        srv.terminate()
        srv.wait(5)
