"""0.51.2 shell stop: (a) the first screen's top band, from compare_sheet --pair's bands.json for the app tree the
shell's commit holds (the unit's own --pair run; a miss holds nothing), holds the shell unit once per shell attempt; a second stop
with it still RED lets go with a WARN line under UNVERIFIED in STATUS.md and the shell counts as passed; (b) the
invented-date pool line of seed_check does the same, apart from HOLD_CAP and the shell tries, and any later unit commit
that changes the seed is held once on it, then let go with a WARN line.

Synthetic clones only (test_051_fanout_shell's fixture); nothing from any recording is used or printed."""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_051_fanout_shell import git, holds, proj, stop, transcript  # noqa: F401,E402

BAND = "RED band s001: frame 48px #1f3a5f top band, clone none: match the recording's top band (height and fill)"


def _commit(r, seed, pair=None):
    """The shell's commit with the privacy config the scans need (a synthetic name no record carries); pair: the band
    lines of the brief's --pair run, made on the written files before the commit (compare_sheet.save_bands)."""
    from test_051_fanout_shell import SERVER
    cfg = json.loads((r / "clone" / "config.json").read_text())
    cfg.update(personal_data_file="clone/private/pd.txt", real_people=True)
    (r / "clone" / "config.json").write_text(json.dumps(cfg))
    (r / "clone" / "private" / "pd.txt").write_text("Quillborne Zarathex\n")
    v = r / "clone" / "frames" / "v1"   # the recording's OCR (synthetic interface words only)
    ocr = {f"v1_t{t}000": "Open Save" for t in range(1, 5)}
    (v / "index.json").write_text(json.dumps([{"frame": f, "t": float(i)} for i, f in enumerate(ocr)]))
    (v / "ocr.json").write_text(json.dumps(ocr))
    (r / "data").mkdir(exist_ok=True)
    (r / "data" / "seed.json").write_text(json.dumps(seed))
    (r / "server.py").write_text(SERVER)
    if pair is not None:
        bands(r, pair)
    git(r, "add", "server.py", "data")
    git(r, "commit", "-q", "-m", "unit:build-shell")


def rows(dobs=None):
    return [{"id": f"R{k}", "name": f"Row {k}", "fax": "555-0100", "notes": [{"text": "n"}],
             **({"dob": dobs[k - 1]} if dobs else {})} for k in range(1, 6)]


FIVE = [f"19{50 + k}-0{k}-1{k}" for k in range(1, 6)]   # 5 distinct invented birth dates (> POOL_WARN 3)
TWO = ["1951-01-11", "1962-02-12"] * 2 + ["1951-01-11"]


def bands(r, red, sid="s001"):
    """compare_sheet's own save_bands on a shot of the working tree as it is (the --pair run before the commit)."""
    import compare_sheet
    png = r / "clone" / "private" / "compare" / f"{sid}.png"
    png.parent.mkdir(parents=True, exist_ok=True)
    png.write_bytes(b"png")
    compare_sheet.save_bands(r, [(sid, "/")], {sid: {"png": str(png)}}, red)


def test_a_red_band_on_the_first_screen_holds_the_shell_once_then_warns(proj):
    (proj / "STATUS.md").write_text("State: BUILDING\n\n## UNVERIFIED\n- an earlier line\n\n## Open questions\n")
    _commit(proj, {"records": rows()}, [BAND])
    tp = transcript(proj, "build-shell")
    out = stop(proj, tp)
    assert out and out["decision"] == "block" and "first screen (s001)" in out["reason"]
    assert "top band" in out["reason"] and "--pair" in out["reason"] and "once" in out["reason"]
    assert stop(proj, tp) is None                                       # second stop, still RED: let go
    st = (proj / "STATUS.md").read_text()
    assert st.count("UNVERIFIED") == 1 and st.index("WARN band (shell commit") < st.index("Open questions")
    assert holds.get(proj, "shell_unit")["ends"] == ["green"]           # never counted as a failed shell


