#!/usr/bin/env python3
"""gates.py PROJECT [--port N]: the three hard gates on HEAD, and nothing else (DONE never needs the full
quick_check).

  server        the app starts (CONTRACT.json `start`) and answers /__bench/state;
  check_env     it resets and is deterministic (verify-benchmark check_env.py);
  privacy_gate  no recorded personal data ships (privacy_gate.sh on the committed tree; a dirty tree is RED: commit);
                BENCH_RENDER_REQUIRED=1, so its rendered_text step (own server) is RED when it cannot scan.
The request's own task check is a to-do, not a gate; its result is clone/evidence/validate.txt (stage.VALIDATE_CMD).
Writes clone/evidence/gates-<HEAD>.txt and .json (the same schema as quick_check's, steps server/check_env/
privacy_gate), which stage.gates_cover reads. Run it in the foreground (Bash timeout 600000); a few minutes. Exit 0 only on GREEN.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from quick_check import RES, V, check, free_port, git, wait_up  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project")
    ap.add_argument("--port", type=int)
    a = ap.parse_args(argv)
    root = Path(a.project).resolve()
    cfg = json.loads((root / "clone" / "config.json").read_text())
    st = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root, capture_output=True,
                        text=True).stdout
    dirty = [ln for ln in st.splitlines() if ln.strip() and not ln.endswith(".pyc")]
    head = git(root, "rev-parse", "--short=7", "HEAD")
    contract = json.loads((root / str(cfg.get("contract_file") or "CONTRACT.json")).read_text())
    port = a.port or free_port(cfg, root)  # leased under root: privacy's own server leases there too
    base = f"http://127.0.0.1:{port}"
    priv = None if dirty else subprocess.Popen(["bash", str(V / "privacy_gate.sh"), str(root)], cwd=root,
                                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                               env={**os.environ, "BENCH_RENDER_REQUIRED": "1"})
    srv = subprocess.Popen(f"{contract['start']} {port}", shell=True, cwd=root, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True)
    results: dict[str, tuple[str, list[str]]] = {}
    try:
        if not wait_up(base, srv):
            results["server"] = ("RED", [f"server: `{contract['start']} {port}` did not answer {base}/__bench/state"])
        else:
            results["check_env"] = check("check_env", [sys.executable, str(V / "check_env.py"), "--base-url", base],
                                         root)
    finally:
        try:
            os.killpg(srv.pid, signal.SIGTERM)  # the server's own process group, started above
        except OSError:
            pass
    if priv is not None:
        out, _ = priv.communicate(timeout=1800)
        m = RES.findall(out)
        pv = "GREEN" if priv.returncode == 0 and m and m[-1] == "GREEN" else "RED"
        results["privacy_gate"] = (pv, [f"privacy_gate: {ln[:240]}" for ln in out.splitlines()
                                        if pv == "RED" and (ln.lstrip().startswith(("RED", "fix:"))
                                                            or ln.startswith("RESULT"))])
    else:
        results["privacy_gate"] = ("RED", ["privacy_gate: RED not run on uncommitted files: commit (commit_units), "
                                           "then run gates.py again"])
    verdict = "RED" if any(v == "RED" for v, _ in results.values()) else "GREEN"
    tag = head + ("-dirty" if dirty else "")
    lines = [f"{k}: {v}" for k, (v, _) in results.items()] + [ln for _, ls in results.values() for ln in ls]
    lines.append(f"RESULT: {verdict} head {tag} (gates: server, check_env, privacy_gate)")
    ev = root / "clone" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"gates-{tag}.txt").write_text("\n".join(lines) + "\n")
    (ev / f"gates-{tag}.json").write_text(json.dumps({
        "verdict": verdict, "head": head, "tag": tag, "dirty": bool(dirty),
        "steps": {k: {"verdict": v, "lines": ls} for k, (v, ls) in results.items()}}, indent=1))
    print("\n".join(lines))
    return 0 if verdict == "GREEN" else 1


if __name__ == "__main__":
    sys.exit(main())
