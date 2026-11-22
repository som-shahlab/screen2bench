"""A keep-list line spares only organisation/product/label kinds, never a person's name, an
id, a date, a phone, an email, an address or a staff-named clinic, in the commit scrub, the privacy autofix and the
brand check. Synthetic values only."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "bench-clone" / "skills"
sys.path[:0] = [str(PLUGIN / "clone-from-videos" / "scripts"), str(PLUGIN / "verify-benchmark" / "scripts")]
import carry_over  # noqa: E402
import scrub  # noqa: E402
from test_scrub import project  # noqa: E402

# kind -> (real, surrogate): every non-organisation value a keep line must never spare
ESCAPES = {
    "id": {"40081234": "M9900001", "ZX-77812": "QQ-00001", "XQB884512301": "AAA000000000"},
    "fullname": {"orrick vellum": "dunmore x"},
    "name": {"Thessaly": "Zorbia", "vellum": "zed", "orrick": "dunmore"},
    "email": {"vorr@kestrelmail.org": "a@b.example"},
    "address": {"14 Quarrel Lane": "1 Main St", "PO Box 4471": "PO Box 1"},
    "phone": {"6503214567": "6505550100"},
    "zip": {"92999": "00000"},
    "org": {"Vellum Orrick Clinic": "Zed Clinic"},  # an organisation named after a person in the map
}


def _keep_all(tmp_path, records: bool) -> tuple[Path, dict]:
    root = project(tmp_path)
    if not records:
        (root / "clone" / "personal_data.txt").write_text("")
    else:
        (root / "clone" / "private" / "pd_draft_records.json").write_text(json.dumps([{"name": "Quillon Parkerson"}]))
    maps = {k: dict(v) for k, v in ESCAPES.items()}
    maps["name"].update({"quillon": "zavik", "parkerson": "dunmore"})
    maps["org"]["Plan Type"] = "Zentor Group"  # a recorded label the draft took for an organisation
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps({"maps": maps,
                                                                                          "dates": []}))
    vals = [r for m in ESCAPES.values() for r in m] + ["Parkerson", "Plan Type"]
    (root / "clone" / "carry_over_allow.txt").write_text("".join(f"{v}  # shown as a label\n" for v in vals))
    seed = {f"k{i}": v for i, v in enumerate(vals)} | {"note": "Seen by Mr. Parkerson today"}
    (root / "data" / "seed.json").write_text(json.dumps(seed))
    subprocess.run(["git", "-C", str(root), "add", "data/seed.json"], check=True)
    return root, seed


def _scrubbed(root: Path) -> dict:
    scrub.staged_mode(root, root)
    return json.loads((root / "data" / "seed.json").read_text())


@pytest.mark.parametrize("records", [False, True])
def test_a_keep_line_never_spares_a_mapped_person_id_phone_email_address_or_staff_named_clinic(tmp_path, records):
    root, seed = _keep_all(tmp_path / "keep", records)
    assert carry_over.keep_terms(root) == {"plan type"}  # only the label survives the keep list
    out = _scrubbed(root)
    base_root, _ = _keep_all(tmp_path / "none", records)
    (base_root / "clone" / "carry_over_allow.txt").write_text("")
    base = _scrubbed(base_root)  # the same scrub with no keep list: what it replaces must be replaced with one too
    spared = [seed[k] for k in seed if out[k] == seed[k] != base[k] and seed[k] != "Plan Type"]
    assert spared == []
    assert out["note"] == base["note"] and "Parkerson" not in out["note"]
    assert "Plan Type" in out.values() and "Plan Type" not in base.values()  # the S2 label keep still works


def test_scrub_safe_honours_a_keep_term_only_for_organisation_kinds():
    mapping = {"maps": {"id": {"40081234": "M1"}, "name": {"Thessaly": "Zorbia"}, "zip": {"92999": "00000"},
                        "org": {"Plan Type": "Zentor Group"}}}
    kept = scrub.safe(mapping, set(), set(), {"40081234", "thessaly", "92999", "plan type"})["maps"]
    assert kept["id"] and kept["name"] and kept["zip"] and not kept["org"]


@pytest.mark.parametrize("value", ["40081234", "ZX-77812", "PO Box 4471", "Thessaly Quorn"])
def test_the_privacy_autofix_replaces_a_listed_value_whatever_the_keep_list_says(tmp_path, value):
    import privacy_fix  # noqa: PLC0415
    outs = []
    for keep in ("", f"{value}  # shown as a label\n"):
        root = project(tmp_path / str(len(outs)))
        (root / "clone" / "personal_data.txt").write_text(f"Quillon Parkerson\n{value}\n")
        (root / "clone" / "carry_over_allow.txt").write_text(keep)
        (root / "app.js").write_text(f"const v = '{value}';\n")
        privacy_fix.fix(root, [root / "app.js"])
        outs.append((root / "app.js").read_text())
    assert value not in outs[0]  # the autofix replaces it with no keep line ...
    assert value not in outs[1]  # ... and a keep line does not spare it


def test_the_brand_check_ignores_a_keep_line_for_a_brand_that_is_a_mapped_persons_name(tmp_path):
    import brand_scan  # noqa: PLC0415
    brand = "Zentrova Mutual"
    root = project(tmp_path)
    (root / "clone" / "private").mkdir(parents=True, exist_ok=True)
    (root / "clone" / "private" / "brands.txt").write_text(brand + "\n")   # the plugin ships no names
    mp = root / "clone" / "private" / "surrogates-surrogate_records.json"
    m = json.loads(mp.read_text())
    m["maps"]["fullname"][brand.lower()] = "Zavik Dunmore"
    mp.write_text(json.dumps(m))
    (root / "clone" / "carry_over_allow.txt").write_text(f"{brand}  # the app's own product name, public\n")
    assert carry_over.keep_terms(root) == set()



def test_a_keep_line_never_spares_a_word_of_a_name_only_the_personal_data_file_holds(tmp_path):
    # a person in personal_data.txt but not in the map, kept through an org or orgword map entry
    root = project(tmp_path)
    (root / "clone" / "personal_data.txt").write_text("Alma Quist\n")
    maps = {"org": {"Quist Pediatrics": "Zed Pediatrics"}, "orgword": {"quist": "zed"}}
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps({"maps": maps,
                                                                                          "dates": []}))
    (root / "clone" / "carry_over_allow.txt").write_text("Quist Pediatrics  # a clinic\nquist  # shown as a label\n")
    assert carry_over.keep_terms(root) == set()
    (root / "data" / "seed.json").write_text(json.dumps({"a": "Quist Pediatrics", "b": "Seen by Dr. Quist"}))
    subprocess.run(["git", "-C", str(root), "add", "data/seed.json"], check=True)
    out = _scrubbed(root)
    assert "Quist" not in out["a"] and "Quist" not in out["b"]


# interface labels holding a generic word of a payer or facility line stay keepable; a name line with a
# DOB, an email or an NPI, and a 2-letter surname, never spare that name through a keep line
OWN_CASES = {
    "plan_type_with_payer": ("Alma Quist\nAcme Health Plan\n", {"org": {"Plan Type": "Zentor Group"}}, "Plan Type", True),
    "connector_for": ("Hospital for Special Surgery\n", {"org": {"Center for Prior Authorization": "Zed Center"}},
                      "Center for Prior Authorization", True),
    "family_medicine": ("Northside Family Medicine\n", {"org": {"Family Medicine Clinic": "Zed Clinic"}},
                        "Family Medicine Clinic", True),
    "short_surname": ("Amy Ng\n", {"org": {"Ng Pediatrics": "Zed Pediatrics"}}, "Ng Pediatrics", False),
    "name_with_dob": ("Alma Quist 03/02/1975\n", {"org": {"Quist Pediatrics": "Zed Pediatrics"}}, "Quist Pediatrics", False),
    "name_with_email": ("Alma Quist <aquist@example.org>\n", {"org": {"Quist Pediatrics": "Zed Pediatrics"}},
                        "Quist Pediatrics", False),
    "name_with_npi": ("Alma Quist, MD 1234567893\n", {"org": {"Quist Pediatrics": "Zed Pediatrics"}}, "Quist Pediatrics", False),
    # a month or compass word is a surname on a person's line; street words, state codes and id words are not names
    "generic_surname_pd_only": ("June West\n", {"org": {"West Pediatrics": "Zed Pediatrics"}}, "West Pediatrics", False),
    "generic_surname_long": ("Rose Long\n", {"org": {"Long Family Practice": "Zed Practice"}}, "Long Family Practice", False),
    "generic_surname_dr": ("June West\n", {"org": {"Dr. West": "Zed"}}, "Dr. West", False),
    "generic_surname_in_namemap": ("June West\n", {"name": {"june west": "zz yy"},
                                                   "org": {"West Pediatrics": "Zed Pediatrics"}}, "West Pediatrics", False),
    "name_glued_to_dob": ("Quist,03/02/1975\n", {"org": {"Quist Pediatrics": "Zed Pediatrics"}}, "Quist Pediatrics", False),
    "csv_line": ("Quist,Alma,1975-03-02\n", {"org": {"Quist Pediatrics": "Zed Pediatrics"}}, "Quist Pediatrics", False),
    "paren_dob": ("Alma Quist(DOB 1975)\n", {"org": {"Quist Pediatrics": "Zed Pediatrics"}}, "Quist Pediatrics", False),
    "apostrophe": ("Siobhan O'Neil\n", {"org": {"O'Neil Pediatrics": "Zed Pediatrics"}}, "O'Neil Pediatrics", False),
    "hyphen": ("Ana Diaz-Ruiz\n", {"org": {"Ruiz Pediatrics": "Zed Pediatrics"}}, "Ruiz Pediatrics", False),
    "single_word": ("Thessaly\n", {"org": {"Thessaly Clinic": "Zed Clinic"}}, "Thessaly Clinic", False),
    "label_st_vs_address": ("14 Quarrel St, Springfield\n", {"org": {"1st Level Review": "Zed Review"}}, "1st Level Review", True),
    "label_no_vs_policy": ("Policy No 4471\n", {"org": {"No Show Clinic": "Zed Clinic"}}, "No Show Clinic", True),
    "label_with_state": ("Springfield, IL 62704\n", {"org": {"IL Medicaid Plan": "Zed Plan"}}, "IL Medicaid Plan", True),
    # a street word is a surname unless the line is a street address; a 5-digit MRN is not a ZIP
    "street_surname_mrn": ("Ann Lane 40213\n", {"org": {"Lane Pediatrics": "Zed Pediatrics"}}, "Lane Pediatrics", False),
    "street_surname": ("Kim Way\n", {"org": {"Way Family Practice": "Zed Practice"}}, "Way Family Practice", False),
    "two_letter_surname_zip": ("Amy Ng 94110\n", {"org": {"Ng Pediatrics": "Zed Pediatrics"}}, "Ng Pediatrics", False),
    "surname_on_address_line": ("Ann Lane, 12 Oak St\n", {"org": {"Lane Pediatrics": "Zed Pediatrics"}},
                                "Lane Pediatrics", False),
    # each field of a line read on its own: an org or address field never spares a surname in another field
    "street_surname_court": ("Joe Court\n", {"org": {"Court Pediatrics": "Zed"}}, "Court Pediatrics", False),
    "street_surname_place": ("Ann Place\n", {"org": {"Place Pediatrics": "Zed"}}, "Place Pediatrics", False),
    "two_letter_on_address": ("Amy Ng, 14 Quarrel St\n", {"org": {"Ng Pediatrics": "Zed"}}, "Ng Pediatrics", False),
    "ui_surname_page": ("Ann Page\n", {"org": {"Page Pediatrics": "Zed"}}, "Page Pediatrics", False),
    "ui_surname_banner": ("Ann Banner\n", {"org": {"Banner Pediatrics": "Zed"}}, "Banner Pediatrics", False),
    "staff_with_specialty": ("Rose Long, MD, Cardiology\n", {"org": {"Long Pediatrics": "Zed"}}, "Long Pediatrics", False),
    "staff_with_clinic": ("June West - Northside Clinic\n", {"org": {"West Pediatrics": "Zed"}}, "West Pediatrics", False),
    "staff_plain_surname_with_clinic": ("Alma Quist, Northside Clinic\n", {"org": {"Quist Pediatrics": "Zed"}}, "Quist Pediatrics", False),
    "semicolon": ("Quist;Alma;1975-03-02\n", {"org": {"Quist Pediatrics": "Zed"}}, "Quist Pediatrics", False),
    "pipe": ("Quist|Alma|40213\n", {"org": {"Quist Pediatrics": "Zed"}}, "Quist Pediatrics", False),
    "id_before_street_surname": ("40213 Ann Lane\n", {"org": {"Lane Pediatrics": "Zed"}}, "Lane Pediatrics", False),
    "list_number_street_surname": ("3 Kim Way\n", {"org": {"Way Pediatrics": "Zed"}}, "Way Pediatrics", False),
    "id_before_two_letter_surname": ("40213 Amy Ng\n", {"org": {"Ng Pediatrics": "Zed"}}, "Ng Pediatrics", False),
    "address_then_care_of": ("12 Oak St, c/o Ann Lane\n", {"org": {"Lane Pediatrics": "Zed"}}, "Lane Pediatrics", False),
    "caps_two_letter_before_mrn": ("AMY NG 40213\n", {"org": {"NG Pediatrics": "Zed"}}, "NG Pediatrics", False),
    "org_line_then_person": ("Ann Lane\nLane Pediatrics\n", {"org": {"Lane Pediatrics": "Zed"}}, "Lane Pediatrics", False),
    "lead_mrn_tab": ('40213\tAmy\tNg\n', {"org": {'Ng Pediatrics': "Zed Group"}}, 'Ng Pediatrics', False),
    "lead_mrn_tab_lane": ('40213\tAnn\tLane\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "lead_dob_words": ('3 Mar 1975 Ann Lane\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "lead_number_name": ('2 Ann Lane\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "numbered_list": ('1 Kim Way\n', {"org": {'Way Pediatrics': "Zed Group"}}, 'Way Pediatrics', False),
    "nosep_cred_spec": ('Rose Long MD Cardiology\n', {"org": {'Long Pediatrics': "Zed Group"}}, 'Long Pediatrics', False),
    "slash_clinic": ('June West / Northside Clinic\n', {"org": {'West Pediatrics': "Zed Group"}}, 'West Pediatrics', False),
    "endash_clinic": ('June West – Northside Clinic\n', {"org": {'West Pediatrics': "Zed Group"}}, 'West Pediatrics', False),
    "paren_clinic": ('June West (Northside Clinic)\n', {"org": {'West Pediatrics': "Zed Group"}}, 'West Pediatrics', False),
    "tab_clinic": ('Ann Page\tBilling Dept\n', {"org": {'Page Pediatrics': "Zed Group"}}, 'Page Pediatrics', False),
    "colon_clinic": ('Northside Clinic: Ann Page\n', {"org": {'Page Pediatrics': "Zed Group"}}, 'Page Pediatrics', False),
    "nosep_ui_dept": ('Dr Ann Page Billing Office\n', {"org": {'Page Pediatrics': "Zed Group"}}, 'Page Pediatrics', False),
    "dash_nospace": ('Ann Page-Billing Office\n', {"org": {'Page Pediatrics': "Zed Group"}}, 'Page Pediatrics', False),
    "name_colon": ('Name: Ann Lane\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "last_first": ('Lane, Ann\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "caps": ('ANN LANE 94110\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "caps_ng": ('AMY NG 94110\n', {"org": {'Ng Pediatrics': "Zed Group"}}, 'Ng Pediatrics', False),
    "person_addr_nosep": ('Ann Lane 12 Oak St\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "st_zip_surname": ('Amy,NG 94110\n', {"org": {'Ng Pediatrics': "Zed Group"}}, 'Ng Pediatrics', False),
    "multiline": ('Patient:\nAnn\nLane\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "org_only_line": ('Lane Pediatrics\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "lbl_1st_level": ('Alma Quist, 14 Quarrel St, IL 62704\n', {"org": {'1st Level Review': "Zed Group"}}, '1st Level Review', True),
    "lbl_il_medicaid": ('Alma Quist, 14 Quarrel St, IL 62704\n', {"org": {'IL Medicaid Plan': "Zed Group"}}, 'IL Medicaid Plan', True),
    "lbl_no_show": ('Alma Quist\nNorthside Clinic\n', {"org": {'No Show Clinic': "Zed Group"}}, 'No Show Clinic', True),
    "lbl_attending_line": ('Attending: Ann Lane\n', {"org": {'Attending Physician': "Zed Group"}}, 'Attending Physician', True),
    "lbl_ordering_line": ('Ordering Provider: Ann Lane\n', {"org": {'Ordering Provider': "Zed Group"}}, 'Ordering Provider', True),
    "lbl_addr_city": ('12 Oak St Springfield IL 62704\n', {"org": {'Springfield Clinic': "Zed Group"}}, 'Springfield Clinic', False),   # a city, compass or plan word may be a surname: blocked
    "lbl_plan_line": ('Plan: Acme Gold PPO\n', {"org": {'Gold PPO Plan': "Zed Group"}}, 'Gold PPO Plan', False),   # a city, compass or plan word may be a surname: blocked
    "id_addr_one_field": ('40213 Ann Lane 12 Oak St\n', {"org": {'Lane Pediatrics': "Zed Group"}}, 'Lane Pediatrics', False),
    "id_name_apt": ('40213 Amy Ng Apt 4\n', {"org": {'Ng Pediatrics': "Zed Group"}}, 'Ng Pediatrics', False),
    "saint_surname": ('40213 Mary St John\n', {"org": {'John Pediatrics': "Zed Group"}}, 'John Pediatrics', False),
    "lbl_addr_full": ('Alma Quist, 14 Quarrel Street, Springfield, IL 62704\n', {"org": {'Plan Type': "Zed Group"}}, 'Plan Type', True),
    "lbl_il_nosep": ('12 Oak St Springfield IL 62704\n', {"org": {'IL Medicaid Plan': "Zed Group"}}, 'IL Medicaid Plan', True),
    "lbl_street_full": ('14 Quarrel Street\n', {"org": {'Street Address': "Zed Group"}}, 'Street Address', False),   # a full street word may be a surname: blocked
    "lbl_main_north": ('12 Main St North\n', {"org": {'Main Menu': "Zed Group"}}, 'Main Menu', False),   # a city, compass or plan word may be a surname: blocked
    "surname_orgword": ("Ann Group\n", {"org": {"Group Pediatrics": "Zed Group"}}, "Group Pediatrics", False),
    "surname_street_word": ("Ann Street\n", {"org": {"Street Pediatrics": "Zed Group"}}, "Street Pediatrics", False),
    "surname_two_letter_abbr": ("Amy Po\n", {"org": {"Po Pediatrics": "Zed Group"}}, "Po Pediatrics", False),
    "surname_unit_word_before_org": ("Ann Care, Primary Care\n", {"org": {"Care Pediatrics": "Zed Group"}},
                                     "Care Pediatrics", False),
    "surname_org_word_after_title": ("Dr Ann Vision\n", {"org": {"Vision Pediatrics": "Zed Group"}}, "Vision Pediatrics",
                                     False),
    "po_box_label": ("Ann Lane, PO Box 4471\n", {"org": {"Box Office": "Zed Group"}}, "Box Office", True),
    "caps_state_shaped_surname": ("AMY MA 40213\n", {"org": {"Ma Pediatrics": "Zed Group"}}, "Ma Pediatrics", False),
    "caps_credential_shaped_surname": ("ANH DO 40213\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "title_before_label_colon": ("Dr Page: notes\n", {"org": {"Page Pediatrics": "Zed Group"}}, "Page Pediatrics", False),
    "ui_surname_as_label": ("Page: Ann\n", {"org": {"Page Pediatrics": "Zed Group"}}, "Page Pediatrics", False),
    "id_word_before_date": ("Ji No 1975-03-02\n", {"org": {"No Pediatrics": "Zed Group"}}, "No Pediatrics", False),
    "zero_width_inside_surname": ("Ann La\u200bne\n", {"org": {"Lane Pediatrics": "Zed Group"}}, "Lane Pediatrics", False),
    "role_word_stays_keepable": ("Ann Lane (Patient)\n", {"org": {"Patient Portal": "Zed Group"}}, "Patient Portal", True),
    "caps_credential_surname_mixed_case": ("Anh DO 40213\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "policy_label_stays_keepable": ("Policy No 4471\n", {"org": {"Policy Holder": "Zed Group"}}, "Policy Holder", True),
    "title_beside_risk_surname": ("Dr Street\n", {"org": {"Street Pediatrics": "Zed Group"}}, "Street Pediatrics", False),
    "title_mr_box": ("Mr Box\n", {"org": {"Box Pediatrics": "Zed Group"}}, "Box Pediatrics", False),
    "stop_word_beside_risk_surname": ("Ann Street DOB 1975-03-02\n", {"org": {"Street Pediatrics": "Zed Group"}}, "Street Pediatrics", False),
    "role_beside_risk_surname": ("Ann Group Patient\n", {"org": {"Group Pediatrics": "Zed Group"}}, "Group Pediatrics", False),
    "caps_credential_first": ("DO, Anh\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "risk_word_as_label": ("Street: Ann\n", {"org": {"Street Pediatrics": "Zed Group"}}, "Street Pediatrics", False),
    "room_surname": ("Ann Room\n", {"org": {"Room Pediatrics": "Zed Group"}}, "Room Pediatrics", False),
    "service_surname": ("Ann Service\n", {"org": {"Service Pediatrics": "Zed Group"}}, "Service Pediatrics", False),
    "id_word_surname_before_mrn": ("Ji No 40213\n", {"org": {"No Pediatrics": "Zed Group"}}, "No Pediatrics", False),
    "payer_line_keeps_org_word_labels": ("Alma Quist\nAcme Health Plan\n", {"org": {"Health Summary": "Zed Group"}},
                                         "Health Summary", True),
    "caps_credential_after_id_csv": ("40213,DO,Anh,1975-03-02\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "caps_credential_after_id_pipe": ("40213|PA|Jin\n", {"org": {"Pa Pediatrics": "Zed Group"}}, "Pa Pediatrics", False),
    "member_id_label_line": ("Member ID: 40213\n", {"org": {"Member Portal": "Zed Group"}}, "Member Portal", True),
    "plan_label_line": ("Plan: Acme Gold\n", {"org": {"Plan Type": "Zed Group"}}, "Plan Type", True),
    "credential_after_name_and_comma": ("Ann Lane, MD, PhD\n", {"org": {"MD Review": "Zed Group"}}, "MD Review", True),
    "caps_credential_in_parens": ("Pt (DO, Anh)\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "caps_credential_after_slash": ("Anh / DO\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "caps_credential_elsewhere_on_line": ("Anh DO, Rose Long, DO\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics",
                                          False),
    "surname_first_after_role": ("Guardian, DO Anh\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "surname_first_after_name": ("Ann Lane, DO Anh\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "first_last_csv": ("Anh,DO,1975-03-02\n", {"org": {"Do Pediatrics": "Zed Group"}}, "Do Pediatrics", False),
    "credential_then_specialty": ("Ann Lane, MD Cardiology\n", {"org": {"MD Review": "Zed Group"}}, "MD Review", True),
}


@pytest.mark.parametrize("case", list(OWN_CASES))
def test_keep_lines_spare_labels_with_generic_words_but_never_a_word_of_a_recorded_name(tmp_path, case):
    pd, maps, keep, kept = OWN_CASES[case]
    root = project(tmp_path)
    (root / "clone" / "personal_data.txt").write_text(pd)
    (root / "clone" / "private" / "surrogates-surrogate_records.json").write_text(json.dumps({"maps": maps, "dates": []}))
    (root / "clone" / "carry_over_allow.txt").write_text(f"{keep}  # shown as a label\n")
    (root / "data" / "seed.json").write_text(json.dumps({"a": keep}))
    subprocess.run(["git", "-C", str(root), "add", "data/seed.json"], check=True)
    assert (_scrubbed(root)["a"] == keep) is kept


@pytest.mark.parametrize("asked, landed, moved", [
    ("/plans/gold", "/plans/gold?tab=summary", False), ("/items/7", "/items/7/", False),
    ("/items/7", "/login", True), ("/items/7", "/items/8", True), ("/#/items/7", "/#/login", True),
    ("/#/items/7", "/#/items/7?tab=a", False), ("/items/7", "/items/7#summary", False), ("/#!/items/7", "/#!/login", True),
    ("/", "/#/login", True), ("/items/7", "/items/7#/", False)])
def test_compare_sheet_counts_a_resolved_page_as_redirected_only_when_it_moved(asked, landed, moved):
    import compare_sheet
    base = "http://127.0.0.1:1"
    assert (compare_sheet._page(base + landed) != compare_sheet._page(base + asked)) is moved
