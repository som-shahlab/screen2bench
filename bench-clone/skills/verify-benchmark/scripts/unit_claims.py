"""Claims of running builder units, shared by commit_units.sh and the DONE hold.

A claim is <git dir>/bench-units/claims/<unit>: the epoch it was made on line 1, then one owned path per line (relative
to the repo root). Each commit of the unit renews the stamp; its `--final` commit moves it to .released-<unit>; it
lapses CLAIM_TTL seconds after its last renewal, and all claims lapse once the finish clock has started.

As a script (commit_units.sh): `unit_claims.py <claims dir> <this unit> <ttl> <repo top> <changed path>...` prints the changed
paths no other unit's live claim covers, one per line, after one `#bench-clone: left out ...` line per claiming unit.
"""
import os
import sys
import time

CLAIM_TTL = 1200.0  # seconds since the claim's last renewal (long enough for a builder's first screen commit); commit_units.sh reads BENCH_UNITS_CLAIM_TTL, same default


def finishing(top: str) -> bool:
    """The build's finish clock has started (the hooks stamp finish_at in clone/.hooks/holds.json at FINISH NOW): the
    close-out commits every file, claimed or not."""
    try:
        import json
        return "finish_at" in json.loads(open(os.path.join(top, "clone", ".hooks", "holds.json")).read())
    except (OSError, ValueError, TypeError):
        return False


def live(claims_dir: str, ttl: float = CLAIM_TTL, skip: str = "") -> dict[str, list[str]]:
    """{unit: [paths]} for every claim younger than ttl, except the unit `skip`."""
    out = {}
    try:
        names = os.listdir(claims_dir)
    except OSError:
        return out
    for n in sorted(names):
        if n.startswith(".") or n.endswith(".tmp") or n == skip:
            continue
        try:
            lines = open(os.path.join(claims_dir, n)).read().splitlines()
            if time.time() - float(lines[0]) > ttl:
                continue
        except (OSError, ValueError, IndexError):
            continue
        out[n] = [p for p in lines[1:] if p]
    return out


def owner(path: str, claims: dict[str, list[str]], overlap: bool = False) -> str | None:
    """The unit whose claim covers path (the path itself or a folder above it), else None. overlap: also a claim on a
    path inside the folder `path` (a new claim on `app` would hold a builder's app/screens/g1.js)."""
    for u, paths in claims.items():
        for p in paths:
            if path == p or path.startswith(p.rstrip("/") + "/") or (overlap and p.startswith(path.rstrip("/") + "/")):
                return u
    return None


def main(argv: list[str]) -> int:
    overlap = argv[1:2] == ["--overlap"]  # commit_units.sh --claim: refuse paths that hold or sit in a live claim
    argv = argv[1:] if overlap else argv
    claims_dir, me, ttl, top, files = argv[1], argv[2], float(argv[3]), argv[4], argv[5:]
    claims = {} if finishing(top) else live(claims_dir, ttl, skip=me)
    keep, left = [], {}
    for f in files:
        u = owner(f, claims, overlap)
        if u:
            left[u] = left.get(u, 0) + 1
        else:
            keep.append(f)
    for u, k in sorted(left.items()):
        print(f"#bench-clone: left out {k} file(s) unit {u} is still building (it commits them itself)")
    for f in keep:
        print(f)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
