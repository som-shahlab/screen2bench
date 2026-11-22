#!/usr/bin/env python3
"""Look guard: PreToolUse (Write, Edit, MultiEdit; guard.py calls bash_refusal for Bash) and the look list.

The first app write waits for the survey (opening.py, a bounded hold): a screen written before its frames are
looked at comes out generic.

The first app write is not refused before the look: how many images a build reads is no measure of how well it
looked. What to look at (gate_paths: every recording's timeline sheets, the type sheets,
one full-size frame per workflow type) stays as information: work-list item 1 "look".
Kept: an image from clone/frames, clone/private/tiles, sheets or steps never goes into app/ (it carries recorded
personal data, and a pasted frame is no rebuilt screen): refused whatever was read.
Reads are logged by post_tool.py (PostToolUse and PostToolUseFailure on Read, subagents included) in
clone/.hooks/looked.json under an flock (18 parallel Reads log 18). Any error of this hook allows the call (fail open).
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE_FRAMES = 1          # one frame per type (its first key frame)
TYPE_LINE = re.compile(r"^- (T\d{2}) · (workflow|secondary) ·", re.M)
KEY_FRAMES = re.compile(r"^### .*· key frames (.+)$", re.M)
LOOK_DIRS = (("clone", "frames"), ("clone", "private", "tiles"), ("clone", "private", "sheets"),
             ("clone", "private", "steps"), ("clone", "private", "compare"))
IMG = re.compile(r"\.(jpe?g|png|webp|gif|bmp|tiff?)$", re.I)
COPY = re.compile(r"(?:^|[\s;&|(`/])(cp|mv|ln|rsync|ditto|sips|convert|magick|ffmpeg)(?=\s)|\b(shutil\.\w+|"
                  r"copyfile|copy2|\.save\(|write_bytes|open\([^)]*['\"][wa]b)")
INTERP = re.compile(r"(?:^|[\s;&|(`/])(python[\d.]*|node|ruby|perl)(?=[\s;&|)]|$)")
PYWRITE = re.compile(r"open\([^)]*['\"][wax]b?\+?['\"]|write_text|write_bytes|writeFileSync|writeFile|\.write\(|"
                     r"shutil\.|copyfile|os\.replace|os\.rename|createWriteStream")
REDIRECT = re.compile(r"(?:^|[^<>&\d])>{1,2}\|?[ \t]*([^\s;&|<>()]+)")
def redirects(bare: str) -> list[str]:
    """Targets of the shell redirects > >> >| in bare (heredoc bodies already out), read past quotes: a `>` inside a
    quoted argument (python3 -c "...x>=0...") is no redirect. Unbalanced quotes: the plain pattern."""
    lex = shlex.shlex(bare.replace("\n", " ; "), posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split, lex.commenters = True, ""
    try:
        toks = list(lex)
    except ValueError:
        return REDIRECT.findall(bare)
    # a command substitution or ANSI-C string runs or decodes inside quotes the lexer keeps whole: fail closed there,
    # every target the plain pattern sees counts too
    extra = [n.rstrip("`'\"") for n in REDIRECT.findall(bare)] if re.search(r"\$\(|`|\$'|\\\n", bare) else []
    out = []
    for i, t in enumerate(toks[:-1]):
        if t.lstrip("&").rstrip("|") in (">", ">>") and not (i and re.fullmatch(r"\d+", toks[i - 1] or "") and
                                                              toks[i + 1].startswith("&")):
            nxt = toks[i + 1]
            if nxt in ("|",) and i + 2 < len(toks):  # >| file
                nxt = toks[i + 2]
            if nxt and not set(nxt) <= set(";&|()<>"):
                out.append(nxt)
    return out + [n for n in extra if n not in out]


TEE = re.compile(r"\btee\s+(?:-\S+\s+)*([^\s;&|<>()]+)")
INPLACE = re.compile(r"\b(sed|perl)\s+(-\S*i\S*|--in-place)")
CD = re.compile(r"(?:^|[;&|(\n]|&&)\s*cd\s+([^\s;&|)]+)")
TOKEN = re.compile(r"[^\s'\"<>()=,;|&`{}\[\]]+")


# ---------------------------------------------------------------- what must be read
def brief_types(root: Path) -> dict[str, bool]:
    """{type: workflow?} from clone/private/brief.md's type lines; {} before the brief exists."""
    try:
        text = (root / "clone" / "private" / "brief.md").read_text(errors="replace")
    except OSError:
        return {}
    return {t: kind == "workflow" for t, kind in TYPE_LINE.findall(text)}


