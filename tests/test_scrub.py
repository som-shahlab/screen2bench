"""scrub.py: real values out of the clone's own files in one command, recorded dates moved by one project offset."""
import datetime as dt
import json
import os
import subprocess
import sys

import pytest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import scrub  # noqa: E402

RECORDED = ["2026-02-10", "02/14/2026"]


def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "clone" / "private" / "packets" / "s001").mkdir(parents=True)
    (root / "clone" / "frames" / "v1").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "tools").mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text("clone/private/\nclone/frames/\n")
    (root / "clone" / "config.json").write_text(json.dumps({"personal_data_file": "clone/personal_data.txt",
                                                                 "base_url": "http://127.0.0.1:9"}))
    (root / "clone" / "personal_data.txt").write_text("Quillon Parkerson\n")
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps({"maps": {
        "name": {"quillon": "zavik", "parkerson": "dunmore", "medical": "harbor"},
        "fullname": {"quillon parkerson": "Zavik Dunmore"},
        "orgword": {"medical": "harbor"}, "phone": {"(650) 555-0199": "(650) 555-0142"}}, "dates": []}))
    (root / "clone" / "private" / "packets" / "s001" / "packet.json").write_text(json.dumps({"checklist": [
        {"text": "Medical Supplies", "kind": "ui"}, {"text": "<PD>", "kind": "data"}]}))
    (root / "clone" / "frames" / "v1" / "ocr_words.json").write_text(json.dumps({"frames": {"f1": [
        [RECORDED[0], 0, 0, 9, 9], ["Due", 0, 0, 9, 9], [RECORDED[1], 0, 0, 9, 9]]}}))
    (root / "data" / "seed.json").write_text(json.dumps({
        "patient": "Quillon Parkerson", "phone": "(650) 555-0199", "menu": "Medical Supplies",
        "doc": f"Evaluation_{RECORDED[0]}.pdf", "due": RECORDED[1], "typed": "2025-01-01"}))
    (root / "tools" / "keep.py").write_text('NAME = "Quillon Parkerson"\n')
    return root


def test_scrub_replaces_real_values_shifts_recorded_dates_keeps_interface_words_and_is_idempotent(tmp_path):
    root = project(tmp_path)
    assert scrub.main([str(root)]) == 0  # the scan after it is GREEN
    days = json.loads((root / "clone" / "private" / "date_shift.json").read_text())["days"]
    # the offset never ships: anyone holding it could undo the shift
    assert "date_shift" not in (root / "clone" / "config.json").read_text()
    seed = json.loads((root / "data" / "seed.json").read_text())
    moved = dt.date(2026, 2, 10) + dt.timedelta(days=days)
    due = dt.date(2026, 2, 14) + dt.timedelta(days=days)
    assert days != 0
    assert seed["patient"] == "Zavik Dunmore" and seed["phone"] == "(650) 555-0142"
    # an interface word the screens show stays, though a name token and an organisation word share it
    assert seed["menu"] == "Medical Supplies"
    # a recorded date moves in its own format, inside a file name too; a date the recordings never show stays
    assert seed["doc"] == f"Evaluation_{moved.isoformat()}.pdf"
    assert seed["due"] == due.strftime("%m/%d/%Y") and seed["typed"] == "2025-01-01"
    assert "Quillon" in (root / "tools" / "keep.py").read_text()  # the plugin's replay tools are not the clone's
    assert "Quillon" in (root / "clone" / "personal_data.txt").read_text()  # the list of real values is never touched
    before = (root / "data" / "seed.json").read_text()
    assert scrub.main([str(root)]) == 0 and (root / "data" / "seed.json").read_text() == before


def test_offset_never_maps_one_recorded_date_onto_another(tmp_path):
    root = tmp_path / "p"
    (root / "clone" / "private").mkdir(parents=True)
    (root / "clone" / "config.json").write_text("{}")
    base = dt.date(2026, 1, 1)
    real = {base} | {base + dt.timedelta(days=k) for k in range(17, 62)} | {base - dt.timedelta(days=k) for k in range(17, 62)}
    days = scrub.offset(root, real)
    assert days != 0 and not any(d + dt.timedelta(days=days) in real for d in real)
    assert scrub.offset(root, set()) == days  # drawn once, kept in clone/private/


