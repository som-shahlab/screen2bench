"""0.52 T1-1: a workflow recording's transcript keeps every labelled field it fills and every option it picks.

A long form thinned to its screens drafted a task with 8 of the 23 fields its recording fills; drafts are written
from these lines, so the thinning decides how much of the workflow the task covers."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import brief  # noqa: E402


def ev(kind, control="", what=""):
    return {"kind": kind, "control": control, "what": what or kind, "t": 0, "screen": "S"}


def form(n_fields=20, repeats=2, screens=30):
    out = [ev("screen") for _ in range(screens)]
    for k in range(n_fields):
        out += [ev("value", f"Field {k}", f"Field {k} got a date") for _ in range(repeats)]
    out.append(ev("value", "Kind", f"Kind got {brief.OPTION_SET} 'A'"))
    out.append(ev("value", "Kind", f"Kind got {brief.OPTION_SET} 'B'"))
    out.append(ev("dialog"))
    return out


def labelled(events):
    return {e["control"] for e in events if e["kind"] == "value" and e["control"]}


def test_workflow_keeps_every_labelled_field_and_option():
    events = form()
    kept = brief.thin(events, brief.STEP_EVENTS["workflow"], fields=True)
    assert labelled(kept) == labelled(events)                       # every field the recording fills
    picks = [e for e in kept if brief.OPTION_SET in e["what"]]
    assert len(picks) == 2                                          # both chosen options, not one per control
    assert kept[-1] is events[-1]                                   # the end of the recorded work stays
    assert len(kept) < len(events)                                  # repeats on a kept field are still thinned
    assert [e for e in kept if e["kind"] == "screen"] == [e for e in events if e["kind"] == "screen"]


def test_without_fields_the_old_budget_and_order_hold():
    events = form()
    assert len(brief.thin(events, 40)) == 40                        # tours and every other caller: unchanged
    assert len(labelled(brief.thin(events, 40))) < len(labelled(events))


def test_short_recording_and_unlabelled_values_are_untouched():
    short = form(n_fields=2, repeats=1, screens=3)
    assert brief.thin(short, 40, fields=True) == short
    many = [ev("screen") for _ in range(40)] + [ev("value", "", "a field got a date") for _ in range(10)] + [ev("rows")]
    kept = brief.thin(many, 40, fields=True)
    assert len(kept) == 40                                          # unlabelled values earn no growth (OCR noise)


def test_view_changes_and_unlabelled_values_keep_their_old_share():
    events = [ev("screen") for _ in range(25)] + [ev("view") for _ in range(7)]
    events += [ev("value", f"F{k}", f"F{k} got a date") for k in range(20)] + [ev("value", "", "a field got a code")
                                                                                 for _ in range(6)] + [ev("rows")]
    old, new = brief.thin(events, 40), brief.thin(events, 40, fields=True)
    for kind in ("view", "screen"):
        assert [e for e in new if e["kind"] == kind] == [e for e in old if e["kind"] == kind]
    assert all(e in new for e in old)                               # T1-1 only adds lines
    assert len(labelled(new)) == 20


def test_option_flicker_is_one_line_and_growth_is_bounded():
    events = [ev("screen") for _ in range(39)]
    events += [ev("value", "Kind", f"Kind got {brief.OPTION_SET} 'A'") for _ in range(30)] + [ev("rows")]
    kept = brief.thin(events, 40, fields=True)
    assert sum(1 for e in kept if brief.OPTION_SET in e["what"]) <= 2   # one flicker-free choice (+ the old share)
    noisy = [ev("screen") for _ in range(40)] + [ev("value", f"N{k}", f"N{k} got x") for k in range(500)] + [ev("rows")]
    assert len(brief.thin(noisy, 40, fields=True)) <= 80            # never more than double
