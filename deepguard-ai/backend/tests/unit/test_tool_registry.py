"""Manifests, fingerprints, the registry and the approval command. No tool runs here."""

import json
import sys

import pytest

from app.tools import approve
from app.tools import manifest as rules
from app.tools.approve import Stop
from app.tools.contract import ArtifactFile, Observation, ToolOutput
from app.tools.fingerprint import ToolProblem, read_tool
from app.tools.manifest import ManifestError, parse_manifest
from app.tools.registry import LOCK_FILE, ToolRegistry, ToolUnavailable, read_lock
from tests.contract.workspace import BACKEND, SAMPLES, Terminal, Workspace

SAMPLE = json.loads((BACKEND / SAMPLES / "measure_size" / "manifest.json").read_text())
TOOL = "measure_size"


def build(**changes):
    return parse_manifest(json.dumps({**SAMPLE, **changes}).encode())


@pytest.fixture
def space(tmp_path):
    return Workspace(tmp_path)


# ── Manifest ─────────────────────────────────────────────────────────


def test_the_sample_manifest_is_valid():
    assert build().id == TOOL


def test_a_tested_tool_names_the_report_of_its_own_version():
    assert build(validation={"status": "tested", "report": f"{TOOL}-1.0.0"}).validation.report
    for wrong in (None, f"{TOOL}-1.0.1", "other_tool-1.0.0", "../report", "trust me"):
        with pytest.raises(ManifestError):
            build(validation={"status": "tested", "report": wrong})
    with pytest.raises(ManifestError):
        build(validation={"status": "unvalidated", "report": f"{TOOL}-1.0.0"})


ARGUMENT = {"type": "number", "description": "x", "required": True, "minimum": 0, "maximum": 1}


@pytest.mark.parametrize("changes", [
    {"approved": True}, {"fingerprint": "a" * 64}, {"id": "../x"}, {"id": "Has Space"}, {"version": "1.0"},
    {"version": "01.0.0"}, {"category": "magic"}, {"media_types": []}, {"media_types": ["text/html"]},
    {"evidence_type": "deepfake_score"}, {"summary": ""}, {"summary": "x" * 201}, {"summary": "two\nlines"},
    {"summary": "hidden\u200btext"}, {"summary": "turned\u202etext"}, {"cannot_show": []}, {"cannot_show": ["a\tb"]},
    {"permissions": {"network": "full", "files": "case_media_read_only"}},
    {"permissions": {"network": "none", "files": "all"}},
    {"permissions": {"network": "none", "files": "case_media_read_only", "shell": True}}, {"permissions": {}},
    {"limits": {"seconds": 121, "memory_mb": 512}}, {"limits": {"seconds": 10, "memory_mb": 2049}},
    {"limits": {"seconds": 0, "memory_mb": 512}}, {"limits": {"seconds": True, "memory_mb": 512}},
    {"limits": {"seconds": "10", "memory_mb": 512}},
    {"validation": {"status": "validated", "report": "me"}}, {"provenance": {**SAMPLE["provenance"], "licence": "GPL-3.0"}},
    {"provenance": {**SAMPLE["provenance"], "source": "internet"}},
    {"arguments": {"path": {"type": "string", "description": "x", "required": True}}},
    {"arguments": {"a": {**ARGUMENT, "minimum": 2}}}, {"arguments": {"a": {**ARGUMENT, "description": "a\nb"}}},
    {"arguments": {"a": {"type": "number", "description": "x", "required": True}}}, {"arguments": {"A b": ARGUMENT}},
    {"output": {}}, {"output": {"a": {"type": "text", "description": "x", "required": True}}},
    {"output": {"a": {"type": "choice", "description": "x", "required": True}}},
    {"artifact_types": ["text/html"]},
], ids=lambda c: json.dumps(c)[:60])
def test_a_manifest_outside_the_rules_is_refused(changes):
    with pytest.raises(ManifestError):
        build(**changes)


@pytest.mark.parametrize("key", sorted(SAMPLE))
def test_every_field_is_required(key):
    with pytest.raises(ManifestError):
        parse_manifest(json.dumps({k: v for k, v in SAMPLE.items() if k != key}).encode())


