"""The validator: what it refuses, what it lowers, and that it never raises anything."""

import itertools

import pytest

from app.investigation import models as m
from app.investigation.policy import INTEGRITY, POLICY, applicable_kinds
from app.investigation.report import to_markdown
from app.investigation.validator import (
    ApprovedTool,
    _group,
    approved_tools,
    assess,
    check_evidence,
    conclude,
)
from tests.unit.claim_cases import (
    APPROVED,
    ARCHIVE_INSIDE,
    COPIES,
    DATES_AGREE,
    DATES_DIFFER,
    EDITOR,
    NO_COPIES,
    NO_DATES,
    PREVIEW_DIFFERS,
    PREVIEW_MATCHES,
    REGULAR,
    REGULAR_VIDEO,
    K,
    Registry,
    Story,
    with_rule,
)
from tests.unit.investigation_cases import MODEL, RULES

Overall, R = m.OverallResult, m.UnresolvedReason
FRAMES = ("frame_count", "equals", 900)
STRONG_PREVIEW = with_rule("compare_thumbnail", strength=m.EvidenceStrength.STRONG)


@pytest.fixture
def story(tmp_path):
    return Story(tmp_path)


def only(report):
    [objective] = report.objectives
    return objective


def video(tmp_path, **changes):
    return Story(tmp_path, media_type="video/mp4", **changes).asks(K.MEASURABLE_PROPERTY, "900 frames", FRAMES)


# ── Objectives ───────────────────────────────────────────────────────


@pytest.mark.parametrize("count, status, relation", [(900, "supported", "supports"), (899, "contradicted", "contradicts")])
def test_a_measured_value_settles_a_measurable_property(tmp_path, count, status, relation):
    story = video(tmp_path).runs("check_file_structure", REGULAR_VIDEO | {"frame_count": count})
    result = only(story.says(1, relation).finds(status, 1).concluded())
    assert result.status == status and not result.lowered
    assert f"Measured: frame_count is {count}. Checked only: frame_count equals 900." in str(result)
    assert result.label == "observed"
    assert result.confidence.startswith("High, but only for the measured value")


def test_the_model_cannot_report_the_opposite_of_a_measurement(tmp_path):
    story = video(tmp_path).runs("check_file_structure", REGULAR_VIDEO | {"frame_count": 899})
    result = only(story.says(1, "supports").finds("supported", 1).concluded())
    assert result.status == "unresolved" and result.lowered and result.reason == R.NOT_CONCLUDED
    assert result.contradicting and not result.supporting and result.passed_over == ("ev-1",)


@pytest.mark.parametrize("source, expected, status", [
    (m.FromStatement(index=0, quote="taken in May"), 900, "unresolved"),
    (m.FromStatement(index=0, quote="900 frames"), 899, "unresolved"),
    (m.FromFact(fact="frames"), 900, "supported"),
    (m.FromFact(fact="width"), 900, "unresolved"),
], ids=["not_in_the_quote", "invented_number", "from_intake", "from_another_fact"])
def test_an_expected_value_needs_an_origin(tmp_path, source, expected, status):
    story = Story(tmp_path, media_type="video/mp4", facts={"frames": 900, "width": 640})
    story.asks(K.MEASURABLE_PROPERTY, check=("frame_count", "equals", expected), source=source)
    story.runs("check_file_structure", REGULAR_VIDEO | {"frame_count": expected}).says(1, "supports")
    result = only(story.finds("supported", 1).concluded())
    assert result.status == status
    if status == "unresolved":
        assert result.reason == R.INSUFFICIENT_MEASUREMENT and result.lowered


def test_a_stated_length_is_not_a_measurement(tmp_path):
    story = Story(tmp_path, ("It runs 30 seconds.",), "video/mp4")
    story.asks(K.MEASURABLE_PROPERTY, check=("movie_seconds", "equals", 30)).runs("check_file_structure", REGULAR_VIDEO)
    assert only(story.says(1, "supports").finds("supported", 1).concluded()).status == "unresolved"