def test_an_offset_0_10_1_left_in_the_shipped_config_moves_to_private_and_keeps_its_value(tmp_path):
    root = tmp_path / "p"
    (root / "clone").mkdir(parents=True)
    (root / "clone" / "config.json").write_text(json.dumps({"base_url": "x", "date_shift_days": 23}))
    assert scrub.offset(root, set()) == 23
    assert json.loads((root / "clone" / "config.json").read_text()) == {"base_url": "x"}
    assert json.loads((root / "clone" / "private" / "date_shift.json").read_text()) == {"days": 23}


def test_a_persons_name_word_is_replaced_even_where_it_is_also_an_interface_word(tmp_path):
    root = project(tmp_path)
    (root / "clone" / "private" / "pd_draft_records.json").write_text(json.dumps([{"name": "Medical, Quillon"}]))
    scrub.main([str(root)])
    # privacy first: a drafted person's name word is never exempt, though a "Medical Supplies" menu shows it
    assert json.loads((root / "data" / "seed.json").read_text())["menu"].lower() == "harbor supplies"


def test_pre_commit_hook_scrubs_staged_files_itself_so_the_builder_never_runs_privacy_tools(tmp_path):
    """The pre-commit hook runs `scrub.py --staged` before the scan, re-stages what it changed and lets the commit
    through; the committed blob holds the surrogate, never the real value."""
    root = project(tmp_path)
    with (root / ".gitignore").open("a") as fh:
        fh.write("clone/personal_data.txt\n")
    hooks = SCRIPTS.parents[1] / "verify-benchmark" / "scripts" / "git_hooks.py"
    env_git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*env_git, "add", ".gitignore", "clone/config.json"], check=True)
    subprocess.run([*env_git, "commit", "-q", "--no-verify", "-m", "init"], check=True)
    r = subprocess.run([sys.executable, str(hooks), "install"], cwd=root, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    subprocess.run([*env_git, "add", "data/seed.json"], check=True)
    c = subprocess.run([*env_git, "commit", "-q", "-m", "seed"], capture_output=True, text=True, timeout=120)
    assert c.returncode == 0, c.stdout + c.stderr
    assert "replaced recorded personal data with surrogates in 1 staged file(s)" in c.stderr
    blob = subprocess.run([*env_git, "show", "HEAD:data/seed.json"], capture_output=True, text=True).stdout
    assert "Zavik Dunmore" in blob and "Quillon" not in blob and "Parkerson" not in blob
    assert "(650) 555-0142" in blob and "555-0199" not in blob
    assert "Medical Supplies" in blob  # interface words stay
    # nothing left unstaged: the hook re-staged its own edits
    assert subprocess.run([*env_git, "status", "--porcelain", "data/seed.json"], capture_output=True,
                          text=True).stdout.strip() == ""
    # tools/ is never scrubbed, even when staged
    subprocess.run([*env_git, "add", "tools/keep.py"], check=True)
    subprocess.run([*env_git, "commit", "-q", "-m", "tools"], capture_output=True, text=True, timeout=120)
    assert "Quillon Parkerson" in (root / "tools" / "keep.py").read_text()


def test_a_unit_committed_through_commit_units_leaves_the_scrubbed_copy_in_the_index(tmp_path):
    """commit_units.sh commits with `git commit --only`, which builds the commit in a temporary index; the hook's
    scrub must reach the real index too, or it keeps the copy staged before the hook and `git status` shows the
    recorded value staged against HEAD (e.g. a template server's default date that equals the recording's date).
    After the commit the index matches HEAD."""
    root = project(tmp_path)
    with (root / ".gitignore").open("a") as fh:
        fh.write("clone/personal_data.txt\n")
    vb = SCRIPTS.parents[1] / "verify-benchmark" / "scripts"
    env_git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*env_git, "add", ".gitignore", "clone/config.json"], check=True)
    subprocess.run([*env_git, "commit", "-q", "--no-verify", "-m", "init"], check=True)
    assert subprocess.run([sys.executable, str(vb / "git_hooks.py"), "install"], cwd=root, capture_output=True,
                          text=True, timeout=60).returncode == 0
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com"}
    c = subprocess.run(["bash", str(vb / "commit_units.sh"), "seed", "data"], cwd=root, capture_output=True,
                       text=True, timeout=180, env=env)
    assert "COMMITTED" in c.stdout, c.stdout + c.stderr
    blob = subprocess.run([*env_git, "show", "HEAD:data/seed.json"], capture_output=True, text=True).stdout
    assert "Quillon" not in blob
    assert subprocess.run([*env_git, "status", "--porcelain", "data"], capture_output=True,
                          text=True).stdout.strip() == ""