@pytest.mark.parametrize("data", [
    pytest.param(b"", id="empty"), pytest.param(b"[]", id="list"), pytest.param(b"\xff{}", id="not utf-8"),
    pytest.param(b'{"id": "a1", "id": "b1"}', id="repeated key"), pytest.param(b"[" * 20_000, id="deep"),
    pytest.param(b" " * 40_000 + b"{}", id="too large"),
])
def test_damaged_json_is_refused(data):
    with pytest.raises(ManifestError):
        parse_manifest(data)


def test_a_repeated_key_is_refused_even_if_all_else_is_right():
    data = json.dumps(SAMPLE)
    parse_manifest(data.encode())
    with pytest.raises(ManifestError, match="repeats a key"):
        parse_manifest(data.replace('"version"', '"version": "9.9.9", "version"', 1).encode())


@pytest.mark.parametrize("arguments", [
    {}, {"detail": "none"}, {"detail": None}, {"detail": ["full"]}, {"detail": "full", "path": "/etc/passwd"},
    {"detail": "full; rm -rf /"}, {"detail": "../../.env"}, {"detail": "full", "count": 0}, {"detail": "full", "count": 17},
    {"detail": "full", "count": 2.0}, {"detail": "full", "count": True}, {"detail": "full", "count": "2"},
    {"detail": "full", "count": 10**400}, {"detail": "full", "count": None},
], ids=lambda a: str(a)[:50])
def test_arguments_outside_the_manifest_are_refused(arguments):
    with pytest.raises(ManifestError) as caught:
        rules.check_arguments(build(), arguments)
    assert "passwd" not in str(caught.value) and "rm -rf" not in str(caught.value)


def test_numbers_and_lists_are_bounded():
    manifest = build(arguments={
        "at": {**ARGUMENT, "maximum": 60}, "times": {**ARGUMENT, "type": "number_list", "max_items": 2},
        "deep": {"type": "boolean", "description": "x", "required": False}})
    rules.check_arguments(manifest, {"at": 1.5, "times": [0, 1], "deep": False})
    for wrong in ({"at": float("nan")}, {"at": float("inf")}, {"at": 61}, {"times": []}, {"times": [0, 0, 0]},
                  {"times": [2]}, {"times": ["0"]}, {"deep": 1}):
        with pytest.raises(ManifestError):
            rules.check_arguments(manifest, {"at": 1, "times": [1], **wrong})


GOOD = {"size_bytes": 3, "known_type": True}


@pytest.mark.parametrize("values,text", [
    ({"size_bytes": 3}, {}), ({**GOOD, "verdict": "fake"}, {}), ({**GOOD, "size_bytes": "3"}, {}),
    ({**GOOD, "size_bytes": 3.5}, {}), ({**GOOD, "known_type": 1}, {}), ({**GOOD, "first_bytes": ["a"]}, {}),
    (GOOD, {"other": "x"}),
])
def test_output_must_match_the_manifest(values, text):
    with pytest.raises(ManifestError):
        rules.clean_output(build(), ToolOutput(observations=(Observation(values=values, untrusted_text=text),)))


def test_output_is_bounded_and_its_text_cleaned():
    text = "a\x00b\x1b[31m\u202ec\nd" + "x" * 1000
    output = ToolOutput(observations=(Observation(values=GOOD, untrusted_text={"start": text}),))
    cleaned = rules.clean_output(build(), output).observations[0].untrusted_text["start"]
    assert cleaned.startswith("ab[31mc dxx") and len(cleaned) == 500
    with pytest.raises(ManifestError):
        rules.clean_output(build(), ToolOutput(observations=output.observations * 101))
    with pytest.raises(ManifestError):
        rules.clean_output(build(), ToolOutput(artifacts=(ArtifactFile(file="a.png", media_type="image/png"),)))


# ── Fingerprint ──────────────────────────────────────────────────────


def fingerprint(space, name=TOOL):
    return read_tool(space.tools / name, space.root).fingerprint


