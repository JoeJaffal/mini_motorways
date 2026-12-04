"""gp-9: remote game slots. Other machines play an Engine's games over TCP (they dial in to the training machine).

Master (the machine running evolve7): Engine(..., listen=PORT) opens a listener. Every authenticated connection is one
more engine slot, used only for plain games (engine._play_job); recorded and logged games stay local.

Worker (any other machine with the same commit and simulator build):

  PY -m evolved_rules.remote --master HOST:PORT --slots N [--randomness keyed]

opens N connections; each plays one game at a time on its own long-lived host process and reconnects (after 10 s)
when the master goes away. The shared secret is the environment variable GP9_REMOTE_TOKEN on both sides.

Protocol: one JSON object per line. Worker hello {"token", "cache_version", "commit"}; the master answers
{"ok": true} only if the token, the cache_version (CODE_VERSION@simulatorVersion) and the git commit all equal its
own, else {"ok": false, "error"} and closes. Then jobs {"text", "seed", "cap_s"} -> {"ok": true, "result"} or
{"ok": false, "error"}. Games are deterministic per (text, map, cap) under keyed randomness, so where a game is
played does not change its result; the master still checks the simulator version of every result (check_simulator).
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import BrokenExecutor, Future
from pathlib import Path

TOKEN_ENV = "GP9_REMOTE_TOKEN"
HELLO_TIMEOUT_S = 10.0
RECONNECT_S = 10.0


def _commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                             cwd=Path(__file__).resolve().parent, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _send(sock: socket.socket, obj: dict) -> None:
    sock.sendall((json.dumps(obj) + "\n").encode("utf-8"))


class _Lines:
    def __init__(self, sock: socket.socket):
        self.f = sock.makefile("r", encoding="utf-8", newline="\n")

    def read(self) -> dict:
        line = self.f.readline()
        if not line:
            raise ConnectionError("connection closed")
        return json.loads(line)


# --- master side -----------------------------------------------------------------------------------------------

class RemoteSlot:
    """One remote connection as an engine slot: submit(fn, *args) -> Future, one job at a time."""

    def __init__(self, sock: socket.socket, peer: str):
        self.sock, self.peer, self._lines = sock, peer, _Lines(sock)
        self.dead = False

    def submit(self, fn, *args) -> Future:
        from .engine import _play_job
        if self.dead:
            raise BrokenExecutor(f"remote slot {self.peer} is closed")
        if fn is not _play_job:
            raise BrokenExecutor("a remote slot only plays plain games")
        text, seed, cap_s = args
        fut: Future = Future()

        def run():
            try:
                _send(self.sock, {"text": text, "seed": int(seed), "cap_s": float(cap_s)})
                reply = self._lines.read()
            except (OSError, ValueError, ConnectionError) as e:
                self.dead = True
                fut.set_exception(BrokenExecutor(f"remote slot {self.peer}: {type(e).__name__}: {e}"))
                return
            if reply.get("ok"):
                fut.set_result(reply["result"])
            else:
                fut.set_exception(RuntimeError(f"remote slot {self.peer}: {reply.get('error')}"))

        threading.Thread(target=run, name=f"remote-{self.peer}", daemon=True).start()
        return fut

    def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
        self.dead = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


class Listener:
    """Accepts worker connections; take_new() hands over the authenticated ones as RemoteSlots."""

    def __init__(self, port: int, token: str, cache_version: str, commit: str, host: str = "0.0.0.0"):
        if not token:
            raise ValueError(f"remote slots need a shared secret in {TOKEN_ENV}")
        self.token, self.cache_version, self.commit = token, cache_version, commit
        self._new: list[RemoteSlot] = []
        self._lock = threading.Lock()
        self.server = socket.create_server((host, port))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, name="remote-listener", daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                sock, addr = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._hello, args=(sock, f"{addr[0]}:{addr[1]}"), daemon=True).start()

    def _hello(self, sock: socket.socket, peer: str) -> None:
        try:
            sock.settimeout(HELLO_TIMEOUT_S)
            lines = _Lines(sock)
            hello = lines.read()
            why = None
            if hello.get("token") != self.token:
                why = "bad token"
            elif hello.get("cache_version") != self.cache_version:
                why = f"cache_version {hello.get('cache_version')!r} != master {self.cache_version!r}"
            elif hello.get("commit") != self.commit:
                why = f"commit {hello.get('commit')!r} != master {self.commit!r}"
            if why:
                _send(sock, {"ok": False, "error": why})
                print(f"remote: refused {peer}: {why}", file=sys.stderr, flush=True)
                sock.close()
                return
            _send(sock, {"ok": True})
            sock.settimeout(None)
            slot = RemoteSlot(sock, peer)
            slot._lines = lines  # keep the buffered reader that read the hello
            with self._lock:
                self._new.append(slot)
            print(f"remote: slot from {peer}", file=sys.stderr, flush=True)
        except (OSError, ValueError, ConnectionError):
            sock.close()

    def take_new(self) -> list[RemoteSlot]:
        with self._lock:
            out, self._new = self._new, []
        return out

    def close(self) -> None:
        self.server.close()


# --- worker side -----------------------------------------------------------------------------------------------

def _serve(master: tuple[str, int], token: str, play, cache_version: str, commit: str, stop: threading.Event,
           index: int) -> None:
    """One connection's loop: hello, then play every job with `play(text, seed, cap_s)`; reconnect on loss."""
    while not stop.is_set():
        try:
            sock = socket.create_connection(master, timeout=HELLO_TIMEOUT_S)
        except OSError as e:
            print(f"slot {index}: cannot reach {master}: {e}; retry in {RECONNECT_S:g} s", file=sys.stderr, flush=True)
            stop.wait(RECONNECT_S)
            continue
        try:
            lines = _Lines(sock)
            _send(sock, {"token": token, "cache_version": cache_version, "commit": commit})
            ok = lines.read()
            if not ok.get("ok"):
                print(f"slot {index}: refused: {ok.get('error')}", file=sys.stderr, flush=True)
                stop.set()  # a mismatch does not heal by retrying
                return
            sock.settimeout(None)
            while not stop.is_set():
                job = lines.read()
                try:
                    result = play(job["text"], int(job["seed"]), float(job["cap_s"]))
                    _send(sock, {"ok": True, "result": result})
                except Exception as e:  # noqa: BLE001 - reported to the master, which retries elsewhere
                    _send(sock, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        except (OSError, ValueError, ConnectionError) as e:
            print(f"slot {index}: connection lost ({type(e).__name__}: {e}); reconnecting", file=sys.stderr,
                  flush=True)
        finally:
            sock.close()
        stop.wait(RECONNECT_S)


def run_worker(master: tuple[str, int], slots: int, token: str, play_factory=None, stop: threading.Event | None = None,
               cache_version: str | None = None, commit: str | None = None) -> list[threading.Thread]:
    """Start `slots` connection threads. play_factory() gives each its play(text, seed, cap_s) (default: a
    one-process spawn executor running engine._play_job, i.e. its own long-lived host, like a local slot)."""
    from . import engine
    stop = stop or threading.Event()
    cache_version = cache_version or engine.cache_version()
    commit = commit if commit is not None else _commit()

    def default_factory():
        ex = engine._make_worker()
        return lambda text, seed, cap_s: ex.submit(engine._play_job, text, seed, cap_s).result()

    threads = []
    for i in range(slots):
        play = (play_factory or default_factory)()
        t = threading.Thread(target=_serve, args=(master, token, play, cache_version, commit, stop, i),
                             name=f"slot-{i}", daemon=True)
        t.start()
        threads.append(t)
    return threads


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--master", required=True, help="HOST:PORT of the machine running the Engine")
    p.add_argument("--slots", type=int, required=True)
    p.add_argument("--randomness", default="keyed")
    a = p.parse_args(argv)
    from .host import RANDOMNESS_ENV, check_randomness
    os.environ[RANDOMNESS_ENV] = check_randomness(a.randomness)  # inherited by the spawned game processes
    os.environ["PYTHONHASHSEED"] = "0"
    token = os.environ.get(TOKEN_ENV, "")
    if not token:
        p.error(f"set {TOKEN_ENV}")
    host, port = a.master.rsplit(":", 1)
    stop = threading.Event()
    threads = run_worker((host, int(port)), a.slots, token, stop=stop)
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(5)
    except KeyboardInterrupt:
        stop.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
