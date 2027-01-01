"""What evidence can support, and what it can never support."""

import pytest
from pydantic import ValidationError

from app.investigation import models as m
from app.investigation.policy import (
    POLICY,
    PROPOSITIONS,
    Item,
    ToolRule,
    allowed_statuses,
    applicable_kinds,
    compare,
    stated_in,
)
from tests.unit.claim_cases import (
    APPROVED,
    COPIES,
    DATES_AGREE,
    DATES_DIFFER,
    EDITOR,
    NO_COPIES,
    NO_DATES,
    PREVIEW_DIFFERS,
    PREVIEW_MATCHES,
    REGULAR,
    K,
)
from tests.unit.claim_cases import ARCHIVE_INSIDE as ARCHIVE

SUPPORTED, CONTRADICTED, UNRESOLVED = m.ClaimStatus.SUPPORTED, m.ClaimStatus.CONTRADICTED, m.ClaimStatus.UNRESOLVED


def item(relation="contradicts", strength="weak", group="a", counted=True, detector=False):
    return Item(m.WeighedEvidence(evidence_id="ev-1", relation=relation, strength=strength, counted=counted, statement="x"),
                group=group, detector=detector)


def allowed(kind, *items):
    return allowed_statuses(kind, list(items)) - {UNRESOLVED}


def read(tool, version, kind, values):
    return POLICY.rule(tool, version).readings[kind](values)


# ── Statuses ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("items, result", [
    ([item(strength="measured")], {CONTRADICTED}),
    ([item(strength="strong")], {CONTRADICTED}),
    ([item()], set()),
    ([item(group="a"), item(group="b")], {CONTRADICTED}),
    ([item(group="a"), item(group="a"), item(group="a")], set()),
    ([item(group="a"), item(group="b", counted=False)], set()),
    ([item(group="a"), item(group="b", strength="context")], set()),
    ([item(strength="strong", counted=False)], set()),
    ([item("uncertain", "measured")], set()),
    ([item("neutral", "measured")], set()),
], ids=["one_measured", "one_strong", "one_weak", "two_weak_two_groups", "three_weak_one_group", "one_not_cited",
        "context_counts_nothing", "strong_not_cited", "uncertain", "neutral"])
@pytest.mark.parametrize("kind", [K.RESAVING, K.METADATA_CONSISTENCY, K.MEASURABLE_PROPERTY])
def test_contradicted(kind, items, result):
    assert allowed(kind, *items) == result


@pytest.mark.parametrize("support", ["weak", "strong", "measured"])
@pytest.mark.parametrize("against", [
    [item(strength="measured")], [item(strength="strong")], [item(group="a"), item(group="b")],
], ids=["one_measured", "one_strong", "two_weak_groups"])
def test_support_does_not_erase_a_sufficient_conflict(against, support):
    for kind in (K.METADATA_CONSISTENCY, K.MEASURABLE_PROPERTY, K.RESAVING):
        assert allowed(kind, *against, *(item("supports", support, group=g) for g in "xyz")) == {CONTRADICTED}


@pytest.mark.parametrize("against", [
    [item()], [item(counted=False)], [item(group="a"), item(group="a")], [item(strength="strong", counted=False)],
], ids=["one_weak", "one_weak_not_used", "same_group_twice", "strong_not_used"])
def test_an_insufficient_conflict_leaves_it_open(against):
    assert allowed(K.MEASURABLE_PROPERTY, item("supports", "measured"), *against) == set()
    assert allowed(K.METADATA_CONSISTENCY, item("supports", "strong"), *against) == set()


def test_any_number_of_confirmations_cannot_outvote_a_contradiction():
    many = [item("supports", "measured", group=str(n)) for n in range(50)]
    assert allowed(K.MEASURABLE_PROPERTY, *many) == {SUPPORTED}
    assert allowed(K.MEASURABLE_PROPERTY, *many, item()) == set()


@pytest.mark.parametrize("kind", list(K))
@pytest.mark.parametrize("strength", ["weak", "strong", "measured"])
def test_supported_exists_only_for_measurements_and_consistency(kind, strength):
    possible = {K.METADATA_CONSISTENCY, K.FILE_STRUCTURE} | ({K.MEASURABLE_PROPERTY} if strength == "measured" else set())
    assert allowed(kind, item("supports", strength)) == ({SUPPORTED} if kind in possible else set())


@pytest.mark.parametrize("kind", [K.OUTSIDE_CONTEXT, K.OTHER])
def test_questions_beyond_the_rules_stay_unresolved(kind):
    assert allowed(kind, item(strength="measured"), item(strength="strong", group="b")) == set()


def test_a_detector_score_is_one_weak_conflict():
    scores = [item(group="neural_detectors", detector=True) for _ in range(3)]
    assert allowed(K.RESAVING, *scores) == set(), "detectors alone are one group, however many"
    assert allowed(K.RESAVING, scores[0], item(group="a")) == {CONTRADICTED}, "the normal rule for two weak groups"
    assert allowed(K.METADATA_CONSISTENCY, scores[0], item("supports")) == set(), "it blocks support like any weak conflict"


