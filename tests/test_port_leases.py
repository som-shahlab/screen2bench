"""A port lease shared across processes: two checks never get the same port, a lease dies with its process,
a busy port is skipped, and lease files live inside .git (never in git status)."""
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

V = Path(__file__).resolve().parents[1] / "bench-clone/skills/validate-benchmark/scripts"
sys.path.insert(0, str(V))
import port_lease  # noqa: E402


@pytest.fixture
def root(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    yield tmp_path
    for p in list(port_lease._HELD):
        port_lease.release(p)


def _hold_in_child(root, ports, n):
    code = textwrap.dedent(f"""
        import sys, time; sys.path.insert(0, {str(V)!r}); import port_lease
        print(port_lease.lease({str(root)!r}, {ports!r}, {n}), flush=True); time.sleep(30)""")
    pr = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    return pr, eval(pr.stdout.readline())


def _free_ports(k):
    import socket
    out = []
    for p in range(47100, 47900):
        with socket.socket() as so:
            try:
                so.bind(("127.0.0.1", p))
            except OSError:
                continue
        out.append(p)
        if len(out) == k:
            return out
    pytest.skip("no free ports")


def test_two_processes_never_share_a_port_and_exit_releases(root):
    ports = _free_ports(3)
    child, got = _hold_in_child(root, ports, 2)
    try:
        assert got == ports[:2]
        assert port_lease.lease(root, ports, 3) == [ports[2]]  # the child's two are locked
    finally:
        child.kill()
        child.wait()
    port_lease.release(ports[2])
    assert port_lease.lease(root, ports, 3) == ports  # the OS released the dead child's locks


def test_busy_port_skipped(root):
    import socket
    ports = _free_ports(2)
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", ports[0]))
        busy.listen()
        assert port_lease.lease(root, ports, 2) == [ports[1]]


def test_lease_files_are_invisible_to_git(root):
    port_lease.lease(root, _free_ports(1), 1)
    assert (root / ".git" / "bench-ports").is_dir()
    assert subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True).stdout == ""


def test_quick_check_free_port_is_leased_across_processes(tmp_path):
    """D2: quick_check.free_port (also compare_sheet, gates, review_pairs) leases its port: two processes asking at
    once get different ports."""
    import subprocess
    import sys
    qc = Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"
    code = ("import sys,time; sys.path.insert(0, %r); import quick_check as q; "
            "print(q.free_port({'ports': {'range': [3951, 3960]}}), flush=True); time.sleep(3)") % str(qc)
    ps = [subprocess.Popen([sys.executable, "-c", code], cwd=tmp_path, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    got = [p.stdout.readline().strip() for p in ps]
    for p in ps:
        p.wait()
    assert len(set(got)) == 2 and all(g.isdigit() for g in got), got


def test_a_worktree_leases_from_the_main_checkout(tmp_path):
    """A builder in a linked worktree (.git is a file) and the lead share one lease dir."""
    import port_lease
    main = tmp_path / "main"
    main.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=main, check=True)
    subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x"], cwd=main, check=True)
    subprocess.run(["git", "worktree", "add", "-q", str(tmp_path / "wt")], cwd=main, check=True)
    assert port_lease._dir(tmp_path / "wt").resolve() == port_lease._dir(main).resolve() == (main / ".git" / "bench-ports").resolve()
