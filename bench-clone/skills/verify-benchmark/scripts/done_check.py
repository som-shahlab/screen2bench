"""The done gate for a clone: every claim the final report makes, checked from its result.

usage: python3 done_check.py [--sha REV]                     (from the clone project)
       python3 done_check.py --probe-public URL                (helper used by release_chain.sh)
       python3 done_check.py --probe-health URL SHA [--wait S] (helper used by release_chain.sh)
Checks (config keys from clone/config.json "release"):
  1. HEAD's check passed: clone/evidence/ci/<HEAD sha>.txt (ci_watch.sh) starts with "RESULT: GREEN".
  2. No-login 200 on release.public_url: a plain GET (no cookies, no token) returns 200 and is not a protection wall
     (a 401/403, a redirect to another host, or a page carrying a known SSO/login-wall marker; add your own with
     release.login_markers).
  3. The live personal-data scan is clean: deid_scan.py --url <public_url> is GREEN.
  4. clone/REPORT.md has a heading, with content under it, for each of: Link, Pages and features, Tasks and scores,
     Intended quirks, Unintended quirks, Walkthrough.
  5. release.harness_export_check (optional shell command, run in the project dir) exits 0, e.g. a re-export of the
     tasks to the target harness diffed byte-for-byte against the shipped copy.
Writes clone/evidence/done-<sha>.log. GREEN = all checks pass; RED lists every failing check, not just the first.
--probe-public / --probe-health print one RESULT line and exit 0 (GREEN) or 1 (RED). --probe-health polls until the
health body reports SHA (JSON "sha"/"commit"/"git_sha" prefix-equal to SHA, or SHA in the text) or --wait seconds pass.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bench_common import BenchError, die, find_root, load_config  # noqa: E402

HEADINGS = ["Link", "Pages and features", "Tasks and scores", "Intended quirks", "Unintended quirks", "Fidelity",
            "Personal data", "Walkthrough"]
# protection walls seen in front of a "public" demo (Vercel SSO / deployment protection, generic auth gateways)
WALL_MARKERS = ["Vercel Authentication", "vercel.com/sso", "_vercel_sso", "Log in to Vercel", "Authentication Required",
                "sso-api"]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # handled by hand, so a hop to another host is seen
        return None


def _get(url: str, timeout: float = 20) -> tuple[int, str, str]:
    """(status, final url, body) of a cookie-less GET, following same-host redirects only (up to 5)."""
    opener = urllib.request.build_opener(_NoRedirect)
    host = urllib.parse.urlsplit(url).netloc
    for _ in range(6):
        try:
            with opener.open(urllib.request.Request(url, headers={"User-Agent": "bench-clone-done-check"}),
                             timeout=timeout) as r:
                return r.status, url, r.read(2_000_000).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                nxt = urllib.parse.urljoin(url, e.headers["Location"])
                if urllib.parse.urlsplit(nxt).netloc != host:
                    return e.code, nxt, ""
                url = nxt
                continue
            return e.code, url, (e.read(200_000) or b"").decode("utf-8", "replace")
    return -1, url, ""  # more than 5 same-host redirects


def probe_public(url: str, extra_markers: list[str] | None = None) -> str | None:
    """None if a no-login GET of url is a plain 200 page; else why not."""
    try:
        code, final, body = _get(url)
    except (urllib.error.URLError, OSError) as e:
        return f"GET {url} failed: {e}"
    if code == -1:
        return f"GET {url} redirects more than 5 times"
    if code in (301, 302, 303, 307, 308):
        return f"GET {url} redirects to another host ({final}): a login/SSO wall, not a public page"
    if code != 200:
        return f"GET {url} returned {code}" + (" (login required: the site is not public)" if code in (401, 403) else "")
    low = body.lower()
    hit = next((m for m in WALL_MARKERS + list(extra_markers or []) if m.lower() in low), None)
    if hit:
        return f"GET {url} is 200 but shows a login wall (marker {hit!r})"
    return None


def health_reports(body: str, sha: str) -> bool:
    try:
        h = json.loads(body)
    except ValueError:
        h = None
    if isinstance(h, dict):
        got = next((str(h[k]) for k in ("sha", "commit", "git_sha") if h.get(k)), "")
        if got:
            n = min(len(got), len(sha))
            return n >= 7 and got[:n].lower() == sha[:n].lower()
    return sha[:7].lower() in body.lower()


def probe_health(url: str, sha: str, wait: float) -> str | None:
    """None once url reports sha; else the last thing it said when `wait` ran out."""
    t_end, last = time.time() + wait, ""
    while True:
        try:
            code, _final, body = _get(url)
            if code == 200 and health_reports(body, sha):
                return None
            last = f"{code} {body.strip()[:160]!r}"
        except (urllib.error.URLError, OSError) as e:
            last = f"error {e}"
        if time.time() >= t_end:
            return f"{url} does not report {sha} after {wait:.0f} s (last: {last}); the deploy did not ship this commit"
        time.sleep(min(5.0, max(0.2, t_end - time.time())))


def report_problems(path: Path) -> list[str]:
    if not path.is_file():
        return [f"{path.name} is missing"]
    lines = path.read_text().splitlines()
    heads = [(i, len(m.group(1)), m.group(2).strip()) for i, ln in enumerate(lines)
             if (m := re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", ln))]
    out = []
    for want in HEADINGS:
        found = [(i, lvl) for i, lvl, text in heads if text.lower().startswith(want.lower())]
        if not found:
            out.append(f"REPORT.md has no heading {want!r}")
            continue
        i, lvl = found[0]
        end = next((j for j, lv, _ in heads if j > i and lv <= lvl), len(lines))
        if not any(ln.strip() for ln in lines[i + 1:end]):
            out.append(f"REPORT.md heading {want!r} has nothing under it")
    return out


def git_short(root: Path, rev: str) -> str | None:
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=7", rev], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sha", default="HEAD", help="commit whose check must be GREEN (default HEAD)")
    ap.add_argument("--probe-public", metavar="URL")
    ap.add_argument("--probe-health", nargs=2, metavar=("URL", "SHA"))
    ap.add_argument("--wait", type=float, default=0, help="with --probe-health: keep polling this many seconds")
    a = ap.parse_args()
    if a.probe_public or a.probe_health:
        if a.probe_public:
            try:
                markers = (load_config(find_root()).get("release") or {}).get("login_markers")
            except (BenchError, ValueError, OSError):
                markers = None
            why = probe_public(a.probe_public, markers)
            ok = f"no-login GET {a.probe_public} returned 200"
        else:
            why = probe_health(a.probe_health[0], a.probe_health[1], a.wait)
            ok = f"{a.probe_health[0]} reports {a.probe_health[1]}"
        print(f"RESULT: RED — {why}" if why else f"RESULT: GREEN — {ok}")
        return 1 if why else 0

    try:
        root = find_root()
        cfg = load_config(root)
    except BenchError as e:
        die(str(e))
    rel = cfg.get("release") or {}
    sha = git_short(root, a.sha)
    if not sha:
        die(f"no commit {a.sha} (the clone project must be in a git repo)")
    lines: list[str] = []
    red: list[str] = []

    def check(name: str, why: str | None, ok: str) -> None:
        lines.append(f"{'FAIL' if why else 'ok  '} {name}: {why or ok}")
        print(lines[-1], flush=True)
        if why:
            red.append(f"{name}: {why}")

    f = root / "clone" / "evidence" / "ci" / f"{sha}.txt"
    first = (f.read_text().splitlines() or [""])[0] if f.is_file() else ""
    check("ci", None if first.startswith("RESULT: GREEN") else
          (f"{f.relative_to(root)} says: {first[:160]}" if first else f"no check result at {f.relative_to(root)}"),
          first[:160])

    url = rel.get("public_url")
    if not url:
        check("public", "config release.public_url is unset", "")
        check("deid-live", "config release.public_url is unset", "")
    else:
        check("public", probe_public(url, rel.get("login_markers")), f"no-login GET {url} returned 200")
        r = subprocess.run([sys.executable, str(Path(__file__).parent / "deid_scan.py"), "--url", url],
                           cwd=root, capture_output=True, text=True)
        res = next((ln for ln in r.stdout.splitlines() if ln.startswith("RESULT")), f"no RESULT line (exit {r.returncode})")
        check("deid-live", None if res.startswith("RESULT: GREEN") else res[:200], res[:200])

    probs = report_problems(root / "clone" / "REPORT.md")
    check("report", "; ".join(probs) if probs else None, f"clone/REPORT.md has all {len(HEADINGS)} headings")

    cmd = rel.get("harness_export_check")
    if cmd:
        r = subprocess.run(["bash", "-c", cmd], cwd=root, capture_output=True, text=True)
        tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
        lines.extend(f"     | {t}" for t in tail)
        check("harness-export", f"`{cmd}` exited {r.returncode}: {' / '.join(tail)[:200]}" if r.returncode else None,
              f"`{cmd}` exited 0")
    else:
        check("harness-export", None, "not configured (release.harness_export_check unset): skipped")

    result = (f"RESULT: RED — {sha}: {len(red)} check(s) failed; first: {red[0][:200]}" if red else
              f"RESULT: GREEN — {sha}: ci GREEN, public no-login 200, live scan clean, REPORT.md complete")
    out = root / "clone" / "evidence" / f"done-{sha}.log"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines + [result]) + "\n")
    print(result)
    print(f"log: {out.relative_to(root)}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
