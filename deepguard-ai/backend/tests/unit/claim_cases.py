"""Scripted cases for the tests of the claim policy, the validator and the report.

SIMULATION: no model and no tool ran. The manifests are the real ones, so values
that a tool could not return are refused here too.
"""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from app.investigation import events as ev
from app.investigation import models as m
from app.investigation.policy import POLICY, ClaimPolicy
from app.investigation.report import build_report
from app.investigation.trace import TraceRecorder
from app.investigation.validator import ApprovedTool, assess, conclude
from app.tools.manifest import parse_manifest
from app.tools.registry import ToolUnavailable
from tests.unit.investigation_cases import CASE, CODE, MODEL, SHA, fixed_clock

BUILTIN = Path(__file__).resolve().parents[2] / "app" / "tools" / "builtin"
FIVE_TOOLS = ("check_file_structure", "compare_thumbnail", "find_copied_regions", "inspect_frames", "read_metadata")
FINGERPRINT = "b" * 64
APPROVED = {t: ApprovedTool(FINGERPRINT, parse_manifest((BUILTIN / t / "manifest.json").read_bytes())) for t in FIVE_TOOLS}

NO_DATES = {"result": "found", "group": "all", "dates_coverage": "complete", "software_coverage": "complete",
            "names_editor": False, "names_generator": False, "declared_source": "not_declared",
            "has_edit_history": False, "date_count": 0}
DATES_AGREE = NO_DATES | {"date_count": 3, "dates_agree": True, "largest_date_gap_s": 0, "modified_after_taken": False}
DATES_DIFFER = DATES_AGREE | {"dates_agree": False, "largest_date_gap_s": 400_000, "modified_after_taken": True}
EDITOR = NO_DATES | {"names_editor": True}
REGULAR = {"result": "read", "container": "jpeg", "complete": True, "has_picture_data": True, "extra_data": "none",
           "extra_bytes": 0, "part_count": 12, "progressive": False}
REGULAR_VIDEO = {"result": "read", "container": "mp4", "complete": True, "has_picture_data": True, "extra_data": "none",
                 "extra_bytes": 0, "frame_table": "read", "frame_count": 900, "movie_seconds": 30.0}
ARCHIVE_INSIDE = REGULAR | {"extra_data": "archive", "extra_has_archive": True, "extra_bytes": 5000}
PREVIEW_DIFFERS = {"result": "differs", "mirrored": False}
PREVIEW_MATCHES = {"result": "matches"}
NO_COPIES = {"kind": "summary", "result": "nothing_found", "searched_part": 1.0, "part_with_detail": 0.64,
             "scale_searched": 0.8, "picture_complete": True, "pair_count": 0}
COPIES = NO_COPIES | {"result": "found", "pair_count": 2}

K = m.ObjectiveKind


def with_rule(tool_id, version="1.0.0", policy=POLICY, **changes) -> ClaimPolicy:
    """A policy in which one tool is trusted differently, to test rules that no current tool reaches."""
    rules = dict(policy.rules)
    rules[tool_id, version] = replace(policy.rule(tool_id, version), **changes)
    return ClaimPolicy("test-1", rules)


class Registry:
    """Stands in for the approvals. test_claims_with_real_tools.py uses real ones."""

    def __init__(self, approved=None):
        self.approved = APPROVED if approved is None else approved

    def verified(self, tool_id):
        if tool_id not in self.approved:
            raise ToolUnavailable("not_approved", "Not approved.")
        tool = self.approved[tool_id]
        return SimpleNamespace(manifest=tool.manifest, fingerprint=tool.fingerprint)


