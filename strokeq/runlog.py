"""Run-folder helpers shared by train_bc and play: crash-tolerant JSONL reading, atomic rewrites, the git state.

An OS crash or power loss can leave the last line of an append-only JSONL log truncated, or the file's tail filled
with NUL bytes. read_jsonl drops such a last line and logs it; a bad line anywhere before the last one is
corruption, not a crash tail, and raises. Callers that append to the file again first rewrite it without the bad
tail (repair_jsonl), so a new row never glues onto the garbage.

This module imports no torch, no teacher code and nothing that writes game files (play imports it; ruling R16).
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_BLANK = b"\x00 \t\r"  # stripped from both ends of every line


class CorruptLog(ValueError):
    """A JSONL line before the last one does not parse."""


def read_jsonl(path, log=print) -> tuple[list[dict], bool]:
    """(rows, needs_rewrite) of the JSONL file at path ([] and False when it does not exist).

    Blank lines are skipped. A last line that does not parse (a truncated row, or one with NUL bytes in it) and a
    tail that is only NUL bytes or whitespace are dropped, with a message through log; needs_rewrite is then True,
    as it is when the file holds NUL bytes or does not end in a newline. A line before the last one that does not
    parse raises CorruptLog."""
    path = Path(path)
    if not path.exists():
        return [], False
    data = path.read_bytes()
    lines = data.split(b"\n")
    last = max((n for n, line in enumerate(lines) if line.strip(_BLANK)), default=-1)
    rows: list[dict] = []
    for n, raw in enumerate(lines):
        line = raw.strip(_BLANK)
        if not line:
            if b"\x00" in raw and n < last:
                raise CorruptLog(f"{path}: line {n + 1} of {len(lines)} is NUL bytes, before the last row")
            continue
        try:
            row = json.loads(line.decode("utf-8"))
            if not isinstance(row, dict):
                raise ValueError("not a JSON object")
            if b"\x00" in raw and n < last:
                raise ValueError("NUL bytes in the line")
        except ValueError as e:  # UnicodeDecodeError and json.JSONDecodeError are ValueErrors
            if n < last:
                raise CorruptLog(f"{path}: line {n + 1} of {len(lines)} does not parse ({e}); only the last line "
                                 "may be a crash tail") from None
            log(f"{path}: dropped an unparseable last line ({len(raw)} bytes, {e}): {raw[:120]!r}")
            return rows, True
        rows.append(row)
    if b"\x00" in data:
        log(f"{path}: dropped a tail of NUL bytes")
    return rows, b"\x00" in data or (bool(data) and not data.endswith(b"\n"))


def write_jsonl(path, rows) -> None:
    """Replace the file at path with rows, one JSON object per line, through path.tmp and os.replace."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_json(path, obj) -> None:
    """Replace the file at path with obj as indented JSON, through path.tmp and os.replace, so a crash mid-write
    never leaves a truncated file (train.ps1 adds --resume whenever config.json exists)."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, indent=1))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def repair_jsonl(path, log=print) -> list[dict]:
    """The rows of path (read_jsonl), rewriting the file without its crash tail first when it has one."""
    rows, needs_rewrite = read_jsonl(path, log)
    if needs_rewrite:
        write_jsonl(path, rows)
        log(f"{path}: rewritten with its {len(rows)} good rows")
    return rows


def git_state(paths=("strokeq",)) -> tuple[str, bool]:
    """(HEAD commit, whether git status shows any change under paths, untracked files included); ("", False) when
    git cannot be run."""
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=_REPO, capture_output=True, text=True, timeout=30)
        dirty = subprocess.run(["git", "status", "--porcelain", "--", *paths], cwd=_REPO, capture_output=True,
                               text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return "", False
    return head.stdout.strip(), bool(dirty.stdout.strip())