def test_a_detector_score_never_supports():
    score = item("supports", group="neural_detectors", detector=True)
    for kind in K:
        assert allowed(kind, score) == set()


def test_a_detector_can_only_be_weak():
    with pytest.raises(ValueError, match="always weak"):
        ToolRule(strength=m.EvidenceStrength.STRONG, neural_detector=True)
    with pytest.raises(ValueError, match="always weak"):
        ToolRule(measured=frozenset({"score"}), neural_detector=True)


# ── Strength ─────────────────────────────────────────────────────────


def test_every_tool_and_every_new_version_is_weak():
    assert {POLICY.strength(t, a.manifest.version) for t, a in APPROVED.items()} == {"weak"}
    for tool, version in (("new_tool", "1.0.0"), ("check_file_structure", "1.0.1"), ("read_metadata", "1.0.0")):
        assert POLICY.rule(tool, version) == ToolRule()


def test_the_rules_fit_the_real_manifests():
    for (tool, version), rule in POLICY.rules.items():
        manifest = APPROVED[tool].manifest
        assert manifest.version == version
        assert rule.measured <= set(manifest.output)
        assert not rule.measured & set(manifest.text_output)
    assert not POLICY.rule("read_metadata", "1.0.1").measured, "metadata can be forged"
    assert not {"movie_seconds", "video_track_seconds"} & POLICY.rule("check_file_structure", "1.0.0").measured


# ── Readings ─────────────────────────────────────────────────────────

META, FILE, VIEW, COPY = (("read_metadata", "1.0.1"), ("check_file_structure", "1.0.0"), ("compare_thumbnail", "1.0.0"),
                          ("find_copied_regions", "1.0.0"))


@pytest.mark.parametrize("tool, kind, values, relation, completed", [
    (META, K.METADATA_CONSISTENCY, DATES_AGREE, "supports", True),
    (META, K.METADATA_CONSISTENCY, DATES_DIFFER, "contradicts", True),
    (META, K.METADATA_CONSISTENCY, DATES_DIFFER | {"largest_date_gap_s": 7200}, "uncertain", False),
    (META, K.METADATA_CONSISTENCY, NO_DATES, "neutral", True),
    (META, K.METADATA_CONSISTENCY, DATES_AGREE | {"dates_coverage": "partial"}, "uncertain", False),
    (META, K.EDITING_SOFTWARE, EDITOR, "contradicts", True),
    (META, K.EDITING_SOFTWARE, NO_DATES | {"has_edit_history": True}, "contradicts", True),
    (META, K.EDITING_SOFTWARE, NO_DATES, "neutral", True),
    (META, K.EDITING_SOFTWARE, NO_DATES | {"software_coverage": "partial"}, "uncertain", False),
    (META, K.PROVENANCE_MARK, NO_DATES | {"names_generator": True}, "contradicts", True),
    (META, K.PROVENANCE_MARK, NO_DATES | {"declared_source": "partly_generated"}, "contradicts", True),
    (META, K.PROVENANCE_MARK, NO_DATES, "neutral", True),
    (META, K.RESAVING, DATES_DIFFER, "contradicts", True),
    (META, K.RESAVING, DATES_AGREE, "neutral", True),
    (FILE, K.FILE_STRUCTURE, REGULAR, "supports", True),
    (FILE, K.FILE_STRUCTURE, REGULAR | {"extra_data": "pictures"}, "neutral", True),
    (FILE, K.FILE_STRUCTURE, REGULAR | {"extra_data": "other"}, "uncertain", False),
    (FILE, K.FILE_STRUCTURE, REGULAR | {"complete": False}, "uncertain", False),
    (FILE, K.FILE_STRUCTURE, REGULAR | {"has_picture_data": False}, "uncertain", False),
    (FILE, K.FILE_STRUCTURE, REGULAR | {"bytes_between_parts": 9}, "uncertain", False),
    (FILE, K.FILE_STRUCTURE, REGULAR | {"wrong_checksums": 1}, "contradicts", True),
    (FILE, K.FILE_STRUCTURE, REGULAR | {"contradictory_tables": 1}, "contradicts", True),
    (FILE, K.FILE_STRUCTURE, ARCHIVE, "contradicts", True),
    (FILE, K.FILE_STRUCTURE, {"result": "unreadable", "container": "jpeg"}, "uncertain", False),
    (VIEW, K.RESAVING, PREVIEW_DIFFERS, "contradicts", True),
    (VIEW, K.RESAVING, PREVIEW_MATCHES, "neutral", True),
    (VIEW, K.RESAVING, {"result": "no_thumbnail"}, "neutral", True),
    (VIEW, K.RESAVING, {"result": "too_little_detail"}, "uncertain", False),
    (COPY, K.LOCAL_DUPLICATION, COPIES, "contradicts", True),
    (COPY, K.LOCAL_DUPLICATION, {"kind": "pair"}, "contradicts", True),
    (COPY, K.LOCAL_DUPLICATION, NO_COPIES, "neutral", True),
    (COPY, K.LOCAL_DUPLICATION, NO_COPIES | {"searched_part": 0.5}, "uncertain", False),
    (COPY, K.LOCAL_DUPLICATION, NO_COPIES | {"picture_complete": False}, "uncertain", False),
    (COPY, K.LOCAL_DUPLICATION, {"kind": "summary", "result": "too_small"}, "uncertain", False),
])
def test_readings(tool, kind, values, relation, completed):
    manifest = APPROVED[tool[0]].manifest
    assert all(manifest.output[k].accepts(v) for k, v in values.items()), "the tool could not return this"
    reading = read(*tool, kind, values)
    assert (reading.relation, reading.completed) == (relation, completed)


