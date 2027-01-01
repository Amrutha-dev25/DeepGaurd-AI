"""The only way state changes: apply_event(state, event) returns the next state.

It is a pure function: no clock, no files, no randomness, no tools, no model. The
same events therefore always give the same state. A step that is not allowed raises
TransitionError and changes nothing.
"""

from collections.abc import Callable

from app.investigation import events as ev
from app.investigation.models import (
    Action,
    ActionStatus,
    ActorKind,
    ClaimStatus,
    FromEvidence,
    FromFact,
    FromStatement,
    InvestigationState,
    Outcome,
    Phase,
    StopReason,
)


class TransitionError(ValueError):
    """The event does not fit the current state."""


def _require(condition: object, message: str) -> None:
    if not condition:
        raise TransitionError(message)


def _new_id(value: str, prefix: str, existing: int) -> None:
    _require(value == f"{prefix}-{existing + 1}", f"expected {prefix}-{existing + 1}, got {value}")


def _objective_ids(state: InvestigationState) -> set[str]:
    return {o.objective_id for o in state.objectives}


def _evidence_ids(state: InvestigationState) -> set[str]:
    return {e.evidence_id for e in state.evidence}


def _control_changed(state, p: ev.ControlChanged, _):
    _require(p.controller != state.controller, "this investigator is already in control")
    _require(state.open_action is None, "a tool call is still open")
    return {"controller": p.controller}


def _model_called(state, p: ev.ModelCalled, _):
    _require(p.call.model.kind is ActorKind.MODEL, "only a model can be called")
    return {"model_calls": (*state.model_calls, p.call)}


def _loop_started(state, p: ev.LoopStarted, _):
    _require(state.open_action is None, "a tool call is still open")
    return {"runs": (*state.runs, p.run)}


def _planner_answered(state, p: ev.PlannerAnswered, _):
    _require(state.open_action is None, "a tool call is still open")
    _require(p.call.planner == state.controller, "this investigator is not in control")
    return {"planner_calls": (*state.planner_calls, p.call)}


def _objective_added(state, p: ev.ObjectiveAdded, _):
    _new_id(p.objective.objective_id, "obj", len(state.objectives))
    _require(set(p.objective.conflicts_with) <= _objective_ids(state), "it conflicts with an unknown objective")
    match p.objective.source:
        case FromStatement(index=index, quote=quote):
            _require(index < len(state.input.statements), "the quoted statement does not exist")
            _require(quote in state.input.statements[index], "the quote is not in the user's statement")
        case FromFact(fact=fact):
            _require(fact in state.input.media.facts, f"intake recorded no fact '{fact}'")
        case FromEvidence(evidence_id=evidence_id):
            _require(evidence_id in _evidence_ids(state), f"unknown evidence {evidence_id}")
    return {"objectives": (*state.objectives, p.objective)}


def _plan_set(state, p: ev.PlanSet, _):
    plan = p.plan
    _require(plan.version == len(state.plans) + 1, f"expected plan version {len(state.plans) + 1}")
    step_ids = [s.step_id for s in plan.steps]
    _require(len(step_ids) == len(set(step_ids)), "a step ID is used twice")
    _require({s.objective_id for s in plan.steps} <= _objective_ids(state), "a step names an unknown objective")
    if plan.version == 1:
        _require(plan.triggered_by is None, "the first plan has no trigger")
    else:
        closed = {a.call.action_id for a in state.actions if a is not state.open_action}
        _require(plan.triggered_by in closed, "a revised plan must name the tool call that caused it")
    return {"plans": (*state.plans, plan)}


def _tool_requested(state, p: ev.ToolRequested, _):
    _require(state.plan, "a plan is needed before the first tool call")
    _require(state.open_action is None, "the previous tool call is still open")
    _new_id(p.call.action_id, "act", len(state.actions))
    _require(set(p.call.objective_ids) <= _objective_ids(state), "the call names an unknown objective")
    if p.call.step_id:
        _require(p.call.step_id in {s.step_id for s in state.plan.steps}, "the step is not in the current plan")
    return {"actions": (*state.actions, Action(call=p.call))}


def _update_action(state, action_id: str, expected: ActionStatus, **changes):
    action = state.open_action
    _require(action and action.call.action_id == action_id, f"{action_id} is not the open tool call")
    _require(action.status is expected, f"{action_id} is '{action.status}', not '{expected}'")
    return (*state.actions[:-1], action.model_copy(update=changes))


