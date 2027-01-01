"""Which records are valid, and which steps an investigation may take."""

import pytest
from pydantic import ValidationError

from app.investigation import events as ev
from app.investigation import models as m
from app.investigation.transitions import TransitionError
from tests.unit.investigation_cases import (
    CODE,
    ERROR,
    FULL_CASE,
    MODEL,
    RULES,
    TOOL,
    accept,
    evidence,
    finding,
    finished,
    link,
    media,
    objective,
    opened,
    outcome,
    plan,
    record_full_case,
    recorder,
    report,
    request,
    stop,
    validated,
)

# ── Records ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode,statements,valid", [
    ("media_only", (), True), ("media_only", ("a claim",), False),
    ("claim", ("a claim",), True), ("claim", (), False), ("claim", ("a", "b"), False),
    ("claims", ("a", "b"), True), ("claims", ("a",), False),
    ("question", ("Is it edited?",), True), ("question", (), False),
    ("claim", ("   ",), False), ("claim", ("x" * 2001,), False), ("something_else", (), False),
])
def test_input_modes(mode, statements, valid):
    if valid:
        assert m.CaseInput(mode=mode, media=media(), statements=statements).mode == mode
    else:
        with pytest.raises(ValidationError):
            m.CaseInput(mode=mode, media=media(), statements=statements)


def test_records_are_frozen_and_refuse_unknown_fields():
    with pytest.raises(ValidationError):
        CODE.name = "other"
    with pytest.raises(ValidationError):
        m.Actor(kind="code", name="x", version="1", note="extra")


@pytest.mark.parametrize("changes", [
    {"sha256": "A" * 64}, {"sha256": "abc"}, {"media_type": "text/html"}, {"size_bytes": -1}, {"size_bytes": True},
    {"media_id": "../../.env"}, {"media_id": "C:\\files\\a.jpg"}, {"file_path": "/srv/a.jpg"},
])
def test_media_has_strict_fields_and_no_place_for_a_path(changes):
    with pytest.raises(ValidationError):
        m.Media(**{**media().model_dump(), **changes})


def test_an_actor_needs_a_version():
    with pytest.raises(ValidationError):
        m.Actor(kind="model", name="qwen")


@pytest.mark.parametrize("status", ["supported", "contradicted"])
def test_a_conclusion_without_evidence_is_not_a_valid_finding(status):
    with pytest.raises(ValidationError, match="must cite evidence"):
        finding(status=status, evidence_ids=())
    assert finding(status="unresolved", evidence_ids=()).finding.status == "unresolved"


def test_confidence_needs_a_calibration_report():
    with pytest.raises(ValidationError):
        evidence(confidence={"value": 0.9})
    assert evidence(confidence={"value": 0.9, "calibration_report": "cal-1"}).confidence.value == 0.9


@pytest.mark.parametrize("value", [float("nan"), float("inf"), object(), b"bytes"])
def test_values_that_json_cannot_hold_are_refused(tmp_path, value):
    with recorder(tmp_path / "t") as rec:
        before = rec.state
        with pytest.raises(ValueError):
            rec.record(MODEL, request(1, x=value))
        assert rec.state is before


@pytest.mark.parametrize("fields", [
    {"status": "succeeded", "error": ERROR}, {"status": "failed"}, {"status": "failed", "error": ERROR, "evidence": (evidence(),)},
    {"status": "refused", "error": ERROR}, {"status": "succeeded", "attempts": 0},
])
def test_contradictory_tool_results_are_refused(fields):
    with pytest.raises(ValidationError):
        ev.ToolFinished(action_id="act-1", duration_ms=1, **fields)


def test_there_is_no_authentic_result():
    assert not {"authentic", "real", "genuine"} & {r.value for r in m.OverallResult}


def test_a_new_tool_needs_no_change_to_the_models():
    tool = m.ToolRef(tool_id="vendor.new-tool", version="9")
    item = evidence(tool=tool, evidence_type="something_new", independence_group="new", values={"nested": [{"a": None}]})
    assert item.tool.tool_id == "vendor.new-tool"


# ── Steps ────────────────────────────────────────────────────────────

PREFIX = {
    "opened": [],
    "objective": [(MODEL, objective())],
    "planned": [(MODEL, objective()), (MODEL, plan())],
    "requested": [(MODEL, objective()), (MODEL, plan()), (MODEL, request())],
    "running": [(MODEL, objective()), (MODEL, plan()), (MODEL, request()), (CODE, accept())],
}
PREFIX["observed"] = [*PREFIX["running"], (CODE, finished(1, evidence()))]
PREFIX["proposed"] = [*PREFIX["observed"], (MODEL, link()), (MODEL, finding())]
PREFIX["stopped"] = [*PREFIX["proposed"], (MODEL, stop())]
PREFIX["validated"] = [*PREFIX["stopped"], (CODE, validated())]
PREFIX["completed"] = [*PREFIX["validated"], (CODE, report(outcome()))]


