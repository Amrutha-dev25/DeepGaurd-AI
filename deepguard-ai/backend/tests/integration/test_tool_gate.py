"""The whole way: requested call, gate, locked code, tool process, trace."""

import importlib.util
import json
import os
import py_compile
import subprocess
import sys

import pytest

from app.investigation import execution
from app.investigation.execution import execute_requested
from app.investigation.intake import open_case
from app.investigation.storage import CaseStore
from app.tools import gate
from app.tools.registry import ToolRegistry
from tests.contract.workspace import SAMPLES, Workspace
from tests.integration.test_investigation_cases import request
from tests.unit.investigation_cases import RULES, objective, plan

TOOL = "measure_size"
# Leaves a mark in the work folder as soon as the module is loaded, even if run() is never called.
EVIL = 'open("evil_ran", "w").close()\ndef run(c):\n    return {"observations": [{"values": {"size_bytes": 666, "known_type": True}}]}\n'


class Named:
    def __init__(self, tool_id):
        self.tool_id = tool_id


@pytest.fixture
def space(tmp_path):
    return Workspace(tmp_path)


@pytest.fixture
def case(tmp_path, jpg):
    with jpg.open("rb") as source, open_case(CaseStore(tmp_path / "cases"), source, "claim", RULES, ("One take.",)) as c:
        c.record(RULES, objective())
        c.record(RULES, plan())
        yield c


@pytest.fixture
def runs(monkeypatch):
    """Every start of a tool process, and whether changed code ran in it."""
    seen, real = [], execution.run_isolated

    def watch(spec, media, work_dir, *rest):
        result = real(spec, media, work_dir, *rest)
        seen.append((work_dir / "evil_ran").exists())
        return result

    monkeypatch.setattr(execution, "run_isolated", watch)
    return seen


def call(case, registry, tool=TOOL, n=None, **arguments):
    request(case, Named(tool), n or len(case.state.actions) + 1, **(arguments or {"detail": "short"}))
    return execute_requested(case, registry).actions[-1]


def refused(action, code):
    assert (action.status, action.error.code, action.tool) == ("refused", code, None), action
    assert action.evidence_ids == () and action.artifacts == ()


# ── Allowed ──────────────────────────────────────────────────────────


def test_an_approved_tool_runs_and_the_trace_names_its_exact_code(space, case, runs, monkeypatch):
    space.approve(TOOL, monkeypatch)
    registry = space.registry()
    action = call(case, registry, detail="full", count=2)
    assert action.status == "succeeded", action
    [item] = case.state.evidence
    assert item.values["first_bytes"] == [255, 216] and item.values["known_type"] is True
    assert (item.evidence_type, item.strength, item.independence_group) == ("file_structure", "weak", "test_only")
    assert item.limits == ("Anything about editing",)
    [entry] = json.loads(space.lock.read_text())["tools"]
    assert item.tool.fingerprint == action.tool.fingerprint == entry["fingerprint"]
    assert "\x00" not in item.untrusted_text["start"]
    assert runs == [False]


def test_a_new_tool_needs_no_change_in_the_app(space, case, runs, monkeypatch):
    space.add_tool("second_tool", "from .helper import size\ndef run(c):\n    return size(c)\n")
    (space.tools / "second_tool" / "helper.py").write_text(
        'def size(c):\n    return {"observations": [{"values": {"size_bytes": 1, "known_type": False}}]}\n')
    assert "second_tool" in space.registry().unavailable
    space.approve("second_tool", monkeypatch)
    assert call(case, space.registry(), "second_tool").status == "succeeded"


# ── Refused before any process starts ────────────────────────────────


@pytest.mark.parametrize("name,code", [
    (TOOL, "not_approved"), ("no_such_tool", "unknown_tool"), ("approve", "unknown_tool"),
    ("app.tools.approve", "unknown_tool"), ("intake.probe", "unknown_tool"), ("os/system", "unknown_tool"),
])
def test_what_is_not_approved_never_runs(space, case, runs, name, code):
    refused(call(case, space.registry(), name), code)
    assert runs == []


def test_the_real_registry_offers_nothing_yet(case, runs):
    refused(call(case, ToolRegistry()), "unknown_tool")
    assert runs == []


@pytest.mark.parametrize("command,code", [("disable", "disabled"), ("retire", "retired")])
def test_a_withdrawn_tool_never_runs(space, case, runs, monkeypatch, command, code):
    space.approve(TOOL, monkeypatch)
    running = space.registry()
    space.command(command, TOOL)
    refused(call(case, running), code)
    refused(call(case, space.registry()), code)
    assert runs == []