def _tool_accepted(state, p: ev.ToolAccepted, _):
    actions = _update_action(state, p.action_id, ActionStatus.REQUESTED, status=ActionStatus.RUNNING, tool=p.tool)
    _require(p.tool.tool_id == actions[-1].call.tool_id, "a different tool was accepted than requested")
    return {"actions": actions}


def _tool_refused(state, p: ev.ToolRefused, _):
    return {"actions": _update_action(
        state, p.action_id, ActionStatus.REQUESTED, status=ActionStatus.REFUSED, error=p.error)}


def _tool_finished(state, p: ev.ToolFinished, _):
    actions = _update_action(
        state, p.action_id, ActionStatus.RUNNING, status=p.status, error=p.error, attempts=p.attempts,
        duration_ms=p.duration_ms, artifacts=p.artifacts, evidence_ids=tuple(e.evidence_id for e in p.evidence))
    for offset, item in enumerate(p.evidence):
        _new_id(item.evidence_id, "ev", len(state.evidence) + offset)
        _require(item.case_id in (None, state.case_id), "the evidence belongs to another case")
        _require(item.action_id == p.action_id, "the evidence names another tool call")
        _require(item.tool == actions[-1].tool, "the evidence names another tool or version than the one that ran")
        _require(item.media_sha256 == state.input.media.sha256, "the evidence is about another file")
    return {"actions": actions, "evidence": (*state.evidence, *p.evidence)}


def _evidence_assessed(state, p: ev.EvidenceAssessed, _):
    link = p.link
    _require(link.evidence_id in _evidence_ids(state), f"unknown evidence {link.evidence_id}")
    _require(link.objective_id in _objective_ids(state), f"unknown objective {link.objective_id}")
    # A new assessment of the same pair replaces the old one. The trace keeps both.
    others = (x for x in state.links if (x.evidence_id, x.objective_id) != (link.evidence_id, link.objective_id))
    return {"links": (*others, link)}


def _finding_proposed(state, p: ev.FindingProposed, _):
    finding = p.finding
    _new_id(finding.finding_id, "find", len(state.findings))
    _require(finding.objective_id in _objective_ids(state), f"unknown objective {finding.objective_id}")
    _require(set(finding.evidence_ids) <= _evidence_ids(state), "the finding cites evidence that does not exist")
    return {"findings": (*state.findings, finding)}


_INVESTIGATOR_STOPS = {StopReason.ENOUGH_EVIDENCE, StopReason.NO_USEFUL_STEP}


def _investigation_stopped(state, p: ev.InvestigationStopped, actor):
    by_code = actor.kind is ActorKind.CODE
    _require(by_code != (p.stop.reason in _INVESTIGATOR_STOPS), f"'{actor.kind}' cannot stop with '{p.stop.reason}'")
    _require(state.open_action is None, "a tool call is still open")
    return {"stop": p.stop, "phase": Phase.STOPPED}


def _finding_validated(state, p: ev.FindingValidated, _):
    v = p.validation
    finding = next((f for f in state.findings if f.finding_id == v.finding_id), None)
    _require(finding, f"unknown finding {v.finding_id}")
    _require(state.current_finding(finding.objective_id) is finding, "a later finding replaced this one")
    _require(state.validation_of(v.finding_id) is None, f"{v.finding_id} is already validated")
    _require(v.final_status in (finding.status, ClaimStatus.UNRESOLVED), "validation can only lower a status")
    _require(v.final_status is finding.status or v.reasons, "a lowered status needs a reason")
    return {"validations": (*state.validations, v)}


def expected_outcomes(state: InvestigationState) -> tuple[Outcome, ...]:
    """What the validated findings establish. Anything else is unresolved."""
    outcomes = []
    for objective in state.objectives:
        finding = state.current_finding(objective.objective_id)
        validation = finding and state.validation_of(finding.finding_id)
        outcomes.append(Outcome(
            objective_id=objective.objective_id,
            status=validation.final_status if validation else ClaimStatus.UNRESOLVED,
            finding_id=finding.finding_id if finding else None))
    return tuple(outcomes)


