"""seed_check: filler rows reuse a small pool of invented birth dates; above 3 distinct, a WARN and an open item.

    python3 -m pytest -q tests/test_051_checks_seed_pool.py
"""
import json
import random

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import seed_check as sc  # noqa: E402


def auths(dobs, key="dob"):
    """Auth records each carrying a nested patient with a birth date (the shape of a PA build's filler rows)."""
    return {"auths": [{"id": f"A{i:03d}", "patient": {"name": "n", key: d}} for i, d in enumerate(dobs)]}


def random_dobs(n, seed=1):
    rng = random.Random(seed)
    return [f"{rng.randint(1940, 1990)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}" for _ in range(n)]


def test_43_random_dobs_warn_with_an_open_item():
    warn, items = sc.date_pool(auths(random_dobs(43)))
    assert len(warn) == 1 and warn[0].startswith(
        "WARN seed auths[].patient.dob: 43 distinct invented birth dates: reuse a pool of <= 2"), warn
    assert len(items) == 1 and items[0]["field"] == "auths[].patient.dob" and items[0]["invented_dates"] == 43


def test_43_records_over_2_dates_do_not_warn():
    assert sc.date_pool(auths(["1961-03-04", "03/04/1961", "1972-11-20"] * 14 + ["1972-11-20"])) == ([], [])


def test_surrogate_dates_are_not_counted(tmp_path):
    """Recorded people keep their surrogate dates: the surrogate side of the map is not invented."""
    rec = random_dobs(6, seed=2)   # six recorded people, surrogate dates written in another format
    priv = tmp_path / "clone" / "private"
    priv.mkdir(parents=True)
    us = [f"{d[5:7]}/{d[8:10]}/{d[:4]}" for d in rec]
    (priv / "surrogates-surrogate_records.json").write_text(json.dumps(
        {"dates": [[f"p{i}", "dob", "real", u] for i, u in enumerate(us)], "maps": {"name": {"a": "b"}}}))
    st = auths(rec + ["1950-01-02", "1960-02-03"] * 20)
    assert sc.date_pool(st)[0], "without the map the six recorded dates count"
    assert sc.date_pool(st, sc.surrogate_days(tmp_path)) == ([], [])


@pytest.mark.parametrize("key, kind", [
    ("dob", "birth"), ("DOB", "birth"), ("date_of_birth", "birth"), ("dateOfBirth", "birth"), ("birthDate", "birth"),
    ("birthdate", "birth"), ("patient_birth_date", "birth"), ("patientBirthDate", "birth"), ("patient_dob", "birth"),
    ("dobDisplay", "birth"), ("birthday", "birth"), ("date_of_death", "death"), ("dateOfDeath", "death"),
    ("deceased_date", "death"), ("deathDate", "death"), ("dod", "death"),
])
def test_birth_and_death_date_keys_count(key, kind):
    warn = sc.date_pool(auths(random_dobs(5), key))[0]
    assert len(warn) == 1 and f"5 distinct invented {kind} dates" in warn[0], (key, warn)


def test_eval_and_other_date_keys_do_not_count():
    assert sc.date_pool(auths(random_dobs(5), "_dob")) == ([], [])          # eval-only keys
    assert sc.date_pool(auths(random_dobs(5), "admit_date")) == ([], [])    # not an identifier date
    assert sc.date_pool(auths(random_dobs(3)))[0] == []                     # 3 distinct: at the limit
    assert sc.date_pool(auths(["n/a", "", "unknown", "1980"] * 3)) == ([], [])
    assert sc.date_pool(auths(random_dobs(5), "birth_place")) == ([], [])  # birth word, no date word
    assert sc.date_pool(auths(random_dobs(5), "update_date")) == ([], [])  # date word, no birth/death word


def test_the_pool_is_counted_per_field_not_per_leaf_key():
    """Two fields that each keep a pool of 2 (the patient's and the guarantor's dob) do not add up to a WARN; records
    keyed by id (a dict of records) are one field, like an array."""
    st = {"auths": [{"id": f"A{i}", "patient": {"dob": ["1961-03-04", "1972-11-20"][i % 2]},
                     "guarantor": {"dob": ["1955-06-07", "1949-08-09"][i % 2]}} for i in range(20)]}
    assert sc.date_pool(st) == ([], [])
    by_id = {"patients": {f"P{i:03d}": {"name": "n", "dob": d} for i, d in enumerate(random_dobs(6))}}
    warn = sc.date_pool(by_id)[0]
    assert len(warn) == 1 and warn[0].startswith("WARN seed patients{}.dob: 6 distinct"), warn


def test_main_writes_the_pool_item_to_the_evidence(tmp_path, capsys):
    st = tmp_path / "state.json"
    st.write_text(json.dumps(auths(random_dobs(43))))
    rc = sc.main(["--state", str(st), "--evidence", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0 and "WARN seed auths[].patient.dob: 43 distinct invented birth dates" in out, out
    ev = json.loads(next((tmp_path / "clone" / "evidence").glob("seed-*.json")).read_text())
    assert any(x.get("field") == "auths[].patient.dob" and x.get("invented_dates") == 43 for x in ev["open"]), ev


def test_the_pool_warn_reads_as_an_actionable_seed_warn():
    """The shell unit's stop hold counts `WARN seed ...` lines except the "fine if no recorded screen lists" kind, cut
    at 160 characters: the pool line is one, with its key and count inside the cut."""
    ln = sc.date_pool(auths(random_dobs(43)))[0][0]
    assert ln.startswith("WARN seed ") and "fine if no recorded screen lists" not in ln
    assert "dob: 43 distinct invented birth dates" in ln[:160]
