"""Private storage for investigation cases.

    <root>/case-<id>/media.jpg        the uploaded file, unchanged
                     trace.jsonl      every step, tool run and evidence record
                     artifacts/<sha>  files that tools produced, named by their hash
                     work/<action>/   scratch folder, removed after each tool run

There is no database: the trace already holds the case, and a second copy could
disagree with it. A folder without a trace is an intake that did not finish.
One backend process may use a storage folder at a time.
"""

import hashlib
import logging
import os
import re
import shutil
import stat
import threading
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from app.core.config import settings
from app.investigation.events import ToolFinished, ToolRefused
from app.investigation.models import (
    ActionStatus,
    Actor,
    ArtifactRef,
    ErrorInfo,
    InvestigationState,
)
from app.investigation.trace import TraceRecorder, drop_unfinished_line, replay
from app.media.validation import EXTENSION_FOR

logger = logging.getLogger(__name__)

SYSTEM = Actor(kind="code", name="deepguard", version="0.1.0")

DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "data" / "cases"

_CASE_ID = re.compile(r"case-[0-9a-f]{32}")
_DELETED = ".deleted-"
_UNFINISHED_AFTER_SECONDS = 3600


class CaseNotFound(LookupError):
    pass


class CaseBusy(RuntimeError):
    """The case is already open in this process."""


def file_sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _remove_tree(folder: Path) -> None:
    """Delete a folder that this module created. Read-only files are included."""

    def make_writable(function: Callable, path: str, _: object) -> None:
        os.chmod(path, stat.S_IRWXU)
        function(path)

    shutil.rmtree(folder, onerror=make_writable)


