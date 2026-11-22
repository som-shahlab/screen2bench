#!/usr/bin/env python3
"""The task inventory: the section `## Task inventory` of STATUS.md, which the lead writes from the recordings.

One item per distinct decision a recorded workflow can end in: each option of a decision control on the recorded path
(an option list open in a frame, a status or disposition the recorded save writes), and each kind of record a
recorded list holds whose work makes the agent choose another value (not one copied off the record), naming the frame that shows it and
the seeded record whose data leads to it (a recorded row, or one the build adds to the seed with data of the kinds
the recordings show). An item whose text says `none:` (or `n/a:`, `no task:`) after the option's
name keeps the option listed with no task only when it says why in one of the screen terms below (NONE_ASK); any
other reason, one about what the seed holds included, still asks for a task: the build writes the seed, and a record it
adds with data of the kinds the recordings show is test data, not invented content.

Read leniently, as a model writes it: any heading level, a bold or numbered heading ("## 7. Task inventory"), items as
`-`, `*`, `+` or numbered lines, or table rows; indented sub-items and sub-headings of a deeper level stay inside the
section and are not items. The last count the hooks read is kept in clone/private/inventory.json, so a STATUS.md rewritten
without the section (at DONE) keeps the count the build already set.

usage: inventory.py <project>   prints the items and the count of task items
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HEAD = re.compile(r"^\s*(#{1,6})?\s*(?:\*\*|__)?\s*(?:\d+[.)]\s*)?task inventor(?:y|ies)\b", re.I)
ANY_HEAD = re.compile(r"^(#{1,6})\s")
ITEM = re.compile(r"^([-*+]|\d+[.)])\s+\S")
ROW = re.compile(r"^\|(.+)\|\s*$")
SEP = re.compile(r"^\|[\s:|-]+\|\s*$")
NONE = re.compile(r"(?:^|[:(—–|-]\s*)[*_]*\s*(?:none|n/?a|no task)\b[*_]*\s*(?:[:(—–-]|$)", re.I)
# why an option gets no task: a fact of the recorded screens, named by one of these terms (`none (not-shown): ...`,
# `none: twin: ...`); free prose is not checkable and was the escape (c8r denials: 10 of 11 options "no recorded record
# in the seed shows data that leads to this option", 1 task shipped against the no-plugin build's 5 valid).
WHY = ("not-shown", "disabled", "fixed", "twin", "unrecorded")
WHY_RE = re.compile(r"^[\s:;,*_(\[—–-]*(not[ _-]shown|disabled|fixed|twin|unrecorded)\b", re.I)
# a tag whose own detail says the seed lacks the record is the old excuse under a new label (review c29c P1-2)
SEED_DETAIL = re.compile(r"\bseed(?:ed|s)?\b|\bno (?:recorded |such |matching )?(?:records?|rows?|data)\b", re.I)
# a detail that says the option is on a recorded screen but no recording picks it is no screen fact: an option the
# recorded control lists is the point of a task (an inventory of such lines, "unrecorded: listed in the select, but no
# recording chooses it", ships one task for eleven options); a detail that only points at another line gives no fact
SHOWN_DETAIL = re.compile(
    r"\b(?:listed|offered|available|present|visible|appears?)\b[^.;]{0,40}\b(?:select|dropdown|drop-down|list|menu|"
    r"options?|picker|radio|choices?)\b|\bno (?:recording|recorded \w+|workflow|video)s? (?:ever )?(?:chooses|picks|"
    r"selects|uses|clicks|sets|saves)\b|\bnever (?:chosen|picked|selected|clicked|used|saved)\b|\bnot (?:chosen|picked|"
    r"selected)\b|\b(?:same|ditto) as (?:above|before|the (?:line|option) above)\b|^\W*(?:ditto|as above)\b", re.I)
NONE_ASK = ("`- <option>: none (<why>): <detail>`, <why> one of not-shown (no frame shows the option), disabled (shown "
            "but never usable on the recorded screens), fixed (the recorded workflow takes this value whatever the "
            "record holds), twin (the same saved outcome as the option it names), unrecorded (needs a screen the "
            "recordings do not show); any other reason, one about what the seed holds included, still asks for a task: "
            "add the record (data of the kinds the recordings show is test data, not invented content). An option a "
            "recorded select or list shows is recorded even when no recording picks it: it asks for a task, and each "
            "line states its own fact (never 'same as above')")
CACHE = ("clone", "private", "inventory.json")


def _parse(text: str) -> list[str] | None:
    out, level, seen, rows = [], 0, False, 0
    inside = False
    for ln in text.splitlines():
        m = HEAD.match(ln)
        if m and (m.group(1) or ln.strip().startswith(("**", "__")) or ln.strip().lower().startswith("task inventor")):
            inside, seen, rows = True, True, 0
            level = len(m.group(1)) if m.group(1) else 7
            continue
        if not inside:
            continue
        h = ANY_HEAD.match(ln)
        if h and len(h.group(1)) <= level:
            inside = False
            continue
        if h:
            continue                                   # a deeper sub-heading (per workflow) stays inside
        if ITEM.match(ln):                             # top level only: an indented line is a sub-item
            out.append(ln.strip())
        elif ROW.match(ln) and not SEP.match(ln):
            rows += 1
            if rows > 1:                               # the first row of a table is its header
                out.append(ln.strip())
    return out if seen else None


def lines(root: Path) -> list[str] | None:
    """The inventory's items, in order; None when STATUS.md has no task inventory section."""
    try:
        text = (Path(root) / "STATUS.md").read_text(errors="replace")
    except OSError:
        return None
    return _parse(text)


