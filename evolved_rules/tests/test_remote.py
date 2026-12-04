"""gp-9: remote game slots (evolved_rules.remote): workers on other machines dial in to an Engine."""
from __future__ import annotations

import threading
import time

from evolved_rules import engine as en
from evolved_rules import remote
from evolved_rules.engine import Engine
from evolved_rules.gp import HAND_TEXT
from evolved_rules.tests.test_engine import _summary, fake  # noqa: F401  (fixture)


def _wait(cond, s=5.0):
    end = time.time() + s
    while time.time() < end and not cond():
        time.sleep(0.02)
    assert cond()


def test_remote_slots_play_plain_games(fake, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv(remote.TOKEN_ENV, "s3cret")
    played = []

    def factory():
        def play(text, seed, cap_s):
            played.append(seed)
            time.sleep(0.05)
            return _summary(text, seed, cap_s)
        return play

    with Engine(workers=1, cache_path=tmp_path / "c.jsonl", listen=0) as e:
        stop = threading.Event()
        remote.run_worker(("127.0.0.1", e._listener.port), 2, "s3cret", play_factory=factory, stop=stop,
                          commit=remote._commit())
        _wait(lambda: len(e._listener._new) == 2)
        jobs = [(HAND_TEXT, s) for s in range(1, 9)]
        out = e.play(jobs)
        stop.set()
    assert [r["trips"] for r in out] == [_summary(HAND_TEXT, s, en.ev.DEFAULT_CAP_S)["trips"] for s in range(1, 9)]
    assert played and set(played) <= set(range(1, 9))  # some games were played remotely, none twice
    assert len(played) == len(set(played))


def test_a_worker_with_another_commit_is_refused(fake, monkeypatch):  # noqa: F811
    monkeypatch.setenv(remote.TOKEN_ENV, "s3cret")
    with Engine(workers=1, listen=0) as e:
        stop = threading.Event()
        (t,) = remote.run_worker(("127.0.0.1", e._listener.port), 1, "s3cret",
                                 play_factory=lambda: (lambda *a: {}), stop=stop, commit="deadbeef")
        t.join(5)
        assert not t.is_alive() and stop.is_set() and e._listener.take_new() == []


def test_a_bad_token_is_refused(fake, monkeypatch):  # noqa: F811
    monkeypatch.setenv(remote.TOKEN_ENV, "s3cret")
    with Engine(workers=1, listen=0) as e:
        stop = threading.Event()
        (t,) = remote.run_worker(("127.0.0.1", e._listener.port), 1, "wrong", play_factory=lambda: (lambda *a: {}),
                                 stop=stop, commit=remote._commit())
        t.join(5)
        assert not t.is_alive() and e._listener.take_new() == []


def test_a_lost_remote_slot_requeues_its_game(fake, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv(remote.TOKEN_ENV, "s3cret")

    def factory():
        def play(text, seed, cap_s):
            raise ConnectionError("worker died")  # the worker drops the connection mid-game
        return play

    with Engine(workers=1, cache_path=tmp_path / "c.jsonl", listen=0) as e:
        stop = threading.Event()
        remote.run_worker(("127.0.0.1", e._listener.port), 1, "s3cret", play_factory=factory, stop=stop,
                          commit=remote._commit())
        _wait(lambda: len(e._listener._new) == 1)
        out = e.play([(HAND_TEXT, s) for s in range(1, 4)])
        stop.set()
    assert len(out) == 3  # every game finished on the local slot
