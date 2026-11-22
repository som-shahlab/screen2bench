#!/usr/bin/env python3
"""The build's opening order, held by refusals: survey every recording, then write every screen type, then check.

Why hard holds and not text: a playbook line saying "read every recording's timeline sheets" and "build every type"
does not stop a build writing the app from the brief text before looking and building one type at a time between
reach walks. Reading all the sheets first, designing once and writing the whole app in one pass before any check
gives one consistent app. These two holds make that order the only one.

  survey      a write into the project outside clone/ (app/, server.py, data/, actions/: held_write; Write, Edit,
              MultiEdit, or a Bash write) is refused while any path of survey_paths
              (every recording's timeline sheets, the type sheets, one full-size frame per workflow type; key
              frames are read in the first pass) is unread in clone/.hooks/looked.json. Once all are read the hold opens for good
              (holds.json "open:survey"), so a sheet added later never closes it again.
  first pass  a reach walk or full check (reach.py, quick_check.py) is refused while a recorded screen type is unbuilt
              (unbuilt_types: no `// Tnn` marker, or none of the type's own recorded text in code) or while any
              key frame a type's brief lists is unread (an app written from the sheets alone loses the panels
              and dialogs the frames show). Once every type has code and every key frame is read, the hold
              opens for good ("open:first_pass").

Neither can trap a build: each opens for good after ESCAPE refusals (a broken read log, a type the marker test cannot
see), and any error of this module allows the call (fail open). Solo builds only (clone/config.json build_mode solo:
an interactive user decides the order). No recording text is printed: paths and type ids only.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import holds  # noqa: E402

ESCAPE = 20         # refusals after which a hold opens for good (never a trap; Next never asks for a held call).
#                     A smaller count opens the survey hold in fewer minutes of retries than a ~100-image survey
#                     takes; 20 is >= 10 minutes of refused attempts.
ESCAPE_GAP_S = 30   # refusals closer together than this count once (one message's parallel calls)
SHOW = 8            # paths or types listed in a refusal
# No cap on what the survey reads: EVERY sheet and key frame. A ~100-image survey is ~135k tokens; with a 400k
# auto-compact window the survey plus a whole first pass (~280k) fit before compaction, and the per-screen loop
# re-reads its pairs afterwards. An image cap keeps a build from the frames it needs (it then builds from the brief
# text alone).
# only a run of the script counts (an interpreter on it, -m, or an import), never sed/grep/echo of its name
CHECK_CMD = re.compile(r"\bpython[\d.]*\b[^|;&\n]*?(?:^|[\s/'\"])(reach|quick_check)\.py\b"
                       r"|\bpython[\d.]*\s+(?:-\S+\s+)*-m\s+(reach|quick_check)\b|\bimport\s+(reach|quick_check)\b")
# `quick_check.py --fast` (tasks and state, no reach walk) is never held: tasks are checked as they are written.
FAST_ONLY = re.compile(r"quick_check\.py\b[^|;&\n]*\s--fast\b")
REACH_CMD = re.compile(r"\breach\.py\b|\bimport\s+reach\b")
# Paths a survey-held write may still touch before the survey: the clone's own bookkeeping, the trash, state notes.
FREE_TOP = {"clone", ".trash", ".git", "tasks", ".hooks"}
FREE_FILES = {"status.md", "now.md", ".gitignore", "readme.md", "contract.json"}  # notes are no app
# a Bash token counts as an app write only under these tops or an existing top-level entry (a sed expression
# `s/a/b/` or `json.dump` read as a held path; `mv README.md .trash/`, the guard's own move-aside, was refused).
APP_TOP = {"app", "data", "actions", "server.py", "public", "static", "src", "templates", "lib", "components", "pages",
           "views", "server.js", "index.html", "package.json"}


def _solo(root: Path) -> bool:
    try:
        return json.loads((root / "clone" / "config.json").read_text()).get("build_mode") == "solo"
    except (OSError, ValueError, AttributeError):
        return False


def _open(root: Path, name: str) -> bool:
    return bool(holds.get(root, f"open:{name}"))


def _set_open(root: Path, name: str, why: str) -> None:
    holds.update(root, f"open:{name}", lambda _: why)


def _now() -> float:
    return time.time()


def _refuse(root: Path, name: str) -> int:
    """Count one refusal of hold `name`, at most one per ESCAPE_GAP_S (one message of several parallel app
    Writes would otherwise spend the whole escape at once, with nothing read); open the hold for good past ESCAPE.
    Returns the refusal's number (0 = opened)."""
    now = _now()

    def step(old):  # the gap test and the bump in one flock'd update, so parallel hooks count once
        old = old if isinstance(old, dict) else {}
        at, n = old.get("at"), int(old.get("n") or 0)
        if isinstance(at, (int, float)) and 0 <= now - at < ESCAPE_GAP_S:  # a future stamp is stale
            return {"at": at, "n": max(n, 1), "same": True}
        return {"at": now, "n": n + 1}
    n = int(holds.update(root, f"refusal:{name}", step)["n"])
    if n > ESCAPE:
        _set_open(root, name, f"escape after {ESCAPE} refusals")
        return 0
    return n


# ---------------------------------------------------------------- survey
def survey_paths(root: Path) -> list[Path]:
    """Everything the survey reads before the first app write: look_guard.gate_paths (every recording's timeline
    sheets, the type sheets, one full-size frame per workflow type). Key frames are read type by type in the first
    pass.
    The frames come before the design, so the whole app is designed and written from them in
    one pass, instead of 25 read-then-write cycles."""
    import look_guard
    # the sheets and one full-size frame per workflow type only. Every key frame on top can triple the count, more
    # than a build can hold at once before writing.
    # The key frames are read type by type in the first pass, which the first-pass hold checks.
    return list(dict.fromkeys(look_guard.gate_paths(root)))


