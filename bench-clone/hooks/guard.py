#!/usr/bin/env python3
"""PreToolUse guard for bench-clone projects (a directory with clone/config.json at or above cwd).

Blocks, with the reason on stderr (exit 2), the Bash commands that cost the earlier clones work or a machine:
  - kills by pattern (pkill, killall, kill $(pgrep ..)): one malformed pkill signalled ~163 processes;
  - deletion (rm, git clean -f, git reset --hard, git checkout/restore .): move aside instead; an `rm` whose every
    path is under .trash/ (where the guard sends them) is allowed;
  - git add -A / . and commit -a: swept other sessions' files into a PR;
  - AI attribution lines in commits or PR text: had to be scrubbed from published history;
  - foreground waits (sleep > 20 s, or an until/while/for loop that sleeps) sent with Bash's `timeout` (up to 10 min)
    and without run_in_background: such a wait blocks the session for its whole length; a wait without `timeout` is
    a Monitor call or ends at the 2-minute default, and passes, unless BASH_DEFAULT_TIMEOUT_MS is over 2 minutes
    (then it is a foreground wait too);
  - from a subagent only (the hook input carries `agent_id`, which Claude Code sets only inside a subagent): any git
    call but the read-only status, diff, log, show, rev-parse, ls-files, grep and blame (default deny, read from
    shlex-split simple commands, through env/command/nice/timeout wrappers; git anywhere inside sh -c, bash -c,
    eval, xargs or an interpreter's string or heredoc is refused, as are -c/--config-env, GIT_* variables,
    --output/--ext-diff/--textconv, --no-verify, and a command word built from $ or a backtick). Helpers share
    one checkout and commit only through commit_units.sh (lock + owned paths); a raw `git add` would put files into
    the index every unit shares, and a checkout or reset would rewrite their work.
  - look_guard.py: a write under app/ (redirect, tee, sed -i, cp/mv, heredoc, python/node write) before
    every type sheet and the workflow types' first full-size frames were Read, or one that adds a `// Tnn` marker
    before that type's frames were Read; and any copy of a recorded image (frames, tiles, sheets, steps) into app/.
A blocked compound command (several commands, or a heredoc that writes a file and then a blocked command) says that
nothing in it ran: a build lost a batch of screens written in the same call as an `rm`.
Heredoc bodies written to files are not commands and are not matched; a heredoc fed to an interpreter
(bash/sh/zsh/python3 - <<, ... | bash) runs its body, so that body is matched.
Fails open on its own errors so a broken guard never blocks the session.
"""
import json
import os
import re
import shlex
import sys
from pathlib import Path

RULES = [
    (r"\bpkill\b|\bkillall\b|\bkill\b[^|;&]*\$\(\s*pgrep|\bpgrep\b[^|;&]*\|\s*xargs\s+kill",
     "kills by pattern. Kill one process you started, by PID: `kill <pid>`."),
    (r"(^|[\s;&|(])(mv|rm|unlink)\s+(-\S+\s+)*(\./)?tasks/?(\s|$)|(^|[\s;&|(])ln\s+(-\S+\s+)*(-[a-zA-Z]*f[a-zA-Z]*|--force)\s+(-\S+\s+)*\S+\s+(\./)?tasks/?(\s|$)",
     "moves, removes or replaces the workspace's tasks link (tasks -> clone/tasks, the request's tasks/<id>): the benchmark reads its "
     "tasks there, so it stays, committed. Leave it as it is."),
    (r"(^|[\s;&|(])rm(\s|$)|\bgit\s+clean\s+-\S*f|\bgit\s+reset\s+--hard\b|\bgit\s+(checkout|restore)\s+(--\s+)?\.(\s|$)"
     r"|\bfind\b[^|;&]*\s-delete\b",
     "deletes work. Move the path aside instead: `mkdir -p .trash && mv <path> .trash/` (.trash/ is git-ignored, "
     "so it never ships, and `rm` of paths under .trash/ is allowed)."),
    (r"\bgit\s+add\s+(-A|--all|\.)(\s|$)|\bgit\s+commit\b[^|;&]*\s(-[a-zA-Z]*a[a-zA-Z]*|--all)\b",
     "stages everything. `git status`, then `git add <explicit paths>`."),
    (r"(\bgit\s+commit\b|\bgh\s+pr\s+(create|edit)\b)[\s\S]*(Co-Authored-By:\s*Claude|Generated with \[?Claude|noreply@anthropic\.com)",
     "adds AI attribution to a commit or PR. Remove the attribution line."),
]
RM_RULE, ATTRIBUTION_RULE = 2, 4   # RULES positions the check below treats specially
WAIT_WHY = ("waits in the foreground (sleep over 20 s, or a loop that sleeps until something happens). "
            "Run a long check with Bash run_in_background and keep building while it runs; its result arrives as a "
            "notification. Never wait on it.")
# A build that runs full checks as background tasks and ends its turn sits idle (headless claude -p then waits for
# the notification), and a server.py started as a background task notifies only when it dies, so the session can sit
# on nothing for half an hour.
# only a run of the script (an interpreter, uv run, ./ or -m), never `grep reach.py STATUS.md`
BG_CHECK = re.compile(r"(?:\bpython[\d.]*\b|\buv\s+run\b|\./)[^|;&\n]*?(?:^|[\s/'\"])(reach|quick_check)\.py\b"
                      r"|^\s*(?:\S*/)?(reach|quick_check)\.py\b|-m\s+(reach|quick_check)\b")
