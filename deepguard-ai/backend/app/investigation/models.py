"""Typed records of an investigation.

Every record is frozen and refuses unknown fields. Tool names, evidence types and
arguments are open strings and JSON values, so new tools need no change here.
Statuses, actors and phases are closed lists, because the rules depend on them.
"""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


def _not_blank(text: str) -> str:
    if not text.strip():
        raise ValueError("must not be blank")
    return text


Text = Annotated[str, Field(max_length=400), AfterValidator(_not_blank)]
Statement = Annotated[str, Field(max_length=2000), AfterValidator(_not_blank)]
Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]{0,99}$")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Count = Annotated[int, Field(ge=0, strict=True)]

CaseId = Annotated[str, Field(pattern=r"^case-[0-9a-f]{32}$")]
ObjectiveId = Annotated[str, Field(pattern=r"^obj-[1-9]\d*$")]
StepId = Annotated[str, Field(pattern=r"^step-[1-9]\d*$")]
ActionId = Annotated[str, Field(pattern=r"^act-[1-9]\d*$")]
EvidenceId = Annotated[str, Field(pattern=r"^ev-[1-9]\d*$")]
FindingId = Annotated[str, Field(pattern=r"^find-[1-9]\d*$")]


# ── Who decided ──────────────────────────────────────────────────────


class ActorKind(StrEnum):
    MODEL = "model"  # a language model's decision
    RULES = "rules"  # the rule-based investigator's decision
    CODE = "code"  # the system itself: gate, tools, limits, validator


class Actor(Record):
    """Name and version are required: "a model" is not enough to repeat a result."""

    kind: ActorKind
    name: Name
    version: Name


# ── What was submitted ───────────────────────────────────────────────


class InputMode(StrEnum):
    MEDIA_ONLY = "media_only"
    CLAIM = "claim"
    CLAIMS = "claims"
    QUESTION = "question"


class Media(Record):
    """The file, without its path or its name. `facts` holds what intake measured."""

    media_id: Name
    sha256: Sha256
    media_type: Annotated[str, Field(pattern=r"^(image|video)/[a-z0-9.+-]+$")]
    size_bytes: Count
    facts: dict[Name, JsonValue] = {}


class CaseInput(Record):
    """`mode` describes what the user sent. One claim can still become several objectives."""

    mode: InputMode
    media: Media
    statements: tuple[Statement, ...] = ()

    @model_validator(mode="after")
    def _statements_match_mode(self) -> "CaseInput":
        n = len(self.statements)
        ok = {InputMode.MEDIA_ONLY: n == 0, InputMode.CLAIM: n == 1, InputMode.CLAIMS: n >= 2, InputMode.QUESTION: n == 1}
        if not ok[self.mode]:
            raise ValueError(f"mode '{self.mode}' does not fit {n} statement(s)")
        return self


# ── Objectives and plan ──────────────────────────────────────────────


class ObjectiveKind(StrEnum):
    METADATA_CONSISTENCY = "metadata_consistency"
    EDITING_SOFTWARE = "editing_software"
    FILE_STRUCTURE = "file_structure"
    RESAVING = "resaving"
    LOCAL_DUPLICATION = "local_duplication"
    VIDEO_CONTINUITY = "video_continuity"
    PROVENANCE_MARK = "provenance_mark"
    MEASURABLE_PROPERTY = "measurable_property"
    OUTSIDE_CONTEXT = "outside_context"
    OTHER = "other"


class FromStatement(Record):
    type: Literal["statement"] = "statement"
    index: Count
    quote: Statement  # the user's exact words


class FromFact(Record):
    type: Literal["fact"] = "fact"
    fact: Name  # a key of Media.facts


class FromEvidence(Record):
    type: Literal["evidence"] = "evidence"
    evidence_id: EvidenceId


class Comparison(StrEnum):
    EQUALS = "equals"
    AT_LEAST = "at_least"
    AT_MOST = "at_most"


class PropertyCheck(Record):
    """A comparison that code can run on evidence, such as frame_count equals 900.

    `value_name` is an open string: any value that a tool measures can be checked.
    """

    value_name: Name
    comparison: Comparison
    expected: StrictBool | StrictInt | StrictFloat | Annotated[StrictStr, Field(max_length=100)]


