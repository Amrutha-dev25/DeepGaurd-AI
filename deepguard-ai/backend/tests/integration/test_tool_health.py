"""The six tools through the whole A3 route: approval, gate, own process, evidence. And the health check."""

import json

import pytest

from app.investigation.execution import execute_requested
from app.investigation.intake import open_case
from app.investigation.storage import CaseStore
from app.tools.health import SAMPLE_FILES, check_health, simple_arguments
from app.tools.registry import LOCK_FILE, TOOLS_DIR, ToolUnavailable
from tests.contract.workspace import BACKEND, Workspace
from tests.forensic_tool_helpers import MANIFESTS
from tests.integration.test_investigation_cases import request
from tests.unit.investigation_cases import RULES, objective, plan

TOOLS = ("check_file_structure", "compare_thumbnail", "find_copied_regions", "inspect_frames", "read_metadata",
         "scan_timeline")


class Named:
    def __init__(self, tool_id):
        self.tool_id = tool_id


@pytest.fixture
def space(tmp_path):
    return Workspace(tmp_path, TOOLS_DIR.relative_to(BACKEND))


def test_the_six_planned_tools_exist():
    assert tuple(MANIFESTS) == TOOLS


def test_no_tool_is_approved_by_this_code():
    """Approved entries can come only from the developer's own command and commit."""
    from app.tools.registry import read_lock

    for entry in read_lock(LOCK_FILE).tools:
        assert entry.tool_id in TOOLS


@pytest.mark.parametrize("tool", TOOLS)
def test_each_tool_gives_traceable_evidence(space, tmp_path, monkeypatch, tool):
    space.approve(tool, monkeypatch)
    manifest = MANIFESTS[tool]
    sample = SAMPLE_FILES[next(t for t in manifest.media_types if t in SAMPLE_FILES)]
    store = CaseStore(tmp_path / "cases")
    with sample.open("rb") as source, open_case(store, source, "claim", RULES, ("One take.",)) as case:
        case.record(RULES, objective())
        case.record(RULES, plan())
        for n in (1, 2):
            request(case, Named(tool), n, **simple_arguments(manifest))
            action = execute_requested(case, space.registry()).actions[-1]
            assert action.status == "succeeded", action
        state = case.state
    assert store.read(state.case_id) == state
    [entry] = json.loads(space.lock.read_text())["tools"]
    first, second = ([e for e in state.evidence if e.action_id == a] for a in ("act-1", "act-2"))
    assert first and [e.evidence_id for e in state.evidence] == [f"ev-{i}" for i in range(1, len(state.evidence) + 1)]
    for item in first:
        assert (item.tool.tool_id, item.tool.version, item.tool.fingerprint) == (tool, manifest.version, entry["fingerprint"])
        assert item.media_sha256 == state.input.media.sha256 and item.limits == manifest.cannot_show
        assert (item.strength, item.validation_report, item.confidence) == ("weak", f"{tool}-{manifest.version}", None)
        assert (item.evidence_type, item.independence_group) == (manifest.evidence_type, manifest.independence_group)
    assert [(e.values, e.untrusted_text) for e in first] == [(e.values, e.untrusted_text) for e in second], "reproducible"
    assert [a.sha256 for a in state.actions[0].artifacts] == [a.sha256 for a in state.actions[1].artifacts]


def test_all_tools_are_healthy_here(space, monkeypatch):
    for tool in TOOLS:
        space.approve(tool, monkeypatch)
    registry = space.registry()
    assert check_health(registry) == dict.fromkeys(TOOLS, "ok")
    assert len(registry.available()) == 6 and registry.unavailable == {}


@pytest.mark.parametrize("source", [
    "raise ImportError('a library is missing')", "def run(c):\n    raise RuntimeError",
    "def run(c):\n    return {'observations': [{'values': {'verdict': 'fake'}}]}",
])
def test_a_broken_tool_is_switched_off(space, monkeypatch, source):
    (space.tools / "check_file_structure" / "tool.py").write_text(source)
    for tool in ("check_file_structure", "read_metadata"):
        space.approve(tool, monkeypatch)
    registry = space.registry()
    assert check_health(registry) == {"check_file_structure": "unhealthy", "read_metadata": "ok"}
    assert [m.id for m in registry.available()] == ["read_metadata"]
    with pytest.raises(ToolUnavailable) as caught:
        registry.verified("check_file_structure")
    assert caught.value.code == "unhealthy"
    assert len(space.registry().available()) == 2, "a restart gives it a new chance"


def test_health_without_approved_tools_does_nothing(space):
    assert check_health(space.registry()) == {}
