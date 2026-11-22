#!/usr/bin/env python3
"""PreToolUse guard (Read, Grep, Bash): refuses reading the plugin's own program source (.py .js .sh .mjs under
${CLAUDE_PLUGIN_ROOT}). Builds that read the scripts to learn their flags carried ~40k tokens of source through
every later request. The scripts are run, never read: each prints its own
usage with --help, and the skill's references hold every format a build needs. Reference .md files stay readable.
Acts only in a bench-clone project (clone/config.json at or above cwd), like the other hooks. Fails open on its own
errors.
"""
import json
import os
import re
import sys
from pathlib import Path

SRC = (".py", ".js", ".mjs", ".sh")
READERS = r"(?:cat|head|tail|less|more|sed|awk|grep|rg|nl|bat|view|strings|xxd|od)"
WHY = ("reads the plugin's program source. Run the script instead (`python3 <script> --help` prints its usage); the "
       "skill's references/ hold every format you need. Reading the source costs tokens on every later request.")


def under(root: Path, p: str) -> bool:
    try:
        q = Path(os.path.expandvars(os.path.expanduser(p)))
        q = q.resolve() if q.is_absolute() else (Path.cwd() / q).resolve()
        return q.is_relative_to(root)
    except (OSError, ValueError):
        return False


def blocked(tool: str, ti: dict, root: Path) -> bool:
    if tool == "Read":
        p = ti.get("file_path") or ""
        return p.endswith(SRC) and under(root, p)
    if tool == "Grep":
        p = ti.get("path") or ""
        return bool(p) and under(root, p) and not p.endswith(".md")
    if tool == "Bash":  # a simple command whose program is a reader and whose argument is plugin source
        cmd = (ti.get("command") or "").replace("${CLAUDE_PLUGIN_ROOT}", str(root)).replace("$CLAUDE_PLUGIN_ROOT", str(root))
        for seg in re.split(r"&&|\|\||[;|\n]", cmd):
            words = re.findall(r"[^\s'\"<>()]+", seg)
            while words and (re.fullmatch(r"\w+=\S*", words[0]) or words[0] in ("sudo", "env", "nice", "timeout")):
                words = words[1:]
            if not words or not re.fullmatch(READERS, Path(words[0]).name):
                continue
            args = words[1:]
            if any(a.endswith(SRC) and under(root, a) for a in args):
                return True
            if Path(words[0]).name in ("grep", "rg") and any(under(root, a) and not a.endswith(".md") for a in args
                                                              if a.startswith(("/", "~", "."))):
                return True
    return False


def main() -> int:
    try:
        data = json.load(sys.stdin)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from session_context import clone_root
        if clone_root(data.get("cwd") or os.getcwd()) is None:
            return 0
        root = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[1]).resolve()
        if blocked(data.get("tool_name", ""), data.get("tool_input") or {}, root):
            print(f"bench-clone: blocked: {WHY}", file=sys.stderr)
            return 2
    except Exception:  # noqa: BLE001 - fail open
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
