"""Guards that every later StrokeQ task relies on: frozen teacher code and policy file, disjoint seed blocks,
simulator f34, one BLAS thread per process."""
import os
import subprocess

import pytest

from evolved_rules.host import ROOT, Host, simulator_version
from strokeq import seeds
from strokeq.tests.conftest import needs_torch, skip_unless_strokeq_simulator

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


@pytest.mark.skipif(os.environ.get("STROKEQ_FROZEN_GUARD") != "1",
                    reason="the gp6-final freeze held while StrokeQ ran on branch strokeq; on the integrated main the "
                           "teacher code and simulator have moved on by design (set STROKEQ_FROZEN_GUARD=1 to check)")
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

    assert seeds.TRAIN2 == range(62000, 66000)  # R73
    blocks = [seeds.TRAIN, seeds.HELDOUT, seeds.DEV, seeds.SMOKE, seeds.FINAL, seeds.TRAIN2]
    for i, a in enumerate(blocks):
        for b in blocks[i + 1:]:
            assert not seeds.overlaps(a, b), (a, b)
        for avoid in seeds.AVOID:
            assert not seeds.overlaps(a, avoid), (a, avoid)


def test_simulator_version(host):
    skip_unless_strokeq_simulator()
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


@needs_torch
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


# ---- Plan 2 seed tables (Task 1) ----

GAMES = ROOT / "output" / "strokeq" / "games"
INCOMING = ROOT / "output" / "strokeq" / "incoming"


def _disjoint(a, b) -> bool:
    return not set(a) & set(b)


def test_seed_tables_valid():
    used, fresh, reuse = seeds.USED_TRAIN, seeds.DAGGER_FRESH, seeds.DAGGER_REUSE_MAX
    assert used == {"w1-clean": range(50000, 51600), "w2-fill": range(51600, 52200),
                    "w1-weak-hand": range(52200, 52350), "w1-weak-separated": range(52350, 52500),
                    "w2-clean": range(52500, 56500), "w2-extra": range(56500, 57500)}
    assert fresh == {"dagger-r1": range(57500, 58700), "dagger-r2": range(58700, 59900),
                     "dagger-r3": range(62000, 65000)}
    assert reuse == {"dagger-r1x": range(52500, 54300), "dagger-r2x": range(54300, 56100)}
    assert seeds.PILOT_PANEL == range(58700, 59700)

    every = [*used.values(), *fresh.values(), *reuse.values(), seeds.PILOT_PANEL, seeds.PANEL2]
    within = lambda r, b: r.start >= b.start and r.stop <= b.stop  # noqa: E731
    assert all(r.step == 1 and (within(r, seeds.TRAIN) or within(r, seeds.TRAIN2)) for r in every)
    # R73: r3 and PANEL2 fill TRAIN2, never overlap, and PANEL2 is disjoint from every training wave
    assert seeds.PANEL2 == range(65000, 66000) and within(fresh["dagger-r3"], seeds.TRAIN2)
    assert not seeds.overlaps(fresh["dagger-r3"], seeds.PANEL2)
    assert all(not seeds.overlaps(seeds.PANEL2, r) for r in [*used.values(), *fresh.values(), *reuse.values()])
    assert all(x in seeds.TRAIN for x in seeds.PILOT_EXPLORE)
    used_list = list(used.values())
    for i, a in enumerate(used_list):  # the waves themselves never overlap
        for b in used_list[i + 1:]:
            assert not seeds.overlaps(a, b), (a, b)
    for f in fresh.values():
        assert all(not seeds.overlaps(f, u) for u in used.values()), f
    fl = list(fresh.values())
    assert all(not seeds.overlaps(a, b) for i, a in enumerate(fl) for b in fl[i + 1:])
    for r in reuse.values():
        assert r.start >= used["w2-clean"].start and r.stop <= used["w2-clean"].stop, r
    assert not seeds.overlaps(reuse["dagger-r1x"], reuse["dagger-r2x"])

    explore = seeds.PILOT_EXPLORE
    assert isinstance(explore, tuple) and len(explore) == 3600 and len(set(explore)) == 3600
    assert explore == tuple(range(56100, 57500)) + tuple(range(50000, 52200))
    for other in [*reuse.values(), *fresh.values(), seeds.PILOT_PANEL]:
        assert _disjoint(explore, other), other
    assert seeds.PILOT_PANEL.start >= fresh["dagger-r2"].start and seeds.PILOT_PANEL.stop <= fresh["dagger-r2"].stop
    assert all(not seeds.overlaps(seeds.PILOT_PANEL, u) for u in used.values())

    for wave, r in [*fresh.items(), *reuse.items()]:
        assert seeds.dagger_wave_range(wave) == r
    assert seeds.dagger_wave_range("w2-clean") is None
    assert seeds.dagger_wave_range("dagger-r4") is None


def _npz_seeds(folder) -> set[int]:
    return {int(p.stem) for p in folder.glob("*.npz")}


def test_used_train_matches_disk():
    """Each USED_TRAIN wave folder present directly under output/strokeq/games/ holds exactly its range's seeds."""
    present = [name for name in seeds.USED_TRAIN if (GAMES / name).is_dir()]
    if not present:
        import pytest
        pytest.skip(f"no USED_TRAIN wave folder under {GAMES}")
    for name in present:
        got, want = _npz_seeds(GAMES / name), set(seeds.USED_TRAIN[name])
        assert got == want, (name, sorted(got - want)[:5], sorted(want - got)[:5])


