"""Each evidence record keeps everything the architecture asks for, and its links are exact and replayable."""

import json

import pytest

from app.investigation import events as ev
from app.investigation import models as m
from app.investigation.report import evidence_records
from app.investigation.trace import (
    TraceError,
    _hash,
    canonical_json,
    iter_trace,
    replay,
)
from app.investigation.transitions import TransitionError
from tests.unit.claim_cases import (
    APPROVED,
    DATES_AGREE,
    EDITOR,
    NO_DATES,
    PREVIEW_DIFFERS,
    K,
    Story,
)
from tests.unit.investigation_cases import CASE, CODE, SHA, record_full_case


@pytest.fixture
def story(tmp_path):
    """The same tool twice with different arguments, so that a mix-up would show."""
    story = Story(tmp_path).asks(K.METADATA_CONSISTENCY).asks(K.EDITING_SOFTWARE)
    story.runs("read_metadata", DATES_AGREE, arguments={"group": "dates"}, text={"make": "Canon"})
    story.runs("read_metadata", EDITOR, arguments={"group": "software"}, obj=2, external_provider="test_provider")
    story.runs("compare_thumbnail", PREVIEW_DIFFERS)
    return story.says(1, "supports").says(2, "supports", obj=2).finds("supported", 1)


def lines(path):
    return path.read_bytes().splitlines()


def test_every_required_field(story):
    first, second, third = story.concluded().evidence
    assert (first.evidence_id, first.case_id, first.media_sha256) == ("ev-1", CASE, SHA)
    assert (first.tool_id, first.tool_version) == ("read_metadata", APPROVED["read_metadata"].manifest.version)
    assert first.tool_fingerprint == APPROVED["read_metadata"].fingerprint
    assert (first.provider, second.provider) == (None, "test_provider")
    assert [e.arguments for e in (first, second, third)] == [{"group": "dates"}, {"group": "software"}, {}]
    assert first.requested.at < first.started.at < first.finished.at < second.requested.at and first.duration_ms == 7
    assert first.values == DATES_AGREE and first.untrusted_text == {"make": "Canon"}
    assert [e.has_untrusted_text for e in (first, second)] == [True, False]
    assert (first.strength, first.independence_group) == ("weak", "embedded_metadata")
    assert first.relations == {"obj-1": "supports", "obj-2": "neutral"}
    assert second.proposed_relations == {"obj-2": "supports"}, "what the investigator said"
    assert second.relations["obj-2"] == "contradicts", "what code read"
    assert first.limits and first.validation == "accepted" and first.problem is None


def test_the_references_name_the_exact_events(story):
    records = story.concluded().evidence
    events = {e.seq: (e, digest) for e, digest in iter_trace(story.path)}
    for record in records:
        found = [events[ref.event] for ref in (record.requested, record.started, record.finished)]
        assert [digest for _, digest in found] == [record.requested.hash, record.started.hash, record.finished.hash]
        request, start, end = (e.payload for e, _ in found)
        assert isinstance(request, ev.ToolRequested) and isinstance(start, ev.ToolAccepted) and isinstance(end, ev.ToolFinished)
        assert request.call.action_id == start.action_id == end.action_id == record.action_id
        assert request.call.arguments == record.arguments
        assert record.evidence_id in {e.evidence_id for e in end.evidence}
        assert {e.case_id for e, _ in found} == {record.case_id}


def test_a_replay_gives_the_same_records_and_the_state_before_validation(story):
    before = evidence_records(story.path)
    assert {e.validation for e in before} == {"not_checked"}
    after = story.concluded().evidence
    assert evidence_records(story.path) == after == evidence_records(story.path)
    changed = {"validation", "problem", "relations"}
    assert [e.model_dump(exclude=changed) for e in before] == [e.model_dump(exclude=changed) for e in after]


def rewrite(path, number, change, rehash):
    """Change one event. With rehash, as someone who repairs every hash after it."""
    contents = [json.loads(x) for x in lines(path)]
    change(contents[number - 1])
    if rehash:
        previous = None
        for content in contents:
            content.pop("hash")
            content["previous_hash"] = previous
            previous = content["hash"] = _hash({k: v for k, v in content.items() if k != "hash"})
    path.write_bytes(b"".join(canonical_json(c).encode() + b"\n" for c in contents))


@pytest.mark.parametrize("change", [
    lambda e: e["payload"]["call"].update(arguments={"group": "camera"}), lambda e: e.update(at="2026-01-01T09:00:00Z"),
], ids=["arguments", "time"])
def test_a_changed_request_is_noticed(story, change):
    record = story.concluded().evidence[0]
    rewrite(story.path, record.requested.event, change, rehash=False)
    with pytest.raises(TraceError, match="does not match its hash"):
        evidence_records(story.path)


def test_even_with_new_hashes_the_reference_shows_the_change(story):
    """The chain alone cannot stop someone who rewrites the whole file. A reference kept elsewhere shows it."""
    record = story.concluded().evidence[0]
    rewrite(story.path, record.requested.event, lambda e: e["payload"]["call"].update(arguments={"group": "camera"}), rehash=True)
    assert evidence_records(story.path)[0].requested.hash != record.requested.hash


OTHER = "case-" + "1" * 32


@pytest.mark.parametrize("change, message", [
    (lambda e: e.update(case_id=OTHER), "belongs to another case"),
    (lambda e: e["payload"]["evidence"][0].update(case_id=OTHER), "evidence belongs to another case"),
    (lambda e: e["payload"]["evidence"][0].update(media_sha256="f" * 64), "about another file"),
    (lambda e: e["payload"]["evidence"][0].update(action_id="act-2"), "another tool call"),
    (lambda e: e["payload"]["evidence"][0]["tool"].update(version="9.9.9"), "another tool or version"),
], ids=["event_of_another_case", "evidence_of_another_case", "media", "run", "version"])
def test_wrong_links_are_refused_even_with_correct_hashes(story, change, message):
    record = story.concluded().evidence[0]
    rewrite(story.path, record.finished.event, change, rehash=True)
    with pytest.raises(TraceError, match=message):
        replay(story.path)


def test_evidence_of_another_case_about_the_same_file_cannot_be_recorded(tmp_path):
    """Same file, same tool, same IDs. Only the case ID tells them apart."""
    story = Story(tmp_path).asks(K.EDITING_SOFTWARE)
    with pytest.raises(TransitionError, match="evidence belongs to another case"):
        story.runs("read_metadata", NO_DATES, case_id=OTHER)
    assert not story.state.evidence


def test_old_traces_can_still_be_read(tmp_path):
    record_full_case(tmp_path / "old.jsonl")
    [record] = evidence_records(tmp_path / "old.jsonl")
    assert record.case_id is None and record.validation == "not_checked"
    assert record.arguments == {"start_s": 0, "end_s": 60, "detail": "coarse"}


def test_records_are_immutable_and_the_trace_is_written_by_code_only(story):
    with pytest.raises(ValueError):
        story.state.evidence[0].strength = m.EvidenceStrength.STRONG
    assert ev.ALLOWED_ACTORS[ev.ToolFinished] == {CODE.kind}
