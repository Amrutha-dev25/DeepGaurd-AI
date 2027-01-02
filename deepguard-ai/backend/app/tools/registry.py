"""Knows which tools are approved. It only reads: approve.py is the way to change that.

A tool is usable if tools.lock names it as approved and its files still have the
approved fingerprint. No tool code is imported into the backend.
"""

import logging
import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.tools.fingerprint import CODE_ROOT, ToolCode, ToolProblem, read_tool
from app.tools.manifest import Id, Manifest, ManifestError, parse_json

logger = logging.getLogger(__name__)

TOOLS_DIR = Path(__file__).with_name("builtin")
FILES_BEFORE_SWITCH_OFF = 3
LOCK_FILE = Path(__file__).with_name("tools.lock")


class ToolUnavailable(LookupError):
    """The code and message are ours and safe to record."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class LockEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    tool_id: Id
    version: Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
    fingerprint: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    status: Literal["approved", "disabled", "retired"]
    approved_on: Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")]


class Lock(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    format: Literal[1]
    tools: Annotated[tuple[LockEntry, ...], Field(strict=False)]

    @model_validator(mode="after")
    def _no_double_entries(self):
        versions = [(e.tool_id, e.version) for e in self.tools]
        current = [e.tool_id for e in self.tools if e.status != "retired"]
        if len(set(versions)) != len(versions) or len(set(current)) != len(current):
            raise ValueError("a tool has two entries for one version, or two current versions")
        return self

    def current(self, tool_id: str) -> LockEntry | None:
        """The approved or disabled entry, or else the last retired one."""
        entries = [e for e in self.tools if e.tool_id == tool_id]
        return next((e for e in entries if e.status != "retired"), entries[-1] if entries else None)


def read_lock(path: Path) -> Lock:
    try:
        return Lock.model_validate(parse_json(path.read_bytes()))
    except (OSError, ManifestError, ValidationError) as exc:
        raise ToolUnavailable("lock_unreadable", "The list of approved tools cannot be read.") from exc


class ToolRegistry:
    """Load once at startup. A new approval needs a restart; a withdrawn one works at once."""

    def __init__(self, tools_dir: Path = TOOLS_DIR, lock_file: Path = LOCK_FILE, code_root: Path = CODE_ROOT) -> None:
        self._dir, self._lock_file, self._root = tools_dir, lock_file, code_root
        self._tools: dict[str, ToolCode] = {}
        self.unavailable: dict[str, str] = {}  # tool ID and reason code, for the developer
        self._failed_on: dict[str, set[str]] = {}
        folders = {p.name for p in tools_dir.iterdir() if p.is_dir() and p.name != "__pycache__"}
        try:
            folders |= {e.tool_id for e in read_lock(lock_file).tools}
        except ToolUnavailable:
            logger.error("approvals_unreadable")
        for name in sorted(folders):
            try:
                self._tools[name] = self._check(name)
            except ToolUnavailable as problem:
                self.unavailable[name] = problem.code
                if problem.code not in ("not_approved", "disabled", "retired"):
                    logger.error("tool_not_available", extra={"tool_id": name, "code": problem.code})

    def _check(self, tool_id: str) -> ToolCode:
        """Compare lock file and disk as they are now."""
        entry = read_lock(self._lock_file).current(tool_id)
        if entry is None:
            raise ToolUnavailable("not_approved", "This tool is not approved.")
        if entry.status != "approved":
            raise ToolUnavailable(entry.status, f"This tool is {entry.status}.")
        folder = self._dir / tool_id
        if not folder.is_dir() or os.path.realpath(folder) != os.path.join(os.path.realpath(self._dir), tool_id):
            raise ToolUnavailable("missing", "The files of this tool are missing.")
        try:
            tool = read_tool(folder, self._root)
        except ToolProblem as exc:
            raise ToolUnavailable("changed", "This tool is not the one that was approved.") from exc
        if (tool.manifest.version, tool.fingerprint) != (entry.version, entry.fingerprint):
            raise ToolUnavailable("changed", "This tool is not the one that was approved.")
        return tool

    def verified(self, tool_id: str) -> ToolCode:
        """The tool, checked again now. Raises ToolUnavailable."""
        loaded = self._tools.get(tool_id)
        if loaded is None:
            code = self.unavailable.get(tool_id, "unknown_tool")
            raise ToolUnavailable(code, "There is no usable tool with this name.")
        now = self._check(tool_id)
        if now.fingerprint != loaded.fingerprint:
            raise ToolUnavailable("changed", "This tool was updated. Restart the app to use the new version.")
        return now

    def switch_off(self, tool_id: str, code: str) -> None:
        """Until the next start. health.py and note_run() use this. It can only take a tool away."""
        if self._tools.pop(tool_id, None):
            self.unavailable[tool_id] = code
            logger.error("tool_switched_off", extra={"tool_id": tool_id, "code": code})

    def note_run(self, tool_id: str, media_sha256: str, worked: bool) -> None:
        """Switch a tool off after it failed on several different files in a row.

        Different files, because one harmful file must not take a tool away from everybody.
        """
        if worked:
            self._failed_on.pop(tool_id, None)
            return
        failed = self._failed_on.setdefault(tool_id, set())
        failed.add(media_sha256)
        if len(failed) >= FILES_BEFORE_SWITCH_OFF:
            self.switch_off(tool_id, "keeps_failing")

    def available(self, media_type: str | None = None, category: str | None = None) -> tuple[Manifest, ...]:
        """Tools found usable at startup, sorted by ID. The gate checks again before a run."""
        tools = dict(self._tools)  # another investigation may switch a tool off meanwhile
        manifests = (tools[name].manifest for name in sorted(tools))
        return tuple(m for m in manifests
                     if (media_type is None or media_type in m.media_types)
                     and (category is None or category == m.category))

    def categories(self, media_type: str | None = None) -> dict[str, int]:
        """How many usable tools each category has."""
        found = [m.category for m in self.available(media_type)]
        return {c: found.count(c) for c in sorted(set(found))}
