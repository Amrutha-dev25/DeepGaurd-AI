"""From a real file to a report: real intake, approvals, gate and tools. Only the investigator is scripted."""

import io

import pytest

from app.investigation import events as ev
from app.investigation import models as m
from app.investigation.execution import execute_requested
from app.investigation.intake import open_case
from app.investigation.report import build_report, to_markdown
from app.investigation.storage import CaseStore
from app.investigation.trace import replay, state_hash
from app.investigation.validator import conclude
from tests.contract.workspace import Workspace
from tests.media_samples import (
    add_exif,
    exif,
    jpeg,
    moving_frames,
    picture,
    save_video,
    thumbnail_of,
    with_copy,
)
from tests.unit.investigation_cases import MODEL

CHECKS = (("read_metadata", {"group": "all"}), ("check_file_structure", {}), ("compare_thumbnail", {}),
          ("find_copied_regions", {}))
KINDS = ("metadata_consistency", "editing_software", "file_structure", "resaving", "local_duplication", "provenance_mark")


@pytest.fixture(scope="module")
def registry(tmp_path_factory):
    """The tools as they are in this project, approved in a copy of it."""
    workspace = Workspace(tmp_path_factory.mktemp("claims"), tools="app/tools/builtin")
    patch = pytest.MonkeyPatch()
    for tool in ("read_metadata", "check_file_structure", "compare_thumbnail", "find_copied_regions", "inspect_frames"):
        workspace.approve(tool, patch)
    return workspace.registry()


def photo(edited=False):
    """A photo with a preview. Edited: the picture was changed, and the preview was not."""
    image = picture()
    return add_exif(jpeg(with_copy(image, size=260) if edited else image), exif(thumbnail=thumbnail_of(image)))


def investigate(tmp_path, registry, data, statement, objectives, calls, links, findings):
    case = open_case(CaseStore(tmp_path / "cases"), io.BytesIO(data), "claim", MODEL, (statement,))
    with case:
        for n, (kind, check) in enumerate(objectives, start=1):
            case.record(MODEL, ev.ObjectiveAdded(objective=m.Objective(
                objective_id=f"obj-{n}", kind=kind, question="?", check=check,
                source=m.FromStatement(index=0, quote=statement))))
        case.record(MODEL, ev.PlanSet(plan=m.Plan(version=1, reason="All.", steps=(
            m.PlanStep(step_id="step-1", objective_id="obj-1", purpose="All", tool_id="read_metadata"),))))
        for n, (tool, arguments) in enumerate(calls, start=1):
            case.record(MODEL, ev.ToolRequested(call=m.ToolCall(
                action_id=f"act-{n}", objective_ids=("obj-1",), tool_id=tool, arguments=arguments, reason="Look.")))
            execute_requested(case, registry)
        tools = {e.tool.tool_id: e.evidence_id for e in reversed(case.state.evidence)}
        for tool, objective, relation in links:
            case.record(MODEL, ev.EvidenceAssessed(link=m.EvidenceLink(
                evidence_id=tools[tool], objective_id=objective, relation=relation, note="x")))
        for n, (objective, status, cited) in enumerate(findings, start=1):
            case.record(MODEL, ev.FindingProposed(finding=m.Finding(
                finding_id=f"find-{n}", objective_id=objective, status=status, explanation="x",
                evidence_ids=tuple(tools[t] for t in cited))))
        case.record(MODEL, ev.InvestigationStopped(stop=m.Stop(reason="enough_evidence", explanation="x")))
        conclude(case, registry)
        path = next((tmp_path / "cases").rglob("*.jsonl"))
        assert state_hash(replay(path)) == state_hash(case.state)
    return build_report(path)


ALL = tuple((k, None) for k in KINDS)


def test_an_unchanged_photo(tmp_path, registry):
    report = investigate(
        tmp_path, registry, photo(), "Nobody changed it.", ALL, CHECKS,
        [("check_file_structure", "obj-3", "supports"), ("find_copied_regions", "obj-5", "supports")],
        [("obj-3", "supported", ["check_file_structure"]), ("obj-5", "supported", ["find_copied_regions"])])
    assert report.overall == "no_alteration_evidence" and "does not prove" in report.summary
    assert [o.status for o in report.objectives] == ["unresolved"] * 2 + ["supported"] + ["unresolved"] * 3
    assert report.objectives[4].lowered, "finding no copies supports nothing"
    assert all(e.validation == "accepted" and e.case_id == report.case_id for e in report.evidence) and {e.strength for e in report.evidence} == {"weak"}


def test_an_edited_photo_is_suspicious_and_not_established(tmp_path, registry):
    report = investigate(
        tmp_path, registry, photo(edited=True), "Nobody changed it.", ALL, CHECKS,
        [("compare_thumbnail", "obj-4", "contradicts"), ("find_copied_regions", "obj-5", "contradicts")],
        [("obj-4", "contradicted", ["compare_thumbnail"]), ("obj-5", "contradicted", ["find_copied_regions"])])
    assert report.overall == "suspicious_not_established"
    assert [o.status for o in report.objectives] == ["unresolved"] * 6
    assert report.objectives[3].contradicting and report.objectives[4].contradicting
    text = to_markdown(report)
    assert "Part with enough detail:" in text and "Scale searched:" in text and "Picture complete: yes" in text


@pytest.mark.parametrize("claimed, status, relation", [(50, "supported", "supports"), (60, "contradicted", "contradicts")])
def test_the_number_of_frames_of_a_video(tmp_path, registry, claimed, status, relation):
    save_video(tmp_path / "video.mp4", moving_frames(50))
    report = investigate(
        tmp_path, registry, (tmp_path / "video.mp4").read_bytes(), f"It has {claimed} frames.",
        [("measurable_property", m.PropertyCheck(value_name="frame_count", comparison="equals", expected=claimed))],
        [("check_file_structure", {})], [("check_file_structure", "obj-1", relation)],
        [("obj-1", status, ["check_file_structure"])])
    assert report.objectives[0].status == status
    assert f"Measured: frame_count is 50. Checked only: frame_count equals {claimed}." in to_markdown(report)
    assert report.overall == "inconclusive"


def test_a_tool_without_approval(tmp_path, registry):
    save_video(tmp_path / "video.mp4", moving_frames(50))
    report = investigate(
        tmp_path, registry, (tmp_path / "video.mp4").read_bytes(), "One take.", [("video_continuity", None)],
        [("scan_timeline", {"start_s": 0, "end_s": 2})], [], [("obj-1", "unresolved", [])])
    assert report.objectives[0].reason == "tool_unavailable"
    assert report.tools[0].status == "refused" and not report.evidence
