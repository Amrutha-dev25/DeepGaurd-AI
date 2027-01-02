"""Operational logs: one JSON object a line, and only what is named here.

    logger = logging.getLogger(__name__)
    logger.warning("tool_failed", extra={"tool_id": spec.tool_id, "code": code})

The rule is an allowlist, not a search for secrets. A line holds the name of an event, and fields
from FIELDS whose value has the expected form. Everything else is dropped: free text, arguments,
messages of exceptions, and whatever other libraries have to say. So a claim, a prompt, a key or
a path has no way into a log, also if somebody passes one by mistake. docs/LOGGING.md says more.

Writing happens in threads of its own, behind small queues. If a disk is full or a console is
frozen, lines are lost and counted. The caller never waits for it and never sees an error.

This is not the evidence trace of a case, and not the audit chain of /api/analyze.
"""

import atexit
import hashlib
import json
import logging
import math
import os
import queue
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES = 4  # the current one and three older ones
MAX_LINE_BYTES = 4096
QUEUE_LINES = 1000
LINES_A_MINUTE = 300  # of one event. The others are counted
RETRY_SECONDS = 5  # after the log file could not be written or replaced

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "logs"

# ── What a line may hold ─────────────────────────────────────────────


def _matches(pattern: str) -> Callable[[Any], bool]:
    form = re.compile(pattern)
    return lambda value: isinstance(value, str) and form.fullmatch(value) is not None


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and abs(value) < 1e15


def _name(pattern: str) -> Callable[[Any], bool]:
    """A name from code. Keys and tokens can look like one, but they are full of digits."""
    form = _matches(pattern)
    return lambda value: form(value) and sum(c.isdigit() for c in value) <= 4


_code = _name(r"[a-z][a-z0-9_.]{0,59}")
_model = _matches(r"(groq|nvidia_nim|gemini)[A-Za-z0-9._/-]{0,100}")
_type_name = _name(r"[A-Za-z_][A-Za-z0-9_.]{0,99}")

FIELDS: dict[str, Callable[[Any], bool]] = {
    # which
    "case": _matches(r"[0-9a-f]{12}"),  # from case_ref(), never the ID itself
    "request": _matches(r"[0-9a-f]{12}"),
    "reference": _matches(r"[0-9a-f]{12}"),  # the one that the user was shown
    # what
    "code": _code, "state": _code, "stop_reason": _code, "tool_id": _code, "check": _code, "stage": _code, "agent": _code,
    "service": _code, "mode": _code,
    "model": lambda value: _code(value) or _model(value),
    "error": _type_name,  # the type of an exception
    "setting": _matches(r"[A-Z][A-Z0-9_]{0,59}"),
    "method": {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}.__contains__,
    "route": _matches(r"(/[a-z0-9_{}-]{0,40}){1,8}"),  # the pattern of the route, never the address
    # how much
    "status": _number, "duration_ms": _number, "count": _number, "limit": _number, "attempt": _number,
    "usable": lambda value: isinstance(value, bool), "degraded": lambda value: isinstance(value, bool),
}

_CASE_ID = re.compile(r"case-[0-9a-f]{32}", re.IGNORECASE)
_LOGGER_NAME = re.compile(r"[A-Za-z_][\w.-]{0,79}", re.ASCII)
_FUNCTION = re.compile(r"[\w<>]{1,80}", re.ASCII)
# Lines of the web server that say that it runs. Their text is fixed, apart from address and process number.
_SERVER = re.compile(
    r"(Started server process \[\d+\]|Waiting for application startup\.|Application startup complete\."
    r"|Uvicorn running on https?://[\w.:\[\]-]{1,80} \(Press CTRL\+C to quit\)|Shutting down|Waiting for application shutdown\."
    r"|Application shutdown complete\.|Finished server process \[\d+\])", re.ASCII)

_context: ContextVar[dict[str, str]] = ContextVar("log_context", default={})  # noqa: B039  never changed in place