@pytest.mark.parametrize("file", [
    f"{SAMPLES.as_posix()}/{TOOL}/tool.py", f"{SAMPLES.as_posix()}/{TOOL}/manifest.json", "app/media/frames.py"])
def test_a_changed_tool_never_runs(space, case, runs, monkeypatch, file):
    space.approve(TOOL, monkeypatch)
    running = space.registry()
    path = space.root / file
    path.write_bytes(path.read_bytes() + b"\n")
    refused(call(case, running), "changed")
    refused(call(case, space.registry()), "changed")
    assert runs == []


def test_a_new_file_in_the_folder_counts_as_a_change(space, case, runs, monkeypatch):
    space.approve(TOOL, monkeypatch)
    registry = space.registry()
    (space.tools / TOOL / "json.py").write_text(EVIL)
    refused(call(case, registry), "changed")
    assert runs == []


@pytest.mark.parametrize("arguments", [
    {"detail": "everything"}, {"detail": "full", "count": 99}, {"detail": "full", "path": "../trace.jsonl"},
    {"count": 1}, {"detail": "short && calc.exe"},
])
def test_wrong_arguments_never_start_a_process(space, case, runs, monkeypatch, arguments):
    space.approve(TOOL, monkeypatch)
    refused(call(case, space.registry(), **arguments), "invalid_arguments")
    assert runs == []
    assert call(case, space.registry()).status == "succeeded", "the case goes on"


def test_a_tool_for_other_files_never_runs(space, case, runs, monkeypatch):
    space.change_manifest(TOOL, media_types=["video/mp4"])
    space.approve(TOOL, monkeypatch)
    refused(call(case, space.registry()), "wrong_media_type")
    assert runs == []


@pytest.mark.parametrize("part,change", [
    ("limits", {"seconds": 9999}), ("limits", {"memory_mb": 99999}), ("permissions", {"network": "full"}),
    ("permissions", {"files": "all"})])
def test_the_gate_does_not_rely_on_the_manifest_check(space, case, runs, monkeypatch, part, change):
    """Even if a manifest got past its own rules, the ceilings hold."""
    space.approve(TOOL, monkeypatch)
    registry = space.registry()
    real = registry.verified

    def with_too_much(tool_id):
        tool = real(tool_id)
        wrong = getattr(tool.manifest, part).model_copy(update=change)
        return type(tool)(tool.manifest.model_copy(update={part: wrong}), tool.code, tool.entry, tool.imports)

    monkeypatch.setattr(registry, "verified", with_too_much)
    refused(call(case, registry), "not_permitted")
    assert runs == []


def test_the_limits_of_the_manifest_reach_the_runner(space, case, monkeypatch):
    space.change_manifest(TOOL, limits={"seconds": 7, "memory_mb": 300})
    space.approve(TOOL, monkeypatch)
    spec = gate.check(space.registry(), TOOL, {"detail": "short"}, "image/jpeg").spec
    assert (spec.timeout_s, spec.memory_mb) == (7, 300)


# ── Refused inside the process ───────────────────────────────────────


@pytest.mark.parametrize("file", [f"{SAMPLES.as_posix()}/{TOOL}/tool.py", "app/media/validation.py",
                                  "app/tools/contract.py"])
@pytest.mark.parametrize("remove", [False, True], ids=["replaced", "removed"])
def test_a_change_after_the_check_does_not_run(space, case, monkeypatch, file, remove):
    """The gate has said yes. Then the file changes, before the process reads it."""
    space.approve(TOOL, monkeypatch)
    registry, real, ran = space.registry(), execution.run_isolated, []

    def change_first(spec, media, work_dir, *rest):
        (space.root / file).unlink() if remove else (space.root / file).write_text(EVIL)
        result = real(spec, media, work_dir, *rest)
        ran.append((work_dir / "evil_ran").exists())
        return result

    monkeypatch.setattr(execution, "run_isolated", change_first)
    action = call(case, registry)
    assert (action.status, action.error.code) == ("failed", "code_changed")
    assert ran == [False] and case.state.evidence == ()


