"""Runs a tool in a new process, under limits, and turns every ending into a RunResult.

What this gives: a crash, an endless loop, too much memory or a bad result stays in
that process. What it does not give: strong protection against a malicious tool. The
process runs as the same user as the backend, so native code can still read files and
use the network. Files from strangers need the hardened Linux container described in
docs/TOOL_RUNNER.md.
"""

import json
import logging
import os
import re
import signal
import stat
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import ClassVar

from pydantic import ValidationError

from app.tools.contract import (
    MAX_ARGUMENT_BYTES,
    RunResult,
    RunStatus,
    ToolOutput,
    ToolSpec,
)

logger = logging.getLogger(__name__)

_CODE_ROOT = Path(__file__).resolve().parents[2]  # backend/
_WORKER = Path(__file__).with_name("worker.py")
_POLL_SECONDS = 0.05
_MAX_WORK_FILES = 1000
_END_SECONDS = 10  # normally a few milliseconds
_START_SECONDS = 120  # to start Python and load libraries: normally below 5. The file is not opened yet
_STARTED = ".deepguard-started"  # the worker creates this file in the work folder just before it calls the tool


class _LinuxGroup:
    """The tool and anything it starts form one process group, which is stopped together."""

    popen_options: ClassVar[dict] = {"start_new_session": True}

    def __init__(self, process: subprocess.Popen, spec: ToolSpec) -> None:
        self._pid = process.pid

    def kill(self) -> None:
        try:
            os.killpg(self._pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    close = kill


if sys.platform == "win32":
    from app.tools.windows_job import WindowsJob as _ProcessControl
else:
    _ProcessControl = _LinuxGroup


def _environment(work_dir: Path) -> dict[str, str]:
    """Nothing is inherited, so keys and settings of the backend are not visible."""
    env = {"TMPDIR": str(work_dir), "TEMP": str(work_dir), "TMP": str(work_dir), "OPENBLAS_NUM_THREADS": "1",
           "DEEPGUARD_TOOL_PROCESS": "1"}  # core/config.py then leaves .env unread
    if sys.platform == "win32":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", r"C:\Windows")  # Windows needs it to start Python
    return env


def _libraries() -> list[str]:
    """Import folders of this Python installation. Other sys.path entries are left out."""
    prefixes = {os.path.realpath(p) for p in (sys.prefix, sys.base_prefix)}
    return [p for p in sys.path if p and any(
        os.path.realpath(p).startswith(prefix + os.sep) for prefix in prefixes) and os.path.exists(p)]


def _folder_too_large(folder: Path, spec: ToolSpec) -> bool:
    size = files = 0
    for root, _, names in os.walk(folder):
        for name in names:
            files += 1
            try:
                size += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass  # removed meanwhile
    return size > spec.max_work_bytes or files > _MAX_WORK_FILES


def is_regular_file(path: Path) -> bool:
    """False for links, folders, devices and missing files."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _mentions_path(value: object, paths: tuple[str, ...]) -> bool:
    if isinstance(value, str):
        return any(p in os.path.normcase(value) for p in paths)
    if isinstance(value, dict):
        return any(_mentions_path(x, paths) for pair in value.items() for x in pair)
    return isinstance(value, list) and any(_mentions_path(x, paths) for x in value)


def _read_result(spec: ToolSpec, work_dir: Path, storage_root: Path) -> tuple[ToolOutput | None, str, str]:
    path = work_dir / "result.json"
    if not is_regular_file(path):
        return None, "crashed", "The tool ended without a result."
    if path.stat().st_size > spec.max_result_bytes:
        return None, "output_too_large", "The tool returned more than it may."
    try:
        result = json.loads(path.read_bytes())
        if not isinstance(result, dict):
            raise ValueError
    except (ValueError, RecursionError):
        return None, "invalid_result", "The tool returned something that is not a valid result."
    if result.get("changed"):
        return None, "code_changed", "The tool needed code that is not the approved code."
    if result.get("blocked"):
        return None, "blocked_access", "The tool tried to use a file, program or connection it may not use."
    if "error" in result:
        name = str(result["error"])
        name = name if re.fullmatch(r"[A-Za-z_]\w{0,60}", name) else "unknown error"
        return None, "tool_error", f"The tool stopped with {name}."
    try:
        output = ToolOutput.model_validate(result.get("output"))
    except (ValidationError, RecursionError):
        return None, "invalid_result", "The tool returned something that is not a valid result."
    if len(output.artifacts) > spec.max_artifacts:
        return None, "output_too_large", "The tool returned more files than it may."
    names = {a.file for a in output.artifacts}
    if len(names) != len(output.artifacts) or not all(is_regular_file(work_dir / name) for name in names):
        return None, "invalid_result", "The tool named an output file that does not exist, or named one twice."
    private = (storage_root, _CODE_ROOT, spec.code.root if spec.code else _CODE_ROOT)
    if _mentions_path(result["output"], tuple(os.path.normcase(str(p)) for p in private)):
        return None, "invalid_result", "The result contained a path of this computer."
    return output, "", ""


def run_isolated(
    spec: ToolSpec, media: Path, work_dir: Path, storage_root: Path, arguments: dict | None = None,
    total_s: float | None = None,
) -> RunResult:
    """Run `spec` once. `work_dir` must be new and empty. Blocks until the process has ended.

    `total_s` limits start and run together, for a caller that has less time left than both limits allow.
    Never raises because of the tool. In async code, call it with asyncio.to_thread.
    """
    started = time.monotonic()

    def ended(status: RunStatus, code: str | None = None, message: str | None = None, output=None) -> RunResult:
        if code:
            logger.warning("tool_failed", extra={"tool_id": spec.tool_id, "state": status.value, "code": code})
        return RunResult(status=status, duration_ms=int((time.monotonic() - started) * 1000),
                         output=output or ToolOutput(), error_code=code, error_message=message)

    arguments = arguments or {}
    try:
        too_large = len(json.dumps(arguments, allow_nan=False)) > MAX_ARGUMENT_BYTES
    except (TypeError, ValueError, RecursionError):
        return ended(RunStatus.FAILED, "invalid_arguments", "The arguments are not valid JSON values.")
    if too_large:
        return ended(RunStatus.FAILED, "arguments_too_large", "The arguments are larger than allowed.")

    (work_dir / "request.json").write_text(json.dumps({
        "entry": spec.entry, "arguments": arguments, "media": str(media), "storage_root": str(storage_root),
        "code_root": str(spec.code.root if spec.code else _CODE_ROOT),
        "code_files": spec.code.files if spec.code else None, "libraries": _libraries(), "prefixes": [sys.prefix, sys.base_prefix],
        "memory_mb": spec.memory_mb, "file_bytes": spec.max_work_bytes,
        "timeout_s": spec.timeout_s, "start_s": _START_SECONDS, "parent": os.getpid(),
    }), encoding="utf-8")

    # The base interpreter: on Windows, python.exe in a venv only starts a second process.
    python = getattr(sys, "_base_executable", None) or sys.executable
    process = control = None
    try:
        process = subprocess.Popen(  # a fixed argument list, never a shell
            [python, "-I", "-S", "-B", str(_WORKER), str(work_dir)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cwd=work_dir, env=_environment(work_dir), **_ProcessControl.popen_options)
        control = _ProcessControl(process, spec)
        try:
            process.stdin.write(b"1")  # it waits for this, so nothing runs without limits
            process.stdin.close()
        except OSError:
            pass  # it has ended already: reported below as crashed
        latest = started + (total_s if total_s is not None else float("inf"))
        deadline, running = min(started + _START_SECONDS, latest), False
        while process.poll() is None:
            if not running and (work_dir / _STARTED).exists():  # from here on, the tool's own limit counts
                deadline, running = min(time.monotonic() + spec.timeout_s, latest), True
            if time.monotonic() > deadline:
                if not running:
                    return ended(RunStatus.TIMED_OUT, "start_timeout", "The tool did not start in time.")
                if time.monotonic() > latest:
                    return ended(RunStatus.TIMED_OUT, "no_time_left", "The time of the investigation ran out.")
                return ended(RunStatus.TIMED_OUT, "timeout", f"The tool ran longer than {spec.timeout_s:g} seconds.")
            if _folder_too_large(work_dir, spec):
                return ended(RunStatus.FAILED, "output_too_large", "The tool wrote more data than it may.")
            time.sleep(_POLL_SECONDS)
    except OSError as exc:
        logger.error("tool_not_started", extra={"tool_id": spec.tool_id, "error": type(exc).__name__})
        return ended(RunStatus.FAILED, "start_failed", "The tool process could not be started.")
    finally:  # also when this thread is interrupted: no process may stay behind
        if control:
            control.close()
        elif process:
            process.kill()
        if process:
            # No kill() after close(): on Windows that marks a process which is still
            # ending as ended, and this wait would then return too early.
            try:
                process.wait(timeout=_END_SECONDS)
            except subprocess.TimeoutExpired:
                logger.error("tool_not_ended", extra={"tool_id": spec.tool_id})
            if process.stdin:
                process.stdin.close()
            with suppress(OSError):  # only a signal, not a file of the tool
                (work_dir / _STARTED).unlink()

    if _folder_too_large(work_dir, spec):
        return ended(RunStatus.FAILED, "output_too_large", "The tool wrote more data than it may.")
    output, code, message = _read_result(spec, work_dir, storage_root)
    if output is None:
        return ended(RunStatus.FAILED, code, message)
    return ended(RunStatus.SUCCEEDED, output=output)
