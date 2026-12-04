"""Crash-tolerant JSONL logs (strokeq.runlog; pre-Task-13 hardening item 2): a truncated or NUL-filled last line is
dropped and logged, corruption before the last line raises, and rewrites go through .tmp + os.replace."""
import json

import pytest

from strokeq import runlog
from strokeq.tests.conftest import needs_torch

ROWS = [{"kind": "train", "step": 1}, {"kind": "train", "step": 2}]


def _body(rows=ROWS) -> bytes:
    return "".join(json.dumps(r) + "\n" for r in rows).encode("utf-8")


@pytest.mark.parametrize("tail", [b'{"kind": "train", "st', b"\x00" * 64, b"\x00" * 30 + b"\n" + b"\x00" * 9,
                                  b'{"kind": "train", "step": 3}\x00\x00', b"\xe2\x82", b"  \n\n"])
def test_crash_tail_is_dropped(tmp_path, tail):
    path = tmp_path / "metrics.jsonl"
    path.write_bytes(_body() + tail)
    logged = []
    rows, needs_rewrite = runlog.read_jsonl(path, log=logged.append)
    if tail == b'{"kind": "train", "step": 3}\x00\x00':  # a whole row followed by NULs: kept, the NULs dropped
        assert rows == ROWS + [{"kind": "train", "step": 3}]
    else:
        assert rows == ROWS
    assert needs_rewrite == (tail.strip() != b"")
    assert bool(logged) == (b"\x00" in tail or tail.strip(b"\x00 \n") != b"")

    assert runlog.repair_jsonl(path, log=logged.append) == rows
    if needs_rewrite:
        assert path.read_bytes() == _body(rows)
    assert runlog.read_jsonl(path, log=logged.append) == (rows, False)
    assert not path.with_name(path.name + ".tmp").exists()


def test_missing_newline_needs_rewrite(tmp_path):
    path = tmp_path / "games.jsonl"
    path.write_bytes(_body()[:-1])  # the last row is whole but has no newline: an append would glue onto it
    assert runlog.read_jsonl(path) == (ROWS, True)
    assert runlog.repair_jsonl(path) == ROWS and path.read_bytes() == _body()


@pytest.mark.parametrize("bad", [b'{"kind": "tr\n', b"\x00\x00\x00\n", b"[1, 2]\n", b'{"a": 1}\x00\n'])
def test_mid_file_corruption_raises(tmp_path, bad):
    path = tmp_path / "metrics.jsonl"
    path.write_bytes(_body(ROWS[:1]) + bad + _body(ROWS[1:]))
    with pytest.raises(runlog.CorruptLog, match="line 2"):
        runlog.read_jsonl(path)
    with pytest.raises(runlog.CorruptLog):
        runlog.repair_jsonl(path)
    assert path.read_bytes() == _body(ROWS[:1]) + bad + _body(ROWS[1:])  # left as it was


def test_missing_and_clean_files(tmp_path):
    assert runlog.read_jsonl(tmp_path / "none.jsonl") == ([], False)
    path = tmp_path / "ok.jsonl"
    path.write_bytes(_body() + b"\n")  # a blank line is no damage
    assert runlog.read_jsonl(path) == (ROWS, False)


@needs_torch
def test_train_bc_drop_rows_after_tolerates_tail(tmp_path):
    from strokeq import train_bc
    path = tmp_path / "metrics.jsonl"
    rows = ROWS + [{"kind": "train", "step": 3}, {"kind": "g0_overfit", "step": 3}]
    path.write_bytes(_body(rows) + b"\x00" * 100)
    train_bc._drop_rows_after(path, 2)
    assert path.read_bytes() == _body(ROWS)
    path.write_bytes(_body(ROWS[:1]) + b"garbage\n" + _body(ROWS[1:]))
    with pytest.raises(runlog.CorruptLog):
        train_bc._drop_rows_after(path, 2)


@needs_torch
def test_play_rows_tolerate_tail(tmp_path):
    from strokeq import play
    path = tmp_path / "games.jsonl"
    path.write_bytes(_body([{"seed": 60500, "status": "ok"}]) + b'{"seed": 605')
    assert play._rows(path) == [{"seed": 60500, "status": "ok"}]


def test_write_json_is_atomic_and_round_trips(tmp_path):
    import json
    from strokeq.runlog import write_json
    p = tmp_path / "config.json"
    p.write_text("{\"old\": tru", encoding="utf-8")  # a truncated file from a crash mid-write
    write_json(p, {"version": "x", "resumes": [{"step": 3}]})
    assert json.loads(p.read_text(encoding="utf-8")) == {"version": "x", "resumes": [{"step": 3}]}
    assert not (tmp_path / "config.json.tmp").exists()
