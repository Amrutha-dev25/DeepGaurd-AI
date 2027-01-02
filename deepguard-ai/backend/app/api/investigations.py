"""The investigation API: hands requests to the service, and its answers to the user.

Nothing is decided here about evidence. Every error becomes a fixed sentence and a code:
no text of an exception, no path and no part of the request gets into an answer.
Who may call this is decided before, in local_only.py.
"""

import logging
from collections.abc import Callable
from typing import Annotated, Any

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from app.api.local_only import PREFIX
from app.api.routes import _internal_error, limiter
from app.core.config import settings
from app.investigation.intake import NOT_CHECKED, IntakeError
from app.investigation.models import InputMode, StopReason
from app.investigation.report import CaseReport, ReportError
from app.investigation.service import (
    CaseState,
    CaseStatus,
    InvestigationService,
    ServiceBusy,
    ServiceStopped,
)
from app.investigation.storage import CaseNotFound, CaseStore, StorageInUse
from app.investigation.trace import TraceError
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

MAX_STATEMENTS = 10
RETRY_SECONDS = 60
_FIELDS = {"file", "mode", "statements"}


class Problem(Exception):
    def __init__(self, status: int, code: str, detail: str, retry: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.answer = JSONResponse({"detail": detail, "code": code}, status_code=status,
                                   headers={"Retry-After": str(RETRY_SECONDS)} if retry else None)


UNAVAILABLE = (503, "unavailable", "Investigations are not available at the moment.")
NOT_FOUND = (404, "not_found", "There is no such investigation. It may have been deleted.")


class _Route(APIRoute):
    """Turns every error of these routes into an answer that says nothing private."""

    def get_route_handler(self) -> Callable:
        handle = super().get_route_handler()

        async def safely(request: Request) -> Any:
            try:
                return await handle(request)
            except Problem as exc:
                request.scope["deepguard_code"] = exc.code  # for the log
                return exc.answer
            except RequestValidationError as exc:  # the standard answer would repeat what was sent
                known = _FIELDS & {str(e["loc"][1]) for e in exc.errors() if len(e["loc"]) > 1}
                return Problem(422, "invalid_request", f"Missing or not valid: {', '.join(sorted(known)) or 'the request'}.").answer
            except HTTPException:  # Starlette's: FastAPI's own class does not cover all of them
                raise
            except Exception as exc:
                raise _internal_error("The request could not be completed.") from exc

        return safely


router = APIRouter(prefix=f"{PREFIX}/investigations", tags=["investigations"], route_class=_Route)


# ── Start and stop with the app ──────────────────────────────────────


def start_service() -> InvestigationService | None:
    """None if it cannot run. The rest of the app works without it."""
    if not settings.investigations_enabled:
        logger.info("investigations_switched_off")
        return None
    try:
        service = InvestigationService(CaseStore(), ToolRegistry())
        service.start()
    except StorageInUse:
        logger.error("investigations_unavailable", extra={"code": "storage_in_use"})
    except Exception:
        logger.exception("investigations_unavailable", extra={"code": "start_failed"})
    else:
        return service
    return None


def _service(request: Request) -> InvestigationService:
    service = getattr(request.app.state, "investigations", None)
    if service is None:
        raise Problem(*UNAVAILABLE)
    return service


# ── What the user sees ───────────────────────────────────────────────


class CaseError(BaseModel):
    code: str
    message: str


class CaseView(BaseModel):
    case_id: str
    state: CaseState
    position: int | None = None
    stop_reason: StopReason | None = None
    error: CaseError | None = None


def _view(status: CaseStatus) -> CaseView:
    error = CaseError(code=status.error.code, message=status.error.message) if status.error else None
    return CaseView(case_id=status.case_id, state=status.state, position=status.position,
                    stop_reason=status.stop_reason, error=error)


# Named one by one, so that a new field of the report stays private until somebody adds it here.
# Left out: fingerprints of tools, references into the trace, file names of our documentation.
_REPORT = dict.fromkeys(("case_id", "media_sha256", "media_type", "size_bytes", "measured_at_intake", "mode", "statements", "conducted", "overall", "summary", "other_signs", "tools", "unresolved_questions", "not_investigated", "incomplete_checks", "limits", "stop_reason", "deciders", "policy_version"), True) | {
    "objectives": {"__all__": {
        "objective_id", "kind", "proposition", "label", "asked_because", "conflicts_with", "conflict_reasons", "embedded",
        "user_words", "status", "wording", "reason", "reason_text", "confidence", "lowered", "decisions", "supporting",
        "contradicting", "other", "passed_over"}},
    "evidence": {"__all__": {
        "evidence_id", "tool_id", "tool_version", "action_id", "arguments", "duration_ms", "evidence_type", "strength",
        "independence_group", "values", "untrusted_text", "limits", "relations", "validation", "problem"}},
}


def public_report(report: CaseReport) -> dict[str, Any]:
    return report.model_dump(mode="json", include=_REPORT)


_NO_REPORT = {
    CaseState.QUEUED: "The investigation has not started yet.",
    CaseState.RUNNING: "The investigation is still running.",
    CaseState.CANCELLING: "The investigation is being cancelled.",
    CaseState.FAILED: "The investigation failed, so there is no report.",
    CaseState.INTERRUPTED: "The investigation was interrupted. It continues after the next start of the app.",
    CaseState.UNREADABLE: "The stored investigation is damaged, so there is no report.",
}


# ── Routes ───────────────────────────────────────────────────────────


@router.post("", status_code=202, response_model=CaseView)
@limiter.limit("20/minute")
async def submit(
    request: Request,
    file: Annotated[UploadFile, File()],
    mode: Annotated[InputMode, Form()] = InputMode.MEDIA_ONLY,
    statements: Annotated[list[str], Form(max_length=MAX_STATEMENTS)] = [],
) -> CaseView:
    """Check a file and queue its investigation. Nothing is sent to an external service."""
    service = _service(request)
    form = await request.form()
    if set(form) - _FIELDS or len(form.getlist("file")) != 1 or len(form.getlist("mode")) > 1:
        raise Problem(422, "invalid_request", "Send one file, one mode and the statements, and nothing else.")
    try:
        # Waiting uploads get threads of their own, so that they cannot keep other requests waiting.
        # The service lets only as many wait as its queue holds.
        case_id = await to_thread.run_sync(
            service.submit, file.file, mode, tuple(statements), limiter=CapacityLimiter(1))
    except IntakeError as exc:
        if str(exc) == NOT_CHECKED:  # says nothing about the file
            raise Problem(503, "check_not_started", NOT_CHECKED, retry=True) from exc
        raise Problem(400, "file_refused", str(exc)) from exc  # its messages are written for the user
    except ServiceBusy as exc:
        raise Problem(503, "queue_full", "Too many investigations are waiting. Please try again later.", retry=True) from exc
    except ServiceStopped as exc:
        raise Problem(*UNAVAILABLE) from exc
    if await request.is_disconnected():
        # Nobody learns the case ID any more, so nobody could read or cancel it.
        await to_thread.run_sync(service.cancel, case_id)
    return _view(await to_thread.run_sync(service.status, case_id))


@router.get("/{case_id}", response_model=CaseView)
def status(request: Request, case_id: str) -> CaseView:
    try:
        return _view(_service(request).status(case_id))
    except CaseNotFound as exc:
        raise Problem(*NOT_FOUND) from exc


@router.post("/{case_id}/cancel", response_model=CaseView)
def cancel(request: Request, case_id: str) -> CaseView:
    """End it with what was found so far. An investigation that has ended stays as it is."""
    try:
        return _view(_service(request).cancel(case_id))
    except CaseNotFound as exc:
        raise Problem(*NOT_FOUND) from exc


@router.get("/{case_id}/report")
def report(request: Request, case_id: str) -> dict[str, Any]:
    service = _service(request)
    try:
        state = service.status(case_id).state
        if state is not CaseState.COMPLETED:
            raise Problem(409, state.value, _NO_REPORT[state])
        return public_report(service.report(case_id))
    except (CaseNotFound, FileNotFoundError) as exc:  # also if it is deleted at this moment
        raise Problem(*NOT_FOUND) from exc
    except (TraceError, ReportError) as exc:
        raise Problem(409, "no_report", "There is no readable report for this investigation.") from exc
