"""Helpers for the loop tests.

SIMULATION: `Scripted` sits in the place of the model. It is a test device and no AI, and its
results say nothing about how well an AI investigates. `FakeTools` replaces only the isolated
process. Intake, registry, approvals, gate, trace and validator are the real ones.
"""

import io
import json
from types import SimpleNamespace

from app.investigation import execution
from app.investigation.intake import open_case
from app.investigation.investigators.rules import RulesInvestigator
from app.investigation.loop import investigate
from app.investigation.models import Actor, Limits
from app.tools.contract import Observation, RunResult, RunStatus, ToolOutput
from tests.media_samples import add_exif, exif, jpeg, picture, thumbnail_of
from tests.unit.claim_cases import DATES_AGREE, NO_COPIES, PREVIEW_MATCHES, REGULAR

FIVE_TOOLS = ("read_metadata", "check_file_structure", "compare_thumbnail", "find_copied_regions", "inspect_frames")
LIMITS = Limits(tool_calls=10, planner_calls=14, seconds=300, tool_seconds=30, tool_memory_mb=2048)
CLEAN = {"read_metadata": DATES_AGREE, "check_file_structure": REGULAR, "compare_thumbnail": PREVIEW_MATCHES,
         "find_copied_regions": NO_COPIES | {"scale_searched": 1.0}}
SIMULATED = Actor(kind="model", name="simulated-planner", version="test")


def limits(**changes):
    return LIMITS.model_copy(update=changes)


def photo(**main):
    image = picture()
    return add_exif(jpeg(image), exif(main=main.get("main"), thumbnail=thumbnail_of(image)))


class FakeTools:
    """What each tool returns, in order. The last entry repeats. An entry is a dict of values,
    a list of several, or the code of an error."""

    def __init__(self, monkeypatch, **results):
        self.results = {k: v if isinstance(v, tuple) else (v,) for k, v in (CLEAN | results).items()}
        self.runs, self.specs, self.text, self.before = [], [], {}, lambda: None
        monkeypatch.setattr(execution, "run_isolated", self.run)

    def run(self, spec, media, work_dir, root, arguments, total_s=None):
        self.before()
        number = sum(t == spec.tool_id for t, _ in self.runs)
        self.runs.append((spec.tool_id, arguments))
        self.specs.append((spec, total_s))
        several = self.results[spec.tool_id]
        result = several[min(number, len(several) - 1)]
        if isinstance(result, str):
            status = RunStatus.TIMED_OUT if "timeout" in result else RunStatus.FAILED
            return RunResult(status=status, duration_ms=1, error_code=result, error_message="Test.")
        return RunResult(status=RunStatus.SUCCEEDED, duration_ms=1, output=ToolOutput(observations=tuple(
            Observation(values=v, untrusted_text=self.text.get(spec.tool_id, {}))
            for v in (result if isinstance(result, list) else [result]))))

    @property
    def order(self):
        return [t for t, _ in self.runs]


class Scripted:
    """Gives these replies one after another. A function gets the briefing and returns the reply."""

    def __init__(self, *replies, actor=SIMULATED):
        self.actor, self.replies, self.briefings = actor, list(replies), []

    def decide(self, briefing):
        self.briefings.append(briefing)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        reply = reply(briefing) if callable(reply) else reply
        if isinstance(reply, BaseException):
            raise reply
        return json.dumps(reply) if isinstance(reply, dict) else reply


def as_model(briefing):
    """Good decisions, made by the rules but sent from the place of the model."""
    return RulesInvestigator().decide(briefing)


def finish(reason="no_useful_step"):
    return {"next": {"type": "finish", "reason": reason, "explanation": "Done."}}


def asks(*objectives, **changes):
    """A first reply: objectives, a plan with one step for the first, and a tool call."""
    tool = changes.pop("tool", "check_file_structure")
    return {
        "objectives": [{"objective_id": f"obj-{n}", "kind": kind, "question": "Is it so?",
                        "source": {"type": "fact", "fact": "width"}} for n, kind in enumerate(objectives, start=1)],
        "plan": {"steps": [{"step_id": "step-1", "objective_id": "obj-1", "purpose": "Look", "tool_id": tool}],
                 "reason": "Look."},
        "next": {"type": "use_tool", "step_id": "step-1", "tool_id": tool, "arguments": changes.pop("arguments", {}),
                 "objective_ids": ["obj-1"], "reason": "Look."}} | changes


def use(tool="check_file_structure", step="step-1", **arguments):
    return {"next": {"type": "use_tool", "step_id": step, "tool_id": tool, "arguments": arguments,
                     "objective_ids": ["obj-1"], "reason": "Once more."}}


def run(store, registry, *, data=None, mode="media_only", statements=(), investigator=None, **options):
    """A whole case. Returns its final state, its trace file and its folder."""
    actor = (investigator or RulesInvestigator()).actor
    with open_case(store, io.BytesIO(data or photo()), mode, actor, statements) as case:
        options.setdefault("limits", LIMITS)
        state = investigate(case, registry, investigator, **options)
        return SimpleNamespace(state=state, trace=case.folder / "trace.jsonl", folder=case.folder, case_id=case.case_id)