def test_a_renewed_claim_stamp_is_the_same_attempt_so_the_band_hold_stays_once(proj):
    """commit_units.sh renews the claim's stamp on every non-final commit; the hold is once per
    shell attempt, not per stamp."""
    claims = Path(git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "bench-units" / "claims"
    claims.mkdir(parents=True, exist_ok=True)
    (claims / "build-shell").write_text(f"{time.time()}\napp/\n")
    _commit(proj, {"records": rows()}, [BAND])
    tp = transcript(proj, "build-shell")
    assert stop(proj, tp)["decision"] == "block"
    (claims / "build-shell").write_text(f"{time.time() + 60}\napp/\n")   # a non-final commit renewed it
    (proj / "app").mkdir(exist_ok=True)
    (proj / "app" / "x.js").write_text("1")
    bands(proj, [BAND])
    git(proj, "add", "app/x.js")
    git(proj, "commit", "-qm", "unit:build-shell")
    out2 = stop(proj, tp)
    assert out2 is None and "WARN band" in (proj / "STATUS.md").read_text()


def test_no_band_red_lets_the_shell_go_green(proj):
    _commit(proj, {"records": rows()}, [])
    assert stop(proj, transcript(proj, "build-shell")) is None
    assert holds.get(proj, "shell_unit")["ends"] == ["green"]


def test_a_band_verdict_of_another_commit_holds_nothing(proj):
    _commit(proj, {"records": rows()}, [BAND])
    (proj / "app").mkdir(exist_ok=True)
    (proj / "app" / "x.js").write_text("1")
    git(proj, "add", "app/x.js")
    git(proj, "commit", "-qm", "unit:build-shell")      # a newer shell commit: the cached verdict is stale
    t0 = time.time()
    assert stop(proj, transcript(proj, "build-shell")) is None   # no --pair run on this tree: not compared
    assert time.time() - t0 < 20                                  # inside the stop hook's 20 s
    assert holds.get(proj, "shell_unit")["ends"] == ["green"]


def test_the_pool_line_holds_the_shell_unit_once_then_warns(proj):
    """one retry, then a WARN; it never uses up HOLD_CAP or a try."""
    _commit(proj, {"records": rows(FIVE)})
    tp = transcript(proj, "build-shell")
    out = stop(proj, tp)
    assert out and "distinct invented birth dates" in out["reason"] and "pool of" in out["reason"]
    assert all(d not in out["reason"] for d in FIVE)              # never a value
    assert "once" in out["reason"] and "hold 1 of" not in out["reason"]
    (proj / "app").mkdir(exist_ok=True)
    (proj / "app" / "y.js").write_text("1")                        # a retry that leaves the pool as it was
    git(proj, "add", "app/y.js")
    git(proj, "commit", "-qm", "unit:build-shell")
    assert stop(proj, tp) is None
    assert "WARN pool (shell commit" in (proj / "STATUS.md").read_text()
    assert holds.get(proj, "shell_unit")["ends"] == ["green"]


def test_a_later_seed_repair_by_another_unit_is_held_once_then_warns(proj, monkeypatch):
    _commit(proj, {"records": rows(TWO)})
    assert stop(proj, transcript(proj, "build-shell")) is None   # a pool of 2: green
    (proj / "data" / "seed.json").write_text(json.dumps({"records": rows(FIVE)}))
    git(proj, "add", "data")
    git(proj, "commit", "-qm", "unit:privacy")
    tp = transcript(proj, "privacy")
    out = stop(proj, tp)
    assert out and out["decision"] == "block" and "changed the seed" in out["reason"]
    assert "distinct invented birth dates" in out["reason"] and all(d not in out["reason"] for d in FIVE)
    (proj / "data" / "seed.json").write_text(json.dumps({"records": rows(FIVE)[::-1]}))
    git(proj, "add", "data")
    git(proj, "commit", "-qm", "unit:privacy")                     # another seed commit, the pool still too big
    assert stop(proj, tp) is None                                 # held once: let go with a WARN
    assert "WARN pool (privacy commit" in (proj / "STATUS.md").read_text()


def test_a_seed_commit_read_clean_is_not_read_again(proj, monkeypatch):
    """the seeded-state dump and seed_check run once per seed commit, not at every stop."""
    import subagent_stop
    _commit(proj, {"records": rows(TWO)})
    git(proj, "commit", "-q", "--allow-empty", "-m", "unit:privacy")
    (proj / "data" / "seed.json").write_text(json.dumps({"records": rows(TWO)[::-1]}))
    git(proj, "add", "data")
    git(proj, "commit", "-qm", "unit:privacy")
    calls = []
    monkeypatch.setattr(subagent_stop, "pool_lines", lambda root: calls.append(1) or [])
    assert subagent_stop.pool_reason(proj, "privacy") == "" and subagent_stop.pool_reason(proj, "privacy") == ""
    assert calls == [1]


def test_a_unit_commit_that_leaves_the_seed_alone_is_never_pool_held(proj):
    _commit(proj, {"records": rows(FIVE)})
    (proj / "notes.txt").write_text("x")
    git(proj, "add", "notes.txt")
    git(proj, "commit", "-qm", "unit:privacy")
    assert stop(proj, transcript(proj, "privacy")) is None


def test_the_shell_brief_pairs_the_screen_the_stop_compares(proj, capsys):
    """the brief's --pair run writes the bands.json entry the stop reads."""
    import compare_sheet
    import fanout
    import subagent_stop
    assert fanout.main([str(proj)]) == 0
    capsys.readouterr()
    sid = subagent_stop.entry_screen(proj)
    assert sid and sid == compare_sheet.entry_screen(proj)
    b = (proj / "clone" / "private" / "fanout" / "build-shell.md").read_text()
    assert f"--screens {sid} --pair" in b and "after your last fix" in b
