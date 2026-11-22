"""names: the controls and fields a live screen offers, by the exact name a golden step must use.

usage: python3 names.py [--base-url URL] [--route /path] [--task ID --upto N] [--name TEXT] [--json]
  --route /path      open this page (default: /) after a reset with seed 0
  --task ID --upto N reset as task ID does, open its start page and replay its first N golden steps (the walker's
                     replay), then list the page those steps reach
  --name TEXT        also say whether a step can name TEXT here (with --task: default, the name golden step N+1 uses);
                     when it cannot and the page shows the same words in another order, case or punctuation (a person
                     drawn "Family, Given" for "Given Family"), the line gives the page's text to copy
Each row is one name the episode runner's scripted golden (run_episode.step_locators: by role and exact accessible
name, then by exact label, then by exact visible text) finds on the page, with the step to write ("click", "fill" or
"select"), how it is found, how many visible elements share it (more than one needs "nth"), and whether the golden
walker (walk_golden.resolve) resolves the same step. A name is usable only when both find it: copy a golden step's
name from the usable rows, character for character. A recording's frames show the text a person reads, and a glyph
drawn before a link or a required marker or colon on a label is part of the name the page gives. A control whose
aria-label differs from its visible text, so that the walker does not find it by either, is listed under "not usable"
with both names: the fix is in the app (remove the aria-label, or make it equal the visible text), and the step then
names the visible text, never the aria-label.
GREEN: the page was read (the rows follow). RED: the server, the reset or the replay failed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import walk_golden as wg  # noqa: E402
from bench_common import DEFAULTS, BenchError, Env, die, find_root, load_config, load_tasks, task_clock  # noqa: E402
from run_episode import step_locators  # noqa: E402

_TEXTS = wg.PAGE_TEXTS   # every short text a visible element could be found by (a superset)

# what the matched element is: its tag, whether it takes typed text (as walk_golden._TAKES and its range/colour fill
# read it), whether it or its nearest interactive ancestor acts on a click, and its visible text (or its <label>'s)
_KIND = r"""(e) => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const box = ['checkbox', 'radio', 'file', 'button', 'submit', 'reset', 'image', 'hidden'];
  const text = e.tagName === 'TEXTAREA' || e.isContentEditable || (e.tagName === 'INPUT' && !box.includes((e.type || '').toLowerCase()));
  const acts = !!e.closest('button, a[href], input, select, textarea, summary, label, [tabindex]:not([tabindex^="-"]), [onclick], [role=button], [role=link], [role=tab], [role=menuitem], [role=option], [role=checkbox], [role=radio], [role=switch]')
    || getComputedStyle(e).cursor === 'pointer';
  const shown = ['INPUT', 'SELECT', 'TEXTAREA'].includes(e.tagName) ? norm([...(e.labels || [])].map((l) => l.innerText).join(' ')) : norm(e.innerText);
  return [e.tagName, text, acts, shown];
}"""


def _resolved(page, step: dict) -> tuple[str, list] | None:
    """(how, visible matches) for the first lookup of the episode runner that finds the step's name, else None."""
    for how, loc in step_locators(page, step):
        vis = [loc.nth(k) for k in range(loc.count()) if loc.nth(k).is_visible()]
        if vis:
            return how, vis
    return None


