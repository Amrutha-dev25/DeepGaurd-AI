"""Intake: checks a file, binds it to a new case and opens the trace.

The file is opened only by the isolated process, so a damaged one cannot crash the
backend. No forensic tool is chosen or run here. /api/analyze does not use this.
"""

import hashlib
import os
from typing import IO
from uuid import uuid4

from pydantic import ValidationError

from app.core.config import settings
from app.investigation.events import CaseOpened
from app.investigation.models import Actor, CaseInput, InputMode, Media
from app.investigation.storage import SYSTEM, Case, CaseStore
from app.investigation.trace import TraceRecorder
from app.media.validation import (
    EXTENSION_FOR,
    UNREADABLE,
    detect_media_type,
    validate_mime_type,
)
from app.tools.contract import RunStatus, ToolSpec
from app.tools.runner import run_isolated

_CHUNK = 1024 * 1024

PROBE = ToolSpec(
    tool_id="intake.probe", version="1.0.0", entry="app.media.probe:probe",
    evidence_type="intake_facts", independence_group="intake",
    timeout_s=60,
)


NOT_CHECKED = "The file could not be checked, because the check did not start. Please try again."
_PLACEHOLDER = Media(media_id="none", sha256="0" * 64, media_type="image/png", size_bytes=0)


class IntakeError(ValueError):
    """The file or the request was refused. The message is safe to show to a user."""


def _copy(source: IO[bytes], target: IO[bytes], first: bytes, max_bytes: int) -> tuple[int, str]:
    size, digest, chunk = 0, hashlib.sha256(), first
    while chunk:
        size += len(chunk)
        if size > max_bytes:
            raise IntakeError(f"File exceeds {settings.max_file_size_mb} MB limit.")
        digest.update(chunk)
        target.write(chunk)
        chunk = source.read(_CHUNK)
    return size, digest.hexdigest()


def open_case(
    store: CaseStore, source: IO[bytes], mode: InputMode, controller: Actor, statements: tuple[str, ...] = (),
) -> Case:
    """Create a case from an uploaded file. Nothing is kept if this fails.

    Blocks while the file is checked. In async code, call it with asyncio.to_thread.
    """
    try:  # before any work: does the text fit the mode?
        CaseInput(mode=mode, media=_PLACEHOLDER, statements=statements)
    except ValidationError as exc:
        raise IntakeError("The text does not fit the chosen input mode, or is too long.") from exc

    first = source.read(_CHUNK)
    if not first:
        raise IntakeError("File is empty (0 bytes).")
    media_type = detect_media_type(first[:32])
    if media_type is None or not validate_mime_type(media_type).valid:
        raise IntakeError("Unsupported file. Use PNG, JPEG, WEBP or MP4.")

    folder = store.new_folder()
    try:
        path = folder / f"media{EXTENSION_FOR[media_type]}"
        with open(path, "xb") as target:
            size, digest = _copy(source, target, first, settings.max_file_size_mb * 1024 * 1024)
        os.chmod(path, 0o400)

        work_dir = folder / "work" / "intake"
        work_dir.mkdir(parents=True, mode=0o700)
        result = run_isolated(PROBE, path, work_dir, store.root, {
            "media_type": media_type, "max_video_seconds": settings.max_video_seconds,
            "max_image_megapixels": settings.max_image_megapixels})
        if result.error_code in ("start_timeout", "start_failed"):
            raise IntakeError(NOT_CHECKED)  # says nothing about the file
        if result.status is not RunStatus.SUCCEEDED or len(result.output.observations) != 1:
            raise IntakeError(UNREADABLE)  # it crashed, hung or could not be read
        facts = result.output.observations[0].values
        if "problem" in facts:
            raise IntakeError(str(facts["problem"]))

        media = Media(media_id=f"media-{uuid4().hex}", sha256=digest, media_type=media_type, size_bytes=size, facts=facts)
        opened = CaseOpened(input=CaseInput(mode=mode, media=media, statements=statements), controller=controller)
        case = Case(store, folder, TraceRecorder(folder / "trace.jsonl", folder.name, opened, SYSTEM))
    except BaseException:
        store.discard(folder)
        raise
    case.clear_work()
    return case
