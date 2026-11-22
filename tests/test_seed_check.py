import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import seed_check as sc  # noqa: E402


def patients(lists_per_record):
    return {"patients": [{"id": f"P{i}", "name": "x", **lists} for i, lists in enumerate(lists_per_record)]}


def first_rows(st, tokens=None):
    """The first-rows finding is a WARN, never RED; returns those WARN lines (and asserts no RED)."""
    red, warn = sc.check(st, tokens) if tokens is not None else sc.check(st)
    assert red == []
    return [w for w in warn if "of the first" in w]


def test_first_rows_missing_a_sublist_others_have_is_a_warn():
    # home meds filmed on one record only, the first record empty
    recs = [{"home_meds": [], "orders": [{"x": 1}]} for _ in range(10)]
    recs[4]["home_meds"] = [{"drug": "a"}]
    w = first_rows(patients(recs))
    assert len(w) == 1 and "patients[].home_meds" in w[0] and "1, 2, 3" in w[0] and "1/10" in w[0]


def test_complete_first_rows_have_no_first_row_item_but_later_stub_rows_are_named():
    """Rows that open records with every section empty are stub rows; stub rows anywhere are one WARN."""
    recs = [{"home_meds": [{"x": 1}], "labs": [{"x": 1}]} for _ in range(3)] + [{"home_meds": [], "labs": []} for _ in range(20)]
    red, warn = sc.check(patients(recs))
    assert red == [] and first_rows(patients(recs)) == []
    assert len(warn) == 1 and "20 of 23 rows" in warn[0] and "every section is empty" in warn[0] and "4, 5" in warn[0]
    recs[5]["labs"] = [{"x": 1}]  # a row with one section filled is not a stub
    assert "19 of 23 rows" in sc.check(patients(recs))[1][0]


def test_dict_and_none_sections_count_as_sections():
    """A section that is None or a dict of blank strings counts as an empty section."""
    full = {"coverage": {"plan": "p", "group": "g"}, "docs": [{"n": 1}]}
    recs = [{"coverage": None, "docs": [{"n": 1}]}, {"coverage": {"plan": "", "group": ""}, "docs": [{"n": 1}]}] + [full] * 3
    w = first_rows(patients(recs))
    assert len(w) == 1 and "patients[].coverage" in w[0] and "1, 2" in w[0]
    assert sc.empty({"a": "", "b": {"c": []}}) and not sc.empty({"a": 0}) and not sc.empty(["x", ""])
    assert sc.empty([None]) and sc.empty([{}]) and sc.empty(["", ""])   # a list of empty items is empty


@pytest.mark.parametrize("ok,want", [(["labs"], "2 of 7 rows"), (["tags"], "4 of 7 rows")])
def test_stubs_are_judged_over_partly_filled_sections_and_empty_ok_lifts_two_rows_at_most(ok, want):
    """A section filled on every record (tags) cannot tell a stub; "_empty_ok" naming a judged section lifts a
    stub row on EMPTY_OK_STUB rows of a list at most, and naming another field lifts none."""
    full = {"tags": ["a"], "home_meds": [{"x": 1}], "labs": [{"x": 1}]}
    stub = {"tags": ["a"], "home_meds": [{}], "labs": ["", ""], "_empty_ok": ok}   # lists of empty items are empty
    w = sc.check(patients([full] * 3 + [stub] * 4))[1]
    assert sc.EMPTY_OK_STUB == 2 and len(w) == 1 and want in w[0] and "every section is empty" in w[0], w


def test_empty_ok_lifts_a_field_on_one_of_the_first_rows_at_most():
    """"_empty_ok" lifts a field on one of the first rows at most, so it cannot clear the item on every record."""
    recs = [{"held": [], "_empty_ok": ["held"]} for _ in range(3)] + [{"held": [{"x": 1}]}] * 3
    w = first_rows(patients(recs))
    assert len(w) == 1 and "row(s) 2, 3 of the first 3" in w[0]


def test_opened_names_stub_rows_of_a_list_the_page_shows():
    recs = [{"id": f"c{100 + i}", "docs": [], "auth": None} for i in range(6)]
    recs[4] = {**recs[4], "docs": [{"n": 1}], "auth": {"s": "x"}}
    toks = [f"/case/c{100 + i}" for i in range(6)]
    opened = []
    sc.check({"cases": recs}, toks, opened)
    stub = [o for o in opened if o["field"] == "*"]
    assert stub == [{"list": "cases[]", "field": "*", "rows": [1, 2, 3, 4, 6], "stubs": 5}]