class Story:
    """Writes one case event by event, through the real transition rules."""

    def __init__(self, folder, statements=("It was taken in May. It has 900 frames.",), media_type="image/jpeg", actor=MODEL,
                 facts=None):
        self.path, self.actor, self.unchanged = folder / "trace.jsonl", actor, True
        media = m.Media(media_id="media-1", sha256=SHA, media_type=media_type, size_bytes=1000,
                        facts=facts or {"width": 960, "height": 720})
        opened = ev.CaseOpened(input=m.CaseInput(mode="claim", media=media, statements=statements), controller=actor)
        self.recorder = TraceRecorder(self.path, CASE, opened, CODE, clock=fixed_clock())

    # What conclude() needs from a real Case.
    @property
    def state(self):
        return self.recorder.state

    def record(self, actor, payload):
        return self.recorder.record(actor, payload)

    def media_is_unchanged(self):
        return self.unchanged

    def asks(self, kind, quote=None, check=None, source=None):
        number = len(self.state.objectives) + 1
        source = source or m.FromStatement(index=0, quote=quote or self.state.input.statements[0])
        self.record(self.actor, ev.ObjectiveAdded(objective=m.Objective(
            objective_id=f"obj-{number}", kind=kind, question="Is it so?", source=source,
            check=m.PropertyCheck(value_name=check[0], comparison=check[1], expected=check[2]) if check else None)))
        if number == 1:
            self.record(self.actor, ev.PlanSet(plan=m.Plan(version=1, reason="Look.", steps=(
                m.PlanStep(step_id="step-1", objective_id="obj-1", purpose="Look", tool_id="read_metadata"),))))
        return self

    def runs(self, tool_id, *results, text=None, strength="weak", status="succeeded", version=None, arguments=None, obj=1,
             **changes):
        number = len(self.state.actions) + 1
        tool = m.ToolRef(tool_id=tool_id, version=version or (
            APPROVED[tool_id].manifest.version if tool_id in APPROVED else "1.0.0"), fingerprint=FINGERPRINT)
        self.record(self.actor, ev.ToolRequested(call=m.ToolCall(
            action_id=f"act-{number}", objective_ids=(f"obj-{obj}",), tool_id=tool_id, arguments=arguments or {},
            reason="Because of the model's own idea.")))
        error = None if status == "succeeded" else m.ErrorInfo(code="test", message="It did not work.")
        if status == "refused":
            self.record(CODE, ev.ToolRefused(action_id=f"act-{number}", error=error))
            return self
        self.record(CODE, ev.ToolAccepted(action_id=f"act-{number}", tool=tool))
        manifest = APPROVED[tool_id].manifest if tool_id in APPROVED else None
        known = len(self.state.evidence)
        evidence = tuple(m.Evidence(**{
            "evidence_id": f"ev-{known + n}", "case_id": CASE, "action_id": f"act-{number}", "tool": tool, "media_sha256": SHA,
            "evidence_type": manifest.evidence_type if manifest else "test_fact", "strength": strength,
            "independence_group": manifest.independence_group if manifest else "test", "values": values,
            "untrusted_text": text or {}, "limits": ("It can miss things.",), **changes})
            for n, values in enumerate(results, start=1))
        self.record(CODE, ev.ToolFinished(
            action_id=f"act-{number}", status=status, evidence=evidence, error=error, duration_ms=7))
        return self

    def says(self, evidence, relation, obj=1):
        self.record(self.actor, ev.EvidenceAssessed(link=m.EvidenceLink(
            evidence_id=f"ev-{evidence}", objective_id=f"obj-{obj}", relation=relation, note="The model's own note.")))
        return self

    def finds(self, status, *evidence, obj=1):
        self.record(self.actor, ev.FindingProposed(finding=m.Finding(
            finding_id=f"find-{len(self.state.findings) + 1}", objective_id=f"obj-{obj}", status=status,
            evidence_ids=tuple(f"ev-{n}" for n in evidence), explanation="AUTHENTIC, says the model.")))
        return self

    def stops(self, reason="enough_evidence"):
        by_code = reason not in ("enough_evidence", "no_useful_step")
        self.record(CODE if by_code else self.actor, ev.InvestigationStopped(
            stop=m.Stop(reason=reason, explanation="Done.")))
        return self

    def assessed(self, approved=None, policy=POLICY):
        return assess(self.state, APPROVED if approved is None else approved, policy, self.unchanged)

    def concluded(self, approved=None, policy=POLICY):
        """The status of each objective and the whole report, by the same way the app will take."""
        if self.state.phase is m.Phase.INVESTIGATING:
            self.stops()
        conclude(self, Registry(approved), policy)
        self.recorder.close()
        return build_report(self.path)