def screen_frames(root: Path, t: str) -> list[list[Path]]:
    """Per recorded screen of type t (its file's order): its key frames that exist on disk."""
    try:
        text = (root / "clone" / "private" / "brief" / f"{t}.md").read_text(errors="replace")
    except OSError:
        return []
    out = []
    for line in KEY_FRAMES.findall(text):
        fs = [root / "clone" / "frames" / f"{n}.jpg" for n in (x.strip() for x in line.split(",")) if n and n != "none"]
        out.append([p for p in dict.fromkeys(fs) if p.is_file()])
    return out


def type_frames(root: Path, t: str, k: int = GATE_FRAMES) -> list[Path]:
    """The first k full-size frames of type t that exist on disk, in its file's order."""
    return list(dict.fromkeys(p for fs in screen_frames(root, t) for p in fs))[:k]


def timeline(root: Path) -> list[Path]:
    """Every recording's time-ordered contact sheets (clone/frames/<video>/sheet_N.jpg), recording by recording."""
    out = []
    for d in sorted((root / "clone" / "frames").glob("*/")):
        out += sorted(d.glob("sheet_*.jpg"), key=lambda f: int(re.sub(r"\D", "", f.stem) or 0))
    return out


def gate_paths(root: Path) -> list[Path]:
    """What the first app write needs Read: every recording's timeline sheets, then the type sheets: the same list the
    brief and quick_prepare print first: the whole recording first, then the details; the per-type full-size frames are read when that type is written (a 54-image gate cost ~87k tokens)."""
    sheets = timeline(root) + sorted((root / "clone" / "private" / "sheets").glob("types_*.jpg"))
    # plus ONE full-size frame per workflow type: a sheet cell is ~41% of 1280 px, too small for labels and small
    # text, which only a full-size frame shows
    full = [p for t, wf in brief_types(root).items() if wf for p in type_frames(root, t, 1)]
    return list(dict.fromkeys(sheets + full))


# ---------------------------------------------------------------- the read log (post_tool.py writes it)
def log_file(root: Path) -> Path:
    return root / "clone" / ".hooks" / "looked.json"


def looked(root: Path) -> set[str]:
    try:
        d = json.loads(log_file(root).read_text())
        return set(d) if isinstance(d, list) else set()
    except (OSError, ValueError):
        return set()


def resolve(p: str, cwd: str | Path) -> Path:
    q = Path(os.path.expandvars(os.path.expanduser(p)))
    return Path(os.path.normpath(q if q.is_absolute() else Path(cwd) / q))


def _rel(root: Path, p: Path) -> str | None:
    for base in (root, root.resolve()):
        try:
            return str(p.relative_to(base))
        except ValueError:
            continue
    try:
        return str(p.resolve().relative_to(root.resolve()))
    except (ValueError, OSError):
        return None


def under_look_dirs(root: Path, p: Path) -> bool:
    rel = _rel(root, p)
    return rel is not None and any(Path(rel).parts[:len(d)] == d for d in LOOK_DIRS)