@pytest.mark.parametrize("via", ["git commit", "commit_units"])
def test_a_hook_rewrite_leaves_disk_index_and_head_equal_and_names_each_change_never_the_value(tmp_path, via):
    """A silent rewrite of a committed task file leaves HEAD holding a value the agent never wrote, which reads as a
    phantom bug. Every rewrite reaches the file on disk too (disk == index == HEAD) and prints one line per change:
    file, line, class, never the value."""
    root = project(tmp_path)
    with (root / ".gitignore").open("a") as fh:
        fh.write("clone/personal_data.txt\n")
    seed = json.loads((root / "data" / "seed.json").read_text())
    (root / "data" / "seed.json").write_text(json.dumps(seed, indent=1) + "\n")  # one value per line, from line 2
    vb = SCRIPTS.parents[1] / "verify-benchmark" / "scripts"
    env_git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*env_git, "add", ".gitignore", "clone/config.json"], check=True)
    subprocess.run([*env_git, "commit", "-q", "--no-verify", "-m", "init"], check=True)
    assert subprocess.run([sys.executable, str(vb / "git_hooks.py"), "install"], cwd=root, capture_output=True,
                          text=True, timeout=60).returncode == 0
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com"}
    if via == "git commit":
        subprocess.run([*env_git, "add", "data/seed.json"], check=True)
        c = subprocess.run([*env_git, "commit", "-q", "-m", "seed"], capture_output=True, text=True, timeout=180)
        assert c.returncode == 0, c.stdout + c.stderr
        out = c.stderr
    else:
        c = subprocess.run(["bash", str(vb / "commit_units.sh"), "seed", "data"], cwd=root, capture_output=True,
                           text=True, timeout=180, env=env)
        assert c.stdout.strip().splitlines()[-1].startswith("COMMITTED"), c.stdout + c.stderr
        out = c.stdout
    disk = (root / "data" / "seed.json").read_text()
    head = subprocess.run([*env_git, "show", "HEAD:data/seed.json"], capture_output=True, text=True).stdout
    index = subprocess.run([*env_git, "show", ":data/seed.json"], capture_output=True, text=True).stdout
    assert "Quillon" not in head and disk == head == index
    lines = [ln for ln in out.splitlines() if ln.startswith("bench-clone: scrub: ")]
    assert lines == ["bench-clone: scrub: data/seed.json:2: recorded name replaced",
                     "bench-clone: scrub: data/seed.json:3: recorded phone replaced",
                     "bench-clone: scrub: data/seed.json:5: recorded date replaced",
                     "bench-clone: scrub: data/seed.json:6: recorded date replaced"], out
    for real in ("Quillon", "Parkerson", "0199", RECORDED[0], RECORDED[1]):
        assert real not in out, real


@pytest.mark.parametrize("ui_packet", [True, False])
def test_generic_dictionary_words_are_never_replaced_alone_but_distinctive_name_words_are(tmp_path, ui_packet):
    """A drafted organisation "Prescription <X>" and a misread "name" "<Adj> Order" must not make the automatic
    scrub turn every "Prescription" into "Oak" and every "Order" into "Duncan" in the seed. A generic word alone is interface text; distinctive name words and full names are
    still replaced everywhere. ui_packet=False is the solo path (no packet interface words), where "Order History" must
    not become "Duncan History" nor "Run once" "Run Doe"."""
    if not scrub.dictionary():
        import pytest
        pytest.skip("no system word list")
    root = project(tmp_path)
    mp = json.loads((root / "clone" / "private" / "surrogates-surrogate_records.json").read_text())
    mp["maps"]["orgword"] |= {"prescription": "oak", "zentrix": "corval"}
    mp["maps"]["name"] |= {"order": "duncan", "signed": "brill"}
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps(mp))
    (root / "clone" / "private" / "pd_draft_records.json").write_text(json.dumps(
        [{"name": "Example Order"}, {"name": "Quillon Parkerson"}, {"organization": "Prescription Zentrix"}]))
    mp["maps"]["fullname"] |= {"Example Order": "Brill Duncan"}
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps(mp))
    if ui_packet:
        (root / "clone" / "private" / "packets" / "s001" / "packet.json").write_text(json.dumps({"checklist": [
            {"text": "Medical Supplies", "kind": "ui"}, {"text": "Example Order", "kind": "ui"}]}))
    else:
        (root / "clone" / "private" / "packets" / "s001" / "packet.json").unlink()
    (root / "data" / "seed.json").write_text(json.dumps({"kind": "Prescription", "tab": "Order", "vendor": "Zentrix",
                                                         "pt": "Parkerson", "patient": "Quillon Parkerson",
                                                         "label": "Example Order"}))
    scrub.main([str(root)])
    seed = json.loads((root / "data" / "seed.json").read_text())
    assert seed["kind"] == "Prescription" and seed["tab"] == "Order"
    # the full drafted form is still replaced as a whole wherever it stands (privacy first, even when it reads like a
    # label); only its words alone are left
    assert seed["label"] == "Brill Duncan"
    assert seed["vendor"].lower() == "corval" and seed["pt"].lower() == "dunmore" and seed["patient"] == "Zavik Dunmore"