def held_write(root: Path, p: Path, bash: bool = False) -> bool:
    """The survey holds every write that builds the app, not only app/: data/, actions/ and server.py build it too,
    and a build that writes its UI inline in server.py skipped an app/-only hold."""
    try:
        rel = Path(p).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return False
    parts = rel.parts
    if not parts or parts[0] in FREE_TOP or rel.name.lower() in FREE_FILES:
        return False
    return not bash or parts[0] in APP_TOP or (Path(root) / parts[0]).exists()


def survey_refusal(root: Path) -> str | None:
    """Why an app/ write must wait for the survey, or None (the hold is open, off, or nothing is listed)."""
    import look_guard
    if not _solo(root) or not look_guard.brief_types(root) or _open(root, "survey") or holds.past_finish(root):
        return None  # past the finish clock no hold refuses the close-out
    need = survey_paths(root)
    left = look_guard.unread(root, need)
    if not need or not left:
        _set_open(root, "survey", "all read")
        return None
    n = _refuse(root, "survey")
    if not n:
        return None
    # the whole list, so one message of Reads clears it
    return (f"writes the app before the recordings are surveyed: {len(left)} of {len(need)} images unread:\n"
            + "\n".join(left) + "\n"
            "Read every one now (many Reads in one message is fine; a sheet is a whole recording in order). Then, "
            "before any app code, think the whole app through once: every screen type, the shared header and nav, the "
            "data each list shows. Then write what your stage gives you: layout.md, screens.md, then fanout.py (the build "
            "units read their own types' frames at full size). Why: "
            "a sheet shows a whole recording in order, so the app is designed from what the user saw, which the brief "
            "text alone cannot give. This hold opens once all are read "
            f"(refusal {n} of {ESCAPE}).")


# ---------------------------------------------------------------- fan-out
FANOUT_SCRIPT = HERE.parent / "skills" / "clone-from-videos" / "scripts" / "fanout.py"
CLAIMS_TTL = 1200.0  # = unit_claims.CLAIM_TTL: seconds since a claim's last renewal (a unit that died holds its
#                    files, DONE and fix units until then; units commit after each screen)


def _screen_file(root: Path, p: Path) -> str | None:
    """The project-relative path of p when it is a screen file (app/screens/*), else None."""
    try:
        rel = Path(p).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return None
    return str(rel) if rel.parts[:2] == ("app", "screens") else None


SHELL_UNIT = "build-shell"   # = fanout.SHELL_UNIT: the first unit, the shell and the seed


def fanned_out(root: Path) -> bool:
    """Running fanout.py without spawning a builder is not a fan-out: the briefs exist AND a screen builder unit
    committed (a `unit:build-*` commit, or a released build claim). The shell unit (build-shell) is no screen builder:
    it commits before the screen units are spawned, so its commit alone is not the fan-out."""
    if not (root / "clone" / "private" / "fanout" / "groups.json").is_file():
        return False
    try:
        import subprocess
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
                                capture_output=True, text=True, timeout=10).stdout.strip()
        claims = Path(common) / "bench-units" / "claims" if common else None
        if claims and claims.is_dir() and any(c.name.startswith(".released-build-") and c.name != f".released-{SHELL_UNIT}"
                                              for c in claims.iterdir()):
            return True
        log = subprocess.run(["git", "log", "--all", "--format=%s", "--grep=^unit:build-"], cwd=root,
                             capture_output=True, text=True, timeout=10).stdout
        return any(ln.strip() and ln.strip() != f"unit:{SHELL_UNIT}" for ln in log.splitlines())
    except Exception:  # noqa: BLE001
        return False


TASK_START = ("Plan the tasks (clone/private/task_plan.md) while the screen units run; start the task-builders once "
              "the units that own the recorded workflows' screens have committed --final, in parallel with the fidelity "
              "critics.")   # the one task start condition (guides.TASKS, SKILL.md, write-tasks; holds.tasks_due)


def fanout_started(root: Path) -> bool:
    """The screen fan-out has started: fanout's groups.json exists and a build-<g> unit of it holds a live claim, or
    a screen unit committed or released (fanned_out). The tasks guide comes then, so the task plan is written while the
    screen units run (TASK_START). False on any error."""
    try:
        groups = json.loads((root / "clone" / "private" / "fanout" / "groups.json").read_text())
        if not isinstance(groups, dict) or not groups:
            return False
        live = live_claims(root)
        return any(f"build-{g}" in live for g in groups) or fanned_out(root)
    except Exception:  # noqa: BLE001
        return False


def fanout_done(root: Path, workflow_only: bool = False) -> bool:
    """Every screen builder unit of the first pass has reported (with workflow_only, every unit owning a recorded
    workflow's screen type: TASK_START's task-builder trigger): no build-<g> unit of fanout's groups.json holds a live
    claim, and each group's build-<g> (or the fix-<g> that took it over) committed (`unit:<unit>`) or released its
    claim, or its build brief is older than CLAIMS_TTL (a unit that died unclaimed, fanout.frame_gaps' "ended"). Why: the tasks
    waited for the fidelity loop (first task-builder near minute 38, up to 83) while the screen fan-out ended near
    minute 26; from here tasks run in the background beside the critics. False before the fan-out and on any error."""
    try:
        groups = json.loads((root / "clone" / "private" / "fanout" / "groups.json").read_text())
        if not isinstance(groups, dict) or not groups:
            return False
        import subprocess
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
                                capture_output=True, text=True, timeout=10).stdout.strip()
        claims = Path(common) / "bench-units" / "claims" if common else None
        released = ({c.name.removeprefix(".released-") for c in claims.iterdir() if c.name.startswith(".released-")}
                    if claims and claims.is_dir() else set())
        log = subprocess.run(["git", "log", "--all", "--format=%s", "-E", "--grep=^unit:(build|fix)-"], cwd=root,
                             capture_output=True, text=True, timeout=10).stdout
        committed = {ln.strip().removeprefix("unit:") for ln in log.splitlines() if ln.strip()}
        live = live_claims(root)
        fan = root / "clone" / "private" / "fanout"

        def reported(g: str) -> bool:
            if f"build-{g}" in live:
                return False
            if {f"build-{g}", f"fix-{g}"} & (released | committed):
                return True
            b = fan / f"build-{g}.md"
            return b.is_file() and time.time() - b.stat().st_mtime > CLAIMS_TTL
        if workflow_only:
            import look_guard
            wf = {t for t, w in look_guard.brief_types(root).items() if w}
            owning = [g for g, ts in groups.items() if isinstance(ts, list) and wf & set(map(str, ts))]
            groups = owning or groups   # no workflow type known: every group
        return all(reported(str(g)) for g in groups)
    except Exception:  # noqa: BLE001
        return False


