"""The trainer closure: the strokeq modules a module imports, directly or through other strokeq modules, and their
LF-normalised sha256 hashes (Plan 2 Task 1; R45a pins the hashes of strokeq.train_bc's closure at P2).

Imports are read from the AST of the files under root (the strokeq package folder), at any nesting level:
module-level, function- and class-level, and `if TYPE_CHECKING:` blocks. Three forms count: `import strokeq.x`,
`from strokeq.x import ...` and `from strokeq import x` (the last only when root holds x.py or x/__init__.py, so a
plain attribute of the package is not a module). Relative imports inside the package (`from . import x`,
`from .x import y`) count the same way. The package's own __init__ is not listed. Module names are relative to the
package ("train_bc", "tests.helpers").

    python -m strokeq.closure strokeq.train_bc [strokeq.x ...] [--exclude NAME ...] [--json PATH]

prints `<sha256>  strokeq/<name>.py` for the union of the closures minus the excluded modules (NAME with or without
the `strokeq.` prefix), sorted by name; --json also writes {"strokeq/<name>.py": sha256} to PATH. Hashes are of the
file bytes with CRLF replaced by LF, so a Windows checkout with autocrlf hashes like the Mac's.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from pathlib import Path

import strokeq

PACKAGE = "strokeq"
ROOT = Path(strokeq.__file__).resolve().parent


def _strip(module: str) -> str:
    """'strokeq.x.y' -> 'x.y'; a name without the package prefix is returned as is."""
    return module[len(PACKAGE) + 1:] if module.startswith(PACKAGE + ".") else module


def _file(name: str, root: Path) -> Path | None:
    """The source file of package module name (dotted, relative to the package) under root, or None."""
    base = root.joinpath(*name.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def _imports(name: str, path: Path, root: Path) -> set[str]:
    """Package module names imported anywhere in the file of module name."""
    tree = ast.parse(path.read_bytes(), filename=str(path))
    package_parts = name.split(".")[:-1] if path.name != "__init__.py" else name.split(".")
    found: set[str] = set()

    def add(candidate: str) -> None:
        if candidate and _file(candidate, root) is not None:
            found.add(candidate)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(PACKAGE + "."):
                    add(_strip(alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative: resolve against this module's package inside strokeq
                drop = node.level - 1  # `from . import x` stays in this package; each extra dot goes one up
                if drop > len(package_parts):
                    continue
                up = package_parts[:len(package_parts) - drop]
                base = ".".join(up + (node.module.split(".") if node.module else []))
            elif node.module == PACKAGE:
                base = ""
            elif node.module and node.module.startswith(PACKAGE + "."):
                base = _strip(node.module)
            else:
                continue
            if base:
                add(base)
            for alias in node.names:  # `from strokeq import x` / `from strokeq.sub import mod`
                if alias.name != "*":
                    add(f"{base}.{alias.name}" if base else alias.name)
    return found


def import_closure(module: str, root: Path = ROOT) -> list[str]:
    """Sorted package module names reachable from module (itself included) through strokeq imports at any nesting
    level, computed from the AST of the files under root."""
    root = Path(root)
    start = _strip(module)
    if _file(start, root) is None:
        raise FileNotFoundError(f"no source file for {module} under {root}")
    seen: set[str] = set()
    todo = [start]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo.extend(_imports(name, _file(name, root), root) - seen)
    return sorted(seen)


def file_hash(path: Path) -> str:
    """sha256 of the file's bytes with CRLF replaced by LF."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def closure_hashes(module: str, root: Path = ROOT) -> dict[str, str]:
    """{module name: LF-normalised sha256 of its file} over import_closure(module, root)."""
    return {name: file_hash(_file(name, root)) for name in import_closure(module, root)}


def _display(name: str, root: Path) -> str:
    rel = _file(name, root).relative_to(root).as_posix()
    return f"{PACKAGE}/{rel}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m strokeq.closure", description=__doc__.split("\n\n")[0])
    p.add_argument("modules", nargs="+", help="start modules, e.g. strokeq.train_bc")
    p.add_argument("--exclude", nargs="+", action="extend", default=[], metavar="NAME",
                   help="modules left out of the listing")
    p.add_argument("--json", type=Path, help="also write {path: sha256} as JSON here")
    args = p.parse_args(argv)
    excluded = {_strip(n) for n in args.exclude}
    hashes: dict[str, str] = {}
    for module in args.modules:
        hashes.update(closure_hashes(module))
    rows = {_display(name, ROOT): h for name, h in sorted(hashes.items()) if name not in excluded}
    for path, h in rows.items():
        print(f"{h}  {path}")
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
