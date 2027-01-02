"""The investigation loop. It asks, checks, carries out, records, and asks again.

It has no opinion on what to do next: it knows no tool by name and no order of steps. After
every tool run, control goes back to the investigator, who sees the new evidence and may
change the plan. What the loop does decide: what is allowed, and when it has to end.
"""

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.investigation import decision_file
from app.investigation import events as ev
from app.investigation.execution import execute_requested
from app.investigation.investigators.base import (
    ActionSeen,
    Briefing,
    Decision,
    EvidenceSeen,
    Finish,
    InvalidReply,
    Investigator,
    Left,
    OpenTools,
    ToolLine,
    UseTool,
    read_reply,
)
from app.investigation.investigators.rules import RulesInvestigator
from app.investigation.limits import MAX_OBJECTIVES, Budget, from_settings
from app.investigation.models import (
    Action,
    ActionStatus,
    ActorKind,
    ClaimStatus,
    ErrorInfo,
    Finding,
    InvestigationState,
    Limits,
    LoopRun,
    Phase,
    Plan,
    PlannerCall,
    Stop,
    StopReason,
    ToolCall,
    ToolRef,
)
from app.investigation.models import (
    ObjectiveKind as Kind,
)
from app.investigation.policy import POLICY, PROPOSITIONS, applicable_kinds
from app.investigation.storage import SYSTEM, Case
from app.investigation.transitions import TransitionError, apply_event
from app.investigation.validator import approved_tools, assess, conclude
from app.tools.manifest import Manifest
from app.tools.registry import ToolRegistry, ToolUnavailable

logger = logging.getLogger(__name__)

VERSION = "1.1.1"
MAX_LISTED_TOOLS = 12  # with more, the briefing names only their categories
BAD_REPLIES = 2  # in a row: the first may be repaired, the second ends the investigator's control
TRIES = 2  # of the same step, and only if the first one failed for a temporary reason
TEXT_LIMIT = 200  # characters of each text from the file that an investigator sees

_FAILED = (ActionStatus.FAILED, ActionStatus.TIMED_OUT, ActionStatus.INTERRUPTED)


class _Unavailable(Exception):
    pass