def live_claims(root: Path) -> dict:
    """{unit: [paths]} of builder units still running (commit_units.sh claims); {} past the finish clock (the
    close-out owns every file) and on any error."""
    sys.path.insert(0, str(HERE.parent / "skills" / "verify-benchmark" / "scripts"))
    try:
        if holds.past_finish(root) or "finish_at" in holds._state(root):
            return {}
        import subprocess
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
                                capture_output=True, text=True, timeout=10).stdout.strip()
        if not common:
            return {}
        sys.path.insert(0, str(HERE.parent / "skills" / "verify-benchmark" / "scripts"))
        import unit_claims
        return unit_claims.live(str(Path(common) / "bench-units" / "claims"), CLAIMS_TTL)
    except Exception:  # noqa: BLE001
        return {}


SHARED_TYPE_MIN = 3  # own recorded strings before shared code counts as a type's screen. A nav or tab label is one
#   string per type, and a page title plus one heading is two; a screen carries its headings, columns and buttons.
#   One type's screen in a shared file is allowed: a small app's home screen often lives in the shell. Two types in
#   shared code are the per-type work the builders own (each reads its type's frames at full size).


def _type_strings_all(root: Path):
    import look_guard
    types = list(look_guard.brief_types(root) or ())
    want = {t: holds.type_strings(root, t) for t in types}
    count: dict[str, int] = {}
    for ws in want.values():
        for w in ws:
            count[w] = count.get(w, 0) + 1
    return types, {t: [w for w in ws if count[w] == 1] for t, ws in want.items()}


def types_in_text(root: Path, text: str, _cache=None) -> set[str]:
    """Types this text shows: SHARED_TYPE_MIN strings only that type's brief quotes, or a `// Tnn` marker with at
    least two of them (a nav that tags each route with its marker and its label is not a screen; a shell can hold
    one own-string hit for two types)."""
    types, own = _cache or _type_strings_all(root)
    low = text.lower()
    out = set()
    marks = set(holds._MARK.findall(text)) & set(types)
    for t in types:
        hits = sum(1 for w in own[t] if w in low)
        if hits >= SHARED_TYPE_MIN or (t in marks and hits >= 2):
            out.add(t)
    return out


def _shared_texts(root: Path) -> dict[Path, str]:
    """{resolved path: text} of app code outside app/screens (server.py and actions/ are not app/)."""
    app, out = (Path(root) / "app").resolve(), {}
    for f in holds.code_files(root):
        try:
            rel = Path(f).resolve().relative_to(app)
        except (ValueError, OSError):
            continue
        if rel.parts[:1] != ("screens",):
            try:
                out[Path(f).resolve()] = Path(f).read_text(errors="replace")
            except OSError:
                pass
    return out


_JS_TOKEN = re.compile(r"(\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/", re.S)
_MARKUP = re.compile(r"<[A-Za-z!/]|\$\{")      # markup or a template expression, in strings too
_CODE = re.compile(r"=>|\bfunction\b|\bclass\s+\w|\bbench\b|innerHTML|\bdocument\b|[\w$\])]\s*\(")  # outside strings
_ROUTE_STR = re.compile(r"[\"'`]/[^\s\"'`]*[\"'`]")


def constants_only(text: str) -> bool:
    """A route-constant table (`ROUTES = {orders: '/patient/:id/orders', ...}`, comments and labels
    allowed): its code, comments removed, has at least one route string and no markup, function, call, bench use or
    DOM access. It registers no screen and draws none, so the shared-file check reads it as 0 screens; a registration
    (bench.screen) in a shared file shadows the builders' screens in the first-match router and is no constants file."""
    code = _JS_TOKEN.sub(lambda m: m.group(1) or "", text or "")
    bare = re.sub(r"\bObject\.freeze\s*\(", "", _JS_TOKEN.sub(lambda m: '""' if m.group(1) else "", text or ""))
    return bool(_ROUTE_STR.search(code)) and not _MARKUP.search(code) and not _CODE.search(bare)


def shared_types(root: Path, extra: str = "", target: Path | None = None, result: str | None = None) -> set[str]:
    """Types whose screen code sits in app/ outside app/screens: on disk, with `target`'s text replaced by `result`
    (the file as the write leaves it), plus `extra`. Why: a build can write every screen into one file such as
    app/app.js, which a fan-out hold that knows only app/screens paths never sees."""
    cache = _type_strings_all(root)
    if not cache[0]:
        return set()
    texts = _shared_texts(root)
    if target is not None and result is not None:
        texts[Path(target).resolve()] = result
    texts = {k: v for k, v in texts.items() if not constants_only(v)}  # a route-constant file shows 0 types
    return types_in_text(root, "\n".join(list(texts.values()) + [extra]), cache)


SHARED_STANDIN = "_sharedtypes_"
_LAST_SHARED: dict = {}


def _shell_held(root: Path) -> bool:
    """The shell unit's stop is held RED (its --final released the claim; it is still fixing the shell and the seed)."""
    try:
        sys.path.insert(0, str(FANOUT_SCRIPT.parent))
        import fanout
        age = fanout.shell_holding(holds.get(root, fanout.SHELL_KEY))
        return age is not None and age <= fanout.SHELL_STALE_S
    except Exception:  # noqa: BLE001
        return False


NOTE_SUFFIXES = {".md", ".txt"}   # the lead's own planning notes outside the app tops are no app file