@pytest.mark.parametrize("first,want", [
    ({"provider": ""}, [{"list": "cases[]", "field": "text:provider", "rows": [1]}]),   # blank on row 1: an item
    ({}, []),                                                                          # filled: none
    ({"provider": "", "_empty_ok": ["provider"]}, []),                                 # waived on that row: none
])
def test_a_short_text_field_other_records_fill_is_an_open_item_when_blank_on_a_first_row(first, want):
    """A short text field (a banner value) blank on a first row while the other records fill it is an open item."""
    recs = [{"id": f"c{100 + i}", "provider": f"P{i}", "docs": [{"n": 1}]} for i in range(6)]
    recs[0].update(first)
    opened = []
    warn = sc.check({"cases": recs}, [f"/case/c{100 + i}" for i in range(6)], opened)[1]
    assert [o for o in opened if o["field"].startswith("text:")] == want
    assert any("row 1 of the first 3" in w and "1 text field(s) blank" in w for w in warn) is bool(want), warn


def test_field_empty_everywhere_is_only_a_warning():
    red, warn = sc.check(patients([{"notes": [], "orders": [{"x": 1}]} for _ in range(5)]))
    assert red == [] and len(warn) == 1 and "patients[].notes" in warn[0] and "0/5" in warn[0]


def test_records_keyed_by_id_are_a_record_list():
    st = {"patients": {f"P{i}": {"name": "x", "labs": [{"x": 1}] if i == 3 else []} for i in range(5)}}
    w = first_rows(st)
    assert len(w) == 1 and "patients{}.labs" in w[0]


@pytest.mark.parametrize("st", [
    {"_secret": [{"a": []}, {"a": [{"x": 1}]}, {"a": []}, {"a": []}]},          # underscore (hidden) keys are skipped
    {"patients": [{"labs": []}, {"labs": [{"x": 1}]}]},                          # fewer than 3 records: not a list to check
    {"config": {"header": {"h": 1}, "nav": {"items": [1]}, "theme": {"c": "#fff"}}},  # sections, not records
    {"faxes": [], "downloads": []},                                       # empty event lists
])
def test_not_record_lists(st):
    assert sc.check(st) == ([], [])


def test_nested_lists_inside_a_record_are_not_checked_separately():
    recs = [{"docs": [{"body": []}, {"body": [{"x": 1}]}, {"body": []}]} for _ in range(3)]
    assert sc.check(patients(recs)) == ([], [])


def test_cli_state_file_and_exit_code(tmp_path, capsys):
    f = tmp_path / "s.json"
    recs = [{"labs": []} for _ in range(4)]
    recs[3]["labs"] = [{"x": 1}]
    f.write_text(json.dumps(patients(recs)))
    assert sc.main(["--state", str(f)]) == 0
    out = capsys.readouterr().out
    assert "WARN seed" in out and "RED seed" not in out and out.strip().endswith("RESULT: GREEN")
    f.write_text(json.dumps(patients([{"labs": [{"x": 1}]} for _ in range(4)])))
    assert sc.main(["--state", str(f)]) == 0


def test_empty_ok_waives_a_record_whose_facts_need_the_list_empty():
    recs = [{"held": [], "_empty_ok": ["held"]}, {"held": [{"x": 1}]}, {"held": [{"x": 1}]}, {"held": []}]
    assert sc.check(patients(recs)) == ([], [])
    recs[0]["_empty_ok"] = ["other"]
    assert len(first_rows(patients(recs))) == 1


def test_url_mode_resets_before_reading_the_state(monkeypatch):
    calls = []

    class R:
        def __init__(self, body): self.body = body
        def read(self): return self.body
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake(req, timeout=0):
        calls.append((req.get_method(), req.full_url))
        return R(json.dumps(patients([{"labs": [{"x": 1}]} for _ in range(4)])).encode())
    monkeypatch.setattr(sc.urllib.request, "urlopen", fake)
    monkeypatch.setattr(sc, "page_tokens", lambda base: None)
    assert sc.main(["--url", "http://x:1/"]) == 0
    assert calls == [("POST", "http://x:1/__bench/reset"), ("GET", "http://x:1/__bench/state")]