def investigate(
    case: Case, registry: ToolRegistry, investigator: Investigator | None = None, *,
    limits: Limits | None = None, cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> InvestigationState:
    """Investigate an open case until it is completed. Blocks: in async code, use a thread.

    Continues a case that was interrupted: everything needed is in its trace. Without an
    `investigator`, the rules investigate. If another one fails, the rules take over, and the
    trace and the report say so.
    """
    rules = RulesInvestigator()
    current = investigator or rules
    if case.state.controller.kind is ActorKind.RULES and case.state.controller.name == rules.actor.name:
        current = rules  # also if they took over before an interruption
    elif case.state.controller != current.actor and case.state.phase is Phase.INVESTIGATING:
        raise ValueError("another investigator is in control of this case")

    if case.state.phase is Phase.INVESTIGATING:
        budget = Budget(limits or from_settings(), case.state, clock)
        media_type = case.state.input.media.media_type
        case.record(SYSTEM, ev.LoopStarted(run=LoopRun(
            loop_version=VERSION, policy_version=POLICY.version, limits=budget.limits, dropped_bytes=case.dropped_bytes,
            tools=tuple(_reference(registry, m) for m in registry.available(media_type)))))
        case.dropped_bytes = 0
        decision_file.complete(case)  # by the one who decided it, so before control can change
        if case.state.controller != current.actor:
            case.record(SYSTEM, ev.ControlChanged(controller=rules.actor, reason="The rules have a new version."))
    while case.state.phase is Phase.INVESTIGATING:
        if cancelled():
            _stop(case, StopReason.CANCELLED, "The investigation was cancelled.")
        elif budget.seconds_left() <= 0:
            _stop(case, StopReason.LIMIT_REACHED, f"The limit of {budget.limits.seconds} seconds was reached.")
        elif not budget.planner_calls_left(case.state):
            _stop(case, StopReason.LIMIT_REACHED, f"The limit of {budget.limits.planner_calls} planner calls was reached.")
        else:
            current = _step(case, registry, budget, current, rules)
    if case.state.phase is Phase.STOPPED:
        conclude(case, registry)
    return case.state


def _reference(registry: ToolRegistry, manifest: Manifest) -> ToolRef:
    try:
        fingerprint = registry.verified(manifest.id).fingerprint
    except ToolUnavailable:
        fingerprint = None  # it changed since the start. The gate will refuse it
    return ToolRef(tool_id=manifest.id, version=manifest.version, fingerprint=fingerprint)


def _stop(case: Case, reason: StopReason, explanation: str, actor=SYSTEM) -> None:
    case.record(actor, ev.InvestigationStopped(stop=Stop(reason=reason, explanation=explanation)))


# ── One step ─────────────────────────────────────────────────────────


def _step(
    case: Case, registry: ToolRegistry, budget: Budget, current: Investigator, rules: Investigator,
) -> Investigator:
    """One question, one reply, and at most one tool run. Returns who is in control afterwards."""
    question = _brief(case.state, registry, budget).model_dump_json()
    asked_at, reply = time.monotonic(), None

    def answered(outcome: str, **fields) -> ev.PlannerAnswered:
        return ev.PlannerAnswered(call=PlannerCall(
            planner=current.actor, outcome=outcome, input_sha256=_sha256(question),
            output_sha256=_sha256(reply) if isinstance(reply, str) else None,
            duration_ms=int((time.monotonic() - asked_at) * 1000), **fields))

    try:
        # A copy of its own, so that nothing it does to it can reach the case.
        reply = _ask(current, Briefing.model_validate_json(question), budget.seconds_left())
        decision = read_reply(reply)
        payloads = _payloads(decision, case.state, registry, budget)
    except TimeoutError:
        case.record(SYSTEM, answered("unavailable", error=ErrorInfo(
            code="no_time_left", message="No reply came before the time was used up.")))
        return current  # the loop ends the investigation
    except _Unavailable as exc:
        case.record(SYSTEM, answered("unavailable", error=ErrorInfo(
            code="planner_unavailable", message="The investigator did not answer.")))
        logger.warning("Investigator %s failed: %s", current.actor.name, exc)
        return _take_over(case, current, rules, "It did not answer.")
    except InvalidReply as exc:
        case.record(SYSTEM, answered("rejected", error=ErrorInfo(code=exc.code, message=exc.message)))
        if _bad_replies(case.state) < BAD_REPLIES:
            return current  # the next briefing says what was wrong
        return _take_over(case, current, rules, f"{BAD_REPLIES} replies in a row could not be used.")

    next_step = [p for p in payloads if isinstance(p, ev.ToolRequested | ev.InvestigationStopped)]
    decision_file.record(
        case, answered("accepted", opened=decision.next.name if isinstance(decision.next, OpenTools) else None),
        [p for p in payloads if p not in next_step])
    for payload in next_step:
        by_code = isinstance(payload, ev.InvestigationStopped) and payload.stop.reason is StopReason.LIMIT_REACHED
        case.record(SYSTEM if by_code else current.actor, payload)
    if isinstance(decision.next, UseTool):
        _carry_out(case, registry, budget)
    return current


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _ask(investigator: Investigator, briefing: Briefing, seconds: float) -> object:
    """Wait for the reply, but never longer than the investigation may last."""
    answer: list[object] = []
    problem: list[BaseException] = []

    def run() -> None:
        try:
            answer.append(investigator.decide(briefing))
        except BaseException as exc:  # whatever happened, it did not answer
            problem.append(exc)

    thread = threading.Thread(target=run, name="investigator", daemon=True)
    thread.start()
    thread.join(seconds)
    if answer:
        return answer[0]
    if problem:
        raise _Unavailable(type(problem[0]).__name__)  # never its text: it can hold an address or a key
    raise TimeoutError


def _bad_replies(state: InvestigationState) -> int:
    """How many of the last replies in a row were refused, all from the one in control."""
    count = 0
    for call in reversed(state.planner_calls):
        if call.outcome != "rejected" or call.planner != state.controller:
            break
        count += 1
    return count


def _take_over(case: Case, current: Investigator, rules: Investigator, why: str) -> Investigator:
    if current.actor == rules.actor:
        _stop(case, StopReason.INVALID_REPLIES, f"The rules could not continue. {why}")
        return current
    case.record(SYSTEM, ev.ControlChanged(controller=rules.actor, reason=f"Degraded mode: the rules take over. {why}"))
    return rules


# ── What the investigator is told ────────────────────────────────────


def _failing_tools(actions: tuple[Action, ...]) -> set[str]:
    """Tools whose last runs in this case all failed, as often as one step may be tried."""
    failing = set()
    for tool_id in {a.call.tool_id for a in actions}:
        runs = [a.status for a in actions if a.call.tool_id == tool_id and a.status is not ActionStatus.REFUSED]
        if len(runs) >= TRIES and all(s in _FAILED for s in runs[-TRIES:]):
            failing.add(tool_id)
    return failing


def _brief(state: InvestigationState, registry: ToolRegistry, budget: Budget) -> Briefing:
    """Only what is needed to decide. No path, file name, case ID, hash or fingerprint."""
    media = state.input.media
    failing = _failing_tools(state.actions)
    usable = [m for m in registry.available(media.media_type) if m.id not in failing]
    opened = {c.opened for c in state.planner_calls if c.opened}
    detailed = (opened | {a.call.tool_id for a in state.actions}
                | {s.tool_id for s in (state.plan.steps if state.plan else ()) if s.tool_id})
    few = len(usable) <= MAX_LISTED_TOOLS
    kinds = (*applicable_kinds(media.media_type), Kind.MEASURABLE_PROPERTY, Kind.OUTSIDE_CONTEXT, Kind.OTHER)
    last = state.planner_calls[-1] if state.planner_calls else None
    repair = last.error.message if last and last.outcome == "rejected" and last.planner == state.controller else None
    return Briefing(
        mode=state.input.mode, statements=state.input.statements, media_type=media.media_type,
        size_bytes=media.size_bytes, facts=media.facts, kinds={k: PROPOSITIONS[k] for k in kinds},
        objectives=state.objectives, next_objective=f"obj-{len(state.objectives) + 1}", plan=state.plan,
        tools=tuple(
            ToolLine(tool_id=m.id, version=m.version, category=m.category, summary=m.summary,
                     arguments={k: a.model_dump(mode="json") for k, a in m.arguments.items()} if m.id in detailed else None)
            for m in usable if few or m.id in detailed or m.category in opened),
        categories={} if few else {c: sum(m.category == c for m in usable) for c in sorted({m.category for m in usable})},
        actions=tuple(ActionSeen(
            action_id=a.call.action_id, tool_id=a.call.tool_id, arguments=a.call.arguments,
            objective_ids=a.call.objective_ids, status=a.status, error=a.error, evidence_ids=a.evidence_ids)
            for a in state.actions),
        evidence=tuple(EvidenceSeen(
            evidence_id=e.evidence_id, action_id=e.action_id, tool_id=e.tool.tool_id, version=e.tool.version,
            independence_group=e.independence_group, strength=e.strength, values=e.values, limits=e.limits,
            text_from_file={k: v[:TEXT_LIMIT] for k, v in e.untrusted_text.items()}) for e in state.evidence),
        assessments=state.links,
        findings=tuple(f for o in state.objectives if (f := state.current_finding(o.objective_id))),
        left=Left(tool_calls=budget.tool_calls_left(state), planner_calls=budget.planner_calls_left(state),
                  seconds=int(budget.seconds_left())),
        problem=repair)


# ── What it may do ───────────────────────────────────────────────────


def _payloads(decision: Decision, state: InvestigationState, registry: ToolRegistry, budget: Budget) -> list:
    """The events that a decision asks for, tried out in order on a copy of the state.

    So an invalid part refuses the whole reply, and nothing of it is recorded.
    """
    step, payloads = decision.next, [ev.ObjectiveAdded(objective=o) for o in decision.objectives]
    if len(state.objectives) + len(decision.objectives) > MAX_OBJECTIVES:
        raise InvalidReply("too_many_objectives", f"A case can have {MAX_OBJECTIVES} objectives.")
    seen = [(o.kind, o.source, o.check) for o in (*state.objectives, *decision.objectives)]
    if any(x in seen[:n] for n, x in enumerate(seen)):
        raise InvalidReply("repeated_objective", "The same objective was added twice.")
    payloads += [ev.EvidenceAssessed(link=link) for link in decision.assessments]
    if decision.plan:
        payloads.append(ev.PlanSet(plan=Plan(version=len(state.plans) + 1, **dict(decision.plan))))
    payloads += [ev.FindingProposed(finding=Finding(finding_id=f"find-{len(state.findings) + n}", **dict(f)))
                 for n, f in enumerate(_checked(decision.findings), start=1)]
    match step:
        case UseTool():
            plan = decision.plan or state.plan
            planned = next((s for s in plan.steps if s.step_id == step.step_id), None) if plan else None
            if planned is None or planned.tool_id not in (None, step.tool_id) or planned.objective_id not in step.objective_ids:
                raise InvalidReply("not_in_plan", "The tool call does not fit the named step of the current plan.")
            payloads.append(ev.ToolRequested(call=ToolCall(
                action_id=f"act-{len(state.actions) + 1}", step_id=step.step_id, objective_ids=step.objective_ids,
                tool_id=step.tool_id, arguments=step.arguments, reason=step.reason)))
        case OpenTools():
            usable = registry.available(state.input.media.media_type)
            if step.name not in {m.id for m in usable} | {m.category for m in usable}:
                raise InvalidReply("unknown_name", "There is no usable tool or category with this name.")
        case Finish():
            if not (state.objectives or decision.objectives):
                raise InvalidReply("no_objective", "An investigation cannot end before it has an objective.")
            if step.reason == "limit_reached" and budget.tool_calls_left(state) and budget.planner_calls_left(state) > 1:
                raise InvalidReply("no_limit_reached", "No limit prevents a next step.")
            payloads.append(ev.InvestigationStopped(stop=Stop(reason=step.reason, explanation=step.explanation)))

    trial = state
    for payload in payloads:
        by_code = isinstance(payload, ev.InvestigationStopped) and payload.stop.reason is StopReason.LIMIT_REACHED
        try:
            event = ev.TraceEvent(
                case_id=state.case_id, seq=trial.last_seq + 1, at=datetime.now(UTC), previous_hash=None, payload=payload,
                actor=SYSTEM if by_code else state.controller)
            trial = apply_event(trial, event)
        except TransitionError as exc:
            raise InvalidReply("not_allowed", f"{payload.type}: {exc}") from exc
    if isinstance(step, Finish) and step.reason == "enough_evidence":
        _check_enough(trial, registry)
    return payloads


def _check_enough(state: InvestigationState, registry: ToolRegistry) -> None:
    """Nobody may stop with "enough evidence" while the validator would leave an objective open."""
    decisions, _ = assess(state, approved_tools(registry, [e.tool.tool_id for e in state.evidence]))
    still_open = [d.review.objective_id for d in decisions if d.status in (None, ClaimStatus.UNRESOLVED)]
    if still_open:
        raise InvalidReply("not_enough_evidence", f"These objectives are still unresolved: {', '.join(still_open)}. "
                           "If no step can help, finish with 'no_useful_step'.")


def _checked(findings: tuple) -> tuple:
    for finding in findings:
        if finding.status != "unresolved" and not finding.evidence_ids:
            raise InvalidReply("no_evidence", "A finding that is not 'unresolved' must cite evidence.")
    return findings


def _carry_out(case: Case, registry: ToolRegistry, budget: Budget) -> None:
    """Refuse the requested call, or hand it to the gate and the isolated runner."""
    action = case.state.open_action
    refusal = _refusal(case.state, action, budget)
    if refusal:
        case.record(SYSTEM, ev.ToolRefused(action_id=action.call.action_id, error=refusal))
        return
    execute_requested(case, registry, budget.for_tool())
    done = case.state.actions[-1]
    if done.status is ActionStatus.SUCCEEDED or (done.status in _FAILED and done.error.code not in _NOT_THE_TOOLS_FAULT):
        registry.note_run(action.call.tool_id, case.state.input.media.sha256, done.status is ActionStatus.SUCCEEDED)


_NOT_THE_TOOLS_FAULT = {"media_changed", "no_time_left", "interrupted"}


def _refusal(state: InvestigationState, action: Action, budget: Budget) -> ErrorInfo | None:
    call = action.call
    if sum(a.status is not ActionStatus.REFUSED for a in state.actions) > budget.limits.tool_calls:
        return ErrorInfo(code="tool_call_limit", message=f"All {budget.limits.tool_calls} tool calls are used.")
    earlier = [a for a in state.actions[:-1] if (a.call.tool_id, _same(a.call.arguments)) == (call.tool_id, _same(call.arguments))]
    if earlier and not (len(earlier) < TRIES and earlier[-1].error and earlier[-1].error.retryable):
        last = earlier[-1]
        return ErrorInfo(code="repeated_step", message=f"This step was done in {last.call.action_id}. Its result was: {last.status}.")
    if call.tool_id in _failing_tools(state.actions[:-1]):
        return ErrorInfo(code="tool_keeps_failing", message="This tool failed too often in this case.")
    return None


def _same(arguments: dict) -> str:
    """Equal for equal arguments, however the numbers are written."""
    def plain(value: object) -> object:
        match value:
            case bool() | str() | None:
                return [type(value).__name__, value]
            case int() | float():
                return float(value) if abs(value) < 2**53 else str(value)
            case list():
                return [plain(v) for v in value]
            case dict():
                return {k: plain(v) for k, v in value.items()}
    return json.dumps(plain(arguments), sort_keys=True)