def test_values_about_something_else_say_nothing():
    only_camera = {"result": "found", "group": "camera", "has_camera_name": True}
    assert all(rule(only_camera) is None for rule in POLICY.rule(*META).readings.values())


@pytest.mark.parametrize("values", [COPIES, NO_COPIES], ids=["found", "nothing_found"])
def test_the_condition_of_the_exception_for_copied_regions(values):
    """The three values always go with the result, and finding nothing never helps the picture."""
    reading = read(*COPY, K.LOCAL_DUPLICATION, values)
    for shown in ("Part with enough detail: 64%", "Scale searched: 80%", "Picture complete: yes"):
        assert shown in reading.statement
    assert reading.relation is not m.Relation.SUPPORTS


def test_no_trace_is_never_a_confirmation():
    """Only consistency questions can have a confirming reading."""
    for values in (NO_DATES, DATES_AGREE, REGULAR, PREVIEW_MATCHES, NO_COPIES):
        for rule in POLICY.rules.values():
            for kind, reading in rule.readings.items():
                result = reading(values) if kind not in (K.METADATA_CONSISTENCY, K.FILE_STRUCTURE) else None
                assert result is None or result.relation is not m.Relation.SUPPORTS


def test_every_kind_has_a_proposition_and_every_medium_its_checks():
    assert set(PROPOSITIONS) == set(K)
    assert K.VIDEO_CONTINUITY not in applicable_kinds("image/png") and K.LOCAL_DUPLICATION in applicable_kinds("image/png")
    assert K.LOCAL_DUPLICATION not in applicable_kinds("video/mp4") and K.VIDEO_CONTINUITY in applicable_kinds("video/mp4")


# ── Checks of a measurable property ──────────────────────────────────


def check(name="frame_count", comparison="equals", expected=900):
    return m.PropertyCheck(value_name=name, comparison=comparison, expected=expected)


def result(value, **changes):
    c = check(**changes)
    return compare(c, {c.value_name: value}, ToolRule(measured=frozenset({c.value_name}))).relation


@pytest.mark.parametrize("value, comparison, expected, relation", [
    (900, "equals", 900, "supports"), (899, "equals", 900, "contradicts"),
    (59.94, "equals", 60, "supports"), (59.4, "equals", 60, "contradicts"),
    (29.97002, "equals", 29.97, "supports"), (30.0, "equals", 29.97, "contradicts"),
    (5, "at_least", 5, "supports"), (4.99, "at_least", 5, "contradicts"),
    (5, "at_most", 5, "supports"), (5.01, "at_most", 5, "contradicts"),
    ("jpeg", "equals", "JPEG", "supports"), ("png", "equals", "jpeg", "contradicts"),
    (True, "equals", False, "contradicts"),
    (True, "equals", 1, "uncertain"), (1, "equals", True, "uncertain"), ("900", "equals", 900, "uncertain"),
    ("jpeg", "at_least", "a", "uncertain"), ([1, 2], "equals", 1, "uncertain"),
])
def test_code_runs_the_comparison(value, comparison, expected, relation):
    assert result(value, comparison=comparison, expected=expected) == relation


def test_any_measured_value_can_be_checked_and_nothing_else():
    """No fixed list of properties: an invented name works as soon as a rule trusts it."""
    assert result(3, name="brand_new_property", expected=3) == "supports"
    assert compare(check("other"), {"frame_count": 900}, ToolRule(measured=frozenset({"frame_count"}))) is None
    assert compare(check("likeness", expected=1), {"likeness": 1}, ToolRule()).relation == "uncertain"


@pytest.mark.parametrize("quote, expected, found", [
    ("It has 900 frames", 900, True), ("It has 1,900 frames", 1900, True), ("It has 1,900 frames", 900, False),
    ("29.97 fps", 29.97, True), ("29,97 fps", 29.97, True), ("29.97 fps", 97, False), ("no number", 900, False),
    ("It is a JPEG file", "jpeg", True), ("jpegs", "jpeg", False), ("It is true", True, False),
])
def test_an_expected_value_is_in_the_users_words(quote, expected, found):
    assert stated_in(check(expected=expected), quote) is found


def test_only_measurable_properties_have_a_check():
    with pytest.raises(ValidationError, match="measurable_property"):
        m.Objective(objective_id="obj-1", kind="resaving", question="?", check=check(),
                    source=m.FromStatement(index=0, quote="x"))
    for wrong in (float("nan"), [1], None, {"a": 1}):
        with pytest.raises(ValidationError):
            check(expected=wrong)
