"""Guards that every later StrokeQ task relies on: frozen teacher code and policy file, disjoint seed blocks,
simulator f34, one BLAS thread per process."""
import subprocess

from evolved_rules.host import ROOT, Host, simulator_version
from strokeq import seeds

# Teacher code and data frozen at gp6-final: the simulator, the evolved_rules modules and the teacher's policy file.
FROZEN = ("simulation", "evolved_rules/*.py", "evolved_rules/seeds/gp7/cma1_3tree.txt")
NO_UNTRACKED = ("evolved_rules", "simulation")


def frozen_changes(root, tag: str = "gp6-final") -> list[str]:
    """Frozen paths that differ from tag (git diff --name-only), then "untracked: <path>" for every untracked,
    non-ignored file under NO_UNTRACKED."""
    def git(*args):
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return [line for line in done.stdout.splitlines() if line]

    return (git("diff", "--name-only", tag, "--", *FROZEN)
            + ["untracked: " + p for p in git("ls-files", "--others", "--exclude-standard", "--", *NO_UNTRACKED)])


def test_teacher_code_is_gp6_final():
    """simulation/, evolved_rules/*.py and the teacher's policy file are byte-identical to gp6-final, and no
    untracked file sits under evolved_rules/ or simulation/."""
    changes = frozen_changes(ROOT)
    assert changes == [], f"teacher code differs from gp6-final: {changes}"


def _git(root, *args) -> str:
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_frozen_guard_sees_policy_file_and_untracked(tmp_path):
    """The guard itself: a change to the policy file, and an untracked file under evolved_rules/ or simulation/
    (a new module, a stray seed file), are reported; ignored files are not."""
    for rel in ("evolved_rules/agent.py", "evolved_rules/seeds/gp7/cma1_3tree.txt", "simulation/World.cs"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("v1\n")
    (tmp_path / ".gitignore").write_text("__pycache__/\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "tag", "gp6-final")
    assert frozen_changes(tmp_path) == []

    (tmp_path / "evolved_rules/seeds/gp7/cma1_3tree.txt").write_text("v2\n")
    assert frozen_changes(tmp_path) == ["evolved_rules/seeds/gp7/cma1_3tree.txt"]
    _git(tmp_path, "checkout", "--", ".")
    (tmp_path / "evolved_rules/new_rules.py").write_text("x = 1\n")
    (tmp_path / "simulation/extra.cs").write_text("//\n")
    (tmp_path / "evolved_rules/__pycache__").mkdir()
    (tmp_path / "evolved_rules/__pycache__/agent.pyc").write_bytes(b"")
    assert frozen_changes(tmp_path) == ["untracked: evolved_rules/new_rules.py", "untracked: simulation/extra.cs"]


def test_seed_blocks_disjoint():
    assert seeds.TRAIN == range(50000, 59900)
    assert seeds.HELDOUT == range(59900, 60000)
    assert seeds.DEV == range(60000, 60200)
    assert seeds.SMOKE == range(60500, 60600)
    assert seeds.FINAL == range(61000, 61400)
    assert set(seeds.AVOID) == {
        range(1, 1000), range(1500, 1750), range(3300, 3600), range(5100, 5400), range(6100, 7100),
        range(8100, 8200), range(9000, 9100), range(10000, 50000), range(100000, 10**7 + 1),
        range(2000, 5000), range(6000, 6100),  # Mohammad's blocks
    }
    # The checker itself sees touching-but-disjoint and one-seed overlaps correctly.
    assert not seeds.overlaps(range(0, 10), range(10, 20))
    assert seeds.overlaps(range(0, 11), range(10, 20))

    blocks = [seeds.TRAIN, seeds.HELDOUT, seeds.DEV, seeds.SMOKE, seeds.FINAL]
    for i, a in enumerate(blocks):
        for b in blocks[i + 1:]:
            assert not seeds.overlaps(a, b), (a, b)
        for avoid in seeds.AVOID:
            assert not seeds.overlaps(a, avoid), (a, avoid)


def test_simulator_version(host):
    assert isinstance(host, Host)
    assert simulator_version().endswith("f34")


_THREADS_PROBE = """
import ctypes, os, sys
import strokeq.encode  # numpy and scipy (two OpenBLAS copies)
names = ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS")
print(" ".join(str(os.environ.get(n)) for n in names))
if sys.platform == "win32":
    import ctypes.wintypes as wt
    class PMC(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("faults", wt.DWORD)] + [(f"s{i}", ctypes.c_size_t) for i in range(8)] + [
            ("PrivateUsage", ctypes.c_size_t)]
    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wt.HANDLE
    k32.K32GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]
    c = PMC(); c.cb = ctypes.sizeof(c)
    assert k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    print(c.PrivateUsage // 2**20)
import torch  # after the commit probe: torch's own import commits more
print("torch_threads", torch.get_num_threads())
"""


def test_blas_threads_default_to_one():
    """Importing strokeq sets OPENBLAS_NUM_THREADS to 1 (unless already set) before numpy loads, so a process does
    not commit 0.5 GB of OpenBLAS buffers per BLAS copy (pip numpy and scipy both link OpenBLAS). MKL_NUM_THREADS and
    OMP_NUM_THREADS are left alone: either one caps torch's intra-op threads, and the trainer's main process and
    foresee need more than one (final re-review M1, ruling R25)."""
    import os
    import sys

    env = {k: v for k, v in os.environ.items() if k not in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                                                              "OMP_NUM_THREADS")}
    env["PYTHONPATH"] = str(ROOT)
    out = subprocess.run([sys.executable, "-c", _THREADS_PROBE], cwd=ROOT, env=env, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.split()
    assert lines[:3] == ["1", "None", "None"], out.stdout
    if sys.platform == "win32":
        assert int(lines[3]) < 300, f"strokeq.encode import commits {lines[3]} MB"
    threads = int(lines[lines.index("torch_threads") + 1])
    assert threads > 1 or (os.cpu_count() or 1) == 1, f"torch has {threads} intra-op thread(s) after import strokeq"

    env["OPENBLAS_NUM_THREADS"] = "3"  # an explicit setting wins
    out = subprocess.run([sys.executable, "-c", _THREADS_PROBE], cwd=ROOT, env=env, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split()[:2] == ["3", "None"], out.stdout