# a node server too; detached ones (nohup, setsid, disown, `( ... & )`) pass
BG_SERVER = re.compile(r"\bserver\.py\b|\bhttp\.server\b|\bnpm\s+(run\s+)?(dev|start)\b|\bnpx\s+(next|vite)\b"
                       r"|\buvicorn\b|\bflask\s+run\b|\bnode\s+\S*(server|app|index|main)\.[mc]?js\b")
BG_CHECK_WHY = ("runs a check as a background task. In this headless run, ending a turn with it open leaves the "
                "session idle until it ends. Run it in the foreground with the Bash "
                "timeout at 600000 and act on its result.")
BG_SERVER_WHY = ("starts a dev server as a background task. A server never ends, so in this headless run the session "
                 "sits idle after your turn until it dies. Start it detached instead: "
                 "`nohup python3 server.py --port N > clone/.server.log 2>&1 & echo $! > clone/.server.pid`, and stop "
                 "it with `kill $(cat clone/.server.pid)` or `lsof -ti :N | xargs kill`.")


def background_refusal(cmd: str) -> str | None:
    """A check or a dev server sent with run_in_background (see BG_CHECK above)."""
    body = strip_heredocs(cmd)
    # a check runs in the background while the build keeps working (foreground checks can block most of a build's
    # minutes); the held stop (build_hold.continue_stop) keeps a turn from ending on it, which would otherwise leave
    # the session idle. Dev servers still go detached.
    # detached = sent to the background with & (nohup ... &, or ( ... & )); a word alone is not
    if BG_SERVER.search(body) and not re.search(r"(?<!&)&(?!&)\s*(?:\)|;|$|\n|echo\b|disown\b|sleep\b|curl\b|until\b)", body):
        return BG_SERVER_WHY
    return None
MAX_SLEEP_S = 20
# an interpreter's sleep is a foreground wait too (`python3 -c "import time; time.sleep(150)"` waiting on a
# background check can eat a large share of a run). Only code an interpreter runs is
# read: a `python -c` / `node -e` argument or a heredoc fed to one; a file written by `cat > x.py <<EOF`, a grep
# pattern or a commit message that names a sleep is no wait. A node setTimeout counts unless it is an exit timer; ms -> s.
INTERP_SLEEP = re.compile(r"(?<![\w.])(?:time\.|asyncio\.|\w+\.)?sleep\(\s*([^()]*(?:\([^()]*\)[^()]*)*)\)"
                          r"|\bsetTimeout\((?![^,]*exit)[^,]*,\s*([^),]+)\)|\bwaitForTimeout\(\s*([^)]+)\)"
                          r"|\bwait_for_timeout\(\s*([^)]+)\)")
INTERP_ARG = re.compile(r"\b(?:python[\d.]*|node|perl|ruby)\b[^|;&\n]*?\s-[ceE]\s+(?:'([^']*)'|\"((?:[^\"\\\\]|\\\\.)*)\")")
# the other ways code waits. Event().wait(120), select(..., 120),
# subprocess sleep, perl/ruby `sleep 120`, a sleep whose argument is an expression or a variable, a sleep in a loop.
OTHER_WAIT = re.compile(r"\b(?:Event\(\)|event|ev|evt|e|done|stop)\.wait\(\s*(?:timeout\s*=\s*)?([^)]+)\)"
                        r"|\bselect\.select\([^)]*,\s*([^,)]+)\)"
                        r"|\[\s*[\"']sleep[\"']\s*,\s*[\"']?([^\"',\]\s]+)"
                        r"|(?:^|[\s;{])sleep\s+(\d+(?:\.\d*)?)\b"
                        r"|[\"']sleep\s+(\d+(?:\.\d*)?)\s*(?=[\"';&|])")  # os.system('sleep 170'), run('sleep 170', shell=True)
# a loop is loop syntax (a line or statement that starts with it, or JS `for (` / `while (`), never
# the word inside a string or comment; its count is read from range(N) on its own header
CODE_LOOP = re.compile(r"(?m)(?:^|;)[ \t]*(while|for)\b([^\n]*)|\b(while|for)\s*\(([^\n]*)")
LOOP_RANGE = re.compile(r"range\(\s*(?:\d+\s*,\s*)?(\d+)\s*\)")
SLEEP_DEF = re.compile(r"\b(?:def|function)\s+\w*sleep\w*\s*\(")
POLL_S = 2.0   # one interpreter sleep this short is a readiness poll, never a wait


def _secs(expr: str, ms: bool = False, names: dict | None = None) -> float | None:
    """A sleep argument in seconds: a number, plain arithmetic (60*3, 1.2e2) or a name assigned a number in the same
    code (t = 175); None for anything else (a parameter, a call), which counts as no wait."""
    e = (expr or "").strip()
    if names and e in names:
        e = names[e]
    if "**" in e or not re.fullmatch(r"[\d.eE+\-*/() ]+", e) or not re.search(r"\d", e):  # no 9**9**9
        return None
    try:
        v = float(eval(e, {"__builtins__": {}}, {}))  # noqa: S307 - digits and + - * / only (checked above)
    except Exception:  # noqa: BLE001
        return None
    return v / 1000 if ms else v


