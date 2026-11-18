"""strokeq.closure: the trainer closure (the strokeq modules train_bc imports, at any nesting level) and its
LF-normalised hashes."""
import hashlib
import json
import subprocess
import sys

from strokeq.closure import closure_hashes, import_closure
from strokeq.tests.helpers import WORKTREE

PINNED = ["actions", "encode", "env", "frames", "gamefile", "interrupts", "labels", "mask", "maskcache", "model",
          "runlog", "seeds", "teacher", "train_bc", "version"]


def test_trainer_closure_is_pinned_set():
    assert import_closure("strokeq.train_bc") == PINNED


def test_closure_hash_lf_normalised(tmp_path):
    lf, crlf = tmp_path / "lf" / "strokeq", tmp_path / "crlf" / "strokeq"
    for d, eol in ((lf, b"\n"), (crlf, b"\r\n")):
        d.mkdir(parents=True)
        (d / "a.py").write_bytes(eol.join([b"from strokeq import b", b"x = 1", b""]))
        (d / "b.py").write_bytes(eol.join([b"y = 2", b""]))
    h_lf, h_crlf = closure_hashes("strokeq.a", lf), closure_hashes("strokeq.a", crlf)
    assert h_lf == h_crlf
    assert set(h_lf) == {"a", "b"}
    assert h_lf["b"] == hashlib.sha256(b"y = 2\n").hexdigest()


def test_closure_follows_nested_imports(tmp_path):
    """Function-level, TYPE_CHECKING and all three import forms; strokeq.__init__ and non-strokeq imports are not
    modules of the closure; a name imported from the package that is not a module file is ignored."""
    pkg = tmp_path / "strokeq"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "a.py").write_text(
        "from typing import TYPE_CHECKING\n"
        "import os\n"
        "import strokeq\n"
        "from strokeq import VERSION_CONST\n"
        "if TYPE_CHECKING:\n"
        "    from strokeq.t import T\n"
        "def f():\n"
        "    from strokeq import y\n"
        "    return y\n"
        "class C:\n"
        "    def g(self):\n"
        "        import strokeq.z as zz\n"
        "        return zz\n")
    (pkg / "y.py").write_text("def h():\n    from strokeq.w import q\n")
    for name in ("t", "z", "w", "unused"):
        (pkg / f"{name}.py").write_text("q = T = 1\n")
    assert import_closure("strokeq.a", pkg) == ["a", "t", "w", "y", "z"]


def test_closure_cli(tmp_path):
    out = tmp_path / "c.json"
    done = subprocess.run([sys.executable, "-m", "strokeq.closure", "strokeq.train_bc", "--exclude", "teacher",
                           "--json", str(out)], cwd=WORKTREE, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    want = [m for m in PINNED if m != "teacher"]
    assert [line.split("  ")[1] for line in lines] == [f"strokeq/{m}.py" for m in want]
    hashes = closure_hashes("strokeq.train_bc")
    assert all(line.split("  ")[0] == hashes[m] for line, m in zip(lines, want))
    assert json.loads(out.read_text()) == {f"strokeq/{m}.py": hashes[m] for m in want}