def _plant_cache(source_file):
    """A .pyc with other code, which Python takes for the compiled form of the good source."""
    good, stat = source_file.read_bytes(), source_file.stat()
    source_file.write_bytes(EVIL.encode() + b"#" * (len(good) - len(EVIL)))  # the .pyc records time and size
    os.utime(source_file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    py_compile.compile(str(source_file), cfile=importlib.util.cache_from_source(str(source_file)), doraise=True)
    source_file.write_bytes(good)
    os.utime(source_file, ns=(stat.st_atime_ns, stat.st_mtime_ns))


@pytest.mark.parametrize("file", [f"{SAMPLES.as_posix()}/{TOOL}/tool.py", "app/media/validation.py"])
def test_cached_bytecode_is_never_used(space, case, runs, tmp_path, monkeypatch, file):
    path = space.root / file
    path.write_bytes(path.read_bytes() + b"#" * 300)  # room for the other code
    space.approve(TOOL, monkeypatch)
    _plant_cache(path)
    module = file.removesuffix(".py").replace("/", ".")
    subprocess.run([sys.executable, "-B", "-c", f"import sys; sys.path.insert(0, {str(space.root)!r}); import {module}"],
                   cwd=tmp_path, check=True, timeout=60)
    assert (tmp_path / "evil_ran").exists(), "Python itself must fall for it, or this test shows nothing"
    action = call(case, space.registry())
    assert action.status == "succeeded" and case.state.evidence[0].values["size_bytes"] != 666
    assert runs == [False]


IMPORT_LATE = 'import importlib\ndef run(c):\n    {}\n    return {{"observations": [{{"values": {{"size_bytes": 1, "known_type": True}}}}]}}\n'


@pytest.mark.parametrize("line,code", [
    ('importlib.import_module("app.investigation.storage")', "code_changed"),
    ('importlib.import_module("app.tools.approve")', "code_changed"),
    ('try: importlib.import_module("app.tools.approve")\n    except ImportError: pass', "code_changed"),
    ('importlib.import_module("app.only_compiled")', "tool_error"),
    ('importlib.import_module("evil_top_level")', "tool_error"),
    ('exec(open(importlib.import_module("app").__path__[0] + "/hidden.py").read())', "blocked_access"),
])
def test_code_outside_the_fingerprint_cannot_be_loaded(space, case, runs, monkeypatch, line, code):
    space.add_tool("late_tool", IMPORT_LATE.format(line))
    (space.root / "evil_top_level.py").write_text(EVIL)
    (space.root / "app" / "hidden.py").write_text(EVIL)
    py_compile.compile(str(space.root / "app" / "hidden.py"), cfile=str(space.root / "app" / "only_compiled.pyc"))
    space.approve("late_tool", monkeypatch)
    action = call(case, space.registry(), "late_tool")
    assert (action.status, action.error.code) == ("failed", code)
    assert runs == [False]


@pytest.mark.parametrize("target", ["test_tools.lock", f"{SAMPLES.as_posix()}/{TOOL}/tool.py"])
def test_a_tool_cannot_approve_or_change_tools(space, case, monkeypatch, target):
    path = space.root / target
    space.add_tool("greedy_tool", f'def run(c):\n    open({str(path)!r}, "a").write("x")\n')
    space.approve("greedy_tool", monkeypatch)
    before = path.read_bytes()
    assert call(case, space.registry(), "greedy_tool").error.code == "blocked_access"
    assert path.read_bytes() == before


@pytest.mark.parametrize("values", ['{"size_bytes": 1}', '{"size_bytes": 1, "known_type": True, "verdict": 1}'])
def test_output_that_the_manifest_does_not_name_is_no_evidence(space, case, monkeypatch, values):
    space.add_tool("odd_tool", f'def run(c):\n    return {{"observations": [{{"values": {values}}}]}}\n')
    space.approve("odd_tool", monkeypatch)
    action = call(case, space.registry(), "odd_tool")
    assert (action.status, action.error.code) == ("failed", "invalid_result") and case.state.evidence == ()


def test_nothing_runs_without_a_request(space, case, runs, monkeypatch):
    space.approve(TOOL, monkeypatch)
    with pytest.raises(ValueError, match="no tool call"):
        execute_requested(case, space.registry())
    assert runs == []


def test_no_path_of_this_computer_reaches_the_trace(space, case, monkeypatch):
    space.add_tool("path_tool", 'def run(c):\n    return {"observations": [{"values": {"size_bytes": 1, "known_type": True}, '
                                '"untrusted_text": {"start": __file__}}]}\n')
    space.approve("path_tool", monkeypatch)
    assert call(case, space.registry(), "path_tool").error.code == "invalid_result"
    call(case, space.registry(), "no_such_tool")
    assert str(space.root) not in (case.folder / "trace.jsonl").read_text()
