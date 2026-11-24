#!/usr/bin/env python3
"""Task drafts from the recordings: one skeleton per workflow recording, written before the first fan-out (the screen
briefs quote the drafts' golden steps, so each unit knows which of its controls a task uses).

usage: draft_tasks.py <project> [--force]

Reads clone/private/steps/<video>.md (brief.py writes it: one numbered line per recorded step, a value as its
kind and the recorded value) and writes clone/private/drafts/wf-<slug>.json (never committed) for every workflow recording: one golden
placeholder and one step_by_step line per recorded step, with "provenance" listing the recorded step number behind
each step_by_step line (agents read step_by_step, so the citation stays out of its text), plus an eval stub per
recorded value, per row the recording removes from a list and per record action a notice confirms. Every name or
value the frames must supply reads "TODO: ...": complete them from the frames. A draft is an input to the work table
of clone/private/task_plan.md, never a task: task-builders write the tasks from the plan (write-tasks skill).
Why: a task drafted from memory comes out shorter than the recorded workflow and skips fields; a draft with every
recorded step keeps the whole workflow, and each step stays traceable to the recording. An existing draft is never
overwritten (the lead edits it) unless --force.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from brief import MARK, NOTICE_MARK, STEP_EVENTS, misread_hits  # noqa: E402  the step trace keeps at most this many events per recording

LINE = re.compile(r"^(\d+)\. t=(\d+)s · (.*)$")
IMAGE = re.compile(r"^steps_.+\.jpg #\d+$")
OPTION = re.compile(r"the option or text '(.+)'$")
FREE = re.compile(r"free text \((\d+) words\)(?: '.*')?$")
SEARCH = re.compile(r"^(search|find|filter)\b", re.I)   # a query box (label starts so): its text narrows a list, nothing saves it
# a dialog the recording opens to attach a document, read from the UI's own words in its title
ATTACH = re.compile(r"\b(?:attach(?:es|ed|ing|ments?)?|upload(?:s|ed|ing)?)\b", re.I)
RUBRIC_WORDS = 6   # V9: free text of 6 or more words is read by a rubric or a phrase check


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def parse(md: str) -> tuple[str, str, list[dict]]:
    """(video, kind, steps) from a steps file; a step is {n, t, screen, control, what}."""
    lines = md.splitlines()
    m = re.match(r"^# (.+?) \((\w+) recording\)", lines[0] if lines else "")
    video, kind = (m.group(1), m.group(2)) if m else ("", "")
    steps = []
    for line in lines[1:]:
        lm = LINE.match(line)
        if not lm:
            continue
        parts = lm.group(3).split(" · ")
        if len(parts) > 3 and IMAGE.match(parts[-1]):
            parts = parts[:-1]
        if len(parts) < 3:
            continue
        screen, control, what = parts[0], parts[1], " · ".join(parts[2:])
        rest = parts[1:]   # a control name may itself hold " · ": the event text repeats the control's name,
        for k in range(len(rest) - 1, 1, -1):   # so the control is the longest head the rest of the line contains
            if " · ".join(rest[:k]) in " · ".join(rest[k:]):
                control, what = " · ".join(rest[:k]), " · ".join(rest[k:])
                break
        steps.append({"n": int(lm.group(1)), "t": int(lm.group(2)), "screen": "" if screen == "?" else screen,
                      "control": "" if control == "-" else control, "what": what})
    return video, kind, steps


ROW = "a row left the list"
ROW_STUB = {"type": "jmespath", "query": "TODO: the state path of the record the action changes", "expected_value": "TODO",
            "why": "the recording removes this row; the eval must name the one record (a wrong record fails)"}


NEAR_S = 5  # seconds: a list count falling this soon after a removal notice (or before it) is the same removal
REMOVAL = re.compile(r"\b(?:cleared|removed|deleted|archived|dismissed)\s+from\b", re.I)
NOTICE_STUB = {"type": "jmespath", "query": "TODO: the state path of the record action the notice confirms",
               "expected_value": "TODO",
               "why": "the recording confirms this record action with a notice; a run that skips it must fail"}


def todo(what: str, hint: str, **extra) -> dict:
    """A golden placeholder: the recording shows THAT a step happened, rarely HOW (a screen change names where it went,
    not the control clicked; a native select and a custom one look the same; typing merges into one value; a click
    that changes nothing visible is missing). The lead writes the real step (one action key) from the frames."""
    return {"todo": what, "hint": hint, **extra}


def action(s: dict, prev_screen: str) -> tuple[dict | None, dict | None, str]:
    """(golden placeholder or None, eval stub or None, step_by_step text) for one recorded step."""
    what, scr, ctl = s["what"], s["screen"] or prev_screen or "the screen", s["control"]
    on = f"On {scr}"
    if what.startswith("starts on "):
        return None, None, f"Start on {scr}."
    if what.startswith("opened "):
        src = prev_screen or "the previous screen"
        if ROW not in what and NOTICE_MARK in what:   # the control that did the action also left the screen
            return (todo(f"the control on {src} that does the record action the notice on {scr} confirms (it may "
                         f"also open {scr})", "click"), NOTICE_STUB,
                    f"On {src}: do the record action; {scr} opens and confirms it.")
        return (todo(f"the control on {src} that opens {scr}", "click"), ROW_STUB if ROW in what else None,
                f"On {src}: open {scr}." + (" A row left the list: the record action happens here." if ROW in what else ""))
    if " got " in what:
        field = ctl or "TODO: the field's label"
        kind = what.split(" got ", 1)[1]
        if SEARCH.match(field) and not OPTION.search(what):   # no eval stub: a query is never saved, so an eval on it would read nothing
            return (todo(f"type the query in {field}: {kind} (the recorded value, or the goal's when it names another)",
                         "fill", field=field), None, f"{on}: search with {field}.")
        stub = {"type": "jmespath", "query": f"TODO: the state path {field} is saved to", "expected_value": "TODO: from the golden end state",
                "why": f"the recording sets {field} ({kind})"}
        om = OPTION.search(what)
        if om:
            return (todo(f"choose '{om.group(1)}' in {field}", "select only for a native <select>; an in-page list or "
                         "choice control is a click on the field, then a click on the option", field=field,
                         option=om.group(1)), stub, f"{on}: choose '{om.group(1)}' in {field}.")
        fm = FREE.search(what)
        if fm and int(fm.group(1)) >= RUBRIC_WORDS:
            stub = {"type": "llm_judge", "rubric": f"TODO: what the {field} text must state",
                    "why": f"free text of {fm.group(1)} words"}
        return (todo(f"enter {kind} in {field} (the recorded value, or the goal's when it names another)", "fill",
                     field=field), stub, f"{on}: enter {kind} in {field}.")
    if what.startswith(NOTICE_MARK):
        return (todo("the control that does the record action the notice confirms", "click"), NOTICE_STUB,
                f"{on}: do the record action the notice confirms.")
    if ROW in what:
        return (todo("the record action on the row (nth if the name repeats)", "click"), ROW_STUB,
                f"{on}: act on the record so its row leaves the list.")
    if what.startswith("a dialog or panel appeared") and ATTACH.search(what):
        # attaching is a state change the save depends on, and a generic "open the dialog" step let a task skip it
        title = re.search(r"'(.+)'", what)
        name = title.group(1) if title else "the attach dialog"
        return (todo(f"the control that opens {name} and attaches the document the recording attaches", "click"),
                {"type": "jmespath", "query": "TODO: the state path that lists the attached document",
                 "expected_value": "TODO: from the golden end state", "why": "the recording attaches a document"},
                f"{on}: attach the document ({name}).")
    if what.startswith("a dialog or panel appeared"):
        title = re.search(r"'(.+)'", what)
        return (todo(f"the control that opens {title.group(1) if title else 'the dialog'}", "click"), None,
                f"{on}: open {title.group(1) if title else 'the dialog'}.")
    if what.startswith("a dialog or panel closed"):
        return (todo("the dialog's confirm or close control", "click"), None, f"{on}: confirm or close the dialog.")
    if what.startswith("the view changed"):
        return (todo("the tab, filter or sort control that changes the view", "click"), None, f"{on}: change the view.")
    if re.search(r"\bdownload", what, re.I):
        return todo("the download control", "click"), None, f"{on}: download the document."
    return todo(f"the control behind this step ({what[:60]})", "click"), None, f"{on}: {what[:80]}."


def _noticed(what: str) -> bool:
    return what.startswith(NOTICE_MARK) or (what.startswith("opened ") and NOTICE_MARK in what)


def draft(video: str, steps: list[dict], source: str) -> dict:
    golden, sbs, prov, evals, row_actions = [], [], [], [], []
    prev, start, last = "", "", None   # last: (t, kind, n, what) of the previous kept step
    # a notice names the value step its own line was logged as: the k-th step before it with that field and key
    drop = set()
    for k, s in enumerate(steps):
        m = MARK.search(s["what"]) if s["what"].startswith(NOTICE_MARK) else None
        if m:
            hits = misread_hits(steps, "" if m.group(1) == "-" else m.group(1), m.group(2) + "]", k)
            if int(m.group(3)) < len(hits):
                drop.add(hits[int(m.group(3))])
    absorbed = set()   # steps that already hold a notice and a list count falling: one action each
    for k, s in enumerate(steps):
        g, ev, text = action(s, prev)
        if not start and s["screen"]:
            start = s["screen"]
        if k in drop:
            continue   # the notice's words read as this field's value: the notice step is that action
        kind = "opened" if s["what"].startswith("opened ") else "row" if ev is ROW_STUB else \
            "notice" if ev is NOTICE_STUB else ""
        noticed_last = last and (last[1] == "notice" or (last[1] == "opened" and NOTICE_MARK in last[3]
                                                          and ROW not in last[3]))
        if last and last[2] not in absorbed and (
                (kind == "row" and noticed_last and last[2] not in row_actions) or (kind == "notice" and last[1] == "row")) and \
                0 <= s["t"] - last[0] <= NEAR_S and (
                s["t"] == last[0] or REMOVAL.search(s["what"] if kind == "notice" else last[3])):
            # one clear logged as a notice and as a list count falling, in one frame or the next: one record action,
            # its eval the row stub on the first of the two lines
            absorbed.add(last[2])
            if last[2] not in row_actions:
                row_actions.append(last[2])
                evals[:] = [e for e in evals
                            if not (e.get("trace_step") == last[2] and e.get("why") == NOTICE_STUB["why"])]
                evals.append(dict(ROW_STUB, trace_step=last[2]))
            last = (s["t"], "row", last[2], last[3])   # the merged action: a further count in this frame folds in
            continue
        if kind == "row" and last and last[0] == s["t"] and last[1] in ("opened", "row"):
            # one frame logs one removal twice (the screen change that removed it, or a second list falling): one
            # record action, its eval on the first line
            if last[2] not in row_actions:
                row_actions.append(last[2])
                # the row stub (one named record) replaces a notice stub on that step: one action, one stub
                evals[:] = [e for e in evals
                            if not (e.get("trace_step") == last[2] and e.get("why") == NOTICE_STUB["why"])]
                evals.append(dict(ROW_STUB, trace_step=last[2]))
            continue
        if ev is ROW_STUB:
            row_actions.append(s["n"])
        last = (s["t"], kind, s["n"], s["what"])
        if g is not None:
            golden.append(dict(g, trace_step=s["n"]))
        if ev is not None:
            evals.append(dict(ev, trace_step=s["n"]))
        sbs.append(text)
        prov.append(s["n"])
        if s["screen"]:
            prev = s["screen"]
    return {"id": f"wf-{slug(video)}", "workflow": f"wf-{slug(video)}", "draft": True, "source": source,
            "goal": "TODO: the record and the inputs no screen shows; never the decision (review ... and determine ...)",
            "start": f"TODO: the route of {start or 'the first recorded screen'}",
            "seed": "TODO: an int", "tier": "TODO: easy, medium or hard", "origin": "create",
            "max_steps": "TODO: at least 2 x golden gestures (a fill or a select counts 2)",
            "golden": golden, "step_by_step": sbs, "provenance": prov, "evals": evals,
            "row_actions_trace_steps": row_actions,
            "recorded_steps": len(steps), "golden_actions": len(golden),
            "note": "TODO: delete this note when the draft is complete. golden entries are placeholders ({todo, hint, trace_step}); replace each with one real step (click, "
                    "fill, select, key ...) from the frames, add steps the recording does not show (a click that changed "
                    "nothing visible, a field typed in two parts) with a step_by_step line and its provenance entry each, "
                    "keep provenance aligned with step_by_step and replace every TODO. The draft feeds the work table of "
                    "clone/private/task_plan.md; it is never moved to clone/tasks/ (task-builders write the tasks)"}


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    root, force = Path(args[0]).resolve(), "--force" in argv
    steps_dir, out_dir = root / "clone" / "private" / "steps", root / "clone" / "private" / "drafts"
    made = kept = 0
    for f in sorted(steps_dir.glob("*.md")):
        video, kind, steps = parse(f.read_text(errors="replace"))
        if kind != "workflow" or not steps:
            continue
        d = draft(video or f.stem, steps, f"clone/private/steps/{f.name}")
        out = out_dir / f"{d['id']}.json"
        if out.exists() and not force:
            kept += 1
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(d, indent=1) + "\n")
        made += 1
        size, cap = d["golden_actions"], STEP_EVENTS["workflow"]
        note = ""
        if d["recorded_steps"] >= cap:
            note += (f"; the step trace keeps every labelled field once, but past {cap} events a repeated entry, an "
                     "unlabelled field or a confirmation may be thinned out: add each one the frames show between the "
                     "drafted steps")
        print(f"{out.relative_to(root)}: {size} golden action(s) from {d['recorded_steps']} recorded step(s){note}")
    print(f"draft_tasks: {made} written, {kept} kept (already drafted). Complete each TODO from the frames; the "
          "drafts feed the work table of clone/private/task_plan.md and are never tasks (task-builders write the "
          "tasks from the plan, write-tasks skill).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