def test_a_real_name_made_of_dictionary_words_is_still_replaced_alone(tmp_path):
    """The dictionary guard must never exempt a person's name. A drafted "Rose Baker" is
    not interface text, so "Baker" alone is replaced like any surname."""
    root = project(tmp_path)
    _rose_baker(root)
    seed = json.loads((root / "data" / "seed.json").read_text())
    assert seed["pt"].lower() == "vantow" and seed["full"] == "Ilka Vantow"


def test_a_name_that_reads_like_a_label_is_still_listed_and_replaced_whole(tmp_path):
    """"Dawn Summers" is all dictionary words and neither is a common census name, so it
    reads like a misread label; dropping it from the list or the map would ship a real person. Its full form stays
    listed (personal-data file) and replaced everywhere."""
    if not scrub.dictionary():
        pytest.skip("no system word list")
    sys.path.insert(0, str(SCRIPTS))
    import quick_prepare  # noqa: PLC0415
    priv = tmp_path / "p"
    priv.mkdir()
    (priv / "pd_draft.txt").write_text("Dawn Summers\nOrder\n")
    (priv / "rec.json").write_text(json.dumps([{"name": "Dawn Summers"}]))
    keep, _ = quick_prepare.personal_data(priv / "pd_draft.txt", priv / "rec.json")
    assert "Dawn Summers" in keep
    root = project(tmp_path)
    mp = json.loads((root / "clone" / "private" / "surrogates-surrogate_records.json").read_text())
    mp["maps"]["name"] |= {"dawn": "ilka", "summers": "vantow"}
    mp["maps"]["fullname"] |= {"Dawn Summers": "Ilka Vantow"}
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps(mp))
    (root / "clone" / "private" / "pd_draft_records.json").write_text(json.dumps([{"name": "Dawn Summers"}]))
    (root / "data" / "seed.json").write_text(json.dumps({"full": "Dawn Summers"}))
    scrub.main([str(root)])
    assert json.loads((root / "data" / "seed.json").read_text())["full"] == "Ilka Vantow"


def _rose_baker(root):
    mp = json.loads((root / "clone" / "private" / "surrogates-surrogate_records.json").read_text())
    mp["maps"]["name"] |= {"rose": "ilka", "baker": "vantow"}
    mp["maps"]["fullname"] |= {"rose baker": "Ilka Vantow"}
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps(mp))
    (root / "clone" / "private" / "pd_draft_records.json").write_text(json.dumps([{"name": "Rose Baker"}]))
    (root / "data" / "seed.json").write_text(json.dumps({"pt": "Baker", "full": "Rose Baker"}))
    scrub.main([str(root)])


def test_help_prints_usage_and_never_treats_a_flag_as_a_project(tmp_path, capsys):
    import os
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert scrub.main(["--help"]) == 0 and scrub.main(["-x"]) == 2
    finally:
        os.chdir(cwd)
    assert not any(tmp_path.iterdir())  # `scrub.py --help` creates no directory named "--help"


