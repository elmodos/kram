"""Reads what each front end supports from its own sources (the pilot of docs/PARITY.md, "Markers").

A front end says where it implements a feature with a comment next to the code:

    # feature: DIALOG_APPLY_DOWNLOAD_ONLY
    # feature: DIALOG_APPLY, DIALOG_APPLY_COMMAND
    # feature-partial: SEARCH_BAR -- a dialog at the top of the screen, not a bar

What has no marker is listed in its `kram/<front>/feature_parity.py`. The feature names and descriptions stay in
kram.app.parity. Everything is read from the sources (`tokenize`, `ast`), so no toolkit is needed.
"""
import ast
import io
import re
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

from kram.app.parity import DESCRIPTIONS, FRONTS, FRONTS_RELEASED, Feature

ROOT = Path(__file__).resolve().parent.parent
FRONT_NAMES = tuple(FRONTS)
# the features already moved to markers; the others are still only in the tables of kram.app.parity
PILOT = frozenset(f for f in Feature if f.name == "DIALOG_APPLY" or f.name.startswith("DIALOG_APPLY_"))

# the lists a feature_parity.py may define, each Feature -> why
EXCUSES = ("NOT_INTENDED", "PLANNED", "UNTESTED", "NO_SINGLE_PLACE")
ABSENT = ("NOT_INTENDED", "PLANNED")  # these say the feature is not there: a marker contradicts them

_LOOKS_LIKE_A_MARKER = re.compile(r"#\s*features?(?:[ _-]\w+)?\s*:", re.IGNORECASE)
_NAMES = r"[A-Z][A-Z0-9_]*(?:\s*,\s*[A-Z][A-Z0-9_]*)*"
_MARKER = re.compile(rf"# feature: (?P<names>{_NAMES})")
_PARTIAL = re.compile(r"# feature-partial: (?P<names>[A-Z][A-Z0-9_]*) -- (?P<note>\S.*)")


@dataclass(frozen=True)
class Place:
    path: str       # relative to the root
    line: int
    scope: str      # the function or class around the marker, or the one right under it
    note: str = ""  # of a feature-partial marker


@dataclass
class Scan:
    places: dict[tuple[str, str], list[Place]] = field(default_factory=dict)   # (front, feature name)
    excuses: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)  # front -> list -> name -> why
    tests: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Cell:
    status: str  # "tested", "untested", "partial", "not intended", "planned" or "missing"
    note: str
    places: tuple[Place, ...]
    tests: tuple[str, ...]


