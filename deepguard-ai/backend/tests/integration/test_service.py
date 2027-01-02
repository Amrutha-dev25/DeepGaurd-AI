"""The service around the loop: queue, limits, cancelling, recovery and cleaning up.

Only the isolated tool process is replaced (FakeTools). Intake, storage, loop, gate, trace,
validator and report are the real ones, and the tests at the end use real tool processes.
"""

import errno
import io
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings, settings
from app.investigation import service as service_module
from app.investigation import storage
from app.investigation.intake import IntakeError, open_case
from app.investigation.investigators.rules import RulesInvestigator
from app.investigation.report import ReportError, build_report
from app.investigation.service import (
    CaseState,
    InvestigationService,
    ServiceBusy,
    ServiceStopped,
)
from app.investigation.storage import CaseNotFound, CaseStore, StorageInUse
from app.investigation.trace import TraceRecorder, iter_trace, replay, state_hash
from tests.contract.workspace import BACKEND, Workspace
from tests.integration.loop_cases import FIVE_TOOLS, FakeTools, photo
from tests.integration.test_tool_runner import link_folder

RULES = RulesInvestigator.actor
DATA = photo()
WAIT = 60


@pytest.fixture(scope="module")
def space(tmp_path_factory):
    workspace = Workspace(tmp_path_factory.mktemp("service"), tools="app/tools/builtin")
    patch = pytest.MonkeyPatch()
    for tool in FIVE_TOOLS:
        workspace.approve(tool, patch)
    return workspace


@pytest.fixture
def registry(space):
    return space.registry()


@pytest.fixture
def store(tmp_path):
    return CaseStore(tmp_path / "cases")


@pytest.fixture
def healthy(monkeypatch):
    monkeypatch.setattr(service_module, "check_health", lambda registry: {})


@pytest.fixture
def tools(monkeypatch, healthy):
    return FakeTools(monkeypatch)


@pytest.fixture
def started(registry):
    """Starts services, and stops them afterwards."""
    services = []

    def start(store, **options):
        service = InvestigationService(store, options.pop("registry", registry), **options)
        services.append(service)
        service.start()
        return service

    yield start
    for service in services:
        service.stop(WAIT)


class Gate:
    """Holds every tool run until open() is called, and counts how many run at once."""

    def __init__(self, tools):
        self.released, self.entered = threading.Event(), threading.Semaphore(0)
        self.now = self.most = 0
        self.lock = threading.Lock()
        tools.before = self

    def __call__(self):
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        self.entered.release()
        assert self.released.wait(WAIT)
        with self.lock:
            self.now -= 1

    def reached(self):
        assert self.entered.acquire(timeout=WAIT), "no tool was started"

    def open(self):
        self.released.set()


def submit(service, data=DATA):
    return service.submit(io.BytesIO(data), "media_only")


def until(condition):
    end = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.01)


def ended(service, case_id):
    until(lambda: service.status(case_id).state not in (CaseState.QUEUED, CaseState.RUNNING, CaseState.CANCELLING))
    return service.status(case_id)


def files(store, case_id):
    return sorted(p.name for p in (store.root / case_id).iterdir())


def event_types(store, case_id):
    return [e.payload.type for e, _ in iter_trace(store.trace_path(case_id))]


def stored_case(store, data=DATA):
    with open_case(store, io.BytesIO(data), "media_only", RULES) as case:
        return case.case_id


# ── The normal way ───────────────────────────────────────────────────


def test_a_case_is_investigated_and_only_its_trace_is_kept(store, tools, started):
    service = started(store)
    case_id = submit(service)
    status = ended(service, case_id)
    assert status.state == "completed" and status.stop_reason == "no_useful_step" and status.error is None
    assert files(store, case_id) == ["trace.jsonl"]
    report = service.report(case_id)
    assert report == build_report(store.trace_path(case_id)), "it needs the trace and nothing else"
    assert report.case_id == case_id and report.trace.events == len(event_types(store, case_id))