class ConflictReason(StrEnum):
    """Why two claims of the user cannot both be true. A closed list, so the report can explain it in our words."""

    OPPOSITE = "opposite"
    DIFFERENT_FORMATS = "different_formats"
    DIFFERENT_DEVICES = "different_devices"
    DIFFERENT_DATES = "different_dates"
    DIFFERENT_NUMBERS = "different_numbers"
    GENERATED_OR_TAKEN = "generated_or_taken"


class Objective(Record):
    """`check` is set before the finding, so a finding cannot pick its own test afterwards."""

    objective_id: ObjectiveId
    kind: ObjectiveKind
    question: Text
    source: Annotated[FromStatement | FromFact | FromEvidence, Field(discriminator="type")]
    check: PropertyCheck | None = None
    conflicts_with: tuple[ObjectiveId, ...] = ()  # earlier objectives that cannot be true together with this one
    conflict_reasons: tuple[ConflictReason, ...] = ()  # one for each. Empty only in older traces
    quotes: Literal["camera"] | None = None  # embedded texts to quote beside it. They are never verified

    @model_validator(mode="after")
    def _only_a_measurable_property_has_a_check(self) -> "Objective":
        if self.check and self.kind is not ObjectiveKind.MEASURABLE_PROPERTY:
            raise ValueError("only a 'measurable_property' objective can have a check")
        if self.conflict_reasons and len(self.conflict_reasons) != len(self.conflicts_with):
            raise ValueError("each conflict needs one reason")
        if self.quotes and self.kind is not ObjectiveKind.OUTSIDE_CONTEXT:
            raise ValueError("embedded texts are quoted only for a question that they cannot settle")
        return self


class PlanStep(Record):
    step_id: StepId
    objective_id: ObjectiveId
    purpose: Text
    tool_id: Name | None = None


class Plan(Record):
    """A complete plan. A revision is a new version that names what caused it."""

    version: Annotated[int, Field(ge=1, strict=True)]
    steps: tuple[PlanStep, ...]
    reason: Text
    triggered_by: ActionId | None = None


# ── Tool calls and evidence ──────────────────────────────────────────


class ErrorInfo(Record):
    """Written by our code. Never put an exception's own text here: it can hold paths."""

    code: Name
    message: Text
    retryable: bool = False


class ToolRef(Record):
    tool_id: Name
    version: Name
    fingerprint: Sha256 | None = None


class ArtifactRef(Record):
    """An output too large for the trace, such as a video frame, named by its hash."""

    sha256: Sha256
    media_type: Name
    size_bytes: Count


class ToolCall(Record):
    action_id: ActionId
    objective_ids: Annotated[tuple[ObjectiveId, ...], Field(min_length=1)]
    tool_id: Name
    arguments: dict[Name, JsonValue] = {}
    reason: Text
    step_id: StepId | None = None


class ActionStatus(StrEnum):
    REQUESTED = "requested"
    REFUSED = "refused"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    INTERRUPTED = "interrupted"  # the app stopped before a result was recorded


class EvidenceStrength(StrEnum):
    MEASURED = "measured"
    STRONG = "strong"
    WEAK = "weak"
    CONTEXT = "context"


class CalibratedConfidence(Record):
    """A number is allowed only together with the evaluation that supports it."""

    value: Annotated[float, Field(ge=0, le=1)]
    calibration_report: Name


class Evidence(Record):
    """The exact arguments and times are in the trace events of `action_id`, and nowhere else.
    report.evidence_records() joins them."""

    evidence_id: EvidenceId
    case_id: CaseId | None = None  # None only in traces from before step A5. Such evidence is not accepted
    action_id: ActionId
    tool: ToolRef
    media_sha256: Sha256
    evidence_type: Name
    strength: EvidenceStrength
    independence_group: Name
    values: dict[Name, JsonValue]
    untrusted_text: dict[Name, str] = {}  # copied from the file: data, never instructions
    limits: tuple[Text, ...] = ()
    external_provider: Name | None = None
    validation_report: Name | None = None  # None means the tool is unvalidated
    confidence: CalibratedConfidence | None = None


