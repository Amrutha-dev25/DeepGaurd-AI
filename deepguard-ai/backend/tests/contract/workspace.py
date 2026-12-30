"""A disposable copy of the project code, so that tests can really tamper with it.

Approvals made here go into a lock file inside the copy. The real one is never written.
"""

import json
import shutil
from pathlib import Path

from app.tools import approve
from app.tools.registry import ToolRegistry

BACKEND = Path(__file__).resolve().parents[2]
SAMPLES = Path("tests/contract/sample_tools")
EMPTY_LOCK = '{"format": 1, "tools": []}'


class Workspace:
    def __init__(self, folder: Path, tools: Path = SAMPLES) -> None:
        self.root = folder.resolve() / "backend"
        for part in ("app", "tests/contract"):
            shutil.copytree(BACKEND / part, self.root / part, copy_function=shutil.copyfile,
                            ignore=shutil.ignore_patterns("__pycache__", "uploads", "logs", "results"))
        shutil.copyfile(BACKEND / "tests" / "__init__.py", self.root / "tests" / "__init__.py")
        self.tools = self.root / tools
        self.lock = self.root / "test_tools.lock"
        self.lock.write_text(EMPTY_LOCK)

    def registry(self) -> ToolRegistry:
        return ToolRegistry(self.tools, self.lock, self.root)

    def command(self, command: str, tool: str) -> str:
        return approve.run(command, tool, self.tools, self.lock, self.root)

    def approve(self, tool: str, monkeypatch) -> None:
        """What the developer does in a terminal, for this copy only."""
        version = json.loads((self.tools / tool / "manifest.json").read_text())["version"]
        with monkeypatch.context() as patch:
            patch.setattr(approve.sys, "stdin", Terminal())
            patch.setattr("builtins.input", lambda _: f"{tool} {version}")
            self.command("approve", tool)

    def add_tool(self, name: str, source: str, **changes) -> Path:
        """A new tool, made from the sample's manifest."""
        folder = self.tools / name
        folder.mkdir()
        (folder / "tool.py").write_text(source)
        self.change_manifest(name, base="measure_size", id=name, **changes)
        return folder

    def change_manifest(self, name: str, base: str | None = None, **changes) -> None:
        manifest = json.loads((self.tools / (base or name) / "manifest.json").read_text())
        (self.tools / name / "manifest.json").write_text(json.dumps({**manifest, **changes}))


class Terminal:
    def isatty(self) -> bool:
        return True