def test_the_fingerprint_covers_everything_that_runs(space):
    files = read_tool(space.tools / TOOL, space.root).code.files
    assert {f"{SAMPLES.as_posix()}/{TOOL}/tool.py", f"{SAMPLES.as_posix()}/{TOOL}/manifest.json",
            "app/media/validation.py", "app/media/frames.py", "app/core/config.py", "app/media/__init__.py",
            "app/tools/contract.py"} <= set(files)
    before = fingerprint(space)
    for file in files:
        original = (space.root / file).read_bytes()
        (space.root / file).write_bytes(original + b"\n")
        assert fingerprint(space) != before, file
        (space.root / file).write_bytes(original)
    assert fingerprint(space) == before


def test_the_fingerprint_is_the_same_on_windows_and_linux(space):
    before = fingerprint(space)
    for path in space.root.rglob("*"):
        if path.suffix in (".py", ".json"):
            path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert fingerprint(space) == before
    (space.root / "app" / "reporting" / "result.py").write_text("unused = 1")
    assert fingerprint(space) == before, "code that the tool does not use has no effect"


@pytest.mark.parametrize("source", [
    "from . import helper", "from .helper import x", "import tests.contract.sample_tools.new_tool.helper",
    "def run(c):\n    from tests.contract.sample_tools.new_tool import helper",
])
def test_helpers_are_found_however_they_are_imported(space, source):
    folder = space.add_tool("new_tool", source)
    (folder / "helper.py").write_text("import app.forensics.noise")
    files = read_tool(folder, space.root).code.files
    assert {f"{SAMPLES.as_posix()}/new_tool/helper.py", "app/forensics/noise.py"} <= set(files)


@pytest.mark.parametrize("module", [
    "app.tools.approve", "app.tools.registry", "app.investigation.storage", "app.api", "app.llm.provider_factory",
    "app.detectors.sightengine", "tests.contract.sample_tools.measure_size.tool",
])
def test_a_tool_may_not_use_other_project_code(space, module):
    package, _, name = module.rpartition(".")
    for source in (f"import {module}", f"from {package} import {name}"):
        folder = space.add_tool("new_tool", source)
        with pytest.raises(ToolProblem, match="may not use"):
            read_tool(folder, space.root)
        for file in folder.iterdir():
            file.unlink()
        folder.rmdir()


def test_the_folder_must_have_the_agreed_form(space):
    folder = space.tools / TOOL
    for extra in ("module.pyd", "tool.pyc", "data.bin", "notes.txt"):
        (folder / extra).write_bytes(b"x")
        with pytest.raises(ToolProblem, match="may hold only"):
            read_tool(folder, space.root)
        (folder / extra).unlink()
    (folder / "sub").mkdir()
    with pytest.raises(ToolProblem):
        read_tool(folder, space.root)
    (folder / "sub").rmdir()
    space.change_manifest(TOOL, id="other_name")
    with pytest.raises(ToolProblem, match="name of the tool"):
        read_tool(folder, space.root)
    space.change_manifest(TOOL, id=TOOL)
    (folder / "tool.py").write_text("def broken(")
    with pytest.raises(ToolProblem, match="cannot be read as Python"):
        read_tool(folder, space.root)
    (folder / "tool.py").unlink()
    with pytest.raises(ToolProblem):
        read_tool(folder, space.root)


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links to files need extra rights on Windows")
def test_a_file_of_a_tool_may_not_be_a_link(space):
    path = space.tools / TOOL / "tool.py"
    path.rename(space.root / "elsewhere.py")
    path.symlink_to(space.root / "elsewhere.py")
    with pytest.raises(ToolProblem, match="is a link"):
        read_tool(space.tools / TOOL, space.root)


# ── Registry ─────────────────────────────────────────────────────────


def reason(space, name=TOOL):
    registry = space.registry()
    assert name not in {m.id for m in registry.available()}
    with pytest.raises(ToolUnavailable) as caught:
        registry.verified(name)
    return caught.value.code


def test_a_folder_alone_approves_nothing(space):
    assert reason(space) == "not_approved"
    assert reason(space, "no_such_tool") == "unknown_tool"


def test_an_approved_tool_is_found_and_described(space, monkeypatch):
    space.approve(TOOL, monkeypatch)
    registry = space.registry()
    assert [m.id for m in registry.available("image/jpeg", "structure")] == [TOOL]
    assert registry.available("video/mp4") == () == registry.available(category="metadata")
    assert registry.categories() == {"structure": 1} and registry.categories("video/mp4") == {}
    assert registry.verified(TOOL).manifest.version == "1.0.0"


