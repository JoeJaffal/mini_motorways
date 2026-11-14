"""Wait interrupts (settings A and B) and wait chunking."""
import dataclasses

import numpy as np
import pytest

from evolved_rules.state import Building, CityState, Offer
from strokeq.interrupts import chunk_waits, interrupted


def test_chunk_examples():
    assert chunk_waits(40, [False] * 40, "B") == [("WAIT_30", 30), ("WAIT_10", 10)]
    assert chunk_waits(7, [False] * 7, "B") == [("WAIT_3", 3), ("WAIT_3", 3), ("WAIT_1", 1)]
    after_step_2 = [j == 1 for j in range(12)]  # interrupt_after[j] is after the run's (j + 1)-th step
    assert chunk_waits(12, after_step_2, "B") == [("WAIT_10", 2), ("WAIT_10", 10)]
    assert chunk_waits(40, [False] * 40, "A") == [("WAIT_10", 10)] * 4
    assert chunk_waits(0, [], "B") == []
    with pytest.raises(ValueError):
        chunk_waits(3, [False] * 2, "B")
    with pytest.raises(ValueError):
        chunk_waits(3, [False] * 3, "C")


def _shop(i: int, overcrowded_for: float = 0.0) -> Building:
    return Building(id=i, color=0, is_house=False, cell=(10 + 3 * i, 10), width=2, height=2, access=((10 + 3 * i, 12),),
                    access_dirs=(2,), demand=0, reserved=0, capacity=8, overcrowded_for=overcrowded_for,
                    upgraded=False)


def _house(i: int) -> Building:
    return Building(id=i, color=0, is_house=True, cell=(5, 5 + i), width=1, height=1, access=((5, 5 + i),),
                    access_dirs=(0,), demand=0, reserved=0, capacity=0, overcrowded_for=0.0, upgraded=False)


def _state(**kw) -> CityState:
    grid = np.zeros((30, 50), dtype=np.int64)
    base = dict(time=100.0, trips=0, failed=False, inventory=(20, 2, 0, 1, 1, 0), offers=(), bounds=(0, 0, 50, 30),
                terrain=grid, infra=grid, conn=grid, pending=grid, kinds=grid,
                buildings=(_shop(1, 5.0), _house(2)), vehicles_busy={}, vehicles_waiting=())
    return CityState(**{**base, **kw})


def test_interrupt_events():
    prev = _state()
    later = dataclasses.replace(prev, time=101.0, trips=3)  # time and trips move, nothing else
    events = {
        "new building": dataclasses.replace(later, buildings=prev.buildings + (_house(3),)),
        "offer pending": dataclasses.replace(later, offers=(Offer(0, 0, 10, 5), Offer(1, 3, 1, 5))),
        "overcrowded crosses 10": dataclasses.replace(later, buildings=(_shop(1, 10.0), _house(2))),
        "road stock rises": dataclasses.replace(later, inventory=(21, 2, 0, 1, 1, 0)),
    }
    assert not interrupted(prev, later, "B")
    assert not interrupted(prev, later, "A")
    for name, cur in events.items():
        assert interrupted(prev, cur, "B"), name
        assert interrupted(prev, cur, "A") == (name == "offer pending"), name

    # Each threshold fires once, on the way up only.
    def crowd(before: float, after: float) -> bool:
        return interrupted(_state(buildings=(_shop(1, before), _house(2))),
                           _state(buildings=(_shop(1, after), _house(2))), "B")
    assert crowd(19.0, 20.5) and crowd(29.9, 30.0) and crowd(5.0, 31.0)
    assert not crowd(10.0, 19.9) and not crowd(30.0, 45.0) and not crowd(25.0, 0.0)
    # Other changes are not events: road stock falling, a building going away, a house's counters.
    assert not interrupted(prev, dataclasses.replace(later, inventory=(19, 2, 0, 1, 1, 0)), "B")
    assert not interrupted(prev, dataclasses.replace(later, buildings=(_shop(1, 5.0),)), "B")
    with pytest.raises(ValueError):
        interrupted(prev, later, "C")