def _shell_state(root: Path) -> str:
    """fanout.shell_status: running, done, lead (it failed SHELL_TRIES times), or open; 'error' on any error."""
    try:
        sys.path.insert(0, str(FANOUT_SCRIPT.parent))
        import fanout
        return fanout.shell_status(root, live_claims(root))
    except Exception:  # noqa: BLE001
        return "error"


def shell_refusal(root: Path, p: Path, bash: bool = False) -> str | None:
    """A main-thread write to an app file (anything the app serves or runs: server code, the seed, actions, static,
    screens; held_write's set less planning notes) before unit build-shell has committed. Why: a lead that writes
    the shell or the seed itself fills its context before the fan-out, and the shell unit's privacy and seed checks
    never see the files it wrote. Open once fanout.shell_status reads done (the shell unit passed its stop checks, or
    screen units already committed) or lead (two shell units failed: fanout.py hands the shell to the lead). Solo
    builds only, never past the finish clock, open for good after ESCAPE refusals."""
    if not held_write(root, p, bash=bash) or not _solo(root):
        return None
    rel = Path(p).resolve().relative_to(Path(root).resolve())
    if rel.suffix.lower() in NOTE_SUFFIXES and rel.parts[0] not in APP_TOP:
        return None
    if _open(root, "shell") or holds.past_finish(root):   # the cheap checks first: past_finish reads the spend file
        return None
    if (state := _shell_state(root)) in ("done", "lead"):
        _set_open(root, "shell", f"build-shell {state}")   # for good: no git call on every later app write
        return None
    if state == "error":   # fail open, and ask again next time
        return None
    n = _refuse(root, "shell")
    if not n:
        return None
    if state == "running":
        return (f"writes {rel}, an app file, while unit {SHELL_UNIT} writes the shell and the seed: it builds them from "
                "your stage-1 notes, and its stop runs the seed check and the privacy scans on its commit. Meanwhile "
                "plan the tasks (clone/private/task_plan.md, its work table first) and finish clone/ notes; when it reports, run fanout.py again and spawn the screen "
                f"units it prints. The app files are yours once it has committed (refusal {n} of {ESCAPE}).")
    return (f"writes {rel}, an app file, before unit {SHELL_UNIT} has committed: that unit writes the shell (server, "
            "page shell, nav and header) and the seed from your stage-1 notes, and its stop checks the seed and "
            "privacy on its commit. Finish the stage-1 notes (clone/private/layout.md, clone/trace/screens.md), commit "
            f"them, then run `python3 {FANOUT_SCRIPT} <project>` and claim and spawn {SHELL_UNIT} as it prints. The "
            "app files are yours once it has committed; if it fails twice, fanout.py hands the shell and the seed to "
            f"you (refusal {n} of {ESCAPE}).")


def fanout_refusal(root: Path, p: Path) -> str | None:
    """One thread cannot hold every key frame (a compaction drops frames read late): in a solo build unit build-shell
    writes the shell and the seed (shell_refusal holds the main thread's app writes until it commits), the main thread
    writes the tasks, and background builders write the screens. A main-thread write to app/screens/ is refused (a) before
    fanout.py has run, ESCAPE refusals at most, and (b) while a running builder unit claims that file (its claim ends
    at the unit's commit or after CLAIMS_TTL). Never past the finish clock."""
    rel = _screen_file(root, p)
    if rel is None or not _solo(root) or holds.past_finish(root):
        return None
    claims = live_claims(root)
    import unit_claims
    if (u := unit_claims.owner(rel, claims)) and (n := _refuse(root, f"claim:{u}")):
        return (f"edits {rel}, which builder unit {u} owns while it runs (refusal {n} of {ESCAPE}; a unit that died "
                "lapses 20 minutes after its last commit; if it died, take its files over with commit_units.sh --final <unit> <its files>). Work on what no unit owns (the seed, the "
                "shell, golden paths and tasks); its report lists the questions for you. The file is yours again "
                "once the unit commits.")
    if fanned_out(root) or _open(root, "fanout"):
        return None
    # a builder past the claim TTL before its first commit is still running (no unit:build-* commit
    # exists, or fanned_out would be True): any build-* claim file, whatever its age
    import unit_claims as _uc
    try:
        import subprocess
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
                                capture_output=True, text=True, timeout=10).stdout.strip()
        every = _uc.live(str(Path(common) / "bench-units" / "claims"), ttl=1e12) if common else {}
    except Exception:  # noqa: BLE001
        every = claims
    running = sorted(u for u in {**claims, **every} if u.startswith("build-") and u != SHELL_UNIT)
    shell = SHELL_UNIT in {**claims, **every} or _shell_held(root)
    n = _refuse(root, "fanout")
    if not n:
        return None
    if Path(p).name.startswith(SHARED_STANDIN):
        f, ts = _LAST_SHARED.get("file", "the app"), _LAST_SHARED.get("types", [])
        return (f"adds to {f} while the app code outside app/screens already shows the screens of {len(ts)} types "
                f"({', '.join(ts[:8])}): those screens are the builders' work, each reading its type's frames at "
                "full size, and one thread reading every frame runs out of context before it has read the key frames. "
                f"Commit now, run `python3 {FANOUT_SCRIPT} <project>` and do what it prints (claim each unit, spawn its "
                f"builder in the background). The builders write each type's screen in app/screens/ and never edit {f}; "
                f"once a builder commits, delete that type's code from {f} so one copy renders. Meanwhile work on the "
                f"seed, golden paths and tasks (refusal {n} of {ESCAPE}).")
    if running:  # builders spawned but not yet committed; the fan-out text below would re-spawn them
        return (f"writes a screen file while builder units {', '.join(running)} are running: the screens are theirs "
                "(do not run fanout.py or spawn builders again). Work on what no unit owns: the seed records, the shell, "
                "golden paths and tasks; each builder reports by itself when it is done "
                f"(refusal {n} of {ESCAPE}).")
    if shell:  # the shell unit is writing the shell and the seed; the screen units come after its commit
        return (f"writes a screen file while unit {SHELL_UNIT} writes the shell and the seed: the screens are the "
                f"screen units' work, spawned after its commit. When it reports, run `python3 {FANOUT_SCRIPT} "
                "<project>` again and spawn the screen units it prints; meanwhile plan the tasks (clone/private/task_plan.md) "
                f"(refusal {n} of {ESCAPE}).")
    return (f"writes a screen file before the fan-out. In a solo build background builders write the screens, each "
            "reading every frame of its types at full size with the exact-text checklists, while you coordinate: one "
            "thread reading ~280 frames runs out of context and minutes before it has read the key frames. Write "
            f"clone/trace/screens.md, commit, then run `python3 {FANOUT_SCRIPT} <project>` and do what it prints: it "
            f"spawns {SHELL_UNIT} (the shell and the seed) first, and the screen units once that unit has committed "
            "(claim each unit, spawn its builder in the background). You write the shell and the seed yourself only "
            "when fanout.py says the shell unit failed twice (the fan-out counts once a screen builder has committed; "
            f"groups.json alone is not a fan-out) (refusal {n} of {ESCAPE}).")