def _report_completed(state, p: ev.ReportCompleted, _):
    current = [f for o in state.objectives if (f := state.current_finding(o.objective_id))]
    _require(all(state.validation_of(f.finding_id) for f in current), "a finding is not validated yet")
    _require(p.report.outcomes == expected_outcomes(state), "the report differs from the validated findings")
    investigated = {o.kind for o in state.objectives}
    _require(not investigated & set(p.report.not_investigated), "an investigated kind is listed as not investigated")
    if p.report.policy_version:
        _require([c.evidence_id for c in p.report.evidence_checks] == [e.evidence_id for e in state.evidence],
                 "the report does not cover each evidence record exactly once")
        _require([r.objective_id for r in p.report.reviews] == [o.objective_id for o in state.objectives],
                 "the report does not review each objective exactly once")
        accepted = {c.evidence_id for c in p.report.evidence_checks if c.problem is None}
        used = {w.evidence_id for r in p.report.reviews for w in r.evidence} | {
            s.evidence_id for s in p.report.other_signs}
        _require(used <= accepted, "the report uses evidence that was not accepted")
    return {"report": p.report, "phase": Phase.COMPLETED}


def _case_failed(state, p: ev.CaseFailed, _):
    return {"failure": p.error, "phase": Phase.FAILED}


_BOTH = (Phase.INVESTIGATING, Phase.STOPPED)
_DURING = (Phase.INVESTIGATING,)
_AFTER = (Phase.STOPPED,)

# event -> (phases in which it is allowed, what it changes)
_HANDLERS: dict[type, tuple[tuple[Phase, ...], Callable[..., dict]]] = {
    ev.ControlChanged: (_DURING, _control_changed),
    ev.ModelCalled: (_DURING, _model_called),
    ev.LoopStarted: (_DURING, _loop_started),
    ev.PlannerAnswered: (_DURING, _planner_answered),
    ev.ObjectiveAdded: (_DURING, _objective_added),
    ev.PlanSet: (_DURING, _plan_set),
    ev.ToolRequested: (_DURING, _tool_requested),
    ev.ToolAccepted: (_DURING, _tool_accepted),
    ev.ToolRefused: (_DURING, _tool_refused),
    ev.ToolFinished: (_DURING, _tool_finished),
    ev.EvidenceAssessed: (_DURING, _evidence_assessed),
    ev.FindingProposed: (_DURING, _finding_proposed),
    ev.InvestigationStopped: (_DURING, _investigation_stopped),
    ev.FindingValidated: (_AFTER, _finding_validated),
    ev.ReportCompleted: (_AFTER, _report_completed),
    ev.CaseFailed: (_BOTH, _case_failed),
}


def apply_event(state: InvestigationState | None, event: ev.TraceEvent) -> InvestigationState:
    """The state after `event`. Pass None as the state for the first event."""
    payload, kind = event.payload, event.actor.kind
    _require(kind in ev.ALLOWED_ACTORS[type(payload)], f"'{kind}' may not write '{payload.type}'")

    if state is None:
        _require(isinstance(payload, ev.CaseOpened), "a trace must begin with case_opened")
        _require(event.seq == 1, "the first event must have number 1")
        return InvestigationState(
            case_id=event.case_id, input=payload.input, controller=payload.controller, last_seq=1,
            last_at=event.at)

    _require(not isinstance(payload, ev.CaseOpened), "the case is already open")
    _require(event.case_id == state.case_id, "the event belongs to another case")
    _require(event.seq == state.last_seq + 1, f"expected event {state.last_seq + 1}, got {event.seq}")
    phases, handler = _HANDLERS[type(payload)]
    _require(state.phase in phases, f"'{payload.type}' is not allowed when the case is '{state.phase}'")
    if kind is not ActorKind.CODE:
        # Nobody else may decide, so a rescue by the rules can never go unnoticed.
        _require(event.actor == state.controller, f"{event.actor.name} is not in control of this case")
    # The pause before the loop starts or continues is not part of the investigation. Clocks can also jump back.
    passed = 0 if isinstance(payload, ev.LoopStarted) else max(0, round((event.at - state.last_at).total_seconds() * 1000))
    return state.model_copy(update={
        **handler(state, payload, event.actor), "last_seq": event.seq, "last_at": event.at,
        "active_ms": state.active_ms + passed})