def test_pre_commit_hook_replaces_unlisted_recorded_values_so_no_commit_is_refused(tmp_path):
    """An ID, phone or name the frames show but nobody listed is replaced, not just refused: refused commits send the
    build searching by hand for the value a RED named. The hook replaces every value either gate would report, consistently, and
    the commit goes through with no recorded value in the blob."""
    root = project(tmp_path)
    with (root / ".gitignore").open("a") as fh:
        fh.write("clone/personal_data.txt\n")
    v = root / "clone" / "frames" / "v1"
    (v / "index.json").write_text(json.dumps([{"frame": "f1", "t": 0.0}]))
    (v / "ocr.json").write_text(json.dumps({"f1": "Patient Lists\nMRN: KQ48213907\nFax: (415) 172-3391\n"
                                                  "Ordering: Dr. Halvard Brixtonmere"}))
    hooks = SCRIPTS.parents[1] / "verify-benchmark" / "scripts" / "git_hooks.py"
    env_git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*env_git, "add", ".gitignore", "clone/config.json"], check=True)
    subprocess.run([*env_git, "commit", "-q", "--no-verify", "-m", "init"], check=True)
    r = subprocess.run([sys.executable, str(hooks), "install"], cwd=root, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    (root / "data" / "seed.json").write_text(json.dumps({
        "mrn": "KQ48213907", "fax": "(415) 172-3391", "doctor": "Dr. Halvard Brixtonmere", "menu": "Patient Lists",
        "patient": "Quillon Parkerson"}))
    (root / "data" / "task.json").write_text(json.dumps({"goal": "Fax the order to (415) 172-3391",
                                                         "evals": [{"expected_value": "KQ48213907"}]}))
    subprocess.run([*env_git, "add", "data/seed.json", "data/task.json"], check=True)
    c = subprocess.run([*env_git, "commit", "-q", "-m", "seed"], capture_output=True, text=True, timeout=180)
    assert c.returncode == 0, c.stdout + c.stderr
    seed = subprocess.run([*env_git, "show", "HEAD:data/seed.json"], capture_output=True, text=True).stdout
    task = subprocess.run([*env_git, "show", "HEAD:data/task.json"], capture_output=True, text=True).stdout
    for real in ("KQ48213907", "172-3391", "Brixtonmere", "Halvard", "Quillon", "Parkerson"):
        assert real not in seed + task, real
    s, t = json.loads(seed), json.loads(task)
    assert s["menu"] == "Patient Lists"  # interface text stays
    assert t["evals"][0]["expected_value"] == s["mrn"] and s["fax"] in t["goal"]  # same value, same surrogate
    assert len(s["mrn"]) == 10 and s["mrn"][:2].isalpha() and s["mrn"][2:].isdigit()  # same shape
    assert "KQ48213907" not in c.stderr + c.stdout  # never printed


def test_a_listed_misread_labels_lone_word_is_never_replaced_in_code(tmp_path):
    """personal_data.txt may list a misread interface label such as "Example Once"; deid_scan reports a listed term's
    single words, so privacy_fix must not turn the template's "once" into a surname in server.py. A lone ordinary word
    stays; the full listed term is still
    replaced, and so is a person's distinctive name word."""
    if not scrub.dictionary():
        pytest.skip("no system word list")
    root = project(tmp_path)
    (root / "clone" / "personal_data.txt").write_text("Quillon Parkerson\nExample Once\n")
    (root / "clone" / "private" / "pd_draft_records.json").write_text(json.dumps(
        [{"name": "Example Once"}, {"name": "Quillon Parkerson"}]))
    mp_file = root / "clone" / "private" / "surrogates-surrogate_records.json"
    mp = json.loads(mp_file.read_text())
    mp["maps"]["fullname"] |= {"Example Once": "Brill Duncan"}
    mp_file.write_text(json.dumps(mp))
    (root / "server.py").write_text('# run once at start\nOWNER = "Parkerson"\n')
    (root / "data" / "notes.json").write_text(json.dumps({"label": "Example Once"}))
    assert scrub.main([str(root)]) == 0
    text = (root / "server.py").read_text()
    assert "run once at start" in text and "Parkerson" not in text, text
    assert "Example Once" not in (root / "data" / "notes.json").read_text()


def test_changes_on_a_200kb_one_line_seed_is_fast_and_keeps_its_classes():
    """Diffing each changed line character by character stalls on a one-line JSON seed (36 s at 27 KB, no end at
    100 KB), and with it the pre-commit hook and commit_units.sh. A long line is diffed on words; the output is the same (line, class) list a short line gives."""
    code = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
import scrub
recs = [{"id": i, "name": "Zed Quorra" if i == 1500 else f"Pat Smith{i}", "dob": "2026-02-10" if i == 900 else "",
         "note": "x" * 20} for i in range(3000)]
old = json.dumps(recs)
new = old.replace("Zed Quorra", "Ann Lee").replace("2026-02-10", "2026-05-11")
assert len(old) > 200_000 and "\n" not in old
t = time.time()
got = scrub.changes(old, new)
dt = time.time() - t
short = scrub.changes('{"name": "Zed Quorra", "dob": "2026-02-10"}', '{"name": "Ann Lee", "dob": "2026-05-11"}')
print(json.dumps([dt, got, short]))
'''
    r = subprocess.run([sys.executable, "-c", code, str(SCRIPTS)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    dt_, got, short = json.loads(r.stdout)
    assert dt_ < 2, dt_
    assert sorted(map(tuple, got)) == sorted(map(tuple, short)) == [(1, "date"), (1, "name")]


def test_a_recorded_label_phrase_keeps_its_word_while_a_lone_surname_is_still_replaced(tmp_path):
    """OCR can read "Phone" of a "Home Phone" label beside a patient's name into the drafted name; the scrub must not
    turn every "Home Phone" and "Mobile Phone" label into "Home <surrogate first name>". Interface labels the recordings show are protected as whole phrases; a name's word alone ("Brown", a dictionary word and a
    census surname) is still replaced wherever it stands, so a lone surname never ships."""
    if not scrub.dictionary():
        pytest.skip("no system word list")
    root = project(tmp_path)
    mp_file = root / "clone" / "private" / "surrogates-surrogate_records.json"
    mp = json.loads(mp_file.read_text())
    mp["maps"]["name"] |= {"phone": "carla", "pelvorne": "vantow", "brown": "ashdown", "dorothy": "imelda"}
    mp["maps"]["fullname"] |= {"phone pelvorne": "Carla Vantow", "dorothy brown": "Imelda Ashdown"}
    mp_file.write_text(json.dumps(mp))
    (root / "clone" / "private" / "pd_draft_records.json").write_text(json.dumps(
        [{"name": "Phone Pelvorne"}, {"name": "Dorothy Brown"}]))
    ocr = {f"f{k}": "Patient Chart\nHome Phone\nMobile Phone: (650) 555-0100\nDorothy Brown" for k in range(3)}
    (root / "clone" / "frames" / "v1" / "ocr.json").write_text(json.dumps({"frames": ocr}))
    # a label counts on 2+ distinct screens or recordings, not on frames of one screen
    (root / "clone" / "frames" / "v2").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "frames" / "v2" / "ocr.json").write_text(json.dumps({"frames": {
        "g1": "Demographics\nHome Phone\nMobile Phone: (650) 555-0101"}}))
    (root / "data" / "seed.json").write_text(json.dumps({
        "labels": ["Home Phone", "Mobile Phone", "HOME PHONE"], "full": "Phone Pelvorne", "attending": "Dr. Brown",
        "sort": "Brown, D.", "note": "Seen by Brown today", "pt": "Dorothy Brown"}))
    scrub.main([str(root)])
    seed = json.loads((root / "data" / "seed.json").read_text())
    assert seed["labels"] == ["Home Phone", "Mobile Phone", "HOME PHONE"], seed
    assert seed["full"] == "Carla Vantow" and seed["pt"] == "Imelda Ashdown", seed
    for k in ("attending", "sort", "note"):  # a lone surname in a name context is replaced everywhere
        assert "Brown" not in seed[k] and "Ashdown" in seed[k], seed


def test_a_field_label_in_a_drafted_name_is_no_name_word(tmp_path):
    """A drafted name holding a field label ("Quorin Phone", read off one table line) must not make "phone" a name
    word and turn the interface label "Phone" into a surrogate name. Label words never count as name words;
    the other words of the name still do."""
    priv = tmp_path / "clone" / "private"
    priv.mkdir(parents=True)
    (priv / "pd_draft_records.json").write_text(json.dumps([{"name": "Quorin Phone"}, {"name": "Fax, Trelian"}]))
    assert scrub.people_words(tmp_path) == {"quorin", "trelian"}