# ---------------------------------------------------------------- first pass
def first_pass_open(root: Path) -> bool:
    """True once the first-pass hold has opened (or for a non-solo clone): the scoreboard's ranking reads it."""
    try:
        return not _solo(root) or _open(root, "first_pass")
    except Exception:  # noqa: BLE001
        return True


def unbuilt_types(root: Path) -> list[str]:
    """Types with no code for this hold: no `// Tnn` marker in app/, or a marker with none of the type's recorded
    interface strings anywhere in the app text (the hold asks only that each type was written; the reach walk and
    the compare sheets show how well)."""
    import look_guard
    types = look_guard.brief_types(root)
    if not types:
        return []
    files, out, every, seed, shared = holds.marker_files(root), [], None, "", {}
    try:
        import worklist
        waived = worklist.not_built(root)  # a type STATUS.md names Not built, with its reason
    except Exception:  # noqa: BLE001
        waived = set()
    for t in types:
        if t in waived:
            continue
        if t not in files:
            out.append(t)
            continue
        want = holds.type_strings(root, t)
        if not want or any(w in text for text in files[t] for w in want):
            continue
        # recorded strings can sit in the seed or in shared files, and counting any string anywhere lets bare
        # markers plus the seed pass: a string only this type's brief quotes counts in any code file; the seed counts only when a file holding
        # the marker is real code (MIN_CODE_LINES), not a list of markers.
        if every is None:
            every, seed = holds.app_text(root), _seed_text(root)
            shared = {}
            for u in types:
                for w in holds.type_strings(root, u):
                    shared[w] = shared.get(w, 0) + 1
        own = [w for w in want if shared.get(w, 0) == 1]
        if any(w in every for w in (own or want)):
            continue
        if any(w in seed for w in want) and any(_code_lines(x) >= MIN_CODE_LINES for x in files[t]):
            continue
        out.append(t)
    return out


MIN_CODE_LINES = 20


def _code_lines(text: str) -> int:
    """Lines of a file that are not blank and not a comment."""
    return sum(1 for ln in text.splitlines() if ln.strip() and not re.match(r"\s*(//|#|/\*|\*|<!--)", ln))


SEED_SUFFIX = {".json", ".js", ".mjs", ".py", ".csv", ".txt", ".md", ".yaml", ".yml", ".sql"}  # no images


def _seed_text(root: Path, cap: int = 4_000_000) -> str:
    """Lower-cased text of the seed (data/), at most cap characters."""
    parts, n = [], 0
    d = root / "data"
    if d.is_dir():
        for f in sorted(d.rglob("*")):
            if n >= cap or not f.is_file() or f.stat().st_size > cap or f.suffix.lower() not in SEED_SUFFIX:
                continue
            try:
                t = f.read_text(errors="ignore").lower()
            except OSError:
                continue
            parts.append(t)
            n += len(t)
    return "\n".join(parts)


def unread_key_frames(root: Path) -> dict[str, list[str]]:
    """{type: its key frames still unread (every one its brief lists)}, types with none left omitted."""
    import look_guard
    out = {}
    for t in look_guard.brief_types(root):
        frames = list(dict.fromkeys(p for fs in look_guard.screen_frames(root, t) for p in fs))
        left = look_guard.unread(root, frames)
        if left:
            out[t] = left
    return out


def _bare(cmd: str) -> str:
    try:
        from guard import strip_heredocs
        return strip_heredocs(cmd or "")
    except Exception:  # noqa: BLE001
        return cmd or ""


def first_pass_refusal(cmd: str, root: Path) -> str | None:
    """Why a reach walk or full check must wait for the first pass, or None."""
    cmd = _bare(cmd)
    if not CHECK_CMD.search(cmd or "") or not _solo(root) or _open(root, "first_pass") or holds.past_finish(root):
        return None  # past the finish clock no hold refuses the close-out
    if fast_only(cmd):
        return None
    if re.search(r"\s(?:--help|-h)\b", cmd):  # read_guard sends the model to `<script> --help`
        return None
    import look_guard
    types = look_guard.brief_types(root)
    if not types:
        return None
    left, frames = unbuilt_types(root), unread_key_frames(root)
    # backstop: a write the survey hold could not see (a generator script, tar, git apply) still meets
    # this hold: the sheets must be read too, not only the key frames
    sheets = [p for p in look_guard.unread(root, look_guard.gate_paths(root))]
    if sheets:
        frames = dict(frames, survey=sheets)
    if not left and not frames:
        _set_open(root, "first_pass", "every type has code and every key frame is read")
        return None
    # the reach walk alone runs once every recorded workflow's screen types have code, or once tasks are due (a
    # built screen linked only from a field no record has is otherwise never seen)
    if re.search(r"\breach\.py\b", cmd) and (not any(types.get(t) for t in left) or holds.tasks_due(root, None, None)):
        return None
    n = _refuse(root, "first_pass")
    if not n:
        return None
    order = lambda t: (not types.get(t), t)  # noqa: E731  (workflow types first)
    left = sorted(left, key=order)
    parts = []
    if left:
        more = f" (first {SHOW} of {len(left)})" if len(left) > SHOW else ""
        parts.append(f"{len(left)} recorded screen type(s) have no code{more}: " + ", ".join(left[:SHOW]))
    if frames:
        paths = list(dict.fromkeys(p for t in sorted(frames, key=order) for p in frames[t]))
        more = f" (first {SHOW} of {len(paths)})" if len(paths) > SHOW else ""
        parts.append(f"{len(frames)} type(s) were written without their key frames read{more}: " + ", ".join(paths[:SHOW]))
    return ("runs a reach walk or full check before the first pass is complete: " + "; ".join(parts) + ". Finish the pass "
            "first: each type from its brief (clone/private/brief/<type>.md) with its key frames open at full size "
            "(Read them; copy the exact text, columns, panels, tabs and order they show), marked `// Tnn`, workflow "
            "types first. Why: a reach walk of a half-built app measures nothing you keep and costs minutes, and a screen "
            "written from the brief text or a thumbnail comes out generic (it loses the panels and dialogs its "
            "frames show). Smoke-test with curl or one page load meanwhile. This hold opens once every type has code "
            f"and every key frame is read (refusal {n} of {ESCAPE}).")


