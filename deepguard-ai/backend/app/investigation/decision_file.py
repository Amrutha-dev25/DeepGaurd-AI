"""Keeps an accepted decision in one piece if the backend dies while it is recorded.

One reply of the investigator becomes several events, and they are written one after the
other. So the whole decision is first stored beside the trace, in one step. If only some of
its events reached the trace, complete() records the others.

The file is no second source of truth: it can only continue a decision whose beginning fits
the trace, through the same transition rules, and it is deleted when all events are written.
The next step itself, a tool call or the end, is never in it. The investigator is asked again.
"""

import json
import os
from contextlib import suppress
from typing import Annotated, Any

from pydantic import Field, ValidationError

from app.investigation.events import (
    EvidenceAssessed,
    FindingProposed,
    LoopStarted,
    ObjectiveAdded,
    PlannerAnswered,
    PlanSet,
)
from app.investigation.models import CaseId, Record
from app.investigation.storage import SYSTEM, Case
from app.investigation.trace import TraceError, canonical_json, iter_trace

_FILE = "decision.json"

Part = ObjectiveAdded | EvidenceAssessed | PlanSet | FindingProposed


class _Decision(Record):
    case_id: CaseId
    after: Annotated[int, Field(ge=1, strict=True)]  # number of the last event before this decision
    answer: PlannerAnswered
    parts: tuple[Annotated[Part, Field(discriminator="type")], ...]


def record(case: Case, answer: PlannerAnswered, parts: list[Part]) -> None:
    """Record an accepted reply and everything it decided, except for the next step."""
    if not parts:
        case.record(SYSTEM, answer)
        return
    decision = _Decision(case_id=case.case_id, after=case.state.last_seq, answer=answer, parts=tuple(parts))
    path = case.folder / _FILE
    unfinished = path.with_suffix(".tmp")
    with open(unfinished, "wb") as file:
        file.write(canonical_json(decision.model_dump(mode="json")).encode("utf-8"))
        file.flush()
        os.fsync(file.fileno())
    os.replace(unfinished, path)  # from here on, the decision survives
    _write(case, (answer, *parts))


def complete(case: Case) -> None:
    """Record what is missing of a decision that was cut off. Does nothing if there is none.

    Call it after loop_started, so that the time in which the app was off does not count.
    Raises TraceError if the file does not fit the trace: then nobody knows what is missing.
    """
    path = case.folder / _FILE
    if not path.exists():
        return
    try:
        decision = _Decision.model_validate(json.loads(path.read_bytes()))
    except (ValidationError, ValueError, RecursionError) as exc:
        raise TraceError("the stored decision is damaged") from exc
    wanted: tuple[Any, ...] = (decision.answer, *decision.parts)
    # Each restart writes loop_started, also if the backend died while it completed this.
    written = tuple(e.payload for e, _ in iter_trace(case.folder / "trace.jsonl")
                    if e.seq > decision.after and not isinstance(e.payload, LoopStarted))[:len(wanted)]
    if decision.case_id != case.case_id or decision.after > case.state.last_seq or written != wanted[:len(written)]:
        raise TraceError("the stored decision does not fit the trace")
    _write(case, wanted[len(written):], decision.answer)


def _write(case: Case, payloads: tuple[Any, ...], answer: PlannerAnswered | None = None) -> None:
    planner = (answer or payloads[0]).call.planner
    for payload in payloads:
        case.record(SYSTEM if isinstance(payload, PlannerAnswered) else planner, payload)
    with suppress(OSError):  # for example held by a virus scanner. It is complete, so it changes nothing
        (case.folder / _FILE).unlink()