_OPTION = re.compile(r"\s*(?:(?:[-*+]|\d+[.)])\s+)?[|* ]*([^:|(\u2014\u2013]*)")


def _option(item: str) -> str:
    """The option an inventory line names: the text before its first ':', '|', '(' or dash, list marker dropped."""
    return _OPTION.match(item).group(1).strip().strip("*_ ").lower()


def _is_none(item: str, options: set[str] | None = None) -> bool:
    """A `none` item that names why in one of the WHY terms right after `none`; any other `none` line asks for a task.
    A tag whose detail blames the seed asks for a task too, and `twin` must name another inventory line's option."""
    body = re.sub(r"^([-*+]|\d+[.)])\s+", "", item.strip())
    m = NONE.search(body)
    if not m:
        return False
    tail = re.sub(r"^[^a-z]*(?:none|n/?a|no task)\b", "", body[m.start():], flags=re.I)
    w = WHY_RE.match(tail)
    if not w:
        return False
    detail = tail[w.end():]
    if SEED_DETAIL.search(detail) or SHOWN_DETAIL.search(detail.strip(" :;,)-\u2014\u2013")):
        return False
    if w.group(1).lower() == "twin" and options is not None:
        own = _option(item)
        return any(o and o != own and re.search(r"(?<!\w)" + re.escape(o) + r"(?!\w)", detail.lower()) for o in options)
    return True


def task_lines(root: Path, remember: bool = False) -> int | None:
    """How many inventory items ask for a task (every item but `none:` ones); None without an inventory, unless an
    earlier read kept a count (clone/private/inventory.json). `remember` (the hooks; the scoreboard stays read-only)
    writes that count."""
    ls = lines(root)
    cache = Path(root).joinpath(*CACHE)
    if ls is None:
        try:
            n = json.loads(cache.read_text()).get("task_lines")
            return n if isinstance(n, int) else None
        except (OSError, ValueError, AttributeError):
            return None
    opts = {_option(ln) for ln in ls}
    n = sum(1 for ln in ls if not _is_none(ln, opts))
    try:
        if remember and cache.parent.is_dir():
            cache.write_text(json.dumps({"task_lines": n, "items": len(ls)}))
    except OSError:
        pass
    return n


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    ls = lines(Path(argv[1]))
    if ls is None:
        print("no task inventory section in STATUS.md")
        return 1
    print("\n".join(ls))
    print(f"{task_lines(Path(argv[1]))} task item(s) of {len(ls)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
