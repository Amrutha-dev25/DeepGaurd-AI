"""Writes, checks and replays traces.

A trace is a JSON Lines file with one event a line. Each line carries the hash of
its own content and of the line before it. Replaying reads the events and applies
the transition rules: no tool runs and no model is called.
"""

import hashlib
import json
import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.investigation.events import SCHEMA, CaseOpened, Payload, TraceEvent
from app.investigation.models import Actor, InvestigationState
from app.investigation.transitions import TransitionError, apply_event

# Large outputs belong in files that the trace names by hash.
MAX_LINE_BYTES = 256 * 1024


class TraceError(ValueError):
    """The trace is damaged, was changed, or cannot be read by this version."""


class UnfinishedLine(TraceError):
    """Only the last line is incomplete. Everything before it was checked."""


def canonical_json(value: Any) -> str:
    """One exact text for each value, so equal content always has an equal hash."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _hash(content: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(content).encode("utf-8")).hexdigest()


def encode_event(event: TraceEvent) -> tuple[bytes, str]:
    """The line for one event, and its hash."""
    content = event.model_dump(mode="json")
    digest = _hash(content)
    line = canonical_json({**content, "hash": digest}).encode("utf-8")
    if len(line) > MAX_LINE_BYTES:
        raise TraceError(f"the event is larger than {MAX_LINE_BYTES} bytes")
    return line, digest


def decode_event(line: bytes) -> tuple[TraceEvent, str]:
    """Read one line and check its own hash.

    The hash is checked against the text as written, before defaults are filled in,
    so traces stay valid when a later version adds an optional field.
    """
    try:
        content = json.loads(line.decode("utf-8"))
        unchanged = isinstance(content, dict) and canonical_json(content).encode("utf-8") == line
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise TraceError("not valid JSON") from exc
    if not unchanged:
        raise TraceError("not in the exact form in which traces are written")
    if content.get("schema_id") != SCHEMA:
        raise TraceError(f"unsupported trace format {str(content.get('schema_id'))[:40]!r}; this version reads {SCHEMA}")
    digest = content.pop("hash", None)
    if digest != _hash(content):
        raise TraceError("the content does not match its hash")
    try:
        return TraceEvent.model_validate(content), digest
    except ValidationError as exc:
        # Locations only: the values can contain text from the file.
        where = ", ".join(sorted({".".join(map(str, e["loc"])) for e in exc.errors()}))
        raise TraceError(f"invalid event fields: {where}") from exc


def iter_trace(path: Path) -> Iterator[tuple[TraceEvent, str]]:
    """Yield checked events and their hashes. Raises TraceError with the line number."""
    data = path.read_bytes()
    if not data:
        raise TraceError("the trace is empty")
    *lines, tail = data.split(b"\n")
    previous: str | None = None
    for number, line in enumerate(lines, start=1):
        try:
            event, digest = decode_event(line)
            if event.previous_hash != previous:
                raise TraceError("the link to the previous event is broken")
        except TraceError as exc:
            raise TraceError(f"line {number}: {exc}") from exc
        previous = digest
        yield event, digest
    if tail:
        raise UnfinishedLine(f"line {len(lines) + 1}: incomplete, the app probably stopped while writing it")


def drop_unfinished_line(path: Path) -> int:
    """Remove a last line that the app did not finish writing. Returns the number of bytes.

    Such a line never counted: state moves on only after a whole line is on disk. Everything
    before it must be intact, or nothing is changed.
    """
    data = path.read_bytes()
    tail = len(data) - (data.rfind(b"\n") + 1)
    if not tail or tail == len(data):
        return 0
    try:
        for _ in iter_trace(path):
            pass
    except UnfinishedLine:  # the only problem
        with open(path, "r+b") as file:
            file.truncate(len(data) - tail)
            file.flush()
            os.fsync(file.fileno())
        return tail
    return 0


def _apply(state: InvestigationState | None, event: TraceEvent) -> InvestigationState:
    try:
        return apply_event(state, event)
    except TransitionError as exc:
        raise TraceError(f"event {event.seq}: {exc}") from exc


def replay_steps(path: Path) -> Iterator[tuple[TraceEvent, InvestigationState]]:
    """Each event of a trace, with the state it led to."""
    state: InvestigationState | None = None
    for event, _ in iter_trace(path):
        state = _apply(state, event)
        yield event, state


def replay(path: Path, expected_head: str | None = None) -> InvestigationState:
    """Check a whole trace and rebuild its final state.

    Lines cut from the end leave a valid but unfinished trace: `phase` then is not
    "completed" or "failed". Pass the last known hash as `expected_head` to detect it
    directly. Someone who can rewrite the whole file can also recompute every hash,
    so only a head kept somewhere else protects against that.
    """
    state: InvestigationState | None = None
    head: str | None = None
    for event, digest in iter_trace(path):
        state, head = _apply(state, event), digest
    if state is None:
        raise TraceError("the trace has no complete event")
    if expected_head is not None and head != expected_head:
        raise TraceError("the trace does not end with the expected event")
    return state


def state_hash(state: InvestigationState) -> str:
    """Equal hashes mean equal states."""
    return _hash(state.model_dump(mode="json"))


class TraceRecorder:
    """Appends events to a new trace file and keeps the current state.

    An event is written only if the transition rules allow it, and the state moves
    on only after the event is on disk. One recorder belongs to one case and one
    thread. A new trace never replaces an existing file: use resume() to continue one.
    """

    def __init__(
        self, path: Path, case_id: str, opened: CaseOpened, actor: Actor,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._case_id = case_id
        self._clock = clock
        self._state: InvestigationState | None = None
        self._head: str | None = None
        self._broken = False
        first = self._prepare(actor, opened)  # an invalid case must not leave a file behind
        self._file = open(path, "xb")
        self._commit(*first)

    @classmethod
    def resume(cls, path: Path, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> "TraceRecorder":
        """Check an existing trace completely, then continue it."""
        state: InvestigationState | None = None
        head: str | None = None
        for event, digest in iter_trace(path):
            state, head = _apply(state, event), digest
        if state is None:
            raise TraceError("the trace has no complete event")
        recorder = cls.__new__(cls)
        recorder._case_id, recorder._clock = state.case_id, clock
        recorder._state, recorder._head, recorder._broken = state, head, False
        recorder._file = open(path, "ab")
        return recorder

    @property
    def state(self) -> InvestigationState:
        assert self._state is not None
        return self._state

    @property
    def head(self) -> str:
        """Hash of the last event. Keep a copy elsewhere to detect a shortened trace."""
        assert self._head is not None
        return self._head

    def record(self, actor: Actor, payload: Payload) -> InvestigationState:
        if self._broken or self._file.closed:
            raise TraceError("this trace can no longer be written")
        self._commit(*self._prepare(actor, payload))
        return self.state

    def _prepare(self, actor: Actor, payload: Payload) -> tuple[bytes, str, InvestigationState]:
        event = TraceEvent(
            case_id=self._case_id, seq=self._state.last_seq + 1 if self._state else 1, at=self._clock(),
            actor=actor, payload=payload, previous_hash=self._head)
        line, digest = encode_event(event)
        # State comes from the written form, exactly as in a replay. It also shares no
        # dictionary with the caller, who could otherwise change it afterwards.
        event, _ = decode_event(line)
        return line, digest, apply_event(self._state, event)

    def _commit(self, line: bytes, digest: str, state: InvestigationState) -> None:
        try:
            self._file.write(line + b"\n")
            self._file.flush()
            os.fsync(self._file.fileno())
        except OSError:
            self._broken = True  # the last line may be incomplete, so nothing may follow it
            raise
        self._state, self._head = state, digest

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> "TraceRecorder":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
