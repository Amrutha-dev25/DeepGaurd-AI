"""Accepts investigations, runs a few at a time, and tidies up after them.

    submit() ─► intake ─► waiting ─► a worker runs the loop ─► media deleted, trace kept

The queue is only a list of case IDs in memory. What is really known about a case is in its
trace, so after a restart start() finds the unfinished cases on disk and queues them again.

This module decides nothing about evidence, and has no opinion on the next step of a case:
that is loop.py. The API is app/api/investigations.py. The limits are described in docs/SERVICE.md.
"""

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import IO

from app.core import logs
from app.core.config import settings
from app.investigation.events import CaseFailed
from app.investigation.intake import open_case
from app.investigation.investigators.rules import RulesInvestigator
from app.investigation.loop import investigate
from app.investigation.models import ErrorInfo, InputMode, Phase, StopReason
from app.investigation.report import CaseReport, ReportError, build_report
from app.investigation.storage import (
    ENDED,
    SYSTEM,
    Case,
    CaseBusy,
    CaseNotFound,
    CaseStore,
)
from app.investigation.trace import TraceError, UnfinishedLine, iter_trace
from app.tools.health import check_health
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

CLEAN_UP_SECONDS = 3600
INTAKE_WAIT_SECONDS = 60  # one file is checked at a time. Others wait this long for their turn
STOP_SECONDS = 45  # a tool may run for 30 s by default, and ending its process takes a moment


class ServiceBusy(RuntimeError):
    """Too much is waiting already. Nothing was stored, and the user can try again later."""


class ServiceStopped(RuntimeError):
    """The service was not started, or is shutting down. Nothing was stored."""


class _Paused(Exception):
    """The backend stops. The case is left as it is, and continues after the next start."""


class CaseState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"  # a running tool ends first
    COMPLETED = "completed"  # with a report, also after a cancellation or a limit
    FAILED = "failed"
    INTERRUPTED = "interrupted"  # nobody works on it. It continues after the next start
    UNREADABLE = "unreadable"  # its trace is damaged


@dataclass(frozen=True)
class CaseStatus:
    case_id: str
    state: CaseState
    position: int | None = None  # in the queue, from 1
    stop_reason: StopReason | None = None
    error: ErrorInfo | None = None


@dataclass(eq=False)
class _Job:
    case_id: str
    cancelled: threading.Event = field(default_factory=threading.Event)
    running: bool = False