def test_a_property_without_a_check_stays_unresolved(story):
    story.asks(K.MEASURABLE_PROPERTY).runs("check_file_structure", REGULAR).says(1, "supports").finds("supported", 1)
    result = only(story.concluded())
    assert (result.status, result.reason) == ("unresolved", R.INSUFFICIENT_MEASUREMENT)


@pytest.mark.parametrize("kind, tool, values, about", [
    (K.METADATA_CONSISTENCY, "read_metadata", DATES_AGREE, "Consistent with the embedded metadata"),
    (K.FILE_STRUCTURE, "check_file_structure", REGULAR, "Consistent with the structure of the file"),
])
def test_consistency_has_limited_wording(story, kind, tool, values, about):
    result = only(story.asks(kind).runs(tool, values).says(1, "supports").finds("supported", 1).concluded())
    assert result.status == "supported"
    assert result.wording.startswith(about) and result.wording.endswith("This does not show that the file is authentic.")
    assert result.confidence.startswith("Limited")


@pytest.mark.parametrize("kind, tool, values", [
    (K.EDITING_SOFTWARE, "read_metadata", NO_DATES), (K.PROVENANCE_MARK, "read_metadata", NO_DATES),
    (K.RESAVING, "compare_thumbnail", PREVIEW_MATCHES), (K.LOCAL_DUPLICATION, "find_copied_regions", NO_COPIES),
])
def test_finding_no_trace_supports_nothing(story, kind, tool, values):
    result = only(story.asks(kind).runs(tool, values).says(1, "supports").finds("supported", 1).concluded())
    assert (result.status, result.reason) == ("unresolved", R.WEAK_EVIDENCE_ONLY)
    assert "Finding no trace does not show that there is none." in result.decisions
    assert not result.supporting and result.other


@pytest.mark.parametrize("policy, strength, status, overall", [
    (POLICY, "weak", "unresolved", Overall.SUSPICIOUS_NOT_ESTABLISHED),
    (STRONG_PREVIEW, "strong", "contradicted", Overall.EVIDENCE_OF_ALTERATION),
])
def test_one_weak_finding_is_not_enough_and_one_strong_is(story, policy, strength, status, overall):
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS, strength=strength)
    report = story.says(1, "contradicts").finds("contradicted", 1).concluded(policy=policy)
    assert (only(report).status, report.overall) == (status, overall)


def test_two_weak_findings_of_different_groups(story):
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS).runs("read_metadata", DATES_DIFFER)
    report = story.says(1, "contradicts").says(2, "contradicts").finds("contradicted", 1, 2).concluded()
    assert only(report).status == "contradicted"
    assert only(report).confidence.startswith("Low")
    assert report.overall == Overall.SUSPICIOUS_NOT_ESTABLISHED, "weak findings never establish an alteration"


def test_evidence_counts_if_the_investigator_used_it(story):
    """Used: linked as what it shows, or cited by the finding without another view of it."""
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS).runs("read_metadata", DATES_DIFFER)
    story.says(1, "contradicts")
    for cited, relation, status in (((1,), None, "unresolved"), ((1, 2), None, "contradicted"),
                                    ((1, 2), "uncertain", "unresolved"), ((1,), "contradicts", "contradicted")):
        if relation:
            story.says(2, relation)
        story.finds("contradicted", *cited)
        decisions, _ = story.assessed()
        assert decisions[0].status == status, (cited, relation)


def test_the_same_tool_twice_is_one_group(story):
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS).runs("compare_thumbnail", PREVIEW_DIFFERS)
    result = only(story.says(1, "contradicts").says(2, "contradicts").finds("contradicted", 1, 2).concluded())
    assert (result.status, result.reason) == ("unresolved", R.WEAK_EVIDENCE_ONLY)
    assert len(result.contradicting) == 2


