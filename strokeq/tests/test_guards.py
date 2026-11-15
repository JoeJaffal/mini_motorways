"""Guards that every later StrokeQ task relies on: frozen teacher code, disjoint seed blocks, simulator f34."""
import subprocess

from evolved_rules.host import ROOT, Host, simulator_version
from strokeq import seeds


def test_teacher_code_is_gp6_final():
    done = subprocess.run(["git", "diff", "--quiet", "gp6-final", "--", "simulation", "evolved_rules/*.py"],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"teacher code differs from gp6-final: {done.stderr.strip()}"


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
"""


def test_blas_threads_default_to_one():
    """Importing strokeq sets OPENBLAS_NUM_THREADS and MKL_NUM_THREADS to 1 (unless already set) before numpy loads,
    so a process does not commit 0.5 GB of OpenBLAS buffers per BLAS copy; OMP_NUM_THREADS is left alone (it would
    cap torch's intra-op threads in the trainer)."""
    import os
    import sys

    env = {k: v for k, v in os.environ.items() if k not in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                                                              "OMP_NUM_THREADS")}
    env["PYTHONPATH"] = str(ROOT)
    out = subprocess.run([sys.executable, "-c", _THREADS_PROBE], cwd=ROOT, env=env, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.split()
    assert lines[:3] == ["1", "1", "None"], out.stdout
    if sys.platform == "win32":
        assert int(lines[3]) < 300, f"strokeq.encode import commits {lines[3]} MB"

    env["OPENBLAS_NUM_THREADS"] = "3"  # an explicit setting wins
    out = subprocess.run([sys.executable, "-c", _THREADS_PROBE], cwd=ROOT, env=env, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split()[:2] == ["3", "1"], out.stdout