def case_ref(case_id: str) -> str:
    """Names a case in a log. Whoever has the ID can compute it, but it does not open the case."""
    return hashlib.sha256(f"deepguard-log:{case_id}".encode("utf-8", "surrogatepass")).hexdigest()[:12]


@contextmanager
def context(**fields: str) -> Iterator[None]:
    """Adds these fields to every line written inside, also in threads that inherit the context."""
    token = _context.set(_context.get() | fields)
    try:
        yield
    finally:
        _context.reset(token)


def _allowed(name: str, value: Any) -> bool:
    try:
        return FIELDS[name](value) and not (isinstance(value, str) and _CASE_ID.search(value))
    except Exception:  # an odd object, for example one that cannot be hashed or compared
        return False


def _where(error: BaseException) -> list[str]:
    """Module, function and line of the last steps in our code, and of the place that raised."""
    steps, trace = [], error.__traceback__
    while trace:
        module, function = str(trace.tb_frame.f_globals.get("__name__", "")), trace.tb_frame.f_code.co_name
        if _LOGGER_NAME.fullmatch(module) and _FUNCTION.fullmatch(function) and (module.startswith("app.") or not trace.tb_next):
            steps.append(f"{module}:{function}:{trace.tb_lineno}")
        trace = trace.tb_next
    return steps[-6:]


def _exception(error: BaseException) -> list[dict[str, Any]]:
    """Types and places. Never the message: it can hold a path, a key or the user's words."""
    found: list[dict[str, Any]] = []
    while error and len(found) < 3:
        kind = f"{type(error).__module__}.{type(error).__qualname__}".removeprefix("builtins.")
        found.append({"type": kind if _type_name(kind) else "unknown", "at": _where(error)})
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    return found


