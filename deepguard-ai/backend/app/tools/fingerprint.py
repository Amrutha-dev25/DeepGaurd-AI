"""Finds every project file that a tool runs, and hashes them. No tool code runs here.

Included: all files in the tool's folder with its manifest, the project modules they
import, the modules those import, and the shared contract. Python's own library and
installed packages are not included: uv.lock pins their versions.
"""

import ast
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from app.tools.contract import LockedCode
from app.tools.manifest import Manifest, ManifestError, parse_manifest

CODE_ROOT = Path(__file__).resolve().parents[2]  # backend/

# Imported by the tool process itself, so every tool depends on it.
_CONTRACT = "app.tools.contract"
# Shared project code that a tool may use, besides its own folder.
_SHARED = ("app.core", "app.media", "app.forensics", _CONTRACT)
_PROJECT = ("app", "tests")


class ToolProblem(ValueError):
    """Why a tool cannot be used. The message is ours and safe to show."""


@dataclass(frozen=True)
class ToolCode:
    """A tool as it is on disk at one moment. Manifest and hashes come from the same read."""

    manifest: Manifest
    code: LockedCode
    entry: str
    imports: tuple[str, ...]  # libraries used in the tool's own folder, for the reviewer

    @property
    def fingerprint(self) -> str:
        return self.code.fingerprint()


def _inside(name: str, packages: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(f"{p}.") for p in packages)


def _read(root: Path, file: str) -> bytes:
    path = root / file
    if os.path.realpath(path) != os.path.join(os.path.realpath(root), *file.split("/")):
        raise ToolProblem("a file of the tool is a link")
    # Line endings differ between Windows and Linux checkouts of the same file.
    return path.read_bytes().replace(b"\r\n", b"\n")


def _imported_names(source: bytes, module: str, is_package: bool) -> set[str]:
    """Absolute names. `from a import b` gives a and a.b, because b may be a module."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = module.split(".")
                parts = parts[:len(parts) - node.level + is_package]
                base = ".".join([*parts, *([base] if base else [])])
            found |= {base, *(f"{base}.{alias.name}" for alias in node.names)}
    return found


def _module_file(root: Path, module: str) -> str | None:
    base = module.replace(".", "/")
    return next((f for f in (f"{base}/__init__.py", f"{base}.py") if (root / f).is_file()), None)


def _folder_files(folder: Path) -> list[str]:
    names = []
    for item in folder.iterdir():
        if item.name == "__pycache__":
            continue  # never used: the tool process runs source only
        if item.is_dir() or (item.suffix != ".py" and item.name != "manifest.json"):
            raise ToolProblem("the tool folder may hold only .py files and manifest.json")
        names.append(item.name)
    return names


def read_tool(folder: Path, root: Path = CODE_ROOT) -> ToolCode:
    """Read a tool folder below `root`. Raises ToolProblem if anything is not as required."""
    try:
        return _read_tool(folder, root)
    except ManifestError as exc:
        raise ToolProblem(f"manifest.json: {exc}") from exc
    except (SyntaxError, UnicodeError, RecursionError) as exc:
        raise ToolProblem("a source file cannot be read as Python") from exc
    except ToolProblem:
        raise
    except (OSError, ValueError) as exc:
        raise ToolProblem("a file of the tool is missing or cannot be read") from exc


def _read_tool(folder: Path, root: Path) -> ToolCode:
    place = folder.relative_to(root).as_posix()
    own_package = place.replace("/", ".")
    names = _folder_files(folder)
    if not {"tool.py", "manifest.json"} <= set(names):
        raise ToolProblem("the tool folder needs tool.py and manifest.json")
    manifest_bytes = _read(root, f"{place}/manifest.json")
    manifest = parse_manifest(manifest_bytes)
    if manifest.id != folder.name:
        raise ToolProblem("the folder must have the name of the tool")

    files = {f"{place}/manifest.json": hashlib.sha256(manifest_bytes).hexdigest()}
    libraries: set[str] = set()
    waiting = [_CONTRACT, *(f"{own_package}.{n.removesuffix('.py')}" for n in names if n.endswith(".py"))]
    seen: set[str] = set()
    while waiting:
        module = waiting.pop().removesuffix(".__init__")
        if module in seen:
            continue
        seen.add(module)
        if "." in module:
            waiting.append(module.rpartition(".")[0])  # Python runs the parent packages first
        file = _module_file(root, module)
        if file is None:
            continue  # a name inside a module, or a folder without __init__.py
        source = _read(root, file)
        files[file] = hashlib.sha256(source).hexdigest()
        for name in _imported_names(source, module, file.endswith("/__init__.py")):
            if not _inside(name, _PROJECT):
                if _inside(module, (own_package,)):
                    libraries.add(name.split(".")[0])
            elif _inside(name, (own_package, *_SHARED)) or name in ("app", "app.tools"):
                waiting.append(name)
            else:
                raise ToolProblem(f"the tool may not use the project module {name}")
    return ToolCode(manifest, LockedCode(root, dict(sorted(files.items()))), f"{own_package}.tool:run",
                    tuple(sorted(libraries - {""})))
