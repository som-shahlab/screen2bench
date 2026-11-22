"""Task-writing rules kept from the earlier check_tasks (not part of the evaluation): goal contradictions
against the task's own records, goals that script a detour or forbid a pressed control, evals on fields the goal never
asks for, workflow coverage of each workflow recording, answer keys and rubrics backed by a recorded frame, and the
repeat note. check_tasks.py runs them next to the V checks."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


# ---------------------------------------------------------------- grounding
def _norm(s) -> str:
    return " ".join(str(s).lower().split())


def _bare(s) -> str:
    return re.sub(r"[^0-9a-z]", "", str(s).lower())


_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def _date(value):
    """(year, month, day) for an ISO or US numeric date value, else None."""
    v = str(value).strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?", v)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", v)
        if not m:
            return None
        mo, d, y = map(int, m.groups())
    return (y, mo, d) if 1 <= mo <= 12 and 1 <= d <= 31 else None


def _date_shown(ymd, text: str) -> bool:
    """The date in any common rendering: April 1st of 2026, Apr 1, 2026, 1 April 2026, 4/1/2026, 04/01/2026, ISO."""
    y, mo, d = ymd
    t = _norm(text)
    if any(f in t for f in (f"{y}-{mo:02}-{d:02}", f"{mo}/{d}/{y}", f"{mo:02}/{d:02}/{y}")):
        return True
    toks = [x.lstrip("0") or "0" if x.isdigit() else x for x in re.findall(r"[a-z]+|\d+", t)]
    glue = {"st", "nd", "rd", "th", "of", "the"}

    def skip(seq):  # drop ordinal suffixes and "of"/"the" between the parts
        return [x for x in seq if x not in glue]

    for i, tok in enumerate(toks):
        if tok[:3] != _MONTHS[mo - 1]:
            continue
        after, before = skip(toks[i + 1:i + 6]), skip(toks[max(0, i - 4):i])
        if after[:2] == [str(d), str(y)] or (before[-1:] == [str(d)] and after[:1] == [str(y)]):
            return True  # April 1st of 2026 / Apr 1, 2026 / 1st of April 2026
    return False


def _bare_shown(b: str, text) -> bool:
    """b (punctuation stripped) occurs within one line or table cell of text. Stripping the whole text joined digits
    from two cells (innerText separates them with a tab or newline) into a number no screen shows. Inside one cell a
    larger number still grounds: an ends_with() literal '8005550147' is shown by '1-800-555-0147'."""
    return any(b in _bare(cell) for cell in re.split(r"[\t\n]+", str(text)))


def grounded(value, *texts) -> bool:
    """True if value appears in any text (case/whitespace-insensitive; digits also with punctuation stripped; a date
    also in any common rendering, e.g. 2026-04-01 as "April 1st of 2026")."""
    v = _norm(value)
    if not v:
        return True
    b = _bare(v) if any(c.isdigit() for c in v) else ""
    if any(v in _norm(t) or (b and _bare_shown(b, t)) for t in texts):
        return True
    ymd = _date(value)
    return bool(ymd) and any(_date_shown(ymd, t) for t in texts)


def _scalars(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from _scalars(v)
    elif isinstance(x, list):
        for v in x:
            yield from _scalars(v)
    elif isinstance(x, (str, int, float)) and not isinstance(x, bool):
        yield str(x)


_LIT = re.compile(r"'((?:\\.|[^'\\])*)'")  # JMESPath raw string; \' is an escaped quote


_EQ = re.compile(r"[!=]=\s*$")


_ARG = r"(?:[^,()]|\([^()]*\))+"  # contains()'s first argument, one level of nested calls allowed


_CHAIN = re.compile(rf"contains\(\s*{_ARG},\s*'(?:\\.|[^'\\])*'\s*\)(?:\s*\)*\s*\|\|\s*\(*\s*contains\(\s*{_ARG},\s*'(?:\\.|[^'\\])*'\s*\))+")


def _query_literals(query: str) -> list[tuple[str, str]]:
    """(literal, kind) for each quoted literal in a query: "eq" when compared with == / != (it must be the whole
    field value), "keyword" when it is in an OR'd chain of contains() calls naming at least two different strings (a
    synonym rubric: any one passes, so no one string is required; the same ID searched in two fields stays
    required), else "part". Backtick JSON literals are blanked first (they may hold an apostrophe)."""
    q = re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), query)
    keyword = set()
    for c in _CHAIN.finditer(q):
        lits = [(m.start() + c.start(), m.group(1)) for m in _LIT.finditer(c.group(0))]
        if len({_norm(v) for _, v in lits}) >= 2:
            keyword |= {pos for pos, _ in lits}
    out = []
    for m in _LIT.finditer(q):
        value = m.group(1).replace("\\'", "'")
        if _EQ.search(q[:m.start()]) or re.match(r"\s*[!=]=", q[m.end():]):
            kind = "eq"
        elif m.start() in keyword:
            kind = "keyword"
        else:
            kind = "part"
        out.append((value, kind))
    return out


def _literals(task: dict) -> dict[str, bool]:
    """{literal: exact} for the values the task's jmespath evals compare: expected/contains values, quoted and
    backtick JSON literals in queries. exact = every use is an equality, so it grounds only a value that IS it.
    Dropped: keyword alternatives of an OR'd contains() rubric, and too-short strings (under 3 characters, or
    numbers under 3 digits with under 3 letters beside them), which match anything."""
    seen: dict[str, bool] = {}
    for e in task.get("evals") or []:
        if e.get("type") != "jmespath":
            continue
        q = e.get("query", "")
        vals = [(v, False) for v in (*_scalars(e.get("expected_value")), *_scalars(e.get("contains_value")))]
        vals += [(v, k == "eq") for v, k in _query_literals(q) if k != "keyword"]
        for m in re.finditer(r"`([^`]*)`", q):  # JSON literals: `"CLM-1"`, `3`
            try:
                exact = bool(_EQ.search(q[:m.start()]) or re.match(r"\s*[!=]=", q[m.end():]))
                vals += [(v, exact) for v in _scalars(json.loads(m.group(1)))]
            except ValueError:
                pass
        for v, exact in vals:
            d = sum(c.isdigit() for c in v)
            # a 1-2 digit number matches anything; a phrase that holds one ("approved for 12 visits") does not
            if len(_bare(v)) >= 3 and (d == 0 or d >= 3 or sum(c.isalpha() for c in v) >= 3):
                seen[v] = seen.get(v, True) and exact
    return seen


def compared_values(task: dict) -> list[str]:
    """Literal values the task's jmespath evals compare (see _literals)."""
    return list(_literals(task))