@pytest.mark.parametrize("honest", [True, False], ids=["reported", "passed_over"])
def test_a_contradiction_prevents_supported_and_stays_visible(story, honest):
    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", DATES_AGREE).runs("read_metadata", DATES_DIFFER)
    story.says(1, "supports")
    if honest:
        story.says(2, "contradicts")
    result = only(story.finds("supported", 1).concluded())
    assert (result.status, result.reason) == ("unresolved", R.CONFLICTING_EVIDENCE)
    assert [s.evidence_ids for s in result.supporting + result.contradicting] == [("ev-1",), ("ev-2",)]
    assert result.passed_over == (() if honest else ("ev-2",))


@pytest.mark.parametrize("relation", ["uncertain", "neutral"])
def test_what_the_model_itself_calls_uncertain_cannot_support(story, relation):
    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", DATES_AGREE)
    assert only(story.says(1, relation).finds("supported", 1).concluded()).status == "unresolved"


def test_uncertain_values_cannot_support(story):
    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", DATES_DIFFER | {"largest_date_gap_s": 3600})
    result = only(story.says(1, "supports").finds("supported", 1).concluded())
    assert (result.status, result.reason) == ("unresolved", R.INSUFFICIENT_MEASUREMENT)


def score_tool(name):
    """An approved tool that is a neural detector and always shouts "altered"."""
    manifest = APPROVED["find_copied_regions"].manifest.model_copy(update={"id": name, "independence_group": name})
    rule = {"neural_detector": True, "readings": {K.RESAVING: lambda _: COMPARED}}
    return ApprovedTool("b" * 64, manifest), rule


COMPARED = POLICY.rule("compare_thumbnail", "1.0.0").readings[K.RESAVING](PREVIEW_DIFFERS)


def with_scores(story, *names):
    for name in names:
        story.runs(name, COPIES, evidence_type="copied_region", independence_group=name)
    return story


@pytest.fixture
def scores():
    approved, policy = dict(APPROVED), POLICY
    for name in ("score_one", "score_two"):
        approved[name], rule = score_tool(name)
        policy = with_rule(name, policy=policy, **rule)
    return approved, policy


@pytest.mark.parametrize("names, other, status, overall", [
    (("score_one",), False, "unresolved", Overall.INCONCLUSIVE),
    (("score_one", "score_two"), False, "unresolved", Overall.INCONCLUSIVE),
    (("score_one",), True, "contradicted", Overall.SUSPICIOUS_NOT_ESTABLISHED),
    (("score_one", "score_two"), True, "contradicted", Overall.SUSPICIOUS_NOT_ESTABLISHED),
    ((), True, "unresolved", Overall.SUSPICIOUS_NOT_ESTABLISHED),
], ids=["one_score", "two_scores", "score_and_weak", "two_scores_and_weak", "weak_alone"])
def test_detector_scores_follow_the_rule_for_weak_evidence(story, scores, names, other, status, overall):
    story.asks(K.RESAVING)
    if other:
        story.runs("compare_thumbnail", PREVIEW_DIFFERS)
    with_scores(story, *names)
    numbers = range(1, len(story.state.evidence) + 1)
    for n in numbers:
        story.says(n, "contradicts")
    report = story.finds("contradicted", *numbers).concluded(*scores)
    assert (only(report).status, report.overall) == (status, overall)
    assert len(only(report).contradicting) == len(numbers), "every score stays visible"


def test_detector_scores_alone_do_not_make_a_file_suspicious(tmp_path, scores):
    """And the report does not say that nothing was found, either."""
    results = []
    for names in ((), ("score_one",), ("score_one", "score_two")):
        folder = tmp_path / str(len(names))
        folder.mkdir()
        report = with_scores(complete(Story(folder)), *names).concluded(*scores)
        results.append(report.overall)
        assert len(report.other_signs) == len(names)
    assert results == [Overall.NO_ALTERATION_EVIDENCE, Overall.INCONCLUSIVE, Overall.INCONCLUSIVE]


def test_a_detector_score_recorded_as_strong_is_refused(story, scores):
    story.asks(K.RESAVING).runs("score_one", COPIES, evidence_type="copied_region", independence_group="score_one",
                               strength="strong")
    report = story.says(1, "contradicts").finds("contradicted", 1).concluded(*scores)
    assert only(report).status == "unresolved" and report.evidence[0].problem == "strength_too_high"