def test_tool_output_is_deleted_with_the_media(store, tools):
    case_id = stored_case(store)
    with store.open(case_id) as case:
        with pytest.raises(ValueError, match="not ended"):
            case.remove_files()
        assert case.media_path.exists()
        (case.folder / "artifacts").mkdir()
        (case.folder / "artifacts" / ("a" * 64)).write_bytes(b"a frame")
        case.record(storage.SYSTEM, service_module.CaseFailed(
            error=service_module.ErrorInfo(code="test", message="Test.")))
        before = state_hash(case.state)
        assert case.remove_files()
    assert files(store, case_id) == ["trace.jsonl"]
    assert state_hash(store.read(case_id)) == before


def test_deleting_the_files_of_a_case_does_not_follow_links(store, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("keep")
    with store.open(stored_case(store)) as case:
        link_folder(case.folder / "artifacts", outside)
        case.record(storage.SYSTEM, service_module.CaseFailed(
            error=service_module.ErrorInfo(code="test", message="Test.")))
        case.remove_files()
        assert not case.media_path.exists()
    assert (outside / "private.txt").read_text() == "keep"


def test_unknown_cases(store, tools, started):
    service = started(store)
    for ask in (service.status, service.report, service.cancel):
        for case_id in ("case-" + "0" * 32, "../x", ""):
            with pytest.raises(CaseNotFound):
                ask(case_id)


# ── Queue and limits ─────────────────────────────────────────────────


def test_the_queue_is_bounded_and_keeps_the_order(store, tools, started):
    gate = Gate(tools)
    service = started(store, workers=1, queue_size=2)
    first = submit(service)
    gate.reached()
    second, third = submit(service), submit(service)
    assert [service.status(c).state for c in (first, second, third)] == ["running", "queued", "queued"]
    assert [service.status(c).position for c in (first, second, third)] == [None, 1, 2]

    upload = io.BytesIO(DATA)
    with pytest.raises(ServiceBusy):
        service.submit(upload, "media_only")
    assert upload.tell() == 0 and len(store.case_ids()) == 3, "refused before anything was read or stored"
    with pytest.raises(ReportError):
        service.report(second)

    gate.open()
    assert [ended(service, c).state for c in (first, second, third)] == ["completed"] * 3
    assert gate.most == 1
    finished = [replay(store.trace_path(c)).last_at for c in (first, second, third)]
    assert finished == sorted(finished)
    assert ended(service, submit(service)).state == "completed", "there is room again"


def test_two_workers_run_two_cases_and_never_three(store, tools, started):
    gate = Gate(tools)
    service = started(store, workers=2, queue_size=4)
    cases = [submit(service) for _ in range(4)]
    gate.reached()
    gate.reached()
    assert sorted(service.status(c).state for c in cases) == ["queued", "queued", "running", "running"]
    gate.open()
    assert {ended(service, c).state for c in cases} == {"completed"}
    assert gate.most == 2
    for case_id in cases:
        assert {e.case_id for e in store.read(case_id).evidence} == {case_id}


def test_many_uploads_at_once_take_no_more_than_the_queue_holds(store, tools, started):
    gate = Gate(tools)
    service = started(store, workers=1, queue_size=3)
    first = submit(service)
    gate.reached()
    results, lock = [], threading.Lock()

    def upload():
        try:
            result = submit(service)
        except ServiceBusy as exc:
            result = exc
        with lock:
            results.append(result)

    threads = [threading.Thread(target=upload) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT)
    accepted = [r for r in results if isinstance(r, str)]
    assert len(results) == 12 and len(accepted) == 3
    gate.open()
    assert {ended(service, c).state for c in [first, *accepted]} == {"completed"}


def test_one_file_is_checked_at_a_time_and_nobody_waits_for_ever(store, tools, started, monkeypatch):
    service = started(store)
    checking, go_on = threading.Event(), threading.Event()

    def slow(*args):
        checking.set()
        assert go_on.wait(WAIT)
        return open_case(*args)

    monkeypatch.setattr(service_module, "open_case", slow)
    monkeypatch.setattr(service_module, "INTAKE_WAIT_SECONDS", 0.05)
    got = []
    thread = threading.Thread(target=lambda: got.append(submit(service)))
    thread.start()
    assert checking.wait(WAIT)
    with pytest.raises(ServiceBusy, match="being checked"):
        submit(service)
    go_on.set()
    thread.join(WAIT)
    assert ended(service, got[0]).state == "completed"


def test_a_refused_file_gives_its_place_back(store, tools, started):
    service = started(store, queue_size=1)
    for _ in range(3):
        with pytest.raises(IntakeError):
            submit(service, b"not a picture")
    assert store.case_ids() == [] and ended(service, submit(service)).state == "completed"


def test_the_settings_have_bounds(monkeypatch):
    from pydantic import ValidationError

    for name, value in (("investigation_workers", 0), ("investigation_workers", 5), ("investigation_queue_size", 0),
                        ("case_retention_days", 0)):
        with pytest.raises(ValidationError):
            Settings(**{name: value})


# ── Cancelling ───────────────────────────────────────────────────────


def test_cancelling_a_running_case_lets_its_tool_end_and_starts_no_other(store, tools, started):
    gate = Gate(tools)
    service = started(store)
    case_id = submit(service)
    gate.reached()
    assert service.cancel(case_id).state == "cancelling"
    assert service.cancel(case_id).state == "cancelling", "twice does no harm"
    gate.open()
    status = ended(service, case_id)
    assert (status.state, status.stop_reason) == ("completed", "cancelled")
    state = store.read(case_id)
    assert len(tools.runs) == 1 and [a.status for a in state.actions] == ["succeeded"] and state.evidence
    assert service.report(case_id).stop_reason == "cancelled"
    assert files(store, case_id) == ["trace.jsonl"]


def test_a_waiting_case_is_cancelled_at_once_and_only_that_one(store, tools, started):
    gate = Gate(tools)
    service = started(store, workers=1)
    first = submit(service)
    gate.reached()
    second, third = submit(service), submit(service)
    status = service.cancel(second)  # the worker is still busy
    assert (status.state, status.stop_reason) == ("completed", "cancelled")
    assert files(store, second) == ["trace.jsonl"] and store.read(second).actions == ()
    assert service.status(third).position == 1
    gate.open()
    assert [ended(service, c).stop_reason for c in (first, third)] == ["no_useful_step"] * 2


def test_cancelling_an_ended_case_changes_nothing(store, tools, started):
    service = started(store)
    case_id = submit(service)
    before = ended(service, case_id)
    trace = store.trace_path(case_id).read_bytes()
    assert service.cancel(case_id) == before
    assert store.trace_path(case_id).read_bytes() == trace and files(store, case_id) == ["trace.jsonl"]


def test_a_crash_does_not_forget_a_cancellation(store, tools, started):
    """The user cancelled, and the backend died before the running tool had ended."""
    case_id = stored_case(store)
    store.request_cancel(case_id)
    status = ended(started(store), case_id)
    assert (status.state, status.stop_reason) == ("completed", "cancelled") and tools.runs == []


def test_the_time_limit_ends_a_case_and_the_next_one_runs(store, tools, started, monkeypatch):
    monkeypatch.setattr(settings, "investigation_seconds", 1)
    tools.before = lambda: time.sleep(1.1)
    service = started(store)
    cases = [submit(service), submit(service)]
    for case_id in cases:
        status = ended(service, case_id)
        assert (status.state, status.stop_reason) == ("completed", "limit_reached")
    assert len(tools.runs) == 2


# ── One failure stays with its case ──────────────────────────────────


def test_an_internal_error_fails_one_case_only(store, tools, started, monkeypatch):
    real = service_module.investigate
    bad = []

    def sometimes(case, *args, **options):
        if case.case_id in bad:
            raise RuntimeError("C:/private/path")
        return real(case, *args, **options)

    monkeypatch.setattr(service_module, "investigate", sometimes)
    gate = Gate(tools)
    service = started(store)
    first = submit(service)
    gate.reached()
    bad.append(submit(service))
    third = submit(service)
    gate.open()
    assert [ended(service, c).state for c in (first, bad[0], third)] == ["completed", "failed", "completed"]
    status = service.status(bad[0])
    assert status.error.code == "internal_error" and "private" not in status.error.message
    assert files(store, bad[0]) == ["trace.jsonl"], "its media is deleted too"
    with pytest.raises(ReportError):
        service.report(bad[0])
    store.open(bad[0]).close()  # not locked


def test_a_full_disk_leaves_the_case_to_be_continued(store, tools, started, monkeypatch):
    """Nothing can be written, so the case cannot be marked as failed either."""
    gate = Gate(tools)
    service = started(store)
    case_id = submit(service)
    gate.reached()
    real, full = os.fsync, [True]

    def fsync(number):
        if full[0]:
            raise OSError(errno.ENOSPC, "No space left on device")
        real(number)

    monkeypatch.setattr(os, "fsync", fsync)
    gate.open()
    assert ended(service, case_id).state == "interrupted"
    full[0] = False
    assert ended(service, submit(service)).state == "completed", "the worker is still there"
    assert "media.jpg" in files(store, case_id)
    assert service.stop(WAIT)
    assert ended(started(store), case_id).state == "completed"


def test_cancelling_an_interrupted_case_counts_at_the_next_start(store, tools, started):
    service = started(store)
    case_id = stored_case(store)  # as if it had been interrupted
    assert service.cancel(case_id).state == "interrupted"
    service.stop(WAIT)
    assert ended(started(store), case_id).stop_reason == "cancelled"


def test_a_damaged_case_does_not_keep_the_others_from_continuing(store, tools, started):
    damaged, good = stored_case(store), stored_case(store)
    path = store.trace_path(damaged)
    path.write_bytes(path.read_bytes().replace(b"media_only", b"media_0nly"))
    content = path.read_bytes()
    service = started(store)
    assert ended(service, good).state == "completed"
    assert service.status(damaged).state == "unreadable" and path.read_bytes() == content


def test_a_tool_switched_off_during_a_listing_disturbs_nobody(registry, monkeypatch):
    """Two investigations share the registry. One takes a tool away while the other lists them."""
    names = [m.id for m in registry.available()]
    listing = registry._tools

    class Slow(dict):
        def __iter__(self):
            yield from list(super().__iter__())
            registry._tools.pop(names[-1], None)

    registry._tools = Slow(listing)
    assert registry.available()


# ── Locks are always given back ──────────────────────────────────────


def test_a_failing_close_gives_the_case_back(store, monkeypatch):
    """Closing writes what is still buffered, and that fails on a full disk."""
    case = store.open(stored_case(store))
    real = TraceRecorder.close

    def close(recorder):
        real(recorder)
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(TraceRecorder, "close", close)
    with pytest.raises(OSError):
        case.close()
    monkeypatch.undo()
    store.open(case.case_id).close()


def test_a_folder_that_cannot_be_made_or_removed_is_not_claimed(store, monkeypatch):
    def refuse(*args, **options):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(storage.Path, "mkdir", refuse)
        with pytest.raises(PermissionError):
            store.new_folder()
    assert store._open == set()
    with monkeypatch.context() as patch:
        patch.setattr(storage, "_remove_tree", refuse)
        with pytest.raises(IntakeError):  # the user hears about the file, not about the folder
            open_case(store, io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"x" * 50), "media_only", RULES)
    assert store._open == set()
    [left] = store.root.iterdir()
    os.utime(left, (time.time() - 7200,) * 2)
    assert store.clean_up() == [left.name]


