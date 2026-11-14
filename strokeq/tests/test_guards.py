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