def _ten(filled_ids):
    return {"patients": [{"id": f"P{i}", "name": f"Name{i}x", "docs": [{"x": 1}] if f"P{i}" in filled_ids else []}
                         for i in range(10)]}


@pytest.mark.parametrize("filled, tokens, red", [  # red = the first-rows WARN fires
    # the screen lists filled records first; state order alone would give a false finding
    ({"P7", "P8", "P9"}, ["Worklist", "/patient/P7", "Name7x", "/patient/P8", "/patient/P9", "/patient/P0"], False),
    # state order's first records are filled, the rows on top are empty
    ({"P0", "P1", "P2", "P3"}, ["/patient/P5", "/patient/P6", "/patient/P4", "/patient/P0"], True),
    # found by a text field no other record has, when no link carries the id
    ({"P7", "P8", "P9"}, ["Name7x", "Name8x", "Name9x"], False),
    # the page shows fewer than 3 of them: state order
    ({"P7", "P8", "P9"}, ["/patient/P7"], True),
])
def test_first_rows_are_the_rows_the_start_page_lists(filled, tokens, red):
    r = first_rows(_ten(filled), tokens)
    assert bool(r) == red, r
    if red:
        assert ("as the start page lists them" in r[0]) == (len(tokens) >= 3) and "row(s) 1, 2, 3" in r[0]


def test_map_records_are_found_by_their_key():
    st = {"patients": {f"K{i}x": {"name": "n", "docs": [{"x": 1}] if i >= 7 else []} for i in range(10)}}
    assert first_rows(st, ["/p/K9x", "/p/K8x", "/p/K7x"]) == []
    assert first_rows(st)  # state order: the first 3 are empty


def test_ids_outrank_text_and_text_lists_are_not_rows():
    # record P4's unique text is a cell inside row 1; the real row 2 (P8) is found by its link
    recs = [{"id": f"P{i}", "where": f"Ward{i}x", "docs": [] if i in (0, 1, 2, 4) else [{"d": 1}],
             "banner": ["Discharge pending until the device is delivered"] if i == 9 else []} for i in range(10)]
    tokens = ["/p/P7", "Ward4x", "/p/P8", "/p/P9"]
    assert sc.check({"patients": recs}, tokens) == ([], [])


@pytest.mark.parametrize("rows", [[["2026-01-02", "Visit"]], ["E12"], [{"x": 1}]])
def test_rows_as_lists_or_ids_count_and_short_ids_match_whole_link_segments(rows):
    # rows stored as cell lists or linked ids count; ids under 2 chars match whole link segments (/patient/7)
    recs = [{"id": str(i), "visits": rows if i >= 3 else []} for i in range(10)]
    red = first_rows({"patients": recs}, ["/patient/0", "/patient/1", "/patient/2", "/patient/13", "Ward 7"])
    # a slash-delimited text cell ("10/3") is not a link: record 3 stays out of the first rows
    assert sc.render_order(recs, ["/patient/0", "dose 10/3", "/patient/1", "/patient/2"])[:3] == recs[:3]
    assert len(red) == 1 and "row(s) 1, 2, 3" in red[0]
    assert sc.check({"patients": recs}, ["/patient/3", "/patient/4", "/patient/5"]) == ([], [])


def test_a_start_page_that_polls_still_gives_its_tokens_within_seconds():
    """networkidle never comes on a page with a 200 ms poller; quick_check --fast runs this after every fix."""
    import http.server
    import threading
    import time
    pytest.importorskip("playwright.sync_api")
    page = (b'<a href="/patients/abc">Open</a><script>setInterval(() => fetch("/ping"), 200)</script>')

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        t = time.monotonic()
        tokens = sc.page_tokens(f"http://127.0.0.1:{srv.server_address[1]}")
        assert tokens is not None and time.monotonic() - t < 15
    finally:
        srv.shutdown()


