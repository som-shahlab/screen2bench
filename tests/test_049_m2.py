"""One owner per shared record-page frame. Several builders each drew their own copy of the shared frame
(header, sidebar, top bar) of one record page and chained one shared view, which recursed and blanked screens; their
frames also differed in colour. fanout names one owner per family of 2+ types, look_guard refuses a non-owner's frame
write, and a lead's route-constant file reads as 0 screens in the shared-file check."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
sys.path.insert(0, str(BC / "skills" / "validate-benchmark" / "scripts"))
import fanout  # noqa: E402
import holds  # noqa: E402
import look_guard  # noqa: E402
import opening  # noqa: E402

# type: (route, frames, workflow, own recorded strings)
SCREENS = {
    "T01": ("/patient/:id/summary", 6, True),
    "T02": ("/patient/:id/orders", 3, True),
    "T03": ("/patient/:id/notes", 2, False),
    "T04": ("/claim/:id", 4, False),        # a one-type family: untouched
    "T05": ("/home", 2, False),
    "T06": ("/patients", 2, False),
}
OWN = {t: [f"{t.lower()} label {k}" for k in range(4)] for t in SCREENS}


def git(r, *a):
    return subprocess.run(["git", *a], cwd=r, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def proj(tmp_path, monkeypatch):
    r = tmp_path / "ws"
    pv = r / "clone" / "private"
    (pv / "brief").mkdir(parents=True)
    (r / "clone" / "config.json").write_text(json.dumps({"build_mode": "solo", "budget_min": 120,
                                                         "ports": {"main": 9012, "range": [9101, 9140]}}))
    (r / "clone" / ".hooks").mkdir(parents=True, exist_ok=True)   # build-shell has committed (the 0.51 shell hold is open)
    (r / "clone" / ".hooks" / "holds.json").write_text(json.dumps({"open:shell": "build-shell done"}))
    lines, index, screens_md = [], {"screens": [], "frames": {}}, []
    for i, (t, (route, nf, wf)) in enumerate(SCREENS.items(), 1):
        sid = f"s{i:03d}"
        lines.append(f"- {t} · {'workflow' if wf else 'secondary'} · 1 screen(s) · x")
        fr = [f"v1/v1_t{i}{k:03d}" for k in range(nf)]
        for f in fr:
            p = r / "clone" / "frames" / f"{f}.jpg"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"jpg")
            index["frames"][f] = {"screen": sid}
        index["screens"].append({"id": sid, "frames": nf, "key_frames": [f"clone/frames/{fr[0]}.jpg"]})
        quoted = " ".join(f"'{s}'" for s in OWN[t])
        (pv / "brief" / f"{t}.md").write_text(f"# {t}: one screen type, 1 recorded screen(s): {sid}\n\n"
                                               f"### {sid} · x · {t} · key frames {fr[0]}\nstrings: {quoted}\n")
        screens_md.append(f"{sid} | {route} | screen {t}")
    (pv / "brief.md").write_text("\n".join(lines) + "\n")
    (pv / "packets").mkdir()
    (pv / "packets" / "index.json").write_text(json.dumps(index))
    (r / "clone" / "trace").mkdir()
    (r / "clone" / "trace" / "screens.md").write_text("\n".join(screens_md) + "\n")
    (r / "app" / "screens").mkdir(parents=True)
    (r / "app" / "app.js").write_text("// shell\nconst routes = {};\n")
    git(r, "init", "-q")
    git(r, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "init")
    monkeypatch.setattr(holds, "past_finish", lambda root, transcript="": None)
    holds.update(r, "open:survey", lambda _: "t")
    return r


def fan(proj, capsys):
    assert fanout.main([str(proj), "--groups", "3"]) == 0
    capsys.readouterr()
    groups = json.loads((proj / "clone" / "private" / "fanout" / "groups.json").read_text())
    plan = json.loads((proj / "clone" / "private" / "fanout" / "frames.json").read_text())
    return groups, plan


def write(proj, rel, content, subagent=True):
    return look_guard.tool_refusal("Write", {"file_path": str(proj / rel), "content": content}, str(proj), proj,
                                   subagent=subagent)


def test_fanout_plan_names_exactly_one_owner_per_family(proj, capsys):
    groups, plan = fan(proj, capsys)
    unit_of = {t: g for g, ts in groups.items() for t in ts}
    assert set(plan) == {"patient"}                       # /claim/:id has one type; /home, /patients have no record
    e = plan["patient"]
    assert e["types"] == ["T01", "T02", "T03"] and e["type"] == "T01"   # most recorded frames
    assert e["owner"] == unit_of["T01"] and e["class"] == "fam-patient"
    assert len(e["units"]) >= 2                           # the fixture splits the family across builders
    briefs = {g: (proj / "clone" / "private" / "fanout" / f"build-{g}.md").read_text() for g in groups}
    owners = [g for g, b in briefs.items() if "You OWN the shared frame of the `/patient/:id`" in b]
    assert owners == [e["owner"]]                         # exactly one brief owns it
    for g in e["units"]:
        if g != e["owner"]:
            assert 'bench.frame?.["patient"]?.(body, params) ?? body' in briefs[g]
            assert "never draw the header, sidebar or top bar yourself" in briefs[g]
    assert 'bench.frame["patient"] = (body, params) =>' in briefs[e["owner"]]
    for g in set(groups) - set(e["units"]):               # a unit with no type of the family hears nothing of it
        assert "Shared record-page frame" not in briefs[g]


def test_non_owner_frame_redraw_is_refused(proj):
    plan = {"patient": {"owner": "g1", "type": "T01", "class": "fam-patient", "types": ["T01", "T02", "T03"],
                        "units": ["g1", "g2"]}}   # as fanout writes it (test above), here by hand
    (proj / "clone" / "private" / "fanout").mkdir(parents=True)
    (proj / "clone" / "private" / "fanout" / "frames.json").write_text(json.dumps(plan))
    other = "g2"
    css = ".fam-patient header { background: #036; }\n"
    why = write(proj, f"app/screens/{other}.css", css)
    assert why and plan["patient"]["owner"] in why and "bench.frame?.[\"patient\"]" in why
    assert write(proj, f"app/screens/{other}.js", "root.innerHTML = `<div class=\"fam-patient\">${body}</div>`;")
    edit = {"file_path": str(proj / f"app/screens/{other}.js"), "old_string": "a", "new_string": "<aside class='x fam-patient'>"}
    assert look_guard.tool_refusal("Edit", edit, str(proj), proj, subagent=True)
    heredoc = f"cat >> {proj / 'app' / 'screens' / (other + '.css')} <<'EOF'\n.fam-patient .side {{}}\nEOF"
    assert look_guard.bash_refusal(heredoc, str(proj), proj, subagent=True)
    assert write(proj, "app/app.css", css, subagent=False)          # the lead is no owner either
    # a non-owner rendering inside the owner's frame, and a lookalike class, pass
    assert write(proj, f"app/screens/{other}.js",
                 "root.innerHTML = bench.frame?.[\"patient\"]?.(body, params) ?? body;") is None
    assert write(proj, f"app/screens/{other}.css", ".fam-patients-list {}\n.my-fam-patient {}\n") is None


def test_owner_writes_the_frame(proj, capsys):
    _, plan = fan(proj, capsys)
    own = plan["patient"]["owner"]
    brief = (proj / "clone" / "private" / "fanout" / f"build-{own}.md").read_text()
    assert "You OWN the shared frame" in brief and "class `fam-patient`" in brief
    js = ("bench.frame = bench.frame || {};\nbench.frame[\"patient\"] = (body, params) => "
          "`<div class=\"fam-patient\"><header>Chart</header><main>${body}</main></div>`;\n")
    assert write(proj, f"app/screens/{own}.js", js) is None
    assert write(proj, f"app/screens/{own}.css", ".fam-patient header { background: #036; }\n") is None


def test_a_one_type_family_is_untouched(proj, capsys):
    groups, plan = fan(proj, capsys)
    assert "claim" not in plan and fanout.family("/claim/:id") == "claim"
    assert fanout.family("/patients") is None and fanout.family("/home") is None
    g = next(g for g, ts in groups.items() if "T04" not in ts)       # any unit may style /claim/:id
    assert write(proj, f"app/screens/{g}.css", ".fam-claim header { color: red; }\n") is None
    brief = (proj / "clone" / "private" / "fanout" /
             f"build-{next(g for g, ts in groups.items() if 'T04' in ts)}.md").read_text()
    assert "/claim/:id` record pages" not in brief


ROUTE_TABLE = (
    "// Route constants, one per recorded type (T01, T02). Builders register their own screens.\n"
    "window.ROUTES = Object.freeze({\n"
    "  summary: { path: '/patient/:id/summary', title: 't01 label 0', tab: 't01 label 1' }, // T01\n"
    "  orders: { path: '/patient/:id/orders', title: 't02 label 0', tab: 't02 label 1' }, // T02\n"
    "});\n")


def test_a_route_constants_file_reads_as_0_screens_and_is_not_refused(proj):
    assert opening.shared_types(proj, target=proj / "app" / "routes.js", result=ROUTE_TABLE) == set()
    assert write(proj, "app/routes.js", ROUTE_TABLE, subagent=False) is None
    (proj / "app" / "routes.js").write_text(ROUTE_TABLE)          # on disk it counts for nothing either
    assert opening.shared_types(proj) == set()
    # a registration in the shared file is still screen code: refused before the fan-out, as before
    reg = ROUTE_TABLE + "bench.screen({ path: ROUTES.summary.path, render(root) { root.innerHTML = 't01 label 2'; } });\n"
    assert write(proj, "app/routes.js", reg, subagent=False)


# ---------------------------------------------------------------- every frame write form, slug routes, owner briefs
PLAN = {"patient": {"owner": "g1", "type": "T01", "class": "fam-patient", "types": ["T01", "T02", "T03"],
                    "units": ["g1", "g2"]}}


def put_plan(proj, plan=PLAN):
    d = proj / "clone" / "private" / "fanout"
    d.mkdir(parents=True, exist_ok=True)
    (d / "frames.json").write_text(json.dumps(plan))


@pytest.mark.parametrize("js", [
    "bench.frame = {};",
    "bench.frame['patient'] = (body) => `<div class=\"pt-frame\"><header>Chart</header>${body}</div>`;",
    "bench.frame.patient = (b) => b;",
    "bench.frame[\"patient\"]=(b)=>b;",
    "Object.assign(bench.frame, { patient: (b) => b });",
    "window.bench.frame ||= {}; bench.frame['claim'] = (b) => b;",
    "delete bench.frame.patient;",
])
def test_a_non_owner_assigning_bench_frame_is_refused(proj, js):
    """A non-owner may not set or reset bench.frame in any form (screen files load in name order, so a
    later file's assignment replaces the owner's frame), whatever class names it uses."""
    put_plan(proj)
    why = write(proj, "app/screens/g2.js", js)
    assert why and "g1" in why and "assign bench.frame" in why
    assert write(proj, "app/app.js", js, subagent=False)                 # the lead is no owner either


def test_owner_and_readers_pass(proj):
    put_plan(proj)
    own = ("bench.frame = bench.frame || {};\nbench.frame[\"patient\"] = (body, params) => "
           "'<div class=\"fam-patient\">' + body + '</div>';\nbench.frame.patient = bench.frame.patient;\n")
    assert write(proj, "app/screens/g1.js", own) is None
    assert write(proj, "app/screens/g1.js", "bench.frame ??= {}; bench.frame['patient'] = (b) => b;") is None
    why = write(proj, "app/screens/g1.js", "bench.frame = {};")              # the owner may not drop the map either
    assert why and "bench.frame || {}" in why
    for js in ("root.innerHTML = bench.frame?.[\"patient\"]?.(body, params) ?? body;",
               "if (bench.frame == null || bench.frame === undefined) {}", "const f = bench.frame;"):
        assert write(proj, "app/screens/g2.js", js) is None


def test_a_comment_naming_the_frame_class_passes(proj):
    put_plan(proj)
    js = ("// T02 renders inside the fam-patient frame (owned by g1)\n/* not .fam-patient */\n"
          "root.innerHTML = bench.frame?.[\"patient\"]?.(body, params) ?? body;\n")
    assert write(proj, "app/screens/g2.js", js) is None
    assert write(proj, "app/screens/g2.css", "/* .fam-patient is g1's */\n.t02 { color: red; }\n") is None
    assert write(proj, "app/screens/g2.js", "x = '<div class=\"fam-patient\">';")   # in a string it is markup


@pytest.mark.parametrize("routes,want", [
    (["/patient/<name-slug>/orders", "/patient/<name-slug>/summary"], "patient"),     # placeholder slug
    (["/patients/<MRN", "/patients"], "patients"),                                    # alias cut at its space
    (["/patient/[id]/orders", "/patient/{id}/notes"], "patient"),                     # framework param syntax
    (["/messages/team-a/thread", "/messages/team-b/thread"], "messages"),             # varies, same shape
    (["/patient/rec-alpha/orders", "/patient/rec-alpha/summary"], "patient"),         # one recorded slug, two tabs
    (["/patient/rec-alpha/orders", "/patient/:id/summary"], "patient"),               # beside a :param route
])
def test_family_reads_slug_and_alias_record_routes(routes, want):
    assert fanout.family(routes[0], routes) == want


def test_no_family_for_plain_routes():
    rs = ["/messages/inbox", "/messages/sent", "/settings/users", "/settings/users/new", "/home"]
    assert [fanout.family(r, rs) for r in rs] == [None] * 5


@pytest.mark.parametrize("shape", ["placeholder", "slug"])
def test_frame_plan_for_slug_routes(shape):
    seg = {"placeholder": "<name-slug>", "slug": "rec-alpha"}[shape]
    types = {f"T0{i}": {"screens": [f"s00{i}"]} for i in (1, 2, 3)}
    routes = {"s001": f"/patient/{seg}/summary", "s002": f"/patient/{seg}/orders", "s003": "/patients"}
    frames = {"s001": ["a", "b"], "s002": ["c"], "s003": ["d"]}
    plan = fanout.frame_plan(types, frames, routes, {"g1": ["T01"], "g2": ["T02", "T03"]})
    assert plan == {"patient": {"owner": "g1", "type": "T01", "class": "fam-patient", "types": ["T01", "T02"],
                                "units": ["g1", "g2"]}}


def test_one_first_segment_with_two_record_kinds_is_two_families():
    rs = ["/ehr/patient/:id", "/ehr/orders/:id"]
    assert [fanout.family(r, rs) for r in rs] == ["ehr/patient", "ehr/orders"]
    assert fanout.frame_class("ehr/patient") == "fam-ehr-patient"
    assert fanout.family("/patient/:id/orders") == "patient"


def test_owner_brief_wires_frame_controls_for_every_page(proj, capsys):
    _, plan = fan(proj, capsys)
    own = plan["patient"]["owner"]
    b = (proj / "clone" / "private" / "fanout" / f"build-{own}.md").read_text()
    assert "data-nav>" in b and "data-frame-act" in b
    assert "document.addEventListener('click'" in b and ".fam-patient [data-frame-act]" in b
    assert "Never wire a frame control inside a screen's render" in b


def _serve(app_dir):
    import socket
    import time
    import urllib.request
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen([sys.executable, str(app_dir / "server.py"), "--port", str(port)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/__bench/health", timeout=1)
            break
        except OSError:
            time.sleep(0.05)
    return p, base


OWNER_JS = """// T01 (the frame owner, as its brief says)
bench.frame = bench.frame || {};
bench.frame["patient"] = (body, params) => '<div class="fam-patient"><nav>'
  + '<a href="/patient/' + bench.esc(params.id) + '/summary" data-nav>Summary</a>'
  + '<button type="button" data-frame-act="chart">Chart</button></nav><main>' + body + '</main></div>';
