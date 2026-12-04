"""Skip this folder when the pinned Zheng et al. benchmark checkout is not available.

Every test imports the archived adapter, whose common.py checks out-of-repo state at import time: a git
checkout of tsinghua-fib-lab/road-planning-for-slums at the commit pinned in
../harare-adapted-gp-2026-12-02/protocol.json, found at $ZHENG_ROOT (default: a sibling folder of this
repository named harare-zheng-benchmark). See CONTRIBUTION.md for the environment. Without it, the tests are
skipped instead of failing at collection; the offline verdict check (verdicts.py) needs none of this.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

ARCHIVE = Path(__file__).resolve().parents[2] / "harare-adapted-gp-2026-12-02"
ROOT = ARCHIVE.parents[2]


def _missing_reason():
    bench = Path(os.getenv("ZHENG_ROOT", ROOT.parent / "harare-zheng-benchmark")).resolve()
    want = json.loads((ARCHIVE / "protocol.json").read_text())["benchmark"]
    try:
        head = subprocess.run(["git", "-C", str(bench), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return f"Zheng benchmark checkout not found at {bench} (set ZHENG_ROOT; see CONTRIBUTION.md)"
    if head != want:
        return f"Zheng benchmark checkout at {bench} is at {head[:12]}, not the pinned {want[:12]}"
    return None


_REASON = _missing_reason()


class _NeedsBenchmark(pytest.Item):
    def runtest(self):
        pytest.skip(_REASON)

    def reportinfo(self):
        return self.path, None, self.name


class _SkippedModule(pytest.File):
    def collect(self):
        yield _NeedsBenchmark.from_parent(self, name="needs_zheng_benchmark")


def pytest_pycollect_makemodule(module_path, parent):
    # Do not import the test module (its adapter import fails without the checkout); report one skip instead.
    if _REASON:
        return _SkippedModule.from_parent(parent, path=module_path)