def test_neural_detectors_share_one_group(story):
    policy = with_rule("inspect_frames", policy=with_rule("find_copied_regions", neural_detector=True),
                       neural_detector=True, measured=frozenset())
    story.asks(K.RESAVING).runs("find_copied_regions", COPIES)
    [first] = story.state.evidence
    second = first.model_copy(update={"evidence_type": "detector_score", "independence_group": "my_own_group"})
    assert first.independence_group != second.independence_group
    assert _group(first, policy) == _group(second, policy) == "neural_detectors"


@pytest.mark.parametrize("arrange, reason", [
    (lambda s: s.asks(K.OUTSIDE_CONTEXT).finds("unresolved"), R.OUTSIDE_CONTEXT),
    (lambda s: s.asks(K.RESAVING).finds("unresolved"), R.NO_RELEVANT_EVIDENCE),
    (lambda s: s.asks(K.RESAVING).runs("compare_thumbnail", status="refused").finds("unresolved"), R.TOOL_UNAVAILABLE),
    (lambda s: s.asks(K.RESAVING).runs("compare_thumbnail", status="timed_out").finds("unresolved"), R.TOOL_UNAVAILABLE),
    (lambda s: s.asks(K.RESAVING).stops("limit_reached"), R.LIMIT_REACHED),
    (lambda s: s.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS), R.WEAK_EVIDENCE_ONLY),
    (lambda s: s.asks(K.RESAVING).runs("compare_thumbnail", {"result": "too_small"}), R.INSUFFICIENT_MEASUREMENT),
])
def test_every_unresolved_objective_has_a_typed_reason(story, arrange, reason):
    result = only(arrange(story).concluded())
    assert (result.status, result.reason) == ("unresolved", reason) and result.reason_text


def test_outside_context_can_never_be_settled(story):
    story.asks(K.OUTSIDE_CONTEXT).runs("read_metadata", DATES_AGREE)
    result = only(story.says(1, "supports").finds("supported", 1).concluded())
    assert (result.status, result.reason) == ("unresolved", R.OUTSIDE_CONTEXT)


# ── Strong evidence. No current tool is strong, so the policy of these tests makes one strong ──

STRONG_DATES = with_rule("read_metadata", "1.0.1", strength=m.EvidenceStrength.STRONG)


@pytest.mark.parametrize("support", ["weak", "strong"])
def test_support_does_not_erase_a_strong_conflict(story, support):
    """Three records that agree, and one strong one that does not."""
    story.asks(K.METADATA_CONSISTENCY)
    for values in (DATES_AGREE, DATES_AGREE, DATES_AGREE):
        story.runs("read_metadata", values, strength=support)
    story.runs("read_metadata", DATES_DIFFER, strength="strong")
    for n, relation in enumerate(["supports"] * 3 + ["contradicts"], start=1):
        story.says(n, relation)
    report = story.finds("contradicted", 4).concluded(policy=STRONG_DATES)
    result = only(report)
    assert (result.status, result.lowered, report.overall) == ("contradicted", False, Overall.EVIDENCE_OF_ALTERATION)
    assert [s.evidence_ids for s in result.contradicting] == [("ev-4",)]
    assert [s.evidence_ids for s in result.supporting] == [("ev-1",), ("ev-2",), ("ev-3",)], "both sides are shown"


@pytest.mark.parametrize("change, problem", [
    ({"strength": "strong"}, "strength_too_high"),
    ({"strength": "strong", "case_id": "case-" + "1" * 32}, "other_case"),
    ({"strength": "strong", "case_id": None}, "other_case"),
    ({"strength": "strong", "media_sha256": "f" * 64}, "other_media"),
    ({"strength": "strong", "values": {"result": "differs", "sure": True}}, "malformed_values"),
])
def test_strong_evidence_that_is_not_valid_has_no_influence(story, change, problem):
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS).says(1, "contradicts").finds("contradicted", 1)
    policy = POLICY if problem == "strength_too_high" else STRONG_PREVIEW
    change = {**change, "strength": m.EvidenceStrength(change["strength"])}
    state = story.state.model_copy(update={"evidence": (story.state.evidence[0].model_copy(update=change),)})
    [decision], report = assess(state, APPROVED, policy)
    assert report.evidence_checks[0].problem == problem
    assert decision.status == "unresolved" and not decision.review.evidence and decision.review.policy_would_allow is None
    assert report.overall == Overall.INCONCLUSIVE and not report.other_signs


