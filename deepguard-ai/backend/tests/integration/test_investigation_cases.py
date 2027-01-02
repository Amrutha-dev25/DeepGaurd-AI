"""Intake, case storage and tool execution, with real files and real tool processes."""

import io
import json
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from PIL import Image

from app.core.config import settings
from app.investigation import events as ev
from app.investigation import execution, intake, storage
from app.investigation import models as m
from app.investigation.execution import execute
from app.investigation.intake import IntakeError, open_case
from app.investigation.storage import CaseBusy, CaseNotFound, CaseStore, file_sha256
from app.investigation.trace import TraceError, TraceRecorder, iter_trace, state_hash
from app.tools import runner
from app.tools.contract import RunStatus, ToolSpec
from tests.integration.test_tool_runner import link_folder
from tests.unit.investigation_cases import RULES, objective, plan

BACKEND = Path(__file__).resolve().parents[2]
VIDEO = BACKEND / "tests" / "test_video.mp4"


def spec(function="ok", **changes):
    base = ToolSpec(tool_id=f"test.{function}", version="1.2.0", entry=f"tests.unit.runner_tools:{function}",
                    evidence_type="test_fact", independence_group="test", limits=("Shows nothing.",), timeout_s=20)
    return replace(base, **changes)


@pytest.fixture
def store(tmp_path):
    return CaseStore(tmp_path / "cases")


@pytest.fixture
def new_case(store, jpg):
    """Opens cases that are ready for a tool call, and closes them afterwards."""
    cases = []

    def start():
        with jpg.open("rb") as source:
            case = open_case(store, source, "claim", RULES, ("One take.",))
        cases.append(case)
        case.record(RULES, objective())
        case.record(RULES, plan())
        return case

    yield start
    for case in cases:
        case.close()


def request(case, tool, n=1, **arguments):
    return case.record(RULES, ev.ToolRequested(call=m.ToolCall(
        action_id=f"act-{n}", objective_ids=("obj-1",), tool_id=tool.tool_id, arguments=arguments, reason="Test.")))


def run(case, tool, n=1, **arguments):
    request(case, tool, n, **arguments)
    return execute(case, tool).actions[-1]


def files_in(store):
    return list(store.root.rglob("*"))


# ── Intake ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode,statements", [
    ("media_only", ()), ("claim", ("One take.",)), ("claims", ("One take.", "Filmed in May.")),
    ("question", ("Was this cut?",)),
])
def test_every_input_mode_opens_a_case(store, jpg, mode, statements):
    with open_case(store, io.BytesIO(jpg.read_bytes()), mode, RULES, statements) as case:
        state = case.state
        assert (state.input.mode, state.input.statements) == (mode, statements)
        assert state.phase == "investigating" and state.actions == () and state.objectives == ()
        assert state.input.media.sha256 == file_sha256(jpg) == file_sha256(case.media_path)
        assert state.input.media.facts == {"width": 200, "height": 200, "has_exif": False}
        assert not case.media_path.stat().st_mode & 0o222, "the original must be read-only"
        assert sorted(p.name for p in case.folder.iterdir()) == ["media.jpg", "trace.jsonl"]
    assert store.read(state.case_id) == state


def test_a_video_is_bound_with_its_facts(store):
    with VIDEO.open("rb") as source, open_case(store, source, "media_only", RULES) as case:
        facts = case.state.input.media.facts
        assert case.media_path.name == "media.mp4"
        assert facts["duration_s"] > 0 and facts["frame_count"] > 0 and facts["width"] > 0


def test_the_type_comes_from_the_content(store):
    data = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(data, "PNG")
    data.seek(0)
    data.name = "../../evil.mp4"
    with open_case(store, data, "media_only", RULES) as case:
        assert case.media_path.name == "media.png"
        assert "evil" not in (case.folder / "trace.jsonl").read_text()