def log_read(root: Path, path: str, cwd: str) -> bool:
    """Record a Read of a sheet, tile, steps file or frame (resolved, relative to the clone), under an flock with a
    per-process temporary file (parallel Reads must each be logged). True when logged."""
    import fcntl
    p = resolve(path, cwd)
    if not under_look_dirs(root, p):
        return False
    rel = _rel(root, p)
    if rel in looked(root):
        return True
    sys.path.insert(0, str(HERE))
    import holds
    d = holds.hooks_dir(root)
    with open(d / "looked.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        seen = looked(root)
        if rel not in seen:
            tmp = d / f"looked.json.{os.getpid()}.tmp"
            tmp.write_text(json.dumps(sorted(seen | {rel})))
            os.replace(tmp, d / "looked.json")
    return True


def unread(root: Path, paths: list[Path]) -> list[str]:
    seen = looked(root)
    return [r for p in paths if (r := _rel(root, p)) is not None and r not in seen]


# ---------------------------------------------------------------- the rule
def in_app(root: Path, p: Path) -> bool:
    rel = _rel(root, p)
    return rel is not None and Path(rel).parts[:1] == ("app",)


def in_tasks(root: Path, p: Path) -> bool:
    """A task file: under clone/tasks/ or the request's tasks/."""
    rel = _rel(root, p)
    return rel is not None and (Path(rel).parts[:2] == ("clone", "tasks") or Path(rel).parts[:1] == ("tasks",))


COPY_WHY = ("copies a recorded image (clone/frames, tiles, sheets or steps) into app/: recorded images carry personal "
            "data and never ship, and a pasted frame is no rebuilt screen. Build the screen in HTML/CSS from the frame.")


# ---------------------------------------------------------------- Bash
def _targets(cmd: str, cwd: str) -> tuple[list[Path], list[Path], bool]:
    """(write targets, every path token, an interpreter body writes files) of a Bash command (heuristic)."""
    sys.path.insert(0, str(HERE))
    from guard import strip_heredocs
    bare = strip_heredocs(cmd, keep=re.compile(r"(?!x)x"))     # no heredoc body read as commands
    cwds = [Path(cwd)] + [resolve(d, cwd) for d in CD.findall(bare)]
    names = redirects(bare) + TEE.findall(bare)
    writes = [resolve(n, c) for n in names for c in cwds]
    toks = [resolve(t, c) for t in TOKEN.findall(cmd) if "/" in t or IMG.search(t) or "." in t for c in cwds]
    pyw = bool(INTERP.search(bare)) and bool(PYWRITE.search(cmd))
    if INPLACE.search(bare) or COPY.search(bare) or pyw:
        writes += toks
    return writes, toks, pyw


def guard_strip(cmd: str) -> str:
    sys.path.insert(0, str(HERE))
    from guard import strip_heredocs
    return strip_heredocs(cmd, keep=re.compile(r"(?!x)x"))


# clone/private/pd_draft.json lists the terms prep drafted as the recorded software's vendors and products; the brand
# hold reads it, so deleting a term would clear the hold while the name still ships. A write may add terms or change
# other entries, never drop or recategorise a vendor or product term.
PD_DRAFT = ("clone", "private", "pd_draft.json")
RM = re.compile(r"(?:^|[\s;&|(`])(?:rm|unlink|truncate|git\s+(?:rm|checkout|restore))(?=\s)")


def _vendor_terms(text: str) -> set[str]:
    try:
        d = json.loads(text)
    except ValueError:
        return set()
    import build_hold
    return {t for t, e in d.items() if isinstance(e, dict) and e.get("category") == build_hold.VENDOR_CAT} \
        if isinstance(d, dict) else set()


def _norm(p: Path) -> str:
    try:
        p = Path(p).resolve()
    except (OSError, RuntimeError):
        pass
    return str(p).casefold()


def _same(p: Path, target: Path) -> bool:
    """p names target: the same file (a symlink, a hard link) or the same resolved path in any case."""
    try:
        if os.path.exists(p) and os.path.exists(target) and os.path.samefile(p, target):
            return True
    except OSError:
        pass
    return _norm(p) == _norm(target)


def _is_pd_draft(root: Path, p: Path) -> bool:
    return _same(p, Path(root, *PD_DRAFT))


PD_WHY = ("drops a vendor or product term from clone/private/pd_draft.json: the brand hold reads that list, so "
          "removing a term hides a name that still ships. Replace the name in the shipped files with a role or an "
          "invented name instead (the brand item lists the places); adding a term is fine")


def pd_draft_refusal(root: Path, p: Path, after: str | None) -> str | None:
    """Why a write to clone/private/pd_draft.json is refused: it drops (or recategorises) a drafted vendor or product
    term; after=None (a Bash write the hook cannot read) is refused while the file holds any such term."""
    if not _is_pd_draft(root, p):
        return None
    try:
        cur = _vendor_terms(Path(root, *PD_DRAFT).read_text(errors="replace"))
    except OSError:
        return None
    if not cur:
        return None
    if after is None or cur - _vendor_terms(after):
        return PD_WHY
    return None


PD_FOLDER_WHY = ("removes or moves a folder that holds clone/private/pd_draft.json: the brand hold reads that list, so "
                 "losing it hides a name that still ships. Remove or move only the files you mean, never the draft")
PREFIX = {"nice", "time", "command", "env", "nohup", "sudo"}
GLOB = re.compile(r"[*?\[]")
FIND_WRITE = {"-delete", "-exec", "-execdir", "-ok", "-okdir"}
CHANGES = re.compile(r"\b(?:remove|unlink|rename|replace|rmtree|move|truncate|rmSync|unlinkSync|renameSync)\b")


def pd_draft_bash(root: Path, cmd: str, cwd: str) -> str | None:
    """Why a Bash command is refused for clone/private/pd_draft.json while it lists a vendor or product term: only a
    command that can write or remove it (rm/unlink/truncate/shred, mv from or to it, cp/install/ln onto it, sed/perl
    -i on it, find -delete/-exec on its folder, git rm/checkout/restore/clean/stash, an inline or heredoc script that
    writes and names it), or one that removes or moves a folder holding it (its own message). Reads, copies from it
    and other commands pass."""
    draft = Path(root, *PD_DRAFT)
    try:
        if not _vendor_terms(draft.read_text(errors="replace")):
            return None
    except OSError:
        return None
    bare = guard_strip(cmd)
    cwds = [Path(cwd)] + [resolve(d, cwd) for d in CD.findall(bare)]
    dn, rootn = _norm(draft), _norm(Path(root))

    def kind(arg: str) -> str:
        for c in cwds:
            q = resolve(arg, c)
            if _is_pd_draft(root, q) or (GLOB.search(arg) and fnmatch.fnmatch(dn, _norm(q))):
                return "file"
            n = _norm(q)
            if n != rootn and n.startswith(rootn + os.sep) and dn.startswith(n + os.sep):
                return "folder"
        return ""

    for part in re.split(r"&&|\|\||[;|\n]", bare):
        words = [w.strip("'\"") for w in part.split() if not re.fullmatch(r"[A-Za-z_]\w*=\S*", w)]
        while words and words[0] in PREFIX:
            words = words[1:]
        if not words:
            continue
        name, args = os.path.basename(words[0]), [w for w in words[1:] if not w.startswith("-")]
        flags = [w for w in words[1:] if w.startswith("-")]
        if name in ("rm", "unlink", "truncate", "shred", "mv", "rmdir") or (
                name == "git" and args[:1] and args[0] in ("rm", "checkout", "restore", "mv")) or (
                name in ("sed", "perl") and any(f.startswith(("-i", "-pi")) for f in flags)) or (
                name == "find" and FIND_WRITE & set(flags)):
            ks = {kind(a) for a in args}
        elif name in ("cp", "install", "ln", "rsync") and args:
            ks = {kind(args[-1])}
        elif name == "git" and args[:1] and args[0] in ("clean", "stash") and (
                args[0] == "stash" and any(f in ("-u", "--include-untracked", "-a", "--all") for f in flags)
                or args[0] == "clean" and any("x" in f.lower() for f in flags if not f.startswith("--"))):
            return PD_WHY   # deletes or stashes git-ignored files, the draft among them
        else:
            continue
        if "file" in ks:
            return PD_WHY
        if "folder" in ks:
            return PD_FOLDER_WHY
    if INTERP.search(bare) and "pd_draft" in cmd and (PYWRITE.search(cmd) or CHANGES.search(cmd)):
        return PD_WHY
    return None


def bash_refusal(cmd: str, cwd: str, root: Path, transcript: str = "", subagent: bool = False) -> str | None:
    """Why a Bash command that writes under app/ is refused, or None (the image-copy rule always holds)."""
    writes, toks, pyw = _targets(cmd, cwd)
    bare = guard_strip(cmd)
    for n in redirects(bare) + TEE.findall(bare):   # a redirect or tee onto the draft (pd_draft_bash: the rest)
        if why := pd_draft_refusal(root, resolve(n, cwd), None):
            return why
    if why := pd_draft_bash(root, cmd, cwd):   # a command that can write or remove the draft or its folder
        return why
    if not brief_types(root):
        return None
    import build_hold  # the same DONE rule as tool_refusal, for a shell write into STATUS.md / NOW.md
    states = [p for p in (writes + toks if pyw else writes) if p.name.lower() in build_hold.STATE_NAMES]
    if build_hold.bash_writes_done(cmd) and states:
        text = ""   # the state file as it is, then what the command writes (it appends after; newest last)
        for p in states:
            try:
                text += p.read_text(errors="replace") + "\n"
            except OSError:
                pass
        text += cmd
        why = build_hold.done_refusal(root, transcript, text)
        if why:
            return why
    for p in writes:
        if why := no_screens_refusal(root, p):
            return why
    app = [p for p in writes if in_app(root, p)]
    src = [p for p in toks if under_look_dirs(root, p)]
    if app and src and (COPY.search(cmd) or any(IMG.search(str(p)) for p in app)):
        return COPY_WHY
    if heredoc := "\n".join(heredoc_bodies(cmd)):  # a heredoc that draws another unit's frame
        for p in writes:
            if why := frame_refusal(root, p, heredoc, lead=not subagent):
                return why
    import opening  # the survey hold (opening.py has the why; every app-building write, not only app/)
    # a redirect or tee target is a real write and meets the full rule; only paths scraped from the command
    # text (sed -i, cp/mv, an interpreter body) need an app-like top or an existing entry (else false positives)
    bare = guard_strip(cmd)
    direct = {resolve(n, c) for n in redirects(bare) + TEE.findall(bare)
              for c in [Path(cwd)] + [resolve(d, cwd) for d in CD.findall(bare)]}
    held = [p for p in writes if opening.held_write(root, p, bash=p not in direct)]
    if not held:
        return None
    if not subagent:  # the lead writes no app file before build-shell commits
        for p in held:
            if why := opening.shell_refusal(root, p, bash=p not in direct):
                return why
    # the survey is the lead's (units read their own types' frames, as their briefs say): never a unit's hold
    if not subagent and (why := opening.survey_refusal(root)):
        return why
    if not subagent:  # builders write the screens (a heredoc or sed into app/screens/ meets the same hold)
        body = "\n".join(heredoc_bodies(cmd))
        for p in held:
            ti = None
            if body and p in direct:  # a heredoc into a redirect target is judged on what it writes
                try:
                    cur = p.read_text(errors="replace") if p.is_file() else ""
                except OSError:
                    cur = ""
                ti = {"content": (cur + "\n" + body) if _appends(bare, p) else body}
            if why := opening.fanout_refusal(root, as_screen_write(root, p, body if ti else "", ti)):
                return why
    return None


HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def heredoc_bodies(cmd: str) -> list[str]:
    """The body of every heredoc in a shell command (the lines after the line that opens it, up to its marker)."""
    out, lines, i = [], cmd.split("\n"), 0
    while i < len(lines):
        marks = [m.group(2) for m in HEREDOC.finditer(lines[i])]
        i += 1
        for mk in marks:
            body = []
            while i < len(lines) and lines[i].strip() != mk:
                body.append(lines[i])
                i += 1
            i += 1
            out.append("\n".join(body))
    return out


def _appends(cmd: str, p: Path) -> bool:
    """True when the command appends (>>, tee -a) to p rather than replacing it."""
    name = re.escape(p.name)
    return bool(re.search(r">>\|?[ \t]*\S*" + name, cmd) or re.search(r"\btee\s+-a\S*\s+\S*" + name, cmd))


# ---------------------------------------------------------------- Write / Edit / MultiEdit
def tool_refusal(tool: str, ti: dict, cwd: str, root: Path, transcript: str = "", subagent: bool = False) -> str | None:
    """A State: DONE line written into STATUS.md or NOW.md may be refused (build_hold.done_refusal).
    A write into app/ is refused until the recordings are surveyed (opening.survey_refusal)."""
    import build_hold
    if (fp := ti.get("file_path")) and _is_pd_draft(root, resolve(str(fp), cwd)):
        if why := pd_draft_refusal(root, resolve(str(fp), cwd), build_hold.edited_text(tool, ti, cwd)):
            return why
    if brief_types(root) and build_hold.writes_done(tool, ti, cwd):
        why = build_hold.done_refusal(root, transcript, build_hold.edited_text(tool, ti, cwd))
        if why:
            return why
    target = ti.get("file_path") or ti.get("notebook_path") or ""
    if target and brief_types(root) and (why := no_screens_refusal(root, resolve(target, cwd))):
        return why
    import opening  # the shell hold, then the survey hold (opening.py has the why)
    if target and not subagent and brief_types(root) and (why := opening.shell_refusal(root, resolve(target, cwd))):
        return why  # the lead writes no app file before build-shell commits (units are never held by it)
    if target and not subagent and brief_types(root) and opening.held_write(root, resolve(target, cwd)):
        if why := opening.survey_refusal(root):   # the lead's survey: a unit is never held by it
            return why
    body = "".join(str(ti.get(k) or "") for k in ("content", "new_string")) + "".join(
        str(e.get("new_string") or "") for e in (ti.get("edits") or []) if isinstance(e, dict))
    if target and brief_types(root) and (why := frame_refusal(root, resolve(target, cwd), body, lead=not subagent)):
        return why
    if target and brief_types(root) and not subagent:  # builders write the screens
        p = resolve(target, cwd)
        # the DONE gap clears when the verifier's report exists; the lead writing it itself is no check
        if (p.parent == Path(root).resolve() / "clone" / "notes" / "reports" and p.name.startswith("verify-")
                and not p.exists() and opening._solo(root)):  # creating it; the lead may edit the verifier's report
            return (f"writes {p.name}, the verifier agent's report: the tasks count as checked only when the verifier "
                    f"writes it. Run `python3 {opening.FANOUT_SCRIPT} <project> --tasks` and spawn the verifier it "
                    "prints in the background; keep working while it runs.")
        # screen code written into a shared file (app/app.js, index.html) is a screen write
        return opening.fanout_refusal(root, as_screen_write(root, p, body, ti))
    return None


def frame_plan(root: Path) -> dict:
    """{family: {owner, class, ...}} that fanout.py wrote (clone/private/fanout/frames.json); {} before it."""
    try:
        d = json.loads((Path(root) / "clone" / "private" / "fanout" / "frames.json").read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# any assignment to bench.frame (or one of its entries), a reset, Object.assign/defineProperty
# on it, or a delete of an entry; group k (an entry's key, quoted or bare) and the rest of the statement (`bench.frame =
# bench.frame || {}` keeps the other families' frames; up to a `;`, so a statement after it on the
# same line is read on its own)
FRAME_SET = re.compile(r"\bbench\.frame\s*(?:\[\s*(?P<k>[^\]]*?)\s*\]|\.(?P<a>[A-Za-z_$][\w$]*))?\s*"
                       r"(?P<op>(?:\|\||\?\?|&&|[-+*/])?=)(?![=>])(?P<rest>[^;\n]*)"
                       r"|\bObject\.(?:assign|defineProperty|defineProperties)\s*\(\s*(?:window\.)?bench\.frame\b"
                       r"|\bdelete\s+(?:window\.)?bench\.frame\b")


def _frame_sets(code: str, owned: set[str]) -> bool:
    """True when code assigns bench.frame in a way a unit owning the families `owned` may not: only an owner sets
    up the map without dropping the others' entries (`bench.frame = bench.frame || {}`, `||=`, `??=`) and sets its own
    families' entries (or entries under a key it computes)."""
    for m in FRAME_SET.finditer(code):
        if not owned:
            return True
        k = m.group("k")
        key = m.group("a") or (k.strip("'\"`") if k and k[:1] in "'\"`" and k[-1:] == k[:1] else None)
        if m.group("op") in ("||=", "??=") or re.match(r"\s*(?:window\.)?bench\.frame\s*(?:\|\||\?\?)", m.group("rest") or ""):
            continue
        if key is not None and key in owned:
            continue
        if k is not None and key is None and k:   # a computed key (bench.frame[FAM] = ...): the owner's own
            continue
        if m.group("op") is None:   # Object.assign / defineProperty / delete by an owner
            continue
        return True
    return False


def frame_defines(code: str, fam: str) -> bool:
    """Does JS code define bench.frame[fam], in any form the guard lets the owner write:
    `bench.frame[fam] = ...` (or `.fam`, `??=`, `||=`), `(bench.frame ??= {})[fam] = ...`, `(bench.frame =
    bench.frame || {})[fam] = ...`, or `Object.assign(bench.frame..., {fam: ...})` / `Object.defineProperty(
    bench.frame..., fam, ...)`. Comments are not code. fanout.frame_gaps reads frames with it, so a frame the guard
    allowed is never reported as missing."""
    import opening
    code = opening._JS_TOKEN.sub(lambda m: m.group(1) or " ", code or "")
    k = re.escape(fam)
    key = r"(?:\[\s*([\"'`])" + k + r"\1\s*\]|\." + k + r"(?![\w$]))"
    init = r"(?:\?\?=|\|\|=|=\s*(?:window\.)?bench\.frame\s*(?:\|\||\?\?))\s*\{\s*\}\s*\)"
    if re.search(r"\bbench\.frame\s*(?:" + init + r"\s*)?" + key + r"\s*(?:\?\?|\|\|)?=(?![=>])", code):
        return True
    flat = opening._JS_TOKEN.sub(lambda m: m.group(1)[0] + "x" * (len(m.group(1)) - 2) + m.group(1)[0]
                                 if m.group(1) else m.group(0), code)   # string bodies blanked: brackets are code
    for m in re.finditer(r"\bObject\.(?:assign|defineProperty|defineProperties)\s*\(", flat):
        depth, args, start = 0, [], m.end()
        for j in range(m.end(), len(flat)):
            c = flat[j]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                if depth == 0:
                    args.append(code[start:j])
                    break
                depth -= 1
            elif c == "," and depth == 0:
                args.append(code[start:j])
                start = j + 1
        if len(args) < 2 or not re.search(r"\bbench\.frame\b", args[0]):
            continue
        if re.fullmatch(r"\s*([\"'`])" + k + r"\1\s*", args[1]) or re.search(
                r"(?:^|[{,])\s*(?:([\"'`])" + k + r"\1|" + k + r"(?![\w$-]))\s*:", ",".join(args[1:]).strip()):
            return True
    return False


def frame_refusal(root: Path, p: Path, body: str, lead: bool = False) -> str | None:
    """A write into app/ that carries a shared record-page frame's class (CSS or markup), or that assigns
    bench.frame, is refused unless it goes into the frame owner's own screen file (app/screens/<owner>.js or .css):
    several builders each drew their own copy of one frame, the copies differed in colour, and a chained shared view
    recursed and blanked screens. A non-owner that sets bench.frame (or resets it) replaces the owner's
    frame, since screen files load in name order and a later file wins. Comments are not code (a note that a
    page renders inside the frame passes). Families with one type have no entry in the plan and are untouched."""
    plan = {f: e for f, e in sorted(frame_plan(root).items())
            if isinstance(e, dict) and e.get("class") and e.get("owner")}
    if not body or not plan or not in_app(root, p):
        return None
    import opening
    code = opening._JS_TOKEN.sub(lambda m: m.group(1) or " ", body)   # comments out, strings (markup) kept
    rel = Path(_rel(root, Path(p)) or "")
    mine = rel.stem if rel.parts[:2] == ("app", "screens") and len(rel.parts) == 3 else None
    owned = {f for f, e in plan.items() if e["owner"] == mine}
    hits = [(f, e) for f, e in plan.items() if e["owner"] != mine and re.search(
        r"(?<![\w-])" + re.escape(str(e["class"])) + r"(?![\w-])", code)]
    if not hits and _frame_sets(code, owned):
        if owned and all(e["owner"] == mine for e in plan.values()):   # the owner dropping or renaming its own map
            keys = ", ".join(f"bench.frame[{json.dumps(f)}]" for f in sorted(owned))
            return (f"resets bench.frame or sets an entry other than {keys}: write `bench.frame = bench.frame || {{}}` "
                    f"and then only {keys} = (body, params) => ..., so the map keeps every family's frame.")
        hits = [next((f, e) for f, e in plan.items() if e["owner"] != mine)]
    if not hits:
        return None
    fam, e = hits[0]
    key, own = json.dumps(fam), e["owner"]
    what = (f"draws or sets the shared frame of the /{fam}/:id record pages (class {e['class']}, "
            f"bench.frame[{key}]), which unit {own} owns")
    if lead:   # the lead's repair path is the owner's file, not the shell
        return (f"{what}: the frame lives in app/screens/{own}.js and app/screens/{own}.css. Edit it there instead of "
                f"app.css, app.js or index.html, once unit {own} has made its last commit (its claim ends then, or "
                "20 minutes after its last commit if the unit died); keep the class and the bench.frame entry as they "
                "are so every page of the family keeps rendering inside it.")
    return (f"{what}: it writes the header, sidebar and top bar once, as bench.frame[{key}] in "
            f"app/screens/{own}.js. Render your page as `root.innerHTML = "
            f"bench.frame?.[{key}]?.(body, params) ?? body` with only your screen's own content in body, and "
            f"never draw the header, sidebar or top bar, use the class {e['class']} or assign bench.frame yourself "
            f"(two copies of one frame differ in colour; a later file's assignment replaces the owner's frame). A "
            f"frame difference goes in your report's questions for {own}.")


SCREEN_LINE = re.compile(r"(?m)^\s*s\d{3}\s*\|")


def no_screens_refusal(root: Path, p: Path) -> str | None:
    """The first task file waits for clone/trace/screens.md (reach, the scoreboard and the visibility check
    read it; with no list, no check can say which screens an agent reaches, and a task may rest on one nobody opens)."""
    p = Path(p)
    try:
        rel = p.resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return None
    if rel.suffix != ".json" or rel.parts[:2] != ("clone", "tasks") and rel.parts[:1] != ("tasks",) or p.exists():
        return None
    sm = Path(root) / "clone" / "trace" / "screens.md"
    try:
        text = sm.read_text(errors="replace") if sm.is_file() else ""
    except OSError:
        text = ""
    if not listed_sids(text):
        return ("creates a task while clone/trace/screens.md lists no screen: reach and the scoreboard read that list "
                "to tell which screens an agent can open, so a task written now may rest on a screen nobody can reach. "
                "Write a `sNNN | /route | description` line there for every recorded screen first, then write the task.")
    gone = unlisted_types(root, text)
    if not gone:
        return None
    more = f" (first {SHOW_TYPES} of {len(gone)})" if len(gone) > SHOW_TYPES else ""
    return (f"creates a task while clone/trace/screens.md lists no screen of {len(gone)} recorded type(s){more}: "
            + "; ".join(f"{t} ({', '.join(s)})" for t, s in gone[:SHOW_TYPES])
            + ". The look check, reach and the inert-control check see only listed screens, so an unlisted type is "
            "never compared with its recording (a sign-in or start page drawn from memory stays sparse to the end). "
            "Add a `sNNN | /route | description` line for each of these ids (the route the clone shows it on), in one "
            "write, then write the task.")


SHOW_TYPES = 12   # types named in the screens.md refusal (unlisted_types)
SCREEN_HEAD = re.compile(r"^### (s\d{3})\b", re.M)


def listed_sids(text: str) -> set[str]:
    """Screen ids with a screens.md line that gives a route (`sNNN | /route | ...`, or the id elsewhere on the line):
    the lines compare_sheet and quick_check's look read."""
    out = set()
    for ln in text.splitlines():
        parts = [x.strip() for x in ln.split("|")]
        sid = parts[0] if parts and re.fullmatch(r"s\d{3}", parts[0]) else next(iter(re.findall(r"\b(s\d{3})\b", ln)),
                                                                                 None)
        if sid and len(parts) >= 2 and parts[1].lstrip("`").startswith("/"):
            out.add(sid)
    return out


def unlisted_types(root: Path, text: str) -> list[tuple[str, list[str]]]:
    """[(type, its recorded screen ids)] for each brief type (clone/private/brief.md) none of whose `### sNNN`
    screens has a clone/trace/screens.md line in `text` with a route (`sNNN | /route | ...`, the line compare_sheet
    and quick_check's look read). A type whose file lists no screen is skipped (nothing to list), so the lead can
    always clear the refusal in one write. Brief order."""
    listed = listed_sids(text)
    try:   # a type STATUS.md names "Not built" with a reason needs no route
        sys.path.insert(0, str(HERE))
        import worklist
        waived = worklist.not_built(root)
    except Exception:  # noqa: BLE001
        waived = set()
    out = []
    for t in brief_types(root):
        if t in waived:
            continue
        try:
            sids = list(dict.fromkeys(SCREEN_HEAD.findall(
                (root / "clone" / "private" / "brief" / f"{t}.md").read_text(errors="replace"))))
        except OSError:
            continue
        if sids and not listed & set(sids):
            out.append((t, sids))
    return out


def as_screen_write(root: Path, p: Path, body: str = "", ti: dict | None = None) -> Path:
    """p, or a stand-in app/screens path when the write is screen code in a shared app file: a bench.screen call (a
    call, not the template's comment), or shared code that, as the write leaves it, shows more than one
    type with this file showing at least one of them (opening.shared_types). Why: the shell's router and nav name
    every type by design, so one type's strings are not enough; two types' screens in shared files are the
    builders' work. A Bash write is judged on the files as they are (its result is not known before it runs)."""
    import holds
    import opening
    p = Path(p)
    if not in_app(root, p) or opening._screen_file(root, p) is not None:
        return p
    if re.search(r"(?m)^\s*(?:window\.)?bench\.screen\(\s*\{", body):
        return Path(root) / "app" / "screens" / f"_shared_{p.name}"
    if (not opening._solo(root) or holds.past_finish(root) or opening.fanned_out(root)
            or opening._open(root, "fanout")):  # cheap gates first
        return p
    try:
        cur = p.read_text(errors="replace") if p.is_file() else ""
    except OSError:
        cur = ""
    res = cur
    if ti is not None:
        if "content" in ti:
            res = str(ti.get("content") or "")
        for e in ([ti] if "old_string" in ti else []) + [e for e in (ti.get("edits") or []) if isinstance(e, dict)]:
            old, new = str(e.get("old_string") or ""), str(e.get("new_string") or "")
            if old:
                res = res.replace(old, new) if e.get("replace_all") else res.replace(old, new, 1)
    if ti is not None and opening.constants_only(res):  # a route-constant table is 0 screens
        return p
    total = opening.shared_types(root, target=p, result=res)
    # A Bash write the hook cannot read before it runs (python/node, sed -i, cp/mv, a redirect of a file; ti is None)
    # is judged on the files as they are: once shared code shows 2+ types every such lead write into app/ is refused,
    # not only one into a file that already shows a type (a new file starts empty).
    if len(total) > 1 and (ti is None or opening.types_in_text(root, res) & total):
        try:
            name = str(p.resolve().relative_to(Path(root).resolve()))
        except (ValueError, OSError):
            name = p.name
        opening._LAST_SHARED.update(file=name, types=sorted(total))
        return Path(root) / "app" / "screens" / f"{opening.SHARED_STANDIN}{p.name}"
    return p


def main() -> int:
    try:
        data = json.load(sys.stdin)
        sys.path.insert(0, str(HERE))
        from session_context import clone_root
        cwd = data.get("cwd") or os.getcwd()
        root = clone_root(cwd)
        if root is None:
            return 0
        import guard  # a builder's write after the finish clock started is refused (guard has the why)
        why = guard.builder_finish_refusal(data, write=True) or tool_refusal(
            data.get("tool_name") or "", data.get("tool_input") or {}, cwd, root,
            data.get("transcript_path") or "", subagent=bool(data.get("agent_id")))
        if why:
            print(f"bench-clone look guard: refused, this {data.get('tool_name')} {why}", file=sys.stderr)
            return 2
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone look guard error (allowed): {type(e).__name__}: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