def test_strong_evidence_of_a_tool_without_approval_has_no_influence(story):
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS, strength="strong").says(1, "contradicts")
    report = story.finds("contradicted", 1).concluded(approved={}, policy=STRONG_PREVIEW)
    assert (only(report).status, report.overall) == ("unresolved", Overall.INCONCLUSIVE)
    assert report.evidence[0].problem == "tool_not_approved"


# ── "Not concluded" ──────────────────────────────────────────────────


@pytest.mark.parametrize("proposal", [None, "unresolved", "supported"])
def test_a_missed_conclusion_is_named_and_not_made(story, proposal):
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS, strength="strong")
    if proposal:
        story.finds(proposal, 1)
    report = story.concluded(policy=STRONG_PREVIEW)
    result = only(report)
    assert (result.status, result.reason, result.policy_would_allow) == ("unresolved", R.NOT_CONCLUDED, "contradicted")
    assert result.contradicting and report.overall == Overall.INCONCLUSIVE
    assert "The policy would allow: 'contradicted'" in to_markdown(report)


# ── Evidence that is refused ─────────────────────────────────────────

GOOD = {"result": "found"} | DATES_AGREE


def forged(**changes):
    def change(state):
        return state.model_copy(update={"evidence": (state.evidence[0].model_copy(update=changes),)})
    return change


def _tool(**changes):
    return m.ToolRef(**{"tool_id": "read_metadata", "version": "1.0.1", "fingerprint": "b" * 64, **changes})


def _action(**changes):
    def change(state):
        return state.model_copy(update={"actions": (state.actions[0].model_copy(update=changes),)})
    return change


@pytest.mark.parametrize("change, problem", [
    (forged(evidence_id="ev-9"), "unknown_tool_run"),
    (forged(action_id="act-9"), "unknown_tool_run"),
    (lambda s: s.model_copy(update={"evidence": s.evidence * 2}), "duplicate_id"),
    (_action(status=m.ActionStatus.FAILED), "tool_run_failed"),
    (forged(case_id="case-" + "1" * 32), "other_case"),
    (forged(case_id=None), "other_case"),
    (forged(media_sha256="f" * 64), "other_media"),
    (forged(tool=_tool(tool_id="compare_thumbnail")), "other_tool"),
    (forged(strength=m.EvidenceStrength.STRONG), "strength_too_high"),
    (forged(strength=m.EvidenceStrength.MEASURED), "strength_too_high"),
    (forged(independence_group="a_second_group"), "differs_from_manifest"),
    (forged(evidence_type="copied_region"), "differs_from_manifest"),
    (forged(values=GOOD | {"authentic": True}), "malformed_values"),
    (forged(values=GOOD | {"dates_agree": "yes"}), "malformed_values"),
    (forged(values={}), "malformed_values"),
    (forged(untrusted_text={"verdict": "authentic"}), "malformed_values"),
], ids=["fake_id", "fake_action", "duplicate", "failed_run", "other_case", "no_case", "other_media", "other_tool", "strong", "measured", "group", "type",
        "extra_value", "wrong_type", "no_values", "extra_text"])
def test_forged_evidence_is_refused(story, change, problem):
    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", GOOD).says(1, "supports").finds("supported", 1)
    assert story.assessed()[0][0].status == "supported", "the unchanged case is fine"
    state = change(story.state)
    decisions, report = assess(state, APPROVED)
    assert {c.problem for c in report.evidence_checks} == {problem}
    assert decisions[0].status == "unresolved" and not decisions[0].review.evidence
    assert decisions[0].reasons[0].startswith("Lowered from 'supported'")
    assert any(r.startswith("Not accepted as evidence: ev-1") for r in decisions[0].reasons)