def _mp4(path, seconds, fps=10):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 64))
    for i in range(int(seconds * fps)):
        writer.write(np.full((64, 64, 3), i % 255, np.uint8))
    writer.release()
    return path.read_bytes()


JPEG_START = b"\xff\xd8\xff\xe0" + b"\0" * 200
MP4_START = b"\0\0\0\x18ftypisom" + b"\0" * 200


@pytest.mark.parametrize("data,message", [
    pytest.param(b"", "empty", id="empty"),
    pytest.param(b"plain text, no media", "Unsupported", id="text"),
    pytest.param(b"MZ" + b"\0" * 100, "Unsupported", id="program"),
    pytest.param(JPEG_START, "corrupted or not a valid media file", id="broken jpeg"),
    pytest.param(MP4_START, "corrupted or not a valid media file", id="broken mp4"),
])
def test_unusable_files_leave_nothing_behind(store, data, message):
    with pytest.raises(IntakeError, match=message) as caught:
        open_case(store, io.BytesIO(data), "media_only", RULES)
    assert files_in(store) == [] and not store._open
    assert str(store.root) not in str(caught.value)


def test_a_healthy_file_opens_after_a_slow_start(store, jpg, monkeypatch):
    monkeypatch.setattr(intake, "PROBE", replace(intake.PROBE, entry="tests.unit.slow_start_tool:probe", timeout_s=2))
    with open_case(store, io.BytesIO(jpg.read_bytes()), "media_only", RULES) as case:
        assert case.state.input.media.facts["width"] == 200


@pytest.mark.parametrize("data", [
    pytest.param(None, id="healthy file"), pytest.param(JPEG_START, id="broken file"),
])
def test_a_check_that_did_not_start_says_nothing_about_the_file(store, jpg, monkeypatch, data):
    """A healthy file was once called corrupted, because the computer was busy."""
    monkeypatch.setattr(intake, "PROBE", replace(intake.PROBE, entry="tests.unit.slow_start_tool:probe"))
    monkeypatch.setattr(runner, "_START_SECONDS", 1)
    with pytest.raises(IntakeError, match="did not start") as caught:
        open_case(store, io.BytesIO(data or jpg.read_bytes()), "media_only", RULES)
    assert "corrupted" not in str(caught.value)
    assert files_in(store) == [] and not store._open


def test_a_check_that_hangs_is_stopped_at_its_own_limit(store, jpg, monkeypatch):
    monkeypatch.setattr(intake, "PROBE", replace(intake.PROBE, entry="tests.unit.slow_start_tool:hangs", timeout_s=1))
    with pytest.raises(IntakeError):
        open_case(store, io.BytesIO(jpg.read_bytes()), "media_only", RULES)
    assert files_in(store) == [] and not store._open


def test_a_long_video_is_refused(store, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "max_video_seconds", 2)
    data = _mp4(tmp_path / "long.mp4", 3)
    with pytest.raises(IntakeError, match=r"too long.*2 seconds"):
        open_case(store, io.BytesIO(data), "media_only", RULES)
    open_case(store, io.BytesIO(_mp4(tmp_path / "short.mp4", 1)), "media_only", RULES).close()


def test_size_limits_apply(store, jpg, monkeypatch):
    monkeypatch.setattr(settings, "max_file_size_mb", 1)
    with pytest.raises(IntakeError, match="exceeds 1 MB"):
        open_case(store, io.BytesIO(jpg.read_bytes() + b"\0" * 1024 * 1024), "media_only", RULES)
    monkeypatch.setattr(settings, "max_image_megapixels", 0.01)
    with pytest.raises(IntakeError):
        open_case(store, io.BytesIO(jpg.read_bytes()), "media_only", RULES)
    assert files_in(store) == []