document.addEventListener('click', (e) => {
  const c = e.target.closest('.fam-patient [data-frame-act]');
  if (!c) return;
  bench.navigate('/patient/' + location.pathname.split('/')[2] + '/summary');
});
bench.screen({ path: '/patient/:id/summary', title: 'Summary',
  render(root, params) { root.innerHTML = bench.frame.patient('<h2>Summary page</h2>', params); } });
"""
OTHER_JS = """// T02 (a non-owner, as its brief says)
bench.screen({ path: '/patient/:id/orders', title: 'Orders',
  render(root, params) { root.innerHTML = bench.frame?.["patient"]?.('<h2>Orders page</h2>', params) ?? '<h2>Orders page</h2>'; } });
"""


def test_a_frame_control_navigates_from_a_non_owner_page(tmp_path):
    """The frame the owner brief prescribes (data-nav links, one delegated listener at file load) works on a page
    another unit draws: both controls navigate from the non-owner's /patient/R1/orders."""
    import shutil
    pw_api = pytest.importorskip("playwright.sync_api")
    app = tmp_path / "app-template"
    shutil.copytree(BC / "skills" / "build-environment" / "assets" / "app-template", app)
    (app / "app" / "screens" / "g1.js").write_text(OWNER_JS)
    (app / "app" / "screens" / "g2.js").write_text(OTHER_JS)
    proc, base = _serve(app)
    try:
        with pw_api.sync_playwright() as pw:
            b = pw.chromium.launch()
            try:
                pg = b.new_page()
                for name in ("link", "button"):
                    pg.goto(base + "/patient/R1/orders")
                    pg.get_by_text("Orders page").wait_for(timeout=5000)
                    ctl = pg.get_by_role(name, name="Summary" if name == "link" else "Chart")
                    ctl.click()
                    pg.get_by_text("Summary page").wait_for(timeout=5000)
                    assert pg.url.endswith("/patient/R1/summary")
            finally:
                b.close()
    finally:
        proc.terminate()
        proc.wait(5)