def test_only_one_backend_uses_a_storage_folder(store, tools, started, registry):
    service = started(store)
    other = InvestigationService(CaseStore(store.root), registry)
    with pytest.raises(StorageInUse):
        other.start()
    with pytest.raises(ServiceStopped):
        submit(other)
    assert ended(service, submit(service)).state == "completed"
    assert service.stop(WAIT)
    other.start()
    assert other.stop(WAIT)


def becomes_free(store):
    """On Windows, python.exe of a venv starts a second process, which ends a moment after the first."""
    def free():
        try:
            store.lock_storage()()
        except StorageInUse:
            return False
        return True

    until(free)


HOLD = """
import sys, time
from pathlib import Path
from app.investigation.storage import CaseStore
unlock = CaseStore(Path(sys.argv[1])).lock_storage()
print("held", flush=True)
time.sleep(120)
"""


def test_the_lock_of_a_killed_backend_is_gone(store):
    process = subprocess.Popen([sys.executable, "-c", HOLD, str(store.root)], cwd=BACKEND, stdout=subprocess.PIPE, text=True)
    try:
        while (line := process.stdout.readline()).strip() != "held":
            assert line, "the other process ended"
        with pytest.raises(StorageInUse):
            store.lock_storage()
    finally:
        process.kill()
        process.wait(WAIT)
        process.stdout.close()
    becomes_free(store)