@pytest.mark.parametrize("mode,statements", [
    ("media_only", ("text",)), ("claim", ()), ("claim", ("a", "b")), ("guess", ()), ("claim", ("x" * 100_000,)),
], ids=["text without mode", "claim missing", "two claims", "unknown mode", "long claim"])
def test_wrong_text_is_refused_before_the_file_is_read(store, mode, statements):
    source = SimpleNamespace(read=lambda size: pytest.fail("the file was read"))
    with pytest.raises(IntakeError, match="does not fit"):
        open_case(store, source, mode, RULES, statements)


def test_a_crash_while_checking_the_file_is_contained(store, jpg, monkeypatch):
    monkeypatch.setattr(intake, "PROBE", spec("segfaults"))
    with pytest.raises(IntakeError):
        open_case(store, io.BytesIO(jpg.read_bytes()), "media_only", RULES)
    assert files_in(store) == []


# ── Case IDs and storage ─────────────────────────────────────────────


@pytest.mark.parametrize("case_id", [
    "", ".", "..", "../cases", "case-", "case-" + "g" * 32, "case-" + "A" * 32, "case-" + "0" * 31,
    "case-" + "0" * 32 + "\n", "case-" + "0" * 32 + "/..", "../case-" + "0" * 32, "..\\case-" + "0" * 32,
    "/etc/passwd", "C:\\Windows", "case-" + "0" * 32, "case-" + "0" * 32 + "\0", None, 7, b"case-" + b"0" * 32,
])
def test_wrong_case_ids_reach_no_file(store, case_id):
    (store.root / ("case-" + "0" * 32)).mkdir()  # an unfinished intake, so that "/.." would resolve
    for folder in (store.root, store.root.parent):
        (folder / "trace.jsonl").write_text("outside")
    for use in (store.open, store.read, store.delete, lambda c: store.artifact_path(c, "a" * 64)):
        with pytest.raises(CaseNotFound, match=r"^no such case$"):
            use(case_id)
    assert (store.root.parent / "trace.jsonl").read_text() == (store.root / "trace.jsonl").read_text() == "outside"
    assert not store._open


def test_a_linked_folder_is_not_a_case(store, new_case, tmp_path):
    case = new_case()
    case.close()
    outside = tmp_path / "outside"
    case.folder.rename(outside)
    link_folder(case.folder, outside)
    assert (case.folder / "trace.jsonl").is_file(), "the link itself must work"
    for use in (store.read, store.open, store.delete):
        with pytest.raises(CaseNotFound):
            use(case.folder.name)
    assert store.clean_up(0) == []
    assert sorted(p.name for p in outside.iterdir()) == ["media.jpg", "trace.jsonl"]


def test_deleting_does_not_follow_links(store, new_case):
    mine, other = new_case(), new_case()
    before = {p: p.read_bytes() for p in other.folder.iterdir()}
    link_folder(mine.new_work_dir("act-1") / "link", other.folder)
    mine.clear_work()
    assert not (mine.folder / "work").exists()
    link_folder(mine.new_work_dir("act-2") / "link", other.folder)
    mine.close()
    store.delete(mine.folder.name)
    assert not mine.folder.exists()
    assert {p: p.read_bytes() for p in other.folder.iterdir()} == before


@pytest.mark.skipif(sys.platform != "win32" or sys.version_info < (3, 13),
                    reason="Python sets Windows folder permissions from version 3.13 on")
def test_windows_lets_only_this_user_and_administrators_in(new_case):
    import ctypes

    folder, descriptor, text = str(new_case().folder), ctypes.c_void_p(), ctypes.c_wchar_p()
    security = ctypes.WinDLL("advapi32")
    dacl = 4
    assert security.GetNamedSecurityInfoW(folder, 1, dacl, None, None, None, None, ctypes.byref(descriptor)) == 0
    assert security.ConvertSecurityDescriptorToStringSecurityDescriptorW(
        descriptor, 1, dacl, ctypes.byref(text), None)
    rules = text.value
    # Everyone, all signed-in users, all users of this computer
    assert rules.startswith("D:") and "(A;" in rules and not any(f";;;{who})" in rules for who in ("WD", "AU", "BU")), rules