def _within(lit, value, exact: bool = False) -> bool:
    """True if the compared literal is the entered value, or (unless exact) part of it."""
    v, l = _norm(value), _norm(lit)
    b = _bare(l)
    digits = bool(b) and any(c.isdigit() for c in l)
    if exact:
        return l == v or (digits and b == _bare(value))
    return l in v or (digits and b in _bare(value))


# ---------------------------------------------------------------- goal vs record
_NONFACT = {"yes", "no", "true", "false", "none", "null", "n/a", "na", "unknown", "other", "-", ""}


def _walk(x, key=None):
    """(key, value, dict) for every scalar string under x, with the dict that holds it."""
    if isinstance(x, dict):
        for k, v in x.items():
            if isinstance(v, (dict, list)):
                yield from _walk(v, k)
            elif isinstance(v, str):
                yield k, v, x
    elif isinstance(x, list):
        for v in x:
            yield from _walk(v, key)


def _contrasts(state) -> dict[str, set[str]]:
    """{field: its values} for short categorical fields repeated across records (laterality, sex, status, plan type):
    2-8 distinct word values over at least 3 occurrences."""
    vals: dict[str, list[str]] = {}
    for k, v, _ in _walk(state):
        t = v.strip()
        if (k.startswith("_") or k in ("id", "name") or not re.search(r"[A-Za-z]", t) or len(t) > 24
                or len(t.split()) > 3 or t.lower() in _NONFACT or sum(c.isdigit() for c in t) > 1):
            continue
        vals.setdefault(k, []).append(t)
    return {k: set(v) for k, v in vals.items() if len(v) >= 3 and 2 <= len(set(v)) <= 8}


def _records(task: dict, state) -> list[dict]:
    """The records a task works on: dicts with an id that the task's evals or goal name, plus the records their
    fields link to by id (an authorization's patient, a claim's order)."""
    ids = {}
    for _, v, d in _walk(state):
        if d.get("id") == v and len(v) >= 2:
            ids.setdefault(v, d)

    def keyed(x):  # records stored under their id as a key: {"patients": {"pt-05": {...}}}
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, dict) and len(k) >= 2:
                    ids.setdefault(k, v)
                keyed(v)
        elif isinstance(x, list):
            for v in x:
                keyed(v)
    keyed(state)
    qs = [e.get("query", "") for e in task.get("evals") or []]
    named = {lit for q in qs for lit, _ in _query_literals(q)}
    named |= {m.group(1) for q in qs for m in re.finditer(r"`\"?([^`\"]+)\"?`", q)}
    named |= {m.group(1) for q in qs for m in re.finditer(r'"([^"]+)"', q)}  # quoted path keys: patients."pt-05"
    goal = task.get("goal", "")
    named |= {i for i in ids if re.search(rf"(?<![\w-]){re.escape(i)}(?![\w-])", goal)}
    recs = [ids[i] for i in sorted(named) if i in ids]
    task["_direct"] = len(recs)  # the first _direct records are named by the task itself, the rest are linked
    for r in list(recs):
        recs += [ids[v] for _, v, _ in _walk(r) if v in ids and ids[v] not in recs and v != r.get("id")]
    return recs


