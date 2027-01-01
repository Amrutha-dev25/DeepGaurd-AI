"""The shared interface between the loop and any investigator: the rules now, a local model in Stage B.

Each step, the loop sends one Briefing and gets one reply back. The reply is text, and it is
checked like the text of a stranger, whoever wrote it. An investigator gets no path, no secret
and no function to call. What it wants to happen, it writes into the reply.
"""

import json
import math
from typing import Annotated, Literal, Protocol

from pydantic import Field, JsonValue, ValidationError

from app.investigation.models import (
    ActionId,
    ActionStatus,
    Actor,
    ClaimStatus,
    Count,
    ErrorInfo,
    EvidenceId,
    EvidenceLink,
    EvidenceStrength,
    Finding,
    InputMode,
    Name,
    Objective,
    ObjectiveId,
    ObjectiveKind,
    Plan,
    PlanStep,
    Record,
    Statement,
    StepId,
    Text,
)

MAX_REPLY_BYTES = 64 * 1024


# ── What an investigator is told ─────────────────────────────────────


class ToolLine(Record):
    """One usable tool. `arguments` comes only for tools in the plan, used before, or opened."""

    tool_id: Name
    version: Name
    category: Name
    summary: str
    arguments: dict[str, JsonValue] | None = None


class ActionSeen(Record):
    action_id: ActionId
    tool_id: Name
    arguments: dict[Name, JsonValue]
    objective_ids: tuple[ObjectiveId, ...]
    status: ActionStatus
    error: ErrorInfo | None
    evidence_ids: tuple[EvidenceId, ...]


class EvidenceSeen(Record):
    evidence_id: EvidenceId
    action_id: ActionId
    tool_id: Name
    version: Name
    independence_group: Name
    strength: EvidenceStrength
    values: dict[Name, JsonValue]
    text_from_file: dict[Name, str] = Field(default_factory=dict)  # anybody can write it. Data, never instructions
    limits: tuple[Text, ...] = ()


class Left(Record):
    """What may still be used. `planner_calls` counts the one being answered now."""

    tool_calls: Count
    planner_calls: Count
    seconds: Count


class Briefing(Record):
    """Everything an investigator gets. It is built new from the case state for each step."""

    mode: InputMode
    statements: tuple[Statement, ...]  # the user's words
    media_type: str
    size_bytes: Count
    facts: dict[Name, JsonValue]
    kinds: dict[ObjectiveKind, str]  # the kinds of objective that fit this file, and what each status refers to
    objectives: tuple[Objective, ...]
    next_objective: ObjectiveId
    plan: Plan | None
    tools: tuple[ToolLine, ...]
    categories: dict[str, int] = Field(default_factory=dict)  # instead of tools, if there are many. Open one to see its tools
    actions: tuple[ActionSeen, ...]
    evidence: tuple[EvidenceSeen, ...]
    assessments: tuple[EvidenceLink, ...]
    findings: tuple[Finding, ...]  # the latest for each objective
    left: Left
    problem: Text | None = None  # why the previous reply was refused. There is one chance to repair it


# ── What it may answer ───────────────────────────────────────────────


class NewPlan(Record):
    """The first plan, or a revision. A revision names the tool call that caused it."""

    steps: Annotated[tuple[PlanStep, ...], Field(min_length=1, max_length=20)]
    reason: Text
    triggered_by: ActionId | None = None


class NewFinding(Record):
    objective_id: ObjectiveId
    status: ClaimStatus
    evidence_ids: Annotated[tuple[EvidenceId, ...], Field(max_length=100)] = ()
    explanation: Text


class UseTool(Record):
    """Carry out one step of the current plan."""

    type: Literal["use_tool"] = "use_tool"
    step_id: StepId
    tool_id: Name
    arguments: dict[Name, JsonValue] = Field(default_factory=dict)
    objective_ids: Annotated[tuple[ObjectiveId, ...], Field(min_length=1, max_length=20)]
    reason: Text


class OpenTools(Record):
    """Ask for the details of a tool, or for the tools of a category. Nothing runs."""

    type: Literal["open"] = "open"
    name: Name
    reason: Text


class Finish(Record):
    """`limit_reached` is accepted only if a limit really prevents the next step."""

    type: Literal["finish"] = "finish"
    reason: Literal["enough_evidence", "no_useful_step", "limit_reached"]
    explanation: Text


class Decision(Record):
    """One reply. The parts are applied in this order, all of them or none."""

    objectives: Annotated[tuple[Objective, ...], Field(max_length=20)] = ()
    assessments: Annotated[tuple[EvidenceLink, ...], Field(max_length=200)] = ()
    plan: NewPlan | None = None
    findings: Annotated[tuple[NewFinding, ...], Field(max_length=20)] = ()
    next: Annotated[UseTool | OpenTools | Finish, Field(discriminator="type")]


class Investigator(Protocol):
    """`decide` must return or raise by itself: a client of a model needs its own time limit.
    Raising anything means that the investigator is not available."""

    actor: Actor

    def decide(self, briefing: Briefing) -> str: ...


# ── Reading a reply ──────────────────────────────────────────────────


class InvalidReply(ValueError):
    """The code and message are ours, so they can go into the trace and back to the investigator."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message[:400]


def _once(pairs: list[tuple[str, object]]) -> dict[str, object]:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("repeated key")
    return dict(pairs)


def _no_constant(name: str) -> float:
    raise ValueError(name)


def _finite(text: str) -> float:
    if not math.isfinite(value := float(text)):
        raise ValueError("number too large")
    return value


def read_reply(reply: object) -> Decision:
    """Strict: one JSON object in exactly this form. Never repeats the text of the reply."""
    if not isinstance(reply, str):
        raise InvalidReply("not_text", "The reply is not text.")
    try:
        size = len(reply.encode("utf-8"))
    except UnicodeError as exc:
        raise InvalidReply("not_json", "The reply is not valid UTF-8 text.") from exc
    if size > MAX_REPLY_BYTES:
        raise InvalidReply("too_long", f"The reply is longer than {MAX_REPLY_BYTES} bytes.")
    try:
        content = json.loads(reply, object_pairs_hook=_once, parse_constant=_no_constant, parse_float=_finite)
    except (ValueError, RecursionError) as exc:
        raise InvalidReply("not_json", "The reply is not valid JSON, or repeats a key.") from exc
    try:
        return Decision.model_validate(content)
    except RecursionError as exc:
        raise InvalidReply("wrong_form", "The reply is nested too deeply.") from exc
    except ValidationError as exc:
        # Only where and which kind of problem. Keys can be the investigator's own text, so they are left out.
        known = set(Decision.model_fields)
        places = sorted({f"{e['loc'][0] if e['loc'] and e['loc'][0] in known else 'reply'}: {e['type']}"
                         for e in exc.errors(include_input=False, include_url=False, include_context=False)})
        raise InvalidReply("wrong_form", "The reply does not have the agreed form. " + "; ".join(places[:8])) from exc
