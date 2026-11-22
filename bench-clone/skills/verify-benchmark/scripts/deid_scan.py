"""Personal-data leak scan: no real name, MRN, phone, etc. from the recordings may appear in anything that ships.

Usage (from the clone project):
  python3 deid_scan.py [PATH ...] [--url URL ...] [--git-diff REF] [--history] [--export DIR] [--base-url URL]
  python3 deid_scan.py --staged WORKTREE   (the pre-commit hook: what is staged in that git worktree)
  python3 deid_scan.py --secret-selftest   (exit 0 only if the API-key matcher catches a fake key)

Ships = every file git tracks, the whole git history (every blob reachable from any ref, every commit message, every
path that ever existed, ref names and tag messages), and the exported/deployed site. The recordings may show real
people; nothing built from them may.
Terms come from config.personal_data_file: one term or regex per line, `#` comments and blank lines ignored.
A line that is not a valid regex is matched literally. Matching is always case-insensitive (an uppercase
surname once leaked to a public demo). A plain-text term (letters, digits, spaces, . , ' -) with a word of 5+
letters also matches fuzzily, to catch OCR/transcription typos ("Jonhson"): the same words as whole tokens in order,
each word of 5-8 letters within 1 edit (insert, delete, substitute, swap two neighbours), 9+ letters within 2,
shorter words exact; a token that is an ordinary dictionary word or plugin keyword is a fuzzy hit only through vowel
swaps ("smith" for "Smyth" is; "panel" for "Patel" and "evals" for "Evans" are not). A term with 7+ digits and more digits than letters (phone, MRN) also matches its digits
with up to 3 separators between each ("650.555.2231", "_650__555-2231", "6505552231"), not touching another digit;
an address term (house number, street word) also matches those two with any separators ("1234_Calloway").
Variants of a listed value (the list holds the canonical form, the product carries others):
  a person's name ("First Last", "First M. Last", "Last, First"): either order in any case or slug ("last-first"),
                  a middle initial or name, initials + surname ("J. Last", "J.Q. Last", "JQ Last"), a common
                  nickname (NICKNAMES), and first name + surname split across fields within 3 lines or one JSON
                  object. A single-token surname matches as before.
  a date:         any common format of the same day (M/D/Y, D/M/Y, ISO, YYYYMMDD, HL7 YYYYMMDDHHMM[SS],
                  "March 4, 1961", "Mar 4 '61", "4 Mar 61", "04MAR61", date(Y, M, D), new Date(Y, M-1, D));
                  a year alone never matches, nor a build date in a version string (2.4.1+YYYYMMDD).
  an email:       any case, dots and +tag ignored in the local part, @ + . possibly %xx- or entity-encoded.
Every text is also matched as norm_views() rewrites it (JS string concatenation and [...].join('') joined, tags
between adjacent SVG/HTML text runs dropped, obfuscated emails "[at]"/"(at)"/" at "/"[dot]" restored, CSV/TSV
columns as gaps, camelCase/snake_case/kebab-case identifiers split into words) and with its base64 tokens of 16+
characters decoded when they decode to printable UTF-8 (those hits end in " (base64)"); hits keep their line numbers.
config.real_people is bound at intake (see bench_common.real_people); "none" is accepted only when it was false.
What is scanned:
  PATH ...        those files/dirs: text, file paths, images; a directory's walk leaves out git-ignored files under
                  the never-ship paths below, recordings/, .trash/ or clone/.cache/ and logs how many, unless the
                  directory named is itself one or --include-unshipped is given; a tracked or not-ignored one is read
                  and RED as never-ship. A path is matched as given, never through a symlink. With no PATH, --url, --git-diff, --history or
                  --export: every git-tracked or untracked-not-ignored file (a git-ignored file never ships and is not
                  read at all; outside a git repo, everything under clone/) and the git history.
                  RED when that scan cannot see the project: it sits inside another repository without a .git of
                  its own (git would answer for the outer repository), or it read 0 files.
                  .svg/.html/.json/.jsonl/.md/.js/.py are always read as text.
  documents       Office files (.docx .docm .xlsx .xlsm .pptx .odt .ods .odp) are unzipped and the text of every XML
                  part read, the runs inside a paragraph joined (Word splits one value across <w:r> runs), cells and
                  tabs as gaps; hits print as `file: ... (document text)`. A file that does not unzip is RED.
                  A .gz file is decompressed and its content scanned as the file without .gz; one that
                  decompresses to more than 4 MB (a bundled code set) is not read and counts as binary below.
  binary          any other binary file (not an image, PDF, Office file, .gz or a known-safe asset: fonts, .ico,
                  .wasm) is not read: a WARN line "not scanned (binary): N file(s); first: <path>" names it, never a
                  silent skip.
  never-ship      recordings-derived material may hold PHI, so the default scan also REDs it by path, whatever its
                  text: clone/frames/**, clone/raw/**, clone/private/** (the alias map), inputs/**, clone/evidence/**
                  (the plugin's screenshots and logs of the running clone), clone/aliases.md, the terms file, any
                  video or audio file and
                  any ocr.json, when tracked, anywhere in history, or on disk but not git-ignored (add it to
                  .gitignore); --export REDs a video or ocr.json in the export.
  images          .png .jpg .jpeg .gif .webp are OCR'd locally (Apple Vision, else tesseract) and the text scanned;
                  an image with the same bytes as an extracted frame is RED (tree, export, history).
                  .pdf: its text (pdftotext) and its first 20 pages rendered (pdftoppm) and OCR'd; a PDF is listed as
                  unscanned (WARN) when poppler is missing. No OCR engine: RED.
                  Images found clean are remembered by content hash (and terms-file hash) in clone/.cache/, never
                  their text.
  --url URL       the page's HTML (a URL starting with / is joined to --base-url or config.base_url).
  --rendered      the text the clone shows (served_scan.py, privacy_gate's rendered_text step, reads the same pages): after a seeded reset (env.start at
                  the config clock), each config route and clone/trace/screens.md route at seed 0, each task's start
                  page at its own seed and task id, and each same-origin place those pages lead to (links, hash
                  routes, data-href rows, onclick paths; seed 0, up to 80 more, a parameterised route's first
                  concrete link always; a WARN names the rest), read in Chromium (every frame's text nodes, hidden
                  ones too, alt/title/placeholder/aria-label/value, field values, title, URL; a linked PDF or CSV
                  fetched and read; a reset only when the state changed; 420 s budget, a WARN names the linked
                  pages it skipped, a start page left unread is a gap), plus the
                  /__bench/state JSON after each reset. Catches a screen that builds a recorded identifier from parts
                  (a prefix + a record's sequence number) that no file holds whole. Hits print as
                  `rendered <route> (<seed or task>):<line>: personal-data term #N`. It starts its own server
                  (CONTRACT.json `start` on a port leased from config ports.range) and stops it after, so it never
                  resets a server another check uses or another build serves at config.base_url. A server that does
                  not start, a failed reset or a page that does not load is `WARN rendered text not scanned: <why>`,
                  and RED when BENCH_RENDER_REQUIRED=1 (gates.py and quick_check set it for the DONE gate; there
                  BENCH_RENDER_PAGE_MAX / BENCH_RENDER_BUDGET_S are ignored).
  --git-diff REF  only lines added since REF (`git diff REF`), reported at their new line numbers.
  --history       the git history (already part of the default scan).
  --staged WT     the blobs staged in git worktree WT (a builder's linked worktree or the main one), read from its
                  index, never from a checkout; config and terms come from the project this runs in (the main
                  worktree: the terms file is git-ignored, so a linked worktree has none). Never-ship paths staged: RED.
  --export DIR    a built export/deploy directory: text, images and paths (release runs this BEFORE deploying).
Hits print as `file:line: personal-data term #N` (N = line in the terms file), `file.png: ... (image text)`,
`path: ... (file path)`, `commit <sha12>:<path>:<line>: ...` or `commit <sha12> message: ...`, with ` (fuzzy)` for a
fuzzy hit. The matched text is never echoed (a path containing a term is printed with it masked as ***), so this log
is safe to share.

RED: any hit, a never-ship path that is tracked/in history/not ignored, an image no OCR engine could read or that
copies a frame, real_people changed since intake, or personal_data_file unset, missing, empty or "none" while
real_people is true. Fix: replace the value with
synthetic data at the reported place (and in whatever generates it), then re-run; a hit in history needs the
history rewritten (e.g. git filter-repo) before anything is pushed.
"""
from __future__ import annotations

import argparse
import atexit
import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, Log, _git, die, find_root, load_config, real_people  # noqa: E402