def _in_goal(word: str, goal: str) -> bool:
    flags = 0 if len(word) <= 3 else re.I  # "OD" or "OU" only as written; longer words in any case
    return bool(re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", goal, flags))


def goal_contradictions(task: dict, state) -> tuple[list[str], list[str]]:
    """(RED, WARN) for a goal that states a categorical fact (laterality, sex, status, plan) its own record holds
    differently. RED for a laterality or sex stated in words against the record's code (qualifier_contradictions);
    WARN when the goal names another value of any short categorical field the record holds (a status, a plan type):
    that broader match can also hit goals an agent can solve, so an audit decides. Values the task's evals compare
    or its golden path enters or clicks are the agent's output, not a stated fact, and are skipped; so is a field when the
    goal names the option a golden `select` step picks and another of the field's values: it lists the choice set."""
    goal = task.get("goal", "")
    recs = _records(task, state or {})
    if not goal or not recs:
        return [], []
    output = {_norm(v) for v in compared_values(task)}
    for s in task.get("golden") or []:
        output |= {_norm(s[k]) for k in ("click", "fill", "text", "select", "option") if isinstance(s.get(k), str)}
    choice = {_norm(s["option"]) for s in task.get("golden") or []
              if isinstance(s, dict) and "select" in s and isinstance(s.get("option"), str)}
    red, warn = qualifier_contradictions(task, recs)
    held_text = " ".join(_norm(v) for r in recs for _, v, _ in _walk(r))
    for field, members in _contrasts(state).items():
        held = {v for r in recs for k, v, _ in _walk(r) if k == field}
        listed = {_norm(x) for x in members if _in_goal(x, goal)}
        if not held or (len(listed) >= 2 and choice & listed):   # the goal lists this control's choice set
            continue
        for m in sorted(members - held):
            if _norm(m) in output or not _in_goal(m, goal) or _norm(m) in held_text:
                continue
            msg = (f"{task['id']}: the goal says {m!r}, a value of the seed's '{field}' field, but the task's record "
                   f"holds {'another value' if len(held) == 1 else 'only other values'} there: a careful agent stops "
                   "on the contradiction. Make the goal state the record's own value, or seed the record to match")
            warn.append(msg)
    return red, warn


# qualifiers a goal states in words while the seed stores a code (a goal that says "right eye" while the record's
# laterality field holds the code for both eyes). Each group: (the key parts naming the field, {class: (codes the whole
# value may be, phrases a goal states it in (RED), weaker phrases (WARN))}). Pronouns may mean someone else (the
# subscriber) and bare RT/OD/OS may be respiratory therapy or an overdose, so those only WARN.
_BODY = (r"(?:\s+\w+)?\s+(?:eyes?|ears?|knees?|hips?|shoulders?|arms?|legs?|feet|foot|hands?|wrists?|ankles?|elbows?|"
         r"breasts?|kidneys?|lungs?)\b(?!\s+side)")


_QUAL = {
    "laterality": (r"lat|later\w*|side|eyes?", {
        "right": ({"right", "rt", "r", "od", "right eye"}, [r"\bright" + _BODY], [r"\b(?:OD|RT)\b"]),
        "left": ({"left", "lt", "l", "os", "left eye"}, [r"\bleft" + _BODY], [r"\b(?:OS|LT)\b"]),
        "both": ({"both", "bilateral", "ou", "b/l", "both eyes", "bilat"}, [r"\bboth" + _BODY, r"\bbilateral(?:ly)?\b",
                                                                            r"\bOU\b"], []),
    }),
    "sex": (r"sex|gender", {
        "male": ({"male", "m", "man"}, [r"\b(?:male|man)\b"], [r"\b(?:he|him|his)\b"]),
        "female": ({"female", "f", "woman"}, [r"\b(?:female|woman)\b"], [r"\b(?:she|her|hers)\b"]),
    }),
}


def _qkey(key, parts: str) -> bool:
    """A field whose own key names the qualifier ("lat", "eyeLaterality", "procedure_side", "birthSex"): a name, a
    provider or a marital status holding "M" or "R" is not one."""
    words = re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", str(key or "")).lower())
    return any(re.fullmatch(parts, w) for w in words)


def _qclass(value: str, classes: dict) -> set[str]:
    """The classes a short field value names as a whole, or as each piece around a bracket ("OU", "Bilateral (OU)",
    "Right eye"); a code inside a longer value ("Jane M Doe") names nothing."""
    pieces = {x for x in re.split(r"\s*[()]\s*", value.strip().lower()) if x}
    return {c for c, (codes, _, _) in classes.items() for x in pieces if x in codes}


def qualifier_contradictions(task: dict, recs: list[dict]) -> tuple[list[str], list[str]]:
    """(RED, WARN) for a laterality or sex the goal states in words that the task's records hold, as one code, in
    another class (the goal's "right eye" against a laterality field holding the code for both). A pronoun or a bare
    abbreviation only WARNs."""
    goal, red, warn = task.get("goal", ""), [], []
    groups = [[r] for r in recs[:task.get("_direct", len(recs))]] + [recs]
    for group, (parts, classes) in _QUAL.items():
        for field, recs in ((f, g) for g in groups for f in sorted({k for r in g for k, _, _ in _walk(r)})):
            if not _qkey(field, parts):
                continue
            held = [_qclass(v, classes) for r in recs for k, v, _ in _walk(r) if k == field and len(v) <= 40]
            cls = set().union(*held) if held else set()
            if not held or len(cls) != 1 or not all(held):
                continue  # the field is not this qualifier, or the records hold several classes of it
            def says(i):
                return {c for c, pats in classes.items()
                        if any(re.search(pt, goal, 0 if re.search(r"[A-Z]{2}", pt) else re.I) for pt in pats[i])}
            strong, weak = says(1), says(2)
            said, out = (strong, red) if strong else (weak, warn)
            if said and not (said & cls) and not any(f"states {group} " in m for m in red + warn):  # one line each
                out.append(f"{task['id']}: the goal states {group} '{sorted(said)[0]}', but the task's record holds "
                           f"'{field}' as {next(iter(cls))}: a careful agent stops on the contradiction. Make the goal "
                           "state the record's own value, or seed the record to match")
    return red, warn


_NEG = re.compile(r"\b(?:do not|don't|never|not)\s+([a-z]+)", re.I)


def goal_style(task: dict) -> list[str]:
    """WARN for a goal forbidding the verb of a control its golden path presses (one goal said "do not send" with only a
    Send button: the agent refused to press it)."""
    goal, out = task.get("goal", ""), []
    clicks = [s["click"] for s in task.get("golden") or [] if isinstance(s.get("click"), str)]
    for m in _NEG.finditer(goal):
        verb = m.group(1).lower()
        hit = next((c for c in clicks if _norm(c).split()[:1] == [verb] or _norm(c).startswith(verb)), None)
        if hit and len(verb) >= 3:
            out.append(f"{task['id']}: the goal says {m.group(0)!r} but its golden path clicks {hit!r}: name the outcome "
                       "the control produces (queue it on hold) instead of forbidding the control's verb")
    return out


# leaving with nothing named: a bare Cancel / go back at a clause's end, or closing a dialog. "Cancel it", "cancel the
# duplicate order" and "go back to the worklist and mark it complete" are work, not detours.
_END = r"(?=\s*(?:[.,;:!]|$|\b(?:and|then)\b))"


_DETOUR = re.compile(r"\b(?:then|and then|and|,)\s+(?:click\s+|press\s+|select\s+)?(cancel" + _END + r"|(?:go|navigate) back"
                     + _END + r"|back out" + _END + r"|close (?:the |this |that )?(?:dialog|window|pop-?up|panel|modal)s?\b)",
                     re.I)


# a verb that changes state, at the start of a clause ("open the record" is a noun; "Record the reason" a verb)
_STATE_VERB = re.compile(r"(?:^|[,;.:]\s*|\b(?:and|then)\s+)(?:save|submit|approve|deny|send|record|void|upload|sign|"
                         r"file|assign|add|create|enter|update|complete|mark|attach|fax|queue|schedule|request|post|"
                         r"apply|change|set|edit|write|document|reject|accept)\w*\b", re.I)


def goal_detours(task: dict) -> tuple[list[str], list[str]]:
    """(RED, WARN) for a goal that scripts leaving a screen ("go to <screen>, then Cancel"): with nothing done before it,
    the screen looks as if it never happened, so an agent can repeat the open-then-Cancel up to its step limit: RED.
    After work the goal names ("approve the order, then close the dialog") the close follows a visible change: WARN
    only (as RED, such goals blocked the finish)."""
    goal = task.get("goal", "")
    m = _DETOUR.search(goal)
    if not m:
        return [], []
    line = (f"{task['id']}: the goal scripts {m.group(0).strip(' ,')!r}: leaving a screen with nothing saved leaves no "
            "trace an agent can see, so it repeats it. Name the outcome and the facts; drop the navigation the "
            "recording happened to make")
    return ([], [line]) if _STATE_VERB.search(goal[:m.start()]) else ([line], [])


_ACT_KEYS = ("click", "fill", "select", "drag")   # a hover pads (actions() skips it), so it is not a target here


def _stem(w: str) -> str:
    """"saved", "saving", "saves" -> "sav"; "settings" -> "sett"; "statuses" -> "statu": endings stripped until none
    is left with 3+ letters before it, then a final e and a doubled final consonant ("submitted" == "submit")."""
    changed = True
    while changed:
        changed = False
        for suf in ("ing", "ed", "es", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                w, changed = w[: -len(suf)], True
                break
    if w.endswith("e") and len(w) > 3:
        w = w[:-1]
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "aeiou":
        w = w[:-1]
    return w


def _words(s) -> list[str]:
    """Lowercase word tokens, each stemmed (_stem)."""
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", str(s).lower())]


def _names(line: list[str], lw: list[str]) -> bool:
    """Does a step line (tokens) name a label (tokens)? One word: that word. Several: the run of words in order
    ("Item 1" never matches "Item 10"), or every word anywhere, or two thirds of three or more."""
    if not lw:
        return False
    n = len(lw)
    if any(line[i:i + n] == lw for i in range(len(line) - n + 1)):
        return True
    if n == 1:
        return False
    got, need = sum(w in line for w in set(lw)), len(set(lw))
    return got == need or (need >= 3 and got * 3 >= need * 2)   # a two-word label sharing one common word is no match


# ---------------------------------------------------------------- evals stricter than the goal
_GENERIC = {"enter", "select", "choose", "field", "value", "type", "the", "and", "for", "with", "from", "your", "new",
            "add", "required", "optional", "pick", "name",
            # the body of the note, message or comment the goal asks for: the natural place for its words
            "content", "body", "text", "note", "notes", "message", "comment", "comments", "description", "details"}


def unasked_fields(task: dict, texts: list[str] | None = None) -> list[str]:
    """RED for a golden fill or select whose value an eval compares, in a field the goal never asks for (no word of
    its label in the goal), unless the goal or expected_answer states that value and (a fill) no other golden step
    types it too (one place to put it; a select's list shows where). texts (the screens before each golden step): a
    value a screen showed before its step is a lookup the form on screen asks for (a member id read off the chart). Example: an eval requires a subject phrase in a field the goal never names."""
    goal, ans = str(task.get("goal", "")), str(task.get("expected_answer") or "")
    gw, lits = set(re.findall(r"[a-z]{3,}", _norm(goal))), _literals(task)
    entered = [(k, s, s["text"] if "fill" in s else s["option"]) for k, s in enumerate(task.get("golden") or [], 1)
               if ("fill" in s and "text" in s) or ("select" in s and "option" in s)]
    out = []
    for k, s, v in entered:
        hits = [x for x, ex in lits.items() if _within(x, v, ex)]
        label = str(s.get("fill", s.get("select", "")))
        lw = set(re.findall(r"[a-z]{3,}", _norm(label))) - _GENERIC
        if not hits or not lw or lw & gw:
            continue
        stated = any(grounded(x, goal) or (ans and grounded(x, ans)) for x in hits)
        shared = "fill" in s and any(j != k and any(_within(x, w, False) for x in hits) for j, _, w in entered)
        if (stated and not shared) or (not stated and texts and any(grounded(x, *texts[:k]) for x in hits)):
            continue
        out.append(f"{task['id']}: an eval compares the value step {k} enters in {label!r}, a field the goal never asks "
                   "for" + (" (the goal's value fits another field the golden path also fills)" if stated else "")
                   + ": name the field in the goal (a typed field no eval reads is RED too)")
    return out


# ---------------------------------------------------------------- answers cite their frame
def hidden_choices(task: dict, native: set | None = None) -> list[str]:
    """A golden `select` step whose option the goal does not name. A native <select>'s option list is drawn outside the
    page, so a screenshot never shows it: an agent can only type a label it already knows.
    native: the 1-based golden steps the walk found on a native <select> (an in-page list shows its options, so a
    decision left to the agent there is fair); None (no walk) treats every select step as native."""
    goal, out = _norm(task.get("goal", "")), []
    for i, s in enumerate(task.get("golden") or [], 1):
        if native is not None and i not in native:
            continue
        if "select" in s and _norm(str(s.get("option", ""))) not in goal:
            out.append(f"{task['id']}: its golden path picks an option from the native <select> {s['select']!r} that "
                       "the goal does not name; its option list never appears in a screenshot, so an agent cannot "
                       "see the choices. Show the list as the recording does (its options drawn on the page once "
                       "opened) and walk it with click steps; never list the options in the goal, and never name the "
                       "one the golden picks (that makes the choice for the agent)")
    return out


DICTATED_CHARS, DICTATED_WORDS = 20, 8   # an expected string this long is free text, not a value the goal may give
# (8 words: a dictated note body; a 4-7 word subject line an eval reads stays a value the goal may give)


def dictated_text(task: dict) -> list[str]:
    """A jmespath eval whose expected string (expected/contains value or a quoted query literal; DICTATED_CHARS+
    characters, DICTATED_WORDS+ words) the goal holds word for word, case-folded and whitespace-normalised: copying the
    goal passes it. An option of a golden select step, or the name of a golden click target, is a listed choice, not
    dictated text. The message names the eval, never the value."""
    goal = _norm(task.get("goal", ""))
    choices = {_norm(s.get("option" if "select" in s else "click", "")) for s in task.get("golden") or []
               if isinstance(s, dict) and ("select" in s or "click" in s)}
    out = []
    for k, e in enumerate(task.get("evals") or []):
        if not isinstance(e, dict) or e.get("type") != "jmespath":
            continue
        q = e.get("query") if isinstance(e.get("query"), str) else ""
        vals = [*_scalars(e.get("expected_value")), *_scalars(e.get("contains_value")),
                *(v for v, kind in _query_literals(q) if kind != "keyword")]
        if any(len(n) >= DICTATED_CHARS and len(n.split()) >= DICTATED_WORDS and n in goal and n not in choices
               for n in map(_norm, vals)):
            out.append(f"{task.get('id', '?')}: eval {k} expects free text the goal gives word for word, so copying the goal "
                       "passes it. Take the wording out of the goal: say what the text must establish (the decision and "
                       "why), never the facts it carries, and grade it by one contains check per required fact (a short key term "
                       "or value, case-folded) plus an llm_judge rubric for the reasoning, never an exact match of "
                       "the whole text")
    return out


_FILLER = {"the", "and", "for", "with", "from", "your", "new", "add", "enter", "type", "field", "value", "required",
           "optional"}


def _query_fields(query: str) -> set[str]:
    """The stemmed words of the field names a jmespath query reads (quoted and backtick literals left out; snake,
    kebab and camel case split): "cases[?id=='A'].triageNote" -> {"cas", "id", "triag", "not"}."""
    q = re.sub(r"`[^`]*`|'(?:\\.|[^'\\])*'", " ", query)
    q = re.sub(r"([a-z])([A-Z])", r"\1 \2", q)
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", q.lower()) if len(w) >= 3}


def hidden_text(task: dict, state, texts: list[str] | None = None) -> list[str]:
    """A golden fill whose text holds a string (DICTATED_CHARS+ characters and DICTATED_WORDS+ words, a note body,
    not a key term) that an eval compares on that same field (its query names a word of the fill's label), and that
    neither the goal, the reset state, a golden choice nor (texts: the screens before each golden step) a screen before
    its step holds: no agent can know the exact wording, so every run that writes its own text fails. Free text is
    graded by short per-fact contains checks plus a rubric (dictated_text is the opposite defect). state None (no reset
    state, no seed): not checked. The caller reports it RED only with screens (texts); without them an app-built
    string a screen shows cannot be grounded, so it is WARN."""
    if state is None:
        return []
    goal, ans = str(task.get("goal", "")), str(task.get("expected_answer") or "")
    shown = "\n".join(_scalars(state))
    choices = {_norm(s.get("option" if "select" in s else "click", "")) for s in task.get("golden") or []
               if isinstance(s, dict) and ("select" in s or "click" in s)}
    lits = []   # (literal, exact, the stemmed field words its eval's query reads, whole: any length)
    for e in task.get("evals") or []:
        if isinstance(e, dict) and e.get("type") == "jmespath":
            q = _query_fields(e.get("query") if isinstance(e.get("query"), str) else "")
            for x, ex in _literals({"evals": [e]}).items():
                if _norm(x) in choices:
                    continue
                if len(_norm(x)) >= DICTATED_CHARS and len(_norm(x).split()) >= DICTATED_WORDS:
                    lits.append((x, ex, q, False))
                elif any(c.isalpha() for c in x):   # shorter text: only an eval that matches the WHOLE typed text
                    lits.append((x, ex, q, True))
    out = []
    for k, s in enumerate(task.get("golden") or [], 1):
        if not (isinstance(s, dict) and "fill" in s and isinstance(s.get("text"), str)):
            continue
        label = {_stem(w) for w in re.findall(r"[a-z0-9]{3,}", str(s["fill"]).lower()) if w not in _FILLER}
        seen = [goal, ans, shown, *(texts or [])[:k]]
        if any(label & q and (_norm(x) == _norm(s["text"]) if whole else _within(x, s["text"], ex))
               and not grounded(x, *seen) for x, ex, q, whole in lits):
            out.append(f"{task.get('id', '?')}: an eval compares the text step {k} types into {str(s['fill'])!r} "
                       "(free text, of any length), and neither the goal, the reset state nor a screen before the "
                       "step holds it, so a run that writes its own words fails. Check one short key term or value per "
                       "fact the text must carry (contains, case-folded) and the reasoning with an llm_judge rubric")
    return out


# ---------------------------------------------------------------- evals stricter than the goal


def frame_texts(root: Path) -> dict[str, str]:
    """{frame id: OCR text} from clone/frames/*/ocr.json ({} without recordings)."""
    out: dict[str, str] = {}
    for f in sorted((root / "clone" / "frames").glob("*/ocr.json")):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        out.update({str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {})
    return out


_MDY = re.compile(r"([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})")


def recorded_forms(root: Path):
    """value -> the forms the recording may show it in. The seed holds surrogates and shifted dates (scrub.py,
    surrogates.py), the frames the recorded originals: each surrogate the build's maps (clone/private/surrogates-*.json)
    know is put back to its recorded value, and a date is shifted back by the project's offset (date_shift.json) or a
    record's own (the map's date pairs). Read here only, never printed, never written: the answer keeps the clone's value, so
    privacy_gate and this check agree (otherwise every stated identifier or date reads RED, and the recorded value a
    fix line asks for trips the privacy gate). A record's own shift comes from the map's (record, field, recorded,
    shifted) date pairs, not by trying every record's offset (a seed can hold many)."""
    import datetime as dt

    def ymd(x: str):
        x = _norm(x).strip(" .,;:")
        d = _date(x)
        if d is None and (m := _MDY.fullmatch(x)) and m.group(1) in _MONTHS:
            d = (int(m.group(3)), _MONTHS.index(m.group(1)) + 1, int(m.group(2)))
        try:
            return dt.date(*d) if d else None
        except ValueError:
            return None
    back, offs, pairs = {}, set(), {}
    priv = root / "clone" / "private"
    for f in sorted(priv.glob("surrogates-*.json")):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for m in (d.get("maps") or {}).values():
            if isinstance(m, dict):
                back.update({str(v).casefold(): str(k) for k, v in m.items() if len(str(v)) >= 3 and str(k) != str(v)})
        for row in d.get("dates") or []:
            if isinstance(row, list) and len(row) >= 4 and (a := ymd(str(row[2]))) and (b := ymd(str(row[3]))):
                pairs.setdefault(b, set()).add(a)
    try:
        days = json.loads((priv / "date_shift.json").read_text()).get("days")
        offs |= {days} if isinstance(days, int) and not isinstance(days, bool) else set()
    except (OSError, ValueError, AttributeError):
        pass
    offs.discard(0)
    # a surrogate inside a file name joins its neighbours with "_" (Rx_<surname>_...pdf): "_" is a boundary here
    rx = re.compile(r"(?<![A-Za-z0-9-])(?:" + "|".join(map(re.escape, sorted(back, key=len, reverse=True)))
                    + r")(?![A-Za-z0-9-])", re.I) if back else None

    def backs(day) -> list:
        return sorted({a for a in pairs.get(day, ())} | {day - dt.timedelta(days=o) for o in offs})

    def forms(value: str) -> list[str]:
        v = str(value)
        out = [v]
        if rx is not None:
            w = rx.sub(lambda m: back.get(m.group().casefold(), m.group()), v)
            out += [w] if w != v else []
        for x in list(out):
            day = ymd(x)
            if day:
                out += sorted({a.isoformat() for a in backs(day)})
                continue
            # a shifted date inside a longer value (a document's file name ..._2026-09-12.pdf): an answer key
            # holds the clone's shifted date, which no frame shows
            for m in _EMBEDDED_ISO.finditer(x):
                if (day := ymd(m.group())):
                    out += [x[:m.start()] + a.isoformat() + x[m.end():] for a in backs(day)]
        return out
    return forms


_EMBEDDED_ISO = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")


def data_text(root: Path) -> str:
    """The clone's seed data (data/ and app/data/, text files): where a stated value that no frame shows may come
    from."""
    out = []
    for base in (root / "data", root / "app" / "data"):
        for f in sorted(base.rglob("*")) if base.is_dir() else []:
            if f.is_file() and f.suffix in (".json", ".csv", ".txt", ".md", ".js") and f.stat().st_size < 20_000_000:
                try:
                    out.append(f.read_text(errors="ignore"))
                except OSError:
                    continue
    return "\n".join(out)


def data_records(root: Path) -> list[tuple[str, set[str]]]:
    """The seed's records as (their JSON text, their identifying values): each item of a data/ file's top-level list,
    or of each list or object under its top-level object. Identifying: a value with 3+ digits that is not a date, or a
    two-word capitalised name, found in this record only (a shared payer phone identifies nothing)."""
    recs = []
    for base in (root / "data", root / "app" / "data"):
        for f in sorted(base.rglob("*.json")) if base.is_dir() else []:
            try:
                d = json.loads(f.read_text(errors="ignore"))
            except (OSError, ValueError):
                continue
            items = d if isinstance(d, list) else [x for v in d.values() for x in (v if isinstance(v, list) else [v])] \
                if isinstance(d, dict) else []
            recs += [x for x in items if isinstance(x, dict)]
    ident = re.compile(r"[A-Z][a-z]+(?: [A-Z][a-z'-]+)+")
    vals = [{v.strip() for v in _scalars(r) if (sum(c.isdigit() for c in v) >= 3 and _date(v.strip()) is None
                                                 and len(v) < 40) or ident.fullmatch(v.strip())} for r in recs]
    seen: dict[str, int] = {}
    for vs in vals:
        for v in vs:
            seen[v] = seen.get(v, 0) + 1
    return [(json.dumps(r), {v for v in vs if seen[v] == 1}) for r, vs in zip(recs, vals)]


def own_records(task: dict, records) -> list[int]:
    """The records the task is about: an identifying value of theirs is in its goal, start route or golden path."""
    text = " ".join([str(task.get("goal", "")), str(task.get("start", "")), json.dumps(task.get("golden") or [])])
    return [i for i, (_, ids) in enumerate(records) if any(grounded(v, text) for v in ids)]


def _cited_values(text: str) -> list[str]:
    """The values a rubric or answer states: quoted strings, and tokens holding 3+ digits (an amount, a code, a date)."""
    q = [a or b for a, b in re.findall(r"'([^']{3,})'|\"([^\"]{3,})\"", text)]
    return q + [t.strip(".,;:") for t in re.findall(r"[^\s'\"()]*\d[^\s'\"()]*", text)
                if sum(c.isdigit() for c in t) >= 3]


def frame_citations(task: dict, frames: dict[str, str], forms=None, data: str = "",
                    records=None) -> tuple[list[str], list[str]]:
    """(RED, WARN): expected_answer cites "answer_frame", each llm_judge rubric its "frame" (a clone/frames id); the
    cited frame's OCR must hold the answer (or, for a sentence, each value it states) and each value the rubric states
    (case, spacing, punctuation in numbers and date formats folded), in its clone form or its recorded one (forms:
    recorded_forms, surrogates and shifted dates put back). A value no frame shows in either form but the clone's data
    holds (data: data_text) is a WARN, never a RED, unless the task's own records are known (records:
    data_records, own_records) and the value is only in other records: RED, wrong record (a WARN there would hide most
    answer keys drawn from the wrong record). A frame with no OCR text: WARN. No recordings: no check."""
    if not frames:
        return [], []
    red, warn, tid = [], [], task["id"]
    items = []
    if task.get("expected_answer") not in (None, ""):
        a = str(task["expected_answer"])
        # a short answer is one value, unless it holds a long identifier with words around it ("<file>.pdf was
        # downloaded"): then that identifier, not its words. A date written out
        # ("March 9, 2026") stays whole: its year alone would ground anywhere
        long_ = [x for x in _cited_values(a) if len(x) >= 8 and len(x.split()) == 1]
        items.append(("expected_answer", task.get("answer_frame"), _cited_values(a) if len(a.split()) > 6 else
                      long_ if long_ and len(a.split()) > 1 else [a]))
    for n, e in enumerate(task.get("evals") or [], 1):
        if e.get("type") == "llm_judge":
            items.append((f"rubric {n}", e.get("frame"), _cited_values(str(e.get("rubric", "")))))
    # a rubric value the goal hands the agent (a phrase it quotes, a
    # reference number of 3+ digits it names as a whole token) comes from the task, not from a recording frame.
    # Only the goal counts (step_by_step is written from the same belief as the key) and an expected_answer is
    # always checked (a short answer sits inside many goals: "4" in a claim id, "approved" in "approved or denied")
    goal = str(task.get("goal") or "")
    quoted = {_norm(q) for q in re.findall(r"(?<!\w)[\"\u201c']([^\"\u201d']{2,})[\"\u201d'](?!\w)", goal)}

    def given(v: str) -> bool:
        v = str(v).strip()
        return bool(v) and (_norm(v) in quoted or (len(re.findall(r"\d", v)) >= 3 and re.search(
            r"(?<![\w-])" + re.escape(v) + r"(?![\w-])", goal, re.I) is not None))
    for what, fid, vals in items:
        if what != "expected_answer":
            kept = [v for v in vals if not given(v)]
            if vals and not kept:
                continue  # every value it states is the goal's own: nothing for a frame to show
            vals = kept
        fid = str(fid or "").removeprefix("frame ").removesuffix(".jpg").strip()
        cited = None  # a missing or unknown citation still has its values checked against every frame
        if not fid:
            warn.append(f"{tid}: {what} cites no recording frame: add the id of the frame that shows it "
                       "(\"answer_frame\" on the task, \"frame\" on a rubric; ids as in clone/frames/*/ocr.json)")
        elif fid not in frames:
            warn.append(f"{tid}: {what} cites frame {fid!r}, which clone/frames does not hold")
        elif len(_norm(frames[fid])) < 3:
            warn.append(f"{tid}: {what} cites frame {fid!r}, whose OCR holds no text: check it by eye")
            continue
        else:
            cited = frames[fid]
        alts = {v: (forms(v) if forms else [v]) for v in vals}
        bad = [v for v in vals if cited is None or not any(grounded(x, cited) for x in alts[v])]
        seeded = [v for v in bad if data and grounded(v, data) and
                  not any(grounded(x, t) for x in alts[v] for t in frames.values())]
        own = own_records(task, records) if records and seeded else []
        wrong = [v for v in seeded if own and not any(grounded(v, records[i][0]) for i in own)
                 and any(grounded(v, r) for j, (r, _) in enumerate(records) if j not in own)]
        if wrong:
            red.append(f"{tid}: {what} states {len(wrong)} value(s) that no recording frame shows and that the clone's "
                       "data holds only in other records than the task's own (the one its goal, start or golden "
                       "path names): wrong record; state the value from the task's own record")
        if len(wrong) < len(seeded):
            warn.append(f"{tid}: {what} states {len(seeded) - len(wrong)} value(s) the clone's data holds but no "
                        "recording frame shows (surrogates and shifted dates mapped back): check them by eye; keep "
                        "the clone's value, never the recorded one")
        bad = [v for v in bad if v not in seeded]
        if bad:
            # frames hold the recorded value and the build knows only its surrogate, so it cannot search
            # the OCR for the frame that shows it: name the frames that do
            shows = sorted({f for v in bad for f, t in frames.items() if any(grounded(x, t) for x in alts[v])})
            nowhere = [v for v in bad if not any(grounded(x, t) for x in alts[v] for t in frames.values())]
            if nowhere:
                red.append(f"{tid}: {what} states {len(nowhere)} value(s) no recording frame shows in either form "
                           f"(its cited frame is {fid!r}): the answer key must match the recording (state the "
                           "clone's value: the check maps surrogates and shifted dates back): fix the value")
            if cited is not None and len(nowhere) < len(bad):  # a right value on the wrong frame is a citation slip, not a wrong value
                warn.append(f"{tid}: {what} states {len(bad) - len(nowhere)} value(s) its cited frame {fid!r} does "
                            f"not show; frame(s) {', '.join(shows[:3])} show it: cite one of them")
    return red, warn


def repeat_note(root: Path, red: list[str]) -> str:
    """A next: line when this run's REDs equal the last run's (a build can re-run the same failing check many times). Information
    only: the run's result and exit code are unchanged."""
    f = root / "clone" / "evidence" / ".check_tasks_last_red"
    key = "\n".join(sorted(red))
    try:
        prev = f.read_text()
    except OSError:
        prev = None
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(key)
    except OSError:
        pass
    if red and prev == key:
        return (f"next: the same {len(red)} RED(s) as the last check_tasks run; re-running will not change them. Fix the "
                "task files or app code they name, or list them under UNVERIFIED in STATUS.md and move on.")
    return ""


_STEP = re.compile(r"^(\d+)\. t=\S+ · (.*?) · (.*?) · (.*?)(?: · steps_\S+ #\d+)?$")   # brief.step_line




def workflow_coverage(root: Path, tasks: list[dict], ported: set[str]) -> list[tuple[str, str]]:
    """V15, WARN, as (task id, message): does each created task of a workflow recording run it to its end? A task
    that stops partway through the recorded steps leaves the rest of the workflow untested. A task belongs to workflow
    recording v when its id starts with the stub id wf-<slug(v)> (brief.goal_stubs); its golden labels (targets, typed
    text, options) are matched against the controls the recording's steps name (clone/private/steps/<v>.md, OCR,
    masked). WARN when the last step it names is before the last step that names a control. A WARN, never RED: an OCR
    control may be no clickable label."""
    out, d = [], root / "clone" / "private" / "steps"
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        try:
            lines = f.read_text().splitlines()
        except OSError:
            continue
        if not lines or "(workflow recording)" not in lines[0]:
            continue
        stub = "wf-" + re.sub(r"[^a-z0-9]+", "-", f.stem.lower()).strip("-")
        mine = [t for t in tasks if str(t.get("id", "")).startswith(stub) and t.get("id") not in ported]
        ctl = [(int(m.group(1)), _words(m.group(3))) for ln in lines[1:]
               if (m := _STEP.match(ln)) and m.group(3).strip() not in ("", "-")]
        ctl = [(n, w) for n, w in ctl if w]
        if not ctl:
            continue
        end = ctl[-1][0]
        for t in mine:
            labs = [w for s in t.get("golden") or [] if isinstance(s, dict)
                    for k in _ACT_KEYS + ("text", "option") if isinstance(s.get(k), str) and (w := _words(s[k]))]
            hit = sorted({n for n, w in ctl if any(_names(lab, w) or _names(w, lab) for lab in labs)})
            last = hit[-1] if hit else 0
            if last < end:
                after = [n for n, _ in ctl if n > last]
                out.append((str(t["id"]), f"stops at recorded step {last} of {end}: no golden step names the control of "
                            f"recorded step(s) {', '.join(map(str, after[:12]))}{' ...' if len(after) > 12 else ''} "
                            f"(clone/private/steps/{f.name}). A task runs its workflow to its end, every recorded field, "
                            f"decision and save; a step past the golden's end is work no task asks an agent to do"))
    return out


# a dialog the recording opens to attach a document (draft_tasks.ATTACH: the UI's own attach words in its title)
_ATTACH = re.compile(r"\b(?:attach(?:es|ed|ing|ments?)?|upload(?:s|ed|ing)?)\b", re.I)
_SELECTOR_ONLY = re.compile(r"^[#.\[][^\s'\"]*$")   # a bare id/class/attribute selector names no attach, whatever its words
_QUERY = re.compile(r"^(search|find|filter)\b", re.I)   # a query box narrows a list; nothing saves its text
NOT_IN_TASK = Path("clone/private/not_in_task.txt")      # "<task id>: attach: <the missing control or why>", never shipped


def _waived(root: Path, tid: str, what: str) -> bool:
    try:
        lines = (root / NOT_IN_TASK).read_text(errors="replace").splitlines()
    except OSError:
        return False
    pre = f"{tid}: {what}:".lower()
    return any(ln.strip().lower().startswith(pre) and len(ln.strip()[len(pre):].split()) >= 3 for ln in lines)


def _stub_of(tid: str, stubs: list[str]) -> str:
    """The workflow stub a task id belongs to: the longest stub equal to the id or followed by '-' in it."""
    own = [s for s in stubs if tid == s or tid.startswith(s + "-")]
    return max(own, key=len) if own else ""


def recorded_work(root: Path, tasks: list[dict], ported: set[str]) -> list[tuple[str, str, str]]:
    """V15b as (task id, verdict, message): does each created task of a workflow recording do the recorded work, not
    only reach its end (V15)? RED when the recording attaches a document and no golden step or step_by_step line of
    the task attaches one: attaching is a state change the save depends on, and a draft's generic "open the dialog"
    step let a task drop it. A clone that has no attach control says so in clone/private/not_in_task.txt (a reason of
    3+ words), which clears it. WARN when the task fills or picks fewer fields than the recording does (each labelled
    field once, query boxes aside): OCR labels can be noise, so a count, never RED."""
    out, d = [], root / "clone" / "private" / "steps"
    files = sorted(d.glob("*.md")) if d.is_dir() else []
    stubs = ["wf-" + re.sub(r"[^a-z0-9]+", "-", f.stem.lower()).strip("-") for f in files]
    for f in files:
        try:
            lines = f.read_text().splitlines()
        except OSError:
            continue
        if not lines or "(workflow recording)" not in lines[0]:
            continue
        stub = "wf-" + re.sub(r"[^a-z0-9]+", "-", f.stem.lower()).strip("-")
        # the task's own workflow only: wf-x must not check the tasks of wf-x-2 (the longest stub owns a task)
        mine = [t for t in tasks if t.get("id") not in ported and _stub_of(str(t.get("id", "")), stubs) == stub]
        steps = [m for ln in lines[1:] if (m := _STEP.match(ln))]
        attach = [int(m.group(1)) for m in steps if m.group(4).startswith("a dialog or panel appeared")
                  and _ATTACH.search(m.group(4))]
        fields = {(m.group(2), m.group(3).strip()) for m in steps if " got " in m.group(4)
                  and m.group(3).strip() not in ("", "-") and not _QUERY.match(m.group(3).strip())}
        for t in mine:
            tid, golden = str(t["id"]), [s for s in t.get("golden") or [] if isinstance(s, dict)]
            if attach and not _waived(root, tid, "attach"):
                # what the step does (its click target, its typed text) and the line an agent reads, not any key: a
                # selector such as an attachments tab id is no attach
                said = [str(s[k]) for s in golden for k in ("click", "text") if isinstance(s.get(k), str)
                        and not (k == "click" and _SELECTOR_ONLY.match(s[k]))]
                said += [str(x) for x in t.get("step_by_step") or []]
                if not any(_ATTACH.search(x) for x in said):
                    out.append((tid, "RED", f"the recording attaches a document (recorded step {attach[0]}, "
                                f"clone/private/steps/{f.name}) and no golden step or step_by_step line attaches one: "
                                "add the attach step (the control, the document, an eval that reads it), or, if the "
                                f"clone has no attach control, write '{tid}: attach: <why, 3 or more words>' in {NOT_IN_TASK}. The lead "
                                "fixes this one; a --repair unit does not cover it"))
            entered = sum(1 for s in golden if any(k in s for k in ("fill", "select")))
            if fields and entered < len(fields):
                out.append((tid, "WARN", f"fills or picks {entered} field(s); its recording fills {len(fields)} "
                            f"labelled field(s) (clone/private/steps/{f.name}). A task does every field the recording "
                            "fills, its decision and its save"))
    return out