@pytest.fixture
def at(tmp_path):
    """A recorder that has reached the named point."""
    recorders = []

    def start(point, payload=None):
        rec = recorder(tmp_path / f"{len(recorders)}.jsonl", payload)
        recorders.append(rec)
        for step in PREFIX[point]:
            rec.record(*step)
        return rec

    yield start
    for rec in recorders:
        rec.close()


def other_tool(**kw):
    return m.ToolRef(**{**TOOL.model_dump(), **kw})


def sourced(source):
    return ev.ObjectiveAdded(objective=m.Objective(objective_id="obj-1", kind="other", question="?", source=source))

REFUSED = [
    # who may write what
    ("requested", MODEL, accept(), "may not write"),
    ("running", MODEL, finished(1, evidence()), "may not write"),
    ("stopped", MODEL, validated(), "may not write"),
    ("validated", MODEL, report(outcome()), "may not write"),
    ("opened", CODE, objective(), "may not write"),
    ("observed", CODE, finding(), "may not write"),
    ("opened", RULES, objective(), "not in control"),
    ("opened", m.Actor(kind="model", name="scripted-model", version="1"), objective(), "not in control"),
    # objectives
    ("opened", MODEL, objective(2), "expected obj-1"),
    ("opened", MODEL, objective(quote="taken in Paris"), "quote is not in"),
    ("opened", MODEL, sourced(m.FromStatement(index=1, quote="One take")), "statement does not exist"),
    ("opened", MODEL, sourced(m.FromFact(fact="author")), "no fact 'author'"),
    ("opened", MODEL, sourced(m.FromEvidence(evidence_id="ev-1")), "unknown evidence"),
    # plan
    ("opened", MODEL, plan(), "unknown objective"),
    ("objective", MODEL, plan(2), "expected plan version 1"),
    ("objective", MODEL, plan(1, triggered_by="act-1"), "no trigger"),
    ("planned", MODEL, plan(2), "must name the tool call"),
    ("running", MODEL, plan(2, triggered_by="act-1"), "must name the tool call"),
    # tool calls
    ("objective", MODEL, request(), "plan is needed"),
    ("planned", MODEL, request(2), "expected act-1"),
    ("running", MODEL, request(2), "still open"),
    ("planned", CODE, accept(), "not the open tool call"),
    ("requested", CODE, finished(1, evidence()), "not 'running'"),
    ("running", CODE, accept(), "not 'requested'"),
    ("requested", CODE, accept(tool=other_tool(tool_id="shell")), "different tool"),
    ("observed", CODE, finished(1, evidence(2)), "not the open tool call"),
    # evidence
    ("running", CODE, finished(1, evidence(5)), "expected ev-1"),
    ("running", CODE, finished(1, evidence(1), evidence(1)), "expected ev-2"),
    ("running", CODE, finished(1, evidence(1, action=2)), "another tool call"),
    ("running", CODE, finished(1, evidence(tool=other_tool(version="2.0.0"))), "another tool or version"),
    ("running", CODE, finished(1, evidence(media_sha256="d" * 64)), "another file"),
    ("observed", MODEL, link(9), "unknown evidence"),
    ("observed", MODEL, link(objective_id="obj-9"), "unknown objective"),
    # findings, stopping, validation, report
    ("observed", MODEL, finding(evidence_ids=("ev-1", "ev-7")), "does not exist"),
    ("observed", MODEL, finding(objective_id="obj-4"), "unknown objective"),
    ("running", CODE, stop("limit_reached"), "still open"),
    ("observed", MODEL, stop("limit_reached"), "cannot stop with"),
    ("observed", CODE, stop("enough_evidence"), "cannot stop with"),
    ("proposed", CODE, validated(), "not allowed when"),
    ("stopped", MODEL, request(2), "not allowed when"),
    ("stopped", CODE, validated(3), "unknown finding"),
    ("stopped", CODE, validated(status="supported"), "only lower"),
    ("stopped", CODE, validated(reasons=()), "needs a reason"),
    ("validated", CODE, validated(), "already validated"),
    ("stopped", CODE, report(outcome()), "not validated yet"),
    ("validated", CODE, report(outcome(status="contradicted")), "differs from the validated"),
    ("validated", CODE, report(), "differs from the validated"),
    ("validated", CODE, report(outcome(), not_investigated=("video_continuity",)), "listed as not investigated"),
    ("completed", CODE, ev.CaseFailed(error=ERROR), "not allowed when"),
    ("completed", CODE, opened(), "already open"),
    ("running", CODE, ev.ControlChanged(controller=RULES, reason="x"), "still open"),
    ("opened", CODE, ev.ControlChanged(controller=MODEL, reason="x"), "already in control"),
]


