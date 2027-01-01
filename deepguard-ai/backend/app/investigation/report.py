"""Turns the trace of a completed case into a report for people.

It adds nothing. Statuses, reasons and readings are the ones that code recorded in the
trace, and the sentences come from fixed texts. The investigator's own explanations are
left out on purpose: they stay in the trace. Text from the user or from the file appears
only as a marked quotation.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, JsonValue

from app.investigation import events as ev
from app.investigation.embedded import CAMERA_TEXTS, STATEMENTS, Lookup, camera
from app.investigation.models import (
    ActionStatus,
    Actor,
    ActorKind,
    CaseId,
    ClaimStatus,
    ConflictReason,
    EvidenceStrength,
    FromEvidence,
    FromFact,
    FromStatement,
    InputMode,
    InvestigationState,
    Objective,
    ObjectiveKind,
    OverallResult,
    Phase,
    Record,
    Relation,
    StopReason,
    UnresolvedReason,
    WeighedEvidence,
)
from app.investigation.policy import CONSISTENCY_ONLY, PROPOSITIONS, describe
from app.investigation.trace import iter_trace, replay_steps
from app.investigation.validator import REASONS

CONFLICTS: dict[ConflictReason, str] = {
    ConflictReason.OPPOSITE: "one says the opposite of the other",
    ConflictReason.DIFFERENT_FORMATS: "a file has only one format",
    ConflictReason.DIFFERENT_DEVICES: "they name different devices that took the same file",
    ConflictReason.DIFFERENT_DATES: "they name different times for the same recording",
    ConflictReason.DIFFERENT_NUMBERS: "they state different numbers for the same property",
    ConflictReason.GENERATED_OR_TAKEN: "a file that was generated as a whole was not taken with a device",
}
UNVERIFIED = "Quoted from the file. Not verified: anybody can write such text into a file."
GENERAL_LIMITS = (
    "No result of this report shows that a file is authentic or unedited.",
    "Every check can miss alterations, and most signs also occur in files that nobody altered.",
    "The report names no author, place, event or source. They cannot be derived from the file.",
)


class Statement(Record):
    """One sentence and the evidence it rests on. A finding always has at least one ID."""

    text: str
    evidence_ids: tuple[str, ...]
    label: Literal["observed", "inferred"]  # measured directly, or a reading of an observation


class EventRef(Record):
    """An exact place in the trace: changing anything in that event changes the hash."""

    event: int
    hash: str
    at: AwareDatetime


class EvidenceRecord(Record):
    """Everything about one evidence record. The arguments and times come from the three trace
    events of the tool run that produced it. The references name those events."""

    evidence_id: str
    case_id: CaseId | None
    media_sha256: str
    tool_id: str
    tool_version: str
    tool_fingerprint: str | None
    provider: str | None
    action_id: str
    arguments: dict[str, JsonValue]
    requested: EventRef
    started: EventRef
    finished: EventRef
    duration_ms: int | None
    evidence_type: str
    strength: EvidenceStrength
    independence_group: str
    values: dict[str, JsonValue]
    has_untrusted_text: bool
    untrusted_text: dict[str, str]  # see UNVERIFIED
    limits: tuple[str, ...]
    validation_report: str | None
    relations: dict[str, Relation]  # by objective, as read by code
    proposed_relations: dict[str, Relation]  # by objective, as the investigator stated them
    validation: Literal["not_checked", "accepted", "refused"]
    problem: str | None


class Embedded(Record):
    """What the file says about itself, beside the question it was looked up for. Not a finding about the world."""

    found: Lookup
    text: str
    quoted: dict[str, str]  # exactly as in the file. See UNVERIFIED
    evidence_ids: tuple[str, ...]


class ObjectiveReport(Record):
    objective_id: str
    kind: ObjectiveKind
    proposition: str  # what the status refers to
    label: Literal["observed", "inferred", "needs_outside_context", "needs_more_evidence"]
    asked_because: str
    conflicts_with: tuple[str, ...]  # objectives that cannot be true together with it, by the investigator
    conflict_reasons: tuple[str, ...]  # one sentence for each
    embedded: tuple[Embedded, ...]
    user_words: str | None
    status: ClaimStatus
    wording: str
    reason: UnresolvedReason | None
    reason_text: str | None
    policy_would_allow: ClaimStatus | None  # a conclusion that the investigator did not propose
    confidence: str | None
    proposed_status: ClaimStatus | None
    proposed_by: Actor | None
    lowered: bool
    decisions: tuple[str, ...]  # the validator's reasons, as recorded
    supporting: tuple[Statement, ...]
    contradicting: tuple[Statement, ...]
    other: tuple[Statement, ...]  # neutral or uncertain
    passed_over: tuple[str, ...]  # contradicting evidence that the investigator did not report as such


class ToolUse(Record):
    action_id: str
    tool_id: str
    tool_version: str | None
    used_for: tuple[str, ...]  # objective IDs
    status: ActionStatus
    problem: str | None
    limits: tuple[str, ...]


class Gap(Record):
    kind: ObjectiveKind
    explanation: str


class Decider(Record):
    """Who decided what, so that one can never be taken for another."""

    kind: ActorKind
    names: tuple[str, ...]
    decisions: dict[str, int]  # event type: how many


class Takeover(Record):
    event: int
    new_controller: Actor


class TraceRef(Record):
    events: int
    last_hash: str


class CaseReport(Record):
    case_id: CaseId
    media_sha256: str
    media_type: str
    size_bytes: int
    measured_at_intake: dict[str, JsonValue]
    mode: InputMode
    statements: tuple[str, ...]  # the user's own words
    conducted: str  # by whom, in plain words
    overall: OverallResult
    summary: str
    objectives: tuple[ObjectiveReport, ...]
    other_signs: tuple[Statement, ...]
    evidence: tuple[EvidenceRecord, ...]
    tools: tuple[ToolUse, ...]
    unresolved_questions: tuple[str, ...]
    not_investigated: tuple[Gap, ...]  # no objective asked about these
    incomplete_checks: tuple[Gap, ...]
    limits: tuple[str, ...]
    stop_reason: StopReason
    deciders: tuple[Decider, ...]
    takeovers: tuple[Takeover, ...]
    policy_version: str
    trace: TraceRef


class ReportError(ValueError):
    """The case has no complete report."""


def _history(path: Path) -> tuple[InvestigationState, list[ev.TraceEvent]]:
    state, events = None, []
    for event, after in replay_steps(path):
        events.append(event)
        state = after
    if state is None or state.phase is not Phase.COMPLETED or state.report is None or not state.report.policy_version:
        raise ReportError("the case is not completed under a claim policy")
    return state, events


def _asked_because(objective: Objective) -> tuple[str, str | None]:
    match objective.source:
        case FromStatement(quote=quote):
            return "The user said so.", quote
        case FromFact(fact=fact):
            return f"Intake recorded the fact '{fact}'.", None
        case FromEvidence(evidence_id=evidence_id):
            return f"Evidence {evidence_id} led to it.", None
    raise AssertionError("unknown source")


def _wording(objective: Objective, status: ClaimStatus) -> str:
    if status is ClaimStatus.SUPPORTED:
        if objective.kind in CONSISTENCY_ONLY:
            about = "embedded metadata" if objective.kind is ObjectiveKind.METADATA_CONSISTENCY else "structure of the file"
            return f"Consistent with the {about}, which can be edited. This does not show that the file is authentic."
        return "The measured value fits what was checked. Nothing else about the statement was examined."
    if status is ClaimStatus.CONTRADICTED:
        return "The evidence listed below speaks against this."
    return "Not established either way."


def _embedded(objective: Objective, evidence: tuple[EvidenceRecord, ...]) -> tuple[Embedded, ...]:
    """Only from accepted evidence that the investigator looked up for this objective."""
    if objective.quotes != "camera":
        return ()
    return tuple(
        Embedded(found=found, text=STATEMENTS[found], evidence_ids=(e.evidence_id,),
                 quoted={k: e.untrusted_text[k] for k in CAMERA_TEXTS if k in e.untrusted_text})
        for e in evidence if e.validation == "accepted" and objective.objective_id in e.proposed_relations
        and (found := camera(e.values)))


def _statements(items: Iterable[WeighedEvidence], *relations: Relation) -> tuple[Statement, ...]:
    return tuple(_statement(w.statement, w.evidence_id, w.strength) for w in items if w.relation in relations)


def _statement(text: str, evidence_id: str, strength: EvidenceStrength) -> Statement:
    label = "observed" if strength is EvidenceStrength.MEASURED else "inferred"
    return Statement(text=text, evidence_ids=(evidence_id,), label=label)


def _label(status: ClaimStatus, reason: UnresolvedReason | None, statements: tuple[Statement, ...]) -> str:
    if status is ClaimStatus.UNRESOLVED:
        return "needs_outside_context" if reason is UnresolvedReason.OUTSIDE_CONTEXT else "needs_more_evidence"
    return "observed" if any(s.label == "observed" for s in statements) else "inferred"


def _conducted(events: list[ev.TraceEvent]) -> str:
    """Never lets the rules pass for a model."""
    opened = events[0].payload.controller
    took_over = next((e for e in events if isinstance(e.payload, ev.ControlChanged)
                      and e.payload.controller.kind is not opened.kind), None)
    if opened.kind is ActorKind.RULES:
        return "Rule-based investigation. The AI agent was not used."
    name = f"{opened.name} {opened.version}"
    if not took_over:
        return f"Investigated by the model {name}."
    if not any(e.actor.kind is ActorKind.MODEL for e in events):
        return f"Rule-based investigation in degraded mode. The model {name} gave no usable answer."
    return f"Degraded mode: started by the model {name}. Rules, not a model, took over at event {took_over.seq}."


def _deciders(events: list[ev.TraceEvent]) -> tuple[Decider, ...]:
    found = []
    for kind in ActorKind:
        mine = [e for e in events if e.actor.kind is kind]
        if mine:
            types = [e.payload.type for e in mine]
            found.append(Decider(kind=kind, names=tuple(sorted({f"{e.actor.name} {e.actor.version}" for e in mine})),
                                 decisions={t: types.count(t) for t in dict.fromkeys(types)}))
    return tuple(found)


def evidence_records(trace_path: Path) -> tuple[EvidenceRecord, ...]:
    """All evidence of a case with its exact request, times and validation state. Works before the
    case is completed, too. Replaying checks each event, and that they belong together."""
    state = None
    requests, starts, ends = {}, {}, {}
    for (event, digest), (_, after) in zip(iter_trace(trace_path), replay_steps(trace_path), strict=True):
        state, payload = after, event.payload
        place = EventRef(event=event.seq, hash=digest, at=event.at)
        match payload:
            case ev.ToolRequested():
                requests[payload.call.action_id] = (place, payload.call)
            case ev.ToolAccepted():
                starts[payload.action_id] = place
            case ev.ToolFinished():
                ends[payload.action_id] = (place, payload)
    done = state.report if state.report and state.report.policy_version else None
    problems = {c.evidence_id: c.problem for c in done.evidence_checks} if done else {}
    records = []
    for e in state.evidence:
        (requested, call), started, (finished, end) = requests[e.action_id], starts[e.action_id], ends[e.action_id]
        if e not in end.evidence or call.tool_id != e.tool.tool_id:
            raise ReportError(f"{e.evidence_id} does not belong to its tool run")
        problem = problems.get(e.evidence_id)
        records.append(EvidenceRecord(
            evidence_id=e.evidence_id, case_id=e.case_id, media_sha256=e.media_sha256, tool_id=e.tool.tool_id,
            tool_version=e.tool.version, tool_fingerprint=e.tool.fingerprint, provider=e.external_provider,
            action_id=e.action_id, arguments=call.arguments, requested=requested, started=started, finished=finished,
            duration_ms=end.duration_ms, evidence_type=e.evidence_type, strength=e.strength,
            independence_group=e.independence_group, values=e.values, has_untrusted_text=bool(e.untrusted_text),
            untrusted_text=e.untrusted_text, limits=e.limits, validation_report=e.validation_report,
            relations={r.objective_id: w.relation for r in done.reviews for w in r.evidence
                       if w.evidence_id == e.evidence_id} if done else {},
            proposed_relations={x.objective_id: x.relation for x in state.links if x.evidence_id == e.evidence_id},
            validation="not_checked" if not done else "refused" if problem else "accepted", problem=problem))
    return tuple(records)


def build_report(trace_path: Path) -> CaseReport:
    """The report of a completed case. The same trace always gives the same report."""
    state, events = _history(trace_path)
    evidence = evidence_records(trace_path)
    *_, (_, last_hash) = iter_trace(trace_path)
    done = state.report
    proposer = {e.payload.finding.finding_id: e.actor for e in events if isinstance(e.payload, ev.FindingProposed)}

    objectives = []
    for objective, outcome, review in zip(state.objectives, done.outcomes, done.reviews, strict=True):
        finding = state.current_finding(objective.objective_id)
        validation = state.validation_of(finding.finding_id) if finding else None
        because, words = _asked_because(objective)
        reason = review.unresolved_reason
        proposition = f"{PROPOSITIONS[objective.kind][:-1]}: {describe(objective.check)}." if objective.check else (
            PROPOSITIONS[objective.kind])
        objectives.append(ObjectiveReport(
            objective_id=objective.objective_id, kind=objective.kind, proposition=proposition, asked_because=because,
            conflicts_with=objective.conflicts_with,
            conflict_reasons=tuple(CONFLICTS[r] for r in objective.conflict_reasons),
            embedded=_embedded(objective, evidence),
            label=_label(outcome.status, reason, _statements(review.evidence, Relation.SUPPORTS, Relation.CONTRADICTS)),
            user_words=words, status=outcome.status, wording=_wording(objective, outcome.status), reason=reason,
            reason_text=REASONS[reason] if reason else None,
            policy_would_allow=review.policy_would_allow, confidence=review.confidence,
            proposed_status=finding.status if finding else None,
            proposed_by=proposer[finding.finding_id] if finding else None,
            lowered=finding is not None and finding.status is not outcome.status,
            decisions=validation.reasons if validation else (),
            supporting=_statements(review.evidence, Relation.SUPPORTS),
            contradicting=_statements(review.evidence, Relation.CONTRADICTS),
            other=_statements(review.evidence, Relation.NEUTRAL, Relation.UNCERTAIN),
            passed_over=tuple(w.evidence_id for w in review.evidence
                              if w.relation is Relation.CONTRADICTS and w.proposed is not Relation.CONTRADICTS)))

    limits_of = {e.action_id: e.limits for e in state.evidence}

    report = CaseReport(
        case_id=state.case_id, media_sha256=state.input.media.sha256, media_type=state.input.media.media_type,
        size_bytes=state.input.media.size_bytes, measured_at_intake=state.input.media.facts, mode=state.input.mode,
        statements=state.input.statements, overall=done.overall, summary=done.summary, objectives=tuple(objectives),
        conducted=_conducted(events),
        other_signs=tuple(_statement(s.statement, s.evidence_id, s.strength) for s in done.other_signs),
        evidence=evidence,
        tools=tuple(ToolUse(
            action_id=a.call.action_id, tool_id=a.call.tool_id, tool_version=a.tool.version if a.tool else None,
            used_for=a.call.objective_ids, status=a.status, problem=a.error.message if a.error else None,
            limits=limits_of.get(a.call.action_id, ())) for a in state.actions),
        unresolved_questions=tuple(
            f"{o.objective_id}: {o.proposition} {o.reason_text or ''}".strip() for o in objectives
            if o.status is ClaimStatus.UNRESOLVED),
        not_investigated=tuple(Gap(kind=k, explanation="No objective asked about this.") for k in done.not_investigated),
        incomplete_checks=tuple(Gap(kind=g.kind, explanation=g.explanation) for g in done.gaps),
        limits=GENERAL_LIMITS, stop_reason=state.stop.reason, deciders=_deciders(events),
        takeovers=tuple(Takeover(event=e.seq, new_controller=e.payload.controller)
                        for e in events if isinstance(e.payload, ev.ControlChanged)),
        policy_version=done.policy_version, trace=TraceRef(events=len(events), last_hash=last_hash))
    _check_citations(report)
    return report


def _check_citations(report: CaseReport) -> None:
    """No finding without accepted evidence of this case."""
    accepted = {e.evidence_id for e in report.evidence
                if e.validation == "accepted" and e.case_id == report.case_id and e.media_sha256 == report.media_sha256}
    groups = [o.supporting + o.contradicting + o.other for o in report.objectives]
    looked_up = [e for o in report.objectives for e in o.embedded]
    for statement in [s for group in groups for s in group] + list(report.other_signs) + looked_up:
        if not statement.evidence_ids or not set(statement.evidence_ids) <= accepted:
            raise ReportError("a finding does not cite accepted evidence")
    for objective in report.objectives:
        needed: dict[ClaimStatus, tuple[Statement, ...]] = {
            ClaimStatus.SUPPORTED: objective.supporting, ClaimStatus.CONTRADICTED: objective.contradicting}
        if objective.status in needed and not needed[objective.status]:
            raise ReportError("a conclusion has no evidence")


# ── As text ──────────────────────────────────────────────────────────

_LABELS: dict[OverallResult, str] = {
    OverallResult.EVIDENCE_OF_ALTERATION: "EVIDENCE OF ALTERATION",
    OverallResult.SUSPICIOUS_NOT_ESTABLISHED: "SUSPICIOUS FINDINGS, NOT ESTABLISHED",
    OverallResult.NO_ALTERATION_EVIDENCE: "NO ALTERATION EVIDENCE FOUND",
    OverallResult.INCONCLUSIVE: "INCONCLUSIVE",
}
_DECIDER_NAMES: dict[ActorKind, Literal["Model", "Rules (not a model)", "Code"]] = {
    ActorKind.MODEL: "Model", ActorKind.RULES: "Rules (not a model)", ActorKind.CODE: "Code"}


def _quoted(text: str) -> str:
    """Foreign text as inert inline code: one line, with nothing that Markdown or HTML would act on."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).replace("`", "'").split())
    return f"`{line}`" if line else "(empty)"


def _cited(statements: Iterable[Statement]) -> list[str]:
    return [f"  - {s.label.capitalize()}: {s.text} [{', '.join(s.evidence_ids)}]" for s in statements]


def to_markdown(report: CaseReport) -> str:
    out = [f"# {_LABELS[report.overall]}", "", report.summary, "", report.conducted, "", f"Case `{report.case_id}`, file SHA-256 "
           f"`{report.media_sha256}`, {report.media_type}, {report.size_bytes:,} bytes."]
    if report.statements:
        out += ["", "## What the user said", "", *(f"- {_quoted(s)}" for s in report.statements)]
    out += ["", "## Objectives"]
    for o in report.objectives or ():
        out += ["", f"### {o.objective_id}: {o.status.upper()}", "", f"Status refers to: **{o.proposition}**", "",
                f"- {o.label.replace('_', ' ').capitalize()}. {o.wording}"]
        out += [f"- User's words: {_quoted(o.user_words)}"] if o.user_words else [f"- {o.asked_because}"]
        reasons = o.conflict_reasons or ("",) * len(o.conflicts_with)
        out += [f"- Cannot be true together with {other}{': ' if why else ''}{why}."
                for other, why in zip(o.conflicts_with, reasons, strict=True)]
        for e in o.embedded:
            out.append(f"- Looked up in the file: {e.text} [{', '.join(e.evidence_ids)}]")
            out += [f"  - {name}: {_quoted(text)} (unverified)" for name, text in e.quoted.items()]
        out += [f"- Why unresolved: {o.reason_text}"] if o.reason_text else []
        out += [f"- The policy would allow: '{o.policy_would_allow}'"] if o.policy_would_allow else []
        out += [f"- Confidence: {o.confidence}"] if o.confidence else []
        if o.proposed_by:
            out.append(f"- Proposed by: {_DECIDER_NAMES[o.proposed_by.kind]}, as '{o.proposed_status}'"
                       + (". Lowered by code." if o.lowered else "."))
        else:
            out.append("- No finding was proposed.")
        for title, statements in (("Supporting", o.supporting), ("Contradicting", o.contradicting),
                                  ("Neutral or uncertain", o.other)):
            if statements:
                out += [f"- {title}:", *_cited(statements)]
        if o.passed_over:
            out.append(f"- Contradicting evidence that the investigator did not report as such: {', '.join(o.passed_over)}")
    if report.other_signs:
        out += ["", "## Signs that no objective asked about", "", *(x[2:] for x in _cited(report.other_signs))]
    out += ["", "## Evidence", ""]
    for e in report.evidence:
        state = "accepted" if e.validation == "accepted" else f"NOT ACCEPTED ({e.problem})"
        out.append(f"- **{e.evidence_id}** {e.tool_id} {e.tool_version}, {e.strength}, group {e.independence_group}, "
                   f"{e.finished.at:%Y-%m-%d %H:%M:%S} UTC, {state}")
        out += [f"  - {name}: {_quoted(text)} ({UNVERIFIED})" for name, text in e.untrusted_text.items()] if e.validation == "accepted" else []
    out += ["", "## Tools", ""]
    for t in report.tools:
        out.append(f"- {t.action_id}: {_quoted(t.tool_id)} {t.tool_version or ''} for {', '.join(t.used_for)}: {t.status}"
                   + (f". {t.problem}" if t.problem else ""))
        out += [f"  - Cannot show: {limit}" for limit in t.limits]
    for title, gaps in (("Not investigated", report.not_investigated), ("Checks that were not completed", report.incomplete_checks)):
        if gaps:
            out += ["", f"## {title}", "", *(f"- {g.kind.replace('_', ' ')}: {g.explanation}" for g in gaps)]
    if report.unresolved_questions:
        out += ["", "## Open questions", "", *(f"- {q}" for q in report.unresolved_questions)]
    out += ["", "## Limits of this report", "", *(f"- {x}" for x in report.limits), "", "## Who decided", ""]
    out += [f"- {_DECIDER_NAMES[d.kind]} ({', '.join(map(_quoted, d.names))}): "
            + ", ".join(f"{n} {t}" for t, n in d.decisions.items()) for d in report.deciders]
    out += [f"- At event {t.event}, control passed to: {_DECIDER_NAMES[t.new_controller.kind]}." for t in report.takeovers]
    out += ["", f"Stopped because: {report.stop_reason.replace('_', ' ')}. Claim policy {report.policy_version}. Trace with "
            f"{report.trace.events} events, last hash `{report.trace.last_hash}`."]
    return "\n".join(out) + "\n"
