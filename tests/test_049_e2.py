"""Fanout's default build groups are sized by recorded frames (one per 45, 2 to 6, at most the workflow
concurrency), so no builder starts with ~100 frames to read; --groups still overrides and one page's types share a
group."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

BC = Path(__file__).resolve().parents[1] / "bench-clone"
sys.path.insert(0, str(BC / "hooks"))
sys.path.insert(0, str(BC / "skills" / "clone-from-videos" / "scripts"))
import fanout  # noqa: E402
import holds  # noqa: E402


def make(r: Path, counts: list[int], concurrency=None, page_of=lambda t: t) -> Path:
    """A project with one screen per type, counts[i] recorded frames for type i+1; page_of(t) names its route."""
    pv = r / "clone" / "private"
    (pv / "brief").mkdir(parents=True)
    cfg = {"build_mode": "solo", "ports": {"main": 9012, "range": [9101, 9140]}}
    if concurrency is not None:
        cfg["concurrency"] = concurrency
    (r / "clone" / "config.json").write_text(json.dumps(cfg))
    lines, index, screens_md = [], {"screens": [], "frames": {}}, []
    for t, n in enumerate(counts, 1):
        typ, sid = f"T{t:02d}", f"s{t:03d}"
        lines.append(f"- {typ} · {'workflow' if t <= 2 else 'secondary'} · 1 screen(s) · x")
        fr = [f"v1/v1_t{t:02d}{k:03d}" for k in range(n)]
        for f in fr:
            p = r / "clone" / "frames" / f"{f}.jpg"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"jpg")
            index["frames"][f] = {"screen": sid}
        index["screens"].append({"id": sid, "frames": n, "key_frames": [f"clone/frames/{fr[0]}.jpg"]})
        (pv / "brief" / f"{typ}.md").write_text(
            f"# {typ}: one screen type, 1 recorded screen(s): {sid}\n\n### {sid} · x · {typ} · key frames {fr[0]}\n")
        screens_md.append(f"{sid} | /page-{chr(96 + page_of(t))} | screen {t}")   # no digit: a digit reads as a record id
    (pv / "brief.md").write_text("\n".join(lines) + "\n")
    (pv / "packets").mkdir()
    (pv / "packets" / "index.json").write_text(json.dumps(index))
    (r / "clone" / "trace").mkdir()
    (r / "clone" / "trace" / "screens.md").write_text("\n".join(screens_md) + "\n")
    (r / "app" / "screens").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "i"],
                   cwd=r, check=True)
    return r


def groups(r: Path, *args) -> dict:
    assert fanout.main([str(r), *args]) == 0
    return json.loads((r / "clone" / "private" / "fanout" / "groups.json").read_text())


BIG = [12] * 15 + [11] * 10   # 290 recorded frames over 25 types


@pytest.fixture(autouse=True)
def _no_clock(monkeypatch):
    monkeypatch.setattr(holds, "past_finish", lambda root, transcript="": None)


def test_290_frames_over_25_types_make_six_groups(tmp_path):
    g = groups(make(tmp_path / "ws", BIG))
    assert len(g) == 6   # the old type-count rule gave 3 (about 97 frames per builder)
    assert sorted(t for ts in g.values() for t in ts) == [f"T{t:02d}" for t in range(1, 26)]


def test_60_frames_make_two_groups(tmp_path):
    assert len(groups(make(tmp_path / "ws", [10] * 6))) == 2


def test_the_workflow_concurrency_caps_the_groups(tmp_path):
    assert len(groups(make(tmp_path / "ws", BIG, concurrency=4))) == 4


def test_groups_flag_still_overrides(tmp_path):
    assert len(groups(make(tmp_path / "ws", BIG), "--groups", "3")) == 3


def test_one_pages_types_are_never_split_across_groups(tmp_path):
    g = groups(make(tmp_path / "ws", BIG, page_of=lambda t: (t + 1) // 2))   # T01+T02 one page, T03+T04 ...
    assert len(g) == 6
    where = {t: k for k, ts in g.items() for t in ts}
    for t in range(1, 25, 2):
        assert where[f"T{t:02d}"] == where[f"T{t + 1:02d}"], t


def test_skill_critic_row_matches_review_pairs_split():
    import review_pairs
    sizes = {len(review_pairs.split([f"T{k:02d}" for k in range(n)], None)) for n in range(2, 60)}
    lo, hi = min(sizes), max(sizes)
    row = next(ln for ln in (BC / "skills" / "clone-from-videos" / "SKILL.md").read_text().splitlines()
               if ln.startswith("| as each build unit reports"))
    assert f"{lo}-{hi} `bench-clone:critic`" in row and "review_pairs.py" in row
    assert "not one per build group" in row