# ── Stopping and starting again ──────────────────────────────────────


def test_an_ordinary_restart_is_neither_a_failure_nor_a_cancellation(store, tools, started):
    gate = Gate(tools)
    service = started(store)
    running = submit(service)
    gate.reached()
    waiting = submit(service)
    stopped = []
    thread = threading.Thread(target=lambda: stopped.append(service.stop(WAIT)))
    thread.start()
    until(lambda: service._stopping)
    with pytest.raises(ServiceStopped):
        submit(service)
    gate.open()
    thread.join(WAIT)
    assert stopped == [True] and len(tools.runs) == 1
    for case_id in (running, waiting):
        assert service.status(case_id).state == "interrupted"
        assert not {"investigation_stopped", "case_failed"} & set(event_types(store, case_id))
    assert [a.status for a in store.read(running).actions] == ["succeeded"]

    again = started(store)
    for case_id in (running, waiting):
        status = ended(again, case_id)
        assert (status.state, status.stop_reason) == ("completed", "no_useful_step")
    calls = [(a.call.tool_id, str(a.call.arguments)) for a in store.read(running).actions]
    assert len(calls) == len(set(calls)), "the tool that had ended did not run again"


def test_stopping_does_not_wait_for_ever_and_keeps_the_storage_until_the_end(store, tools, started, registry):
    gate = Gate(tools)
    service = started(store)
    case_id = submit(service)
    gate.reached()
    assert service.stop(0.05) is False
    other = InvestigationService(CaseStore(store.root), registry)
    with pytest.raises(StorageInUse):  # the old one still writes
        other.start()
    gate.open()
    until(lambda: service._unlock_storage is None)
    other.start()
    assert ended(other, case_id).state == "completed"
    assert other.stop(WAIT)