def test_opened_collects_only_page_ordered_first_row_gaps_of_lists_the_page_shows():
    """The build hold reads opened; a state-order guess never enters it, nor a
    lookup list whose short ids match another list's link paths but whose rows the page never shows."""
    recs = [{"id": f"p{i}", "title": f"Case title {i}", "docs": ([] if i < 2 else [{"n": 1}])} for i in range(5)]
    toks = [x for i in range(5) for x in (f"/p/p{i}", f"Case title {i}")]
    opened = []
    sc.check({"patients": recs}, None, opened)
    assert opened == []
    sc.check({"patients": recs}, toks, opened)
    assert opened == [{"list": "patients[]", "field": "docs", "rows": [1, 2]}]
    look = [{"id": str(i), "label": f"Kind {i}", "codes": ([] if i < 3 else [1])} for i in range(1, 6)]
    opened = []
    sc.check({"kinds": look}, [f"/x/{i}" for i in range(1, 6)], opened)
    assert opened == []


def test_rows_reached_by_long_id_links_keep_their_items():
    """Worklist rows that are links by 3-4 character ids and show another list's text keep their items: no rendered
    own string is required."""
    recs = [{"id": f"C{100 + i}", "pid": f"P{i}", "docs": ([] if i < 2 else [{"n": 1}])} for i in range(5)]
    toks = [f"/case/C{100 + i}" for i in range(5)] + [f"Patient {i}" for i in range(5)]
    opened = []
    sc.check({"cases": recs}, toks, opened)
    assert opened == [{"list": "cases[]", "field": "docs", "rows": [1, 2]}]


@pytest.mark.parametrize("brief,want", [
    ("### s004 · the Communications tab lists dated messages · Communications: 3", [{"list": "cases[]", "field": "communications",
                                                                  "rows": [1, 2, 3], "all_empty": 6}]),
    ("### s004 · the Orders tab", []),                          # no recorded screen names it: a warning only
])
def test_a_section_empty_on_every_record_is_open_when_the_brief_names_it(brief, want):
    """A section empty on every record is an open item when a recorded screen the brief lists names it."""
    recs = [{"id": f"c{100 + i}", "communications": [], "docs": [{"n": 1}]} for i in range(6)]
    opened = []
    warn = sc.check({"cases": recs}, [f"/case/c{100 + i}" for i in range(6)], opened, brief)[1]
    assert [o for o in opened if o["field"] == "communications"] == want
    assert any("0/6" in w and ("brief names" in w) is bool(want) for w in warn), warn


def test_dates_of_records_a_task_opens_stay_out_of_the_filler_pool(tmp_path):
    """A build seeds a record for an inventory option no recorded row leads to; that record is a task record, so its
    invented birth date (and its linked patient's) is not a filler date the pool limit counts."""
    pts = [{"id": f"pt-{k}", "dob": d} for k, d in enumerate(["1950-01-01", "1950-01-01", "1961-02-02", "1972-03-03",
                                                              "1983-04-04"])]
    claims = [{"id": "cl-alpha", "patient": "pt-2"}, {"id": "cl-beta", "patient": "pt-3"}]
    state = {"patients": pts, "claims": claims}
    assert sc.date_pool(state)[1]                                             # 4 distinct invented dates: WARN
    (tmp_path / "clone" / "tasks").mkdir(parents=True)
    for i, c in enumerate(("cl-alpha", "cl-beta", "pt-4")):
        (tmp_path / "clone" / "tasks" / f"t{i}.json").write_text(json.dumps({"golden": [{"click": f"Open {c}"}]}))
    keep = sc.task_days(state, tmp_path)
    assert keep == {"1961-02-02", "1972-03-03", "1983-04-04"}, keep
    assert sc.date_pool(state, keep) == ([], [])
    assert sc.task_days(state, None) == set() and sc.task_days(state, tmp_path / "none") == set()
    # a collection key is a word, not a record id: a typed note naming it exempts no row
    keyed = {"patients": {f"pat-{k}": {"dob": p["dob"]} for k, p in enumerate(pts)}}
    (tmp_path / "clone" / "tasks" / "t9.json").write_text(json.dumps({"golden": [{"fill": "Note", "text": "patients"}]}))
    assert sc.task_days(keyed, tmp_path) == set()
    (tmp_path / "clone" / "tasks" / "t9.json").write_text(json.dumps({"golden": [{"click": "Open pat-3"}]}))
    assert sc.task_days(keyed, tmp_path) == {"1972-03-03"}