@pytest.mark.parametrize("file", [
    f"{SAMPLES.as_posix()}/{TOOL}/tool.py", f"{SAMPLES.as_posix()}/{TOOL}/manifest.json", "app/media/validation.py",
    "app/core/config.py", "app/tools/contract.py",
])
def test_one_changed_byte_makes_a_tool_unavailable(space, monkeypatch, file):
    space.approve(TOOL, monkeypatch)
    running = space.registry()
    path = space.root / file
    path.write_bytes(path.read_bytes() + b" ")
    assert reason(space) == "changed"
    with pytest.raises(ToolUnavailable) as caught:
        running.verified(TOOL)  # also without a restart
    assert caught.value.code == "changed"


def test_a_missing_or_replaced_folder_is_noticed(space, monkeypatch):
    space.approve(TOOL, monkeypatch)
    (space.tools / TOOL).rename(space.tools / "elsewhere")
    assert reason(space) == "missing"
    from tests.integration.test_tool_runner import link_folder
    link_folder(space.tools / TOOL, space.tools / "elsewhere")
    assert reason(space) == "missing"


@pytest.mark.parametrize("text", [
    "", "{}", '{"format": 2, "tools": []}', '{"format": 1, "tools": [], "allow_all": true}',
    '{"format": 1, "tools": [{"tool_id": "measure_size"}]}', '{"format": 1, "tools": ["*"]}',
])
def test_a_damaged_lock_file_approves_nothing(space, monkeypatch, text):
    space.approve(TOOL, monkeypatch)
    running = space.registry()
    space.lock.write_text(text)
    for registry in (running, space.registry()):
        with pytest.raises(ToolUnavailable):
            registry.verified(TOOL)
    assert space.registry().available() == ()
    space.lock.unlink()
    assert space.registry().available() == ()


def test_two_entries_for_one_tool_are_refused(space, monkeypatch):
    space.approve(TOOL, monkeypatch)
    lock = json.loads(space.lock.read_text())
    lock["tools"].append({**lock["tools"][0], "version": "1.0.1"})
    space.lock.write_text(json.dumps(lock))
    assert space.registry().available() == ()


def test_the_backend_never_imports_tool_code(space, monkeypatch):
    space.add_tool("new_tool", "raise SystemExit('this must not run')\n")
    space.approve("new_tool", monkeypatch)
    assert [m.id for m in space.registry().available()] == ["new_tool"]


# ── Approval command ─────────────────────────────────────────────────


@pytest.fixture
def terminal(monkeypatch):
    """A person at a terminal, who types what the test says."""
    monkeypatch.setattr(approve.sys, "stdin", Terminal())

    def types(answer):
        monkeypatch.setattr("builtins.input", lambda _: answer() if callable(answer) else answer)

    return types


def statuses(space):
    return [(e["version"], e["status"]) for e in json.loads(space.lock.read_text())["tools"]]


def test_without_a_terminal_nothing_is_approved(space, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: f"{TOOL} 1.0.0")
    monkeypatch.setattr(approve.sys, "stdin", open(space.lock))  # not a terminal
    with pytest.raises(Stop, match="terminal"):
        space.command("approve", TOOL)
    monkeypatch.setattr(approve.sys, "stdin", Terminal())
    monkeypatch.setenv("DEEPGUARD_TOOL_PROCESS", "1")
    with pytest.raises(Stop, match="terminal"):
        space.command("approve", TOOL)
    assert statuses(space) == []


@pytest.mark.parametrize("answer", ["", "y", "yes", TOOL, "measure_size 1.0.1", "Measure_Size 1.0.0"])
def test_a_wrong_answer_approves_nothing(space, terminal, answer):
    terminal(answer)
    with pytest.raises(Stop):
        space.command("approve", TOOL)
    assert statuses(space) == []


def test_the_reviewer_sees_what_matters(space, terminal, capsys):
    space.add_tool("new_tool", "import subprocess, numpy\ndef run(c): ...")
    message = space.command("check", "new_tool")
    shown = capsys.readouterr().out
    assert "not approved" in message and statuses(space) == []
    assert "LOOK CLOSELY at the use of: subprocess" in shown and "numpy" in shown
    assert "new_tool/tool.py" in shown and fingerprint(space, "new_tool") in shown and "case_media_read_only" in shown


