"""How the rules split what the user said, and that they only decide from the briefing."""

import json

import pytest

from app.investigation.investigators.base import (
    Briefing,
    InvalidReply,
    Left,
    read_reply,
)
from app.investigation.investigators.rules import RulesInvestigator
from app.investigation.policy import PROPOSITIONS, applicable_kinds, stated_in
from tests.unit.claim_cases import K


def briefing(*statements, mode=None, media_type="image/jpeg", facts=None, **changes):
    kinds = (*applicable_kinds(media_type), K.MEASURABLE_PROPERTY, K.OUTSIDE_CONTEXT, K.OTHER)
    return Briefing(**{
        "mode": mode or ("media_only" if not statements else "claim" if len(statements) == 1 else "claims"),
        "statements": statements, "media_type": media_type, "size_bytes": 1000,
        "facts": facts or {"width": 960, "height": 720, "has_exif": True}, "kinds": {k: PROPOSITIONS[k] for k in kinds},
        "objectives": (), "next_objective": "obj-1", "plan": None, "tools": (), "actions": (), "evidence": (),
        "assessments": (), "findings": (), "left": Left(tool_calls=10, planner_calls=14, seconds=300), **changes})


def objectives(*statements, **changes):
    return read_reply(RulesInvestigator().decide(briefing(*statements, **changes))).objectives


def kinds(*statements, **changes):
    return {o.kind.value for o in objectives(*statements, **changes)}


@pytest.mark.parametrize("words, expected", [
    ("Nobody edited this.", {"editing_software", "resaving", "file_structure", "local_duplication"}),
    ("It was made by an AI.", {"provenance_mark", "outside_context"}),
    ("The dates are right.", {"metadata_consistency"}),
    ("It was taken in Paris.", {"outside_context"}),
    ("Taken in May 2024 with my phone.", {"metadata_consistency", "outside_context"}),
    ("Somebody cloned the bird.", {"local_duplication"}),
    ("It was forwarded on WhatsApp.", {"resaving"}),
    ("It was filmed in one take.", {"outside_context"}),
    ("My neighbour stands on the left.", {"outside_context"}),
    ("It is a PNG.", {"measurable_property"}),
    ("Which program was used?", {"editing_software"}),
], ids=lambda x: x if isinstance(x, str) else "")
def test_words_become_checkable_parts(words, expected):
    assert kinds(words) == expected


def test_an_unfitting_claim_is_kept_as_an_open_question():
    assert kinds("It is uncut.") == {"other"}
    assert kinds("It is uncut.", media_type="video/mp4") == {"video_continuity"}


def test_every_objective_quotes_its_own_part():
    statement = "It was taken in Paris. Nobody edited it! It is a JPEG."
    found = objectives(statement)
    assert {o.source.quote for o in found} == {"It was taken in Paris", "Nobody edited it", "It is a JPEG"}
    assert all(o.source.quote in statement for o in found)
    assert [o.objective_id for o in found] == [f"obj-{n}" for n in range(1, len(found) + 1)]


@pytest.mark.parametrize("words, checks", [
    ("It has 900 frames.", [("frame_count", "equals", 900)]),
    ("It has at least 1,900 frames.", [("frame_count", "at_least", 1900)]),
    ("It has 30 frames per second.", [None]),
    ("It runs at 29.97 fps.", [None]),
    ("It is a JPEG with 900 frames.", [("frame_count", "equals", 900), ("container", "equals", "jpeg")]),
    ("It does not have 900 frames.", []),
    ("This is no PNG.", []),
])
def test_numbers_become_checks_only_if_something_measures_them(words, checks):
    found = [o for o in objectives(words, media_type="video/mp4") if o.kind is K.MEASURABLE_PROPERTY]
    assert [o.check and (o.check.value_name, o.check.comparison, o.check.expected) for o in found] == checks
    assert all(stated_in(o.check, o.source.quote) for o in found if o.check), "the validator will accept its origin"


def test_claims_are_kept_apart_and_conflicts_linked():
    found = objectives("Shot on Canon.", "Straight from my iPhone.", "Filmed with a Canon.")
    devices = [o for o in found if o.kind is K.OUTSIDE_CONTEXT]
    assert [o.source.index for o in devices] == [0, 1, 2]
    canon, phone, again = devices
    assert (canon.conflicts_with, phone.conflicts_with) == ((), (canon.objective_id,))
    assert again.conflicts_with == (phone.objective_id,), "the same device does not conflict"


def test_an_open_question_is_turned_into_checks():
    assert len(kinds("Anything odd here?", mode="question")) == 4


@pytest.mark.parametrize("facts, media_type, expected", [
    ({"width": 960, "height": 720, "has_exif": True}, "image/jpeg",
     {"metadata_consistency", "editing_software", "resaving", "file_structure", "local_duplication"}),
    ({"width": 960, "height": 720, "has_exif": False}, "image/png",
     {"file_structure", "provenance_mark", "resaving", "local_duplication"}),
    ({"width": 100, "height": 100, "has_exif": False}, "image/png", {"file_structure", "provenance_mark", "resaving"}),
    ({"width": 640, "height": 360, "frame_rate": 25.0, "frame_count": 250, "duration_s": 10.0}, "video/mp4",
     {"file_structure", "video_continuity"}),
    ({"width": 640, "height": 360, "frame_rate": 17.3, "frame_count": 10, "duration_s": 0.6}, "video/mp4",
     {"file_structure", "editing_software"}),
    ({"width": 1, "height": 1}, "image/webp", {"file_structure"}),
])
def test_facts_suggest_objectives_and_each_names_its_fact(facts, media_type, expected):
    found = objectives(facts=facts, media_type=media_type)
    assert {o.kind.value for o in found} == expected
    assert all(o.source.type == "fact" and o.source.fact in facts for o in found)
    for objective in found:
        assert not any(word in objective.question for word in ("author", "place", "event"))


@pytest.mark.parametrize("statement", ["?", "a", "x" * 2000, "1e400 frames", "\u202eeslaf", "'; DROP TABLE", "9" * 400 + " frames",
                                       "Is it real? " * 150], ids=["mark", "letter", "long", "number", "bidi", "sql", "huge", "many"])
@pytest.mark.parametrize("mode", ["claim", "question"])
def test_any_text_gives_a_valid_reply(statement, mode):
    decision = read_reply(RulesInvestigator().decide(briefing(statement, mode=mode)))
    assert 1 <= len(decision.objectives) <= 20


def test_it_remembers_nothing_and_always_answers_the_same():
    one = RulesInvestigator()
    first = one.decide(briefing("Nobody edited this."))
    one.decide(briefing("It was taken in Paris."))
    assert one.decide(briefing("Nobody edited this.")) == first == RulesInvestigator().decide(briefing("Nobody edited this."))
    assert one.actor.kind == "rules", "never shown as a model"


def test_a_refusal_never_repeats_the_reply():
    for reply in ('{"secret-4711": 1}', "secret-4711", json.dumps({"next": {"type": "secret-4711"}}),
                  json.dumps({"next": {"type": "use_tool", "secret-4711": 1}})):
        with pytest.raises(InvalidReply) as caught:
            read_reply(reply)
        assert "4711" not in caught.value.message and len(caught.value.message) <= 400
