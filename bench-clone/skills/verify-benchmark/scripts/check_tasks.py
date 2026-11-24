#!/usr/bin/env python3
"""check_tasks: task validity checks over clone/tasks/*.json.

Static checks run here, with no browser: V1 schema, V9 free text, V13 alignment, V14 consistency, V17 draft material,
V19 length (15 to 80 golden actions; scroll, hover and wait not counted).
V15 (a created task runs its recorded workflow end to end) compares the full task set with the recordings' steps.
The replay checks (V3, V4, V4c, V5, V7, V8, V10, V11, V12, V16) come from walk_golden.check_counterexamples; --quick
skips them. --ship (the per-task ship check) runs the static checks, task_lint and ONE golden replay (V2) on one
server; it is fast enough for the foreground, and neither it nor --quick is the full task check the work list and the
hooks read (its log carries SHIP_MARK). Run from the project directory. Exit code 1 when any check is RED.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import inspect
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_common import (BenchError, Env, Log, blob_hash, build_note, build_snapshot, clean_build, die, find_root,  # noqa: E402
                          full_check_lock, task_modes, tree_build_note, wf_key)

# Steps that move no state and are not counted as golden actions (V1's step cap).
UNCOUNTED = ('scroll', 'hover', 'wait')
# V9: a golden fill of 6 or more words is free text.
FREE_TEXT_WORDS = 6
# V1: max_steps is at least twice the number of golden actions.
STEP_CAP_RATIO = 2
# V19 task length: 15 to 80 golden actions, UNCOUNTED steps excluded (the user's task bar; shorter tasks
# of 9-10 actions slip through an end-to-end WARN alone).
MIN_ACTIONS, MAX_ACTIONS = 15, 80

# The request's golden action vocabulary (build-environment references/tasks.md "Golden path"): one action key per
# step and only that action's own extra keys. Values: (extra keys allowed, extra keys required).
ACTIONS = {
    'click': ({'role', 'nth'}, set()),
    'fill': ({'text', 'role', 'nth'}, {'text'}),
    'select': ({'option', 'role', 'nth'}, {'option'}),
    'key': (set(), set()),
    'hover': ({'role', 'nth'}, set()),
    'scroll': ({'x', 'y'}, set()),
    'drag': ({'to', 'role', 'nth', 'to_role', 'to_nth'}, {'to'}),
}
# Task keys (clone-from-videos references/formats.md "Task"): required keys and types; optional keys type-checked.
REQUIRED = {'id': str, 'goal': str, 'start': str, 'max_steps': int, 'step_by_step': list, 'golden': list, 'evals': list}
OPTIONAL = {'seed': int, 'origin': str, 'tier': str, 'clock': str, 'expected_answer': str,
            'answer_frame': str, 'rationale': str, 'why': str, 'milestones': list, 'provenance': list,
            'workflow': str, 'metadata': dict}
EVAL_TYPES = ('jmespath', 'llm_judge')
# Every task key the request's task interface names (build-environment references/tasks.md, clone-from-videos
# references/formats.md "Task", the task guide's file list) and every eval key (formats.md EVAL and rubric item).
KNOWN_TASK_KEYS = frozenset(REQUIRED) | frozenset(OPTIONAL)
KNOWN_EVAL_KEYS = frozenset({'type', 'query', 'expected_value', 'contains_value', 'points', 'description', 'category',
                             'rubric', 'frame'})
# V1: an unknown key this close (edits) to a known key is read as a misspelling of it.
TYPO_EDITS = 2

STATIC = ('V1', 'V9', 'V13', 'V14', 'V17', 'V19', 'A13', 'A14')
DYNAMIC = ('V3', 'V4', 'V4c', 'V5', 'V7', 'V8', 'V10', 'V11', 'V12', 'V16', 'V18', 'A15', 'A19', 'A20', 'A21')
NAMES = {'V1': 'schema', 'V2': 'reference solution', 'V3': 'null agents fail', 'V4': 'wrong input fails',
         'V4c': 'wrong record fails', 'V5': 'missing step fails', 'V6': 'unambiguous targets',
         'V7': 'equivalent text passes', 'V8': 'independence', 'V9': 'free text', 'V10': 'determinism',
         'V11': 'reset is exact', 'V12': 'grounding', 'V13': 'alignment', 'V14': 'consistency', 'V15': 'end to end',
         'V16': 'check time', 'V17': 'no draft material', 'V18': 'replies read', 'V19': 'length 15-80',
         'A13': 'no twin outcomes', 'A14': 'workflow named', 'A15': 'no padding', 'A19': 'correct runs pass',
         'A20': 'options left to the screen', 'A21': 'values left to find', 'TL': 'task_lint'}
ORDER = ('V1', 'V2', 'V3', 'V4', 'V4c', 'V5', 'V6', 'V7', 'V8', 'V9', 'V10', 'V11', 'V12', 'V13', 'V14', 'V15', 'V16', 'V17', 'V18', 'V19', 'A13',
         'A14', 'A15', 'A19', 'A20', 'A21')

# RED classes, printed at the end of every task RED line. VALIDITY: as written the task cannot be done or cannot tell
# doing it from not doing it (a schema or step budget the golden path breaks, a reference
# solution that fails, evals that already hold on the reset state, a replay that is not deterministic, a reset that is
# not exact), so a task still VALIDITY-RED on its own fresh check at the finish is parked. BAR: every other task RED
# (wrong runs that pass, cross-task credit, grounding, length, padding, twin outcomes, the workflow field); it holds the
# build until fixed but never parks a task. One table: a check id, or a (check id, text in the message) pair that
# overrides the id for that kind of row. A RED row whose check is not listed (V16, replay, V?) is about the checker or
# the environment, not one task, and carries no class.
VALIDITY, BAR = 'VALIDITY', 'BAR'
RED_CLASS = {
    'V1': VALIDITY, 'V2': VALIDITY, 'V3': VALIDITY, 'V10': VALIDITY, 'V11': VALIDITY,
    'V4': BAR, 'V4c': BAR, 'V5': BAR, 'V7': BAR, 'A19': BAR, 'A20': BAR, 'A21': BAR, 'V8': BAR, 'V12': BAR, 'V17': BAR,
    'A12': BAR, 'A13': BAR, 'A14': BAR, 'A15': BAR, 'rules': BAR,
    # V19 (length) is never RED: check_tasks reports it as a WARN row (static_findings, length_after_replay), and the
    # V7 case/spacing variant is a WARN row too (walk_golden)
    # the null-run test is VALIDITY only when EVERY eval holds on the reset state; a navigate-only replay is the bar
    ('V3', 'already holds on the reset state'): BAR, ('V3', 'navigate-only replay'): BAR,
    # a fault in the check, its browser or its server (walk_golden V2_INFRA, WALKER_FAULT): rerun, never park
    ('V2', 'the golden replay could not run to its end'): BAR, ('V2', 'the walker could not read the page'): BAR,
    # golden keys a task may hold (role, hover, drag) that the request's vocabulary does not
    ('V1', 'outside the action vocabulary'): BAR,
    # the plain-words parts of the task interface (step_by_step, each eval's description): a reader's text, quick to
    # write; the task stays shipped while it is fixed
    ('V1', 'missing key "step_by_step"'): BAR, ('V1', '"step_by_step" is'): BAR, ('V1', '"step_by_step" holds'): BAR,
    ('V1', 'has no description'): BAR,
    # max_steps between 1x and 2x the golden actions: the golden path still fits, the room to explore is short; below
    # 1x even the golden path cannot finish, so it stays VALIDITY (V1's own class)
    ('V1', 'is under 2x'): BAR,
    # an app-wide defect (unread fetch replies) that slows every replay: fix the app, never park a task for it
    'V18': BAR,
    # task_lint findings (TL rows, every mode) hold the task bar until fixed; they never park a task
    'TL': BAR,
    # a reset compared across two builds (the base server is not the working tree the replays ran on) says nothing
    # about the task: a past build's all-task V11 was a seed field renamed after the base server started
    ('V11', 'may have run on two builds'): BAR,
    # wrong runs the replay budget left unrun: the task is unproven until a --task rerun runs them all
    ('V16', 'not run within'): BAR,
}
# check_tasks <-> walk_golden: walk_golden sets served['working_tree'] True when every replay and every reset it
# compared ran on a server serving the working tree; absent (an older walker) the base server's build line stands.
TWO_BUILDS = (' (the fresh reset and the replay may have run on two builds: the base server does not serve the working '
              'tree; restart it on HEAD, or the check replays on servers it starts from the tree)')
CLASS_NOTE = {VALIDITY: 'VALIDITY: as written the task cannot be scored; a task still RED here at the finish is parked',
              BAR: 'BAR: below the task bar; it holds the build until fixed but never parks the task'}


def red_class(check: str, msg: str) -> str | None:
    """The RED class of a row: a (check, text) entry of RED_CLASS whose text is in msg, else the check's own entry."""
    for k, c in RED_CLASS.items():
        if isinstance(k, tuple) and k[0] == check and k[1] in msg:
            return c
    return RED_CLASS.get(check)
VERDICTS = ('RED', 'WARN', 'GREEN')
ENV_WIDE = ('*', None, '')
# Checks whose result is about the whole environment, so one row with task "*" stands for every task.
ENV_CHECKS = ('V10', 'V11')
# V1: a golden entry takes only click, fill, select, key, scroll and nth ("no other keys").
OFF_VOCAB = ('role', 'hover', 'drag', 'to', 'to_role', 'to_nth')
COORD_KEYS = ('x', 'y', 'coords', 'coordinates', 'position', 'point', 'offset')
# V17: draft keys and placeholder strings; expected values are never read for it.
DRAFT_KEYS = ('todo', 'hint', 'trace_step', 'draft')
PLACEHOLDER = re.compile(r'^(todo|tbd|fixme)(:|$)', re.I)
NOT_DRAFT_READ = ('expected_value', 'contains_value', 'expected_answer', 'seed')
# A task whose V1 or V17 REDs stop its replays gets this replay row (summarize counts it SKIP, not GREEN).
SKIP_MSG = 'replay checks skipped'
# V9: a contains() phrase covers free text only when it has at least this many words.
MIN_PHRASE_WORDS = 2


# ---------------------------------------------------------------- shared helpers (imported by other modules)

def _path(path) -> str:
    return ''.join((f'[{k}]' if isinstance(k, int) else f'.{k}' for k in path)).lstrip('.') or '<root>'


def _leaves(x, path=()):
    if isinstance(x, dict):
        if not x:
            yield (path, {})
        for k, v in x.items():
            yield from _leaves(v, path + (k,))
    elif isinstance(x, list):
        if not x:
            yield (path, [])
        for i, v in enumerate(x):
            yield from _leaves(v, path + (i,))
    else:
        yield (path, x)


def step_deltas(start: dict, snaps: list[dict]) -> list[list[str]]:
    """For each state in snaps, the leaf paths (as `a.b[0].c`) whose value differs from the state before it.

    start is the reset state; snaps[k] is the state after golden step k+1. A path present on one side only counts as
    changed. Returns one sorted list per snapshot, so len(result) == len(snaps)."""
    out, prev = [], dict(_leaves(start))
    for snap in snaps:
        cur = dict(_leaves(snap))
        out.append(sorted(_path(p) for p in set(prev) | set(cur) if prev.get(p, KeyError) != cur.get(p, KeyError)))
        prev = cur
    return out


def action_of(step) -> str | None:
    """The step's action key, or None when it has none or several."""
    if not isinstance(step, dict):
        return None
    keys = [k for k in step if k in ACTIONS or k == 'wait']
    return keys[0] if len(keys) == 1 else None