@pytest.mark.parametrize("point,actor,payload,message", REFUSED)
def test_steps_that_are_not_allowed(at, tmp_path, point, actor, payload, message):
    rec = at(point)
    before, size = rec.state, (tmp_path / "0.jsonl").stat().st_size
    with pytest.raises(TransitionError, match=message):
        rec.record(actor, payload)
    assert rec.state is before, "the state must not change"
    assert (tmp_path / "0.jsonl").stat().st_size == size, "nothing may be written"


def test_every_event_type_has_an_owner_and_a_rule():
    from app.investigation.transitions import _HANDLERS

    types = {t for t in vars(ev).values()
             if isinstance(t, type) and issubclass(t, m.Record) and "type" in t.model_fields and t.__module__ == ev.__name__}
    assert types == set(ev.ALLOWED_ACTORS) == set(_HANDLERS) | {ev.CaseOpened}
    assert {type(p) for _, p in FULL_CASE} | {
        ev.CaseOpened, ev.ControlChanged, ev.CaseFailed, ev.LoopStarted, ev.PlannerAnswered} == types  # the last two: test_loop.py


def test_a_full_case_ends_as_recorded(tmp_path):
    states, _ = record_full_case(tmp_path / "t.jsonl")
    end = states[-1]
    assert end.phase == "completed" and end.last_seq == len(FULL_CASE) + 1
    assert [a.status for a in end.actions] == ["succeeded", "timed_out", "refused"]
    assert [p.version for p in end.plans] == [1, 2] and end.plan.triggered_by == "act-1"
    assert [x.relation for x in end.links] == ["contradicts"], "the newer assessment replaces the older one"
    assert end.findings[0].status == "contradicted", "the proposal stays visible"
    assert end.report.outcomes[0].status == "unresolved", "and so does the lowered result"


def test_no_claim_mode_uses_facts_as_the_source(at):
    rec = at("opened", opened("media_only", ()))
    state = rec.record(MODEL, sourced(m.FromFact(fact="has_metadata")))
    assert state.objectives[0].source.fact == "has_metadata"


def test_evidence_can_lead_to_a_new_objective(at):
    added = m.Objective(objective_id="obj-2", kind="resaving", question="?", source=m.FromEvidence(evidence_id="ev-1"))
    assert len(at("observed").record(MODEL, ev.ObjectiveAdded(objective=added)).objectives) == 2


def test_only_the_latest_finding_can_be_validated(at):
    rec = at("proposed")
    rec.record(MODEL, finding(2, "unresolved", ()))
    rec.record(MODEL, stop())
    with pytest.raises(TransitionError, match="later finding"):
        rec.record(CODE, validated(1))
    assert rec.record(CODE, validated(2)).validations[0].finding_id == "find-2"


def test_a_takeover_by_the_rules_is_visible_and_locks_the_model_out(at):
    rec = at("observed")
    rec.record(CODE, ev.ControlChanged(controller=RULES, reason="Two invalid replies in a row."))
    with pytest.raises(TransitionError, match="not in control"):
        rec.record(MODEL, finding())
    assert rec.record(RULES, finding()).controller == RULES


def test_an_objective_without_a_finding_is_unresolved_in_the_report(at):
    rec = at("observed")
    rec.record(CODE, stop("limit_reached"))
    with pytest.raises(TransitionError, match="differs"):
        rec.record(CODE, report(outcome(status="supported")))
    assert rec.record(CODE, report(outcome(finding_id=None))).phase == "completed"


@pytest.mark.parametrize("point", ["opened", "running", "stopped"])
def test_a_case_can_fail_at_any_time_before_it_ends(at, point):
    assert at(point).record(CODE, ev.CaseFailed(error=ERROR)).phase == "failed"


@pytest.mark.parametrize("status", ["failed", "timed_out", "interrupted"])
def test_an_unsuccessful_tool_call_closes_without_evidence(at, status):
    rec = at("running")
    state = rec.record(CODE, ev.ToolFinished(action_id="act-1", status=status, error=ERROR, duration_ms=1))
    assert state.open_action is None and state.evidence == () and state.actions[0].error == ERROR
    assert rec.record(MODEL, plan(2, triggered_by="act-1")).plan.version == 2