def test_no_path_reaches_the_trace(store, new_case):
    case = new_case()
    run(case, spec("raises"))
    run(case, spec("ok"), n=2)
    text = json.dumps((case.folder / "trace.jsonl").read_text()).lower()
    assert store.root.name + "/" not in text and str(store.root).lower() not in text
    assert "media.jpg" not in text and "runner_tools" not in text


def test_a_case_can_be_closed_and_continued(store, new_case):
    case = new_case()
    run(case, spec())
    before = case.state
    with pytest.raises(CaseBusy):
        store.open(case.case_id)
    with pytest.raises(CaseBusy):
        store.delete(case.case_id)
    case.close()
    with CaseStore(store.root).open(before.case_id) as again:  # as after a restart
        assert state_hash(again.state) == state_hash(before)
        assert run(again, spec(), n=2).status == "succeeded"
        assert [e.evidence_id for e in again.state.evidence] == ["ev-1", "ev-2"]
    assert len(store.read(before.case_id).actions) == 2


def test_the_storage_folder_can_be_set(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "case_storage_dir", "")
    monkeypatch.setattr(storage, "DEFAULT_ROOT", tmp_path / "default")
    assert CaseStore().root == (tmp_path / "default").resolve()  # an empty setting is not the current folder
    monkeypatch.setattr(settings, "case_storage_dir", str(tmp_path / "chosen"))
    assert CaseStore().root == (tmp_path / "chosen").resolve()


def test_deleting_removes_everything(store, new_case):
    case, other = new_case(), new_case()
    run(case, spec())
    case.close()
    store.delete(case.case_id)
    assert store.case_ids() == [other.case_id]
    assert [p.name for p in store.root.iterdir()] == [other.case_id]
    with pytest.raises(CaseNotFound):
        store.read(case.case_id)


def test_clean_up_removes_only_old_and_unfinished_cases(store, new_case):
    old, recent, in_use = new_case(), new_case(), new_case()
    old.close()
    recent.close()
    long_ago = time.time() - 8 * 86400
    for case in (old, in_use):
        os.utime(case.folder / "trace.jsonl", (long_ago, long_ago))
    unfinished, fresh = (store.root / f"case-{c * 32}" for c in "ab")
    halfway = store.root / f".deleted-case-{'c' * 32}"
    for folder in (unfinished, fresh, halfway):
        folder.mkdir()
        (folder / "media.jpg").write_bytes(b"x")
    os.utime(unfinished, (long_ago, long_ago))
    (store.root / "notes").mkdir()
    (store.root / "keep.txt").write_text("not ours")

    assert sorted(store.clean_up(7)) == sorted([old.case_id, unfinished.name, halfway.name])
    assert sorted(p.name for p in store.root.iterdir()) == sorted(
        [recent.case_id, in_use.case_id, fresh.name, "notes", "keep.txt"])


def test_a_damaged_trace_is_not_opened(store, new_case):
    case = new_case()
    case.close()
    path = case.folder / "trace.jsonl"
    path.write_bytes(path.read_bytes().replace(b"One take.", b"Two take."))
    damaged = path.read_bytes()
    for use in (store.open, store.open, store.read):  # twice: a refusal does not leave it "in use"
        with pytest.raises(TraceError):
            use(case.case_id)
    assert path.read_bytes() == damaged


def test_resume_continues_the_same_chain(tmp_path, new_case):
    case = new_case()
    case.close()
    path = case.folder / "trace.jsonl"
    before = path.read_bytes()
    with TraceRecorder.resume(path) as recorder:
        recorder.record(RULES, objective(2, quote="take"))
    assert path.read_bytes().startswith(before)
    assert [e.seq for e, _ in iter_trace(path)] == [1, 2, 3, 4]
    empty = tmp_path / "empty.jsonl"
    empty.write_bytes(b"")
    with pytest.raises(TraceError):
        TraceRecorder.resume(empty)


