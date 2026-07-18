#!/usr/bin/env python3
"""Scan a Python file for likely undefined-name references inside functions.

Catches the class of bug we hit three times in ws_server.py this session
(`_db_model`, `model_id`, `agent_def`) — variables referenced in code paths
where they were never assigned, only surfacing as runtime NameError.

This is a static heuristic, not a type checker. Use mypy --strict for full
coverage. This tool exists so we can audit a 6500-line file quickly without
needing to install/configure mypy.

Run:
    .venv/Scripts/python.exe scripts/scan_undefined_names.py ws_server.py
"""

from __future__ import annotations

import ast
import builtins
import sys
from pathlib import Path
from typing import Iterable


def _add_target_names(target: ast.expr, sink: set[str]) -> None:
    """Recursively collect names bound by an assignment target."""
    if isinstance(target, ast.Name):
        sink.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            _add_target_names(elt, sink)
    elif isinstance(target, ast.Starred):
        _add_target_names(target.value, sink)
    elif isinstance(target, (ast.Attribute, ast.Subscript)):
        # x.attr = ... or x[i] = ... doesn't bind a name
        pass


def collect_module_globals(tree: ast.Module) -> set[str]:
    """Names that are module-level (top-level)."""
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                _add_target_names(t, names)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.asname or alias.name)
        elif isinstance(node, (ast.If, ast.Try)):
            # Conditionally-defined module-level names — extract recursively
            _collect_from_block(node, names)
    return names


def _collect_from_block(node: ast.AST, sink: set[str]) -> None:
    """Walk a top-level If/Try block to find conditional global assignments."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Assign):
            for t in sub.targets:
                _add_target_names(t, sink)
        elif isinstance(sub, ast.ImportFrom):
            for alias in sub.names:
                sink.add(alias.asname or alias.name)
        elif isinstance(sub, ast.Import):
            for alias in sub.names:
                sink.add(alias.asname or alias.name.split(".")[0])


def collect_function_locals(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """All names bound inside a function body, including nested scopes' targets.

    Heuristic — we INCLUDE comprehension targets (technically a separate scope
    in Python 3) because we'd otherwise flag them as undefined when they are
    in fact bound during iteration.
    """
    locals_: set[str] = set()

    # Function parameters
    for arg in func.args.args + func.args.kwonlyargs + func.args.posonlyargs:
        locals_.add(arg.arg)
    if func.args.vararg:
        locals_.add(func.args.vararg.arg)
    if func.args.kwarg:
        locals_.add(func.args.kwarg.arg)

    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                _add_target_names(t, locals_)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            locals_.add(node.target.id)
        elif isinstance(node, ast.AugAssign):
            _add_target_names(node.target, locals_)
        elif isinstance(node, ast.NamedExpr):  # walrus :=
            if isinstance(node.target, ast.Name):
                locals_.add(node.target.id)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            _add_target_names(node.target, locals_)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars:
                    _add_target_names(item.optional_vars, locals_)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            locals_.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                locals_.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                locals_.add(alias.asname or alias.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # Nested defs add their NAME to enclosing scope
            locals_.add(node.name)
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            for gen in node.generators:
                _add_target_names(gen.target, locals_)
        elif isinstance(node, ast.Lambda):
            for arg in node.args.args + node.args.kwonlyargs + node.args.posonlyargs:
                locals_.add(arg.arg)
        elif isinstance(node, ast.Global):
            for name in node.names:
                locals_.add(name)
        elif isinstance(node, ast.Nonlocal):
            for name in node.names:
                locals_.add(name)

    return locals_


def collect_load_references(func: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, list[int]]:
    """All Name(Load) references inside a function, with line numbers."""
    refs: dict[str, list[int]] = {}
    for node in ast.walk(func):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            refs.setdefault(node.id, []).append(node.lineno)
    return refs


def iter_functions(tree: ast.Module) -> Iterable[ast.FunctionDef | ast.AsyncFunctionDef]:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def scan_file(path: Path) -> int:
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    module_globals = collect_module_globals(tree)
    builtin_names = set(dir(builtins))

    issues_found = 0
    print(f"Scanning {path} ({len(src.splitlines())} lines, "
          f"{sum(1 for _ in iter_functions(tree))} functions)\n")

    for func in iter_functions(tree):
        locals_ = collect_function_locals(func)
        refs = collect_load_references(func)

        suspect = {
            name: lines
            for name, lines in refs.items()
            if name not in locals_
            and name not in module_globals
            and name not in builtin_names
        }

        if not suspect:
            continue

        issues_found += len(suspect)
        print(f"  {func.name}() at line {func.lineno}:")
        for name, lines in sorted(suspect.items()):
            preview_lines = lines[:5]
            more = f" (+{len(lines) - 5} more)" if len(lines) > 5 else ""
            print(f"    {name:30s} -> lines {preview_lines}{more}")
        print()

    print(f"\n{issues_found} suspect reference(s) found across {path.name}.")
    print("\nNote: this is a static heuristic. Some hits may be false positives "
          "(e.g. names defined in dynamically-imported modules, or in scopes "
          "this scanner doesn't model). Eyeball each before patching.")
    return 0 if issues_found == 0 else 1


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    target = Path(argv[1])
    if not target.exists():
        print(f"file not found: {target}", file=sys.stderr)
        return 2
    return scan_file(target)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
