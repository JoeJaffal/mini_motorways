import importlib.util
import shutil

import pytest

from evolved_rules.host import Host, default_host_dll, simulator_version

# StrokeQ's FINAL panel and guards are pinned to simulator 2026-11-10.f34; this repository's simulator is f35.
STROKEQ_SIMULATOR = "2026-11-10.f34"
needs_torch = pytest.mark.skipif(importlib.util.find_spec("torch") is None,
                                 reason="torch is not installed (pip install -r strokeq/requirements.txt)")


def pytest_configure(config):
    config.addinivalue_line("markers", "speed: wall-clock speed test; deselect with -m \"not speed\" on a loaded machine")


def skip_without_host_dll() -> None:
    """Same skip as evolved_rules/tests/conftest.py: dotnet and the Release TrafficHost DLL must be there."""
    if shutil.which("dotnet") is None:
        pytest.skip("dotnet is not on PATH")
    if not default_host_dll().exists():
        pytest.skip(f"TrafficHost Release DLL not built ({default_host_dll()}; "
                    "dotnet build simulation/Headless -c Release)")


def skip_unless_strokeq_simulator() -> None:
    """Skip a test that needs a live host on StrokeQ's pinned simulator (f34) when the built host is another one."""
    skip_without_host_dll()
    version = simulator_version()
    if version != STROKEQ_SIMULATOR:
        pytest.skip(f"StrokeQ is pinned to simulator {STROKEQ_SIMULATOR}; the built host is {version} "
                    "(reproduce StrokeQ from commit 08b11f59)")


@pytest.fixture(scope="session")
def host():
    """One TrafficHost for the whole test session; skips when dotnet or the Release DLL is missing."""
    skip_without_host_dll()
    with Host() as h:
        yield h