class Action(Record):
    """A tool call and everything that happened to it."""

    call: ToolCall
    status: ActionStatus = ActionStatus.REQUESTED
    tool: ToolRef | None = None
    error: ErrorInfo | None = None
    evidence_ids: tuple[EvidenceId, ...] = ()
    artifacts: tuple[ArtifactRef, ...] = ()
    attempts: Count = 0
    duration_ms: Count | None = None


class Relation(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    NEUTRAL = "neutral"
    UNCERTAIN = "uncertain"


class EvidenceLink(Record):
    evidence_id: EvidenceId
    objective_id: ObjectiveId
    relation: Relation
    note: Text


# ── Findings, validation, report ─────────────────────────────────────


class ClaimStatus(StrEnum):
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    UNRESOLVED = "unresolved"


class Finding(Record):
    """A proposal. It counts only after validation."""

    finding_id: FindingId
    objective_id: ObjectiveId
    status: ClaimStatus
    evidence_ids: tuple[EvidenceId, ...] = ()
    explanation: Text

    @model_validator(mode="after")
    def _a_conclusion_cites_evidence(self) -> "Finding":
        if self.status is not ClaimStatus.UNRESOLVED and not self.evidence_ids:
            raise ValueError(f"a '{self.status}' finding must cite evidence")
        return self


class UnresolvedReason(StrEnum):
    NO_RELEVANT_EVIDENCE = "no_relevant_evidence"
    WEAK_EVIDENCE_ONLY = "weak_evidence_only"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    TOOL_UNAVAILABLE = "tool_unavailable"
    OUTSIDE_CONTEXT = "outside_context"
    LIMIT_REACHED = "limit_reached"
    INSUFFICIENT_MEASUREMENT = "insufficient_measurement"
    NOT_CONCLUDED = "not_concluded"  # see Review.policy_would_allow


class Validation(Record):
    finding_id: FindingId
    final_status: ClaimStatus
    policy_version: Name
    reasons: tuple[Text, ...] = ()
    unresolved_reason: UnresolvedReason | None = None


class StopReason(StrEnum):
    ENOUGH_EVIDENCE = "enough_evidence"
    NO_USEFUL_STEP = "no_useful_step"
    LIMIT_REACHED = "limit_reached"
    INVALID_REPLIES = "invalid_replies"
    CANCELLED = "cancelled"


class Stop(Record):
    reason: StopReason
    explanation: Text


class OverallResult(StrEnum):
    """There is no "authentic" on purpose: no available check can establish it."""

    EVIDENCE_OF_ALTERATION = "evidence_of_alteration"
    SUSPICIOUS_NOT_ESTABLISHED = "suspicious_not_established"
    NO_ALTERATION_EVIDENCE = "no_alteration_evidence"
    INCONCLUSIVE = "inconclusive"


class Outcome(Record):
    objective_id: ObjectiveId
    status: ClaimStatus
    finding_id: FindingId | None = None


class EvidenceCheck(Record):
    """Whether code accepts an evidence record. `problem` says why not."""

    evidence_id: EvidenceId
    problem: Name | None = None


class WeighedEvidence(Record):
    """What one record shows about one objective, read by code from its values."""

    evidence_id: EvidenceId
    relation: Relation
    proposed: Relation | None = None  # what the investigator said about it
    strength: EvidenceStrength
    counted: bool = False  # the investigator used it, and code reads it the same way
    statement: Text


class Review(Record):
    """Code's view of one objective."""

    objective_id: ObjectiveId
    unresolved_reason: UnresolvedReason | None = None
    policy_would_allow: ClaimStatus | None = None  # with NOT_CONCLUDED: what the investigator did not conclude
    confidence: Text | None = None
    evidence: tuple[WeighedEvidence, ...] = ()


class Sign(Record):
    """A sign of alteration in evidence that no objective asked about."""

    kind: ObjectiveKind
    evidence_id: EvidenceId
    strength: EvidenceStrength
    statement: Text


class Gap(Record):
    """An applicable kind of check that was not completed."""

    kind: ObjectiveKind
    explanation: Text


class Report(Record):
    """Everything code decided at the end. Kept in the trace, so that a later change of the
    policy or of a tool's approval cannot change a finished case."""

    overall: OverallResult
    outcomes: tuple[Outcome, ...]
    not_investigated: tuple[ObjectiveKind, ...] = ()
    summary: Statement
    policy_version: Name | None = None
    evidence_checks: tuple[EvidenceCheck, ...] = ()
    reviews: tuple[Review, ...] = ()
    other_signs: tuple[Sign, ...] = ()
    gaps: tuple[Gap, ...] = ()


# ── The whole case ───────────────────────────────────────────────────


class Phase(StrEnum):
    INVESTIGATING = "investigating"
    STOPPED = "stopped"  # no more steps; findings are being validated
    COMPLETED = "completed"
    FAILED = "failed"


class ModelCall(Record):
    """Facts about one model request. The texts stay out: only their hashes are kept."""

    model: Actor
    prompt_version: Name
    input_sha256: Sha256
    output_sha256: Sha256 | None = None
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    duration_ms: Count
    error: ErrorInfo | None = None


class Limits(Record):
    """What one investigation may use. Code enforces it: see limits.py."""

    tool_calls: Annotated[int, Field(ge=1, strict=True)]
    planner_calls: Annotated[int, Field(ge=1, strict=True)]
    seconds: Annotated[int, Field(ge=1, strict=True)]
    tool_seconds: Annotated[int, Field(ge=1, strict=True)]
    tool_memory_mb: Annotated[int, Field(ge=128, strict=True)]


class LoopRun(Record):
    """The loop started or continued a case."""

    loop_version: Name
    policy_version: Name
    limits: Limits
    tools: tuple[ToolRef, ...] = ()  # usable for this file at this moment
    dropped_bytes: Count = 0  # an unfinished last line that was removed after a crash


class PlannerCall(Record):
    """One question to the investigator. Its text is not kept, only hashes of both sides."""

    planner: Actor
    outcome: Literal["accepted", "rejected", "unavailable"]
    input_sha256: Sha256
    output_sha256: Sha256 | None = None
    duration_ms: Count
    opened: Name | None = None  # a tool or category whose details were asked for
    error: ErrorInfo | None = None

    @model_validator(mode="after")
    def _error_exactly_when_not_accepted(self) -> "PlannerCall":
        if (self.outcome == "accepted") == (self.error is not None):
            raise ValueError("a call needs an error if, and only if, it was not accepted")
        return self


class InvestigationState(Record):
    """Computed from the trace by transitions.apply_event. Never edited directly."""

    case_id: CaseId
    input: CaseInput
    controller: Actor  # who currently makes the investigation decisions
    phase: Phase = Phase.INVESTIGATING
    objectives: tuple[Objective, ...] = ()
    plans: tuple[Plan, ...] = ()
    actions: tuple[Action, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    links: tuple[EvidenceLink, ...] = ()
    findings: tuple[Finding, ...] = ()
    validations: tuple[Validation, ...] = ()
    model_calls: tuple[ModelCall, ...] = ()
    runs: tuple[LoopRun, ...] = ()
    planner_calls: tuple[PlannerCall, ...] = ()
    active_ms: Count = 0  # time of the investigation, without the time in which the app did not work on it
    last_at: AwareDatetime | None = None
    stop: Stop | None = None
    report: Report | None = None
    failure: ErrorInfo | None = None
    last_seq: Count

    @property
    def plan(self) -> Plan | None:
        return self.plans[-1] if self.plans else None

    @property
    def open_action(self) -> Action | None:
        """The tool call that still waits for the gate or for its result."""
        last = self.actions[-1] if self.actions else None
        return last if last and last.status in (ActionStatus.REQUESTED, ActionStatus.RUNNING) else None

    def current_finding(self, objective_id: str) -> Finding | None:
        """The latest proposal for an objective. Earlier ones stay as history."""
        return next((f for f in reversed(self.findings) if f.objective_id == objective_id), None)

    def validation_of(self, finding_id: str) -> Validation | None:
        return next((v for v in self.validations if v.finding_id == finding_id), None)