class Case:
    """An open case. Only this object can write its trace. Close it, or use `with`."""

    def __init__(self, store: "CaseStore", folder: Path, recorder: TraceRecorder) -> None:
        self._store = store
        self._recorder = recorder
        self.folder = folder  # internal: never put it into a trace, a prompt or a response
        self.record = recorder.record
        self.dropped_bytes = 0  # of an unfinished last line, see open()

    @property
    def state(self) -> InvestigationState:
        return self._recorder.state

    @property
    def case_id(self) -> str:
        return self.state.case_id

    @property
    def media_path(self) -> Path:
        """Internal, like `folder`."""
        return self.folder / f"media{EXTENSION_FOR[self.state.input.media.media_type]}"

    @property
    def storage_root(self) -> Path:
        return self._store.root

    def media_is_unchanged(self) -> bool:
        try:
            return file_sha256(self.media_path) == self.state.input.media.sha256
        except OSError:
            return False

    def new_work_dir(self, name: str) -> Path:
        path = self.folder / "work" / name
        path.mkdir(parents=True, mode=0o700)  # fails if it exists: a tool never sees old files
        return path

    def clear_work(self) -> None:
        shutil.rmtree(self.folder / "work", ignore_errors=True)

    def store_artifact(self, source: Path, media_type: str) -> ArtifactRef:
        """Move a tool's output file into the case, under its hash."""
        ref = ArtifactRef(sha256=file_sha256(source), media_type=media_type, size_bytes=source.stat().st_size)
        folder = self.folder / "artifacts"
        folder.mkdir(exist_ok=True, mode=0o700)
        os.replace(source, folder / ref.sha256)  # equal name means equal content
        return ref

    def close(self) -> None:
        self._recorder.close()
        self._store._released(self.folder.name)

    def __enter__(self) -> "Case":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class CaseStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root or settings.case_storage_dir or DEFAULT_ROOT).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._open: set[str] = set()
        self._lock = threading.Lock()

    def _folder(self, case_id: object) -> Path:
        """The only place where an ID becomes a path. Anything but an exact ID is refused."""
        if not isinstance(case_id, str) or not _CASE_ID.fullmatch(case_id):
            raise CaseNotFound("no such case")
        return self.root / case_id

    def _existing(self, case_id: object) -> Path:
        folder = self._folder(case_id)
        # The second check refuses links, and Windows junctions, that lead somewhere else.
        if not (folder / "trace.jsonl").is_file() or os.path.realpath(folder) != str(folder):
            raise CaseNotFound("no such case")
        return folder

    def _claim(self, case_id: str) -> None:
        with self._lock:
            if case_id in self._open:
                raise CaseBusy("the case is already open")
            self._open.add(case_id)

    def _released(self, case_id: str) -> None:
        with self._lock:
            self._open.discard(case_id)

    def new_folder(self) -> Path:
        """A claimed, empty folder for intake. Turn it into a Case, or call discard()."""
        folder = self._folder(f"case-{uuid4().hex}")
        self._claim(folder.name)
        folder.mkdir(mode=0o700)
        return folder

    def discard(self, folder: Path) -> None:
        try:
            _remove_tree(folder)
        finally:
            self._released(folder.name)

    def open(self, case_id: str) -> Case:
        """Open a stored case to continue it. The whole trace is checked first.

        A last line that the backend did not finish writing is removed. A tool run that was
        under way when the backend stopped is closed as interrupted.
        """
        folder = self._existing(case_id)
        self._claim(case_id)
        try:
            dropped = drop_unfinished_line(folder / "trace.jsonl")
            case = Case(self, folder, TraceRecorder.resume(folder / "trace.jsonl"))
            case.dropped_bytes = dropped
        except BaseException:
            self._released(case_id)
            raise
        try:
            action = case.state.open_action
            if action:
                error = ErrorInfo(code="interrupted", message="The backend stopped before this tool run ended.",
                                  retryable=True)
                action_id = action.call.action_id
                case.record(SYSTEM, ToolRefused(action_id=action_id, error=error)
                            if action.status is ActionStatus.REQUESTED else
                            ToolFinished(action_id=action_id, status="interrupted", error=error, duration_ms=0))
            case.clear_work()
        except BaseException:
            case.close()
            raise
        return case

    def read(self, case_id: str) -> InvestigationState:
        """The current state of a stored case, checked, without opening it for writing."""
        return replay(self._existing(case_id) / "trace.jsonl")

    def case_ids(self) -> list[str]:
        return sorted(p.name for p in self.root.iterdir()
                      if _CASE_ID.fullmatch(p.name) and (p / "trace.jsonl").is_file())

    def artifact_path(self, case_id: str, sha256: str) -> Path:
        """Internal path of a stored output file. Only files that this case's trace names."""
        known = {a.sha256 for action in self.read(case_id).actions for a in action.artifacts}
        if sha256 not in known:
            raise CaseNotFound("no such file in this case")
        return self._folder(case_id) / "artifacts" / sha256

    def delete(self, case_id: str) -> None:
        """Remove media, trace and artifacts for good."""
        folder = self._existing(case_id)
        self._claim(case_id)
        try:
            # Renamed first: if deleting stops halfway, no half-deleted case is visible.
            hidden = self.root / f"{_DELETED}{case_id}"
            os.replace(folder, hidden)
            _remove_tree(hidden)
        finally:
            self._released(case_id)

    def clean_up(self, retention_days: int | None = None) -> list[str]:
        """Delete expired cases, unfinished intakes and half-deleted folders.

        Returns the names. Nothing calls this automatically yet (step A7).
        """
        days = settings.case_retention_days if retention_days is None else retention_days
        now, removed = time.time(), []
        for folder in list(self.root.iterdir()):
            name = folder.name
            try:
                if name.startswith(_DELETED) and _CASE_ID.fullmatch(name.removeprefix(_DELETED)):
                    _remove_tree(folder)
                elif not _CASE_ID.fullmatch(name) or name in self._open:
                    continue  # not ours, or in use
                elif (folder / "trace.jsonl").is_file():
                    if now - (folder / "trace.jsonl").stat().st_mtime < days * 86400:
                        continue
                    self.delete(name)
                elif now - folder.stat().st_mtime > _UNFINISHED_AFTER_SECONDS:
                    _remove_tree(folder)
                else:
                    continue
            except (OSError, CaseBusy, CaseNotFound) as exc:
                logger.warning("A case folder could not be removed: %s", type(exc).__name__)
                continue
            removed.append(name)
        return removed