def counted_actions(task: dict) -> int:
    """Golden actions V1 counts: every entry of golden except scroll, hover and wait steps."""
    return sum(1 for s in task.get('golden') or [] if not (isinstance(s, dict) and any(k in s for k in UNCOUNTED)))


def _norm(s) -> str:
    return ' '.join(str(s).lower().split())


def _alnum(s) -> str:
    return re.sub('[^a-z0-9]', '', str(s).lower())


def _tokens(s) -> list[str]:
    return re.findall('[a-z0-9]+', str(s).lower())


def _has_word(hay: str, needle: str) -> bool:
    """needle occurs in hay on word boundaries, case-insensitive and with runs of spaces collapsed."""
    n = _norm(needle)
    return bool(n) and re.search(f'(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])', _norm(hay)) is not None


def _edits(a: str, b: str) -> int:
    """Levenshtein distance."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _typo(k: str, known: str) -> bool:
    """k reads as a misspelling of known: both 5+ characters and at most TYPO_EDITS edits apart, or both 3-4
    characters and one edit apart. Shorter keys are too close to everything to call."""
    d = _edits(k, known)
    if len(k) >= 5 and len(known) >= 5:
        return d <= TYPO_EDITS
    if 3 <= len(k) <= 4 and 3 <= len(known) <= 4:
        return d == 1
    return False


def _unknown_keys(obj: dict, known, where: str) -> tuple[list[str], list[str]]:
    """(RED likely typos, WARN other unknown keys) for obj's keys outside known."""
    red, warn = [], []
    for k in sorted(set(obj) - set(known)):
        typos = sorted((_edits(str(k), x), x) for x in known if _typo(str(k), x))
        near = typos[0][1] if typos else None
        if near:
            red.append(f'{where}key "{k}" is likely a misspelling of "{near}": as written, nothing reads it, so '
                       f'the value meant for "{near}" is lost')
        else:
            warn.append(f'{where}key "{k}" is not part of the task format: nothing reads it, so move what it says '
                        'into a field that is read, or drop it')
    return red, warn


# ---------------------------------------------------------------- V1 schema

def _type_ok(v, t) -> bool:
    if t is int:
        return isinstance(v, int) and not isinstance(v, bool)
    return isinstance(v, t)


def _step_problems(i: int, s) -> list[str]:
    where = f'golden step {i}'
    if not isinstance(s, dict):
        return [f'{where} is {type(s).__name__}, not an object: a harness performs only steps written as objects']
    acts = [k for k in s if k in ACTIONS]
    if len(acts) != 1:
        bad = [k for k in s if k not in {x for a in ACTIONS.values() for x in a[0]}]
        what = f'has no action key (keys: {", ".join(sorted(s)) or "none"})' if not acts else f'has {len(acts)} action keys ({", ".join(acts)})'
        extra = f'; unknown key(s) {", ".join(sorted(set(bad) - set(ACTIONS)))}' if set(bad) - set(ACTIONS) else ''
        return [f'{where} {what}{extra}: each step needs exactly one of {", ".join(ACTIONS)}, because a harness '
                'performs a step only by an action it knows']
    a = acts[0]
    allowed, required = ACTIONS[a]
    out = []
    off = [k for k in s if k in OFF_VOCAB or (k in COORD_KEYS and not (a == 'scroll' and k in ('x', 'y')))]
    if off:
        out.append(f'{where} ({a}) carries {", ".join(off)}, outside the action vocabulary (click, fill, select, key, '
                   'scroll, nth): the request allows no other keys, so a replayer may ignore or misread them. Name '
                   'the target by its visible text and disambiguate with "nth" (0-based, document order)')
    unknown = sorted(set(s) - {a} - allowed)
    if unknown:
        out.append(f'{where} ({a}) has key(s) {", ".join(unknown)} that a {a} step does not take (allowed: '
                   f'{", ".join(sorted(allowed)) or "none"}): a harness cannot perform a key it does not know')
    for k in sorted(required - set(s)):
        out.append(f'{where} ({a}) has no "{k}": the step cannot be performed without it')
    if a == 'scroll':
        if not (isinstance(s[a], (int, float)) and not isinstance(s[a], bool)):
            out.append(f'{where} scroll is {s[a]!r}: give the distance in pixels as a number')
    elif not (isinstance(s[a], str) and s[a].strip()):
        out.append(f'{where} {a} is {s[a]!r}: give the control\'s accessible name (or the key) as a non-empty string')
    for k in ('nth', 'to_nth'):
        if k in s and not (_type_ok(s[k], int) and s[k] >= 0):
            out.append(f'{where} {k} is {s[k]!r}: it must be a whole number from 0')
    for k in ('role', 'to_role', 'text', 'option', 'to'):
        if k in s and not isinstance(s[k], str):
            out.append(f'{where} {k} is {s[k]!r}: it must be a string')
    for k in ('x', 'y'):
        if k in s and not (isinstance(s[k], (int, float)) and not isinstance(s[k], bool)):
            out.append(f'{where} {k} is {s[k]!r}: it must be a number')
    return out


def _eval_problems(i: int, e) -> list[str]:
    where = f'eval {i}'
    if not isinstance(e, dict):
        return [f'{where} is {type(e).__name__}, not an object']
    t = e.get('type')
    if t not in EVAL_TYPES:
        return [f'{where} has type {t!r}: use "jmespath" or "llm_judge", the two kinds of check a task carries']
    out = []
    if 'points' in e and not (isinstance(e['points'], (int, float)) and not isinstance(e['points'], bool)):
        out.append(f'{where} points is {e["points"]!r}: it must be a number')
    for k in ('description', 'category'):
        if k in e and not isinstance(e[k], str):
            out.append(f'{where} {k} is {e[k]!r}: it must be a string')
    if t == 'jmespath':
        q = e.get('query')
        if not (isinstance(q, str) and q.strip()):
            out.append(f'{where} has no query: a jmespath eval reads the state through its query')
        else:
            import jmespath
            try:
                jmespath.compile(q)
            except Exception as x:  # jmespath raises several parse error types
                out.append(f'{where} query does not parse ({type(x).__name__}: {str(x).splitlines()[0][:120]}): '
                           'a check that cannot run tells nothing about a run')
        d = e.get('description')
        if not (isinstance(d, str) and d.strip()):
            out.append(f'{where} has no description: say in plain words what change it checks and on which record, '
                       'so a reader can tell what the task grades without decoding the query')
        n = ('expected_value' in e) + ('contains_value' in e)
        if n != 1:
            out.append(f'{where} needs exactly one of expected_value or contains_value (it has {n}): the eval '
                       'compares the query result with it')
    else:
        r = e.get('rubric')
        if not (isinstance(r, str) and r.strip()):
            out.append(f'{where} (llm_judge) has no rubric text: the rubric must say what the answer has to state')
    return out


def schema_findings(task, stem: str) -> tuple[list[str], list[str]]:
    """V1: (RED, WARN). RED: keys and types, a likely misspelt key, the golden action vocabulary, and max_steps >= 2x
    golden actions, one per problem. WARN: any other key the task format does not name."""
    if not isinstance(task, dict):
        return [f'the task file holds {type(task).__name__}, not an object'], []
    out, warn = [], []
    for k, t in REQUIRED.items():
        if k not in task:
            out.append(f'missing key "{k}" ({t.__name__}): every task carries it')
        elif not _type_ok(task[k], t):
            out.append(f'"{k}" is {type(task[k]).__name__}, expected {t.__name__}')
    for k, t in OPTIONAL.items():
        if k in task and not _type_ok(task[k], t):
            out.append(f'"{k}" is {type(task[k]).__name__}, expected {t.__name__}')
    r, w = _unknown_keys(task, KNOWN_TASK_KEYS, '')
    out, warn = out + r, warn + w
    if isinstance(task.get('id'), str) and task['id'] != stem:
        out.append(f'id "{task["id"]}" differs from the file name "{stem}.json": checks and results find a task by '
                   'its file name, so keep them equal')
    sbs = task.get('step_by_step')
    if isinstance(sbs, list) and not all(isinstance(x, str) for x in sbs):
        out.append('"step_by_step" holds a non-string line: each line is text a reader follows')
    elif isinstance(sbs, list) and (not sbs or not all(x.strip() for x in sbs)):
        out.append('"step_by_step" is empty or has a blank line: it is the golden path in plain words, one line per '
                   'step, so a reader can follow and audit the task without replaying it')
    gold = task.get('golden')
    if isinstance(gold, list):
        if not gold:
            out.append('"golden" is empty: the reference solution is what proves the task can be done')
        for i, s in enumerate(gold, 1):
            out += _step_problems(i, s)
    ev = task.get('evals')
    if isinstance(ev, list):
        if not ev:
            out.append('"evals" is empty: a task with no check treats every run the same')
        for i, e in enumerate(ev):
            out += _eval_problems(i, e)
            if isinstance(e, dict):
                r, w = _unknown_keys(e, KNOWN_EVAL_KEYS, f'eval {i} ')
                out, warn = out + r, warn + w
    n = gestures(gold) if isinstance(gold, list) else 0
    if isinstance(gold, list) and _type_ok(task.get('max_steps'), int) and task['max_steps'] < n:
        out.append(f'max_steps {task["max_steps"]} is below the {n} golden actions themselves, a select or fill '
                   f'counting two: even the golden path cannot finish; set it to at least {STEP_CAP_RATIO * n}')
    elif isinstance(gold, list) and _type_ok(task.get('max_steps'), int) and task['max_steps'] < STEP_CAP_RATIO * n:
        out.append(f'max_steps {task["max_steps"]} is under {STEP_CAP_RATIO}x the {n} golden actions, a select or '
                   f'fill counting two (at least {STEP_CAP_RATIO * n}): an agent needs room beyond the shortest path to '
                   'explore and recover')
    return out, warn


def gestures(golden: list) -> int:
    """Golden actions against max_steps (V1): a select or a fill is two (open the list, then
    pick; click the field, then type); every other action is one."""
    return sum(2 if isinstance(s, dict) and ('select' in s or 'fill' in s) else 1 for s in golden)


def recorded_lengths(root: Path) -> list[tuple[str, int]]:
    """[(workflow key, recorded steps that name a control)] per workflow recording's steps file
    (clone/private/steps/<video>.md, first line "(workflow recording)"), in the work list's workflow order, else by
    file name. The key is _wf_key of the recording's stub id (wf-<slug of the video>). [] when there are none."""
    d = root / 'clone' / 'private' / 'steps'
    out = []
    for f in sorted(d.glob('*.md')) if d.is_dir() else []:
        try:
            lines = f.read_text(errors='replace').splitlines()
        except OSError:
            continue
        if not lines or '(workflow recording)' not in lines[0]:
            continue
        acts = 0
        for ln in lines[1:]:
            parts = ln.strip().split(' · ')
            if re.match(r'\d+\. t=', parts[0]) and len(parts) >= 3 and parts[2].strip() not in ('', '-'):
                acts += 1
        out.append((_wf_key(re.sub(r'[^a-z0-9]+', '-', f.stem.lower()).strip('-')), acts))
    order = [_wf_key(w) for w in recorded_workflows(root) or []]
    return sorted(out, key=lambda x: (order.index(x[0]) if x[0] in order else len(order), x[0]))


