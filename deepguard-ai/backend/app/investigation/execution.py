"""Runs one requested tool for a case and writes what happened into its trace.

execute_requested() is the only way in for a tool that was asked for: it passes the
gate first. Nothing here chooses a tool or a next step.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace

from app.investigation.events import ToolAccepted, ToolFinished, ToolRefused
from app.investigation.models import (
    ActionStatus,
    ArtifactRef,
    ErrorInfo,
    Evidence,
    InvestigationState,
    ToolRef,
)
from app.investigation.policy import POLICY
from app.investigation.storage import SYSTEM, Case
from app.tools import gate
from app.tools.contract import RunStatus, ToolOutput, ToolSpec
from app.tools.registry import ToolRegistry
from app.tools.runner import run_isolated

_MEDIA_CHANGED = ErrorInfo(code="media_changed", message="The stored file differs from the one that was submitted.")
_RETRYABLE = {"timeout", "start_timeout", "crashed", "start_failed", "interrupted"}


def _evidence(case: Case, action_id: str, spec: ToolSpec, tool: ToolRef, output: ToolOutput) -> tuple[Evidence, ...]:
    known = len(case.state.evidence)
    return tuple(
        Evidence(
            evidence_id=f"ev-{known + n}", case_id=case.case_id, action_id=action_id, tool=tool, media_sha256=case.state.input.media.sha256,
            evidence_type=spec.evidence_type, independence_group=spec.independence_group,
            strength=POLICY.strength(spec.tool_id, spec.version),  # never from the tool or a model
            validation_report=spec.validation_report,
            values=item.values, untrusted_text=item.untrusted_text, limits=spec.limits)
        for n, item in enumerate(output.observations, start=1))


@dataclass(frozen=True)
class RunLimits:
    """Limits of the investigation. They can only lower those of the tool itself."""

    tool_seconds: float
    tool_memory_mb: int
    total_seconds: float  # for start and run together


def execute_requested(case: Case, registry: ToolRegistry, limits: RunLimits | None = None) -> InvestigationState:
    """Let the gate decide on the tool call that the case is waiting for, then run it.

    A refusal is recorded like any other outcome, and the case goes on.
    """
    action = case.state.open_action
    if action is None or action.status is not ActionStatus.REQUESTED:
        raise ValueError("no tool call is waiting to run")
    try:
        allowed = gate.check(registry, action.call.tool_id, action.call.arguments, case.state.input.media.media_type)
    except gate.Refused as refusal:
        return case.record(SYSTEM, ToolRefused(
            action_id=action.call.action_id, error=ErrorInfo(code=refusal.code, message=refusal.message)))
    spec, total = allowed.spec, None
    if limits:
        spec = replace(spec, timeout_s=min(spec.timeout_s, limits.tool_seconds),
                       memory_mb=min(spec.memory_mb, limits.tool_memory_mb))
        total = limits.total_seconds
    return execute(case, spec, allowed.clean_output, total)


def execute(
    case: Case, spec: ToolSpec, clean_output: Callable[[ToolOutput], ToolOutput] = lambda output: output,
    total_s: float | None = None,
) -> InvestigationState:
    """Internal step without a gate. The app calls it only through execute_requested().

    Runs the tool call that the case is waiting for, and records its outcome.

    Every ending of the tool is recorded: success, failure, timeout or crash. Only
    a wrong use of this function raises ValueError.
    """
    action = case.state.open_action
    if action is None or action.status is not ActionStatus.REQUESTED:
        raise ValueError("no tool call is waiting to run")
    if action.call.tool_id != spec.tool_id:
        raise ValueError("this is not the requested tool")
    action_id = action.call.action_id
    tool = ToolRef(tool_id=spec.tool_id, version=spec.version, fingerprint=spec.fingerprint())

    if not case.media_is_unchanged():
        return case.record(SYSTEM, ToolRefused(action_id=action_id, error=_MEDIA_CHANGED))
    case.record(SYSTEM, ToolAccepted(action_id=action_id, tool=tool))

    def failed(status: RunStatus, error: ErrorInfo, duration_ms: int = 0) -> InvestigationState:
        return case.record(SYSTEM, ToolFinished(
            action_id=action_id, status=status.value, error=error, duration_ms=duration_ms))

    try:
        work_dir = case.new_work_dir(action_id)
        result = run_isolated(spec, case.media_path, work_dir, case.storage_root, action.call.arguments, total_s)
        if result.status is not RunStatus.SUCCEEDED:
            return failed(result.status, ErrorInfo(
                code=result.error_code, message=result.error_message, retryable=result.error_code in _RETRYABLE),
                result.duration_ms)
        if not case.media_is_unchanged():
            return failed(RunStatus.FAILED, _MEDIA_CHANGED, result.duration_ms)
        try:
            output = clean_output(result.output)
            artifacts: tuple[ArtifactRef, ...] = tuple(
                case.store_artifact(work_dir / a.file, a.media_type) for a in output.artifacts)
            return case.record(SYSTEM, ToolFinished(
                action_id=action_id, status="succeeded", evidence=_evidence(case, action_id, spec, tool, output),
                artifacts=artifacts, duration_ms=result.duration_ms))
        except ValueError:  # not what the manifest promises, too large for the trace, or text that UTF-8 cannot hold
            return failed(RunStatus.FAILED, ErrorInfo(
                code="invalid_result", message="The result could not be stored in the trace."), result.duration_ms)
    except BaseException:
        # This thread was stopped, or storage failed. Leave no tool call open if possible.
        if case.state.open_action:
            failed(RunStatus.INTERRUPTED, ErrorInfo(
                code="interrupted", message="The tool run was stopped before it ended.", retryable=True))
        raise
    finally:
        case.clear_work()