# ---------------------------------------------------------------- fidelity review
# The review (critics in parallel compare every screen with its recording at full size) is not optional: left
# optional, it never runs, every reach item outranks it on the scoreboard, and the build spends its minutes in checks
# instead of app code. The hold: after REVIEW_AFTER reach walks or full checks
# past the first pass, the next one waits until the review has run once (clone/private/review/diffs_*.md exist).
REVIEW_ESCAPE = 5  # refusals, then the hold opens for good (bounded: never a trap)
# Visual first, then workflows and tasks. Counting runs at PreToolUse would spend the count on mistyped or
# instantly failing walks, and the refused walk could be the one that writes screens.md, so the review holds from
# the FIRST reach walk or full check after the first pass, so it is the first thing a complete pass
# leads to; its text says to list each type's screen in clone/trace/screens.md first (review_pairs pairs from it).


def fast_only(cmd: str) -> bool:
    """True when every check in the command is quick_check.py --fast (each simple command judged on its own:
    `quick_check.py --fast; reach.py ...` is no fast-only command)."""
    parts = [c for c in re.split(r"\|\||&&|[;|\n]|(?<![>&])&(?!>)", cmd or "") if CHECK_CMD.search(c)]
    return bool(parts) and all(FAST_ONLY.search(c) and not REACH_CMD.search(c) for c in parts)


def review_done(root: Path) -> bool:
    """True once every group index.md lists has its diffs_<G>.md (one critic per group); False with no index."""
    rev = root / "clone" / "private" / "review"
    try:
        groups = re.findall(r"^## Group (\w+)\b", (rev / "index.md").read_text(errors="ignore"), re.M)
    except OSError:
        return False
    def written(f: Path) -> bool:   # an empty diffs file is no review
        try:
            # the critic brief's own lines (`- <recording> | <clone> | <selector>`, `- no visible
            # difference`, `T01: 6 items`), checkboxes once applied, or a lone "none" line
            return bool(re.search(r"(?mi)^\s*-\s+\S|^\s*T\d+\s*:\s*\d+\s+items?\b|^\s*none\s*\.?\s*$",
                                  f.read_text(errors="ignore")))
        except OSError:
            return False
    return bool(groups) and all(written(rev / f"diffs_{g}.md") for g in groups)


REVIEW_SPEND = 0.8
FIX_CMD = re.compile(r"\bfanout\.py\b[^|;&\n]*\s--fix\b")


def review_due(root: Path) -> bool:
    """The fidelity review is due: a solo build whose first pass opened, or where every recorded type has code, and
    whose review has neither run nor been let go. An unread key frame never holds the review back: a build with one
    frame unread never opened the first pass, so its review never armed and no critic ran."""
    try:
        if not _solo(root) or _open(root, "review") or review_done(root):
            return False
        if _open(root, "first_pass"):
            return True
        import look_guard
        return bool(look_guard.brief_types(root)) and not unbuilt_types(root)
    except Exception:
        return False


def review_refusal(cmd: str, root: Path) -> str | None:
    """Why a reach walk, a full check or the fix pass (fanout.py --fix, which applies the critics' items) must wait for
    the fidelity review, or None."""
    cmd = _bare(cmd)
    if review_done(root) and _solo(root) and not _open(root, "review"):
        _set_open(root, "review", "the fidelity review ran")
    if (not (CHECK_CMD.search(cmd or "") or FIX_CMD.search(cmd or "")) or not review_due(root)
            or holds.past_finish(root)):
        return None
    if fast_only(cmd):
        return None
    if re.search(r"\s(?:--help|-h)\b", cmd):
        return None
    sp = holds.spend(root)   # past REVIEW_SPEND of the run's spend the hold opens (critics cost; DONE must fit the cap)
    if sp and float(sp.get("cost_usd") or 0) >= REVIEW_SPEND * float(sp["cap_usd"]):
        _set_open(root, "review", "most of the run's spend used")
        return None
    n = _refuse(root, "review")
    if not n or n > REVIEW_ESCAPE:
        _set_open(root, "review", f"escape after {REVIEW_ESCAPE} refusals")
        return None
    guide = HERE.parent / "skills" / "clone-from-videos" / "references" / "fidelity_review.md"
    rp = HERE.parent / "skills" / "clone-from-videos" / "scripts" / "review_pairs.py"
    return (f"VISUAL FIRST: every recorded type has code, so the fidelity review comes before any reach walk, full check or fix pass "
            f"({guide}). 1 make sure clone/trace/screens.md has a `sNNN | /route | description` line for every "
            f"recorded type (review_pairs pairs from it); 2 `python3 {rp} .` (foreground); 3 ONE message with one "
            "Agent call per group in clone/private/review/index.md (subagent_type bench-clone:critic; if that type is "
            "unknown, general-purpose with the same brief; run_in_background: true), the critic brief from that file; "
            "keep building while they run (seed records, tasks, frame comparisons), never wait on them; 4 as each "
            "reports, apply every item in the app, mark each, commit. Why: no check compares your screens with the recording at "
            "full size; fresh critics see the panels, tabs, columns, colours and filled records a long build loses. "
            f"Reach walks, full checks and fanout.py --fix open again once every group's diffs_<G>.md exists (refusal {n} of "
            f"{REVIEW_ESCAPE}); quick_check.py --fast stays open.")


