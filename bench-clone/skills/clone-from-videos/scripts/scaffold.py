#!/usr/bin/env python3
"""scaffold.py PROJECT: lays down everything a clone needs before any screen exists, with no model tokens.

- the app template (server.py with the /__bench contract, app/ shell, actions/, tools/contract.py): a file that
  already exists is never overwritten (it belongs to the build);
- the replay tools (walk_golden.py, agent_view.py, bench_common.py, milestones.py) into tools/, refreshed from the plugin every run;
- the contract file (config `contract_file`, default CONTRACT.json) when absent;
- `tasks` -> `clone/tasks` (a link) when nothing named tasks exists: the benchmark contract's folder and the checks'
  folder are one;
- config `build_mode` once prep exists: "solo" when brief.py says the clone fits one context, else "workflow".

It does not commit: it prints the paths to `git add`. Needs clone/config.json (intake). Exit 0, or 2 on a usage error.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3]
TEMPLATE = PLUGIN / "skills" / "build-environment" / "assets" / "app-template"
VERIFY = PLUGIN / "skills" / "validate-benchmark" / "scripts"
TOOLS = ("walk_golden.py", "agent_view.py", "bench_common.py", "milestones.py")
CONTRACT = {"start": "python3 server.py --port",
            "reset": "python3 tools/contract.py reset",
            "golden": "python3 tools/contract.py golden",
            "eval": "python3 tools/contract.py eval"}


def scaffold(root: Path) -> dict:
    cfg_path = root / "clone" / "config.json"
    if not cfg_path.is_file():
        raise SystemExit(f"scaffold: no {cfg_path} (run intake first)")
    cfg = json.loads(cfg_path.read_text())
    out = {"written": [], "kept": [], "tools": []}
    for src in sorted(p for p in TEMPLATE.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        dst = root / src.relative_to(TEMPLATE)
        rel = str(dst.relative_to(root))
        if dst.exists():
            out["kept"].append(rel)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst); os.chmod(dst, 0o644)  # a read-only plugin's 444 mode must not carry over
        out["written"].append(rel)
    (root / "tools").mkdir(exist_ok=True)
    for name in TOOLS:
        shutil.copyfile(VERIFY / name, root / "tools" / name); os.chmod(root / "tools" / name, 0o755)  # same: no read-only mode carried over
        out["tools"].append(f"tools/{name}")
    if (root / "clone" / "private" / "packets").is_dir() and "build_mode" not in cfg:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from brief import build as brief_build  # noqa: E402
        cfg["build_mode"] = "solo" if brief_build(root, 90000, 40)[1]["fits"] else "workflow"
        cfg_path.write_text(json.dumps(cfg, indent=1) + "\n")
        out["written"].append("clone/config.json")
    # the benchmark contract reads tasks/<id>.json at the root; every plugin check reads
    # clone/tasks. One folder under both names, so a build cannot write its tasks where only one side looks
    tasks = root / "tasks"
    if not tasks.exists() and not tasks.is_symlink():
        (root / "clone" / "tasks").mkdir(parents=True, exist_ok=True)
        tasks.symlink_to(Path("clone") / "tasks", target_is_directory=True)
        out["written"].append("tasks")
    out["mode"] = cfg.get("build_mode", "workflow")
    contract = root / str(cfg.get("contract_file") or "CONTRACT.json")
    if contract.exists():
        out["kept"].append(str(contract.relative_to(root)))
    else:
        contract.write_text(json.dumps(CONTRACT, indent=1) + "\n")
        out["written"].append(str(contract.relative_to(root)))
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    root = Path(argv[0]).resolve()
    out = scaffold(root)
    print(f"scaffold: wrote {len(out['written'])}, kept {len(out['kept'])} existing, refreshed {len(out['tools'])} tools"
          f" · build_mode {out['mode']}" + (" (stage.py)" if out["mode"] == "solo" else " (build workflow)"))
    paths = out["written"] + out["tools"]
    if paths:
        print("git add " + " ".join(paths))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
