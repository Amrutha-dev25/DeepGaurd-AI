"""A crash while a decision is being recorded must lose no part of it.

The planner is asked once and gives several objectives. They are written one event after the
other, so the backend can die between two of them. The crash is simulated at an exact event.
"""

import io
import json
import shutil
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.investigation import trace as trace_module
from app.investigation.intake import open_case
from app.investigation.investigators.rules import RulesInvestigator
from app.investigation.loop import investigate
from app.investigation.report import build_report
from app.investigation.storage import CaseStore
from app.investigation.trace import (
    TraceError,
    TraceRecorder,
    iter_trace,
    replay,
    state_hash,
)
from tests.integration.loop_cases import (
    LIMITS,
    FakeTools,
    Scripted,
    as_model,
    asks,
    finish,
    photo,
)
from tests.integration.test_loop import registry, space, store  # noqa: F401
from tests.unit.claim_cases import EDITOR

DATA = photo()
CLAIMS = ("It is a JPEG.", "Nobody edited this photo.")
FIRST = 4  # the first objective: after case_opened, loop_started and planner_answered


class Killed(BaseException):
    """The process is gone: no handler of the app may make up for it."""


class Crash:
    """Kills the backend when it is about to write event `at`, or in the middle of that line."""

    def __init__(self, monkeypatch, at=None, torn=False):
        self.at, self.torn, real = at, torn, TraceRecorder._commit

        def commit(recorder, line, digest, state):
            if getattr(recorder, "dead", False):  # a dead process writes nothing more
                raise Killed
            if state.last_seq == self.at:
                if self.torn:
                    recorder._file.write(line[:len(line) // 2])
                    recorder._file.flush()
                recorder.dead = True
                raise Killed
            real(recorder, line, digest, state)

        monkeypatch.setattr(TraceRecorder, "_commit", commit)


def start(store, registry, planner=None, mode="claims", statements=CLAIMS, **options):  # noqa: F811
    """Returns the ID of the case. Whether it was killed shows in its trace."""
    actor = (planner or RulesInvestigator()).actor
    with open_case(store, io.BytesIO(DATA), mode, actor, statements) as case:
        try:
            investigate(case, registry, planner, limits=LIMITS, **options)
        except Killed:
            pass
        return case.case_id


def resume(store, registry, case_id, planner=None):  # noqa: F811
    with store.open(case_id) as case:
        try:
            state = investigate(case, registry, planner, limits=LIMITS)
        except Killed:
            return None
        return SimpleNamespace(state=state, folder=case.folder, trace=case.folder / "trace.jsonl")


def types(path):
    return [e.payload.type for e, _ in iter_trace(path)]


@pytest.mark.parametrize("seat, mode, statements, torn", [
    pytest.param("rules", "claims", CLAIMS, False, id="rules-claims-between_lines"),
    pytest.param("rules", "claims", CLAIMS, True, id="rules-claims-within_a_line"),
    pytest.param("rules", "media_only", (), False, id="rules-media_only-between_lines"),
    pytest.param("model", "claims", CLAIMS, True, id="model-claims-within_a_line"),
])
def test_no_objective_is_lost_wherever_the_backend_dies(store, registry, monkeypatch, tmp_path, seat, mode, statements, torn):  # noqa: F811
    FakeTools(monkeypatch, read_metadata=EDITOR)
    crash = Crash(monkeypatch)

    def planner():
        return Scripted(as_model) if seat == "model" else None

    actor = (planner() or RulesInvestigator()).actor
    with open_case(store, io.BytesIO(DATA), mode, actor, statements) as case:  # checked once, then copied
        case_id, fresh = case.case_id, tmp_path / "fresh"
    shutil.copytree(store.root / case_id, fresh)
    whole = resume(store, registry, case_id, planner()).state
    assert len(whole.objectives) >= 4
    for at in range(2, whole.last_seq + 1):
        other = CaseStore(tmp_path / f"at-{at}")
        shutil.copytree(fresh, other.root / case_id)
        crash.at, crash.torn = at, torn
        assert resume(other, registry, case_id, planner()) is None
        crash.at = None
        again = resume(other, registry, case_id, planner())
        assert again.state.objectives == whole.objectives, at
        assert again.state.report.overall == whole.report.overall, at
        assert [(o.objective_id, o.status) for o in again.state.report.outcomes] == [
            (o.objective_id, o.status) for o in whole.report.outcomes], at
        assert state_hash(replay(again.trace)) == state_hash(again.state)
        assert build_report(again.trace).statements == statements
        assert sorted(p.name for p in again.folder.iterdir() if p.is_file()) == ["media.jpg", "trace.jsonl"], at


def two_questions(**changes):
    return asks("file_structure", "metadata_consistency", **changes)


def test_it_does_not_depend_on_the_planner_saying_the_same_again(store, registry, monkeypatch):  # noqa: F811
    """A model can answer differently after a restart. What it decided before still counts."""
    FakeTools(monkeypatch)
    crash = Crash(monkeypatch, at=FIRST + 1)
    case_id = start(store, registry, Scripted(two_questions()))
    crash.at = None
    assert [o.kind for o in store.read(case_id).objectives] == ["file_structure"]
    later = Scripted(finish())
    state = resume(store, registry, case_id, later).state
    assert [o.kind for o in state.objectives] == ["file_structure", "metadata_consistency"]
    assert [o.kind for o in later.briefings[0].objectives] == ["file_structure", "metadata_consistency"]
    assert state.plan and state.actions == (), "the tool call was not decided on again, so it did not run"


def test_an_accepted_reply_survives_from_the_moment_it_is_stored(store, registry, monkeypatch):  # noqa: F811
    """Nothing of it is in the trace yet, not even that there was a reply."""
    FakeTools(monkeypatch)
    crash = Crash(monkeypatch, at=FIRST - 1)
    case_id = start(store, registry, Scripted(two_questions()))
    crash.at = None
    assert store.read(case_id).planner_calls == ()
    state = resume(store, registry, case_id, Scripted(finish())).state
    assert len(state.objectives) == 2 and len(state.planner_calls) == 2


def test_dying_while_the_decision_is_stored_leaves_nothing_half_done(store, registry, monkeypatch):  # noqa: F811
    from app.investigation import decision_file

    def die(*args):
        raise Killed

    FakeTools(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(decision_file.os, "replace", die)
        case_id = start(store, registry, Scripted(two_questions()))
    assert store.read(case_id).objectives == ()
    state = resume(store, registry, case_id, Scripted(asks("resaving"), finish())).state
    assert [o.kind for o in state.objectives] == ["resaving"], "the planner was asked again"


def test_dying_again_and_again_while_recovering(store, registry, monkeypatch):  # noqa: F811
    FakeTools(monkeypatch)
    crash = Crash(monkeypatch, at=FIRST + 1)
    case_id = start(store, registry)
    died = 0
    while True:
        seen = store.read(case_id)
        if seen.plan or died > 30:
            break
        crash.at = seen.last_seq + 3  # one event for the restart, one more of the decision, then it dies
        resume(store, registry, case_id)
        died += 1
    crash.at = None
    assert 2 <= died <= 30
    state = resume(store, registry, case_id).state
    whole = store.read(start(store, registry))
    assert state.objectives == whole.objectives and state.report.outcomes == whole.report.outcomes


def test_the_time_in_which_the_app_was_off_does_not_count(store, registry, monkeypatch):  # noqa: F811
    FakeTools(monkeypatch)
    crash = Crash(monkeypatch, at=FIRST + 1)
    case_id = start(store, registry)
    crash.at = None

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz or UTC) + timedelta(days=2)

    real = TraceRecorder.resume.__func__
    monkeypatch.setattr(TraceRecorder, "resume", classmethod(lambda cls, path: real(cls, path, lambda: Later.now(UTC))))
    # also if the rules were updated meanwhile, which is a change of control
    monkeypatch.setattr(RulesInvestigator, "actor", RulesInvestigator.actor.model_copy(update={"version": "9.9.9"}))
    state = resume(store, registry, case_id).state
    assert state.active_ms < 100_000 and state.stop.reason != "limit_reached"
    assert len(state.objectives) >= 4 and state.controller.version == "9.9.9"


def interrupted(store, registry, monkeypatch):  # noqa: F811
    FakeTools(monkeypatch)
    crash = Crash(monkeypatch, at=FIRST + 1)
    case_id = start(store, registry)
    crash.at = None
    return case_id, store.root / case_id / "decision.json"


def change(path, edit):
    content = json.loads(path.read_bytes())
    edit(content)
    path.write_text(json.dumps(content), encoding="utf-8")


@pytest.mark.parametrize("edit", [
    pytest.param(lambda c: c.update(case_id="case-" + "0" * 32), id="another_case"),
    pytest.param(lambda c: c.update(after=1000), id="beyond_the_trace"),
    pytest.param(lambda c: c["parts"][0]["objective"].update(question="Something else?"), id="other_content"),
    pytest.param(lambda c: c["parts"].append({"type": "tool_requested", "call": {
        "action_id": "act-1", "objective_ids": ["obj-1"], "tool_id": "read_metadata", "reason": "x"}}), id="a_tool_call"),
    pytest.param(lambda c: c["parts"].append({"type": "investigation_stopped", "stop": {
        "reason": "enough_evidence", "explanation": "x"}}), id="a_stop"),
    pytest.param(lambda c: c.pop("answer"), id="a_part_is_missing"),
])
def test_a_file_that_does_not_fit_is_refused(store, registry, monkeypatch, edit):  # noqa: F811
    """Going on would hide that something may be missing."""
    case_id, path = interrupted(store, registry, monkeypatch)
    change(path, edit)
    before = store.read(case_id)
    with pytest.raises(TraceError, match="stored decision"):
        resume(store, registry, case_id)
    assert store.read(case_id).objectives == before.objectives and store.read(case_id).actions == ()


def test_recovery_cannot_pass_the_transition_rules(store, registry, monkeypatch):  # noqa: F811
    """A quote that the user never said is refused like in any other decision."""
    from app.investigation.transitions import TransitionError

    case_id, path = interrupted(store, registry, monkeypatch)
    change(path, lambda c: c["parts"][1]["objective"]["source"].update(quote="I never said this"))
    with pytest.raises(TransitionError, match="not in the user's statement"):
        resume(store, registry, case_id)


def test_a_finished_decision_is_not_recorded_twice(store, registry, monkeypatch):  # noqa: F811
    """Its file could not be deleted, and the case went on."""
    from app.investigation import decision_file

    def held(self, *args, **options):
        raise PermissionError

    tools = FakeTools(monkeypatch)
    crash = Crash(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(type(store.root), "unlink", held)
        whole = store.read(start(store, registry))
        first_tool = next(e for e, _ in iter_trace(store.root / whole.case_id / "trace.jsonl")
                          if e.payload.type == "tool_finished").seq
        crash.at = first_tool + 1
        case_id = start(store, registry)
    crash.at = None
    assert (store.root / case_id / decision_file._FILE).exists() and tools.runs
    assert resume(store, registry, case_id).state.objectives == whole.objectives


def test_the_trace_looks_as_before(store, registry, monkeypatch):  # noqa: F811
    """Same events in the same order, in the same format. Old traces need nothing new."""
    FakeTools(monkeypatch)
    case_id = start(store, registry)
    path = store.root / case_id / "trace.jsonl"
    first = types(path)[:FIRST]
    assert first == ["case_opened", "loop_started", "planner_answered", "objective_added"]
    assert trace_module.SCHEMA == "deepguard.trace/1"
    assert sorted(p.name for p in path.parent.iterdir() if p.is_file()) == ["media.jpg", "trace.jsonl"]