def _code_wait(code: str) -> float:
    """The wait a piece of interpreter code asks for, in seconds: the longest single sleep (a number, arithmetic, or a
    name assigned a number); inside a while loop a sleep of 1 s or more (999), inside a for loop its iterations x
    sleep (999 when the count can't be read and the sleep is 1 s or more). A sleep helper's definition, a parameter
    and a call argument are no wait (otherwise ordinary seed and test scripts are blocked)."""
    code = SLEEP_DEF.sub("", code)
    names = dict(re.findall(r"(?m)(?:^|;)\s*([A-Za-z_]\w*)\s*=\s*([\d.eE+\-*/() ]*\d[\d.eE+\-*/() ]*)\s*(?=;|$)", code))
    vals = []
    for m in INTERP_SLEEP.finditer(code):
        a, b, c, d = m.groups()
        vals.append(_secs(a, names=names) if a is not None else _secs(b or c or d, ms=True, names=names))
    for m in OTHER_WAIT.finditer(code):
        vals.append(_secs(next(g for g in m.groups() if g is not None), names=names))
    vals = [v for v in vals if v is not None and v > 0]
    if not vals:
        return 0.0
    longest = max(vals)
    for lm in CODE_LOOP.finditer(code):
        kind, rest = (lm.group(1), lm.group(2)) if lm.group(1) else (lm.group(3), lm.group(4))
        if kind == "while" and longest >= 1:
            return 999.0
        if kind == "for":
            r = LOOP_RANGE.search(rest or "")
            n = int(r.group(1)) if r else None
            if (n is None and longest >= 1) or (n is not None and n * sum(vals) > MAX_SLEEP_S):
                return 999.0
    return longest


def interp_sleep_s(cmd: str, cwd: str | None = None) -> float:
    """The longest wait the interpreter code cmd runs asks for, in seconds (0 when none): `-c`/`-e` arguments and
    heredocs fed to an interpreter. (Project scripts run by path are not read: most of them are not waits.)"""
    code = [a or b for a, b in INTERP_ARG.findall(cmd)] + interp_heredoc_bodies(cmd)
    return max((_code_wait(x) for x in code), default=0.0)


TAIL_FOLLOW = re.compile(r"(?:^|[;&|(\s])tail\s+(?:-\w*(?:\s+\d+)?\s+)*-\w*[fF]\w*\b")


LOOP_WAIT = re.compile(r"\b(until|while)\b[\s\S]*\bdo\b[\s\S]*\bsleep\b")
SUBAGENT_GIT_WHY = ("runs git from a helper agent beyond the read-only subcommands (status, diff, log, show, rev-parse, "
                    "ls-files, grep, blame). Commit your owned files only with "
                    "`bash <plugin>/skills/verify-benchmark/scripts/commit_units.sh <unit-id> <owned paths>`.")

HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)(\w+)\1")
# A heredoc whose opening line names an interpreter runs its body (bash <<EOF, python3 - <<EOF, cat <<EOF | sh).
_W = r"(?:^|[\s;&|(`/])(?:{})(?=[\s;&|)]|$)"
SHELL = re.compile(_W.format(r"bash|sh|zsh|dash|ksh|fish|eval|source"))
INTERP = re.compile(_W.format(r"bash|sh|zsh|dash|ksh|fish|eval|source|python[\d.]*|node|ruby|perl|php|osascript"))
CMD_START = r"(?:^|[;&|(`{\n]|\b(?:do|then|else)\b)[ \t]*"
SLEEP = re.compile(CMD_START + r"sleep[ \t]+([^\s;&|)]+)")
LOOP = re.compile(CMD_START + r"(until|while|for)\s")
DO_DONE = re.compile(r"(?:^|[;&\n])\s*(do|done)(?=[\s;&|)]|$)")


def in_project(cwd: str) -> bool:
    p = Path(cwd or os.getcwd()).resolve()
    return any((d / "clone" / "config.json").exists() for d in (p, *p.parents))


def solo_project(cwd: str) -> bool:
    """A headless solo build (clone/config.json build_mode solo): an interactive user may background what they like."""
    p = Path(cwd or os.getcwd()).resolve()
    for d in (p, *p.parents):
        f = d / "clone" / "config.json"
        if f.exists():
            try:
                return json.loads(f.read_text()).get("build_mode") == "solo"
            except (OSError, ValueError, AttributeError):
                return False
    return False


def strip_heredocs(cmd: str, keep=INTERP) -> str:
    """Replace heredoc bodies with a placeholder unless the opening line feeds them to an interpreter (`keep`)."""
    out, pos = [], 0
    while (m := HEREDOC.search(cmd, pos)):
        nl = cmd.find("\n", m.end())
        end = re.compile(r"\n[ \t]*" + re.escape(m.group(2)) + r"[ \t]*(?=\n|$)").search(cmd, nl) if nl >= 0 else None
        if end is None:  # unterminated: leave the rest as commands
            break
        line = cmd[cmd.rfind("\n", 0, m.start()) + 1:nl]
        out.append(cmd[pos:end.end()] if keep.search(line) else cmd[pos:nl] + "\n<<HEREDOC")
        pos = end.end()
    out.append(cmd[pos:])
    return "".join(out)


def strip_quoted_interp_heredocs(cmd: str) -> str:
    """cmd as the helper git rule reads it: a heredoc body fed to a shell stays whole; a body under a quoted delimiter
    (<<'EOF', <<"EOF") is no shell and goes; a body under an unquoted delimiter goes too, but the shell runs its $(...)
    and backtick spans first, so each line holding one adds the text from the first one on, as a command."""
    out, pos = [], 0
    while (m := HEREDOC.search(cmd, pos)):
        nl = cmd.find("\n", m.end())
        end = re.compile(r"\n[ \t]*" + re.escape(m.group(2)) + r"[ \t]*(?=\n|$)").search(cmd, nl) if nl >= 0 else None
        if end is None:
            break
        line = cmd[cmd.rfind("\n", 0, m.start()) + 1:nl]
        if SHELL.search(line):
            out.append(cmd[pos:end.end()])
        else:
            subs = []
            if not m.group(1):
                for ln in cmd[nl:end.start()].split("\n"):
                    if "$(" not in ln and "`" not in ln:
                        continue
                    spans = re.findall(r"`([^`]*)`", ln) + re.findall(r"\$\(([^()]*)\)", ln)
                    if ln.count("`") % 2 or ln.count("$(") > len(re.findall(r"\$\(([^()]*)\)", ln)):
                        spans.append(ln[min(x for x in (ln.find("$("), ln.find("`")) if x >= 0):])  # unclosed or nested
                    for x in spans:
                        x = x.replace("$(", "; ").replace("`", "; ")
                        subs.append(x if _simple_commands(x) is not None else "$UNREADABLE")  # unreadable: refused
            out.append(cmd[pos:nl] + "\n<<HEREDOC" + "".join("\n" + x for x in subs))
        pos = end.end()
    out.append(cmd[pos:])
    return "".join(out)