def test_everything_unfinished_continues_oldest_first_even_beyond_the_queue(store, tools, started):
    cases = []
    for _ in range(4):
        cases.append(stored_case(store))
        time.sleep(0.002)
    gate = Gate(tools)
    service = started(store, workers=1, queue_size=1)
    gate.reached()
    assert [service.status(c).position for c in cases] == [None, 1, 2, 3]
    with pytest.raises(ServiceBusy):
        submit(service)
    gate.open()
    assert {ended(service, c).state for c in cases} == {"completed"}


def test_a_crash_at_any_event_ends_in_one_consistent_report(store, tools, started, tmp_path):
    """Through the service: the trace is cut after each event, as if the backend had died there."""
    first = started(store)
    whole = submit(first)
    assert ended(first, whole).state == "completed"
    lines = store.trace_path(whole).read_bytes().splitlines(keepends=True)
    types, expected = event_types(store, whole), first.report(whole)
    for cut in range(1, len(lines) + 1):
        root = tmp_path / f"cut-{cut}"
        (root / whole).mkdir(parents=True)
        (root / whole / "media.jpg").write_bytes(DATA)
        torn = lines[cut][:40] if cut < len(lines) else b""
        (root / whole / "trace.jsonl").write_bytes(b"".join(lines[:cut]) + torn)
        other = CaseStore(root)
        service = started(other)
        assert ended(service, whole).state == "completed", cut
        assert files(other, whole) == ["trace.jsonl"], cut
        report = service.report(whole)
        assert other.trace_path(whole).read_bytes().startswith(b"".join(lines[:cut])), "history is never rewritten"
        if types[cut - 1:cut + 1] == ["objective_added"] * 2:
            # Known limit of the planner (A6): it does not add the objectives that are still missing.
            # The report must then claim less, never more. See docs/SERVICE.md.
            assert report.overall in (expected.overall, "inconclusive"), cut
        else:
            assert report.overall == expected.overall, cut
            assert [(o.kind, o.status) for o in report.objectives] == [(o.kind, o.status) for o in expected.objectives], cut
        assert service.stop(WAIT)