def test_lead_refusal_points_at_the_owner_file(proj):
    put_plan(proj)
    why = write(proj, "app/app.css", ".fam-patient header { color: red; }\n", subagent=False)
    assert why and "app/screens/g1.js" in why and "instead of app.css" in why
    assert "Render your page" not in why                              # the builder text is not the lead's


def test_a_frame_nobody_drew_is_named(proj, capsys):
    put_plan(proj)
    scr = proj / "app" / "screens"
    (scr / "g1.js").write_text("// T01\nbench.screen({ path: '/patient/:id/summary', render(r) {} });\n")
    (scr / "g2.js").write_text("// T02\nbench.screen({ path: '/patient/:id/orders', render(r) {} });\n")
    lines = fanout.frame_gaps(proj, busy={})
    assert any(ln.startswith("family /patient/:id has no frame: owner g1") for ln in lines)
    assert any("unit g2's pages never render through the frame" in ln for ln in lines)
    assert fanout.frame_gaps(proj, busy={"build-g1": [], "build-g2": []}) == []      # still building: silent
    (scr / "g1.js").write_text("bench.frame = bench.frame || {}; bench.frame[\"patient\"] = (b) => b;\n")
    (scr / "g2.js").write_text("root.innerHTML = bench.frame?.[\"patient\"]?.(body, params) ?? body;\n")
    assert fanout.frame_gaps(proj, busy={}) == []
    import scoreboard
    (scr / "g1.js").write_text("// T01\n")
    assert any(ln.startswith("Frame: family /patient/:id has no frame") for ln in
               scoreboard.render({**scoreboard.collect(proj)}).splitlines())