def length_finding(task, recorded: list | None = None, passing: bool = False) -> tuple[str, str] | None:
    """V19 (kind, msg), or None: a task is MIN_ACTIONS to MAX_ACTIONS golden actions (scroll, hover and wait not
    counted). check_tasks reports every V19 finding as a WARN row (length is advice and never holds a build); kind
    'RED' only marks a length that recorded work can bring into the window. Short is 'RED' with a remedy from the recordings alone: run the task's whole recorded workflow, then carry
    the case on with the next recorded workflow's own steps on the same record; never re-reads the recording does not
    show. WARN instead when the task already runs its whole recorded workflow (recorded: recorded_lengths) and no
    recorded workflow follows it, since nothing recorded can make it longer.
    passing: the task's golden replays. A rewrite can break a task that replays, so its length is then advice only:
    leave the task as it is (a task is best a whole recorded workflow) and add a NEW, additional task if the set
    needs one of the right length."""
    gold = task.get('golden') if isinstance(task, dict) else None
    if not isinstance(gold, list) or not gold:
        return None
    n = counted_actions(task)
    head = f'{n} golden actions ({", ".join(UNCOUNTED)} not counted): a task is {MIN_ACTIONS} to {MAX_ACTIONS}. '
    keep = ('Its golden replays, so leave it exactly as it is: a rewrite can break a task that replays. A task is best '
            'a whole recorded workflow. ')
    if n > MAX_ACTIONS:
        if passing:
            return 'WARN', head + keep + ('If the set needs tasks within the window, add NEW tasks that each end in a '
                                          'checked state')
        return 'RED', head + 'Split it at a saved change into tasks that each end in a checked state'
    if n >= MIN_ACTIONS:
        return None
    if passing:
        got = length_finding(task, recorded)
        if got and got[0] == 'WARN':
            return got
        return 'WARN', head + keep + ('Instead add a NEW, additional task in its own file on the same kind of case, at '
                                      f'least {MIN_ACTIONS} actions long, built from recorded work only: '
                                      + _longer_task(task, recorded))
    never = _NEVER
    keys = [k for k, _ in recorded or []]
    mine = _wf_key(task.get('workflow')) if isinstance(task.get('workflow'), str) else None
    if mine not in keys:
        return 'RED', head + ('Extend it with recorded work only: run its recorded workflow end to end, then carry '
                              'the case on with the next recorded workflow\'s own steps on the same record, through its '
                              'save, with evals on what that saves. ' + never)
    k = keys.index(mine)
    r = recorded[k][1]
    nxt = keys[k + 1] if k + 1 < len(keys) else None
    if n < r:
        return 'RED', head + (f'Its recorded workflow wf-{mine} has {r} recorded steps: run the whole of it, end to '
                              'end, as the recording does' + (f', then carry the case on with wf-{nxt}\'s recorded steps '
                                                              'on the same record' if nxt else '') + '. ' + never)
    if nxt:
        return 'RED', head + (f'It runs the whole of its recorded workflow wf-{mine} ({r} recorded steps), so carry '
                              f'the case on: add the next recorded workflow, wf-{nxt}, on the same record, its own '
                              'recorded steps through its save, with evals on what that saves. ' + never)
    return 'WARN', (f'{n} golden actions, below {MIN_ACTIONS}: the task runs the whole of its recorded workflow '
                    f'wf-{mine} ({r} recorded steps) and no recorded workflow follows it, so grow it with the recorded '
                    'lookups its decision rests on (the goal asks to review each; the decision eval and a rubric naming each '
                    'fact prove the reads). '
                    + never)


_NEVER = ('Never add re-reads, revisits or steps the recordings do not show: a step nothing grades is padding (A15) '
          'and an agent may skip it')


def _longer_task(task, recorded: list | None) -> str:
    """The recorded work a new, longer task runs: its workflow end to end, then the next recorded workflow."""
    keys = [k for k, _ in recorded or []]
    mine = _wf_key(task.get('workflow')) if isinstance(task.get('workflow'), str) else None
    if mine not in keys:
        return ('run a recorded workflow end to end, then carry the case on with the next recorded workflow\'s own '
                'steps on the same record, through its save, with evals on what that saves. ' + _NEVER)
    k = keys.index(mine)
    nxt = keys[k + 1] if k + 1 < len(keys) else None
    return (f'run wf-{mine} end to end, as its recording does ({recorded[k][1]} recorded steps)'
            + (f', then carry the case on with wf-{nxt}\'s recorded steps on the same record, through its save, with '
               'evals on what that saves' if nxt else '') + '. ' + _NEVER)


def passed_replay(findings: list[dict]) -> set:
    """Ids of the tasks whose golden replay passed (V2 GREEN, no V2 RED). Variants that ran out of budget (a V16
    WARN) say nothing about the golden, so they never take a task out of this set."""
    def got(v):
        return {f['task'] for f in findings if f['check'] == 'V2' and f['verdict'] == v}
    return got('GREEN') - got('RED')


def length_after_replay(findings: list[dict], fit: list[dict], recorded: list | None, replayed: set) -> list[dict]:
    """V19 once every other check has run: the length row of a task whose golden replays (replayed: its id) becomes
    length_finding's passing WARN, advice that leaves the task as it is, whatever else is RED on it: no V19 row asks
    to rewrite a task that replays. A task that does not replay keeps its static WARN (it is being rewritten)."""
    tasks = {t.get('id'): t for t in fit if isinstance(t, dict)}
    out = []
    for f in findings:
        t = tasks.get(f['task'])
        if f['check'] == 'V19' and t is not None and f['task'] in replayed \
                and (got := length_finding(t, recorded, passing=True)):
            f = dict(f, verdict='WARN', msg=got[1])
        out.append(f)
    return out


def check_length(task, recorded: list | None = None) -> list[str]:
    """V19 messages for a length recorded work can fix (length_finding's 'RED' kind; reported as a WARN row)."""
    got = length_finding(task, recorded)
    return [got[1]] if got and got[0] == 'RED' else []


# ---------------------------------------------------------------- A14 workflow named