def test_evidence_of_another_tool_version_or_fingerprint(story):
    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", GOOD).says(1, "supports").finds("supported", 1)
    for tool in (_tool(version="1.0.0"), _tool(fingerprint="c" * 64), _tool(fingerprint=None)):
        state = story.state
        state = state.model_copy(update={
            "evidence": (state.evidence[0].model_copy(update={"tool": tool}),),
            "actions": (state.actions[0].model_copy(update={"tool": tool}),)})
        assert check_evidence(state, APPROVED)[0].problem == "other_tool_version"


def test_evidence_of_a_tool_that_is_not_approved(story):
    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", GOOD).says(1, "supports").finds("supported", 1)
    report = story.concluded(approved={})
    assert (only(report).status, only(report).reason) == ("unresolved", R.TOOL_UNAVAILABLE)
    [record] = report.evidence
    assert record.validation == "refused" and record.problem == "tool_not_approved", "it stays visible"


def test_scan_timeline_has_no_way_in(tmp_path):
    story = Story(tmp_path, media_type="video/mp4").asks(K.VIDEO_CONTINUITY)
    story.runs("scan_timeline", {"jump_count": 3}, strength="strong").says(1, "contradicts").finds("contradicted", 1)
    report = story.concluded()
    assert only(report).status == "unresolved" and report.overall == Overall.INCONCLUSIVE
    assert report.evidence[0].problem == "tool_not_approved"


def test_a_changed_file_makes_all_evidence_unusable(story):
    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", GOOD).says(1, "supports").finds("supported", 1)
    story.unchanged = False
    report = story.concluded()
    assert only(report).status == "unresolved" and report.overall == Overall.INCONCLUSIVE
    assert report.evidence[0].problem == "media_changed"


def test_weaker_than_the_policy_stays_weak(story):
    """Strength is the lower of what was recorded and what the policy allows."""
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS).says(1, "contradicts").finds("contradicted", 1)
    decisions, _ = story.assessed(policy=STRONG_PREVIEW)
    assert decisions[0].status == "unresolved"


# ── It can only lower ────────────────────────────────────────────────


def test_an_unresolved_proposal_is_never_raised(tmp_path):
    story = video(tmp_path).runs("check_file_structure", REGULAR_VIDEO | {"frame_count": 1}).says(1, "contradicts")
    result = only(story.finds("unresolved", 1).concluded())
    assert (result.status, result.reason) == ("unresolved", R.NOT_CONCLUDED)


TOOLS = {
    "read_metadata": (NO_DATES, DATES_AGREE, DATES_DIFFER, EDITOR),
    "check_file_structure": (REGULAR, ARCHIVE_INSIDE),
    "compare_thumbnail": (PREVIEW_MATCHES, PREVIEW_DIFFERS),
    "find_copied_regions": (NO_COPIES, COPIES),
}


def test_no_proposal_about_any_evidence_goes_beyond_the_policy(tmp_path):
    """Every kind, tool result, relation and status that a model could send: 1,080 proposals."""
    seen = 0
    for kind in K:
        for tool, results in TOOLS.items():
            for values in results:
                folder = tmp_path / str(seen)
                folder.mkdir()
                base = Story(folder).asks(kind).runs(tool, values)
                start = base.state
                base.recorder.close()
                for relation, status in itertools.product(m.Relation, m.ClaimStatus):
                    link = m.EvidenceLink(evidence_id="ev-1", objective_id="obj-1", relation=relation, note="x")
                    finding = m.Finding(finding_id="find-1", objective_id="obj-1", status=status, evidence_ids=("ev-1",),
                                        explanation="x")
                    base = start.model_copy(update={"links": (link,), "findings": (finding,)})
                    [decision], report = assess(base, APPROVED)
                    seen += 1
                    assert decision.status in (status, m.ClaimStatus.UNRESOLVED)
                    assert decision.status is status or decision.reasons
                    missed = decision.review.policy_would_allow
                    assert (decision.review.unresolved_reason is R.NOT_CONCLUDED) == (missed is not None)
                    assert missed is None or decision.status is m.ClaimStatus.UNRESOLVED
                    assert not (missed is status and relation in (m.Relation.SUPPORTS, m.Relation.CONTRADICTS)
                                and relation is decision.review.evidence[0].relation), "a correct proposal stands"
                    assert decision.status is not m.ClaimStatus.CONTRADICTED, "one weak record"
                    assert report.overall is not Overall.EVIDENCE_OF_ALTERATION
                    if decision.status is m.ClaimStatus.SUPPORTED:
                        assert (kind, values) in ((K.METADATA_CONSISTENCY, DATES_AGREE), (K.FILE_STRUCTURE, REGULAR))
                        assert relation is m.Relation.SUPPORTS
    assert seen == 10 * 10 * 4 * 3