def test_owner_fix_unit_runs_while_its_family_is_open_elsewhere(proj, capsys, monkeypatch):
    groups, plan = fan(proj, capsys)
    e = plan["patient"]
    other = next(t for t in e["types"] if t not in groups[e["owner"]])
    monkeypatch.setattr(fanout, "open_types", lambda root: {other})
    monkeypatch.setattr(fanout, "live_units", lambda root: {})
    assert fanout.main([str(proj), "--fix"]) == 0
    out = capsys.readouterr().out
    assert f"fix-{e['owner']}: skipped" not in out
    b = (proj / "clone" / "private" / "fanout" / f"fix-{e['owner']}.md").read_text()
    assert "Fix every frame item" in b


# ---------------------------------------------------------------- record names, landing pages, frame gaps
@pytest.mark.parametrize("routes,want", [
    # a page named by a word beside a record param (other tail) or beside other words is no record
    (["/patient/:id/orders", "/patient/search/advanced", "/patient/inbox/unread"], ["patient", None, None]),
    (["/portal/claims/search", "/portal/auth/search", "/portal/eligibility/search"], [None, None, None]),
    (["/patient/:id/orders", "/patient/search/advanced", "/patient/search/basic"], ["patient", None, None]),
    # a slug record's landing page joins its tabs; a one-word slug joins when a same-shape sibling varies there
    (["/patient/rec-alpha", "/patient/rec-alpha/orders", "/patient/rec-alpha/summary"], ["patient"] * 3),
    (["/patient/zorblat", "/patient/zorblat/orders", "/patient/zorblat/summary", "/patient/quuxle/orders"],
     ["patient"] * 4),
    (["/patient/zorblat", "/patient/zorblat/orders", "/patient/:id/orders"], ["patient"] * 3),
])
def test_family_joins_records_only(routes, want):
    assert [fanout.family(r, routes) for r in routes] == want