def test_a_service_starts_once(store, tools, started):
    service = started(store)
    with pytest.raises(RuntimeError, match="once"):
        service.start()
    assert service.stop(WAIT) and service.stop(WAIT)
    with pytest.raises(RuntimeError, match="once"):
        service.start()


def test_a_start_that_fails_gives_the_storage_back(store, tools, registry, monkeypatch):
    def broken(self, *args, **options):
        raise OSError("the folder is gone")

    with monkeypatch.context() as patch:
        patch.setattr(CaseStore, "clean_up", broken)
        with pytest.raises(OSError, match="gone"):
            InvestigationService(store, registry).start()
    store.lock_storage()()


# ── Cleaning up ──────────────────────────────────────────────────────


def test_old_cases_go_at_the_start_and_then_regularly(store, tools, started, monkeypatch):
    monkeypatch.setattr(service_module, "CLEAN_UP_SECONDS", 0.05)
    service = started(store)
    case_id = submit(service)
    assert ended(service, case_id).state == "completed"
    long_ago = time.time() - 8 * 86400
    os.utime(store.trace_path(case_id), (long_ago, long_ago))
    until(lambda: not store.case_ids())
    with pytest.raises(CaseNotFound):
        service.status(case_id)


def test_waiting_and_running_cases_are_never_cleaned_up(store, tools, started):
    gate = Gate(tools)
    service = started(store)
    cases = [submit(service), submit(service)]
    gate.reached()
    long_ago = time.time() - 8 * 86400
    for case_id in cases:
        os.utime(store.trace_path(case_id), (long_ago, long_ago))
    service.clean_up()
    assert store.case_ids() == sorted(cases)
    gate.open()
    assert {ended(service, c).state for c in cases} == {"completed"}


def test_media_that_is_in_use_is_deleted_later(store, tools, started, monkeypatch):
    """On Windows a virus scanner or a viewer can hold a file for a moment."""
    real, held = storage._remove, [True]

    def remove(path):
        if held[0] and path.name.startswith("media"):
            raise PermissionError
        real(path)

    monkeypatch.setattr(storage, "_remove", remove)
    service = started(store)
    case_id = submit(service)
    assert ended(service, case_id).state == "completed" and "media.jpg" in files(store, case_id)
    service.clean_up()
    assert "media.jpg" in files(store, case_id)
    held[0] = False
    service.clean_up()
    assert files(store, case_id) == ["trace.jsonl"] and service.report(case_id)


def test_media_left_by_a_crash_right_after_the_report_goes_at_the_next_start(store, tools, started):
    service = started(store)
    case_id = submit(service)
    assert ended(service, case_id).state == "completed"
    assert service.stop(WAIT)
    (store.root / case_id / "media.jpg").write_bytes(DATA)
    trace = store.trace_path(case_id).read_bytes()
    started(store)
    assert files(store, case_id) == ["trace.jsonl"] and store.trace_path(case_id).read_bytes() == trace


