"""Hexagonal boundary (statement §19): sardar/domain/** imports only the standard library and itself.

Fails the build if any domain module imports a framework, a driver, an SDK, or sardar.adapters / sardar.app.
Owner: Sagor.
"""

from __future__ import annotations

import ast
from pathlib import Path

DOMAIN = Path(__file__).resolve().parents[1] / "src" / "sardar" / "domain"

STDLIB_ALLOWLIST = {
    "__future__", "dataclasses", "enum", "datetime", "typing", "re", "json", "math", "statistics",
    "hashlib", "collections", "abc", "contextlib", "functools", "itertools", "uuid", "decimal",
}


def _imports(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import stays inside the package
                found.append((node.lineno, "sardar.domain." + (node.module or "")))
            elif node.module:
                found.append((node.lineno, node.module))
    return found


def test_domain_imports_only_stdlib_and_domain():
    files = sorted(DOMAIN.rglob("*.py"))
    assert files, "domain package not found"
    violations = []
    for path in files:
        for line, module in _imports(path):
            top = module.split(".")[0]
            if module == "sardar.domain" or module.startswith("sardar.domain."):
                continue
            if top in STDLIB_ALLOWLIST:
                continue
            violations.append(f"{path.relative_to(DOMAIN.parent)}:{line} imports {module}")
    assert not violations, "domain core must not import adapters/frameworks:\n" + "\n".join(violations)


def test_checker_catches_a_violation(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("import sqlite3\nfrom sardar.adapters.store import migrate\nfrom fastapi import APIRouter\n")
    mods = [m for _, m in _imports(bad)]
    assert mods == ["sqlite3", "sardar.adapters.store", "fastapi"]