def to_line(record: logging.LogRecord) -> str:
    """The whole line for one record, in ASCII, so that no text can break it or start another one."""
    name = record.name if _LOGGER_NAME.fullmatch(record.name) else "unknown"
    line: dict[str, Any] = {"time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
                            "level": logging.getLevelName(record.levelno) if record.levelno in _LEVELS else "OTHER", "logger": name}
    if name.startswith("app."):
        # Anything but a fixed name is a mistake in our code. The place helps to find it.
        good = _code(record.msg) and not record.args
        line["event"] = record.msg if good else "message_withheld"
        if not good:
            line["line"] = record.lineno
        given = _context.get() | {k: v for k, v in record.__dict__.items() if k not in _STANDARD}
        line |= {k: v for k, v in given.items() if k in FIELDS and _allowed(k, v)}
        if dropped := sum(not (k in FIELDS and _allowed(k, v)) for k, v in given.items()):
            line["dropped"] = dropped
    elif name == "uvicorn.error" and not record.exc_info and _SERVER.fullmatch(text := record.getMessage()):
        line |= {"event": "server", "message": text}
    else:
        line |= {"event": "library_message", "line": record.lineno} | {
            k: v for k, v in _context.get().items() if _allowed(k, v)}
    error = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
    if error is not None:
        line["exception"] = _exception(error)
    text = json.dumps(line, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    if len(text) > MAX_LINE_BYTES:
        text = json.dumps({k: line[k] for k in ("time", "level", "logger", "event")} | {"too_long": True})
    return text


_LEVELS = {logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR, logging.CRITICAL}
_STANDARD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime", "color_message", "taskName"}

# ── Where lines go ───────────────────────────────────────────────────


class _Sink:
    """A queue and a thread in front of something that may be slow, full or broken."""

    def __init__(self, write: Callable[[bytes], None], name: str) -> None:
        self._write = write
        self._lines: queue.Queue[str | None] = queue.Queue(QUEUE_LINES)
        self._lost, self._lock = 0, threading.Lock()
        threading.Thread(target=self._run, name=name, daemon=True).start()

    def put(self, line: str) -> None:
        try:
            self._lines.put_nowait(line)
        except queue.Full:
            self.lose(1)

    def lose(self, count: int) -> None:
        with self._lock:
            self._lost += count

    def _run(self) -> None:
        while True:
            line = self._lines.get()
            if line is None:
                self._lines.task_done()
                return
            with self._lock:
                lost, self._lost = self._lost, 0
            try:
                text = f"{_note('log_lines_lost', lost)}\n{line}\n" if lost else f"{line}\n"
                self._write(text.encode("ascii"))
            except Exception:  # there is nowhere to report it. The number is written when it works again
                self.lose(lost + 1)
            finally:
                self._lines.task_done()

    def flush(self, seconds: float) -> bool:
        """Wait until everything so far was tried. False if that takes too long."""
        end = time.monotonic() + seconds
        while self._lines.unfinished_tasks:
            if time.monotonic() > end:
                return False
            time.sleep(0.005)
        return True

    def end(self, seconds: float) -> bool:
        """Write the rest and end the thread. False if it is still busy."""
        if not self.flush(seconds):
            return False
        self._lines.put_nowait(None)
        return True


def _note(event: str, count: int, **fields: str) -> str:
    return json.dumps({"time": datetime.now(UTC).isoformat(timespec="milliseconds"), "level": "WARNING",
                       "logger": "app.core.logs", "event": event, "count": count, **fields}, separators=(",", ":"))


def _write_console(data: bytes) -> None:
    if sys.stdout is not None:  # there is none in a program without a window
        sys.stdout.write(data.decode("ascii"))
        sys.stdout.flush()


class LogFileInUse(RuntimeError):
    pass


class LogFile:
    """app.jsonl and the older app-<time>.jsonl files: at most MAX_FILES of MAX_FILE_BYTES.

    A full file is renamed first. Only then the oldest is deleted, and only then a new file is
    begun, so there are never more than MAX_FILES. On Windows both steps fail while another
    program has the file open. Then nothing is deleted and nothing is written until it works:
    a log must not grow without limit, and must not lose older lines for nothing.
    """

    _OLD = re.compile(r"app-\d{8}T\d{12}Z\.jsonl")
    _OLD_NAME = "app-%Y%m%dT%H%M%S%fZ.jsonl"

    def __init__(self, folder: Path) -> None:
        self.path = folder / "app.jsonl"
        folder.mkdir(parents=True, exist_ok=True)
        self._lock = open(folder / "app.lock", "ab")
        try:
            self._lock.seek(0)
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(self._lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._lock.close()
            raise LogFileInUse from exc
        self._file, self._size, self._try_again = None, 0, 0.0

    def write(self, data: bytes) -> None:
        """Raises OSError if it did not work. A part of a line never stays."""
        if time.monotonic() < self._try_again:
            raise OSError("the log file is paused")
        try:
            if self._file is None:
                self._open()
            if self._size and self._size + len(data) > MAX_FILE_BYTES:
                self._start_new_file()
            if self._file.write(data) != len(data):
                raise OSError("only a part was written")
            self._size += len(data)
        except (OSError, ValueError):
            self._try_again = time.monotonic() + RETRY_SECONDS
            if self._file:
                with suppress(OSError, ValueError):
                    self._file.truncate(self._size)
                with suppress(OSError):
                    self._file.close()
                self._file = None
            raise

    def _older(self) -> list[Path]:
        return sorted(p for p in self.path.parent.iterdir() if self._OLD.fullmatch(p.name))

    def _open(self) -> None:
        """Open app.jsonl, after the files beyond the limit are gone. Without room there is no new file."""
        older = self._older()
        for path in older[:max(0, len(older) - (MAX_FILES - 1))]:
            path.unlink()
        self._file = open(self.path, "ab", buffering=0)
        self._size = self.path.stat().st_size

    def _start_new_file(self) -> None:
        self._file.close()
        self._file = None
        moment = datetime.now(UTC)
        if older := self._older():  # the name gives the order, also if the clock was set back or stands still
            with suppress(ValueError, OverflowError):  # a file with an impossible date is not from here
                last = datetime.strptime(older[-1].name, self._OLD_NAME).replace(tzinfo=UTC)
                moment = max(moment, last + timedelta(microseconds=1))
        os.replace(self.path, self.path.with_name(f"{moment:{self._OLD_NAME}}"))
        self._open()

    def close(self) -> None:
        if self._file:
            self._file.close()
            self._file = None
        self._lock.close()


class SafeHandler(logging.Handler):
    """Turns records into lines at once, in the thread of the caller, so that only safe text is ever kept."""

    def __init__(self) -> None:
        super().__init__()
        self.sinks: dict[str, _Sink] = {}
        self._minute, self._seen, self._count_lock = 0, {}, threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = to_line(record)
            notes, wanted = self._limit(record)
            for sink in list(self.sinks.values()):
                for note in notes:
                    sink.put(note)
                if wanted:
                    sink.put(line)
        except Exception:  # never into the investigation, and never printed: Python would show the arguments
            for sink in list(self.sinks.values()):
                sink.lose(1)

    def _limit(self, record: logging.LogRecord) -> tuple[list[str], bool]:
        key = record.msg if record.name.startswith("app.") and _code(record.msg) else "library_message"
        with self._count_lock:
            minute, notes = int(time.monotonic() // 60), []
            if minute != self._minute:
                notes = [_note("lines_left_out", n - LINES_A_MINUTE, code=k) for k, n in self._seen.items() if n > LINES_A_MINUTE]
                self._minute, self._seen = minute, {}
            self._seen[key] = self._seen.get(key, 0) + 1
            return notes, self._seen[key] <= LINES_A_MINUTE

    def handleError(self, record: logging.LogRecord) -> None:
        pass


_handler: SafeHandler | None = None


def install(level: str) -> None:
    """Make this the only way for log records of the app and of every library to get out."""
    global _handler
    if _handler is None:
        _handler = SafeHandler()
        _handler.sinks["console"] = _Sink(_write_console, "log-console")
        atexit.register(flush, 1.0)
    root = logging.getLogger()
    for handler in list(root.handlers):
        if type(handler) is logging.StreamHandler or isinstance(handler, SafeHandler):
            root.removeHandler(handler)
    root.addHandler(_handler)
    root.setLevel(logging.WARNING)
    chosen = logging.getLevelName(level.strip().upper())
    logging.getLogger("app").setLevel(chosen if chosen in _LEVELS else logging.INFO)
    for name, logger in list(root.manager.loggerDict.items()):
        if isinstance(logger, logging.Logger) and not f"{name}.".startswith("app."):
            logger.handlers.clear()  # some libraries bring their own, which print whole texts
            logger.propagate = True
    access = logging.getLogger("uvicorn.access")  # prints addresses, and so case IDs. See api/request_log.py
    access.handlers.clear()
    access.propagate = False
    logging.captureWarnings(True)


@contextmanager
def log_file(folder: Path) -> Iterator[bool]:
    """Write to a file as well, while the app runs. False if that is not possible: the console still works."""
    try:
        file = LogFile(folder)
    except LogFileInUse:
        logger.warning("log_file_not_used", extra={"code": "in_use"})
        yield False
        return
    except OSError as exc:
        logger.warning("log_file_not_used", extra={"code": "not_writable", "error": type(exc).__name__})
        yield False
        return
    sink = _Sink(file.write, "log-file")
    if _handler:
        _handler.sinks["file"] = sink
    try:
        yield True
    finally:
        if _handler:
            _handler.sinks.pop("file", None)
        if sink.end(2.0):  # otherwise the thread still uses it. The process is about to end
            file.close()


def flush(seconds: float = 1.0) -> bool:
    """Wait for the lines that are on their way. False if something is too slow."""
    done = [sink.flush(seconds) for sink in list(_handler.sinks.values())] if _handler else []
    return all(done)


logger = logging.getLogger(__name__)