def test_a_case_that_never_ends_does_not_come_back_for_ever(store, tools, started, monkeypatch):
    """Each start writes to the trace, so the age of the file alone would never reach the limit."""
    case_id = stored_case(store)

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz or UTC) + timedelta(days=8)

    monkeypatch.setattr(service_module, "datetime", Later)
    started(store)
    assert store.case_ids() == [] and not (store.root / case_id).exists() and tools.runs == []


def test_cleaning_up_leaves_a_deletion_in_progress_alone(store, monkeypatch):
    case_id, real, seen = stored_case(store), storage._remove_tree, []

    def remove(folder):
        if not seen:
            seen.append(store.clean_up())
        real(folder)

    monkeypatch.setattr(storage, "_remove_tree", remove)
    store.delete(case_id)
    assert seen == [[]] and not [p for p in store.root.iterdir() if "case-" in p.name]


def test_an_artifact_of_an_ended_case_is_reported_as_gone(store, tools, started, monkeypatch):
    service = started(store)
    case_id = submit(service)
    ended(service, case_id)
    from types import SimpleNamespace

    named = SimpleNamespace(actions=[SimpleNamespace(artifacts=[SimpleNamespace(sha256="a" * 64)])])
    monkeypatch.setattr(store, "read", lambda _: named)
    with pytest.raises(CaseNotFound, match="deleted"):
        store.artifact_path(case_id, "a" * 64)


# ── With real tool processes ─────────────────────────────────────────


def test_health_check_and_investigation_with_real_processes(store, registry, started):
    service = started(store)
    case_id = submit(service)
    until(lambda: service._tools_checked.is_set() or time.sleep(0.2))
    assert {m.id for m in registry.available()} == set(FIVE_TOOLS), "the health check left every tool on"
    end = time.monotonic() + 120
    while service.status(case_id).state in ("queued", "running") and time.monotonic() < end:
        time.sleep(0.2)
    assert service.status(case_id).state == "completed"
    state = store.read(case_id)
    assert state.evidence and {a.status for a in state.actions} == {"succeeded"}
    assert files(store, case_id) == ["trace.jsonl"] and service.report(case_id).evidence


KILLED = """
import io, sys, time
from pathlib import Path
from app.investigation import service as s
from app.investigation.storage import CaseStore
from app.tools.registry import ToolRegistry
s.check_health = lambda registry: {}
service = s.InvestigationService(CaseStore(Path(sys.argv[1])), ToolRegistry())
service.start()
print("case", service.submit(io.BytesIO(Path(sys.argv[2]).read_bytes()), "media_only"), flush=True)
time.sleep(120)
"""


def test_a_backend_killed_in_the_middle_of_a_case(store, tmp_path, started, monkeypatch, healthy):
    """A real second process with the project's own approved tools, killed without warning."""
    from app.tools.registry import ToolRegistry

    picture = tmp_path / "photo.jpg"
    picture.write_bytes(DATA)
    process = subprocess.Popen([sys.executable, "-c", KILLED, str(store.root), str(picture)], cwd=BACKEND,
                               stdout=subprocess.PIPE, text=True)
    try:
        while not (line := process.stdout.readline()).startswith("case "):
            assert line, "the other process ended"
        case_id = line.split()[1]
        until(lambda: b"tool_accepted" in (store.root / case_id / "trace.jsonl").read_bytes())
    finally:
        process.kill()
        process.wait(WAIT)
        process.stdout.close()
    becomes_free(store)
    before = (store.root / case_id / "trace.jsonl").read_bytes()
    service = started(store, registry=ToolRegistry())
    status = ended(service, case_id)
    assert status.state == "completed"
    complete_lines = before[:before.rfind(b"\n") + 1]
    assert store.trace_path(case_id).read_bytes().startswith(complete_lines)
    state = store.read(case_id)
    assert len(state.runs) == 2 and files(store, case_id) == ["trace.jsonl"]
    assert sum(a.status == "interrupted" for a in state.actions) <= 1