TEXT_EXT = {".svg", ".html", ".htm", ".json", ".jsonl", ".md", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".py",
            ".css", ".txt", ".csv", ".yaml", ".yml", ".toml"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
OFFICE_EXT = {".docx", ".docm", ".xlsx", ".xlsm", ".pptx", ".odt", ".ods", ".odp"}
SAFE_BINARY_EXT = {".woff", ".woff2", ".ttf", ".otf", ".eot", ".ico", ".wasm"}  # assets that hold no text to read
GZ_MAX = 64 << 20  # bytes of XML read from one Office file
GZ_SCAN = 4 << 20  # a .gz that decompresses to more (a bundled code set) is listed as not scanned instead
# Office XML: a paragraph (or row, or shared string) ends a line; a tab, break or cell end is a gap; any other tag
# (the end of a run) joins the text on both sides
_X_LINE = re.compile(r"</(?:w:p|a:p|text:p|text:h|si|row|w:tr|table:table-row)>")
_X_GAP = re.compile(r"<(?:w:tab|w:br|w:cr|a:br|text:tab|text:line-break|text:s)\b[^>]*/?>|</(?:c|w:tc|table:table-cell)>")
_X_TAG = re.compile(r"<[^>]*>")
SKIP_DIRS = {".git", "node_modules", ".next", "__pycache__", ".trash", ".cache"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi", ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
NEVER_SHIP_DIRS = ("clone/frames/", "clone/raw/", "clone/private/", "inputs/", "clone/evidence/")
NOT_SHIPPED = ("recordings/", ".trash/", "clone/.cache/")   # local-only material beside the never-ship paths
TOKEN = re.compile(r"[a-z0-9]+", re.IGNORECASE)
# A token that is itself an ordinary word is a FUZZY hit only through vowel swaps (_fuzzy_ok; exact matches always
# count): 1-consonant neighbours of common surnames are everyday words ("Patel" ~ panel, "Evans" ~ evals, a key every
# task file has; both blocked DME commits). Lowercase dictionary words plus the plugin's own vocabulary; with no
# dictionary on the host only the plugin vocabulary is exempt (stricter, never looser).
_VOCAB = {"evals", "eval", "jmespath", "config", "configs", "subtask", "subtasks", "rubric", "rubrics", "webm",
          "golden", "goldens", "repo", "repos", "params", "args", "kwargs", "stdout", "stderr", "async", "const",
          "enum", "bool", "href", "onclick", "localhost", "json", "html", "css", "seed", "seeds"}


def _known_words() -> frozenset:
    try:
        with open("/usr/share/dict/words", errors="replace") as fh:
            return frozenset({w.strip() for w in fh if w.strip().islower()} | _VOCAB)
    except OSError:
        return frozenset(_VOCAB)


KNOWN_WORDS = _known_words()
_VOWELS = set("aeiouy")


def known(tok: str) -> bool:
    """tok is an ordinary word: in the word list as is or by a plural/past/-ing ending (the list has no inflections;
    a plural code word fuzzy-matched a listed surname and blocked four commits)."""
    tok = tok.lower()
    if tok in KNOWN_WORDS:
        return True
    for suf, rep in (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("d", ""), ("ing", ""), ("ing", "e")):
        if tok.endswith(suf) and len(tok) - len(suf) >= 3 and tok[: -len(suf)] + rep in KNOWN_WORDS:
            return True
    return False


def _fuzzy_ok(tok: str, w: str, k: int) -> bool:
    """tok is within k edits of the term word w. A tok that is an ordinary word counts only through vowel swaps, the
    way name spellings vary (Smyth/smith, Reid/reed, Grey/gray); a consonant edit onto a real word is a coincidence
    (Patel/panel, Evans/evals, White/while)."""
    if known(tok):
        return len(tok) == len(w) and 0 < sum(a != b for a, b in zip(tok, w)) <= k and \
            all(a in _VOWELS and b in _VOWELS for a, b in zip(tok, w) if a != b)
    return osa(tok, w, k) <= k
# Lines the plugin itself ships into a clone (the app template and the replay tools scaffold.py copies) hold nothing
# from the recordings, so a line identical to one of them is not matched: their code words fuzzy-matched a listed
# surname and blocked the first solo build's scaffold commit (it then spent ~5 minutes pruning the list). Blank, not
# removed, so line numbers stay; a line the build changed by one character is matched as usual.
_SHIPPED = (Path(__file__).resolve().parents[2] / "build-environment" / "assets" / "app-template",
            *(Path(__file__).resolve().parent / n for n in ("walk_golden.py", "agent_view.py", "bench_common.py", "milestones.py")))
_PLUGIN_LINES: set[str] | None = None


def plugin_lines() -> set[str]:
    global _PLUGIN_LINES
    if _PLUGIN_LINES is None:
        files = [f for p in _SHIPPED for f in ((p,) if p.is_file() else sorted(p.rglob("*") if p.is_dir() else ()))
                 if f.is_file() and "__pycache__" not in f.parts]
        _PLUGIN_LINES = {ln.strip() for f in files for ln in f.read_text(errors="replace").splitlines() if ln.strip()}
    return _PLUGIN_LINES


def without_plugin_lines(text: str) -> str:
    """text with every line identical (ignoring surrounding whitespace) to a plugin-shipped line blanked."""
    shipped = plugin_lines()
    lines = text.split("\n")
    if not any(ln.strip() in shipped for ln in lines):
        return text
    return "\n".join("" if ln.strip() in shipped else ln for ln in lines)


# An Anthropic API key: paid builds export one into every process, so any file, message or page may pick it up.
# Matched in every text this scans (files, staged blobs, history blobs and messages, tag messages, the export,
# served pages, document and image text), whatever the terms file says; the hit names the place, never the value.
SECRET = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")
SECRET_HIT = "API key (sk-ant-...)"
PLAIN = re.compile(r"[A-Za-z0-9 .,'-]+")
PDF_PAGES = 20  # pages of a PDF rendered for OCR
OCR_CACHE_VERSION = "6"  # bump when matching or OCR assembly changes: cached "clean" verdicts go stale (5: API keys)
NAME_TOKEN = re.compile(r"[a-z][a-z'-]*")
SEP = r"[\W_]{1,3}"  # separators between parts of a value as a product writes it (space, comma, -, _, /, .)
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")
STREET_WORDS = {"street", "st", "avenue", "ave", "road", "rd", "boulevard", "blvd", "drive", "dr", "lane", "ln",
                "court", "ct", "way", "place", "pl", "circle", "cir", "terrace", "parkway", "pkwy", "highway", "hwy",
                "suite", "apt", "unit", "floor", "clinic", "hospital", "center", "medical", "health"}
# canonical first name: common nicknames (both directions are used: a listed nickname matches the full name too)
NICKNAMES = {k: tuple(v.split()) for k, v in (ln.split(":") for ln in """
abigail:abby gail|alexander:alex al sandy xander|alexandra:alex alexa sandra sandy lexi|alfred:al alf fred freddie
albert:al bert bertie|alan:al|allison:allie ally|amanda:mandy manda|andrew:andy drew|angela:angie|anthony:tony
antonio:tony|arthur:art artie|barbara:barb barbie babs|benjamin:ben benny benji|bernard:bernie|beverly:bev
bradley:brad|calvin:cal|catherine:cathy kate katie cat kathy|katherine:kathy kate katie kat kitty|kathleen:kathy kate
charles:charlie chuck chas chip|charlotte:lottie charlie|christina:chris tina christy|christine:chris tina chrissy
christopher:chris kit topher|clifford:cliff|cynthia:cindy|daniel:dan danny|david:dave davy|deborah:deb debbie
dennis:denny|dolores:lola dee|donald:don donny|dorothy:dot dottie dora|douglas:doug|edward:ed eddie ted ned
edwin:ed eddie|eleanor:ellie nora elle|elizabeth:liz lizzie beth betty betsy eliza libby lisa bess|emily:em emmy
eugene:gene|frances:fran frannie|francis:frank fran|franklin:frank|frederick:fred freddie fritz|gabriel:gabe
gerald:gerry jerry|gregory:greg|harold:hal harry|henry:hank harry hal|herbert:herb bert|howard:howie
isabella:bella izzy isabel|jacob:jake|james:jim jimmy jamie|janet:jan|jeffrey:jeff|jennifer:jen jenny
jessica:jess jessie|john:jack johnny jon|jonathan:jon john|joseph:joe joey|joshua:josh|judith:judy|julia:julie
kenneth:ken kenny|kimberly:kim|lawrence:larry|leonard:leo len lenny|leslie:les|louis:lou|lucille:lucy
margaret:maggie meg peggy marge margie greta|martha:marty mattie|martin:marty|matthew:matt|melissa:mel missy
michael:mike mikey mick|michelle:shelly|mitchell:mitch|nancy:nan|natalie:nat|nathaniel:nate nat
nicholas:nick nicky|nicole:nikki|pamela:pam|patricia:pat patty trish tricia|patrick:pat paddy|peter:pete
philip:phil|phillip:phil|priscilla:cilla|rebecca:becky becca|richard:rick ricky dick rich
robert:bob bobby rob robbie bert|roberta:bobbie|ronald:ron ronnie|rosemary:rose rosie|russell:russ
samantha:sam sammy|samuel:sam sammy|sandra:sandy|stephanie:steph|stephen:steve|steven:steve|susan:sue susie
suzanne:sue suzy|terrence:terry|theodore:ted teddy theo|thomas:tom tommy|timothy:tim timmy|valerie:val
victoria:vicky tori|vincent:vince vinny|virginia:ginny ginger|walter:walt wally|william:bill billy will willie liam
zachary:zach zack|dominic:dom|jacqueline:jackie|josephine:jo josie|joanne:jo|gwendolyn:gwen|cassandra:cassie
jeremiah:jerry|jerome:jerry|raymond:ray|reginald:reggie reg|stanley:stan|wilfred:will fred|winifred:winnie
agnes:aggie|evelyn:evie|florence:flo|gertrude:gertie trudy|harriet:hattie|helen:nell nellie|irene:rene
lillian:lily lil|madeline:maddie|mildred:millie|millicent:millie|penelope:penny|sylvia:syl|teresa:terry tess tessa
theresa:terry tess tessa|geraldine:gerry|cornelius:neil|ignatius:iggy|montgomery:monty|percival:percy
solomon:sol|sebastian:seb|oliver:ollie|alfonso:al|manuel:manny|jose:pepe|francisco:paco pancho|guillermo:memo
alejandro:alex|roberto:beto|eduardo:lalo|enrique:kike|ignacio:nacho|ernest:ernie|eric:rick|frederica:freda
""".replace("\n", "|").split("|") if ln.strip())}


def name_forms(first: str) -> set[str]:
    """A first name and every name sharing a nickname group with it (lowercase)."""
    first = first.lower()
    out = {first}
    for canon, nicks in NICKNAMES.items():
        if first == canon or first in nicks:
            out |= {canon, *nicks}
    return out


def name_parts(term: str) -> tuple[str, str] | None:
    """(first, last) when a term looks like a person's name: "First Last", "First M. Last", "First Middle Last",
    "Last, First [M]"; None for one token, an initial as the first name, or a street or place."""
    t = term.strip().lower()
    if not re.fullmatch(r"[a-z][a-z.' -]*(?:, *[a-z][a-z.' -]*)?", t):
        return None
    if "," in t:
        last_t, rest = (NAME_TOKEN.findall(x) for x in t.split(",", 1))
        if len(last_t) != 1 or not 1 <= len(rest) <= 3:
            return None
        first, last = rest[0], last_t[0]
    else:
        toks = NAME_TOKEN.findall(t)
        if not 2 <= len(toks) <= 4:
            return None
        first, last = toks[0], toks[-1]
    if len(first) < 2 or len(last) < 2 or STREET_WORDS & set(NAME_TOKEN.findall(t)):
        return None
    return first, last


def name_patterns(first: str, last: str) -> list[str]:
    forms = "|".join(sorted((re.escape(f) for f in name_forms(first)), key=len, reverse=True))
    L = re.escape(last)
    mid = rf"(?:[a-z]\.?{SEP}|[a-z]{{2,}}{SEP})?"  # a middle initial or a middle name
    return [rf"(?<![a-z])(?:{forms}){SEP}{mid}{L}(?![a-z])",                    # First [M.] Last, nickname, slug
            rf"(?<![a-z]){L}{SEP}(?:{forms})(?![a-z])",                          # LAST, FIRST [M] / last-first
            rf"(?<![a-z]){re.escape(first[0])}\.?[\W_]{{0,2}}(?:[a-z]\.?[\W_]{{0,2}})?{L}(?![a-z])"]  # J. / JQ / J.Q. Last


def _month(word: str) -> int | None:
    w = word.lower().rstrip(".")
    return next((i + 1 for i, m in enumerate(MONTHS) if len(w) >= 3 and m.startswith(w)), None)


def parse_date(term: str) -> tuple[int, int, int] | None:
    """(y, m, d) for a listed full date in a common format (MM/DD/YYYY, YYYY-MM-DD, MM.DD.YYYY, Month D, YYYY,
    D Month YYYY); None otherwise (a year alone is never a date term)."""
    t = term.strip().lower()
    if m := re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t):
        y, mo, d = m[1], m[2], m[3]
    elif m := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", t):
        mo, d, y = m[1], m[2], m[3]
    elif m := re.fullmatch(r"([a-z]+)\.? +(\d{1,2})(?:st|nd|rd|th)?,? +(\d{4})", t):
        mo, d, y = _month(m[1]), m[2], m[3]
    elif m := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? +([a-z]+)\.?,? +(\d{4})", t):
        d, mo, y = m[1], _month(m[2]), m[3]
    else:
        return None
    if mo is None:
        return None
    y, mo, d = int(y), int(mo), int(d)
    return (y, mo, d) if 1 <= mo <= 12 and 1 <= d <= 31 and 1800 < y < 2200 else None


def date_pattern(y: int, m: int, d: int) -> str:
    """The date written any common way: M/D/Y or D/M/Y with - . / or space and a 2- or 4-digit year, ISO,
    YYYYMMDD (and HL7 YYYYMMDDHHMM[SS]), "Month D, YYYY", "Mon D 'YY", "D Mon YY", "DDMONYY", and the code literals
    date(Y, M, D), datetime(Y, M, D, ...) and new Date(Y, M-1, D)."""
    Y, M, D, sep = rf"(?:{y}|'?{y % 100:02d})", f"0?{m}", f"0?{d}", "[-./ ]"
    mon = MONTHS[m - 1]
    MON = rf"(?:{mon}|{mon[:3]}{'t?' if m == 9 else ''})\.?"
    alts = [rf"(?<!\d){M}{sep}{D}{sep}{Y}(?!\d)", rf"(?<!\d){D}{sep}{M}{sep}{Y}(?!\d)",
            rf"(?<!\d){y}{sep}{M}{sep}{D}(?!\d)",
            # YYYYMMDD, or an HL7 timestamp YYYYMMDDHHMM[SS]; not a build date in a version string (2.4.1+YYYYMMDD)
            rf"(?<![\d+])(?<!\d\.)(?<!build\.)(?<!build-){y}{m:02d}{d:02d}(?:\d{{4}}(?:\d{{2}})?)?(?!\d)",
            rf"(?<![\w.])(?<!new )(?:date|datetime)\(\s*{y}\s*,\s*{M}\s*,\s*{D}\s*[,)]",  # Python date(Y, M, D)
            rf"\bnew\s+Date\(\s*{y}\s*,\s*0?{m - 1}\s*,\s*{D}\s*[,)]",  # JS: the month counts from 0
            rf"(?<![a-z]){MON}[\s,]*{D}(?:st|nd|rd|th)?[\s,]+{Y}(?!\d)",
            rf"(?<!\d){D}(?:st|nd|rd|th)?[\s.-]*{MON}[\s,.-]*{Y}(?!\d)"]
    return "|".join(f"(?:{a})" for a in alts)


def email_pattern(term: str) -> str | None:
    """A listed email as a product may carry it: any case, dots and a +tag ignored in the local part, @ + and .
    possibly %xx- or HTML-entity-encoded."""
    m = re.fullmatch(r"([a-z0-9._%+-]+)@([a-z0-9-]+(?:\.[a-z0-9-]+)+)", term.strip().lower())
    core = m and m[1].split("+")[0].replace(".", "")
    if not core:
        return None
    AT, PLUS = r"(?:@|%40|&#0*64;|&#x0*40;|&commat;)", r"(?:\+|%2b|&#0*43;|&#x0*2b;|&plus;)"
    DOT = r"(?:\.|%2e|&#0*46;|&#x0*2e;|&period;)"
    local = r"\.?".join(re.escape(c) for c in core)
    dom = DOT.join(re.escape(x) for x in m[2].split("."))
    return (rf"(?:(?<=%[0-9a-f]{{2}})|(?<![a-z0-9._%+-])){local}(?:{PLUS}[a-z0-9._-]*)?{AT}{dom}"
            rf"(?![a-z0-9-]|{DOT}[a-z0-9])")


# ---------------------------------------------------------------- text normalised before matching
# Views of a text with the same number of lines: each line rewritten the way a product hides a value, and blank where
# the rewrite changed nothing (so a hit keeps its line number and an unchanged line is not matched twice).
_QS = r"""(?:"[^"\\\n]*"|'[^'\\\n]*')"""
CONCAT = re.compile(r"""(?<=[^\\])["']\s*\+\s*["']""")  # "Ab" + "cd" -> "Abcd"
CONCAT_EOL, CONCAT_BOL = re.compile(r"""["']\s*\+\s*$"""), re.compile(r"""\s*["']""")
JOIN = re.compile(rf"\[\s*((?:{_QS}\s*,\s*)*{_QS})\s*,?\s*\]\s*\.\s*join\(\s*({_QS})?\s*\)")
QSTR = re.compile(r""""([^"\\\n]*)"|'([^'\\\n]*)'""")
RUN_TAGS = re.compile(r"(?<=[^\s>])(?:</?[A-Za-z][^<>\n]*>)+(?=[^\s<])")  # tags between two text runs (<tspan>s)
BLOCK_TAG = re.compile(r"</?(?:div|p|br|li|ul|ol|tr|td|th|table|thead|tbody|section|article|header|footer|nav|aside|"
                       r"main|h[1-6]|dt|dd|dl|hr|form|fieldset|option|select|button|label)\b", re.I)
_OAT = r"(?:\s*[\[({<]\s*at\s*[\])}>]\s*|\s+at\s+|@)"
_ODOT = r"(?:\s*[\[({<]\s*dot\s*[\])}>]\s*|\s+dot\s+|\.)"
OBF = re.compile(r"(?i)[\[({<]\s*(?:at|dot)\s*[\])}>]|\s(?:at|dot)\s")
OBF_EMAIL = re.compile(rf"(?i)(?<![\w.%+-])([\w.%+-]+){_OAT}([a-z0-9-]+(?:{_ODOT}[a-z0-9-]+)+)")
IDENT = re.compile(r"[A-Za-z0-9_-]{4,}")
IDENT_SPLIT = re.compile(r"(?<=[a-z])(?=[A-Z\d])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=\d)(?=[A-Za-z])|_|(?<=[A-Za-z])-(?=[A-Za-z])")
B64 = re.compile(r"(?<![\w+/=-])[A-Za-z0-9+/_-]{16,}={0,2}(?![\w+/=-])")


def _joined(m: re.Match) -> str:
    sep = m[2][1:-1] if m[2] else ","
    return '"' + sep.join(a or b for a, b in QSTR.findall(m[1])) + '"'


def _email(m: re.Match) -> str:
    return m[1] + "@" + re.sub(_ODOT, ".", m[2], flags=re.I)


def _cols(line: str) -> str:
    """A CSV/TSV row with its delimiters as wide gaps: a value split over adjacent columns reads as one."""
    return re.sub(r"\s*[,\t]\s*", "  ", line)


def norm_views(text: str, csv: bool = False) -> list[str]:
    """Line-preserving views of text: (1) JS string concatenation joined ("Ab" + "cd", also across a line break, and
    ['Ab', 'cd'].join('')), tags between adjacent text runs dropped (SVG <tspan>s), obfuscated emails restored
    ([at] (at) " at " [dot]), CSV/TSV columns as gaps; (2) the identifiers of (1) that split into words (camelCase,
    snake_case, kebab-case: patientQuarringtonDob1984 -> patient Quarrington Dob 1984). Each view is returned only
    when it changed some line. Linear in the text."""
    lines = text.split("\n")
    a = list(lines)
    if "+" in text:  # a concatenation continued on the next line(s): joined onto its first line, those left blank
        i = 0
        for j in range(1, len(a)):
            if CONCAT_EOL.search(a[i]) and CONCAT_BOL.match(a[j]):
                a[i], a[j] = a[i].rstrip() + " " + a[j].lstrip(), ""
            else:
                i = j
    obf = bool(OBF.search(text))
    for i, ln in enumerate(a):
        if "+" in ln:
            ln = CONCAT.sub("", ln)
        if ".join" in ln:
            ln = JOIN.sub(_joined, ln)
        if "<" in ln:  # a block tag between two runs is a word break on the page: a build read "on file</div>
            # <div><b>Label" as one run, matched a 3-letter name across the join, and reported a false RED
            ln = RUN_TAGS.sub(lambda m: " " if BLOCK_TAG.search(m.group()) else "", ln)
        if obf and OBF.search(ln):
            ln = OBF_EMAIL.sub(_email, ln)
        if csv:
            ln = _cols(ln)
        a[i] = ln
    b = [" | ".join(w for t in IDENT.findall(ln) if (w := IDENT_SPLIT.sub(" ", t)) != t) for ln in a]
    out = []
    if a != lines:
        out.append("\n".join(v if v != o else "" for v, o in zip(a, lines)))
    if any(b):  # only the identifiers that split, each on its own (" | "): the rest of the line is matched above
        out.append("\n".join(b))
    return out


def _b64(tok: str) -> str | None:
    """The text a base64 token encodes, when it decodes to printable UTF-8 (else None)."""
    t = tok.rstrip("=")
    if len(t) % 4 == 1 or (re.search(r"[+/]", t) and re.search(r"[-_]", t)):
        return None
    try:
        raw = base64.b64decode(t + "=" * (-len(t) % 4), altchars=b"-_" if re.search(r"[-_]", t) else None,
                               validate=True)
        s = raw.decode("utf-8")
    except (binascii.Error, ValueError):
        return None
    if sum(c.isalnum() for c in s) < 4 or not all(c.isprintable() or c in "\t\r\n" for c in s):
        return None
    return " ".join(s.split())


def b64_view(text: str) -> str | None:
    """The text with each line that holds base64 tokens of 16+ characters replaced by what they decode to (printable
    UTF-8 only), other lines blank; None when there is none."""
    if not B64.search(text):
        return None
    out, any_ = [], False
    for ln in text.split("\n"):
        dec = [d for m in B64.finditer(ln) if (d := _b64(m.group()))] if len(ln) >= 16 else []
        any_ |= bool(dec)
        out.append(" | ".join(dec))
    return "\n".join(out) if any_ else None


def _merge(into: dict[int, bool], h: dict[int, bool]) -> None:
    for tl, fz in h.items():
        into[tl] = into.get(tl, True) and fz


def osa(a: str, b: str, k: int) -> int:
    """Optimal-string-alignment distance (edits incl. swapping two neighbours), or k + 1 once it must exceed k."""
    if abs(len(a) - len(b)) > k:
        return k + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > k:
            return k + 1
        prev2, prev = prev, cur
    return prev[-1]


class Terms:
    """The terms file compiled: each term as regex-or-literal, plus a fuzzy word-sequence form for plain terms."""

    def __init__(self, path: Path | None):
        self.rx: list[tuple[int, re.Pattern]] = []
        self.fz: list[tuple[int, list[tuple[str, int]]]] = []  # (term#, [(word, edit budget)])
        self._by_len: dict[int, list[tuple[int, int, str, int]]] = {}  # word length -> [(fz index, word index, ...)]
        self._memo: dict[str, frozenset] = {}
        self._pre: list[re.Pattern] = []  # whole-text prefilters; a lookaround term cannot be prefiltered
        self._always = False
        self._extras = 0
        self.names: list[tuple[int, frozenset, str]] = []  # (term#, first-name forms, surname) for split fields
        self.words: dict[int, str] = {}  # term# -> its one word (lower case), for _in_other_word
        for i, ln in enumerate(path.read_text().splitlines() if path else [], 1):
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            if re.fullmatch(r"[A-Za-z]+", s):
                self.words[i] = s.lower()
            try:  # a term matches as written AND as literal text ("CPT CODING (D01)" is valid regex but means the literal)
                self.rx.append((i, re.compile(f"(?:{s})|(?:{re.escape(s)})", re.IGNORECASE)))
            except re.error:
                self.rx.append((i, re.compile(re.escape(s), re.IGNORECASE)))
            if "(?" in self.rx[-1][1].pattern.replace("(?:", ""):
                self._always = True
            else:
                self._pre.append(re.compile(self.rx[-1][1].pattern, re.IGNORECASE | re.MULTILINE))
            # a phone/MRN (7+ digits, more digits than letters): its digits with any 0-3 separators between them
            # ("_650__555-2231", "650.555.2231", "6505552231"); the run must not touch another digit
            digits = re.sub(r"\D", "", s)
            if len(digits) >= 7 and sum(c.isalpha() for c in s) < len(digits):
                self._extra(i, r"(?<!\d)" + r"[\W_]{0,3}".join(digits) + r"(?!\d)")
            # an address: house number + first street word, separators ignored ("1234_Calloway")
            elif m := re.match(r"\s*(\d{1,6})[\s,]+([A-Za-z]{3,})\b", s):
                self._extra(i, rf"(?<!\d){m[1]}[\W_]*{m[2]}(?![a-z])")
            if dt := parse_date(s):
                self._extra(i, date_pattern(*dt))
            if em := email_pattern(s):
                self._extra(i, em)
            if nm := name_parts(s):
                for pat in name_patterns(*nm):
                    self._extra(i, pat)
                self.names.append((i, frozenset(name_forms(nm[0])), nm[1]))
            words = [w.lower() for w in TOKEN.findall(s)]
            budgets = [(w, 2 if sum(c.isalpha() for c in w) >= 9 else 1 if sum(c.isalpha() for c in w) >= 5 else 0)
                       for w in words]
            if PLAIN.fullmatch(s) and any(k for _, k in budgets):
                for wi, (w, k) in enumerate(budgets):
                    self._by_len.setdefault(len(w), []).append((len(self.fz), wi, w, k))
                self.fz.append((i, budgets))

    def _extra(self, tl: int, pattern: str) -> None:
        """Another pattern for term tl. Its lookarounds see the same neighbours line by line as in the whole text
        (a line edge reads as a non-digit either way), so it can prefilter."""
        self.rx.append((tl, re.compile(pattern, re.IGNORECASE)))
        self._pre.append(re.compile(pattern, re.IGNORECASE | re.MULTILINE))
        self._extras += 1

    def __len__(self) -> int:
        return len(self.rx) - self._extras

    def _near(self, tok: str) -> frozenset:
        """{(fuzzy term, word index)} whose word is within its edit budget of tok (memoised: tokens repeat)."""
        got = self._memo.get(tok)
        if got is None:
            if len(self._memo) > 500_000:
                self._memo.clear()
            L = len(tok)
            got = self._memo[tok] = frozenset((fi, wi) for d in range(L - 2, L + 3) for fi, wi, w, k in
                                              self._by_len.get(d, ()) if abs(L - d) <= k and
                                              (tok == w or (k and _fuzzy_ok(tok, w, k))))
        return got

    def find(self, text: str) -> list[tuple[int, int, int, bool]]:
        """[(term#, start, end, fuzzy)] for every match in one line of text. Fuzzy: consecutive tokens, each within
        its word's budget (word-boundary aware)."""
        out = [(tl, m.start(), m.end(), False) for tl, rx in self.rx for m in rx.finditer(text)
               if m.end() > m.start() and not self._in_other_word(tl, text, m.start(), m.end())]
        if self.fz:
            toks = list(TOKEN.finditer(text))
            near = [self._near(t.group().lower()) for t in toks]
            for i, ni in enumerate(near):
                for fi, wi in ni:
                    words = self.fz[fi][1]
                    if wi == 0 and i + len(words) <= len(toks) and all((fi, j) in near[i + j] for j in range(1, len(words))):
                        out.append((self.fz[fi][0], toks[i].start(), toks[i + len(words) - 1].end(), True))
        return out

    def _in_other_word(self, tl: int, text: str, a: int, b: int) -> bool:
        """True when a one-word term's match sits inside a longer everyday word ("ray" in "array", "rayon"): that word
        is not the name. A match inside a word that is not an everyday word ("jbaker", "openRayCase") still counts, and
        so does the term standing as its own word in any case."""
        w = self.words.get(tl)
        if w is None:
            return False
        while a > 0 and text[a - 1].isalpha():
            a -= 1
        while b < len(text) and text[b].isalpha():
            b += 1
        run = text[a:b].lower()
        return run != w and run in KNOWN_WORDS

    def _maybe(self, text: str) -> bool:
        """False only when no line of text can hit: no regex match anywhere, and every fuzzy term has a word with no
        near token in the text. Clears a whole blob without the per-line work."""
        if self._always or any(rx.search(text) for rx in self._pre):
            return True
        if self.names:
            toks = set(NAME_TOKEN.findall(text.lower()))
            if any(last in toks and toks & forms for _, forms, last in self.names):
                return True
        if not self.fz:
            return False
        seen: set = set()
        for tok in set(TOKEN.findall(text.lower())):
            seen |= self._near(tok)
        return any(all((fi, wi) in seen for wi in range(len(words))) for fi, (_, words) in enumerate(self.fz))

    def text_hits(self, text: str, csv: bool = False):
        """(line number, {term#: fuzzy}) for each line of text with a hit, including a listed person's first name
        (or nickname) and surname split across fields: within 3 lines, or in one JSON object. The text is also
        matched as norm_views() rewrites it (csv: the text is a CSV/TSV table), hits at the original line numbers."""
        got: dict[int, dict[int, bool]] = {}
        for v in (text, *norm_views(text, csv)):
            for n, h in self._text_hits(v):
                _merge(got.setdefault(n, {}), h)
        for n in sorted(got):
            yield n, dict(sorted(got[n].items()))

    def _text_hits(self, text: str):
        if not self._maybe(text):
            return
        lines = text.splitlines()
        got = {n: h for n, line in enumerate(lines, 1) if (h := self._line_hits(line))}
        for n, tl in self._split(text, lines):
            got.setdefault(n, {}).setdefault(tl, False)
        yield from got.items()

    def _split(self, text: str, lines: list[str]) -> list[tuple[int, int]]:
        if not self.names:
            return []
        low = text.lower()
        whole = set(NAME_TOKEN.findall(low))
        todo = [(tl, forms, last) for tl, forms, last in self.names if last in whole and whole & forms]
        if not todo:
            return []
        toks = [set(NAME_TOKEN.findall(ln.lower())) for ln in lines]
        obj = None
        if low.lstrip()[:1] in "{[" and len(text) < 5_000_000:
            try:
                obj = json.loads(text)
            except ValueError:
                pass
        out = []
        for tl, forms, last in todo:
            at = [k for k, t in enumerate(toks) if last in t]
            near = [k for k in at if any(toks[j] & forms for j in range(max(0, k - 2), min(len(toks), k + 3)))]
            if near:
                out.append((near[0] + 1, tl))
            elif obj is not None and _json_pair(obj, forms, last):
                out.append((at[0] + 1, tl))
        return out

    def _line_hits(self, text: str) -> dict[int, bool]:
        got: dict[int, bool] = {}
        for tl, _, _, fz in self.find(text):
            got[tl] = got.get(tl, True) and fz
        return got

    def hits(self, text: str) -> dict[int, bool]:
        """{term#: fuzzy} for one line, also as norm_views() rewrites it (an exact match wins over a fuzzy one)."""
        got: dict[int, bool] = {}
        for v in (text, *norm_views(text)):
            _merge(got, self._line_hits(v))
        return dict(sorted(got.items()))

    def mask(self, s: str) -> str:
        """s with every match replaced by ***, so a path that contains a term can be printed. A term found only
        once the text is normalised has no span in s: the whole last path part is masked."""
        found = self.find(s)
        if set(self.hits(s)) - {tl for tl, _, _, _ in found}:
            head, sep, _ = s.rpartition("/")
            return f"{head}{sep}***"
        spans = sorted((a, b) for _, a, b, _ in found)
        out, pos = [], 0
        for a, b in spans:
            if a >= pos:  # overlapping matches share one ***
                out += [s[pos:a], "***"]
            pos = max(pos, b)
        return "".join(out) + s[pos:]


def _json_pair(obj, forms: frozenset, last: str) -> bool:
    """Whether one JSON object's own string values hold a first-name form and the surname."""
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            vals = set()
            for v in o.values():
                if isinstance(v, str):
                    vals |= set(NAME_TOKEN.findall(v.lower()))
                elif isinstance(v, (dict, list)):
                    stack.append(v)
            if last in vals and vals & forms:
                return True
        elif isinstance(o, list):
            stack += [v for v in o if isinstance(v, (dict, list))]
    return False


def load_terms(path: Path | None) -> Terms:
    return Terms(path)


def secret_lines(text: str) -> list[int]:
    """Line numbers (1-based) of the lines holding an API key."""
    return [n for n, ln in enumerate(text.splitlines(), 1) if SECRET.search(ln)]


def scan_lines(where: str, lines, terms: Terms, hits: list[str]) -> None:
    """lines: iterable of (line number, text)."""
    for n, text in lines:
        if SECRET.search(text):
            hits.append(f"{where}:{n}: {SECRET_HIT}")
        for tl, fz in terms.hits(text).items():
            hits.append(f"{where}:{n}: personal-data term #{tl}{' (fuzzy)' if fz else ''}")


def office_text(data: bytes) -> str:
    """The text of an Office file's XML parts (document, sheets, slides, notes, comments, properties); raises
    zipfile.BadZipFile/OSError/ValueError when it is not one."""
    import html
    import zipfile
    from io import BytesIO
    out, budget = [], GZ_MAX
    with zipfile.ZipFile(BytesIO(data)) as z:
        for info in z.infolist():
            if not info.filename.endswith(".xml") or info.file_size > budget:
                continue
            budget -= info.file_size
            x = z.read(info).decode("utf-8", "replace")
            x = _X_TAG.sub("", _X_GAP.sub("  ", _X_LINE.sub("\n", x)))
            out.append(html.unescape(x))
    return "\n".join(out)


def as_text(name: str, data: bytes) -> str | None:
    if Path(name).suffix.lower() not in TEXT_EXT and b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", "replace")


def git_files(root: Path, *which: str) -> list[str] | None:
    """Paths (relative to root) git lists with these ls-files flags, or None outside a git repo."""
    r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", *which], capture_output=True, text=True)
    return [p for p in r.stdout.split("\0") if p] if r.returncode == 0 else None


def scope_problems(root: Path, n_files: int) -> list[str]:
    """REDs for a full scan that could not see the project: a project nested untracked inside another repository
    (git would list the outer repo's files and history, so nothing of the project is read), or nothing read at all."""
    red = []
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if r.returncode == 0 and Path(r.stdout.strip()).resolve() != root.resolve():
        red.append(f"the project is not its own git repository (git's top level is {r.stdout.strip()}): run "
                   "`git init` in the project, or the scan reads the outer repository instead of what ships")
    if n_files == 0:
        red.append("nothing scanned: 0 files; a GREEN over nothing would hide every leak")
    return red


def default_files(root: Path, never_ship_checked: bool = False) -> list[Path]:
    """What ships: tracked and untracked-not-ignored files (a git-ignored file never ships and is not read).
    Outside a git repo: everything under clone/. clone/evidence/ (the plugin's own logs and screenshots) is left out
    only in a repo whose never-ship check ran (it REDs an un-ignored evidence folder once, not per screenshot)."""
    ships = git_files(root, "--cached", "--others", "--exclude-standard")
    if ships is None:
        clone = root / "clone"
        return sorted(f for f in clone.rglob("*") if f.is_file() and not SKIP_DIRS & set(f.relative_to(clone).parts))
    return sorted(f for f in {root / p for p in ships if not (never_ship_checked and p.startswith("clone/evidence/"))}
                  if f.is_file())


def never_ship(rel: str, terms_rel: str | None) -> str | None:
    """The .gitignore pattern a path falls under if it is recordings-derived material that may hold PHI and must
    never ship (frames, raw OCR, aliases, the terms file, videos), else None."""
    p = rel.replace("\\", "/")
    for d in NEVER_SHIP_DIRS:
        if p.startswith(d):
            return d
    if p in ("clone/aliases.md", terms_rel):
        return p
    if Path(p).suffix.lower() in VIDEO_EXT:
        return "*" + Path(p).suffix.lower()
    return "ocr.json" if Path(p).name == "ocr.json" else None


def blob_id(data: bytes) -> str:
    """git's blob id for these bytes, so a file on disk and a blob in history compare directly."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def frame_blobs(root: Path) -> dict[str, str]:
    """{blob id: frame path} for every image extracted from the recordings (clone/frames/**)."""
    d = root / "clone" / "frames"
    return {blob_id(f.read_bytes()): f.relative_to(root).as_posix() for f in (d.rglob("*") if d.is_dir() else ())
            if f.is_file() and f.suffix.lower() in IMAGE_EXT}


def frame_copy_reds(frames: dict[str, str], items, what: str, mask) -> list[str]:
    """RED for each (shown path, blob id) whose bytes equal an extracted recording frame."""
    return [f"{mask(shown)}: the same bytes as recording frame {mask(frames[b])} ({what}): a recording-derived image "
            "never ships; draw it from synthetic data" for shown, b in items if b in frames]


def never_ship_reds(paths, terms_rel: str | None, terms: Terms, what: str, fix: str) -> list[str]:
    """One RED per never-ship pattern among paths ((shown path, path) pairs), with a count and the first one."""
    groups: dict[str, list[str]] = {}
    for shown, p in paths:
        pat = never_ship(p, terms_rel)
        if pat:
            groups.setdefault(pat, []).append(shown)
    return [f"never-ship {pat} {what}: {len(v)} {'path' if 'history' in what else 'file'}(s), first "
            f"{terms.mask(v[0])}: {fix.format(pat=pat)}" for pat, v in groups.items()]


GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX")


def staged_copy(wt: Path, prefix: str, dest: Path, idx: str | None) -> tuple[list[str], Path]:
    """Write what is staged in git worktree wt (index idx, the one git hands a hook in GIT_INDEX_FILE, else wt's own)
    under dest; return the staged paths (relative to the project, at `prefix` in the repo) and where they were
    written."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV}
    if idx:
        env["GIT_INDEX_FILE"] = str(Path(idx) if Path(idx).is_absolute() else wt / idx)
    proj = wt / prefix

    def g(*args: str, inp: str | None = None) -> str:
        r = subprocess.run(["git", "-C", str(proj), *args], input=inp, capture_output=True, text=True, env=env)
        if r.returncode:
            raise BenchError(f"git {args[0]} in {proj} failed: {r.stderr.strip()}")
        return r.stdout
    rels = [p for p in g("diff", "--cached", "--name-only", "--relative", "--diff-filter=ACMR", "-z").split("\0") if p]
    if rels:
        g("checkout-index", f"--prefix={dest}/", "-z", "--stdin", inp="\0".join(rels))
    return rels, dest / prefix


def unshipped(p: Path, root: Path) -> str | None:
    """The never-ship or local-only pattern a path under root falls under (clone/private/, recordings/, a video, ...),
    else None; a directory is matched as itself (`clone/private` -> clone/private/). The path is matched as given,
    never through a symlink: a link at app/x pointing into clone/private ships as app/x."""
    a = Path(os.path.abspath(p))
    if not a.is_relative_to(root) or a == root:
        return None
    rel = a.relative_to(root).as_posix() + ("/" if a.is_dir() and not a.is_symlink() else "")
    return never_ship(rel, None) or next((d for d in NOT_SHIPPED if rel.startswith(d)), None)


def git_ignored(root: Path, rels: list[str]) -> set[str] | None:
    """The paths among rels (relative to root) that do not ship: neither tracked nor untracked-and-not-ignored (the
    set default_files reads). A file inside a nested repository or submodule is not in that set either. None when
    root is not in a git work tree (the caller then goes by pattern)."""
    if not rels:
        return set()
    ships = git_files(root, "--cached", "--others", "--exclude-standard")
    if ships is None:
        return None
    nfc = lambda r: unicodedata.normalize("NFC", r)  # noqa: E731  git may print composed names (core.precomposeunicode)
    ships = {nfc(r) for r in ships}                   # while the disk walk returns decomposed ones: compare both as NFC
    return {r for r in rels if nfc(r) not in ships}


def expand(paths: list[Path], skip: set[str] = SKIP_DIRS, root: Path | None = None,
           skipped: dict | None = None, shipping: list | None = None, links: list | None = None) -> list[Path]:
    """The files of PATHs (a directory walked, SKIP_DIRS aside). With root: a walked directory's never-ship and
    local-only files are left out and counted in skipped {pattern: n} when git ignores them (outside git: by pattern),
    unless the directory named is itself one; one that git tracks or does not ignore ships, so it is read and its
    path goes to shipping (the never-ship check REDs it). A linked directory the walk cannot enter whose target is
    outside root or never ships goes to links as (path, why)."""
    out = []
    for p in paths:
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            fs = sorted(f for f in p.rglob("*") if f.is_file() and not skip & set(f.relative_to(p).parts))
            if links is not None and root is not None:   # rglob never enters a linked directory: say what it hides
                for d in sorted(f for f in p.rglob("*") if f.is_symlink() and f.is_dir()
                                and not skip & set(f.relative_to(p).parts)):
                    t = d.resolve()
                    if not t.is_relative_to(root):
                        links.append((d, "outside the project"))
                    elif pat := unshipped(t, root):
                        links.append((d, f"into {pat}"))
            if root is None or unshipped(p, root):
                out += fs
                continue
            cand = {f: (unshipped(f, root), Path(os.path.abspath(f)).relative_to(root).as_posix())
                    for f in fs if unshipped(f, root)}
            ign = git_ignored(root, [rel for _, rel in cand.values()])
            for f in fs:
                if f not in cand:
                    out.append(f)
                    continue
                pat, rel = cand[f]
                if ign is None or rel in ign:
                    if skipped is not None:
                        skipped[pat] = skipped.get(pat, 0) + 1
                else:
                    out.append(f)
                    if shipping is not None:
                        shipping.append(rel)
        else:
            raise BenchError(f"path {p} does not exist")
    return out


def ocr_lines(path: Path) -> str:
    """OCR text of an image, one line per visual row (Vision gives lines, tesseract words: rows rebuild both). Reads
    the image as is AND upscaled 2x with autocontrast (9-12 px and grey-on-grey text), and returns both texts."""
    from frame_evidence import ocr_boxes, rows_text
    from PIL import Image, ImageOps
    texts = [rows_text(ocr_boxes(path))]
    im = Image.open(path)
    im = ImageOps.autocontrast(im.convert("L"))
    if max(im.size) <= 2048:
        im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as td:
        up = Path(td) / "ocr-2x.png"
        im.save(up)
        texts.append(rows_text(ocr_boxes(up)))
    return "\n".join(t for t in texts if t)


class Scanner:
    """Scans text, file paths, images and PDFs; collects hit lines (with any term in `where` masked)."""

    def __init__(self, root: Path, terms: Terms, tbytes: bytes):
        self.root, self.t, self.hits = root, terms, []
        self.n_files = self.n_images = 0
        self.no_ocr: list[str] = []
        self.unscanned: list[str] = []
        self.binary: list[str] = []  # files on disk that no extractor reads
        self.history_paths: list[tuple[str, str]] = []
        self.cache_file = root / "clone" / ".cache" / "deid_ocr_clean.json"
        self.cache_key = hashlib.sha256(tbytes + OCR_CACHE_VERSION.encode()).hexdigest()
        try:
            c = json.loads(self.cache_file.read_text())
            self.clean = set(c["clean"]) if c.get("key") == self.cache_key else set()
        except (OSError, ValueError, KeyError, TypeError):
            self.clean = set()
        self._clean0 = set(self.clean)

    def where(self, f: Path) -> str:
        return str(f.relative_to(self.root)) if f.is_relative_to(self.root) else str(f)

    def all_hits(self, where: str, text: str):
        """(line, {term#: fuzzy}, suffix) for text as written and normalised, then for its base64 tokens decoded
        (suffix " (base64)", only terms not already hit on that line)."""
        csv = where.lower().endswith((".csv", ".tsv"))
        seen = set()
        for n, h in self.t.text_hits(text, csv):
            seen |= {(n, tl) for tl in h}
            yield n, h, ""
        if (v := b64_view(text)) is not None:
            for n, h in self.t.text_hits(v):
                if h := {tl: fz for tl, fz in h.items() if (n, tl) not in seen}:
                    yield n, h, " (base64)"

    def text(self, where: str, text: str) -> None:
        self.hits += [f"{self.t.mask(where)}:{n}: {SECRET_HIT}" for n in secret_lines(text)]
        text = without_plugin_lines(text)
        for n, h, sfx in self.all_hits(where, text):
            self.hits += [f"{self.t.mask(where)}:{n}: personal-data term #{tl}{' (fuzzy)' if fz else ''}{sfx}"
                          for tl, fz in h.items()]

    def path(self, where: str, rel: str, tag: str = "file path") -> None:
        for tl, fz in self.t.hits(rel).items():
            self.hits.append(f"{self.t.mask(where)}: personal-data term #{tl} ({tag}){' (fuzzy)' if fz else ''}")

    def _whole(self, where: str, text: str, tag: str) -> None:
        if SECRET.search(text):
            self.hits.append(f"{self.t.mask(where)}: {SECRET_HIT} ({tag})")
        got: dict[int, bool] = {}
        for _, h, _ in self.all_hits("", text):
            _merge(got, h)
        for tl, fz in sorted(got.items()):
            self.hits.append(f"{self.t.mask(where)}: personal-data term #{tl} ({tag}){' (fuzzy)' if fz else ''}")

    def content(self, where: str, name: str, data: bytes, f: Path | None = None) -> None:
        """One file's bytes: text lines, image text, or PDF text. f = the file on disk if there is one."""
        sfx = Path(name).suffix.lower()
        if sfx in IMAGE_EXT or sfx == ".pdf":
            digest = hashlib.sha256(data).hexdigest()
            if digest in self.clean:
                self.n_images += 1
                return
            with tempfile.TemporaryDirectory() as td:
                if f is None:
                    f = Path(td) / f"blob{sfx}"
                    f.write_bytes(data)
                pages = [f]
                if sfx == ".pdf":  # its text layer, plus its first PDF_PAGES pages rendered and OCR'd (a scanned PDF)
                    if not (shutil.which("pdftotext") and shutil.which("pdftoppm")):
                        self.unscanned.append(self.t.mask(where))
                        return
                    r = subprocess.run(["pdftotext", "-q", str(f), "-"], capture_output=True, text=True, timeout=120)
                    subprocess.run(["pdftoppm", "-q", "-r", "150", "-l", str(PDF_PAGES), "-png", str(f),
                                    str(Path(td) / "page")], capture_output=True, timeout=600)
                    pages, text, tag = sorted(Path(td).glob("page*.png")), r.stdout, "pdf text"
                else:
                    text, tag = "", "image text"
                for page in pages:
                    try:
                        text += "\n" + ocr_lines(page)
                    except Exception as e:  # noqa: BLE001 — a corrupt or unsupported image is not proven clean
                        if isinstance(e, RuntimeError) and str(e).startswith("no OCR"):
                            self.no_ocr.append(self.t.mask(where))
                        else:
                            self.hits.append(f"{self.t.mask(where)}: image could not be OCR'd ({type(e).__name__})")
                        return
            self.n_images += 1
            before = len(self.hits)
            self._whole(where, text, tag)
            if len(self.hits) == before:
                self.clean.add(digest)
            return
        if sfx in OFFICE_EXT:
            try:
                text = office_text(data)
            except Exception as e:  # noqa: BLE001 — a document that cannot be read is not proven clean
                self.hits.append(f"{self.t.mask(where)}: document could not be read ({type(e).__name__})")
                return
            self.n_files += 1
            self._whole(where, text, "document text")
            return
        if sfx == ".gz" and data[:2] == b"\x1f\x8b":
            import gzip
            import zlib
            try:
                d = zlib.decompressobj(16 + zlib.MAX_WBITS)
                inner = d.decompress(data, GZ_SCAN + 1)
            except (zlib.error, gzip.BadGzipFile) as e:
                self.hits.append(f"{self.t.mask(where)}: .gz could not be read ({type(e).__name__})")
                return
            if len(inner) <= GZ_SCAN:
                return self.content(where, name[:-3], inner)
            if f is not None:
                self.binary.append(self.t.mask(where))
            return
        text = as_text(name, data)
        if text is not None:
            self.n_files += 1
            self.text(where, text)
        elif f is not None and sfx not in SAFE_BINARY_EXT:
            self.binary.append(self.t.mask(where))

    def save_cache(self) -> None:
        if self.clean != self._clean0 and (self.root / "clone").is_dir():
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(json.dumps({"key": self.cache_key, "clean": sorted(self.clean)}) + "\n")


def _scanner_probe(text: str) -> list[str]:
    """The hits Scanner.text records for text, with no terms (the self-test path the hook's scan takes)."""
    sc = Scanner.__new__(Scanner)
    sc.t, sc.hits = Terms(None), []
    sc.text("selftest.js", text)
    return sc.hits


def _run_git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise BenchError(f"git {args[0]} failed: {r.stderr.strip()[:200]}")
    return r.stdout


def scan_history(root: Path, sc: Scanner, log: Log) -> str:
    """Every blob in every commit reachable from any ref (once per blob sha), every commit message, every path that
    ever existed, ref names and annotated tag messages. Returns a summary for the scope line."""
    if not _git(root, "rev-parse", "--git-dir") or not _git(root, "rev-parse", "--verify", "-q", "HEAD"):
        log("note: no git history to scan (not a repo, or no commit yet)")
        return "no history"
    spec = ["--", "."] if _git(root, "rev-parse", "--show-prefix") else []  # a project in a subdir: its history only
    raw = _run_git(root, "log", "--all", "--reverse", "--raw", "--no-renames", "--no-abbrev", "-z", "--relative",
                   "--diff-merges=first-parent", "--format=%x01%H", *spec)
    blobs: dict[str, tuple[str, str]] = {}  # blob sha -> (commit that introduced it, its path there)
    paths: dict[str, str] = {}  # path -> first commit that has it
    for chunk in raw.split("\x01")[1:]:
        commit, _, rest = chunk.partition("\0")
        f = rest.lstrip("\n").split("\0")
        for meta, p in zip(f[0::2], f[1::2]):
            m = meta.lstrip("\n")[1:].split()
            if len(m) < 5:
                continue
            paths.setdefault(p, commit)
            if m[4] != "D" and m[1] != "160000":
                blobs.setdefault(m[3], (commit, p))
    sc.history_paths = [(f"commit {c[:12]}:{p}", p) for p, c in paths.items()]
    for shown, p in sc.history_paths:
        sc.path(shown, p)
    if not spec:  # blobs reachable only through a tag or a ref that is not a commit
        objs = [ln.split(" ", 1) for ln in _run_git(root, "rev-list", "--all", "--objects", "--no-object-names").split()]
        r = subprocess.run(["git", "-C", str(root), "cat-file", "--batch-check=%(objectname) %(objecttype)"],
                           input="\n".join(o[0] for o in objs if o[0] not in blobs), capture_output=True, text=True)
        for ln in r.stdout.splitlines():
            sha, _, typ = ln.partition(" ")
            if typ == "blob":
                blobs.setdefault(sha, ("blob " + sha, ""))
    p = subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        for sha, (c, path) in blobs.items():
            p.stdin.write(f"{sha}\n".encode())
            p.stdin.flush()
            hdr = p.stdout.readline().split()
            if len(hdr) < 3:
                continue
            data = p.stdout.read(int(hdr[2]))
            p.stdout.read(1)
            where = f"commit {c[:12]}:{path}" if path else f"blob {sha[:12]}"
            sc.content(where, path, data)
    finally:
        p.stdin.close()
        p.wait()
    msgs = _run_git(root, "log", "--all", "-z", "--format=%H%n%B", *spec).split("\0")
    for m in msgs:
        sha, _, body = m.lstrip("\n").partition("\n")
        if sha and SECRET.search(body):
            sc.hits.append(f"commit {sha[:12]} message: {SECRET_HIT}")
        if sha:  # the body also as one line: a name wrapped across two lines of a message
            got: dict[int, bool] = {}
            for _, h in sc.t.text_hits(body + "\n" + " ".join(body.split())):
                for tl, fz in h.items():
                    got[tl] = got.get(tl, True) and fz
            for tl, fz in sorted(got.items()):
                sc.hits.append(f"commit {sha[:12]} message: personal-data term #{tl}{' (fuzzy)' if fz else ''}")
    refs = _run_git(root, "for-each-ref", "--format=%(refname)%00%(objecttype)%00%(contents)%01").split("\x01")
    for r in refs:
        name, _, rest = r.lstrip("\n").partition("\0")
        if not name:
            continue
        sc.path(f"ref {name}", name, "ref name")
        typ, _, body = rest.partition("\0")
        if typ == "tag":
            sc._whole(f"tag {name}", body, "tag message")
    return f"history: {len(msgs) - 1} commit(s), {len(blobs)} blob(s), {len(paths)} path(s)"


# every text a page holds, shown or not: the visible text, then each text node it does not already show (hidden
# modals, closed <details>, collapsed panels), the alt/title/placeholder/aria-label/value attributes and field values,
# and the page's own URL (an ID in a route)
PAGE_TEXT_JS = """() => {
  const out = [document.title, location.href], inner = document.body ? document.body.innerText : '';
  out.push(inner);
  const shown = new Set(inner.split('\\n').map(t => t.trim()));
  const skip = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE']);
  const w = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT, {acceptNode: n =>
    n.parentElement && skip.has(n.parentElement.tagName) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
  for (let n; (n = w.nextNode());) { const t = n.nodeValue.trim(); if (t && !shown.has(t)) out.push(t); }
  for (const e of document.querySelectorAll('[alt], [title], [placeholder], [aria-label], [value], input, textarea, select')) {
    for (const k of ['alt', 'title', 'placeholder', 'aria-label', 'value']) { const v = e.getAttribute(k); if (v) out.push(v); }
    if ('value' in e && e.value) out.push(e.value);
  }
  return out.join('\\n');
}"""
# same-origin places a page leads to: a[href] (hash routes #/x and #!x kept), data-href/-url/-route/-to/-link and
# routerlink attributes (clickable rows), and a path or hash route quoted in an onclick handler
PAGE_LINKS_JS = """() => {
  const out = [], add = h => { try { const u = new URL(h, location.href); if (u.origin !== location.origin) return;
    let p = u.pathname + u.search; if (u.hash.startsWith('#/') || u.hash.startsWith('#!')) p += u.hash; out.push(p || '/');
  } catch (e) {} };
  document.querySelectorAll('a[href]').forEach(a => add(a.getAttribute('href')));
  const keys = ['data-href', 'data-url', 'data-route', 'data-to', 'data-link', 'routerlink'];
  document.querySelectorAll(keys.map(k => '[' + k + ']').join(', ')).forEach(e =>
    keys.forEach(k => { const v = e.getAttribute(k); if (v) add(v); }));
  document.querySelectorAll('[onclick]').forEach(e => {
    for (const m of (e.getAttribute('onclick') || '').matchAll(/['"`]((?:\\/|#\\/|#!)[^'"`\\s]*)['"`]/g)) add(m[1]); });
  return out;
}"""
PAGE_MAX = 80  # linked routes read beyond the listed ones (each at seed 0); BENCH_RENDER_PAGE_MAX overrides
RENDER_BUDGET_S = 420  # the whole read, so privacy_gate stays inside gates.py's 600 s; BENCH_RENDER_BUDGET_S overrides
# A required read (served_scan, the privacy gate's step; deid_scan --rendered under BENCH_RENDER_REQUIRED=1) ignores both
# overrides: a build's shell must not shrink the gate (BENCH_RENDER_BUDGET_S=0 read nothing and was GREEN). A full
# 61-page clone read in 38 s, so the defaults are ample.


def start_own_server(root: Path, cfg: dict):
    """(Popen, base URL) of the project's own app (CONTRACT.json `start` + a port leased from config ports.range),
    started for this scan alone: a reset never touches a server another check is replaying on, nor another
    build's server on a shared config.base_url. Raises BenchError with the reason when it cannot start."""
    import port_lease
    cf = root / str(cfg.get("contract_file") or "CONTRACT.json")
    try:
        start = json.loads(cf.read_text())["start"]
    except (OSError, ValueError, KeyError, TypeError):
        raise BenchError(f"no `start` command in {cf.name}") from None
    lo, hi = ((cfg.get("ports") or {}).get("range") or [3101, 3199])[:2]
    for attempt in (1, 2):  # builds share a range with separate lock dirs: a lost race gets one more port
        got = port_lease.lease(root, range(int(lo), int(hi) + 1), 1, free=port_lease.connect_free)
        if not got:
            raise BenchError(f"no free port in {lo}-{hi}")
        base = f"http://127.0.0.1:{got[0]}"
        srv = subprocess.Popen(f"{start} {got[0]}", shell=True, cwd=root, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
        if not getattr(_stop_own_servers, "armed", False):  # armed only by a scan that starts a server
            atexit.register(_stop_own_servers)
            for sig in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(sig, _stop_own_servers)
            _stop_own_servers.armed = True
        _OWN_SERVERS.append(srv)
        end = time.time() + 30
        while time.time() < end and srv.poll() is None:
            try:
                urllib.request.urlopen(urllib.request.Request(base + "/__bench/health", headers={"X-Bench": "1"}),
                                       timeout=2).read()
                time.sleep(0.3)  # a server that lost the port to another build exits: that answer was not ours
                if srv.poll() is None:
                    return srv, base
                break
            except OSError:
                time.sleep(0.3)
        stop_server(srv)
    raise BenchError(f"`{start} <port>` did not answer {base}/__bench/health in 30 s (2 ports tried)")


_OWN_SERVERS: list = []


def stop_server(srv) -> None:
    """SIGTERM its process group, SIGKILL after 5 s."""
    if srv in _OWN_SERVERS:
        _OWN_SERVERS.remove(srv)
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        try:
            os.killpg(srv.pid, sig)  # its own process group, started above
            srv.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue
        except OSError:
            return


def _stop_own_servers(*_sig) -> None:
    """At exit, and on SIGTERM/SIGHUP (a Bash timeout or a killed gates.py): no scan server outlives this process."""
    for srv in list(_OWN_SERVERS):
        stop_server(srv)
    if _sig:
        sys.exit(128 + _sig[0])


def _shape(route: str) -> str:
    """A route as a place to print: every run of 4+ digits as # (an ID in a path is never echoed)."""
    return re.sub(r"\d{4,}", "#", route)


def _template(route: str) -> re.Pattern | None:
    """A parameterised route (/claims/{id}, /claims/:id) as a pattern its concrete links match; None for a plain one."""
    if "{" not in route and ":" not in route:
        return None
    parts = [("[^/]+" if (seg.startswith(":") or ("{" in seg and "}" in seg)) else re.escape(seg))
             for seg in route.split("/")]
    return re.compile("/".join(parts) + r"(?:[?#].*)?$")


def _document_text(name: str, ctype: str, body: bytes) -> str | None:
    """A served document's text (PDF through pdftotext, text types decoded), None when nothing here can read it."""
    if "pdf" in ctype or name.lower().endswith(".pdf"):
        if not shutil.which("pdftotext"):
            return None
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "doc.pdf"
            f.write_bytes(body)
            r = subprocess.run(["pdftotext", "-q", str(f), "-"], capture_output=True, text=True, timeout=120)
            return r.stdout if r.returncode == 0 else None
    if ctype.startswith("text/") or any(k in ctype for k in ("json", "csv", "xml", "javascript")):
        return body.decode("utf-8", "replace")
    return as_text(name, body)


def rendered_texts(root: Path, cfg: dict, base: str, mask,
                   required: bool = False) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """([(place, text)] the clone at base shows after a seeded reset (see --rendered), [what was not scanned, why],
    [WARN: what was left unread on purpose: past the page cap or the time budget, or a document nothing here reads]).
    A page's text is every frame's (PAGE_TEXT_JS); a same-origin link that serves no HTML (a PDF, a CSV) is fetched
    and its text read; a reset is skipped when the next start is the same seed and the state is unchanged.
    A start page (config routes, screens.md routes, task start pages) left unread at the time budget is a gap, never a
    WARN; only linked pages past the cap or the budget are. required: the env overrides of the cap and budget are ignored.
    Places and reasons carry routes through mask and _shape and exception class names only, never a value."""
    from bench_common import Env, load_tasks, task_clock
    from fidelity import read_screens
    from walk_golden import new_page, open_browser, open_path
    env = Env(base)
    routes = [*(cfg.get("routes") or ["/"]), *(s["route"] for s in read_screens(root))]
    templates = [t for r in dict.fromkeys(routes) if (t := _template(r))]  # each read once, at its first concrete link
    starts = [(0, None, task_clock(cfg), r) for r in dict.fromkeys(routes) if not _template(r)]
    out, gaps, warns = [], [], []
    try:
        tasks = load_tasks(root, None)
    except BenchError:
        tasks = []
        gaps.append("task start pages (the tasks did not load)")
    starts += [(int(t.get("seed", 0)), str(t["id"]), task_clock(cfg, t), str(t.get("start", "/"))) for t in tasks]
    pcfg, seen = {**cfg, "base_url": base}, set()  # a text already read is not read again
    queued = {r for _, tid, _, r in starts if tid is None}
    cap = PAGE_MAX if required else int(os.environ.get("BENCH_RENDER_PAGE_MAX", PAGE_MAX))
    budget = RENDER_BUDGET_S if required else float(os.environ.get("BENCH_RENDER_BUDGET_S", RENDER_BUDGET_S))
    n_start = len(starts)  # the listed pages; what a page links to is appended after them
    pages_read, unread, t0 = 0, [], time.time()
    last = None  # (start key, state JSON right after that reset)
    from playwright.sync_api import Error as PwError
    pw, browser = open_browser()
    try:
        page = new_page(browser, pcfg)
        i = 0
        while i < len(starts):
            if time.time() - t0 > budget:
                for to, n, what in ((gaps, slice(i, n_start), "start page(s)"),
                                    (warns, slice(max(i, n_start), None), "linked page(s)")):
                    if left := [_shape(mask(r)) for _, _, _, r in starts[n]]:
                        to.append(f"time budget {budget:.0f} s reached: {len(left)} {what} not read: "
                                  + ", ".join(left[:10]) + (" ..." if len(left) > 10 else ""))
                break
            seed, tid, clock, route = starts[i]
            i += 1
            how = _shape(mask(f"{route} ({tid + ' start' if tid else f'seed {seed}'})"))
            key = (seed, tid, clock)
            try:  # the same start and an unchanged state: no reset needed
                same = last is not None and last[0] == key and \
                    json.dumps(env.state(), indent=1, sort_keys=True) == last[1]
            except BenchError:
                same = False
            if not same:
                try:
                    env.start(seed, tid, clock)
                except BenchError:
                    gaps.append(f"{how}: reset failed")
                    last = None
                    continue
                try:
                    st = json.dumps(env.state(), indent=1, sort_keys=True)
                    last = (key, st)
                    if st not in seen:
                        seen.add(st)
                        out.append((mask(f"rendered /__bench/state ({tid + ' start' if tid else f'seed {seed}'})"), st))
                except BenchError:
                    last = None  # the clone does not serve its state: the pages are still read
            url = base.rstrip("/") + route
            if "#" not in route:  # a link that serves no HTML (a PDF, a CSV) is read as a document
                try:
                    resp = page.request.get(url, timeout=20000)
                    ctype = (resp.headers.get("content-type") or "").lower()
                except PwError:
                    ctype = ""
                if ctype and "html" not in ctype:
                    text = _document_text(route.split("?")[0], ctype, resp.body())
                    if text is None:
                        warns.append(f"unscanned document {how} ({ctype.split(';')[0]}: nothing here reads it)")
                    elif text not in seen:
                        seen.add(text)
                        out.append((f"rendered {how}", text))
                    continue
            try:
                if "#" in route:  # a hash route loads fresh: a same-document hash change may render nothing new
                    page.goto("about:blank")
                open_path(page, pcfg, route)
                texts = []
                for fr in page.frames:  # iframes too: a frame's text is the page's
                    try:
                        texts.append(fr.evaluate(PAGE_TEXT_JS))
                    except PwError:
                        if fr is page.main_frame:
                            raise
                text = "\n".join(texts)
            except (PwError, OSError) as e:  # a redirect can destroy the context: read the rest
                gaps.append(f"{how}: page did not load or read ({type(e).__name__})")
                page.context.close()
                page = new_page(browser, pcfg)
                last = None
                continue
            if text not in seen:
                seen.add(text)
                out.append((f"rendered {how}", text))
            links = []
            for fr in page.frames:  # every same-origin place the page leads to is read too, at seed 0
                try:
                    links += fr.evaluate(PAGE_LINKS_JS)
                except PwError:
                    pass
            for r in links:
                if r in queued or r.startswith("/__bench"):
                    continue
                t = next((t for t in templates if t.match(r)), None)
                if t is not None:  # a parameterised route's first concrete link is always read
                    templates.remove(t)
                elif pages_read >= cap:
                    unread.append(r)
                    queued.add(r)
                    continue
                else:
                    pages_read += 1
                queued.add(r)
                starts.append((0, None, task_clock(cfg), r))
    finally:
        browser.close()
        pw.stop()
    if unread:
        shown = [_shape(mask(r)) for r in unread]
        warns.append(f"page cap {cap} reached: {len(shown)} linked route(s) not read: " + ", ".join(shown[:10])
                     + (" ..." if len(shown) > 10 else ""))
    return out, gaps, warns


def diff_added(root: Path, ref: str) -> list[tuple[str, int, str]]:
    r = subprocess.run(["git", "-C", str(root), "diff", "--no-color", "-U0", ref, "--", "."],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise BenchError(f"git diff {ref} failed: {r.stderr.strip()[:200]}")
    out, path, n = [], None, 0
    for line in r.stdout.splitlines():
        if line.startswith("+++ "):
            path = None if line[4:] == "/dev/null" else line[4:].removeprefix("b/")
        elif line.startswith("@@"):
            n = int(re.search(r"\+(\d+)", line).group(1))
        elif line.startswith("+") and path:
            out.append((path, n, line[1:]))
            n += 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="*", type=Path)
    ap.add_argument("--url", action="append", default=[])
    ap.add_argument("--git-diff", metavar="REF")
    ap.add_argument("--history", action="store_true", help="scan the git history (part of the default scan)")
    ap.add_argument("--export", metavar="DIR", type=Path, help="scan a built export/deploy directory")
    ap.add_argument("--base-url")
    ap.add_argument("--rendered", action="store_true",
                    help="the text each screen of the running clone shows after a seeded reset, and its state")
    ap.add_argument("--staged", metavar="WORKTREE", type=Path)
    ap.add_argument("--include-unshipped", action="store_true",
                    help="a PATH directory's walk also reads what never ships (clone/private, recordings, inputs, ...)")
    ap.add_argument("--secret-selftest", action="store_true",
                    help="exit 0 only if the API-key matcher catches a fake key (git_hooks.py check runs this)")
    a = ap.parse_args()
    if a.secret_selftest:
        fake = "const k = '" + "sk-ant-" + "api03-" + "FAKE" * 10 + "';"
        ok = secret_lines("ok\n" + fake) == [2] and not secret_lines("sk-ant-short") and len(_scanner_probe(fake)) == 1
        print("RESULT: GREEN — API-key matcher catches a fake key" if ok else "RESULT: RED — API-key matcher missed a fake key")
        return 0 if ok else 1
    idx = os.environ.get("GIT_INDEX_FILE")
    if a.staged:  # git's hook variables name the worktree's index; this project's own git calls must not see them
        for k in GIT_ENV:
            os.environ.pop(k, None)
    try:
        root = find_root()
        cfg = load_config(root)
    except BenchError as e:
        die(str(e))
    log = Log(root, "deid_rendered" if a.rendered else "deid_scan")
    full = not (a.paths or a.url or a.git_diff or a.history or a.export or a.staged or a.rendered)
    # validation_report counts only a full scan of HEAD with nothing uncommitted (one page, a diff or an old log
    # proves nothing about what ships)
    log("scope: full (every git-tracked file plus clone/, file paths, images, and the git history)" if full else
        f"scope: subset ({len(a.paths)} path(s), {len(a.url)} url(s), git diff {a.git_diff or '-'})"
        + (" + rendered text (own server)" if a.rendered else "")
        + (" + history" if a.history else "") + (f" + export {a.export}" if a.export else ""))
    if _git(root, "ls-files", "--", "clone/config.json"):
        dirty = bool(_git(root, "status", "--porcelain", "--untracked-files=no", "--", "."))
        log(f"build: {_git(root, 'rev-parse', 'HEAD')[:12]} (the tree)"
            + (" (uncommitted changes: commit before citing this log)" if dirty else ""))
    # a declaration problem is RED, and the scan still runs (never-ship paths, media) so every problem shows at once
    real, bind = real_people(root, cfg)
    pd = cfg.get("personal_data_file")
    tfile, red = None, [bind] if bind else []
    if pd is None or str(pd).lower() == "none":
        if real:
            red.append(f"config.personal_data_file is {'unset' if pd is None else 'none'} while real_people is true: "
                       "point it at a git-ignored file listing the names and IDs the recordings show")
        else:
            log("note: personal_data_file is \"none\" and real_people was false at intake; no terms to scan for")
    elif not (root / pd).resolve().is_file():
        red.append(f"personal_data_file {pd} does not exist")
    else:
        tfile = (root / pd).resolve()
    terms = load_terms(tfile)
    if tfile and not terms and real:
        red.append(f"{pd} has no terms while real_people is true: list the names and IDs the recordings show")
    sc = Scanner(root, terms, tfile.read_bytes() if tfile else b"")
    terms_rel = tfile.relative_to(root.resolve()).as_posix() if tfile and tfile.is_relative_to(root.resolve()) else None
    n_lines, hist = 0, ""
    rroot, cur = root.resolve(), []
    try:
        if a.paths or full:
            skipped: dict = {}
            shipping: list = []
            links: list = []
            files = (expand([p.resolve() for p in a.paths], root=None if a.include_unshipped else rroot,
                            skipped=skipped, shipping=shipping, links=links)
                     if a.paths else default_files(root, never_ship_checked=True))
            if skipped:   # raw recording-derived material is private by design: never a silent skip
                how = ("git-ignored file(s) that never ship" if git_files(root, "--cached") is not None else
                       "file(s) by never-ship pattern (no git repository)")
                log(f"skipped {sum(skipped.values())} {how} ({', '.join(sorted(skipped))}): "
                    "--include-unshipped scans them")
            shipped_links = git_ignored(rroot, [Path(os.path.abspath(d)).relative_to(rroot).as_posix() for d, _ in links])
            red += [f"{terms.mask(Path(os.path.abspath(d)).relative_to(rroot).as_posix())}: a symlinked directory "
                    f"{why}: what it serves ships through the link but is not scanned; replace the link with the "
                    "synthetic files themselves" for d, why in links
                    if shipped_links is None or Path(os.path.abspath(d)).relative_to(rroot).as_posix() not in shipped_links]
            red += never_ship_reds([(r, r) for r in shipping], terms_rel, terms, "tracked or not git-ignored",
                                   "`git rm -r --cached` it if tracked, and add {pat} to .gitignore")
            cur = [f.resolve().relative_to(rroot).as_posix() for f in files if f.resolve().is_relative_to(rroot)]
            frames = frame_blobs(root)
            red += frame_copy_reds(frames, [(r, blob_id((rroot / r).read_bytes())) for r in cur
                                            if Path(r).suffix.lower() in IMAGE_EXT and not never_ship(r, None)],
                                   "shipped", terms.mask)
            for f in files:
                if f.resolve() == tfile:
                    continue  # the list itself (a git-ignored file: the never-ship check REDs it when it is not)
                try:
                    data = f.read_bytes()
                except OSError:
                    continue
                where = sc.where(f)
                sc.path(where, where)
                sc.content(where, f.name, data, f)
        if a.staged:
            with tempfile.TemporaryDirectory(prefix="bc-staged-") as td:
                prefix = _git(root, "rev-parse", "--show-prefix")
                rels, base = staged_copy(a.staged.resolve(), prefix, Path(td), idx)
                red += frame_copy_reds(frame_blobs(root), [(r, blob_id((base / r).read_bytes())) for r in rels
                                                           if Path(r).suffix.lower() in IMAGE_EXT and (base / r).is_file()
                                                           and not (base / r).is_symlink()], "staged", terms.mask)
                red += never_ship_reds([(p, p) for p in rels], terms_rel, terms, "staged",
                                       "`git rm -r --cached` it and add {pat} to .gitignore")
                for rel in rels:
                    f = base / rel
                    data = os.readlink(f).encode() if f.is_symlink() else f.read_bytes() if f.is_file() else None
                    if data is not None:
                        sc.path(rel, rel)
                        sc.content(rel, f.name, data, None if f.is_symlink() else f)
        if full:  # recordings-derived material: a leak when tracked, and one `git add -A` away when not ignored
            tracked = git_files(root, "--cached") or []
            others = git_files(root, "--others", "--exclude-standard") or []
            red += never_ship_reds([(p, p) for p in tracked], terms_rel, terms, "tracked",
                                   "`git rm -r --cached` it and add {pat} to .gitignore")
            red += never_ship_reds([(p, p) for p in others], terms_rel, terms, "not git-ignored",
                                   "the next `git add -A` ships it: add {pat} to .gitignore")
        if a.export:
            d = a.export.resolve()
            if not d.is_dir():
                raise BenchError(f"--export {a.export} is not a directory")
            red += frame_copy_reds(frame_blobs(root), [(f.relative_to(d).as_posix(), blob_id(f.read_bytes()))
                                                       for f in expand([d], set()) if f.suffix.lower() in IMAGE_EXT],
                                   "in the export", terms.mask)
            for f in expand([d], set()):
                rel = str(f.relative_to(d))
                where = sc.where(f)
                sc.path(where, rel)
                if never_ship(rel, None):
                    red.append(f"{terms.mask(where)}: never-ship file (video or raw OCR) in the export: remove it")
                sc.content(where, f.name, f.read_bytes(), f)
        if full or a.history:
            hist = scan_history(root, sc, log)
            objs = (ln.split(" ", 1) for ln in subprocess.run(["git", "-C", str(root), "rev-list", "--objects", "--all"],
                                                               capture_output=True, text=True).stdout.splitlines()
                    if " " in ln)
            red += frame_copy_reds(frame_blobs(root), sorted({(p, b) for b, p in objs if not never_ship(p, None)
                                                              and Path(p).suffix.lower() in IMAGE_EXT}),
                                   "in history", terms.mask)
            red += never_ship_reds(sc.history_paths, terms_rel, terms, "in history",
                                   "rewrite history (git filter-repo --invert-paths --path ...) before anything is "
                                   "pushed")
        base = (a.base_url or cfg["base_url"]).rstrip("/")
        for u in a.url:
            url = base + u if u.startswith("/") else u
            try:
                with urllib.request.urlopen(url, timeout=20) as r:
                    html = r.read().decode("utf-8", "replace")
            except OSError as e:
                raise BenchError(f"GET {url} failed: {e}")
            sc.n_files += 1
            sc.text(url, html)
        if a.rendered:  # the DONE gate (gates.py, quick_check) sets BENCH_RENDER_REQUIRED=1: a gap is RED there
            required, srv, gaps = os.environ.get("BENCH_RENDER_REQUIRED") == "1", None, []
            try:
                srv, rbase = start_own_server(root, cfg)
                log(f"rendered: own server started at {rbase}")
                got, gaps, warns = rendered_texts(root, cfg, rbase, terms.mask, required)
                for w in warns:
                    log(f"WARN rendered: {w}")
                for where, text in got:
                    sc.n_files += 1
                    sc.text(where, text)
            except BenchError as e:
                gaps.append(f"clone not running ({terms.mask(str(e))[:160]})")
            except Exception as e:  # noqa: BLE001 — Chromium failed to launch, etc.: a reason, never a silent stop
                gaps.append(f"clone not running ({type(e).__name__})")
            finally:
                if srv is not None:
                    stop_server(srv)
            for g in gaps:
                if required:
                    red.append(f"rendered text not scanned: {g}")
                else:
                    log(f"WARN rendered text not scanned: {g}")
        if a.git_diff:
            added = diff_added(root, a.git_diff)
            n_lines = len(added)
            for path, n, text in added:
                if (root / path).resolve() != tfile:
                    scan_lines(terms.mask(path), [(n, text)], terms, sc.hits)
    except BenchError as e:
        die(str(e))
    sc.save_cache()
    red = sc.hits + red + (scope_problems(root, sc.n_files) if full else [])
    if sc.no_ocr:
        red.append(f"{len(sc.no_ocr)} image(s) not scanned: no OCR engine (needs Apple Vision via "
                   f"pyobjc-framework-Vision, or the tesseract binary); first: {sc.no_ocr[0]}")
    for u in sc.unscanned:
        log(f"WARN {u}: PDF not scanned (pdftotext is not installed)")
    if sc.binary:
        log(f"WARN not scanned (binary): {len(sc.binary)} file(s); first: {sc.binary[0]}")
    scope = (f"{sc.n_files} file(s)/page(s), {sc.n_images} image(s)/PDF(s)" + (f", {hist}" if hist else "")
             + (f", {n_lines} added line(s) since {a.git_diff}" if a.git_diff else ""))
    log(f"scanned {scope} for {len(terms)} term(s) from {pd}")
    if any("personal-data term #" in r for r in red):  # builds bisected this script to learn what a hit means
        log(f"fix: term #N = line N of {pd}, comments counted (sed -n Np); (fuzzy) = a near spelling. Put an "
            "invented value there; re-run. A `rendered` hit is assembled at render time from parts no file holds whole: "
            "find the template or seed field that builds it and surrogate its parts (a counter or index too)")
    return log.finish(red, f"no personal-data term in {scope}")


if __name__ == "__main__":
    sys.exit(main())
