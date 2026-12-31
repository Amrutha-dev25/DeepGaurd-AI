"""What a tool is, what it receives and what it may return.

A ToolSpec is written in code by a developer. It never comes from a model, a user or
a file. For approved tools, gate.py builds it from the manifest and the approved code.
"""

import hashlib
import importlib.util
import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue

MAX_ARGUMENT_BYTES = 16 * 1024

_Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]{0,99}$")]


@dataclass(frozen=True)
class LockedCode:
    """Every project file a tool may run, with its SHA-256. Paths are relative to `root`."""

    root: Path
    files: dict[str, str]

    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(self.files, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    version: str
    entry: str  # "package.module:function", called with a ToolContext
    evidence_type: str
    independence_group: str
    limits: tuple[str, ...] = ()  # what its evidence cannot show
    timeout_s: float = 30
    memory_mb: int = 2048
    max_result_bytes: int = 128 * 1024
    max_work_bytes: int = 64 * 1024 * 1024
    max_artifacts: int = 20
    validation_report: str | None = None  # None: the tool was not measured
    code: LockedCode | None = None  # set for approved tools: nothing else may run

    def fingerprint(self) -> str:
        """Of all locked code, or else of the one file that holds the tool. Runs nothing."""
        if self.code:
            return self.code.fingerprint()
        found = importlib.util.find_spec(self.entry.partition(":")[0])
        if found is None or not found.origin:
            raise ValueError(f"no such tool module: {self.entry}")
        # Line endings differ between Windows and Linux checkouts of the same file.
        return hashlib.sha256(Path(found.origin).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


@dataclass(frozen=True)
class ToolContext:
    """Everything a tool gets. It should read `media` and write only in `work_dir`."""

    media: Path
    work_dir: Path
    arguments: dict[str, Any]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Observation(_Strict):
    values: dict[_Key, JsonValue]
    untrusted_text: dict[_Key, str] = {}  # text copied from the file


class ArtifactFile(_Strict):
    """A file the tool wrote directly into its work folder."""

    file: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.[a-z0-9]{1,8}$")]
    media_type: _Key


class ToolOutput(_Strict):
    """A tool reports what it saw. It cannot say how strong or how reliable that is."""

    observations: tuple[Observation, ...] = ()
    artifacts: tuple[ArtifactFile, ...] = ()


class RunStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class RunResult:
    status: RunStatus
    duration_ms: int
    output: ToolOutput = field(default_factory=ToolOutput)
    error_code: str | None = None
    error_message: str | None = None  # our own words, never text from the tool