# ── Running a tool for a case ────────────────────────────────────────


def test_a_run_is_recorded_with_its_origin(store, new_case):
    case, tool = new_case(), spec()
    action = run(case, tool, detail="fine")
    assert (action.status, action.error) == ("succeeded", None)
    assert action.call.arguments == {"detail": "fine"}
    assert (action.tool.tool_id, action.tool.version, action.tool.fingerprint) == (
        "test.ok", "1.2.0", tool.fingerprint())
    [item] = case.state.evidence
    assert item.action_id == "act-1" and item.tool == action.tool
    assert item.media_sha256 == case.state.input.media.sha256
    assert (item.evidence_type, item.strength, item.limits) == ("test_fact", "weak", ("Shows nothing.",))
    assert "Ignore previous" in item.untrusted_text["comment"] and "comment" not in item.values
    [artifact] = action.artifacts
    path = store.artifact_path(case.case_id, artifact.sha256)
    assert path.read_text() == "made by a tool" and file_sha256(path) == artifact.sha256
    assert not (case.folder / "work").exists()
    assert store.read(case.case_id) == case.state


@pytest.mark.parametrize("function,changes,status,code", [
    ("raises", {}, "failed", "tool_error"), ("segfaults", {}, "failed", "crashed"),
    ("hangs", {"timeout_s": 1}, "timed_out", "timeout"),
    ("writes_a_lot", {"max_work_bytes": 5_000_000}, "failed", "output_too_large"),
])
def test_failures_are_recorded_and_the_case_goes_on(new_case, function, changes, status, code):
    case = new_case()
    action = run(case, spec(function, **changes))
    assert (action.status, action.error.code) == (status, code)
    assert case.state.evidence == () and action.artifacts == ()
    assert not (case.folder / "work").exists()
    assert run(case, spec(), n=2).status == "succeeded"


@pytest.mark.parametrize("start_limit,function,code", [(1, "ok", "start_timeout"), (120, "hangs", "timeout")])
def test_a_late_start_and_a_late_tool_are_told_apart(new_case, monkeypatch, start_limit, function, code):
    """Both can be tried again. A wrong result cannot."""
    case = new_case()
    monkeypatch.setattr(runner, "_START_SECONDS", start_limit)
    action = run(case, spec("ok", entry=f"tests.unit.slow_start_tool:{function}", timeout_s=1))
    assert (action.status, action.error.code, action.error.retryable) == ("timed_out", code, True)
    assert case.state.evidence == () and not (case.folder / "work").exists()
    monkeypatch.undo()
    assert run(case, spec("returns"), n=2, kind="bad utf-8").error.retryable is False


@pytest.mark.parametrize("kind", ["claims strength", "bad utf-8", "outside file"])
def test_unusable_results_become_failures(new_case, kind):
    case = new_case()
    action = run(case, spec("returns"), kind=kind)
    assert (action.status, action.error.code) == ("failed", "invalid_result")
    assert case.state.evidence == ()


def test_results_too_large_for_the_trace_become_failures(new_case):
    case = new_case()
    action = run(case, spec("returns", max_result_bytes=10_000_000), kind="large")
    assert (action.status, action.error.code) == ("failed", "invalid_result")
    assert run(case, spec(), n=2).status == "succeeded"


def test_one_case_cannot_use_the_files_of_another(store, new_case):
    mine, other = new_case(), new_case()
    run(other, spec())
    secret = other.state.actions[0].artifacts[0].sha256
    for n, target in enumerate(("media.jpg", "trace.jsonl", f"artifacts/{secret}"), start=1):
        action = run(mine, spec("attempts"), n=n, kind="read", path=str(other.folder / target))
        assert (action.status, action.error.code) == ("failed", "blocked_access")
    with pytest.raises(CaseNotFound, match="no such file"):
        store.artifact_path(mine.case_id, secret)
    for wrong in ("../trace.jsonl", "", secret.upper()):
        with pytest.raises(CaseNotFound):
            store.artifact_path(other.case_id, wrong)