# ── The whole case ───────────────────────────────────────────────────


def complete(story, **changes):
    """All checks that apply to a JPEG."""
    values = {"read_metadata": NO_DATES, "check_file_structure": REGULAR, "compare_thumbnail": PREVIEW_MATCHES,
              "find_copied_regions": NO_COPIES} | changes
    story.asks(K.EDITING_SOFTWARE)
    for tool, result in values.items():
        if result:
            story.runs(tool, result)
    return story


def test_no_alteration_evidence_needs_every_check(story):
    report = complete(story).concluded()
    assert report.overall == Overall.NO_ALTERATION_EVIDENCE and not report.incomplete_checks
    assert "does not prove that the file is unedited or authentic" in report.summary


@pytest.mark.parametrize("missing", list(TOOLS))
def test_one_missing_check_makes_it_inconclusive(story, missing):
    report = complete(story, **{missing: None}).concluded()
    assert report.overall == Overall.INCONCLUSIVE
    assert any(missing in g.explanation for g in report.incomplete_checks)


def test_one_tool_that_is_not_approved_makes_it_inconclusive(story):
    approved = {t: a for t, a in APPROVED.items() if t != "compare_thumbnail"}
    report = complete(story, compare_thumbnail=None).concluded(approved)
    assert report.overall == Overall.INCONCLUSIVE
    assert [g.explanation for g in report.incomplete_checks] == ["Not approved: compare_thumbnail."]


@pytest.mark.parametrize("reason", ["limit_reached", "invalid_replies", "cancelled"])
def test_an_investigation_that_was_cut_off_is_inconclusive(story, reason):
    assert complete(story).stops(reason).concluded().overall == Overall.INCONCLUSIVE


def test_no_objective_is_inconclusive(story):
    assert story.stops().concluded().overall == Overall.INCONCLUSIVE


@pytest.mark.parametrize("changes", [
    {"compare_thumbnail": PREVIEW_DIFFERS}, {"find_copied_regions": COPIES}, {"read_metadata": EDITOR},
    {"check_file_structure": ARCHIVE_INSIDE},
    {"compare_thumbnail": PREVIEW_DIFFERS, "find_copied_regions": COPIES, "read_metadata": EDITOR},
], ids=["preview", "copies", "editor", "structure", "three"])
def test_weak_signs_are_suspicious_even_if_nobody_asked(story, changes):
    report = complete(story, **changes).concluded()
    assert report.overall == Overall.SUSPICIOUS_NOT_ESTABLISHED


def test_a_serious_sign_that_was_not_concluded_is_inconclusive(story):
    story.asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS, strength="strong").finds("unresolved")
    assert story.concluded(policy=STRONG_PREVIEW).overall == Overall.INCONCLUSIVE


def test_a_false_statement_about_a_measurement_is_no_alteration(tmp_path):
    story = video(tmp_path).runs("check_file_structure", REGULAR_VIDEO | {"frame_count": 5})
    report = story.says(1, "contradicts").finds("contradicted", 1).concluded()
    assert only(report).status == "contradicted" and report.overall == Overall.INCONCLUSIVE


