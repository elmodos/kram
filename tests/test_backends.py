"""The seam between Kram and the system's package manager (kram.backends): the libraries of a package manager are
imported by its backend alone, the rest of Kram asks `system_backend()`, and the dnf backend has all of the interface.
"""
import ast
import inspect
import subprocess
import sys
from dataclasses import fields
from pathlib import Path

import pytest

from kram.backends import base, system_backend

ROOT = Path(__file__).resolve().parent.parent
LIBRARIES = {"libdnf5", "rpm"}


def imported(path: Path) -> set[str]:
    """The absolute names of the modules that `path` imports, anywhere in it, with the names taken from them:
    `from ..core import evr` in kram/app is kram.core and kram.core.evr."""
    package = path.relative_to(ROOT).with_suffix("").parts[:-1]
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            parent = package[:len(package) - node.level + 1] if node.level else ()
            module = ".".join((*parent, *([node.module] if node.module else [])))
            names |= {module, *(f"{module}.{alias.name}" for alias in node.names)}
    return names


def sources(*but: str) -> list[Path]:
    """Every module of Kram outside the folders `but`."""
    return [p for p in sorted((ROOT / "kram").rglob("*.py"))
            if not any(p.is_relative_to(ROOT / folder) for folder in but)]


def test_the_package_managers_libraries_are_imported_by_the_backend_and_the_helper_only():
    found = {str(p.relative_to(ROOT)): sorted(used) for p in sources("kram/backends/dnf", "kram/helper")
             if (used := {name.split(".")[0] for name in imported(p)} & LIBRARIES)}
    assert found == {}


def test_only_kram_backends_names_a_backend():
    found = [str(p.relative_to(ROOT)) for p in sources("kram/backends")
             if any(name.startswith("kram.backends.dnf") for name in imported(p))]
    assert found == []


def test_the_core_does_not_know_the_backends():
    found = [str(p.relative_to(ROOT)) for p in sorted((ROOT / "kram/core").glob("*.py"))
             if any(name.startswith("kram.backends") for name in imported(p))]
    assert found == []


def test_the_check_sees_every_kind_of_import():
    assert LIBRARIES <= {name.split(".")[0] for name in imported(ROOT / "kram/backends/dnf/catalog.py")}
    assert "kram.backends.dnf.backend" in imported(ROOT / "kram/backends/__init__.py")  # relative, in a function


def members(protocol) -> dict[str, object]:
    return {name: value for name, value in vars(protocol).items()
            if not name.startswith("_") and (callable(value) or isinstance(value, property))}


def assert_implements(cls, protocol) -> None:
    for name, wanted in members(protocol).items():
        assert hasattr(cls, name), f"{cls.__name__}.{name} is missing"
        if callable(wanted):
            have = [(p.name, p.kind, p.default) for p in inspect.signature(getattr(cls, name)).parameters.values()]
            want = [(p.name, p.kind, p.default) for p in inspect.signature(wanted).parameters.values()]
            assert have == want, f"{cls.__name__}.{name}"


def test_the_dnf_backend_has_the_whole_interface():
    backend = system_backend()
    assert system_backend() is backend
    assert_implements(type(backend), base.Backend)
    assert backend.watched_files
    assert all(getattr(backend.capabilities, f.name) is True for f in fields(base.Capabilities))


def test_the_dnf_catalog_has_the_whole_interface():
    pytest.importorskip("libdnf5")
    assert_implements(type(system_backend().new_catalog()), base.Catalog)


def test_picking_the_backend_loads_no_library():
    code = ("import sys; from kram.backends import system_backend; b = system_backend(); "
            "b.capabilities, b.watched_files; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('libdnf5', 'rpm')))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


def test_versions_compare_in_rpms_order():
    pytest.importorskip("rpm")
    compare = system_backend().compare_versions
    assert compare("9.0-10", "9.0-2") > 0 and compare("1:1.0-1", "10.0-1") > 0 and compare("0:1-1", "1-1") == 0