def test_an_unrelated_route_never_moves_the_owner():
    """Replacing /patients by /patient/search/advanced (the search page has the most frames) put
    the search page into the patient family and made its unit the frame owner."""
    types = {t: {"screens": [s]} for t, s in (("T01", "s001"), ("T02", "s002"), ("T09", "s009"))}
    frames = {"s001": ["a", "b"], "s002": ["c"], "s009": list("defghij")}
    groups = {"g1": ["T01"], "g2": ["T02"], "g3": ["T09"]}
    base = {"s001": "/patient/:id/summary", "s002": "/patient/:id/orders"}
    plans = [fanout.frame_plan(types, frames, {**base, "s009": r}, groups)
             for r in ("/patients", "/patient/search/advanced", "/patient/inbox/unread")]
    assert plans[0] == plans[1] == plans[2]
    assert plans[0]["patient"]["owner"] == "g1" and plans[0]["patient"]["types"] == ["T01", "T02"]


def test_the_slug_landing_page_owns_the_frame():
    types = {t: {"screens": [s]} for t, s in (("T01", "s001"), ("T02", "s002"), ("T03", "s003"))}
    routes = {"s001": "/patient/rec-alpha", "s002": "/patient/rec-alpha/orders", "s003": "/patient/rec-alpha/summary"}
    frames = {"s001": list("abcd"), "s002": ["e"], "s003": ["f"]}
    plan = fanout.frame_plan(types, frames, routes, {"g1": ["T01"], "g2": ["T02", "T03"]})
    assert plan["patient"]["owner"] == "g1" and plan["patient"]["types"] == ["T01", "T02", "T03"]


