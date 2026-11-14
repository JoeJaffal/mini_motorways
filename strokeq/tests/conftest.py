import shutil

import pytest

from evolved_rules.host import Host, default_host_dll


def skip_without_host_dll() -> None:
    """Same skip as evolved_rules/tests/conftest.py: dotnet and the Release TrafficHost DLL must be there."""
    if shutil.which("dotnet") is None:
        pytest.skip("dotnet is not on PATH")
    if not default_host_dll().exists():
        pytest.skip(f"TrafficHost Release DLL not built ({default_host_dll()}; "
                    "dotnet build simulation/Headless -c Release)")


@pytest.fixture(scope="session")
def host():
    """One TrafficHost for the whole test session; skips when dotnet or the Release DLL is missing."""
    skip_without_host_dll()
    with Host() as h:
        yield h
