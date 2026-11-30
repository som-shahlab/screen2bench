#!/usr/bin/env python3
"""task_lint: static lint of clone/tasks/*.json against the write-tasks standard for a task.

A HARD task is a short request naming the record and the job; the goal never gives the outcome, never lists the
options and never walks the agent through screens or buttons; its golden path proves it possible; the answer follows
from facts on the screens. The hidden task["metadata"] (never shown to the agent) records the expected outcome, why,
what makes it hard and the deciding facts.

Rules (RED holds, WARN is advice):
  TL1 length (WARN only): under 15 counted golden actions (scroll, hover, wait not counted, as check_tasks V19; nor
      Tab / Shift+Tab key presses, which move focus and do no work). A task is as long as its work; never padded
  TL2 no walkthrough: UI-walk terms in the goal (3+ RED, 1-2 WARN; "open the", "go to", "set X to", tab, section,
      field, button ...); goal words (>110 RED, >80 WARN); sentences (>8 RED, 8 WARN); a quoted run of 6+ words RED
      (text to copy), of 3-5 words WARN
  TL3 answer not given: exactly one points-3 (decision) jmespath eval, of one of two shapes: the decision field
      compared to a STRING (expected_value one of metadata.options), or a true/false flag (the usual way a
      decision check is written): `field == 'Option'` with true/false, or a flag on a named field. The answer (the string, the
      compared literal, or for a bare flag the option metadata.settled_outcome names) never appears in the goal;
      metadata.options lists the alternatives (TL5)
  TL4 options not listed: 2+ of metadata.options in the goal RED; a goal that announces a list of choices ("the
      choices are", "one of the following", 4+ items separated by semicolons) RED with or without metadata; an
      "X, Y or Z" / "either ... or" / "one of" goal WARN. A native select's list never appears in a screenshot, so
      its control is built as the recording shows it once opened (options drawn on the page), never listed in the goal
  TL5 hidden metadata: settled_outcome, outcome_basis, what_makes_it_hard (8+ characters, no placeholder),
      deciding_facts (2+, 8+ characters each), options (2+ distinct)
  TL6 collateral checks: when the goal removes or dispatches something, or the golden path clicks a removal or send
      control, a jmespath eval checks the OTHER records: a filter that excludes the task's record ([?id!='R-1'])
      or a count over the collection that does not name it. A check on the task's own record (the trap check)
      does not count
  TL7 view padding: viewing evals hold at most 30% of jmespath points
  TL8 copies: same record (the id the decision eval filters on, never a status or type literal), or same work and
      same answer (the decision string), as an earlier task
  TL9 walkthrough leak: the goal shares a 6-word run with a step_by_step line (WARN)
  TL10 free-text rubrics: a task whose golden path types free text (a fill of 6+ words: a note, reason or message)
      has one llm_judge rubric per element the text must contain (each deciding fact it names, the reasoning); fewer
      than 2 rubrics RED (a single catch-all rubric grades nothing in particular)
  TL11 duplicate eval: two jmespath evals with the same query (whitespace outside literals ignored) and the same
      expected_value / contains_value RED
  TL12 empty expectation: a jmespath expected_value of null, "", [] or {} RED (it holds when the field is never
      written)
  TL13 order in the goal: "in the order", "in this/that order", "one by one in" (WARN: a route, unless the app
      enforces the order)
  TL14 composed words: in a task with an llm_judge rubric, a string contains_value found in a golden free-text fill
      (6+ words) but not in the goal, a value with a digit (a copied code, date or id) aside (WARN: task_lint cannot
      see the screens)
  TL15 many evals: more than 15 jmespath evals (WARN)
  TL16 text not dictated: the goal shares a 6-word run with a golden free-text fill (6+ words), or states 2+ of the
      fill's values (tokens with a digit: codes, dates, amounts; ids the evals filter on aside) RED, 1 WARN. The goal says
      what the note must establish; the agent finds the facts and writes it
  TL18 no rule in the goal: "only if", "otherwise <verb>", "older/more than N days", "must be one/on/in", "under
      the X rules" RED (the rule sits on a screen or the agent knows it)
  TL19 no checklist: one review clause listing 5+ things to read RED, 3-4 WARN (finding where the facts are is work)
  TL20 note facts not dictated: a sentence about the note that names 2+ kinds of fact it must carry (codes, dates,
      documents ...) RED; ask for what the note must establish
  TL21 record by position: a value eval whose query picks a list item by position ([0], [-1], [n]) with no
      [?key=='...'] filter on a record RED, unless a length(...) eval counts that whole collection (the same work on
      another record passes)
  TL22 typed values checked: a golden fill of 1-5 words (a code, number, id, label) into a field the task changes
      (not a search or sign-in box) that no jmespath eval expects, compares or contains RED; a fill of 6+ words with no
      contains check on a part of it RED (rubrics grade the wording; one copied fact proves it was saved)
  TL23 positional duplicates: evals whose queries differ only in list positions (WARN: one eval per fact)
  TL17 facts not handed over: the goal shares a 6-word run with a metadata.deciding_facts entry, or states 2+ of their
      values (ids the evals filter on aside) RED, 1 WARN. The deciding facts are what the agent looks up on the screens

Static, no server. Prints one line per task, writes clone/evidence/task_lint/task_lint.txt ending in a RESULT line
(a full-set run only: a --task or --tasks-dir run never overwrites the set's log, which the work list reads),
and exits 1 on any RED. Messages never quote eval values.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_tasks import action_of, counted_actions  # noqa: E402

MIN_ACTIONS = 15
# words that point at the interface; plain sequencing words (then, finally, first, next) are prose, not a walk
WALK_TERMS = ('click', 'press', 'tap', 'button', 'tab', 'link', 'dropdown', 'drop-down', 'menu', 'scroll', 'checkbox',
              'go to', 'navigate to', 'after that', 'open the', 'section', 'field', 'control', 'banner', 'panel',
              'toggle', 'turn on', 'tick')
WALK_COMMA = ()
WALK_RE = re.compile(r'(?<![a-z0-9])(?:(?:' + '|'.join(re.escape(t) for t in WALK_TERMS) + r')(?:s|es)?(?![a-z0-9])'
                     r'|step \d+(?![a-z0-9])|set (?:the )?[\w-]+(?: [\w-]+){0,2} to(?![a-z0-9])'
                     r'|(?:choose|enter|select) the [\w-]+(?: [\w-]+){0,2},)', re.I)
# a hard reference goal runs a median of about 60 words (90th percentile about 105): a longer goal is telling
WORDS_WARN, WORDS_RED, SENTENCES_WARN, SENTENCES_RED = 80, 110, 7, 8
# the request's rule: no quoted run of 6 or more words in a goal (text handed to the agent to copy)
GOAL_QUOTE = re.compile(r'"([^"\n]+)"|“([^”\n]+)”|(?<![A-Za-z0-9])\'([^\'\n]+)\'(?![A-Za-z0-9])')
QUOTE_WORDS = 6
PAD_KEYS = {'tab', 'shift+tab'}
LIST_RE = re.compile(r'\b\w[\w-]*, \w[\w-]*,? or \w[\w-]*\b|\beither\b.+\bor\b|\bone of\b', re.I)
REMOVE_RE = re.compile(r'(?<![\w-])(?:clear|delete|remove|void|cancel|close|discard|withdraw|archive|dismiss|send|'
                       r'submit|post|write off|deny)(?![\w-])', re.I)
GOLDEN_REMOVE = re.compile(r'(?<![\w-])(?:clear|delete|remove|void|discard|withdraw|archive|send|fax|purge|deactivate|'
                           r'write[- ]?off)(?![\w-])', re.I)    # not close/cancel: dialogs have those
OTHER_FILTER = re.compile(r'\[\?[^\]]*!=')
STATUS_KEY = re.compile(r'(?:^|[._])(?:status|state|stage|type|kind|category|queue|priority|disposition|decision|'
                        r'resolution|outcome|result|reason|code|flag)$', re.I)
KEY_LIT = re.compile(r'([A-Za-z_][\w.]*)\s*==\s*(?:\'([^\']*)\'|"([^"]*)"|`([^`]*)`)')
JMES_WORDS = {'length', 'values', 'keys', 'contains', 'starts_with', 'ends_with', 'to_string', 'to_number', 'type',
              'max', 'min', 'sum', 'avg', 'join', 'sort', 'sort_by', 'reverse', 'not_null', 'true', 'false', 'null'}
EQ_LIT = re.compile(r'==\s*(?:\'([^\']*)\'|"([^"]*)"|`([^`]*)`)')
PLACEHOLDER = re.compile(r'\b(?:tbd|todo|fixme|placeholder|fill me|lorem ipsum)\b', re.I)
META_MIN = 8
VIEW_RE = re.compile(r'\b(?:viewed|visited|opened)\b|signals\.viewed', re.I)
VIEW_SHARE = 0.30
META_STR = ('settled_outcome', 'outcome_basis', 'what_makes_it_hard')
SKELETON_RATIO, TEMPLATE_RATIO = 0.9, 0.85
LEAK_RUN = 6


def norm(s) -> str:
    """Lower case, runs of non-alphanumerics to one space."""
    return re.sub(r'[^a-z0-9]+', ' ', str(s).lower()).strip()


def in_goal(goal_norm: str, value: str) -> bool:
    v = norm(value)
    return bool(v) and re.search(rf'(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])', goal_norm) is not None


def _evals(task) -> list[dict]:
    return [e for e in task.get('evals') or [] if isinstance(e, dict)]


def _points(e) -> float:
    p = e.get('points', 1)
    return p if isinstance(p, (int, float)) and not isinstance(p, bool) else 1


def decisions(task) -> list[dict]:
    return [e for e in _evals(task) if _points(e) == 3]


def _key_lits(query) -> list[tuple[str, str]]:
    """(key, literal) for every `key == 'literal'` comparison in a query."""
    return [(m.group(1), next(g for g in m.groups()[1:] if g is not None)) for m in KEY_LIT.finditer(str(query))]


def decision_answer(task) -> tuple | None:
    """The decision eval's answer: ('str', [values]) for a string (or list of strings) expected value; for a
    true/false expected value, ('lit', [compared literals], value) when the query compares the field to a literal
    outside its filters (`... == 'X'`), else ('flag', field, value) for a flag on a named field. None when there is
    no single jmespath decision or its answer has neither shape."""
    dec = decisions(task)
    if len(dec) != 1 or dec[0].get('type') != 'jmespath':
        return None
    ev = dec[0].get('expected_value')
    if isinstance(ev, str):
        return ('str', [ev])
    if isinstance(ev, list) and ev and all(isinstance(v, str) for v in ev):
        return ('str', list(ev))
    if not isinstance(ev, bool):
        return None
    outside = re.sub(r'\[\?[^\]]*\]', '', str(dec[0].get('query') or ''))   # filters name the record
    lits = [next(g for g in m.groups() if g is not None) for m in EQ_LIT.finditer(outside)]
    if lits:
        return ('lit', lits, ev)
    fields = [f for f in re.findall(r'[A-Za-z_]\w*', outside) if f not in JMES_WORDS]
    return ('flag', fields[-1], ev) if fields else None


def answer_strings(task) -> list[str]:
    """What the goal must not state: the decision string, the literal a true comparison picks, or for a bare flag or a
    false comparison the option(s) metadata.settled_outcome names."""
    a = decision_answer(task)
    if a is None:
        return []
    if a[0] == 'str' or (a[0] == 'lit' and a[2] is True):
        return a[1]
    eo = norm(_meta(task).get('settled_outcome') or '')
    return [o for o in option_list(task) if in_goal(eo, o)]


def option_list(task) -> list[str]:
    """metadata.options: the non-blank strings, in order (nothing when it is not a list)."""
    listed = _meta(task).get('options')
    out: list[str] = []
    if not isinstance(listed, list):
        return out
    for item in listed:
        if isinstance(item, str) and item.strip():
            out.append(item)
    return out


def _meta(task) -> dict:
    m = task.get('metadata')
    return m if isinstance(m, dict) else {}


# ---------------------------------------------------------------- per-task rules: lists of (rule, verdict, msg)

def tl1(task):
    g = task.get('golden')
    if not isinstance(g, list):
        n = pad = 0
    else:
        pad = sum(1 for s in g if action_of(s) == 'key' and str(s.get('key')).strip().lower() in PAD_KEYS)
        n = counted_actions(task) - pad
    if n >= MIN_ACTIONS:
        return []
    # a WARN, never RED: a task is as long as its work (the recorded steps plus the lookups its decision rests on);
    # a faithful shorter task stays, and a longer one comes from another real lookup, never from padding
    return [('TL1', 'WARN', f'{n} counted golden actions, below {MIN_ACTIONS}: if the decision rests on facts on other '
             'screens, make each a real lookup the goal asks for and an eval reads; never pad'
             + (f' (Tab / Shift+Tab presses not counted: {pad})' if pad else ''))]


def tl2(task):
    goal = str(task.get('goal') or '')
    out = []
    hits = len(WALK_RE.findall(goal))
    if hits >= 3:
        out.append(('TL2', 'RED', f'{hits} UI-walk terms in the goal (it walks the agent through the screens)'))
    elif hits:
        out.append(('TL2', 'WARN', f'{hits} UI-walk term(s) in the goal'))
    words = len(goal.split())
    if words > WORDS_RED:
        out.append(('TL2', 'RED', f'goal is {words} words (over {WORDS_RED})'))
    elif words > WORDS_WARN:
        out.append(('TL2', 'WARN', f'goal is {words} words (over {WORDS_WARN})'))
    sentences = len([s for s in re.split(r'[.!?]+(?:\s+|$)', goal) if s.strip()])
    if sentences > SENTENCES_RED:
        out.append(('TL2', 'RED', f'goal has {sentences} sentences (over {SENTENCES_RED})'))
    elif sentences > SENTENCES_WARN:
        out.append(('TL2', 'WARN', f'goal has {sentences} sentences (over {SENTENCES_WARN})'))
    quoted = [len(next(x for x in q if x).split()) for q in GOAL_QUOTE.findall(goal)]
    if any(n >= QUOTE_WORDS for n in quoted):
        out.append(('TL2', 'RED', f'the goal quotes a run of {QUOTE_WORDS}+ words (text to copy; say what the note '
                                  'must establish, not its words)'))
    elif any(n >= 3 for n in quoted):
        out.append(('TL2', 'WARN', 'the goal quotes a 3-5 word text (a subject or label to copy): keep it only if no '
                                   'screen shows it and the agent cannot compose it'))
    return out


def tl3(task):
    dec = decisions(task)
    if len(dec) != 1:
        return [('TL3', 'RED', f'{len(dec)} evals carry points 3; exactly one (the decision) must')]
    a = decision_answer(task)
    if a is None:
        return [('TL3', 'RED', 'the decision eval must be a jmespath query on the decision field with expected_value '
                               "the chosen option (a string from metadata.options), or a true/false flag on a named "
                               "field or comparison (field == 'Option')")]
    out = []
    opts = {norm(o) for o in option_list(task)}
    picked = a[1] if a[0] == 'str' or (a[0] == 'lit' and a[2] is True) else []
    if len(opts) >= 2 and any(norm(v) not in opts for v in picked):
        out.append(('TL3', 'RED', "the decision eval's answer is not one of metadata.options"))
    g = norm(task.get('goal') or '')
    if any(len(v.strip()) >= 3 and in_goal(g, v) for v in answer_strings(task)):
        out.append(('TL3', 'RED', "the decision's answer appears in the goal (the goal gives the answer)"))
    return out


CHOICES_RE = re.compile(r'\b(?:choices|options|dispositions|outcomes|resolutions)\s+(?:are|include)\b|\bone of the '
                        r'following\b|\bchoose (?:one )?from\b|(?:[^;.]{2,60};){3,}', re.I)


def tl4(task):
    goal = str(task.get('goal') or '')
    g, opts = norm(goal), option_list(task)
    named = sum(1 for o in opts if in_goal(g, o))
    if named >= 2 or CHOICES_RE.search(goal):
        what = f"names {named} of the decision's {len(opts)} options" if named >= 2 else 'lists the choices'
        return [('TL4', 'RED', f'the goal {what}: the agent reads the choices on the screen and decides; the goal names '
                               'the record and the kind of review, never the options')]
    if LIST_RE.search(goal):
        return [('TL4', 'WARN', 'the goal reads like a list of options ("X, Y or Z", "either ... or", "one of")')]
    return []


def _prose(v) -> bool:
    return isinstance(v, str) and len(v.strip()) >= META_MIN and not PLACEHOLDER.search(v)


def tl5(task):
    meta = task.get('metadata')
    if not isinstance(meta, dict):
        return [('TL5', 'RED', 'no metadata object')]
    # 0.53.2: options and deciding_facts are what the giveaway rules (TL3, TL4, TL18) and the critic's blind read check
    # the goal against, so their absence is RED; the prose fields no check reads are advice (REVIEW_0532_tracks P1-6)
    prose = [k for k in META_STR if not _prose(meta.get(k))]
    bad = []
    facts = meta.get('deciding_facts')
    if not (isinstance(facts, list) and len(facts) >= 2 and all(_prose(f) for f in facts)):
        bad.append(f'deciding_facts (2+ facts of {META_MIN}+ characters)')
    if len({norm(o) for o in option_list(task)}) < 2:
        bad.append('options (2+ distinct options of the decision control)')
    head = f'metadata missing, empty or placeholder (under {META_MIN} characters or TBD-like): '
    return (([('TL5', 'RED', head + ', '.join(bad))] if bad else [])
            + ([('TL5', 'WARN', head + ', '.join(prose) + ' (advice: the task stays checkable)')] if prose else []))


def clicks_removal(task) -> bool:
    """A golden click on a removal or send control (GOLDEN_REMOVE)."""
    for step in task.get('golden') or []:
        if not isinstance(step, dict) or action_of(step) != 'click':
            continue
        if GOLDEN_REMOVE.search(str(step.get('click'))):
            return True
    return False


def tl6(task):
    if not (REMOVE_RE.search(str(task.get('goal') or '')) or clicks_removal(task)):
        return []
    own = record_literal(task)
    dec = decisions(task)
    for e in _evals(task):
        if e.get('type') != 'jmespath' or (len(dec) == 1 and e is dec[0]):
            continue
        q = str(e.get('query') or '')
        names_own = own is not None and any(lit == own for _, lit in _key_lits(q))
        if any(own is None or own not in m.group(0) for m in OTHER_FILTER.finditer(q)) or \
                ('length(' in q and not names_own):
            return []
    return [('TL6', 'RED', 'the task removes or dispatches something (goal or golden path) but no jmespath eval checks '
                           "the OTHER records: add a filter that excludes this record ([?id!='...']) or a count over "
                           'the collection; a check on this record alone (the trap check) does not count')]


def tl7(task):
    js = [e for e in _evals(task) if e.get('type') == 'jmespath']
    total = sum(_points(e) for e in js)
    view = sum(_points(e) for e in js if VIEW_RE.search(str(e.get('query') or '')) or
               VIEW_RE.search(str(e.get('description') or '')))
    if total > 0 and view / total > VIEW_SHARE:
        return [('TL7', 'RED', f'viewing evals hold {round(100 * view / total)}% of jmespath points '
                               f'(at most {round(100 * VIEW_SHARE)}%)')]
    return []


def word_runs(text: str) -> set:
    """Every run of LEAK_RUN consecutive words of the normalised text, as tuples."""
    words = norm(text).split()
    return set(zip(*(words[k:] for k in range(LEAK_RUN))))


def tl9(task):
    lines = []
    for src in (task.get('step_by_step'), _meta(task).get('step_by_step')):
        if isinstance(src, list):
            lines += [s for s in src if isinstance(s, str)]
    goal = word_runs(task.get('goal') or '')
    if goal and any(goal & word_runs(s) for s in lines):
        return [('TL9', 'WARN', f'the goal shares a {LEAK_RUN}-word run with a step_by_step line (walkthrough leak)')]
    return []


FREE_TEXT_WORDS = 6   # check_tasks.FREE_TEXT_WORDS: a typed text this long is free text
MIN_RUBRICS = 2


def tl10(task):
    free = [s for s in task.get('golden') or [] if action_of(s) == 'fill'
            and len(str(s.get('text') or '').split()) >= FREE_TEXT_WORDS]
    if not free:
        return []
    n = sum(1 for e in _evals(task) if e.get('type') == 'llm_judge')
    if n >= MIN_RUBRICS:
        return []
    return [('TL10', 'RED', f'the golden path types free text but the task has {n} llm_judge rubric(s): write one '
                            'rubric per element the text must contain (each deciding fact it names, the reasoning), '
                            'never a single catch-all rubric')]


QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"|`[^`]*`")


def query_key(query) -> str:
    """The query with whitespace outside its quoted literals removed."""
    q, out, at = str(query), [], 0
    for m in QUOTED.finditer(q):
        out += [re.sub(r'\s+', '', q[at:m.start()]), m.group(0)]
        at = m.end()
    return ''.join(out + [re.sub(r'\s+', '', q[at:])])


def tl11(task):
    seen, dups = set(), 0
    for e in _evals(task):
        if e.get('type') != 'jmespath':
            continue
        key = (query_key(e.get('query') or ''),
               json.dumps([[k, e[k]] for k in ('expected_value', 'contains_value') if k in e], sort_keys=True))
        dups += key in seen
        seen.add(key)
    return [('TL11', 'RED', f'{dups} duplicate eval(s) (same query, same expected value): one eval per fact; delete '
                            'the repeat')] if dups else []


def tl12(task):
    n = sum(1 for e in _evals(task) if e.get('type') == 'jmespath' and 'expected_value' in e
            and e['expected_value'] is not False and e['expected_value'] in (None, '', [], {}))
    return [('TL12', 'RED', f'{n} eval(s) expect an empty value (null, "", [] or {{}}), which holds when the field is '
                            "never written: read the path the agent's step writes and expect the value it leaves; "
                            "a check that other records stay unchanged is one boolean query, that list being empty "
                            "AND this record having changed, expecting true")
            ] if n else []


ORDER_RE = re.compile(r'\bin (?:the|this|that) order\b|\bone by one in\b', re.I)


def tl13(task):
    if ORDER_RE.search(str(task.get('goal') or '')):
        return [('TL13', 'WARN', 'the goal sets an order to work in: unless the app enforces that order, it dictates a '
                                 'route; ask for the result and accept any order')]
    return []


def tl14(task):
    if not any(e.get('type') == 'llm_judge' for e in _evals(task)):
        return []
    fills = [norm(s.get('text') or '') for s in task.get('golden') or [] if action_of(s) == 'fill'
             and len(str(s.get('text') or '').split()) >= FREE_TEXT_WORDS]
    g = norm(task.get('goal') or '')
    n = sum(1 for e in _evals(task) if e.get('type') == 'jmespath' and isinstance(e.get('contains_value'), str)
            and norm(e['contains_value']) and not in_goal(g, e['contains_value']) and not _values(e['contains_value'])
            and any(in_goal(f, e['contains_value']) for f in fills))
    return [('TL14', 'WARN', f'{n} contains check(s) read words from the typed free text that the goal does not give: '
                             'a contains check reads words the agent composes; check only copied facts, grade the '
                             'rest by a rubric')] if n else []


MANY_EVALS = 15


def tl15(task):
    n = sum(1 for e in _evals(task) if e.get('type') == 'jmespath')
    if n <= MANY_EVALS:
        return []
    return [('TL15', 'WARN', f'{n} jmespath evals (over {MANY_EVALS}): each eval is one change the agent makes; checks '
                             'on app-filled fields, defaults, sign-in, views and repeats add nothing')]


VALUE_TOKEN = re.compile(r'[A-Za-z$#]*\d[\w$#./:-]*')


def _values(text) -> set[str]:
    """Tokens that carry a digit (codes, dates, amounts, ids), normalised, 3+ characters."""
    return {v for v in (norm(m.group(0)) for m in VALUE_TOKEN.finditer(str(text))) if len(v.replace(' ', '')) >= 3}


def _handed(task, texts: list[str]) -> tuple[bool, int]:
    """(a 6-word run of one of texts is in the goal, how many of their values the goal states, the record id aside)."""
    goal = str(task.get('goal') or '')
    g, runs = ' ' + norm(goal) + ' ', word_runs(goal)
    own = _values(record_literal(task) or '')   # the records the evals filter on are named, not handed over
    for e in _evals(task):
        for f in re.findall(r'\[\?[^\]]*\]', str(e.get('query') or '')):
            own |= set().union(set(), *(_values(lit) for _, lit in _key_lits(f)))
    for s in task.get('golden') or []:   # an id the golden clicks to open the record names it too
        if action_of(s) == 'click':
            own |= _values(s.get('click'))
    run = any(runs & word_runs(t) for t in texts)
    vals = set().union(*(_values(t) for t in texts)) - own if texts else set()
    return run, sum(1 for v in vals if f' {v} ' in g)


def tl16(task):
    fills = [str(s.get('text')) for s in task.get('golden') or [] if action_of(s) == 'fill'
             and len(str(s.get('text') or '').split()) >= FREE_TEXT_WORDS]
    if not fills:
        return []
    run, n = _handed(task, fills)
    if run or n >= 2:
        return [('TL16', 'RED', 'the goal dictates the text the agent types (' + ('a 6-word run of it' if run else
                 f'{n} of its values') + '): say what the note must establish (the finding, the reason, the next '
                 'step), never its words or the facts it carries; the agent finds those on the screens, and one rubric '
                 'per element grades what it wrote')]
    return [('TL16', 'WARN', 'the goal states a value the typed text carries: keep it only if no screen shows it')] if n else []


def tl17(task):
    facts = [str(f) for f in _meta(task).get('deciding_facts') or [] if isinstance(f, str)]
    if not facts:
        return []
    run, n = _handed(task, facts)
    if run or n >= 2:
        return [('TL17', 'RED', 'the goal hands over the deciding facts (' + ('a 6-word run of one' if run else
                 f'{n} of their values') + '): name the record and the kind of review; the agent finds the facts on '
                 'the screens and decides from them')]
    return [('TL17', 'WARN', 'the goal states a deciding value: keep it only if no screen shows it')] if n else []


RULE_RE = re.compile(r'\bonly if\b|\botherwise,? (?:reject|deny|approve|route|appeal|write|send|fax|clear|hold|'
                     r'escalate)|\b(?:older|newer|more|less|fewer) than \d+ (?:days?|weeks?|months?|years?)\b|'
                     r'\bmust be (?:one|on|in|within)\b|\bunder the [\w-]+(?: [\w-]+)? rules?\b|\brule:', re.I)


def tl18(task):
    if RULE_RE.search(str(task.get('goal') or '')):
        return [('TL18', 'RED', 'the goal states the rule or threshold the decision follows: the rule sits on a screen '
                                'the agent finds, or is one the agent knows; the goal names the record and the review')]
    return []


REVIEW_RE = re.compile(r'\b(?:review|read|check|examine|compare|verify|confirm|look at)\b([^.;:]*)', re.I)
CHECKLIST_WARN, CHECKLIST_RED = 3, 5


def tl19(task):
    most = 0
    for m in REVIEW_RE.finditer(str(task.get('goal') or '')):
        items = [x for x in re.split(r',|\band\b|\bor\b', m.group(1)) if len(x.split()) >= 1 and x.strip()]
        most = max(most, len(items))
    if most >= CHECKLIST_RED:
        return [('TL19', 'RED', f'the goal lists {most} things to review: finding which screens hold the deciding facts '
                                'is part of the work; ask for the review, not a checklist')]
    if most >= CHECKLIST_WARN:
        return [('TL19', 'WARN', f'the goal lists {most} things to review: name the kind of evidence in general terms')]
    return []


NOTE_SENT = re.compile(r'\b(?:note|subject|message|content|cover sheet|comment)\b', re.I)
NOTE_VERB = re.compile(r'\b(?:cites?|carr(?:y|ies)|names?|states?|includes?|gives?|says?|explains?|lists?|mentions?|'
                       r'records?)\b', re.I)
FACT_NOUN = re.compile(r'\b(?:codes?|dates?|numbers?|amounts?|ids?|suppliers?|documents?|remarks?|polic(?:y|ies)|rules?|'
                       r'plans?|payers?)\b', re.I)


def tl20(task):
    for sent in re.split(r'(?<=[.!?])\s+', str(task.get('goal') or '')):
        if NOTE_SENT.search(sent) and NOTE_VERB.search(sent) and len(FACT_NOUN.findall(sent)) >= 2:
            return [('TL20', 'RED', 'the goal tells the note which facts to carry: ask for what it must establish (the '
                                    'decision and why); the agent finds the facts, and one rubric per fact grades them')]
    return []


INDEX_RE = re.compile(r'\[\s*-?\d+\s*\]')
FILTER_RE = re.compile(r'\[\?[^\]]*\]')
PATH_END = re.compile(r'([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)(?:\[[^\]]*\]|\.[A-Za-z_]\w*)*$')


def _record_filter(q: str) -> bool:
    """The query selects a record by its key: a [?key == 'value'] filter on a key that is not a shared attribute
    (status, type, category ...)."""
    return any(not STATUS_KEY.search(k) and lit.strip() for f in FILTER_RE.findall(q) for k, lit in _key_lits(f))


def _indexed(q: str) -> list[str | None]:
    """The collection each positional index ([0], [-1], [n]) of the query picks from (None when it is not a path)."""
    out = []
    for m in INDEX_RE.finditer(q):
        before = q[:m.start()].rstrip()
        if before.endswith('|'):
            before = before[:-1].rstrip()
        p = PATH_END.search(before)
        out.append(p.group(1) if p else None)
    return out


def tl21(task):
    js = [e for e in _evals(task) if e.get('type') == 'jmespath']
    counted = [str(e.get('query') or '') for e in js if 'length(' in str(e.get('query') or '')]
    n = 0
    for e in js:
        q = str(e.get('query') or '')
        if not ('expected_value' in e or 'contains_value' in e) or 'length(' in q or _record_filter(q):
            continue
        if any(c is None or not any(re.search(r'length\(\s*' + re.escape(c) + r'\s*\)', o) for o in counted)
               for c in _indexed(q)):
            n += 1
    return [('TL21', 'RED', f'{n} eval(s) read a list item by its position ([0], [-1], [n]) with no filter on this '
                            "task's record, so the same work on another record passes: select the item by the task's "
                            "record key ([?key=='...']), or add a length(...) eval on that collection")] if n else []


SHORT_FILL = 5   # a fill of 1-5 words is a code, number, id or short label
NO_WRITE = re.compile(r'\b(?:search|filter|find|look ?up|query|password|user ?name|user ?id|log ?in|sign ?in)\b', re.I)
CONTAINS_LIT = re.compile(r'contains\([^,()]*,\s*(?:\'([^\']*)\'|"([^"]*)"|`([^`]*)`)')


def _fills(task) -> list[str]:
    """The texts the golden path types into fields it changes (a search box or a sign-in field changes none)."""
    return [str(s.get('text')) for s in task.get('golden') or [] if action_of(s) == 'fill'
            and norm(s.get('text') or '') and not NO_WRITE.search(str(s.get('fill') or ''))]


def _literals(e) -> list[str]:
    """Every string or number an eval compares against: its expected_value (or each item of it), its contains_value,
    and the literals its query compares or contains."""
    out = []
    for k in ('expected_value', 'contains_value'):
        v = e.get(k)
        out += [str(x) for x in (v if isinstance(v, list) else [v])
                if isinstance(x, (str, int, float)) and not isinstance(x, bool)]
    q = str(e.get('query') or '')
    return out + [next(g for g in m.groups() if g is not None) for r in (EQ_LIT, CONTAINS_LIT) for m in r.finditer(q)]


def tl22(task):
    js = [e for e in _evals(task) if e.get('type') == 'jmespath']
    lits = {norm(v) for e in js for v in _literals(e)} - {''}
    held = {norm(v) for e in js for v in [e.get('contains_value')] if isinstance(v, str)} - {''}
    held |= {norm(next(g for g in m.groups() if g is not None)) for e in js
             for m in CONTAINS_LIT.finditer(str(e.get('query') or ''))} - {''}
    short = long_ = 0
    for text in _fills(task):
        t = norm(text)
        if len(text.split()) <= SHORT_FILL:
            short += t not in lits and not any(in_goal(t, v) for v in held)
        else:
            long_ += not any(in_goal(t, v) for v in held)
    out = []
    if short:
        out.append(('TL22', 'RED', f'{short} short typed value(s) (a code, number, id or label the golden path writes) '
                                   'no jmespath eval checks: expect the value on the field it is saved to, or contain '
                                   'it, so another typed value fails'))
    if long_:
        out.append(('TL22', 'RED', f'{long_} typed note(s) no jmespath eval reads: rubrics grade the wording, and one '
                                   'contains check on a fact the note copies from a screen (a code, date or id) proves '
                                   'it was saved'))
    return out


def tl23(task):
    seen: dict[str, set] = {}
    for e in _evals(task):
        if e.get('type') == 'jmespath':
            q = query_key(e.get('query') or '')
            seen.setdefault(INDEX_RE.sub('[N]', q), set()).add(q)
    n = sum(1 for qs in seen.values() if len(qs) > 1)
    return [('TL23', 'WARN', f'{n} group(s) of evals with the same query but for its list positions: each reads the '
                             'same field, one eval per fact (select the item by its record key)')] if n else []


RULES = (tl1, tl2, tl3, tl4, tl5, tl6, tl7, tl9, tl10, tl11, tl12, tl13, tl14, tl15, tl16, tl17, tl18, tl19, tl20,
         tl21, tl22, tl23)


# ---------------------------------------------------------------- TL8: copies across the set

def record_literal(task) -> str | None:
    """The record the decision eval filters on: the first `key == 'literal'` whose key is not a status, state, type or
    other shared attribute and whose literal reads as a record value (3+ characters with a digit, space or hyphen)."""
    dec = decisions(task)
    if len(dec) != 1:
        return None
    for key, lit in _key_lits(dec[0].get('query') or ''):
        lit = lit.strip()
        if not STATUS_KEY.search(key) and len(lit) >= 3 and re.search(r'[\d \-]', lit):
            return lit
    return None


def skeleton(task) -> list[str]:
    out = []
    for s in task.get('golden') or []:
        a = action_of(s)
        if a in ('fill', 'select'):
            out.append(f'{a}:{s.get(a)}')
        elif a == 'click':
            out.append('click:' + re.sub(r'\d', '0', str(s.get('click'))))
        elif a == 'key':
            out.append(f'key:{s.get("key")}')
        else:
            out.append(str(a))
    return out


def template(goal: str) -> list[str]:
    s = re.sub(r"\b[A-Z][A-Za-z0-9'-]*", ' N ', str(goal))
    s = re.sub(r'\d+(?:[.,:/-]\d+)*', ' 0 ', s)
    return re.findall(r'[a-z0-9]+', s.lower())


def answer(task) -> str | None:
    dec, a = decisions(task), decision_answer(task)
    if a is not None:
        key = sorted(norm(v) for v in a[1]) if a[0] != 'flag' else a[1]
        return 'd:' + json.dumps([a[0], key, a[2] if a[0] != 'str' else None])
    if len(dec) == 1 and 'expected_value' in dec[0]:
        return 'd:' + json.dumps(dec[0]['expected_value'], sort_keys=True)
    vals = sorted(json.dumps(e['expected_value'], sort_keys=True) for e in _evals(task) if 'expected_value' in e)
    return 'm:' + json.dumps(vals) if vals else None


def same_work(a, b) -> bool:
    ga, gb = a.get('golden'), b.get('golden')
    if not (isinstance(ga, list) and ga and isinstance(gb, list) and gb):
        return False
    if difflib.SequenceMatcher(None, skeleton(a), skeleton(b), autojunk=False).ratio() >= SKELETON_RATIO:
        return True
    ta, tb = template(a.get('goal') or ''), template(b.get('goal') or '')
    return bool(ta) and difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio() >= TEMPLATE_RATIO


FLOW_MAX = 3   # task standard item 1: a workflow keeps 1-3 flow tasks with the recorded result (check_tasks A13 shares it)


def flow_order(tid: str, task: dict) -> tuple:
    """Which tasks of a same-result group are kept first: flow-labelled, then the anchor-style id (wf-...), then by id."""
    md = task.get('metadata') if isinstance(task.get('metadata'), dict) else {}
    return (md.get('track') != 'flow', not str(tid).startswith('wf-'), str(tid))


def copies(tasks: list[tuple[str, dict]]) -> dict[str, tuple[str, str]]:
    """{task id: (earlier task id, why)} for every task after the first in its copy group: two tasks on the same record,
    or, beyond the first FLOW_MAX of a group with the same work and the same answer (0.53.2: up to FLOW_MAX flow tasks
    repeat the recorded result on other records; a further one is a copy)."""
    ids = sorted(i for i, _ in tasks)
    by = dict(tasks)

    def union_find():
        parent = {i: i for i in ids}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        return parent, find
    rec_parent, rec_find = union_find()
    work_parent, work_find = union_find()
    for n, i in enumerate(ids):
        for j in ids[n + 1:]:
            a, b = by[i], by[j]
            ra, rb = record_literal(a), record_literal(b)
            if ra is not None and ra == rb:
                rec_parent[rec_find(j)] = rec_find(i)
            elif same_work(a, b) and (ans := answer(a)) is not None and ans == answer(b):
                work_parent[work_find(j)] = work_find(i)
    out = {}
    for find, reason, keep in ((rec_find, 'same record', 1), (work_find, 'same work and same answer', FLOW_MAX)):
        groups: dict[str, list[str]] = {}
        for i in ids:
            groups.setdefault(find(i), []).append(i)
        for members in groups.values():
            members = sorted(members, key=lambda m: flow_order(m, by[m]))
            for m in members[keep:]:
                out.setdefault(m, (members[0], reason if keep == 1 else
                                   f'{reason}: a workflow keeps at most {FLOW_MAX} flow tasks with the recorded result'))
    return out


# ---------------------------------------------------------------- driver

def load(tasks_dir: Path) -> list[tuple[str, object, str | None]]:
    rows = []
    for p in sorted(tasks_dir.glob('*.json')):
        try:
            rows.append((p.stem, json.loads(p.read_text()), None))
        except (OSError, ValueError) as e:
            rows.append((p.stem, None, type(e).__name__))
    return rows


# Advice rules: the task stays checkable with them unmet; a RED
# holds a unit's ship check and DONE, so each costs build time (TL5's prose fields are WARN in tl5). TL7 points share, TL11 duplicate eval,
# TL12 empty expected value (V3 replays doing nothing), TL21 record by list position.
ADVICE = frozenset({'TL7', 'TL11', 'TL12', 'TL21'})


def lint(rows) -> dict[str, list[tuple[str, str, str]]]:
    """{task id: [(rule, verdict, msg)]} for every task file."""
    out, good = {}, []
    for stem, task, err in rows:
        tid = task.get('id') if isinstance(task, dict) and isinstance(task.get('id'), str) else stem
        if not isinstance(task, dict):
            out[tid] = [('TL0', 'RED', f'task file unreadable ({err or "not an object"})')]
            continue
        out[tid] = [(r, 'WARN', m + ' (advice: the task stays checkable)') if v == 'RED' and r in ADVICE else (r, v, m)
                    for rule in RULES for r, v, m in rule(task)]
        good.append((tid, task))
    for tid, (first, reason) in copies(good).items():
        out[tid].append(('TL8', 'RED', f'copy of an earlier task ({first}: {reason})'))
    return out


def verdict(fs) -> str:
    vs = {v for _, v, _ in fs}
    return 'RED' if 'RED' in vs else 'WARN' if 'WARN' in vs else 'GREEN'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('project', nargs='?', default='.', help='project directory (default .)')
    ap.add_argument('--task', help='report only this task id (copies are still judged against the whole set)')
    ap.add_argument('--tasks-dir', help='read task files here instead of PROJECT/clone/tasks')
    ap.add_argument('--json', action='store_true', help='print JSON instead of lines')
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    tdir = Path(a.tasks_dir).resolve() if a.tasks_dir else root / 'clone' / 'tasks'
    if not tdir.is_dir():
        print(f'RESULT: ERROR — no task directory {tdir}')
        return 2
    res = lint(load(tdir))
    if a.task:
        if a.task not in res:
            print(f'RESULT: ERROR — unknown task id {a.task}')
            return 2
        res = {a.task: res[a.task]}
    lines = []
    for tid in sorted(res):
        fs = res[tid]
        lines.append(f'{verdict(fs)} {tid}' + ''.join(f' | {v} {r} {m}' for r, v, m in fs))
    red = [t for t in res if verdict(res[t]) == 'RED']
    warn = sum(1 for t in res if verdict(res[t]) == 'WARN')
    result = (f'RESULT: RED — {len(red)} of {len(res)} task(s) RED' if red
              else f'RESULT: GREEN — {len(res)} task(s); {warn} WARN')
    if a.json:
        print(json.dumps({'tasks': [{'task': t, 'verdict': verdict(res[t]),
                                     'findings': [{'rule': r, 'verdict': v, 'msg': m} for r, v, m in res[t]]}
                                    for t in sorted(res)], 'result': 'RED' if red else 'GREEN'}, indent=1))
    else:
        print('\n'.join(lines + [result]))
    if a.task or a.tasks_dir:   # the set's log (worklist item 3) only from a run over the whole set
        return 1 if red else 0
    out = root / 'clone' / 'evidence' / 'task_lint' / 'task_lint.txt'
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text('\n'.join(lines + [result]) + '\n')
    except OSError as e:
        print(f'evidence not written: {e}', file=sys.stderr)
    return 1 if red else 0


if __name__ == '__main__':
    sys.exit(main())