def test_the_life_of_a_tool(space, terminal):
    terminal(f"{TOOL} 1.0.0")
    space.command("approve", TOOL)
    old = {p: p.read_bytes() for p in (space.tools / TOOL).iterdir()}
    with pytest.raises(Stop, match="approved already"):
        space.command("approve", TOOL)

    space.command("disable", TOOL)
    assert reason(space) == "disabled"
    with pytest.raises(Stop, match="Use enable"):
        space.command("approve", TOOL)
    terminal("yes")
    with pytest.raises(Stop):
        space.command("enable", TOOL)
    terminal(f"{TOOL} 1.0.0")
    space.command("enable", TOOL)
    assert space.registry().available()

    (space.tools / TOOL / "tool.py").write_text("def run(context): ...")
    for command in ("approve", "check"):
        with pytest.raises(Stop, match="Raise the version"):
            space.command(command, TOOL)
    space.change_manifest(TOOL, version="1.1.0")
    terminal(f"{TOOL} 1.1.0")
    space.command("approve", TOOL)
    assert statuses(space) == [("1.0.0", "retired"), ("1.1.0", "approved")]

    for path, data in old.items():  # going back
        path.write_bytes(data)
    assert reason(space) == "changed"
    terminal(f"{TOOL} 1.0.0")
    space.command("approve", TOOL)
    assert statuses(space) == [("1.0.0", "approved"), ("1.1.0", "retired")]

    space.command("retire", TOOL)
    assert reason(space) == "retired"
    for command in ("retire", "disable"):
        with pytest.raises(Stop, match="nothing to"):
            space.command(command, TOOL)


def test_disabled_code_cannot_change_before_it_is_enabled(space, terminal):
    terminal(f"{TOOL} 1.0.0")
    space.command("approve", TOOL)
    space.command("disable", TOOL)
    (space.tools / TOOL / "tool.py").write_text("def run(context): ...")
    with pytest.raises(Stop, match="Raise the version"):
        space.command("enable", TOOL)


def test_a_change_during_the_review_stops_the_approval(space, terminal):
    def edit_then_answer():
        (space.tools / TOOL / "tool.py").write_text("def run(context): ...")
        return f"{TOOL} 1.0.0"

    terminal(edit_then_answer)
    with pytest.raises(Stop, match="changed while"):
        space.command("approve", TOOL)
    assert statuses(space) == []


def test_a_withdrawn_approval_works_without_a_restart(space, terminal):
    terminal(f"{TOOL} 1.0.0")
    space.command("approve", TOOL)
    running = space.registry()
    space.command("disable", TOOL)
    with pytest.raises(ToolUnavailable) as caught:
        running.verified(TOOL)
    assert caught.value.code == "disabled"


def test_an_update_needs_a_restart(space, terminal):
    """A running app must not switch to other code in the middle of its work."""
    terminal(f"{TOOL} 1.0.0")
    space.command("approve", TOOL)
    running = space.registry()
    space.change_manifest(TOOL, version="1.0.1")
    terminal(f"{TOOL} 1.0.1")
    space.command("approve", TOOL)
    with pytest.raises(ToolUnavailable, match="Restart"):
        running.verified(TOOL)
    assert space.registry().verified(TOOL).manifest.version == "1.0.1"


@pytest.mark.parametrize("name", ["../measure_size", "", ".", "nothing", "/etc"])
def test_only_a_folder_name_is_accepted(space, terminal, name):
    terminal("x")
    with pytest.raises(Stop, match="no such tool"):
        space.command("approve", name)


def test_the_command_line_stops_with_an_error_code(monkeypatch, capsys):
    monkeypatch.setattr(approve.sys, "argv", ["approve", "approve", "nothing"])
    assert approve.main() == 1
    assert "nothing was changed" in capsys.readouterr().err


def test_the_registry_uses_the_real_files_by_default():
    approved = {e.tool_id for e in read_lock(LOCK_FILE).tools if e.status == "approved"}
    assert {m.id for m in ToolRegistry().available()} == approved