class InvestigationService:
    """One for each backend process. Every method may be called from any thread.

    submit(), cancel(), start() and stop() block. In async code, use asyncio.to_thread.
    """

    def __init__(
        self, store: CaseStore, registry: ToolRegistry, *, workers: int | None = None, queue_size: int | None = None,
    ) -> None:
        self._store, self._registry = store, registry
        self._worker_count = workers or settings.investigation_workers
        self._queue_size = queue_size or settings.investigation_queue_size
        self._changed = threading.Condition()  # guards everything below
        self._accepting = self._stopping = False
        self._jobs: dict[str, _Job] = {}  # waiting and running
        self._queue: deque[_Job] = deque()
        self._arriving = 0  # uploads in intake. Each has a place in the queue already
        self._users = 0  # threads that may touch the storage folder
        self._files_left: set[str] = set()  # ended cases whose media could not be deleted yet
        self._unlock_storage: Callable[[], None] | None = None
        self._intake = threading.Lock()
        self._tools_checked, self._end = threading.Event(), threading.Event()

    # ── Start and stop ───────────────────────────────────────────────

    def start(self) -> None:
        """Queue what the last run left behind, then work. Raises StorageInUse."""
        with self._changed:
            if self._unlock_storage or self._stopping:
                raise RuntimeError("a service can be started once")
            self._unlock_storage = self._store.lock_storage()
            self._users += 1
        try:
            self.clean_up()
            unfinished = self._unfinished()
            with self._changed:
                if self._stopping:
                    return
                for job in unfinished:  # all of them, even if they are more than the queue may hold
                    self._jobs[job.case_id] = job
                    self._queue.append(job)
                for n in range(self._worker_count):
                    threading.Thread(target=self._work, name=f"investigation-{n + 1}", daemon=True).start()
                    self._users += 1
                threading.Thread(target=self._look_after, name="investigation-upkeep", daemon=True).start()
                self._accepting = True
        except BaseException:
            self.stop(0)  # a half-started service does nothing, and gives the storage back
            raise
        finally:
            self._leave()

    def stop(self, timeout: float = STOP_SECONDS) -> bool:
        """Take nothing new, and let running tools end. Returns whether everything ended in time.

        Running and waiting cases are paused, not cancelled and not failed. If a tool needs
        longer, its run is closed as interrupted at the next start, like after a crash.
        """
        with self._changed:
            self._accepting, self._stopping = False, True
            while self._queue:
                del self._jobs[self._queue.popleft().case_id]
            self._end.set()
            self._tools_checked.set()
            self._changed.notify_all()
            ended = self._changed.wait_for(lambda: not self._users, timeout)
            self._unlock_if_unused()
        if not ended:
            logger.warning("service_still_busy", extra={"limit": timeout})
        return ended

    def _enter(self) -> bool:
        with self._changed:
            if self._stopping:
                return False
            self._users += 1
            return True

    def _leave(self) -> None:
        with self._changed:
            self._users -= 1
            self._unlock_if_unused()
            self._changed.notify_all()

    def _unlock_if_unused(self) -> None:
        """Only when no thread can write any more. Until then no other backend may start here."""
        if self._stopping and not self._users and self._unlock_storage:
            self._unlock_storage()
            self._unlock_storage = None

    def _unfinished(self) -> list[_Job]:
        """What the last run left behind, oldest first. Nothing else uses the storage yet."""
        oldest = datetime.now(UTC) - timedelta(days=settings.case_retention_days)
        found = []
        for case_id in self._store.case_ids():
            try:
                with self._store.open(case_id) as case:
                    if case.state.phase in ENDED:
                        self._remove_files(case)  # the backend stopped just before this
                        continue
                    opened, _ = next(iter_trace(self._store.trace_path(case_id)))
                    job = _Job(case_id)
                    if case.cancel_requested:
                        job.cancelled.set()
                # Counted from the upload. Each restart writes to the trace, so its age alone would
                # let a case that always stops the backend come back, and keep its media, for ever.
                if opened.at < oldest:
                    self._store.delete(case_id)
                    logger.warning("case_expired", extra={"case": logs.case_ref(case_id)})
                    continue
            except Exception as exc:  # one damaged case must not keep the others from continuing
                logger.error("case_not_continued", extra={"case": logs.case_ref(case_id), "error": type(exc).__name__})
                continue
            found.append((opened.at, case_id, job))
        if found:
            logger.info("cases_continue", extra={"count": len(found)})
        return [job for *_, job in sorted(found, key=lambda x: x[:2])]

    # ── For the user ─────────────────────────────────────────────────

    def submit(self, source: IO[bytes], mode: InputMode, statements: tuple[str, ...] = ()) -> str:
        """Check and store a file, and queue its investigation. Returns the case ID.

        Raises ServiceBusy before anything is read, and IntakeError if the file is refused.
        """
        with self._changed:
            if not self._accepting:
                raise ServiceStopped("the investigation service is not running")
            if len(self._queue) + self._arriving >= self._queue_size:
                raise ServiceBusy("too many investigations are waiting")
            self._arriving += 1
            self._users += 1
        job = None
        try:
            if not self._intake.acquire(timeout=INTAKE_WAIT_SECONDS):
                raise ServiceBusy("another file is still being checked")
            try:
                if self._stopping:
                    raise ServiceStopped("the investigation service is shutting down")
                with open_case(self._store, source, mode, RulesInvestigator.actor, statements) as case:
                    job = _Job(case.case_id)
            finally:
                self._intake.release()
            return job.case_id
        finally:
            with self._changed:
                self._arriving -= 1
                if job:
                    logger.info("case_accepted", extra={"case": logs.case_ref(job.case_id)})
                if job and not self._stopping:  # otherwise it continues after the next start
                    self._jobs[job.case_id] = job
                    self._queue.append(job)
            self._leave()

    def cancel(self, case_id: str) -> CaseStatus:
        """End a case with what was found so far. A running tool ends first, and no other starts.

        A waiting case ends at once. A case that has ended already stays as it is.
        """
        with self._changed:
            job = self._jobs.get(case_id)
            mine = False
            if job:
                try:
                    self._store.request_cancel(case_id)
                except (OSError, CaseNotFound) as exc:
                    logger.warning("cancel_not_stored", extra={"case": logs.case_ref(case_id), "error": type(exc).__name__})
                job.cancelled.set()
                mine = not job.running
                if mine:
                    self._queue.remove(job)
                    job.running = True
                    self._users += 1
        if mine:
            try:
                self._run(job)  # runs no tool: the loop stops before its first step
            finally:
                self._leave()
        status = self.status(case_id)
        if status.state is CaseState.INTERRUPTED:
            self._store.request_cancel(case_id)  # carried out at the next start
        return status

    def status(self, case_id: str) -> CaseStatus:
        """Raises CaseNotFound."""
        with self._changed:
            if job := self._jobs.get(case_id):
                if job.cancelled.is_set():
                    return CaseStatus(case_id, CaseState.CANCELLING)
                if job.running:
                    return CaseStatus(case_id, CaseState.RUNNING)
                return CaseStatus(case_id, CaseState.QUEUED, position=self._queue.index(job) + 1)
        try:
            state = self._store.read(case_id)
        except UnfinishedLine:
            return CaseStatus(case_id, CaseState.INTERRUPTED)
        except TraceError:
            return CaseStatus(case_id, CaseState.UNREADABLE)
        except FileNotFoundError as exc:
            raise CaseNotFound("no such case") from exc  # deleted a moment ago
        found = {Phase.COMPLETED: CaseState.COMPLETED, Phase.FAILED: CaseState.FAILED}.get(
            state.phase, CaseState.INTERRUPTED)
        return CaseStatus(case_id, found, stop_reason=state.stop.reason if state.stop else None, error=state.failure)

    def report(self, case_id: str) -> CaseReport:
        """Built from the trace every time. Raises CaseNotFound, or ReportError if there is none."""
        with self._changed:
            if case_id in self._jobs:
                raise ReportError("the investigation has not ended yet")
        return build_report(self._store.trace_path(case_id))

    # ── Running one case ─────────────────────────────────────────────

    def _work(self) -> None:
        try:
            self._tools_checked.wait()
            while job := self._next():
                self._run(job)
        finally:
            self._leave()

    def _next(self) -> _Job | None:
        with self._changed:
            self._changed.wait_for(lambda: self._stopping or self._queue)
            if self._stopping:
                return None
            job = self._queue.popleft()
            job.running = True
            return job

    def _run(self, job: _Job) -> None:
        """Whatever happens in here, the case is closed, its place is free, and the thread goes on."""
        started = time.monotonic()
        try:
            with logs.context(case=logs.case_ref(job.case_id)):  # also for the tools and the storage
                try:
                    logger.info("case_started")
                    with self._store.open(job.case_id) as case:
                        self._investigate(case, job)
                    state = case.state
                    logger.info("case_ended", extra={
                        "state": state.phase.value, "stop_reason": state.stop.reason.value if state.stop else "none",
                        "count": len(state.actions), "duration_ms": round((time.monotonic() - started) * 1000)})
                except _Paused:
                    logger.info("case_paused")
                except Exception:
                    logger.exception("case_not_investigated")
        finally:
            with self._changed:
                del self._jobs[job.case_id]
                self._changed.notify_all()

    def _investigate(self, case: Case, job: _Job) -> None:
        def cancelled() -> bool:
            """The loop asks this between two steps, when no tool runs."""
            if job.cancelled.is_set():
                return True
            if self._stopping:
                raise _Paused  # leaves the loop without an event, so the trace shows no failure
            return False

        try:
            investigate(case, self._registry, cancelled=cancelled)
        except _Paused:
            raise
        except Exception:
            logger.exception("case_failed")
            if case.state.phase not in ENDED:
                try:
                    case.record(SYSTEM, CaseFailed(error=ErrorInfo(
                        code="internal_error", message="The investigation ended because of an internal error.")))
                except (TraceError, OSError):  # for example a full disk
                    logger.error("case_not_writable")  # it continues after the next start
        if case.state.phase in ENDED:
            self._remove_files(case)

    # ── Upkeep ───────────────────────────────────────────────────────

    def _look_after(self) -> None:
        try:
            check_health(self._registry)
        except Exception:
            logger.exception("tools_not_checked")
        finally:
            self._tools_checked.set()  # the gate still checks each tool before it runs
        while not self._end.wait(CLEAN_UP_SECONDS):
            if not self._enter():
                return
            try:
                self.clean_up()
            except Exception:
                logger.exception("clean_up_failed")
            finally:
                self._leave()

    def clean_up(self) -> None:
        """Delete what is no longer needed. Runs at the start and then every hour."""
        for case_id in list(self._files_left):
            try:
                with self._store.open(case_id) as case:
                    self._remove_files(case)
            except (CaseNotFound, TraceError):
                self._files_left.discard(case_id)  # the retention period takes care of the rest
            except (CaseBusy, OSError) as exc:
                logger.warning("case_files_still_there", extra={"case": logs.case_ref(case_id), "error": type(exc).__name__})
        with self._changed:
            keep = set(self._jobs)
        removed = self._store.clean_up(keep=keep)
        if removed:
            logger.info("cases_deleted", extra={"count": len(removed)})

    def _remove_files(self, case: Case) -> None:
        if case.remove_files():
            self._files_left.discard(case.case_id)
        else:
            self._files_left.add(case.case_id)