@pytest.mark.parametrize("js", [
    "(bench.frame ??= {})['patient'] = (b) => '<div class=\"fam-patient\">' + b + '</div>';",
    "Object.assign((bench.frame = bench.frame || {}),\n"
    "  {patient: (b) => '<div class=\"fam-patient\">(' + b + ')</div>'});",
    "bench.frame = bench.frame || {};\nObject.defineProperty(bench.frame, 'patient', {value: (b) => b});",
])
def test_frame_gaps_reads_every_frame_form_the_guard_allows(proj, js):
    put_plan(proj)
    assert write(proj, "app/screens/g1.js", js) is None                  # the guard lets the owner write it
    scr = proj / "app" / "screens"
    (scr / "g1.js").write_text("// T01\n" + js + "\n")
    (scr / "g2.js").write_text("root.innerHTML = bench.frame?.[\"patient\"]?.(body, params) ?? body;\n")
    assert fanout.frame_gaps(proj, busy={}) == []                       # so the gap check sees a frame


def test_one_line_code_cannot_set_another_family(proj):
    put_plan(proj, {**PLAN, "encounter": {"owner": "g2", "type": "T05", "class": "fam-encounter",
                                          "types": ["T05", "T06"], "units": ["g1", "g2"]}})
    assert write(proj, "app/screens/g1.js", "bench.frame=bench.frame||{};bench.frame.encounter=(b)=>b;")
    assert write(proj, "app/screens/g1.js", "bench.frame = bench.frame || {}; bench.frame = {};")
    assert write(proj, "app/screens/g1.js", "bench.frame = bench.frame || {}; bench.frame.patient = (b) => b;") is None


def test_frames_json_keeps_its_owner_while_the_family_is_unchanged(proj, capsys):
    groups, plan = fan(proj, capsys)
    e = plan["patient"]
    other = next(g for g in e["units"] if g != e["owner"])
    kept = {**plan, "patient": {**e, "owner": other, "type": groups[other][0]}}   # as an earlier run wrote it
    fj = proj / "clone" / "private" / "fanout" / "frames.json"
    fj.write_text(json.dumps(kept))
    assert fanout.main([str(proj), "--groups", "3"]) == 0
    assert json.loads(fj.read_text())["patient"]["owner"] == other
    fj.write_text(json.dumps({**kept, "patient": {**kept["patient"], "types": ["T01", "T02"]}}))   # types changed
    assert fanout.main([str(proj), "--groups", "3"]) == 0
    assert json.loads(fj.read_text())["patient"]["owner"] == e["owner"]
    capsys.readouterr()


@pytest.mark.parametrize("open_owner", [True, False])
def test_a_frame_gap_goes_to_the_owner_fix_unit_not_the_lead(proj, capsys, monkeypatch, open_owner):
    groups, plan = fan(proj, capsys)
    g = plan["patient"]["owner"]
    (proj / "app" / "screens" / f"{g}.js").write_text("// T01, no frame\n")
    monkeypatch.setattr(fanout, "open_types", lambda root: set(groups[g][:1]) if open_owner else set())
    monkeypatch.setattr(fanout, "live_units", lambda root: {})
    assert fanout.main([str(proj), "--fix"]) == 0
    out = capsys.readouterr().out
    assert f"--claim fix-{g} " in out                                    # the owner's fix unit claims its file
    assert f"Unit {g} has ended" not in out and "write the frame" not in out   # and the lead is not told to write it
    b = (proj / "clone" / "private" / "fanout" / f"fix-{g}.md").read_text()
    assert f"family /patient/:id has no frame: owner {g}" in b