def recorded_workflows(root: Path) -> list[str] | None:
    """The recorded workflows (the work list's reader: quick_prepare's wf-* goal stubs, else the brief's workflow
    lines); None when that reader cannot be imported."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'hooks'))
        import worklist  # noqa: PLC0415
        return worklist.workflows(root)
    except Exception:  # noqa: BLE001 - the hooks are not beside this script
        return None


_wf_key = wf_key   # bench_common owns it (build_hold parks by the same key)


def check_workflow(task, flows: list[str]) -> list[str]:
    """A14, RED (BAR): the task names the recorded workflow it runs in `workflow`, one of flows. A task without it
    covers no workflow, so the work list cannot tell which recorded workflow still has no task."""
    if not isinstance(task, dict):
        return []
    w = task.get('workflow')
    names = ', '.join(flows)
    if not (isinstance(w, str) and w.strip()):
        return [f'no "workflow" field: name the recorded workflow this task runs, one of {names}. The work list counts '
                'a workflow as covered only by a task that names it, so a task without the name covers none']
    if _wf_key(w) not in {_wf_key(f) for f in flows}:
        return [f'"workflow" is {w!r}, which is not a recorded workflow: use one of {names}, the workflow whose '
                'recording this task runs end to end']
    return []


# ---------------------------------------------------------------- A13 twin outcomes

# A field that says which record a task is about (the member, the patient, the record's own id): a different value
# there is a different case, not a different outcome. Codes, payer, urgency and the determination are outcomes.
MEMBER_KEY = re.compile(r'(^|[_\-.])(id|ids|mrn|name|names|first|last|full|dob|birth|birthdate|member|patient|'
                        r'subscriber|phone|address|email|ssn|zip|city|record|referral|case)([_\-.]|$)', re.I)
DECIDED_KEY = re.compile(r'code|cpt|icd|hcpcs|ndc|payer|plan|urgen|priority|determin|decision|status|category|'
                         r'outcome|type|reason|auth|result|answer|service|procedure|diagnos|drug|quantity|units', re.I)
_LIT = re.compile(r"'((?:[^'\\]|\\.)*)'|`\"((?:[^\"\\]|\\.)*)\"`")
_CMP = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*==\s*(?:'((?:[^'\\]|\\.)*)'|`\"((?:[^\"\\]|\\.)*)\"`)")


def _member_key(k) -> bool:
    k = str(k)
    return bool(MEMBER_KEY.search(k)) and not DECIDED_KEY.search(k)


def _member_literals(task: dict) -> set[str]:
    """Normalized literals a query compares with a member key (`[?member_id=='M1']`): the record the evals filter on."""
    out = set()
    for e in task.get('evals') or []:
        q = e.get('query') if isinstance(e, dict) else None
        if isinstance(q, str):
            out |= {_norm(a or b) for k, a, b in _CMP.findall(q) if _member_key(k)}
    return {v for v in out if v}


def own_values(task: dict, state) -> set[str]:
    """Normalized string leaves of the task's OWN records in state: each record (a list item, or an object held as a
    dict value) that has a member-key field equal to a literal the task's evals filter on, or is keyed by one. A value
    found only on other records (another member's decision) is not the task's record."""
    lits = _member_literals(task)
    out: set[str] = set()
    if not lits:
        return out
    for rec, extra in _records(state):
        if any(_norm(x) in lits for x in extra) or any(
                _member_key(k) and isinstance(v, (str, int)) and not isinstance(v, bool) and _norm(v) in lits
                for k, v in rec.items()):
            out |= {_norm(v) for _, v in _leaves(rec) if isinstance(v, str)}
    return out


def member_values(task: dict, state=None) -> set[str]:
    """Normalized values that only say which record the task is about: literals a query compares with a member key
    (`[?member_id=='M1']`), expected values of a query that ends on a member key, and (with a state) values the state
    holds only under member keys."""
    out = _member_literals(task)
    for e in task.get('evals') or []:
        q = e.get('query') if isinstance(e, dict) else None
        if not isinstance(q, str):
            continue
        last = re.findall(r'[A-Za-z_][A-Za-z0-9_]*', q.split('|')[-1])
        if last and _member_key(last[-1]):
            for v in (e.get('expected_value'), e.get('contains_value')):
                if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                    out.add(_norm(v))
    if state is not None:
        where: dict[str, set] = {}
        for p, v in _leaves(state):
            if isinstance(v, (str, int, float)) and not isinstance(v, bool) and p:
                key = next((x for x in reversed(p) if not isinstance(x, int)), '')   # a list item: its list's key
                where.setdefault(_norm(v), set()).add(_member_key(key))
        out |= {v for v, m in where.items() if m == {True}}
    return {v for v in out if v}


def _scalar_key(v) -> str:
    return _norm(v) if isinstance(v, str) else json.dumps(v, sort_keys=True)


def decided_values(task: dict, reset_state=None) -> frozenset:
    """A3/A13 and the twin-outcome check share this definition: the values a task's evals expect that the agent decides,
    as normalized strings. They are the expected_value / contains_value literals and the string literals inside each
    jmespath query (a decision read with contains() lives there), minus every value copied verbatim from the
    record: a string equal (case and spacing aside) to a string leaf of the task's own record in the reset state
    (own_values), or one the state holds only under member keys. A word another record holds (its decision) stays a
    decided value: dropping every reset-state string made two records' different decisions equal and true twins empty. Without a
    reset state the record is read from the evals alone: values compared with, or read from, a member key
    (member_values) are taken out. A non-string expected value (true, 3, a list) is kept as its JSON text."""
    if reset_state is not None:
        copied = own_values(task, reset_state) | member_values(task, reset_state)
    else:
        copied = member_values(task)
    out = set()
    for e in task.get('evals') or []:
        if not (isinstance(e, dict) and e.get('type') == 'jmespath'):
            continue
        lits = [a or b for a, b in _LIT.findall(e['query'])] if isinstance(e.get('query'), str) else []
        for k in ('expected_value', 'contains_value'):
            if k in e:
                lits.append(e[k])
        for v in lits:
            if isinstance(v, str) and (not v.strip() or _norm(v) in copied):
                continue
            out.add(_scalar_key(v))
    return frozenset(out)




def check_twins(tasks: list[dict], states: dict | None = None) -> dict[str, list[str]]:
    """A13, RED (BAR): {task id: messages} for each task beyond the first FLOW_MAX (by id) of a group of one workflow's
    tasks with equal decided_values AND the same lookups (golden skeletons alike, task_lint.SKELETON_RATIO) (states:
    task id -> its reset state, when known). 0.53.2: up to FLOW_MAX flow tasks repeat the recorded result on other
    records (a check of a different result reads as a weaker task set, so variants by option were the wrong
    fix); a further one is a copy. The values
    copied from each record differ by record and never tell twins apart; a second task tests something when it expects
    another decided value, or reaches the same decision on its own record through other lookups (a lookup task: a
    deciding fact on another screen, so its golden takes another path). Copies are judged by the distinct rule."""
    import difflib
    import task_lint
    from task_lint import FLOW_MAX, flow_order   # task standard item 1: 1-3 flow tasks per workflow (lazy: task_lint imports us)
    golden = {t['id']: t.get('golden') for t in tasks if isinstance(t, dict) and isinstance(t.get('id'), str)}

    def same_lookups(a, b) -> bool:
        ga, gb = golden.get(a), golden.get(b)
        if not (isinstance(ga, list) and ga and isinstance(gb, list) and gb):
            return True   # nothing to tell them apart by
        return difflib.SequenceMatcher(None, task_lint.skeleton({'golden': ga}), task_lint.skeleton({'golden': gb}),
                                       autojunk=False).ratio() >= task_lint.SKELETON_RATIO
    groups: dict[str, list[tuple[str, frozenset]]] = {}
    for t in tasks:
        if not (isinstance(t, dict) and isinstance(t.get('id'), str) and isinstance(t.get('workflow'), str)
                and t['workflow'].strip()):
            continue
        sig = decided_values(t, (states or {}).get(t['id']))
        if sig:
            groups.setdefault(_wf_key(t['workflow']), []).append((t['id'], sig))
    out: dict[str, list[str]] = {}
    for wf, rows in groups.items():
        parent = {a: a for a, _ in rows}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for i, (a, sa) in enumerate(rows):
            for b, sb in rows[i + 1:]:
                if sa == sb and same_lookups(a, b):
                    parent[find(b)] = find(a)
        clusters: dict[str, list[str]] = {}
        for a, _ in rows:
            clusters.setdefault(find(a), []).append(a)
        tasks_by = {t['id']: t for t in tasks if isinstance(t, dict) and isinstance(t.get('id'), str)}
        for members in clusters.values():
            order = sorted(members, key=lambda m: flow_order(m, tasks_by.get(m) or {}))
            keep = order[:FLOW_MAX]
            for x in order[FLOW_MAX:]:
                out.setdefault(x, []).append(
                    f'its evals expect the same decided values as {", ".join(keep)} by the same lookups (same '
                    f'workflow; every other expected value is copied from the record): a workflow keeps at most '
                    f'{FLOW_MAX} flow tasks with the recorded result (standard item 1). This one tests nothing new: '
                    'make it novel work (a correction, a lookup joining other recorded screens, an exception path the '
                    'recordings show), or drop it')
    return out


# ---------------------------------------------------------------- A15 padding

def _target(step) -> str | None:
    a = action_of(step)
    return step[a] if a in ('click', 'fill', 'select', 'hover', 'drag') and isinstance(step.get(a), str) else None


VIEW_PREFIX = 'signals.viewed.'   # the app template's page-read flags (server.py): signals.viewed['<route>']


def _graded_view(task: dict, route: str) -> bool:
    """Whether an eval names this page route (a viewed flag it reads); the start page '/' never counts."""
    if not route or route == '/':
        return False
    text = json.dumps(task.get('evals') or [], ensure_ascii=False)
    return re.search(r'(?<![\w/])' + re.escape(route) + r'(?![\w/])', text) is not None


def _route(url) -> str:
    from urllib.parse import urlsplit
    return urlsplit(str(url or '')).path


def padding_steps(task: dict, info: list, deltas: list, final=None) -> list[int]:
    """0-based indices of counted golden steps that change nothing a later step or an eval needs. A step is NOT
    padding when any holds: (a) it has a persistent delta (step_deltas) other than a page-read flag, or it sets a
    page-read flag an eval names; (b) it opens a page for the first time in the golden path (the URL after it was not
    shown before it) and that page is read by an eval or worked on (a later step on the same page changes saved
    state or types or picks a value); (c) its typed text or chosen option is a value in a leaf that a later step's
    delta changed (a form field the save step persists); (d) the next counted step's target was not in the page text
    before it (a dialog or menu opener). So a revisit of a page already shown, and a page no eval reads and no step
    works on, is a candidate (padding_findings needs its drop replay to prove it). info[k] is the walk's observation
    before golden step k+1 (url, text); deltas[k] the changed leaf paths after step k+1. A step with no observation is
    never called padding."""
    golden = task.get('golden') or []
    counted = [i for i, s in enumerate(golden) if not (isinstance(s, dict) and any(k in s for k in UNCOUNTED))]
    later_paths = [set() for _ in golden]
    acc: set = set()
    for i in range(len(golden) - 1, -1, -1):
        acc |= set(deltas[i]) if i < len(deltas) and deltas[i] else set()
        later_paths[i] = set(acc)
    leaves = {_path(p): v for p, v in _leaves(final)} if final is not None else {}

    def keeps(k) -> bool:   # step k saves something: a real delta, a page-read flag an eval names, or a typed value
        d = deltas[k] if k < len(deltas) and deltas[k] else []
        s = golden[k] if k < len(golden) else None
        return (any(not p.startswith(VIEW_PREFIX) for p in d)
                or any(_graded_view(task, p[len(VIEW_PREFIX):]) for p in d if p.startswith(VIEW_PREFIX))
                or (isinstance(s, dict) and ('fill' in s or 'select' in s)))

    def worked_on(i, url) -> bool:   # a later step on the page step i opened, before the path leaves it, keeps a value
        k = i + 1
        while k < len(golden) and k < len(info) and str(info[k].get('url') or '') == url:
            if keeps(k):
                return True
            k += 1
        return False
    out = []
    for n, i in enumerate(counted):
        s = golden[i]
        if not (isinstance(s, dict) and i + 1 < len(info) and i < len(deltas)):
            continue
        d = deltas[i] or []
        if any(not p.startswith(VIEW_PREFIX) for p in d) or any(
                _graded_view(task, p[len(VIEW_PREFIX):]) for p in d if p.startswith(VIEW_PREFIX)):
            continue                                                            # (a)
        after = str(info[i + 1].get('url') or '')
        if after != str(info[i].get('url') or '') and all(str(x.get('url') or '') != after for x in info[:i + 1]) \
                and (_graded_view(task, _route(after)) or worked_on(i, after)):
            continue                                                            # (b)
        val = s.get('text') if 'fill' in s else s.get('option') if 'select' in s else None
        if isinstance(val, str) and val.strip() and any(
                _norm(val) in _norm(leaves[p]) for p in later_paths[i] if isinstance(leaves.get(p), str)):
            continue                                                            # (c)
        nxt = golden[counted[n + 1]] if n + 1 < len(counted) else None
        tg = _target(nxt) if nxt is not None else None
        if tg and not _has_word(str(info[i].get('text') or ''), tg):
            continue                                                            # (d)
        out.append(i)
    return out


# the one wording on taking a golden step out, shared by V5, A15 and A11's texts
STEP_REMEDY = ('Grade it in the golden path; take a golden step out only if it saves nothing (A15); never change the app '
               'to clear the RED.')
HELD, KILLED = 'held', 'killed'   # a V5 drop replay that ran: every eval still held, or an eval failed


def padding_findings(task: dict, pads: list[int] | None, drops: dict | None = None) -> list[tuple[str, str]]:
    """A15 rows (verdict, msg). pads are the candidates padding_steps found; drops maps a golden step (0-based) to its
    V5 drop replay's outcome (HELD or KILLED; missing: not run). Rule (c) cannot see a value the app stores as a code
    or reformats, so a candidate is padding only when its drop RAN and every eval still held: 3 or more such steps RED
    (BAR), 1-2 WARN. A candidate whose drop failed an eval is graded, so it is not padding. A candidate whose drop did
    not run is WARN (not proven). None (no golden walk data) WARN."""
    if pads is None:
        return [('WARN', 'padding not checked: the golden replay did not pass, so there is no per-step state to read')]
    golden, drops = task.get('golden') or [], drops or {}

    def said(ix):
        return ', '.join(f'{i + 1} ({step_desc(golden[i])})' for i in ix[:8]) + (' ...' if len(ix) > 8 else '')
    held = [i for i in pads if drops.get(i) == HELD]
    unrun = [i for i in pads if drops.get(i) not in (HELD, KILLED)]
    out = []
    if held:
        out.append(('RED' if len(held) >= 3 else 'WARN', (
            f'{len(held)} golden step(s) change nothing: {said(held)}. Each changes no saved state and no value a '
            'later save keeps, shows no page for the first time that an eval reads or a later step works on (a page '
            'shown again is no new read), and opens nothing the next step uses, and its drop replay ran with every '
            'eval still holding, so an agent that skips it ends the same. Take out a step that shows a page again; '
            'for a first read the recorded decision rests on, keep it and name its fact in a rubric; or let the save '
            'keep the value. '
            f'{STEP_REMEDY}')))
    if unrun:
        out.append(('WARN', (
            f'{len(unrun)} golden step(s) may change nothing: {said(unrun)}, but the drop replay that would prove it '
            'did not run within the variant budget, so this is not proven. Rerun check_tasks for this task (--task); '
            f'nothing to change until a drop replay shows every eval holding without the step. {STEP_REMEDY}')))
    return out


def step_desc(s) -> str:
    a = action_of(s)
    if a is None:
        return 'step'
    v = s.get(a)
    return f'{a} {v!r}' if isinstance(v, str) else a


def check_draft(task) -> list[str]:
    """V17: draft material in a task-schema object (the task, a golden entry, an eval): a todo/hint/trace_step/draft
    key, a placeholder string (TODO, TBD or FIXME, whole or followed by ':'), or a provenance that is not one
    positive step number per step_by_step line. Seed and expected values are not read."""
    if not isinstance(task, dict):
        return []
    out = []

    def obj(o: dict, where: str, skip=()):
        for k, v in o.items():
            if str(k).lower() in DRAFT_KEYS or PLACEHOLDER.match(str(k).strip()):
                out.append(f'{where} has the key "{k}": it is authoring material, not part of the task; finish the '
                           'task and remove it')
            if k in skip or k in NOT_DRAFT_READ:
                continue
            strings(v, f'{where} "{k}"')

    def strings(v, where: str):
        if isinstance(v, str):
            if PLACEHOLDER.match(v.strip()):
                out.append(f'{where} is the placeholder {v.strip()[:40]!r}: write the final text before the task is '
                           'checked or used')
        elif isinstance(v, list):
            for x in v:
                strings(x, where)
        elif isinstance(v, dict):
            for k, x in v.items():
                if k not in NOT_DRAFT_READ:
                    strings(x, where)

    obj(task, 'the task', skip=('golden', 'evals', 'provenance'))
    for i, g in enumerate(task.get('golden') or [], 1):
        if isinstance(g, dict):
            obj(g, f'golden step {i}')
    for i, e in enumerate(task.get('evals') or []):
        if isinstance(e, dict):
            obj(e, f'eval {i}')
    if 'provenance' in task:
        prov, sbs = task['provenance'], task.get('step_by_step')
        ok = (isinstance(prov, list) and isinstance(sbs, list) and sbs and len(prov) == len(sbs)
              and all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in prov))
        if not ok:
            out.append(f'"provenance" must list one recorded step number (a positive whole number) per step_by_step '
                       f'line, with step_by_step non-empty (provenance: {str(prov)[:60]}, step_by_step lines: '
                       f'{len(sbs) if isinstance(sbs, list) else "none"}): fix it, or drop provenance')
    return out


def check_schema(task, stem: str) -> list[str]:
    """V1 REDs (see schema_findings)."""
    return schema_findings(task, stem)[0]


# ---------------------------------------------------------------- V9 free text

def _contains_evals(task: dict) -> list[tuple[str, str]]:
    """(phrase, query) for each jmespath eval that requires a phrase: contains(<query>, '<phrase>') with
    expected_value true, or contains_value."""
    out = []
    for e in task.get('evals') or []:
        if not isinstance(e, dict) or e.get('type') != 'jmespath' or not isinstance(e.get('query'), str):
            continue
        q = e['query']
        if isinstance(e.get('contains_value'), str):
            out.append((e['contains_value'], q))
        if e.get('expected_value') is True:
            out += [(p, q) for p in re.findall(r"contains\s*\(.*?,\s*'((?:[^'\\]|\\.)*)'\s*\)", q)]
            out += [(p, q) for p in re.findall(r'contains\s*\(.*?,\s*`"((?:[^"\\]|\\.)*)"`\s*\)', q)]
    return [(p, q) for p, q in out if p.strip()]


def _field_names(label: str, keys=()) -> set[str]:
    """Names a query may use for a field: its label slugged (fax_number, faxnumber, fax-number) and known state keys."""
    w = _tokens(label)
    return {n for n in ('_'.join(w), ''.join(w), '-'.join(w), *[str(k).lower() for k in keys]) if n}


def _query_mentions(query: str, names: set[str]) -> bool:
    q = query.lower()
    return any(re.search(f'(?<![a-z0-9_-]){re.escape(n)}(?![a-z0-9_-])', q) for n in names)


def check_free_text(task: dict, writes: dict | None = None) -> list[str]:
    """V9: each golden fill of 6+ words is covered by (i) an llm_judge rubric that names the field's label (whole
    words, any case), or (ii) a contains eval whose phrase has 2+ words, is in the fill text and in the goal, and whose
    query names the field (its label slugged, or a state key it writes when `writes` maps the step number to keys).
    Sharing one word is not coverage. WARN."""
    rubrics = [e.get('rubric') for e in task.get('evals') or []
               if isinstance(e, dict) and e.get('type') == 'llm_judge' and isinstance(e.get('rubric'), str)]
    found = _contains_evals(task)
    goal = task.get('goal') or ''
    out = []
    for i, s in enumerate(task.get('golden') or [], 1):
        if not (isinstance(s, dict) and action_of(s) == 'fill' and isinstance(s.get('text'), str)
                and isinstance(s.get('fill'), str)):
            continue
        text, label = s['text'], s['fill']
        if len(text.split()) < FREE_TEXT_WORDS:
            continue
        if any(_has_word(r, label) for r in rubrics):
            continue
        names = _field_names(label, (writes or {}).get(i, ()))
        if any(len(p.split()) >= MIN_PHRASE_WORDS and _has_word(text, p) and _has_word(goal, p)
               and _query_mentions(q, names) for p, q in found):
            continue
        out.append(f'golden step {i} types {len(text.split())} words into "{label}" that nothing checks: add an '
                   f'llm_judge rubric that names "{label}" and what it must state, or a contains(...) eval on that '
                   'field for a phrase of two or more words the goal gives, so a run that types something else ends '
                   'differently')
    return out


# ---------------------------------------------------------------- V13 alignment

def _targets(step) -> list[str]:
    a = action_of(step)
    if a in (None, 'key', 'scroll', 'wait'):
        return []
    out = [step[a]] if isinstance(step.get(a), str) else []
    if a == 'drag' and isinstance(step.get('to'), str):
        out.append(step['to'])
    return [t for t in out if t.strip()]


def check_alignment(task: dict) -> list[str]:
    """V13: every golden target is named in step_by_step (whole words, any case), in order; a line may name several
    targets. WARN."""
    sbs = task.get('step_by_step')
    if not isinstance(sbs, list) or not sbs:
        return ['no step_by_step: write the golden path as numbered lines naming each control it uses, in order, so '
                'a reader can follow and audit it']
    lines = [x for x in sbs if isinstance(x, str)]
    out, at = [], 0
    for i, s in enumerate(task.get('golden') or [], 1):
        for t in _targets(s):
            hit = next((j for j in range(at, len(lines)) if _has_word(lines[j], t)), None)
            if hit is not None:
                at = hit
                continue
            earlier = any(_has_word(ln, t) for ln in lines[:at])
            where = f'only before line {at + 1}' if earlier else 'on no line'
            out.append(f'golden step {i} target "{t}" is named {where} of step_by_step: name each control the golden '
                       'path uses, in the order it uses them, so the written steps and the reference solution agree')
    return out


# ---------------------------------------------------------------- V14 consistency

def _records(x):
    """(record, extra identifiers) for every object below the seed root: list items, and objects held as dict
    values, whose key (e.g. an id the dict is keyed by) counts as an identifier."""
    if isinstance(x, list):
        for v in x:
            if isinstance(v, dict):
                yield (v, ())
            yield from _records(v)
    elif isinstance(x, dict):
        for k, v in x.items():
            if isinstance(v, dict):
                yield (v, (str(k),))
            yield from _records(v)


def _is_ident(k: str) -> bool:
    k = k.lower()
    return k in ('id', 'name', 'title', 'number', 'slug') or k.endswith(('_id', '_name', '_number'))


def _token_re(v: str) -> str:
    return f'(?<![A-Za-z0-9]){re.escape(v)}(?![A-Za-z0-9])'


def _sub(x: list, y: list) -> bool:
    return any(y[i:i + len(x)] == x for i in range(len(y) - len(x) + 1))


def _same(stated: str, actual) -> bool:
    """Equal as whole tokens (case and punctuation ignored): one token run inside the other, or the same characters
    once punctuation is dropped. 100 and 1000 differ."""
    a, b = _tokens(stated), _tokens(actual)
    if not a or not b:
        return True
    return ''.join(a) == ''.join(b) or _sub(a, b) or _sub(b, a)


def _clauses(goal: str) -> list[str]:
    return [c for c in re.split(r';|[.!?](?=\s|$)', goal) if c.strip()]


def check_consistency(task: dict, seed) -> list[str]:
    """V14: a claim '<field>: <value>', '<field> is <value>' or '<field> = <value>' in a clause (the goal split at ;
    and sentence ends) that also names a seeded record (by an id-like value) must agree with that record's field.
    With several records named in one clause, the claim must contradict every one that has the field. WARN."""
    goal = task.get('goal') or ''
    if not isinstance(goal, str) or not goal:
        return []
    recs = []
    for rec, extra in _records(seed):
        idents = [str(v) for k, v in rec.items() if isinstance(k, str) and _is_ident(k)
                  and isinstance(v, (str, int)) and not isinstance(v, bool)] + list(extra)
        idents = [v for v in dict.fromkeys(idents) if len(v.strip()) >= 2]
        if idents:
            recs.append((rec, idents))
    out, seen = [], set()
    for clause in _clauses(goal):
        named = [(rec, next(v for v in ids if re.search(_token_re(v), clause, re.I)))
                 for rec, ids in recs if any(re.search(_token_re(v), clause, re.I) for v in ids)]
        keys = dict.fromkeys(k for rec, _ in named for k, v in rec.items() if isinstance(k, str) and not _is_ident(k)
                             and not isinstance(v, (dict, list, bool)) and v is not None)
        for k in keys:
            label = k.replace('_', ' ')
            m = re.search(_token_re(label) + r'\s*(?::|=|\bis\b)\s*((?:[^,()\n]|(?<=\d),(?=\d))+?)(?=\s+and\b|[()\n]|(?<!\d),|,(?!\d)|$)', clause, re.I)
            if not m:
                continue
            having = [(rec, ident) for rec, ident in named if k in rec]
            if any(_same(m.group(1), rec[k]) for rec, _ in having):
                continue
            rec, ident = having[0]
            if (ident, k) in seen:
                continue
            seen.add((ident, k))
            out.append(f'the goal says {label} "{m.group(1).strip()}" for {ident}, but its seeded record has '
                       f'"{rec[k]}": make the goal and the seed agree, because an agent that trusts the record cannot '
                       'also follow a goal that contradicts it')
    return out


def load_seed(root: Path):
    f = root / 'data' / 'seed.json'
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- running the checks

READ_BLOBS: dict[str, str] = {}   # {task file stem: git blob id of the bytes load_task_files read}


def load_task_files(root: Path, only: list[str] | None) -> list[tuple[str, object, str | None]]:
    """(file stem, parsed task or None, parse error) per clone/tasks/*.json, filtered by --task ids."""
    rows = []
    READ_BLOBS.clear()   # this read's bytes only
    for p in sorted((root / 'clone' / 'tasks').glob('*.json')):
        try:
            data = p.read_bytes()
            READ_BLOBS[p.stem] = blob_hash(data)   # the bytes this check reads, logged for the hooks' freshness
            rows.append((p.stem, json.loads(data.decode()), None))
        except (OSError, ValueError) as e:
            rows.append((p.stem, None, f'{type(e).__name__}: {str(e)[:160]}'))
    if only:
        known = {(t.get('id') if isinstance(t, dict) else None) or s for s, t, _ in rows} | {s for s, _, _ in rows}
        missing = sorted(set(only) - known)
        if missing:
            raise BenchError(f'unknown task id(s): {missing}')
        rows = [r for r in rows if r[0] in only or (isinstance(r[1], dict) and r[1].get('id') in only)]
    return rows


def twin_map(root: Path, rows, seed, starts: dict | None = None) -> dict[str, list[str]]:
    """check_twins over every task file of the project (rows override), each read against its replayed reset state
    (starts), else data/seed.json, else its evals alone."""
    try:
        every = {t['id']: t for _, t, _ in load_task_files(root, None) if isinstance(t, dict) and isinstance(t.get('id'), str)}
    except BenchError:
        every = {}
    every.update({t['id']: t for _, t, _ in rows if isinstance(t, dict) and isinstance(t.get('id'), str)})
    return check_twins(list(every.values()), twin_states(every, seed, starts))


def _seed_of(t) -> int:
    s = t.get('seed', 0) if isinstance(t, dict) else 0
    return s if isinstance(s, int) and not isinstance(s, bool) else 0


def twin_states(every: dict, seed, starts: dict | None) -> dict:
    """task id -> the reset state A13 reads: its own replayed reset state; else one replayed for a task with the same
    seed (reset is a pure function of the seed, so a --task run still reads its twin's record on a data/seed.py build
    with no seed.json); else data/seed.json. A task with none is left out (read from its evals alone)."""
    starts = {k: v for k, v in (starts or {}).items() if v is not None}
    by_seed: dict = {}
    for k, s in starts.items():
        by_seed.setdefault(_seed_of(every.get(k)), s)
    out = {}
    for k, t in every.items():
        s = starts.get(k)
        s = by_seed.get(_seed_of(t)) if s is None else s
        s = seed if s is None else s
        if s is not None:
            out[k] = s
    return out


def twin_rows(twins: dict, ids) -> list[dict]:
    return [{'check': 'A13', 'verdict': 'RED', 'task': t, 'msg': m} for t in ids for m in twins.get(t, [])]


def static_findings(root: Path, rows) -> tuple[list[dict], list[dict]]:
    """Findings {check, verdict, task, msg} for V1, V9, V13, V14, V17, V19, A13, A14, and the tasks fit to replay.
    A13 compares each task with every task file of the project, so a --task run still sees its twin."""
    seed = load_seed(root)
    found, fit = [], []
    flows = recorded_workflows(root)
    recorded = recorded_lengths(root)
    twins = twin_map(root, rows, seed)
    for stem, task, err in rows:
        tid = task.get('id') if isinstance(task, dict) and isinstance(task.get('id'), str) else stem
        if err:
            found.append({'check': 'V1', 'verdict': 'RED', 'task': tid,
                          'msg': f'the task file is not valid JSON ({err}): no check can read it'})
            continue
        v1, v1w = schema_findings(task, stem)
        found += [{'check': 'V1', 'verdict': 'RED', 'task': tid, 'msg': m} for m in v1]
        found += [{'check': 'V1', 'verdict': 'WARN', 'task': tid, 'msg': m} for m in v1w]
        if not isinstance(task, dict):
            continue
        v17 = check_draft(task)
        found += [{'check': 'V17', 'verdict': 'RED', 'task': tid, 'msg': m} for m in v17]
        if not v1 and not v17:
            fit.append(task)
        if v19 := length_finding(task, recorded):
            # always a WARN row: length is advice, never a hold on the build (its first value only says whether
            # recorded work can bring the task into the window)
            found.append({'check': 'V19', 'verdict': 'WARN', 'task': tid, 'msg': v19[1]})
        # no recorded workflow (no goals.json wf-* stub, no brief workflow line: a port or a fixture): nothing to name
        found += [{'check': 'A14', 'verdict': 'RED', 'task': tid, 'msg': m} for m in check_workflow(task, flows or [])
                  if flows]
        found += twin_rows(twins, [tid])
        if seed is None and not twins.get(tid) and isinstance(task.get('workflow'), str) and task['workflow'].strip():
            found.append({'check': 'A13', 'verdict': 'WARN', 'task': tid, 'msg': (
                'twins compared from the evals alone: there is no data/seed.json and no replayed reset state here, so '
                'a value copied from the record (a name, a code) still counts as decided and a true twin can pass. '
                'The full check (without --quick) reads each task against its replayed reset state')})
        found += [{'check': 'V9', 'verdict': 'WARN', 'task': tid, 'msg': m} for m in check_free_text(task)]
        found += [{'check': 'V13', 'verdict': 'WARN', 'task': tid, 'msg': m} for m in check_alignment(task)]
        if seed is None:
            found.append({'check': 'V14', 'verdict': 'WARN', 'task': tid,
                          'msg': 'no readable data/seed.json, so the goal was not compared with the seeded records: '
                                 'keep the seed there so a goal that contradicts its record is caught'})
        else:
            found += [{'check': 'V14', 'verdict': 'WARN', 'task': tid, 'msg': m} for m in check_consistency(task, seed)]
    return found, fit


RULES = 'rules'   # task_rules.py: the task-writing rules, run beside the other task checks


def _strip(tid: str, m: str) -> str:
    return m[len(tid) + 2:] if m.startswith(f'{tid}: ') else m


def rule_findings(root: Path, fit: list[dict], seed, cfg: dict, full: bool, walks: dict | None = None, log=None) -> list[dict]:
    """Findings {check: 'rules', ...} from task_rules: a goal against its own record RED; a typed exact string of 8+
    words an eval reads on that field that neither the goal, the reset state nor a screen holds RED (WARN on a port;
    WARN without the walk's screens); an answer key drawn from another record's data RED. 0.53.2 (RED_RULES_AUDIT):
    detours, dictated text, frame citations and fields the goal never asks for are WARN (the task stays checkable);
    workflow coverage as V15 WARN. walks: the replay's reset state and screens per task; without them
    the goal is read against data/seed.json and a field the goal never asks for is WARN (no screens to excuse a
    value read off the page)."""
    import task_rules as tr
    out = []
    try:
        ported = {t: m[0] for t, m in task_modes(root, cfg if isinstance(cfg, dict) else {}, fit).items()}
    except Exception:  # noqa: BLE001 - no readable task source: every task is the build's own
        ported = {}
    frames = tr.frame_texts(root)
    forms, data, records = (None, tr.data_text(root), tr.data_records(root)) if frames else (None, '', [])  # values as recorded
    walks = walks or {}
    for t in map(dict, fit):   # a copy: the rules annotate the task dicts they read
        tid, w = t['id'], walks.get(t['id']) or {}
        add = lambda v, ms: out.extend({'check': RULES, 'verdict': v, 'task': tid, 'msg': _strip(tid, m)} for m in ms)
        start = w.get('start') if w.get('start') is not None else seed
        gr, gw = tr.goal_contradictions(t, start) if start is not None else ([], [])
        if start is None and log is not None:
            log(f'{tid} goal contradictions: not checked (no reset state and no data/seed.json)')
        dr, dw = tr.goal_detours(t)
        kr, kw = tr.frame_citations(t, frames, forms, data, records)
        add('RED', gr)
        # 0.53.2 (RED_RULES_AUDIT): detours, frame citations, unasked fields and dictated text leave the task checkable
        # or validity gate (dictated text duplicates TL16): advice, never a hold
        # a key drawn from another record's data is a wrong answer key, not a citation gap: still RED (REVIEW_0532 P2-9)
        add('WARN' if ported.get(tid) else 'RED', [m for m in kr if 'wrong record' in m])
        add('WARN', dr + [m for m in kr if 'wrong record' not in m])
        texts = w.get('texts')
        add('WARN', tr.unasked_fields(t, texts))
        add('WARN' if ported.get(tid) else 'RED', tr.hidden_choices(t))   # V1 walks select on a native <select> only
        add('WARN', tr.dictated_text(t))   # free text the goal dictates word for word
        # a long exact string no one shows: RED only with the walk's screens (an app-built string is grounded there)
        add(('WARN' if ported.get(tid) else 'RED') if texts is not None else 'WARN', tr.hidden_text(t, start, texts))
        add('WARN', gw + dw + kw + tr.goal_style(t))
    if full:
        for tid, m in tr.workflow_coverage(root, fit, {t for t, p in ported.items() if p}):
            out.append({'check': 'V15', 'verdict': 'WARN', 'task': tid, 'msg': m})
        for tid, v, m in tr.recorded_work(root, fit, {t for t, p in ported.items() if p}):
            out.append({'check': 'V15', 'verdict': v, 'task': tid, 'msg': m})
    return out


# Advice checks: the task and the app stay sound with them unmet (a workflow field, padding evals, an app that reads a
# reply without checking it). A RED holds DONE and a unit's ship check, so each costs build time.
ADVICE_CHECKS = ('A14', 'A15', 'V18')   # workflow field, padding, fetch-reply robustness
CHECKER_FAULT = 'per-task check returned no task'
ADVICE_ROWS = (('V16', 'not run within'),)   # checker budget only: a V16 row without it means no replay ran, never advice


def advice_row(f: dict) -> bool:
    """True for a RED row whose finding leaves the task checkable (ADVICE_CHECKS, ADVICE_ROWS). A row saying the checker itself
    misbehaved (a per-task check that returned no task) is never advice: nothing was checked."""
    if CHECKER_FAULT in str(f.get('msg', '')):
        return False
    return f.get('verdict') == 'RED' and (f.get('check') in ADVICE_CHECKS or any(
        f.get('check') == c and s in str(f.get('msg', '')) for c, s in ADVICE_ROWS))


def advice_only(findings: list[dict]) -> list[dict]:
    """RED rows of ADVICE_CHECKS as WARN, marked (task_lint marks its own advice rules, task_lint.ADVICE)."""
    out = []
    for f in findings:
        if advice_row(f):
            f = dict(f, verdict='WARN', msg=f"{f.get('msg', '')} (advice: the task stays checkable)")
        out.append(f)
    return out


# checks of the evals themselves, which a proven port keeps as given; V19-A15: a ported task keeps its upstream
# length, steps and set, and names no recorded workflow of this build
PORT_LENIENT = ('V3', 'V4', 'V4c', 'V5', 'V7', 'V8', 'V19', 'A19', 'A20', 'A21', 'A13', 'A14', 'A15', 'TL')


def port_lenient(root: Path, cfg, fit: list[dict], rows: list[dict]) -> list[dict]:
    """A proven port keeps its upstream evals byte for byte, so a replay finding about those evals is WARN there (it
    is reported, but nothing in the build can fix it); V2, V10, V11 and V16 stay RED: they are about the app."""
    try:
        ported = {t for t, m in task_modes(root, cfg if isinstance(cfg, dict) else {}, fit).items() if m[0]}
    except Exception:  # noqa: BLE001 - no readable task source: no task is a proven port
        ported = set()
    return [dict(r, verdict='WARN', msg=r['msg'] + ' (proven port: its evals stay as given)')
            if r['verdict'] == 'RED' and r['task'] in ported and r['check'] in PORT_LENIENT else r for r in rows]


def _reuse(root: Path, a, base_url: str, build_line: str):
    """(key, same_run module) for the same-files reuse; (None, None) when the helper is not found. The key holds the
    task ids, the server's URL, the build line it reports and the checker's own code."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'clone-from-videos' / 'scripts'))
        import same_run  # noqa: PLC0415
    except ImportError:
        return None, None
    code = [Path(__file__).with_name(n) for n in ('check_tasks.py', 'task_rules.py', 'bench_common.py', 'walk_golden.py', 'task_lint.py',
                                                  'agent_view.py', 'milestones.py', 'port_lease.py')]
    code.append(Path(__file__).resolve().parents[3] / 'hooks' / 'worklist.py')   # A14's recorded workflows
    return same_run.key(root, 'check_tasks', sorted(a.task or ['<all>']) + [base_url, build_line,
                                                                         f'quick {a.quick}']
                        + (['ship'] if getattr(a, 'ship', False) else []), code), same_run


_ROW = re.compile(r'^(V\d+c?|A\d+)\s+(RED|WARN|GREEN)\s+(\S+?):\s*(.*)$', re.S)


def parse_row(r) -> dict:
    """A dynamic row as {check, verdict, task, msg}. Accepts the dict shape (no task key = environment-wide) or the
    string 'V4 RED task-id: msg'. Anything else is a RED row under check 'V?'."""
    if isinstance(r, dict) and isinstance(r.get('check'), str) and r['check'] and r.get('verdict') in VERDICTS:
        t = r.get('task')
        return {'check': r['check'], 'verdict': r['verdict'], 'task': t if t in ENV_WIDE else str(t),
                'msg': str(r.get('msg') or '')}
    m = _ROW.match(str(r).strip()) if isinstance(r, str) else None
    if m:
        return {'check': m.group(1), 'verdict': m.group(2), 'task': m.group(3), 'msg': m.group(4)}
    return {'check': 'V?', 'verdict': 'RED', 'task': '*',
            'msg': f'walk_golden returned a row check_tasks cannot read ({str(r)[:160]!r}); see NOTES "U3b contract"'}


DYN_LIST = 'V3, V4, V4c, V5, V7, V8, V10, V11, V12, V16 and A15'


# V5's remedy is to grade the step, never to stop the app doing what the recording shows
V5_REMEDY = ' Add an eval that reads the state this step saves. ' + STEP_REMEDY
VIEW_MARK = 'only records a page read'   # walk_golden.VIEW_ONLY_FIX: an app fix, so no "never change the app" remedy
_V5_STEP = re.compile(r'^golden step (\d+) .*? left out\b')


def _drop_outcome(j, full) -> str | None:
    """HELD or KILLED for a V5 drop job that ran; None when it was skipped (budget) or could not run."""
    if getattr(j, 'skipped', False) or getattr(j, 'error', None) or not getattr(j, 'res', None) or j.ev is None:
        return None
    try:
        return HELD if full(j.ev) else KILLED
    except Exception:  # noqa: BLE001 - an eval result this cannot read proves nothing
        return None


def drop_outcomes(rows: list[dict], jobs: list) -> dict:
    """{task id: {golden step (0-based): HELD | KILLED}} from the V5 drop replays: the jobs the hook recorded (exact),
    and a V5 RED row naming "golden step N ... left out" (its drop ran and every eval held) where no job says more."""
    out: dict = {}
    full = None
    try:
        import walk_golden  # noqa: PLC0415
        full = walk_golden._full
    except (ImportError, AttributeError):
        pass
    for j in jobs if full else []:
        d, tid = getattr(j, 'drop', None), (getattr(j, 'task', None) or {}).get('id')
        got = _drop_outcome(j, full) if isinstance(d, int) else None
        if got is not None:
            out.setdefault(tid, {})[d] = got
    for r in rows:
        m = _V5_STEP.match(r['msg']) if r['check'] == 'V5' and r['verdict'] == 'RED' else None
        if m:
            out.setdefault(r['task'], {}).setdefault(int(m.group(1)) - 1, HELD)
    return out


def _padding_hook(walk_golden, store: dict, jobs: list | None = None):
    """Wrap walk_golden._variants_for for one check run (A15, A6): it is called once per task whose golden replay
    passed, with the walk's per-step observations and deltas. Records the task's padding steps in store and moves
    their V5 drop variants to priority 0, so they run first inside the variant budget. With `jobs`, walk_golden._Job
    is wrapped too, so every V5 replay job is kept there and its drop result read after the run (drop_outcomes).
    Returns the restore function. walk_golden.py is not edited: the wrap falls back to the original call if its
    arguments ever change."""
    orig = getattr(walk_golden, '_variants_for', None)
    if orig is None:
        return lambda: None
    sig = inspect.signature(orig)
    orig_job = getattr(walk_golden, '_Job', None)
    if jobs is not None and isinstance(orig_job, type):
        class _Kept(orig_job):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                if getattr(self, 'check', None) == 'V5':
                    jobs.append(self)
        walk_golden._Job = _Kept

    def wrapped(*a, **kw):
        out = orig(*a, **kw)
        try:
            b = sig.bind(*a, **kw).arguments
            task = b['task']
            pads = padding_steps(task, b['info'] or [], b['deltas'] or [], b.get('final'))
            store[task['id']] = pads
            for v in out:
                if v.get('kind') == 'drop' and v.get('drop') in pads:
                    v['prio'] = 0
        except Exception:  # noqa: BLE001 - never break the replay checks for the padding count
            pass
        return out
    walk_golden._variants_for = wrapped

    def restore():
        walk_golden._variants_for = orig
        if jobs is not None and isinstance(orig_job, type):
            walk_golden._Job = orig_job
    return restore


def dynamic_findings(root: Path, tasks: list[dict], log, extra: dict) -> tuple[list[dict], bool]:
    """Rows from walk_golden.check_counterexamples; (rows, ran). Not implemented, a crash, SystemExit or a return
    that is not a list is one RED row: a full check whose replays did not run is incomplete. A15 padding rows come
    from the same run (see _padding_hook); a V5 RED carries V5_REMEDY."""
    def red(msg):
        return [{'check': 'replay', 'verdict': 'RED', 'task': '*', 'msg': msg}], False
    pads: dict = {}
    jobs: list = []
    restore = lambda: None  # noqa: E731
    try:
        import walk_golden
        fn = walk_golden.check_counterexamples
        params = inspect.signature(fn).parameters
        kw = {k: v for k, v in extra.items() if k in params and v is not None}
        restore = _padding_hook(walk_golden, pads, jobs)
        try:
            raw = fn(root, tasks, log, **kw)
        finally:
            restore()
    except NotImplementedError:
        return red(f'dynamic checks not run: the full task check is incomplete (walk_golden.check_counterexamples is '
                   f'not implemented, so {DYN_LIST} did not run); --quick runs the static checks alone')
    except BenchError as e:
        return red(f'dynamic checks not run: {e}')
    except (Exception, SystemExit) as e:  # nothing was replayed; never pass it silently
        return red(f'dynamic checks crashed ({type(e).__name__}: {str(e)[:200]}): {DYN_LIST} did not run')
    if not isinstance(raw, (list, tuple)):
        return red(f'walk_golden returned {type(raw).__name__}, not a list of rows: the replay results cannot be '
                   'read, so they are not passed')
    rows = []
    for r in raw:
        p = parse_row(r)
        if p['task'] in ENV_WIDE and p['check'] not in ENV_CHECKS + ('V?',) and p['verdict'] != 'RED':
            p = {'check': p['check'], 'verdict': 'RED', 'task': '*',
                 'msg': f'per-task check returned no task (row {str(r)[:120]!r}): {p["check"]} holds or fails per '
                        'task, so each task needs its own row'}
        if p['check'] == 'V5' and p['verdict'] == 'RED' and V5_REMEDY not in p['msg'] and VIEW_MARK not in p['msg']:
            p['msg'] += V5_REMEDY
        rows.append(p)
    own = {r['task'] for r in rows if r['check'] == 'A15'}   # a walk that reports A15 itself is taken as given
    drops = drop_outcomes(rows, jobs)
    for t in tasks:
        if t['id'] in own:
            continue
        got = padding_findings(t, pads.get(t['id']), drops.get(t['id']))
        rows += [{'check': 'A15', 'verdict': v, 'task': t['id'], 'msg': m} for v, m in got]
        if t['id'] in pads and not got:
            rows.append({'check': 'A15', 'verdict': 'GREEN', 'task': t['id'], 'msg': (
                'every counted golden step changes something, or its drop replay fails an eval')})
    covered = {(r['check'], r['task']) for r in rows}
    env_wide = {r['check'] for r in rows if r['task'] in ENV_WIDE and r['check'] in ENV_CHECKS}
    for c in DYNAMIC:
        if c in env_wide:
            continue
        for t in tasks:
            if (c, t['id']) not in covered:
                rows.append({'check': c, 'verdict': 'WARN', 'task': t['id'],
                             'msg': 'not run: the replay check reported no result for this task, so it is not passed'})
    return rows, True


# the --ship log's marker line, logged right after the header; worklist.full_check_logs and build_hold._task_logs skip
# a log that carries it (a ship check is no full task check, and no replay proof for the hooks)
SHIP_MARK = 'ship check (--ship): static checks, task_lint and one golden replay (V2) on one server; not the full task check'


def ship_findings(root: Path, tasks: list[dict], log, base_url: str | None, served: dict) -> list[dict]:
    """--ship: one golden replay (V2) per task on ONE server, no variants, no second walk. The base server when it
    serves HEAD, else one server started from the working tree. A replay that cannot run is a V2 RED (never a pass)."""
    try:
        import walk_golden as wg
        cfg = wg.load_config(root)
        cfg['_root'] = str(root)
        if base_url:
            cfg['base_url'] = base_url
        own: list = []
        stale = wg._stale_base(root, cfg)
        if stale:
            log(f'ship replay server: {stale}; replaying on one server started from the working tree')
            urls, own, why, _ = wg._spawn_servers(root, cfg, 1, log, sha=(wg._git_lines(root, 'rev-parse', 'HEAD') or [''])[0] or None)
            if not urls:
                return [{'check': 'V2', 'verdict': 'RED', 'task': t['id'], 'msg': f'{wg.V2_INFRA}: {stale}, and no server could start from the working tree ({why}); restart the server on HEAD'} for t in tasks]
            cfg['base_url'] = urls[0]
        served.update(urls=[cfg['base_url']], working_tree=bool(own) or not stale)
        rows: list[dict] = []
        pw = browser = None
        try:
            env = wg.Env(cfg['base_url'])
            pw, browser = wg.open_browser()
            for t in tasks:
                if not wg._jm(t):
                    rows.append({'check': 'V2', 'verdict': 'RED', 'task': t['id'], 'msg': f'the task {wg.NO_JMESPATH}'})
                    continue
                try:
                    res, ev = wg.run_walk(browser, cfg, env, t, t.get('golden') or [])
                except Exception as e:  # noqa: BLE001 - a walk that crashed proves nothing
                    rows.append({'check': 'V2', 'verdict': 'RED', 'task': t['id'], 'msg': f'{wg.V2_INFRA} ({type(e).__name__}: {str(e)[:160]}): run the ship check again'})
                    continue
                rows += [{'check': 'V2', 'verdict': 'WARN', 'task': t['id'], 'msg': w} for w in res.get('warns') or []]
                if res.get('ok') and wg._full(ev):
                    rows.append({'check': 'V2', 'verdict': 'GREEN', 'task': t['id'], 'msg': 'golden replay passes every eval'})
                else:
                    why = res['failures'][:1] if not res.get('ok') else [r['desc'] for r in ev['evals'] if r['ok'] is False][:3]
                    rows.append({'check': 'V2', 'verdict': 'RED', 'task': t['id'], 'msg': f'{wg.V2_FAILS} ({why}): fix the app or the golden path'})
        finally:
            if browser is not None:
                browser.close()
            if pw is not None:
                pw.stop()
            wg._stop_servers(own)
        return rows
    except (Exception, SystemExit) as e:  # noqa: BLE001 - nothing replayed: never pass it silently
        return [{'check': 'V2', 'verdict': 'RED', 'task': t['id'], 'msg': f'{V2_SHIP_CRASH} ({type(e).__name__}: {str(e)[:200]})'} for t in tasks]


V2_SHIP_CRASH = 'the ship check could not replay the golden path'


def lint_findings(root: Path, ids: list[str]) -> list[dict]:
    """task_lint's rules for the named tasks (copies judged against the whole set), as check 'TL' rows."""
    import task_lint
    res = task_lint.lint(task_lint.load(root / 'clone' / 'tasks'))
    return [{'check': 'TL', 'verdict': v, 'task': t, 'msg': f'{r} {m}'} for t in ids for r, v, m in res.get(t, [])
            if v != 'GREEN'] + [{'check': 'TL', 'verdict': 'GREEN', 'task': t, 'msg': 'task_lint GREEN'}
                                for t in ids if t in res and not any(v != 'GREEN' for _, v, _ in res[t])]


def summarize(findings: list[dict], ids: list[str], checks: list[str]) -> list[str]:
    """One line per check: units RED / WARN / GREEN (worst verdict per task; an environment-wide row is one unit and,
    for V10 and V11, stands for every task)."""
    lines = []
    # a task whose replays were skipped (its V1/V17 REDs) has no replay result; counting it GREEN read as
    # "passed" to the builder (a summary showed V3 to V12 GREEN for tasks no replay had run on)
    skipped = {f['task'] for f in findings if f['check'] == 'replay' and str(f.get('msg', '')).startswith(SKIP_MSG)}
    for c in checks:
        rows = [f for f in findings if f['check'] == c]
        units = {}
        for f in rows:
            u = f['task'] if f['task'] not in ENV_WIDE else '*'
            units[u] = min(units.get(u, 'GREEN'), f['verdict'], key=VERDICTS.index)
        if not (c in ENV_CHECKS and '*' in units):
            for t in ids:
                units.setdefault(t, 'SKIP' if c in DYNAMIC and t in skipped else 'GREEN')
        n = {v: sum(1 for x in units.values() if x == v) for v in VERDICTS + ('SKIP',)}
        lines.append(f'{c} {NAMES.get(c, c)}: {n["RED"]} RED, {n["WARN"]} WARN, {n["GREEN"]} GREEN'
                     + (f', {n["SKIP"]} SKIP (not run: fix the REDs that stop its replays)' if n['SKIP'] else ''))
    return lines


def _line(f: dict) -> str:
    """'<task> <check>: <msg>'; a RED row of a classed check ends with its class (RED_CLASS), so the line keeps the
    shape the park reader matches (build_hold PARK_RE: '^RED <task> V2: <msg>')."""
    task = '*' if f['task'] in ENV_WIDE else f['task']
    c = red_class(f['check'], f['msg']) if f.get('verdict') == 'RED' else None
    return f'{task} {f["check"]}: {f["msg"]}' + (f' [{CLASS_NOTE[c]}]' if c else '')


def tested_build(root: Path, base: str | None, ran: bool, served: dict, start=None) -> str:
    """The log's build line: `build: <HEAD>` (bench_common.tree_build_note) when every replay ran on a server serving
    the working tree (walk_golden's served['working_tree']), whatever the base server serves; else the base server's
    line. build_hold._task_fresh reads it (bench_common.clean_build), so a stale base server no longer keeps every task
    check stale. `start` is build_snapshot before the replays: a commit or app edit during the check never earns
    the later commit a clean line."""
    tree = tree_build_note(root, start) if ran and served.get('working_tree') is True else None
    return tree or base_line(root, base)


def base_line(root: Path, base: str | None) -> str:
    """build_note for the base server, or the WARN line when none answers."""
    if not base:
        return 'WARN build: no base_url in clone/config.json and no --base-url, so this log names no build'
    try:
        return build_note(root, Env(base, timeout=3).health())
    except BenchError as e:
        return f'WARN build: no server answered at {base} ({str(e)[:120]}), so this log names no build'


def one_build_resets(rows: list[dict], served: dict, line: str) -> list[dict]:
    """A V11 "reset after a replay differs from a fresh reset" RED compares two servers' resets. It speaks for the
    task only when both served one build: the walker says every replay and reset ran on the working tree, or the base
    server is that tree (a clean build line). Otherwise it is BAR (TWO_BUILDS), never VALIDITY: it parks no task."""
    if served.get('working_tree') is True or clean_build(line):
        return rows
    return [{**r, 'msg': r['msg'] + TWO_BUILDS} if (r.get('check') == 'V11' and r.get('verdict') == 'RED'
                                                     and 'differs from a fresh reset' in str(r.get('msg'))) else r
            for r in rows]


def app_wide_unread(root: Path) -> set:
    """For a --task run: the unread reply lines the newest full check over every task file reported as its '*' V18
    row (build_hold.app_wide_unread), so this run reports them as that row and not as the task's own fault."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'hooks'))
    try:
        import build_hold  # noqa: PLC0415
    except ImportError:
        return set()
    ids = [(t.get('id') if isinstance(t, dict) and isinstance(t.get('id'), str) else s) for s, t, _ in
           load_task_files(root, None)]
    return build_hold.app_wide_unread(root, ids)


def holder_result(root: Path, rows, since: float) -> tuple[int, list[str], str] | None:
    """(rc, lines, log name) of a full task check that ended while this one waited for the lock, when it covered every
    task here and its result still holds for each (build_hold._task_fresh: a clean build whose shipped files are the
    tree's now, started after the task file's last change), else None."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'hooks'))
    try:
        import build_hold  # noqa: PLC0415
    except ImportError:
        return None
    ids = {(t.get('id') if isinstance(t, dict) and isinstance(t.get('id'), str) else s) for s, t, _ in rows}
    for _, p, text, got in build_hold._task_logs(root):
        try:
            if p.stat().st_mtime < since:
                continue
        except OSError:
            continue
        res = re.search(r'(?m)^RESULT: (\w+)', text)
        if not res or got is None or ids - set(got) or any(
                build_hold._task_fresh(root, text, root / 'clone' / 'tasks' / f'{s}.json') for s, _, _ in rows):
            continue
        return (0 if res.group(1) == 'GREEN' else 1), text.rstrip('\n').splitlines(), p.name
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--task', nargs='+', help='task id(s); default all')
    ap.add_argument('--quick', action='store_true', help='static checks only (no replays), for in-build loops')
    ap.add_argument('--ship', action='store_true', help='per-task ship check: static checks, task_lint and one golden '
                    'replay (V2) on one server; fast, foreground-safe, never the full task check')
    # Old name callers may pass for the quick run; it maps onto --quick.
    ap.add_argument('--no-replays', dest='quick', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--base-url', help='server to replay against (default: clone/config.json base_url)')
    ap.add_argument('--again', action='store_true', help='run even when the files, server and build match the last run')
    a = ap.parse_args(argv)
    if a.ship and a.quick:
        ap.error('--ship and --quick are different runs: pick one')
    try:
        root = find_root()
        rows = load_task_files(root, a.task)
    except BenchError as e:
        die(str(e))
    if not a.task and not a.quick and not a.ship:   # full checks run one at a time; the per-task and --quick runs never wait
        since = time.time()
        if full_check_lock(root, 'check_tasks') and not a.again and (got := holder_result(root, rows, since)):
            print('\n'.join(got[1]))   # the check it waited for tested this build: its result
            print(f'same build: the full task check that held the lock ({got[2]}) tested this build and every task, '
                  'so it was not run again; run with --again to replay anyway')
            return got[0]
    try:
        cfg = json.loads((root / 'clone' / 'config.json').read_text())
    except (OSError, ValueError):
        cfg = {}
    base = a.base_url or (cfg.get('base_url') if isinstance(cfg, dict) else None)
    build_line = None
    if base:
        try:
            build_line = build_note(root, Env(base, timeout=3).health())
        except BenchError:
            build_line = None
    k, same_run = _reuse(root, a, base, build_line) if build_line else (None, None)
    if same_run and not a.again and (d := same_run.load(root, 'check_tasks', k)):
        # the same files (notes aside), server and build line: the last run's lines verbatim, RESULT line included
        lines = list(d['lines'])
        print('\n'.join(lines))
        print(same_run.note('check_tasks', d))
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        try:
            (root / 'clone' / 'evidence' / f'check_tasks-{stamp}-{os.getpid()}.log').write_text('\n'.join(lines) + '\n')
        except OSError:
            pass
        return int(d['rc'])
    log = Log(root, 'check_tasks')
    log(f'check_tasks: {len(rows)} task(s)')
    if a.ship:
        log(SHIP_MARK)
    started = int(_dt.datetime.now().timestamp())
    findings, fit = static_findings(root, rows)
    findings = port_lenient(root, cfg, fit, findings)   # a proven port keeps its upstream length (V19 WARN there)
    ids = [(t.get('id') if isinstance(t, dict) and isinstance(t.get('id'), str) else s) for s, t, _ in rows]
    # a --task run that names every task is read as the full check (worklist counts its tasks), so it runs V15 too
    # (counted from the files, not load_task_files: a second read would reset READ_BLOBS to every task's bytes)
    whole = not a.task or len(rows) >= len(list((root / 'clone' / 'tasks').glob('*.json')))
    checks = list(STATIC) + ([RULES, 'V15'] if whole else [RULES])
    ran = False
    walks: dict = {}
    served: dict = {}
    start = build_snapshot(root)   # HEAD and the app diff the replays begin on
    # task_lint (answer or options in the goal, a walk-through goal, an unchecked removal, view share, copies) runs in
    # the ship and the full check (not --quick, the static-only probe): its REDs are BAR rows, so the full check's
    # "no task RED" covers them; its length line is a WARN
    live = {t['id'] for t in fit}
    if not a.quick:
        findings += port_lenient(root, cfg, fit, lint_findings(root, [i for i in ids if i in live]))
        checks += ['TL']
    if a.ship:
        findings += ship_findings(root, fit, log, base, served)
        checks += ['V2']
    elif not a.quick:
        dyn, ran = dynamic_findings(root, fit, log, {'base_url': base, 'walks': walks, 'served': served,
                                                     'app_wide': app_wide_unread(root) if a.task else None})
        dyn = one_build_resets(dyn, served, base_line(root, base))
        skipped = [i for i in ids if i not in {t['id'] for t in fit}]
        for i in skipped if ran else []:
            dyn.append({'check': 'replay', 'verdict': 'WARN', 'task': i,
                        'msg': SKIP_MSG + ' until its V1 schema and V17 draft REDs are fixed'})
        findings += port_lenient(root, cfg, fit, dyn)
        starts = {k: w['start'] for k, w in walks.items() if isinstance(w, dict) and w.get('start') is not None}
        if starts:   # A13 again, each task read against its replayed reset state (what "copied from the record" means)
            findings = [f for f in findings if f['check'] != 'A13'] + port_lenient(
                root, cfg, fit, twin_rows(twin_map(root, rows, load_seed(root), starts), ids))
        if ran:
            checks += sorted({f['check'] for f in dyn if f['check'] != 'replay'} | set(DYNAMIC),
                             key=lambda c: ORDER.index(c) if c in ORDER else len(ORDER))
    findings += rule_findings(root, fit, load_seed(root), cfg, full=whole, walks=walks, log=log)
    if ran:   # V19 on a task whose golden replays is advice that leaves it as it is (length_after_replay)
        findings = length_after_replay(findings, fit, recorded_lengths(root), passed_replay(findings))
    findings = advice_only(findings)
    for line in summarize(findings, ids, sorted(checks, key=lambda c: ORDER.index(c) if c in ORDER else len(ORDER))):
        log(line)
    log(tested_build(root, base, ran, served, start))
    if a.quick:
        log(f'replays: skipped (--no-replays / --quick): static checks {", ".join(STATIC)} (and V15 on the full set) only; '
            'A15 padding needs the golden replay')
    for f in findings:
        if f['verdict'] == 'WARN':
            log(f'WARN {_line(f)}')
    red = [_line(f) for f in findings if f['verdict'] == 'RED']
    nwarn = sum(1 for f in findings if f['verdict'] == 'WARN')
    # in the log file only (stdout keeps its order): the hooks move a RED task out only if its file is older
    log.lines.append(f'check_tasks started {started}')
    log.lines.append('check_tasks ids: ' + ' '.join(str(i) for i in ids))   # which tasks this check covers
    log.lines.append('check_tasks blobs: ' + ' '.join(f'{s}={READ_BLOBS[s]}' for s, _, _ in rows if s in READ_BLOBS))
    rc = log.finish(red, f'{len(rows)} task(s); {len(checks)} check(s); {nwarn} WARN')
    if same_run:
        same_run.save(root, 'check_tasks', k, rc, log.lines)
    import task_rules
    note = task_rules.repeat_note(root, red)
    if note:
        print(note)
    return rc


if __name__ == '__main__':
    try:   # a killed check stops the replay servers it started (installed for the script only, not for importers)
        import walk_golden
        walk_golden.stop_on_signal()
    except (ImportError, AttributeError):
        pass
    sys.exit(main())