def _seconds(arg: str):
    m = re.fullmatch(r"(\d+(?:\.\d*)?|\.\d+)([smhd]?)", arg.strip("'\""))
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)] if m else None


def _iterations(header: str):
    """Iteration count of `for x in <header>`, or None when it can't be read."""
    if m := re.fullmatch(r"\$\(\s*seq\s+(?:(\d+)\s+)?(\d+)\s*\)", header):
        return int(m.group(2)) - int(m.group(1) or 1) + 1
    if m := re.fullmatch(r"\{(\d+)\.\.(\d+)\}", header):
        return abs(int(m.group(2)) - int(m.group(1))) + 1
    words = header.split()
    return len(words) if words and not re.search(r"[*?\[`]|\$\(", header) else None


def is_foreground_wait(body: str) -> bool:
    """sleep > 20 s anywhere, or a loop that sleeps: until/while (unbounded) with a sleep of 1 s or more, or a for
    loop whose iterations x sleep exceed 20 s. Sub-second readiness polls (`until curl ..; do sleep 0.2; done`) pass."""
    if any((_seconds(a) or 0) > MAX_SLEEP_S for a in SLEEP.findall(body)):
        return True
    if TAIL_FOLLOW.search(re.sub(r"'[^']*'|\"[^\"]*\"", "''", body)):  # not inside quotes; `tail -f` (with or without timeout N) waits on a file in the foreground
        return True
    for m in LOOP.finditer(body):
        rest, depth, end = body[m.end():], 0, None
        toks = list(DO_DONE.finditer(rest))
        if not toks or toks[0].group(1) != "do":
            continue  # not a shell loop ("waiting for x" in an echo)
        for t in toks:
            depth += 1 if t.group(1) == "do" else -1
            if depth <= 0:
                end = t.start()
                break
        secs = [_seconds(a) for a in SLEEP.findall(rest[:end])]
        if not secs:
            continue
        hm = re.match(r"\w+\s+in\s+(.*?)\s*$", rest[:toks[0].start()], re.S) if m.group(1) == "for" else None
        n = _iterations(hm.group(1).rstrip(";").strip()) if hm else None
        if None in secs or (n * sum(secs) > MAX_SLEEP_S if n is not None else max(secs) >= 1):
            return True
    return False


# Helpers get git default-deny: only these subcommands, plain: no config from the command line, no --no-verify, no pager
# command, no option that writes a file or runs a configured program.
GIT_READS = {"status", "diff", "log", "show", "rev-parse", "ls-files", "grep", "blame"}
GIT_OPT_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env",
               "--attr-source"}  # global options whose value may be the next word
# a word that runs the rest of the line (or a string) as a command: git anywhere in it is a git call we can't read
RUNS_STRING = {"sh", "bash", "zsh", "dash", "ksh", "fish", "eval", "source", ".", "xargs", "find", "parallel", "watch",
               "su", "script", "python", "python3", "node", "perl", "ruby", "php", "osascript", "awk", "make"}
# a word that runs its arguments as a command: look through it for git
WRAPPERS = {"env", "command", "builtin", "exec", "nohup", "time", "nice", "timeout", "taskpolicy", "sudo", "stdbuf",
            "caffeinate", "ionice", "chronic", "unbuffer"}
WRAPPER_OPT_ARG = {"-n", "-s", "-k", "-u", "-g", "-c", "-t", "-l", "-p", "-C", "-S"}  # a wrapper option taking a value
WRAPPER_ARG = re.compile(r"[A-Za-z_]\w*=.*|[\d.]+[smhd]?")  # env's VAR=value, timeout's 300 / 5m
WRAPPER_FLAG = {"-", "--", "-0", "-i", "-b", "-p", "-v", "-V", "-E", "-H", "--ignore-environment", "--foreground",
                "--preserve-status", "--verbose"}  # wrapper options known to take no value
SHELL_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "time", "!", "{", "}"}
OPS = {"`", "{", "}", "!"}  # with runs of ; & | ( ) (newlines become ;)
GITWORD = re.compile(r"(?<![\w.-])git(?![\w-])")


GIT_RUNS_OR_WRITES = {"--output", "--ext-diff", "--textconv", "--exec-path"}  # --exec-path only with a value
GIT_ENV = re.compile(r"GIT_\w*=.*")


def _git_call_ok(words: list[str]) -> bool:
    """words[0] is git: allowed only as a read-only subcommand, with no -c/--config-env, --no-verify, pager command,
    or option that writes a file or runs a configured program (--output, --ext-diff, --textconv)."""
    if "--no-verify" in words:
        return False
    for w in words[1:]:
        name, eq, _ = w.partition("=")
        if name in GIT_RUNS_OR_WRITES and (eq or name != "--exec-path"):
            return False
    i = 1
    while i < len(words) and words[i].startswith("-"):
        w = words[i]
        name, eq, _ = w.partition("=")
        if name == "--config-env" or (w.startswith("-c") and not w.startswith("--")):  # any config from the line
            return False
        i += 2 if (w in GIT_OPT_ARG and not eq) else 1
    if i >= len(words) or words[i] not in GIT_READS:
        return False
    return not (words[i] == "grep" and any(w.startswith(("-O", "--open-files-in-pager")) for w in words[i:]))


