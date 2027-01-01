"""Checks evidence and proposals, and lowers what goes too far. Code only, no model.

The investigator (a model or the rules) proposes links and findings. This module
decides what may stand. It can lower a conclusion and never raise one:
  1. check_evidence()   is each record really from this case, this file and an approved tool?
  2. review()           what does it show about each objective, and which status is allowed?
  3. overall_result()   one of four results for the whole case

conclude() runs all three on a stopped case and writes the decisions into its trace.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

from app.investigation.events import CaseFailed, FindingValidated, ReportCompleted
from app.investigation.models import (
    Action,
    ActionStatus,
    ClaimStatus,
    ErrorInfo,
    Evidence,
    EvidenceCheck,
    EvidenceLink,
    EvidenceStrength,
    Finding,
    FromEvidence,
    FromFact,
    FromStatement,
    Gap,
    InvestigationState,
    Objective,
    OverallResult,
    Phase,
    Relation,
    Report,
    Review,
    Sign,
    StopReason,
    UnresolvedReason,
    Validation,
    WeighedEvidence,
)
from app.investigation.models import (
    ObjectiveKind as Kind,
)
from app.investigation.policy import (
    CONSISTENCY_ONLY,
    DETECTOR_SCORE,
    INTEGRITY,
    NEURAL_DETECTORS,
    POLICY,
    ClaimPolicy,
    Item,
    Reading,
    allowed_statuses,
    applicable_kinds,
    compare,
    confidence,
    same_value,
    stated_in,
)
from app.investigation.storage import SYSTEM, Case
from app.investigation.trace import TraceError
from app.investigation.transitions import expected_outcomes
from app.tools.manifest import Manifest
from app.tools.registry import ToolRegistry, ToolUnavailable

_RANK = {EvidenceStrength.CONTEXT: 0, EvidenceStrength.WEAK: 1, EvidenceStrength.STRONG: 2, EvidenceStrength.MEASURED: 3}
_DECISIVE = (EvidenceStrength.MEASURED, EvidenceStrength.STRONG)
_NOT_APPROVED = ("tool_not_approved", "other_tool_version")
_FINISHED = (StopReason.ENOUGH_EVIDENCE, StopReason.NO_USEFUL_STEP)


# ── 1. Is the evidence real? ─────────────────────────────────────────


@dataclass(frozen=True)
class ApprovedTool:
    fingerprint: str
    manifest: Manifest


def approved_tools(registry: ToolRegistry, tool_ids: Iterable[str]) -> dict[str, ApprovedTool]:
    """The approved tools among these, with their files checked again now."""
    found = {}
    for tool_id in sorted(set(tool_ids)):
        try:
            tool = registry.verified(tool_id)
        except ToolUnavailable:
            continue
        found[tool_id] = ApprovedTool(tool.fingerprint, tool.manifest)
    return found


def _problem(
    item: Evidence, state: InvestigationState, approved: Mapping[str, ApprovedTool], policy: ClaimPolicy,
) -> str | None:
    """Why this record may not be used. The transition rules already refuse most of these
    when a trace is written. They are checked again, because a report must not depend on that."""
    actions = [a for a in state.actions if a.call.action_id == item.action_id]
    if len(actions) != 1 or item.evidence_id not in actions[0].evidence_ids:
        return "unknown_tool_run"
    [action] = actions
    if action.status is not ActionStatus.SUCCEEDED:
        return "tool_run_failed"
    if item.case_id != state.case_id:
        return "other_case"
    if item.media_sha256 != state.input.media.sha256:
        return "other_media"
    if item.tool != action.tool or item.tool.tool_id != action.call.tool_id:
        return "other_tool"
    tool = approved.get(item.tool.tool_id)
    if tool is None:
        return "tool_not_approved"
    manifest = tool.manifest
    if (item.tool.version, item.tool.fingerprint) != (manifest.version, tool.fingerprint):
        return "other_tool_version"
    if (item.evidence_type, item.independence_group) != (manifest.evidence_type, manifest.independence_group):
        return "differs_from_manifest"
    if state.input.media.media_type not in manifest.media_types:
        return "wrong_media_type"
    wanted = manifest.output
    if (any(k not in wanted or not wanted[k].accepts(v) for k, v in item.values.items())
            or any(f.required and k not in item.values for k, f in wanted.items())
            or not set(item.untrusted_text) <= set(manifest.text_output)):
        return "malformed_values"
    if _RANK[item.strength] > _RANK[policy.strength(item.tool.tool_id, item.tool.version)]:
        return "strength_too_high"
    return None


def check_evidence(
    state: InvestigationState, approved: Mapping[str, ApprovedTool], policy: ClaimPolicy = POLICY,
    media_unchanged: bool = True,
) -> tuple[EvidenceCheck, ...]:
    """One decision for each record. A record with a problem is never used."""
    times = Counter(e.evidence_id for e in state.evidence)
    return tuple(EvidenceCheck(
        evidence_id=e.evidence_id,
        problem="duplicate_id" if times[e.evidence_id] > 1 else "media_changed" if not media_unchanged else
        _problem(e, state, approved, policy)) for e in state.evidence)


# ── 2. What does it show? ────────────────────────────────────────────


@dataclass(frozen=True)
class Decision:
    """The final status of one objective. `status` is None if nothing was proposed."""

    review: Review
    status: ClaimStatus | None
    reasons: tuple[str, ...]


def _is_detector(item: Evidence, policy: ClaimPolicy) -> bool:
    return (item.evidence_type == DETECTOR_SCORE or item.independence_group == NEURAL_DETECTORS
            or policy.rule(item.tool.tool_id, item.tool.version).neural_detector)


def _group(item: Evidence, policy: ClaimPolicy) -> str:
    return NEURAL_DETECTORS if _is_detector(item, policy) else item.independence_group


def _has_an_origin(objective: Objective, state: InvestigationState) -> bool:
    """Whether the expected value really comes from where the objective comes from.
    Otherwise an investigator could invent a number and then "contradict" it."""
    match objective.source:
        case FromStatement(quote=quote):
            return stated_in(objective.check, quote)
        case FromFact(fact=fact):
            return same_value(objective.check, state.input.media.facts.get(fact))
        case FromEvidence(evidence_id=evidence_id):
            return any(same_value(objective.check, v) for e in state.evidence if e.evidence_id == evidence_id
                       for v in e.values.values())
    return False


def _read(
    objective: Objective, item: Evidence, state: InvestigationState, policy: ClaimPolicy,
) -> tuple[Reading | None, EvidenceStrength]:
    rule = policy.rule(item.tool.tool_id, item.tool.version)
    weaker = min(item.strength, rule.strength, key=_RANK.__getitem__)
    if objective.kind is not Kind.MEASURABLE_PROPERTY:
        reading = rule.readings.get(objective.kind)
        return reading(item.values) if reading else None, weaker
    if objective.check is None:
        return None, weaker
    result = compare(objective.check, item.values, rule)
    if result is None or result.relation is Relation.UNCERTAIN:
        return result, weaker
    if not _has_an_origin(objective, state):
        return Reading(Relation.UNCERTAIN, "The expected value is not in the source of this objective, so it was not used.",
                       completed=False), weaker
    return result, EvidenceStrength.MEASURED


def _weigh(
    objective: Objective, finding: Finding | None, links: Mapping[str, EvidenceLink], accepted: list[Evidence],
    state: InvestigationState, policy: ClaimPolicy,
) -> list[Item]:
    """Every accepted record that says something about the objective, linked or not."""
    cited = set(finding.evidence_ids) if finding else set()
    items = []
    for item in accepted:
        link = links.get(item.evidence_id)
        reading, strength = _read(objective, item, state, policy)
        if reading is None:
            if link is None and item.evidence_id not in cited:
                continue
            reading = Reading(Relation.UNCERTAIN, "No rule of the claim policy says what this result shows here.",
                              completed=False)
        proposed = link.relation if link else None
        items.append(Item(WeighedEvidence(
            evidence_id=item.evidence_id, relation=reading.relation, proposed=proposed, strength=strength,
            counted=proposed is reading.relation or (proposed is None and item.evidence_id in cited), statement=reading.statement),
            group=_group(item, policy), detector=_is_detector(item, policy)))
    return items


def _why_unresolved(
    objective: Objective, items: list[Item], actions: list[Action], stop: StopReason | None, problems: Mapping[str, str | None],
) -> UnresolvedReason:
    relations = {i.weighed.relation for i in items}
    if objective.kind is Kind.OUTSIDE_CONTEXT:
        return UnresolvedReason.OUTSIDE_CONTEXT
    if {Relation.SUPPORTS, Relation.CONTRADICTS} <= relations:
        return UnresolvedReason.CONFLICTING_EVIDENCE
    if relations - {Relation.UNCERTAIN}:
        return UnresolvedReason.WEAK_EVIDENCE_ONLY
    if not items and any(problems.get(x) in _NOT_APPROVED for a in actions for x in a.evidence_ids):
        return UnresolvedReason.TOOL_UNAVAILABLE
    if items or (objective.kind in (Kind.MEASURABLE_PROPERTY, Kind.OTHER) and any(
            a.status is ActionStatus.SUCCEEDED for a in actions)):
        return UnresolvedReason.INSUFFICIENT_MEASUREMENT
    if stop in (StopReason.LIMIT_REACHED, StopReason.CANCELLED, StopReason.INVALID_REPLIES):
        return UnresolvedReason.LIMIT_REACHED
    if any(a.status in (ActionStatus.REFUSED, ActionStatus.FAILED, ActionStatus.TIMED_OUT, ActionStatus.INTERRUPTED)
           for a in actions):
        return UnresolvedReason.TOOL_UNAVAILABLE
    return UnresolvedReason.NO_RELEVANT_EVIDENCE


REASONS: Mapping[UnresolvedReason, str] = {
    UnresolvedReason.NO_RELEVANT_EVIDENCE: "No evidence says anything about this.",
    UnresolvedReason.WEAK_EVIDENCE_ONLY: "There is only weak evidence, which cannot settle this.",
    UnresolvedReason.CONFLICTING_EVIDENCE: "The evidence conflicts. Both sides are shown.",
    UnresolvedReason.TOOL_UNAVAILABLE: "A tool that was needed is not approved, was refused, or did not finish.",
    UnresolvedReason.OUTSIDE_CONTEXT: "This cannot be seen in the file. It needs other sources.",
    UnresolvedReason.LIMIT_REACHED: "The investigation ended before this could be examined.",
    UnresolvedReason.INSUFFICIENT_MEASUREMENT: "No usable measurement settles this.",
    UnresolvedReason.NOT_CONCLUDED: "The evidence would allow a conclusion, but the investigator did not propose it. Code may only lower a conclusion.",
}


def _would_allow(kind: Kind, items: list[Item]) -> ClaimStatus | None:
    """What all accepted evidence establishes, whatever the investigator made of it."""
    every = [replace(i, weighed=i.weighed.model_copy(update={"counted": True})) for i in items]
    return next(iter(allowed_statuses(kind, every) - {ClaimStatus.UNRESOLVED}), None)


def review(
    state: InvestigationState, checks: tuple[EvidenceCheck, ...], policy: ClaimPolicy = POLICY,
) -> tuple[Decision, ...]:
    """A decision for each objective, in order."""
    problems = {c.evidence_id: c.problem for c in checks}
    accepted = [e for e in state.evidence if problems.get(e.evidence_id, "not_checked") is None]
    usable = {e.evidence_id for e in accepted}
    decisions = []
    for objective in state.objectives:
        finding = state.current_finding(objective.objective_id)
        links = {x.evidence_id: x for x in state.links if x.objective_id == objective.objective_id}
        items = _weigh(objective, finding, links, accepted, state, policy)
        allowed = allowed_statuses(objective.kind, items)
        status = None
        if finding:
            status = finding.status if finding.status in allowed else ClaimStatus.UNRESOLVED
        reason, missed, reasons = None, None, []
        if status in (None, ClaimStatus.UNRESOLVED):
            actions = [a for a in state.actions if objective.objective_id in a.call.objective_ids]
            missed = _would_allow(objective.kind, items)
            reason = UnresolvedReason.NOT_CONCLUDED if missed else _why_unresolved(
                objective, items, actions, state.stop.reason if state.stop else None, problems)
            reasons.append(REASONS[reason])
        if finding and status is not finding.status:
            reasons.insert(0, f"Lowered from '{finding.status}' to 'unresolved': the evidence does not allow it.")
            if finding.status is ClaimStatus.SUPPORTED and objective.kind in INTEGRITY - CONSISTENCY_ONLY:
                reasons.append("Finding no trace does not show that there is none.")
        refused = [f"{x} ({problems.get(x, 'not_checked')})" for x in (finding.evidence_ids if finding else ())
                   if x not in usable]
        if refused:
            reasons.append("Not accepted as evidence: " + ", ".join(refused[:10]) + ".")
        decisions.append(Decision(Review(
            objective_id=objective.objective_id, unresolved_reason=reason, policy_would_allow=missed,
            confidence=confidence(objective.kind, status, items) if status else None,
            evidence=tuple(i.weighed for i in items)), status, tuple(reasons)))
    return tuple(decisions)


# ── 3. The whole case ────────────────────────────────────────────────


@dataclass(frozen=True)
class _Scan:
    """What all accepted evidence says about all integrity checks, asked for or not."""

    signs: tuple[Sign, ...]
    independent: tuple[Sign, ...]  # without detector scores, which cannot decide the result
    gaps: tuple[Gap, ...]


def _scan(
    state: InvestigationState, accepted: list[Evidence], approved: Mapping[str, ApprovedTool], policy: ClaimPolicy,
) -> _Scan:
    media_type = state.input.media.media_type
    applicable = applicable_kinds(media_type)
    signs, independent, completed = [], [], set()
    for item in accepted:
        rule = policy.rule(item.tool.tool_id, item.tool.version)
        for kind in applicable:
            reading = rule.readings[kind](item.values) if kind in rule.readings else None
            if reading is None:
                continue
            if reading.completed:
                completed.add((kind, item.tool.tool_id))
            if reading.relation is Relation.CONTRADICTS:
                sign = Sign(kind=kind, evidence_id=item.evidence_id, statement=reading.statement,
                            strength=min(item.strength, rule.strength, key=_RANK.__getitem__))
                signs.append(sign)
                if not _is_detector(item, policy):
                    independent.append(sign)
    gaps = []
    for kind in applicable:
        needed, not_approved = _tools_for(kind, media_type, approved, policy)
        missing = sorted(t for t in needed if (kind, t) not in completed)
        if not needed | not_approved:
            gaps.append(Gap(kind=kind, explanation="There is no approved tool for this."))
        elif missing or not_approved:
            gaps.append(Gap(kind=kind, explanation=" ".join(
                [f"Not run, or not completed: {', '.join(missing)}."] * bool(missing)
                + [f"Not approved: {', '.join(sorted(not_approved))}."] * bool(not_approved))))
    return _Scan(tuple(signs), tuple(independent), tuple(gaps))


def _tools_for(
    kind: Kind, media_type: str, approved: Mapping[str, ApprovedTool], policy: ClaimPolicy,
) -> tuple[set[str], set[str]]:
    """The tools that a complete check of this kind needs, and those of them that are not approved."""
    covering = {(t, v) for (t, v), rule in policy.rules.items() if kind in rule.readings and not rule.neural_detector}
    current = {(t, v) for t, v in covering if t in approved and approved[t].manifest.version == v}
    return ({t for t, _ in current if media_type in approved[t].manifest.media_types},
            {t for t, _ in covering} - {t for t, _ in current})


def overall_result(state: InvestigationState, decisions: tuple[Decision, ...], scan: _Scan) -> OverallResult:
    """Exactly four results. None of them says that a file is authentic."""
    kinds = {o.objective_id: o.kind for o in state.objectives}
    for d in decisions:
        if (d.status is ClaimStatus.CONTRADICTED and kinds[d.review.objective_id] in INTEGRITY
                and any(w.counted and w.relation is Relation.CONTRADICTS and w.strength in _DECISIVE
                        for w in d.review.evidence)):
            return OverallResult.EVIDENCE_OF_ALTERATION
    if any(s.strength in _DECISIVE for s in scan.independent):
        return OverallResult.INCONCLUSIVE  # a serious sign that was not concluded, or that conflicts
    if scan.independent:
        return OverallResult.SUSPICIOUS_NOT_ESTABLISHED
    if scan.signs:
        return OverallResult.INCONCLUSIVE  # only detector scores: they prove nothing, and are not hidden either
    finished = state.stop is not None and state.stop.reason in _FINISHED
    if scan.gaps or not finished or not state.objectives:
        return OverallResult.INCONCLUSIVE
    return OverallResult.NO_ALTERATION_EVIDENCE


SUMMARIES: Mapping[OverallResult, str] = {
    OverallResult.EVIDENCE_OF_ALTERATION:
        "Evidence of alteration: a measured value, or a tool that met its targets, speaks against the integrity of the "
        "file. This does not say who changed it, when or why.",
    OverallResult.SUSPICIOUS_NOT_ESTABLISHED:
        "Suspicious findings, not established: only weak findings point towards an alteration. Each of them also occurs "
        "in files that nobody altered.",
    OverallResult.NO_ALTERATION_EVIDENCE:
        "No alteration evidence found: the checks that apply to this file were completed and found none. This does not "
        "prove that the file is unedited or authentic.",
    OverallResult.INCONCLUSIVE:
        "Inconclusive: too little could be examined, or the evidence conflicts. This says nothing for or against the file.",
}


def assess(
    state: InvestigationState, approved: Mapping[str, ApprovedTool], policy: ClaimPolicy = POLICY,
    media_unchanged: bool = True,
) -> tuple[tuple[Decision, ...], Report]:
    """All decisions about a case. Changes nothing. The outcomes are filled in by conclude()."""
    checks = check_evidence(state, approved, policy, media_unchanged)
    decisions = review(state, checks, policy)
    ok = {c.evidence_id for c in checks if c.problem is None}
    scan = _scan(state, [e for e in state.evidence if e.evidence_id in ok], approved, policy)
    asked = {o.kind for o in state.objectives}
    overall = overall_result(state, decisions, scan)
    return decisions, Report(
        overall=overall, outcomes=(), summary=SUMMARIES[overall], policy_version=policy.version,
        not_investigated=tuple(k for k in applicable_kinds(state.input.media.media_type) if k not in asked),
        evidence_checks=checks, reviews=tuple(d.review for d in decisions),
        other_signs=tuple(s for s in scan.signs if s.kind not in asked), gaps=scan.gaps)


def conclude(case: Case, registry: ToolRegistry, policy: ClaimPolicy = POLICY) -> InvestigationState:
    """Validate the findings of a stopped case and complete its report. Runs no tool.

    If this is interrupted, calling it again continues where it stopped. Findings that
    were validated already keep their status.
    """
    if case.state.phase is not Phase.STOPPED:
        raise ValueError("the investigation has not stopped yet")
    state = case.state
    approved = approved_tools(registry, [e.tool.tool_id for e in state.evidence] + [t for t, _ in policy.rules])
    decisions, report = assess(state, approved, policy, case.media_is_unchanged())
    for objective, decision in zip(state.objectives, decisions, strict=True):
        finding = state.current_finding(objective.objective_id)
        if finding is None:
            continue
        if earlier := state.validation_of(finding.finding_id):
            if earlier.final_status is not decision.status:
                # A tool, the file or the policy changed while this was interrupted. No report may mix both.
                return case.record(SYSTEM, CaseFailed(error=ErrorInfo(
                    code="validation_changed", message="The evidence is no longer judged as it was before the interruption.")))
            continue
        case.record(SYSTEM, FindingValidated(validation=Validation(
            finding_id=finding.finding_id, final_status=decision.status, policy_version=policy.version,
            reasons=decision.reasons, unresolved_reason=decision.review.unresolved_reason)))
    report = report.model_copy(update={"outcomes": expected_outcomes(case.state)})
    try:
        return case.record(SYSTEM, ReportCompleted(report=report))
    except TraceError:  # larger than one event may be. An incomplete report would hide evidence
        return case.record(SYSTEM, CaseFailed(error=ErrorInfo(
            code="report_too_large", message="The report is too large for the trace.")))