# Checks run back to back can take most of a build's minutes (reach ~5 min, gates up to 10, a full quick_check up to
# 7), leaving minutes for app code, so a hard bounded rule: a full check (reach, quick_check; never gates) starts at most once per PACE_GAP_S; quick_check --fast stays open,
# and the close-out (past the finish line) and subagents are never paced. Bounded: PACE_ESCAPE refusals, then the
# next full check runs and starts a new window.
PACE_GAP_S = 15 * 60
PACE_ESCAPE = 3


_CHECK_FAILED = re.compile(r"(?m)^usage: .*$[\s\S]*?\berror: |Traceback \(most recent call last\)|"
                           r"No such file or directory|command not found|(?i:^exit(?: code)?:? (?:[2-9]|[1-9]\d+)$)|^RESULT: ERROR")


def pace_failed(cmd: str, response, root: Path, failed: bool = False) -> bool:
    """A check that never ran must not hold back its retry: a full check that exited on an error (PostToolUseFailure, a
    usage/error line, a traceback, a missing file) does not open a pace window; True when one was cleared."""
    cmd = _bare(cmd)
    if not (CHECK_CMD.search(cmd or "") and not fast_only(cmd)):
        return False
    text = response if isinstance(response, str) else "\n".join(
        str(v) for v in (response.values() if isinstance(response, dict) else [response]))
    # reach and quick_check exit 1 on a finished RED (PostToolUseFailure fires on it), so only crash
    # text with no RESULT line clears the window; `failed` alone never does
    if re.search(r"(?m)^RESULT: (?:RED|GREEN|WARN)", text or "") or not _CHECK_FAILED.search(text or ""):
        return False
    out = {}

    def step(old):
        old = old if isinstance(old, dict) else {}
        last = old.get("last")
        if isinstance(last, (int, float)) and 0 <= _now() - last < PACE_GAP_S:
            out["cleared"] = True
            return {"n": 0}
        return old
    holds.update(root, "check_pace", step)
    return bool(out)


PACE_SHOW = 12   # lines of the cached result a pace refusal carries
RESULT_LINE = re.compile(r"^(RESULT|RED|GREEN|YELLOW|WARN)\b")


def last_result(root: Path, cmd: str) -> str:
    """The cached last result of the paced check, for its refusal: the newest reach-*.log for a reach walk, else the
    newest full quick-*.txt (no -fast), named with its age and its RESULT/RED/... lines (at most PACE_SHOW; its last
    lines when it has none). Why: a bare refusal drew a retry of the same check (~94 a build set); the result the
    retry wanted is already on disk. A line saying none is on disk yet when there is none."""
    try:
        ev = root / "clone" / "evidence"
        reach = bool(re.search(r"\breach\b", cmd or ""))
        files = [f for f in ev.glob("reach-*.log" if reach else "quick-*.txt") if reach or "-fast" not in f.stem]
        if not files:
            return "No full result is on disk yet: the check that started reports by itself when it ends. "
        f = max(files, key=lambda p: p.stat().st_mtime)
        lines = [ln.rstrip()[:200] for ln in f.read_text(errors="replace").splitlines() if ln.strip()]
        keep = [ln for ln in lines if RESULT_LINE.match(ln)] or lines[-8:]
        more = f" (first {PACE_SHOW} of {len(keep)} lines)" if len(keep) > PACE_SHOW else ""
        age = max(0.0, _now() - f.stat().st_mtime) / 60
        return (f"Its last result stands until then; do not re-run it now. clone/evidence/{f.name}, {age:.0f} min "
                f"old{more}:\n" + "\n".join(keep[:PACE_SHOW]) + "\n")
    except Exception:  # noqa: BLE001
        return ""


def pace_refusal(cmd: str, root: Path) -> str | None:
    """Why a full check must wait for the check pace, or None (and the start is recorded)."""
    cmd = _bare(cmd)
    # gates.py (the hard gates DONE needs on HEAD) is never paced, nor anything once a DONE line is written
    heavy = bool(CHECK_CMD.search(cmd or "") and not fast_only(cmd))
    parts = [c for c in re.split(r"\|\||&&|[;|\n]", cmd or "") if CHECK_CMD.search(c)]
    if (not heavy or any(re.search(r"\s(?:--help|-h)\b", c) for c in parts) or not _solo(root)
            or holds.past_finish(root) or holds.done_files(root)):
        return None
    now, out = _now(), {}

    def step(old):
        old = old if isinstance(old, dict) else {}
        last, n, at = old.get("last"), int(old.get("n") or 0), old.get("at")
        if isinstance(last, (int, float)) and 0 <= now - last < PACE_GAP_S and n < PACE_ESCAPE:
            same = isinstance(at, (int, float)) and 0 <= now - at < ESCAPE_GAP_S   # one message's parallel calls
            out.update(ago=now - last, left=last + PACE_GAP_S - now, n=n if same else n + 1)
            return {"last": last, "n": out["n"], "at": at if same else now}
        return {"last": now, "n": 0}
    holds.update(root, "check_pace", step)
    if not out:
        return None
    return (f"CHECK PACE: a full check (reach, quick_check without --fast) started {out['ago'] / 60:.0f} min ago; "
            f"the next opens in {max(out['left'], 0) / 60:.0f} min (refusal {out['n']} of {PACE_ESCAPE}; then it runs). "
            + last_result(root, cmd) + "Spend these minutes building: open a screen next to its key frame and fix what differs (panels, columns, "
            "filled records, colours, spacing), apply open critic items, fill seed records, write or deepen tasks. "
            "quick_check.py . --fast (tasks and state) stays open. Why: a full check takes 5-10 minutes and "
            "reports nothing new until the app has changed; the minutes are worth more spent on the app.")