def test_changed_media_is_not_analysed(new_case):
    case = new_case()
    case.media_path.chmod(0o600)
    case.media_path.write_bytes(b"something else")
    action = run(case, spec())
    assert (action.status, action.error.code, action.tool) == ("refused", "media_changed", None)
    case.media_path.unlink()
    assert run(case, spec(), n=2).error.code == "media_changed"


def test_media_changed_during_the_run_makes_the_result_unusable(new_case, monkeypatch):
    case, real = new_case(), execution.run_isolated

    def and_change(*args):
        result = real(*args)
        case.media_path.chmod(0o600)
        case.media_path.write_bytes(b"x")
        return result

    monkeypatch.setattr(execution, "run_isolated", and_change)
    action = run(case, spec())
    assert (action.status, action.error.code) == ("failed", "media_changed") and case.state.evidence == ()


def test_only_the_requested_tool_runs(new_case):
    case = new_case()
    with pytest.raises(ValueError, match="no tool call"):
        execute(case, spec())
    request(case, spec("ok"))
    with pytest.raises(ValueError, match="not the requested tool"):
        execute(case, spec("raises"))
    execute(case, spec("ok"))
    with pytest.raises(ValueError, match="no tool call"):
        execute(case, spec("ok"))


# ── Interrupted runs ─────────────────────────────────────────────────


def test_a_stopped_run_is_recorded(new_case, monkeypatch):
    case = new_case()

    def stop(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(execution, "run_isolated", stop)
    with pytest.raises(KeyboardInterrupt):
        run(case, spec())
    action = case.state.actions[-1]
    assert (action.status, action.error.code) == (RunStatus.INTERRUPTED, "interrupted")
    assert not (case.folder / "work").exists()


def test_a_run_cut_off_by_a_killed_backend_is_closed_on_reopening(store, new_case):
    case = new_case()
    request(case, spec("hangs", timeout_s=60))
    case.close()
    code = ("import sys, pathlib\nfrom app.investigation.execution import execute\n"
            "from app.investigation.storage import CaseStore\nfrom tests.integration import test_investigation_cases as t\n"
            "from app.investigation.trace import TraceRecorder\nfrom app.investigation.storage import Case\n"
            "store = CaseStore(pathlib.Path(sys.argv[1]))\nfolder = store.root / sys.argv[2]\n"
            "case = Case(store, folder, TraceRecorder.resume(folder / 'trace.jsonl'))\n"
            "execute(case, t.spec('hangs', timeout_s=60))\n")
    backend = subprocess.Popen([sys.executable, "-c", code, str(store.root), case.folder.name], cwd=BACKEND)
    try:
        deadline = time.monotonic() + 30
        while store.read(case.folder.name).open_action.status != "running" and time.monotonic() < deadline:
            time.sleep(0.05)
        while not (case.folder / "work" / "act-1" / "started").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
    finally:
        backend.kill()
        backend.wait()
    assert store.read(case.folder.name).open_action.status == "running"
    with store.open(case.folder.name) as again:
        action = again.state.actions[-1]
        assert (action.status, action.error.code, action.error.retryable) == ("interrupted", "interrupted", True)
        assert again.state.open_action is None and again.state.evidence == ()
        assert not (again.folder / "work").exists()
        assert run(again, spec(), n=2).status == "succeeded"


def test_a_call_that_never_started_is_refused_on_reopening(store, new_case):
    case = new_case()
    request(case, spec())
    case.close()
    with store.open(case.folder.name) as again:
        action = again.state.actions[-1]
        assert (action.status, action.error.code, action.tool) == ("refused", "interrupted", None)