def test_fresh_and_panel_seeds_untouched():
    """No seed of DAGGER_FRESH or PILOT_PANEL appears in any game file under output/strokeq/games/** or
    output/strokeq/incoming/** outside folders named dagger-r1*, dagger-r2* or pilot-panel-*."""
    protected = set(seeds.PILOT_PANEL).union(seeds.PANEL2, seeds.PANEL3, seeds.PANEL4, *seeds.DAGGER_FRESH.values())
    allowed = ("dagger-r1", "dagger-r2", "dagger-r3", "pilot-panel-", "panel2-", "panel3-", "panel4-")
    found = []
    for base in (GAMES, INCOMING):
        if not base.is_dir():
            continue
        for path in base.rglob("*.npz"):
            parts = path.relative_to(base).parts[:-1]
            if any(part.startswith(allowed) for part in parts):
                continue
            try:
                seed = int(path.stem)
            except ValueError:
                continue
            if seed in protected:
                found.append(str(path))
    assert found == [], f"fresh/panel seeds outside their folders: {found[:10]}"


@needs_torch
def test_train2_guards():
    """R73: TRAIN2 seeds train except PANEL2; PANEL2 plays only into a panel2-* wave; dagger-r3 takes 62000-64999."""
    from strokeq import dagger, explore, train_bc
    assert train_bc.training_seed_refusal(62000) is None and train_bc.training_seed_refusal(64999) is None
    assert train_bc.training_seed_refusal(65000) == "PANEL2" and train_bc.training_seed_refusal(65999) == "PANEL2"
    assert train_bc.training_seed_refusal(61999) is not None and train_bc.training_seed_refusal(66000) is not None
    assert train_bc.training_seed_refusal(59999) == "HELDOUT"  # unchanged
    assert dagger.seed_refusal("dagger-r3", [62000, 64999], False) is None
    assert "outside" in dagger.seed_refusal("dagger-r3", [65000], False)
    assert "outside" in dagger.seed_refusal("dagger-r2", [62000], False)
    assert explore.seed_refusal("panel2-R3", [65000, 65999], True, False) is None
    assert "PANEL2" in explore.seed_refusal("panel2-R3", [64999], True, False)
    assert "PILOT_PANEL" in explore.seed_refusal("pilot-panel-R3", [65000], True, False)
    assert "--panel" in explore.seed_refusal("panel2-R3", [65000], False, False)
    assert explore.seed_refusal("pilot-panel-W", [58700], True, False) is None  # unchanged


@needs_torch
def test_panel3_guards():
    """R76: PANEL3 66000-66999 is scored only: outside every training block and wave, never a training seed, and
    played only by --panel into a panel3-* wave."""
    from strokeq import explore, train_bc
    p3 = seeds.PANEL3
    assert p3 == range(66000, 67000)
    blocks = [seeds.TRAIN, seeds.TRAIN2, seeds.HELDOUT, seeds.DEV, seeds.SMOKE, seeds.FINAL, seeds.PANEL2,
              seeds.PILOT_PANEL, *seeds.AVOID, *seeds.USED_TRAIN.values(), *seeds.DAGGER_FRESH.values(),
              *seeds.DAGGER_REUSE_MAX.values()]
    assert all(not seeds.overlaps(p3, b) for b in blocks)
    assert train_bc.training_seed_refusal(66000) == "PANEL3" and train_bc.training_seed_refusal(66999) == "PANEL3"
    assert train_bc.training_seed_refusal(67000) == "PANEL4"  # R78: the next block
    assert explore.seed_refusal("panel3-R2s2", [66000, 66999], True, False) is None
    assert "PANEL3" in explore.seed_refusal("panel3-R2s2", [65999], True, False)
    assert "PANEL3" in explore.seed_refusal("panel3-R2s2", [67000], True, False)
    assert "PANEL2" in explore.seed_refusal("panel2-R2", [66000], True, False)
    assert "PILOT_PANEL" in explore.seed_refusal("pilot-panel-R2", [66000], True, False)
    assert "--panel" in explore.seed_refusal("panel3-R2s2", [66000], False, False)
    assert explore.seed_refusal("pilot-x", [66000], False, False) is not None


@needs_torch
def test_panel4_guards():
    """R78: PANEL4 67000-67999 is scored only: outside every training block and wave, never a training seed, and
    played only by --panel into a panel4-* wave."""
    from strokeq import explore, train_bc
    p4 = seeds.PANEL4
    assert p4 == range(67000, 68000)
    blocks = [seeds.TRAIN, seeds.TRAIN2, seeds.HELDOUT, seeds.DEV, seeds.SMOKE, seeds.FINAL, seeds.PANEL2, seeds.PANEL3,
              seeds.PILOT_PANEL, *seeds.AVOID, *seeds.USED_TRAIN.values(), *seeds.DAGGER_FRESH.values(),
              *seeds.DAGGER_REUSE_MAX.values()]
    assert all(not seeds.overlaps(p4, b) for b in blocks)
    assert train_bc.training_seed_refusal(67000) == "PANEL4" and train_bc.training_seed_refusal(67999) == "PANEL4"
    assert train_bc.training_seed_refusal(68000) == "in no seed block"
    assert explore.seed_refusal("panel4-R2L", [67000, 67999], True, False) is None
    assert "PANEL4" in explore.seed_refusal("panel4-R2L", [66999], True, False)
    assert "PANEL4" in explore.seed_refusal("panel4-R2L", [68000], True, False)
    assert "PANEL3" in explore.seed_refusal("panel3-R2", [67000], True, False)
    assert "PILOT_PANEL" in explore.seed_refusal("pilot-panel-R2", [67000], True, False)
    assert "--panel" in explore.seed_refusal("panel4-R2L", [67000], False, False)
    assert explore.seed_refusal("pilot-x", [67000], False, False) is not None
