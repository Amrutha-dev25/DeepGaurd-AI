"""The trace format: one event for each step of an investigation.

`ALLOWED_ACTORS` says who may write each kind of event. Interpretation and planning
belong to the investigator (a model or the rules). Permissions, tool results,
validation and the report belong to code. A model can therefore never approve its
own tool call or validate its own finding.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    Field,
    field_validator,
    model_validator,
)

from app.investigation.models import (
    ActionId,
    ActionStatus,
    Actor,
    ActorKind,
    ArtifactRef,
    CaseId,
    CaseInput,
    Count,
    ErrorInfo,
    Evidence,
    EvidenceLink,
    Finding,
    LoopRun,
    ModelCall,
    Objective,
    Plan,
    PlannerCall,
    Record,
    Report,
    Sha256,
    Stop,
    Text,
    ToolCall,
    ToolRef,
    Validation,
)

SCHEMA = "deepguard.trace/1"


def _not_code(actor: Actor) -> Actor:
    if actor.kind is ActorKind.CODE:
        raise ValueError("the controller must be a model or the rules")
    return actor


Investigator = Annotated[Actor, AfterValidator(_not_code)]


class CaseOpened(Record):
    type: Literal["case_opened"] = "case_opened"
    input: CaseInput
    controller: Investigator


class ControlChanged(Record):
    """Another investigator takes over, for example the rules when the model fails."""

    type: Literal["control_changed"] = "control_changed"
    controller: Investigator
    reason: Text


class ModelCalled(Record):
    type: Literal["model_called"] = "model_called"
    call: ModelCall


class LoopStarted(Record):
    """Also written each time a case is continued after a crash or restart."""

    type: Literal["loop_started"] = "loop_started"
    run: LoopRun


class PlannerAnswered(Record):
    """Written before the decisions that follow from it, and also if the answer was refused."""

    type: Literal["planner_answered"] = "planner_answered"
    call: PlannerCall


class ObjectiveAdded(Record):
    type: Literal["objective_added"] = "objective_added"
    objective: Objective


class PlanSet(Record):
    type: Literal["plan_set"] = "plan_set"
    plan: Plan


class ToolRequested(Record):
    type: Literal["tool_requested"] = "tool_requested"
    call: ToolCall


class ToolAccepted(Record):
    """The gate allowed the call. Records exactly which version of the tool runs."""

    type: Literal["tool_accepted"] = "tool_accepted"
    action_id: ActionId
    tool: ToolRef


class ToolRefused(Record):
    type: Literal["tool_refused"] = "tool_refused"
    action_id: ActionId
    error: ErrorInfo


class ToolFinished(Record):
    type: Literal["tool_finished"] = "tool_finished"
    action_id: ActionId
    status: Literal[
        ActionStatus.SUCCEEDED, ActionStatus.FAILED, ActionStatus.TIMED_OUT, ActionStatus.INTERRUPTED
    ]
    evidence: tuple[Evidence, ...] = ()
    artifacts: tuple[ArtifactRef, ...] = ()
    error: ErrorInfo | None = None
    attempts: Annotated[int, Field(ge=1, strict=True)] = 1
    duration_ms: Count

    @model_validator(mode="after")
    def _error_exactly_when_not_successful(self) -> "ToolFinished":
        succeeded = self.status is ActionStatus.SUCCEEDED
        if succeeded == (self.error is not None):
            raise ValueError("a result needs an error if, and only if, the tool did not succeed")
        if not succeeded and (self.evidence or self.artifacts):
            raise ValueError("a tool that did not succeed cannot provide evidence")
        return self


class EvidenceAssessed(Record):
    type: Literal["evidence_assessed"] = "evidence_assessed"
    link: EvidenceLink


class FindingProposed(Record):
    type: Literal["finding_proposed"] = "finding_proposed"
    finding: Finding


class InvestigationStopped(Record):
    type: Literal["investigation_stopped"] = "investigation_stopped"
    stop: Stop


class FindingValidated(Record):
    type: Literal["finding_validated"] = "finding_validated"
    validation: Validation


class ReportCompleted(Record):
    type: Literal["report_completed"] = "report_completed"
    report: Report


class CaseFailed(Record):
    type: Literal["case_failed"] = "case_failed"
    error: ErrorInfo


Payload = Annotated[
    CaseOpened | ControlChanged | ModelCalled | LoopStarted | PlannerAnswered | ObjectiveAdded | PlanSet | ToolRequested | ToolAccepted
    | ToolRefused | ToolFinished | EvidenceAssessed | FindingProposed | InvestigationStopped
    | FindingValidated | ReportCompleted | CaseFailed,
    Field(discriminator="type"),
]

_INVESTIGATOR = frozenset({ActorKind.MODEL, ActorKind.RULES})
_CODE = frozenset({ActorKind.CODE})

ALLOWED_ACTORS: dict[type[Record], frozenset[ActorKind]] = {
    CaseOpened: _CODE,
    ControlChanged: _CODE,
    ModelCalled: _CODE,
    LoopStarted: _CODE,
    PlannerAnswered: _CODE,
    ObjectiveAdded: _INVESTIGATOR,
    PlanSet: _INVESTIGATOR,
    ToolRequested: _INVESTIGATOR,
    ToolAccepted: _CODE,
    ToolRefused: _CODE,
    ToolFinished: _CODE,
    EvidenceAssessed: _INVESTIGATOR,
    FindingProposed: _INVESTIGATOR,
    InvestigationStopped: _INVESTIGATOR | _CODE,  # which reasons: see transitions.py
    FindingValidated: _CODE,
    ReportCompleted: _CODE,
    CaseFailed: _CODE,
}


class TraceEvent(Record):
    """One line of a trace. `seq` gives the order: clocks can jump, so `at` does not."""

    schema_id: Literal["deepguard.trace/1"] = SCHEMA
    case_id: CaseId
    seq: Annotated[int, Field(ge=1, strict=True)]
    at: AwareDatetime
    actor: Actor
    payload: Payload
    previous_hash: Sha256 | None

    @field_validator("at")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)