def test_a_video_is_inconclusive_while_no_tool_checks_continuity(tmp_path):
    story = Story(tmp_path, media_type="video/mp4").asks(K.FILE_STRUCTURE)
    report = story.runs("check_file_structure", REGULAR_VIDEO).runs("read_metadata", NO_DATES).concluded()
    assert report.overall == Overall.INCONCLUSIVE
    assert [(g.kind, g.explanation) for g in report.incomplete_checks] == [
        (K.VIDEO_CONTINUITY, "There is no approved tool for this.")]


def test_exactly_four_results_and_none_says_authentic():
    assert {x.value for x in Overall} == {
        "evidence_of_alteration", "suspicious_not_established", "no_alteration_evidence", "inconclusive"}


# ── Writing the decisions ────────────────────────────────────────────


def test_only_a_stopped_case_is_concluded_and_only_once(story):
    story.asks(K.RESAVING)
    with pytest.raises(ValueError, match="not stopped"):
        conclude(story, Registry())
    conclude(story.stops(), Registry())
    with pytest.raises(ValueError, match="not stopped"):
        conclude(story, Registry())


def test_an_interrupted_conclusion_continues(story, monkeypatch):
    story.asks(K.RESAVING).asks(K.METADATA_CONSISTENCY).runs("read_metadata", DATES_AGREE)
    story.says(1, "supports", obj=2).finds("unresolved", obj=1).finds("supported", 1, obj=2).stops()
    real, calls = story.record, []

    def crash_at_the_second(actor, payload):
        calls.append(payload)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(actor, payload)

    monkeypatch.setattr(story, "record", crash_at_the_second)
    with pytest.raises(OSError):
        conclude(story, Registry())
    assert len(story.state.validations) == 1
    conclude(story, Registry())
    assert story.state.phase == "completed" and len(story.state.validations) == 2


def test_no_report_mixes_two_judgements(story, monkeypatch):
    """The approval was withdrawn between two attempts."""
    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", DATES_AGREE).says(1, "supports").finds("supported", 1).stops()
    real = story.record
    monkeypatch.setattr(story, "record", lambda a, p: real(a, p) if p.type == "finding_validated" else 1 / 0)
    with pytest.raises(ZeroDivisionError):
        conclude(story, Registry())
    monkeypatch.undo()
    conclude(story, Registry({}))
    assert story.state.phase == "failed" and story.state.failure.code == "validation_changed"


def test_a_report_that_is_too_large_fails_openly(story, monkeypatch):
    from app.investigation import trace

    story.asks(K.METADATA_CONSISTENCY).runs("read_metadata", DATES_AGREE).stops()
    monkeypatch.setattr(trace, "MAX_LINE_BYTES", 900)
    conclude(story, Registry())
    assert story.state.phase == "failed" and story.state.failure.code == "report_too_large"


def test_the_decisions_are_code_and_the_proposals_keep_their_author(tmp_path):
    for actor, kind in ((MODEL, "model"), (RULES, "rules")):
        folder = tmp_path / kind
        folder.mkdir()
        story = Story(folder, actor=actor).asks(K.RESAVING).runs("compare_thumbnail", PREVIEW_DIFFERS)
        report = story.says(1, "contradicts").finds("contradicted", 1).concluded()
        assert only(report).proposed_by == actor
        decisions = {d.kind: d.decisions for d in report.deciders}
        assert set(decisions) == {kind, "code"}, "nobody else appears, above all no model in a run by rules"
        assert {"finding_validated", "report_completed"} <= set(decisions["code"])
        assert not {"finding_validated", "report_completed", "tool_finished"} & set(decisions[kind])


def test_only_verified_tools_count_as_approved():
    assert set(approved_tools(Registry(), ["read_metadata", "scan_timeline", "nothing"])) == {"read_metadata"}


def test_every_integrity_kind_applies_somewhere():
    assert set(applicable_kinds("image/jpeg")) | set(applicable_kinds("video/mp4")) == INTEGRITY