# ---------------------------------------------------------------- the opening card
# the run rules every solo build sees at its start (quick_prepare's last lines) and at every resume or compact
# (session_context's card). Builds stop to ask or to report even when the playbook says nobody answers, so the rule
# opens the card the build acts on, every session.
GOAL = holds.GOAL   # the one shared goal paragraph (holds.GOAL), verbatim
RUN_RULES = (GOAL + " RUN RULES (unattended build): nobody reads a summary or answers a question, and no permission is needed "
             "for anything in this folder. Never stop before State: DONE, never ask, never end a turn with a status "
             "report. Where you would ask, take the recording-faithful default, note it under Open questions in "
             "STATUS.md and go on. State: DONE follows the playbook's Done (every type built and reachable from /, a passing task per recorded "
             "workflow, the full task check with no task RED, the two hard gates GREEN); from FINISH NOW you close out and write it, then Complete: no with the types still open, and the rest under Open questions. Run long checks (reach.py, gates.py, "
             "the full quick_check.py) as background tasks (Bash run_in_background) and keep building while they run "
             "(one reach or full quick_check start per 15 minutes; at FINISH NOW the gates run in the foreground); never end a turn while a background task you started is running: in this "
             "headless run the session then sits idle until it ends. "
             "Start a dev server detached: `nohup python3 server.py --port N > clone/.server.log 2>&1 & echo $! > "
             "clone/.server.pid`; stop it with `kill $(cat clone/.server.pid)` or `lsof -ti :N | xargs kill`.")
ORDER = ("ORDER (visual first, then workflows and tasks; hooks hold 1, 3 and 4): 1 survey: Read the recordings' "
         "timeline sheets and the type sheets (many Reads per message) with the trace notes; open a full-size frame "
         "yourself only where a sheet cannot settle a design question: the units read their own screens' frames at full "
         "size, and every image you read stays in your context for the whole build; 2 design the whole app once, in "
         "one long think (every type, the shared shell, the data each list shows); 3 first pass IN PARALLEL: you write "
         "clone/private/layout.md and clone/trace/screens.md, commit, then `fanout.py <project>`: unit build-shell "
         "writes the shell and the seed first (your app writes wait for its commit), then 2-6 "
         "background bench-clone:builder units (about 45 recorded frames each) write every recorded type from every frame and checklist while you "
         "plan the tasks and draft golden paths for task-builders (quick_check.py --fast and curl are fine meanwhile); 4 the fidelity "
         "review before any reach walk: review_pairs.py, critics in parallel, shared items yourself, `fanout.py <project> "
         "--fix` units for the rest, commit; 5 the seed items, one reach walk "
         "(reach.py in the background while you build), unreached workflow screens, the critics' open items; 6 the per-screen loop on the "
         "first workflow screens (compare_sheet --pair, fix every visible difference, commit); 7 the tasks "
         "(write-tasks skill: a task per recorded workflow, then as many distinct ones as the recordings support), task_lint and the task check, then the rest of the loop; 8 Next says what is open: keep working until "
         "it lists nothing, then the hard gates and State: DONE. Most minutes go to app code: run a full check at a "
         "stage's end, not after every edit.")


CARD_RULES = (GOAL + " RUN RULES: unattended; never ask, never stop before State: DONE, no status reports. Long checks in "
              "the background while you keep building (one reach or full quick_check per 15 minutes; gates in the foreground only at FINISH NOW), dev servers detached (nohup). "
              "The playbook below has the order.")


def card_lines(root: Path, full: bool = False, compact: bool = False) -> list[str]:
    """The opening card for a solo build: the run rules, the order, and what each open hold still needs (every unread
    survey path when full, else a count). compact: one short rules line (the session card's first part stays
    under Claude Code's 10,000-character hook limit). [] for a non-solo clone or on any error."""
    try:
        import look_guard
        if not _solo(root):
            return []
        out = [CARD_RULES] if compact else [RUN_RULES, ORDER]
        if not look_guard.brief_types(root):
            return out
        if not _open(root, "survey"):
            left = look_guard.unread(root, survey_paths(root))
            # the lead reads the sheets; the full-size frames are the units' reads (build-shell opens one per type)
            sheets = {str(p) for p in look_guard.timeline(root)} | {
                str(p) for p in (root / "clone" / "private" / "sheets").glob("types_*.jpg")}
            mine = [x for x in left if str(root / x) in sheets or x in sheets]
            frames = len(left) - len(mine)
            if mine:
                out.append(f"SURVEY NOW (app writes wait): {len(mine)} sheet(s) unread" + (
                    ", Read all of them:\n" + "\n".join(mine) if full else
                    f" (first: {mine[0]}; the full list: python3 {HERE / 'opening.py'} {root})"))
            if frames:
                out.append(f"{frames} full-size frame(s) on the survey list: the units read them (build-shell one per "
                           "type), so they stay out of your context; open one yourself only for a design question a "
                           "sheet cannot settle.")
        if not _open(root, "first_pass"):
            nb, fr = unbuilt_types(root), unread_key_frames(root)
            if nb or fr:
                out.append(f"FIRST PASS (reach walks wait): {len(nb)} type(s) without code"
                           + (f" ({', '.join(nb[:12])})" if nb else "") + f", {len(fr)} type(s) with key frames unread.")
        return out
    except Exception:  # noqa: BLE001
        return []


if __name__ == "__main__":
    import os
    from session_context import clone_root
    r = clone_root(sys.argv[1] if len(sys.argv) > 1 else os.getcwd())
    print("\n".join(card_lines(r, full=True)) if r else "not a clone")