def list_names(page) -> list[dict]:
    """One row per (step, name) the episode runner resolves on this page, in the page's text order. `usable`: the
    walker resolves the same step too. `visible`: the element's own visible text (or label) when its accessible name
    differs from it and the walker rejects the step (an aria-label override)."""
    rows = []
    for name in page.locator('body *').evaluate_all(_TEXTS):
        for verb in ('click', 'fill'):
            got = _resolved(page, {verb: name})
            if got is None:
                continue
            how, vis = got
            tag, typed, acts, shown = vis[0].evaluate(_KIND)
            if verb == 'fill':
                if tag == 'SELECT':
                    verb = 'select'
                elif not typed:
                    continue   # a field lookup that lands on a checkbox or a button: the click row names it
            elif how == 'text' and not acts:
                continue       # plain text: the getter finds it, but nothing on the page acts on a click there
            step = {verb: name}
            if verb == 'select':
                step['option'] = ''
            loc, why = wg.resolve(page, step)
            row = {'step': verb, 'name': name, 'by': how, 'matches': len(vis), 'usable': loc is not None,
                   'walker': 'ok' if loc is not None else why}
            if loc is None and how != 'text' and shown and shown != name:
                row['visible'] = shown
                row['usable'] = False
                row['walker'] = (f'its accessible name differs from its visible text {shown!r} (an aria-label '
                                 'override): remove the aria-label or make it equal the visible text, then name the '
                                 'visible text')
            rows.append(row)
    return rows


def name_check(name: str, rows: list[dict], texts) -> str:
    """One line on whether a golden step can name `name` on this page, with the page's own text for the same words
    when it cannot."""
    if any(r['usable'] and r['name'] == ' '.join(name.split()) for r in rows):
        return f'name {json.dumps(name, ensure_ascii=False)}: usable here'
    line = f'name {json.dumps(name, ensure_ascii=False)}: not a usable name here'
    twin = wg.word_twin(name, texts)
    return line + (wg.twin_hint(twin) if twin else '')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--base-url')
    ap.add_argument('--route', default='/')
    ap.add_argument('--task')
    ap.add_argument('--upto', type=int, default=0, help='replay this many of the task\'s golden steps first')
    ap.add_argument('--name', help='say whether a step can name this text here')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    try:
        root = find_root() if (a.task or not a.base_url) else None
        cfg = load_config(root) if root else {**DEFAULTS, 'base_url': a.base_url}
        if root:
            cfg['_root'] = str(root)
        if a.base_url:
            cfg['base_url'] = a.base_url
        env = Env(cfg['base_url'])
        env.health()
        task = load_tasks(root, [a.task])[0] if a.task else None
    except (BenchError, IndexError) as e:
        die(str(e) or f'no task {a.task}')
    pw, browser = wg.open_browser()
    page = wg.new_page(browser, cfg)
    try:
        if task:
            res = wg.walk(page, cfg, env, task, list(task.get('golden') or [])[:a.upto])
            if not res['ok']:
                print(f'RED names: the replay of the first {a.upto} golden steps failed: {res["failures"][0]}')
                return 1
        else:
            env.start(0, None, task_clock(cfg))
            wg.open_path(page, cfg, a.route)
        rows = list_names(page)
        where = page.url
        name = a.name
        if name is None and task and a.upto < len(task.get('golden') or []):
            nxt = task['golden'][a.upto]
            name = wg._step_target(nxt)[0] if any(k in nxt for k in ('click', 'fill', 'select', 'hover', 'drag')) else None
        check = name_check(name, rows, page.locator('body *').evaluate_all(_TEXTS)) if name else None
    finally:
        page.context.close()
        browser.close()
        pw.stop()
    if a.json:
        print(json.dumps({'url': where, 'names': rows, **({'check': check} if check else {})}, ensure_ascii=False,
                         indent=1))
        return 0
    ok = [r for r in rows if r['usable']]
    print(f'GREEN names: {len(ok)} name(s) a golden step can use at {where}')
    for r in ok:
        flag = '' if r['matches'] == 1 else f'  ({r["matches"]} visible matches: needs "nth")'
        print(f'  {r["step"]:<6} {json.dumps(r["name"], ensure_ascii=False)}  [{r["by"]}]{flag}')
    bad = [r for r in rows if not r['usable']]
    if bad:
        print(f'not usable: {len(bad)} name(s) the agents\' harness finds but the golden walker does not; fix the app '
              'or pick another name')
        for r in bad:
            print(f'  {r["step"]:<6} {json.dumps(r["name"], ensure_ascii=False)}  [{r["by"]}]  {r["walker"][:200]}')
    if check:
        print(check)
    return 0


if __name__ == '__main__':
    sys.exit(main())