def _simple_commands(text: str):
    """Split a shell command line into simple commands (word lists) at operators and newlines; None if unparseable."""
    lex = shlex.shlex(text.replace("\n", " ; "), posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split, lex.commenters = True, ""
    try:
        toks = list(lex)
    except ValueError:
        return None
    cmds, cur = [], []
    for t in toks:
        if t in OPS or set(t) <= set(";&|()"):
            if cur:
                cmds.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        cmds.append(cur)
    return cmds


def subagent_git_blocked(cmd: str, depth: int = 0) -> bool:
    """True when a helper's command line runs git other than a plain read-only subcommand (default deny)."""
    if depth > 4:
        return True
    cmds = _simple_commands(cmd)
    if cmds is None:  # unbalanced quotes: no reading it, so any git in it is refused
        return bool(GITWORD.search(cmd))
    for words in cmds:
        words = [w for w in words if not re.fullmatch(r"\d*[<>]+&?\d*-?", w)]
        if any(GIT_ENV.fullmatch(w) for w in words):  # GIT_DIR=..., env GIT_PAGER=..., export GIT_...=
            return True
        while words and (words[0] in SHELL_KEYWORDS or re.fullmatch(r"[A-Za-z_]\w*=.*", words[0])):
            words = words[1:]  # `do`, `then`, `if` ... and leading VAR=value assignments
        for w in words[1:]:  # $(...) and `...` inside a quoted word run as commands of their own
            if ("$(" in w or "`" in w) and subagent_git_blocked(w.replace("$(", ";").replace("`", ";"), depth + 1):
                return True
        skipped = []
        while words and os.path.basename(words[0]) in WRAPPERS:  # look through env/timeout/nice ... to their command
            k = 1
            while k < len(words) and (words[k].startswith("-") or WRAPPER_ARG.fullmatch(words[k])):
                k += 2 if words[k] in WRAPPER_OPT_ARG else 1
            skipped, words = skipped + words[:k], words[k:]
        if any(GITWORD.search(w) or "$" in w or "`" in w for w in skipped):  # `env $X ...` can expand to git
            return True
        if skipped and skipped[-1].startswith("-") and "=" not in skipped[-1] and skipped[-1] not in WRAPPER_FLAG:
            # an option we cannot classify (--unset, --signal, exec -a) may have taken the next word as its value, so
            # the command is unknown: check from the first git word, else refuse any git or expansion in the rest
            at = next((k for k, w in enumerate(words) if os.path.basename(w) == "git"), None)
            if at is None:
                if any(GITWORD.search(w) or "$" in w or "`" in w for w in words):
                    return True
                continue
            words = words[at:]
        if not words:
            continue
        if "$" in words[0] or "`" in words[0]:  # $GIT, ${G}, `echo git`, $(...): the command word can't be read
            return True
        head = os.path.basename(words[0])
        if head == "git":
            if not _git_call_ok(words):
                return True
        elif re.sub(r"[\d.]+$", "", head) in RUNS_STRING and any(GITWORD.search(w) for w in words[1:]):
            return True
    return False


def interp_heredoc_bodies(cmd: str) -> list[str]:
    """Bodies of heredocs fed to a non-shell interpreter (python - <<EOF ...): they run, but not as shell lines."""
    out, pos = [], 0
    while (m := HEREDOC.search(cmd, pos)):
        nl = cmd.find("\n", m.end())
        end = re.compile(r"\n[ \t]*" + re.escape(m.group(2)) + r"[ \t]*(?=\n|$)").search(cmd, nl) if nl >= 0 else None
        if end is None:
            break
        line = cmd[cmd.rfind("\n", 0, m.start()) + 1:nl]
        if INTERP.search(line) and not SHELL.search(line):
            out.append(cmd[nl:end.start()])
        pos = end.end()
    return out


RM_CALL = re.compile(r"(?:^|(?<=[\s;&|(]))rm\s+([^;&|()\n]*)")
COMPOUND_WHY = (" Nothing in this command ran, its other parts included (a file a heredoc would write, the commands "
                "before and after the blocked one): run them again without the blocked part.")


def _trash_path(p: str) -> bool:
    """A path under .trash/ (or .trash itself), relative (./.trash/x) or absolute (/proj/.trash/x): no `..`, no
    expansion, and no glob in a dot-name (`.trash/.*` can match `..`)."""
    if not p or ".." in p or re.search(r"[$`~\\]", p):
        return False
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if ".trash" not in parts:
        return False
    rest = parts[parts.index(".trash") + 1:]
    if not p.startswith("/") and parts.index(".trash") != 0:
        return False
    return not any(x.startswith(".") and re.search(r"[*?\[]", x) for x in rest)


ARG_RUNNER = re.compile(r"(?:^|\s)(?:xargs|-exec|-execdir|-ok|-okdir)(?=\s|$)")


def without_trash_rm(body: str) -> str:
    """body with each `rm` whose every path is under .trash/ replaced by `:`; any other rm stays to be matched. An rm
    run by xargs or find -exec is never exempt: they append paths it does not show (`git ls-files | xargs rm -f
    .trash/k` deletes every tracked file)."""
    def sub(m):
        head = m.string[:m.start()]
        if ARG_RUNNER.search(head[max(head.rfind(c) for c in ";&|(\n") + 1:]):
            return m.group(0)
        try:
            words = shlex.split(m.group(1))
        except ValueError:
            return m.group(0)
        paths, opts = [], True
        for w in words:
            if opts and w == "--":
                opts = False
            elif opts and w.startswith("-"):
                continue
            else:
                paths.append(w)
        return ":" if paths and all(_trash_path(x) for x in paths) else m.group(0)
    return RM_CALL.sub(sub, body)


GIT_RM = re.compile(r"(?<![\w-])(xargs\s+(?:-\S+\s+)*)?git\s+rm\s+([^;&|()\n]*)")


def without_git_rm(body: str) -> str:
    """body with each safe `git rm` replaced by `:`: literal paths, no -f/--force/-r, not fed paths by xargs. git
    refuses to remove a file with uncommitted changes, and history keeps every committed one, so nothing is lost
    (the template's example screen is removed this way)."""
    def sub(m):
        if m.group(1):
            return m.group(0)
        try:
            words = shlex.split(m.group(2))
        except ValueError:
            return m.group(0)
        if any(w in ("-f", "--force", "-r", "-rf", "-fr") or (w.startswith("-") and not w.startswith("--") and
               ("f" in w or "r" in w)) for w in words):
            return m.group(0)
        paths = [w for w in words if not w.startswith("-")]
        return ":" if paths and not any(re.search(r"[*?\[$`~]", w) or w in (".", "..") for w in paths) else m.group(0)
    return GIT_RM.sub(sub, body)


def compound(cmd: str) -> bool:
    """Several commands in one call (; && || | newline, or a heredoc and a command after it)."""
    cmds = _simple_commands(strip_heredocs(cmd))
    return len(cmds) > 1 if cmds is not None else bool(re.search(r"[;&|\n]", cmd.strip()))


def check(cmd: str, background: bool = False, subagent: bool = False, cwd: str | None = None):
    """Return the block reason for a Bash command, or None to allow. `subagent`: the call comes from a helper agent."""
    body = strip_heredocs(cmd)
    # an interpreter's heredoc body under a QUOTED delimiter (python - <<'EOF') is no shell: the shell expands nothing
    # in it, so its own check is the git word in it, never its lines read as shell commands ($ in a JS template or an
    # f-string is no unreadable command word). An unquoted delimiter's body runs $(...) and backticks in the shell
    # first, so it stays in the shell check.
    if subagent and (subagent_git_blocked(strip_quoted_interp_heredocs(cmd))
                     or any(GITWORD.search(b) for b in interp_heredoc_bodies(cmd))):
        return SUBAGENT_GIT_WHY
    for i, (pat, why) in enumerate(RULES):
        text = (cmd if i == ATTRIBUTION_RULE else without_trash_rm(without_git_rm(body)) if i == RM_RULE
                else body)  # attribution may sit in a heredoc
        if re.search(pat, text, flags=re.I if i == ATTRIBUTION_RULE else 0):
            return why
    if not background and (is_foreground_wait(strip_heredocs(cmd, SHELL))  # python/node bodies: no shell sleeps
                           or interp_sleep_s(cmd, cwd) > MAX_SLEEP_S):
        return WAIT_WHY
    return None


def look(cmd: str, cwd: str, transcript: str = "", subagent: bool = False):
    """An app/ write before the recording was looked at, or a recorded image copied into app/ (look_guard.py has
    the why). Fails open on its own errors."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from look_guard import bash_refusal
        from session_context import clone_root
        root = clone_root(cwd or os.getcwd())
        return bash_refusal(cmd, cwd or os.getcwd(), root, transcript, subagent) if root is not None else None
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone look guard error (allowed): {type(e).__name__}: {e}", file=sys.stderr)
        return None


def first_pass(cmd: str, cwd: str, subagent: bool = False):
    """A reach walk or full check waits until every recorded screen type has code (opening.py has the why). Fails
    open on its own errors."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from opening import first_pass_refusal, pace_refusal, review_refusal
        from session_context import clone_root
        root = clone_root(cwd or os.getcwd())
        if root is None:
            return None
        # a subagent's reach walk never spends the main build's review refusals
        # then the check pace (subagents never paced)
        return first_pass_refusal(cmd, root) or (None if subagent else (review_refusal(cmd, root)
                                                                        or pace_refusal(cmd, root)))
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone first-pass guard error (allowed): {type(e).__name__}: {e}", file=sys.stderr)
        return None


# validate.py is never refused, early or by shape: it is feedback the builder runs when it chooses; a killed run
# costs one re-run, a refused turn more.


WAIT_TOOL_WHY = ("waits: it ends the turn until a timer or a check lands, and a timed build has nothing worth "
                 "waiting for. A background "
                 "check's notification arrives on its own. Work on the next open item now: {now}")
# once DONE is written (a "work on the next open item" text after DONE can draw the DONE line's removal), the
# refusal keeps the DONE line standing; improving further is optional, not a reopening
WAIT_TOOL_DONE_WHY = ("waits: it ends the turn until a timer or a check lands; a background check's notification "
                      "arrives on its own. State: DONE stands: keep the line. You may keep improving the open items; "
                      "whatever stays open goes under UNVERIFIED in STATUS.md: {open}")


HEALTH_POLL = re.compile(r"\b(curl|wget|nc|lsof)\b")  # a server-start poll (15 earlier builds) is not a wait


POLL_COND = re.compile(r"\b(until|while)\s+[^;]*\b(curl|wget|nc|lsof)\b[^;]*;\s*do\b")


def health_poll(cmd: str) -> bool:
    """A server-start poll: the probe IS the loop condition and every sleep is 2 s or less in plain seconds (so
    `sleep 600; curl`, `sleep 2m`, `sleep $T` and an EXIT wait with a curl in its body are not exempt)."""
    if not POLL_COND.search(cmd) or re.search(r"time\.sleep|tail\s+--pid|\bwait\b|\bvalidate", cmd):
        return False
    args = re.findall(r"\bsleep\s+([^\s;&|)]+)", cmd)
    return all(re.fullmatch(r"[0-9.]+s?", a) and float(a.rstrip("s")) <= 2 for a in args)


FINISH_OK = re.compile(r"(?m)commit_units\.sh|(?:^|&&|;)\s*git\s+(?:-C\s+\S+\s+)?(?:status|diff|log|show|rev-parse)\b")


def builder_finish_refusal(data: dict, cmd: str = "", write: bool = False):
    """Once the finish clock has started, a builder unit's tool calls other than its
    commit (commit_units.sh) and git reads are refused, so running builders never eat the close-out's reserve.
    Fails open (no agent_type, no clone, any error)."""
    try:
        if "builder" not in str(data.get("agent_type") or "") or not data.get("agent_id"):
            return None
        if not write and FINISH_OK.search(cmd or ""):
            return None
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import holds
        from session_context import clone_root
        root = clone_root(data.get("cwd") or os.getcwd())
        if root is None or not (holds.past_finish(root, "") or "finish_at" in holds._state(root)):
            return None
        return ("is a builder's work after the finish clock started. FINISH NOW: commit what you have with "
                "commit_units.sh --final <unit> <your files> and return your JSON report; start nothing new.")
    except Exception:  # noqa: BLE001
        return None


def wait_refusal(data: dict, waits: bool):
    """ScheduleWakeup, or a Monitor wait (a waiting loop), in a solo build with work-list items open (at any
    minute; there is no release). Fails open on its own errors."""
    if not waits:
        return None
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import holds
        import worklist
        from session_context import clone_root
        root = clone_root(data.get("cwd") or os.getcwd())
        if root is None:
            return None
        if holds.applies(root, data.get("transcript_path") or "") is None:
            return None
        if holds.busy(data, root) or holds.check_running(root):  # waiting on a running check is
            # the wait its notification would end anyway; not in a solo build before the close-out, where
            # every long check runs in the background so the build keeps working while it runs
            if not solo_project(data.get("cwd", "")) or holds.past_finish(root, data.get("transcript_path") or ""):
                return None
        opens = [i for i in worklist.items(root) if not i["done"]]
        if not opens:
            return None
        if holds.done_files(root):
            return WAIT_TOOL_DONE_WHY.format(open="; ".join(f"{i['n']} {i['title']}" for i in opens))
        first = opens[0]
        return WAIT_TOOL_WHY.format(now=f"{first['n']} {first['title']}: {first['detail']}")
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone wait guard error (allowed): {type(e).__name__}: {e}", file=sys.stderr)
        return None


DEFAULT_TIMEOUT_MS = 120000   # Claude Code's own default for a Bash call with no `timeout`

# The plugin's scripts that take minutes on a real build (deid_scan of the project: 223 s in the foreground in
# one build; check_tasks, walk_golden and the sweeps replay every task or control). In the foreground with a
# timeout over 2 minutes they block the main thread for their whole length; in the background the build keeps working
# and the result arrives as a notification. reach.py and quick_check.py have their own pace rule.
LONG_SCRIPT = re.compile(r"(?:\bpython[\d.]*\b|\buv\s+run\b|\./)[^|;&\n]*?(?:^|[\s/'\"])"
                         r"(deid_scan|check_tasks|walk_golden|sweep_controls|check_env|check_ui_text|gates)\.py\b"
                         r"([^|;&\n]*)|\bpython[\d.]*\s+(?:-\S+\s+)*-m\s+(deid_scan|check_tasks|walk_golden|sweep_controls|check_env|check_ui_text|gates)\b"
                         r"([^|;&\n]*)")
# quick modes: help, and one task's replay (check_tasks/walk_golden --task: seconds, one golden)
QUICK_ARGS = re.compile(r"(?:^|\s)(?:-h|--help|--version)(?:\s|$)")
# one task id, then the end, another flag, a redirection (2>&1 | tail, > log) or a path argument (`.`)
ONE_TASK = re.compile(r"(?:^|\s)--task(?:\s+|=)[^\s-]\S*?(?=\s*(?:$|-|\d*>|<|[./]\S*\s*(?:$|-|\d*>|<)))")
# check_tasks --ship: static checks, task_lint and one golden replay on one server, fast enough for the foreground
SHIP_ARG = re.compile(r"(?:^|\s)--ship(?:\s|$)")
LONG_WHY = ("runs {name}.py in the foreground, which takes minutes on a real build and blocks the session for its "
            "whole length. Run it with run_in_background and wait for the notification; keep building while it runs.")
DONE_WAKE_WHY = ("schedules a wakeup after State: DONE: the build is finished, and a pending wakeup keeps the finished "
                 "session alive with nothing to do. Schedule none; end the turn instead.")


def long_script_refusal(cmd: str, ti: dict, data: dict) -> str | None:
    """A lead's foreground run of a long plugin script (LONG_SCRIPT) in a solo build, sent with a Bash timeout over 2
    minutes (its own `timeout`, or the session default BASH_DEFAULT_TIMEOUT_MS when none is sent). Quick modes pass:
    --help, a single --task replay. Past the finish clock every script passes (no hold refuses the close-out, which
    runs the gates and the privacy scan in the foreground). Only Bash calls reach it, so the Monitor tool passes; a
    Bash call with no timeout cannot be told apart from Monitor's and is judged by the session default.
    Subagents are never held: a unit waits on its own check. Fails open."""
    try:
        if data.get("agent_id") or ti.get("run_in_background") in (True, "true", "True"):
            return None
        t = ti.get("timeout")
        limit = float(t) if t not in (None, "") else default_timeout_ms()
        if limit <= DEFAULT_TIMEOUT_MS or not solo_project(data.get("cwd", "")):
            return None
        for m in LONG_SCRIPT.finditer(strip_heredocs(cmd)):
            name, args = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
            if QUICK_ARGS.search(args or ""):
                continue
            if name in ("check_tasks", "walk_golden") and ONE_TASK.search(args or ""):
                continue
            if name == "check_tasks" and SHIP_ARG.search(args or ""):   # the ship check: one golden on one server
                continue
            return None if _past_finish(data) else LONG_WHY.format(name=name)
        return None
    except Exception:  # noqa: BLE001
        return None


def _past_finish(data: dict) -> bool:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import holds
        from session_context import clone_root
        root = clone_root(data.get("cwd") or os.getcwd())
        return root is not None and bool(holds.past_finish(root, data.get("transcript_path") or ""))
    except Exception:  # noqa: BLE001
        return True


def done_wakeup_refusal(data: dict) -> str | None:
    """The lead's ScheduleWakeup or CronCreate once a State: DONE line stands (post_tool's DONE note says to cancel
    wakeups; a hook cannot cancel one already set, but it can refuse a new one). Gated like wait_refusal: an unattended
    solo build with a stated budget only (an interactive user may ask for a cron or a loop on a finished clone).
    Fails open."""
    try:
        if data.get("agent_id") or not solo_project(data.get("cwd", "")):
            return None
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import holds
        from session_context import clone_root
        root = clone_root(data.get("cwd") or os.getcwd())
        if root is None or holds.applies(root, data.get("transcript_path") or "") is None:
            return None
        return DONE_WAKE_WHY if holds.done_files(root) else None
    except Exception:  # noqa: BLE001
        return None


def default_timeout_ms() -> int:
    """The session's default Bash timeout (BASH_DEFAULT_TIMEOUT_MS), DEFAULT_TIMEOUT_MS when unset or unreadable."""
    try:
        return int(os.environ.get("BASH_DEFAULT_TIMEOUT_MS") or DEFAULT_TIMEOUT_MS)
    except ValueError:
        return DEFAULT_TIMEOUT_MS


def main() -> int:
    try:
        data = json.load(sys.stdin)
        ti = data.get("tool_input") or {}
        # Monitor is the wait the WAIT rule recommends. Its PreToolUse payload arrives as tool_name Bash with only
        # command and description (timeout_ms/persistent never arrive, so keying on them blocks Monitor). Any wait
        # sent without Bash's `timeout` is that shape: Monitor, or a Bash call the 2-minute default ends (a
        # `sleep N; tail` Monitor wait must pass while the Stop hook says to wait with Monitor). A wait sent with a
        # `timeout` (a foreground wait of up to 10 min) is blocked.
        cmd = ti.get("command", "") or ""
        if data.get("tool_name") in ("ScheduleWakeup", "CronCreate"):
            why = (wait_refusal(data, True) or done_wakeup_refusal(data)) if in_project(data.get("cwd", "")) else None
            if why:
                print(f"bench-clone guard: blocked, this call {why}", file=sys.stderr)
                return 2
            return 0
        # ... unless the session's default Bash timeout is longer than 2 minutes (BASH_DEFAULT_TIMEOUT_MS): then a call
        # with no `timeout` waits up to that default in the foreground (one build's 13 `sleep 60-500` calls did)
        # (a server-readiness poll, health_poll, sent with no `timeout` still passes then: it ends when the server answers)
        monitor = data.get("tool_name") == "Monitor" or (data.get("tool_name") == "Bash" and "timeout" not in ti
                                                         and (default_timeout_ms() <= DEFAULT_TIMEOUT_MS or health_poll(cmd)))
        if (data.get("tool_name") != "Bash" and not monitor) or not in_project(data.get("cwd", "")):
            return 0
        bg = monitor or ti.get("run_in_background") in (True, "true", "True")
        real_bg = data.get("tool_name") == "Bash" and ti.get("run_in_background") in (True, "true", "True")
        why = (builder_finish_refusal(data, ti.get("command", "") or "")
               or check(ti.get("command", "") or "", bg, subagent=bool(data.get("agent_id")), cwd=data.get("cwd") or None)
               or (long_script_refusal(cmd, ti, data) if data.get("tool_name") == "Bash" else None)
               or (background_refusal(cmd) if real_bg and solo_project(data.get("cwd", "")) else None)
               or look(cmd, data.get("cwd", ""), data.get("transcript_path") or "", subagent=bool(data.get("agent_id")))
               or first_pass(cmd, data.get("cwd", ""), subagent=bool(data.get("agent_id")))
               or wait_refusal(data, (monitor or bg) and (is_foreground_wait(strip_heredocs(cmd, SHELL))
                                                          or interp_sleep_s(cmd, data.get("cwd") or None) > MAX_SLEEP_S)
                               and not health_poll(cmd)))
        if why:
            more = COMPOUND_WHY if compound(ti.get("command", "") or "") else ""
            print(f"bench-clone guard: blocked, this command {why}{more}", file=sys.stderr)
            return 2
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"bench-clone guard error (allowed): {type(e).__name__}: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