def _scopes(tree: ast.Module) -> list[tuple[int, int, str]]:
    """(first line, last line, qualified name) of every function and class, decorators included."""
    found = []

    def walk(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([child.lineno, *(d.lineno for d in child.decorator_list)])
                found.append((first, child.end_lineno, prefix + child.name))
                walk(child, f"{prefix}{child.name}.")
            else:
                walk(child, prefix)
    walk(tree, "")
    return found


def _scope_at(scopes: list[tuple[int, int, str]], line: int) -> str:
    for first, _last, name in scopes:
        if first == line + 1:  # a marker right above a def
            return name
    inside = [(last - first, name) for first, last, name in scopes if first <= line <= last]
    return min(inside)[1] if inside else ""


def _scan_markers(root: Path, scan: Scan) -> None:
    for path in sorted((root / "kram").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        source = path.read_text(encoding="utf-8")
        comments = [(t.start[0], t.string.strip())
                    for t in tokenize.generate_tokens(io.StringIO(source).readline)
                    if t.type == tokenize.COMMENT and _LOOKS_LIKE_A_MARKER.match(t.string)]
        if not comments:
            continue
        scopes = _scopes(ast.parse(source, rel))
        front = rel.split("/")[1]
        for line, text in comments:
            match = _MARKER.fullmatch(text) or _PARTIAL.fullmatch(text)
            if match is None:
                scan.errors.append(f"{rel}:{line}: not a feature marker: {text!r}")
                continue
            if front not in FRONT_NAMES:
                scan.errors.append(f"{rel}:{line}: markers belong to a front end ({', '.join(FRONT_NAMES)}): "
                                   "shared code does not show that a front end uses it")
                continue
            note = match.groupdict().get("note") or ""
            for name in re.split(r"\s*,\s*", match["names"]):
                scan.places.setdefault((front, name), []).append(Place(rel, line, _scope_at(scopes, line), note))


def _read_excuses(path: Path, rel: str, errors: list[str]) -> dict[str, dict[str, str]]:
    """The lists of a feature_parity.py, read without importing its package (and so without its toolkit)."""
    lists: dict[str, dict[str, str]] = {}
    for node in ast.parse(path.read_text(encoding="utf-8"), rel).body:
        if isinstance(node, ast.ImportFrom) or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
            continue  # the import of Feature, the docstring
        target = node.targets[0] if isinstance(node, ast.Assign) else getattr(node, "target", None)
        value = getattr(node, "value", None)
        if not (isinstance(target, ast.Name) and target.id in EXCUSES and isinstance(value, ast.Dict)):
            errors.append(f"{rel}:{node.lineno}: only the dicts {', '.join(EXCUSES)} belong here")
            continue
        for key, why in zip(value.keys, value.values, strict=True):
            if not (isinstance(key, ast.Attribute) and isinstance(why, ast.Constant) and isinstance(why.value, str)):
                errors.append(f"{rel}:{value.lineno}: {target.id} maps Feature.<NAME> to a string")
                continue
            if not why.value.strip():
                errors.append(f"{rel}:{key.lineno}: {target.id}: {key.attr} does not say why")
            if key.attr in lists.get(target.id, {}):
                errors.append(f"{rel}:{key.lineno}: {key.attr} is twice in {target.id}")
            lists.setdefault(target.id, {})[key.attr] = why.value
    return lists


def _scan_tests(root: Path, scan: Scan) -> None:
    """The tests marked `@pytest.mark.feature(Feature.X, front="…")`; tests/test_parity.py checks their form."""
    for path in sorted((root / "tests").glob("test_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), path.name)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and deco.func.attr == "feature":
                    front = next(k.value.value for k in deco.keywords if k.arg == "front")
                    scan.tests.setdefault((front, deco.args[0].attr), []).append(f"tests/{path.name}::{node.name}")


def scan_tree(root: Path = ROOT) -> Scan:
    scan = Scan()
    _scan_markers(root, scan)
    for front in FRONT_NAMES:
        path = root / "kram" / front / "feature_parity.py"
        if path.exists():
            scan.excuses[front] = _read_excuses(path, path.relative_to(root).as_posix(), scan.errors)
    _scan_tests(root, scan)
    return scan


def cell(scan: Scan, front: str, name: str) -> Cell:
    lists = scan.excuses.get(front, {})
    places = tuple(scan.places.get((front, name), ()))
    tests = tuple(scan.tests.get((front, name), ()))
    for key, status in (("NOT_INTENDED", "not intended"), ("PLANNED", "planned")):
        if name in lists.get(key, {}):
            return Cell(status, lists[key][name], places, tests)
    placeless = lists.get("NO_SINGLE_PLACE", {}).get(name, "")
    if not places and not placeless:
        return Cell("missing", "", places, tests)
    partial = "; ".join(p.note for p in places if p.note)
    notes = "; ".join(n for n in (partial, placeless, lists.get("UNTESTED", {}).get(name, "")) if n)
    return Cell("partial" if partial else "tested" if tests else "untested", notes, places, tests)


def problems(scan: Scan, features: frozenset = PILOT, released: frozenset = FRONTS_RELEASED) -> list[str]:
    """Why the parity of `features` does not hold; empty when it does."""
    found = list(scan.errors)
    covered = {f.name for f in features}
    named = [(f"{front}: marker", name) for front, name in scan.places]
    named += [(f"{front}: {key}", name) for front, lists in scan.excuses.items()
              for key, entries in lists.items() for name in entries]
    for where, name in sorted(named):
        if name not in Feature.__members__:
            found.append(f"{where} names an unknown feature: {name}")
        elif name not in covered:
            found.append(f"{where} names {name}, which is not moved to markers yet (parity_scan.PILOT)")
    for front in FRONT_NAMES:
        lists = scan.excuses.get(front, {})
        for name in sorted(covered):
            where = f"{front}: {name}"
            inside = {key for key in EXCUSES if name in lists.get(key, {})}
            marked = (front, name) in scan.places
            tested = (front, name) in scan.tests
            absent = inside & set(ABSENT)
            if absent:
                if len(inside) > 1 or marked:
                    found.append(f"{where} is {' and '.join(sorted(inside))}{' and has a marker' if marked else ''}")
                if tested:
                    found.append(f"{where} is {absent.pop()} but a test is marked for it")
                if "PLANNED" in inside and front in released:
                    found.append(f"{where} is PLANNED in a released front end")
                continue
            if marked and "NO_SINGLE_PLACE" in inside:
                found.append(f"{where} has a marker: drop it from NO_SINGLE_PLACE")
            if not (marked or "NO_SINGLE_PLACE" in inside):
                found.append(f"{where} is not implemented: add a marker, or say why in kram/{front}/feature_parity.py")
                continue
            if tested and "UNTESTED" in inside:
                found.append(f"{where} has a test now: drop it from UNTESTED")
            if not tested and "UNTESTED" not in inside:
                found.append(f"{where} has no test: add one, or say why in UNTESTED")
    return found


def report(scan: Scan, features: frozenset = PILOT) -> str:
    """A Markdown table of the features and the front ends, then the notes, places and tests of each."""
    ordered = sorted(features, key=lambda f: f.name)
    out = ["| Feature | " + " | ".join(FRONT_NAMES) + " |", "|---" * (len(FRONT_NAMES) + 1) + "|"]
    out += ["| {} | {} |".format(f.name, " | ".join(cell(scan, front, f.name).status for front in FRONT_NAMES))
            for f in ordered]
    for f in ordered:
        out += ["", f"## {f.name}", "", DESCRIPTIONS[f]]
        for front in FRONT_NAMES:
            c = cell(scan, front, f.name)
            out += ["", f"**{front}**: {c.status}" + (f" ({c.note})" if c.note else "")]
            out += [f"- code: {p.path}:{p.line}" + (f" `{p.scope}`" if p.scope else "") for p in c.places]
            out += [f"- test: {t}" for t in c.tests]
    return "\n".join(out) + "\n"
