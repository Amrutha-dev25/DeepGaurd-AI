"""Regression tests for verdict correctness. Offline: every model reply is scripted.

They check how opinions are combined, not whether any detector is accurate.
"""

import json

import pytest

from app.core.config import settings
from app.detectors import sightengine
from app.detectors.video_frames import analyze_video_frames
from app.investigator import analysis, pipeline
from app.investigator.agent_set import build_pipeline_agents
from app.investigator.evidence import evidence_source, no_detector_verdict
from app.llm import provider_factory as pf

OMNI, SUPER, GEMINI = (
    "large_multimodal_reasoning", "lightweight_multimodal_verifier", "general_multimodal_verifier")
CONCLUDE = {"action": "CONCLUDE", "capability": None, "reasoning": "enough"}
STOP = {"action": "INCONCLUSIVE_STOP", "capability": None, "reasoning": "stop"}


def ask(capability):
    return {"action": "GET_SECOND_OPINION", "capability": capability, "reasoning": "need more"}


def say(verdict, confidence=0.9, **extra):
    return {"verdict": verdict, "confidence": confidence, "analysis_summary": "looked", **extra}


def detector(verdict, confidence):
    return {"verdict": verdict, "confidence": confidence, "raw_prob": confidence, "analysis_summary": "score"}


@pytest.fixture
def investigate(monkeypatch, online):
    """Run the real analysis stage, with consent for all services. Returns (verdict, model_used, trace, prompts)."""
    monkeypatch.setattr(settings, "offline_mode", False)
    monkeypatch.setattr(pf, "_nvidia_key", "k")
    for key in ("groq_api_key", "google_api_key"):
        monkeypatch.setattr(settings, key, "k")

    async def run(supervisor, opinions=None, detector_result=None, forensic=None):
        steps, prompts = iter(supervisor), []
        names = {settings.primary_model: OMNI, settings.fallback1_model: SUPER, settings.fallback2_model: GEMINI}

        async def fake_supervisor(context, *args, **kwargs):
            prompts.append(context)
            step = next(steps, None)
            return ("", False, "none") if step is None else (json.dumps(step), True, "stub")

        async def fake_agent(agent, prompt, *args, **kwargs):
            prompts.append(prompt)
            model = agent.model if isinstance(agent.model, str) else agent.model.model
            reply = (opinions or {}).get(names[model])
            return ("", False) if reply is None else (json.dumps(reply), True)

        monkeypatch.setattr(analysis, "_run_supervisor_with_fallback", fake_supervisor)
        monkeypatch.setattr(analysis, "run_agent_safe", fake_agent)
        if detector_result is not None:
            monkeypatch.setattr(settings, "sightengine_api_user", "u")
            monkeypatch.setattr(settings, "sightengine_api_secret", "s")

            async def fake_detector(*args, **kwargs):
                return detector_result

            monkeypatch.setattr(sightengine, "analyze_with_sightengine", fake_detector)
        agents = build_pipeline_agents()
        verdict, model, _, trace = await analysis.run_analysis_with_fallback(
            "PROMPT", b"img", "image/jpeg", *agents[4:7], forensic_context=forensic or {})
        return verdict, model, trace, prompts

    return run


THREE_ROUNDS = [ask(OMNI), ask(SUPER), ask(GEMINI)]


# ── Agreement (brief V1 and V5; audit V1) ────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("direction", ["fake", "real"])
async def test_three_agreeing_opinions_give_that_verdict(investigate, direction):
    verdict, model, trace, _ = await investigate(
        THREE_ROUNDS, {OMNI: say(direction, 0.95), SUPER: say(direction, 0.93), GEMINI: say(direction, 0.96)})
    assert verdict["verdict"] == direction
    assert settings.fallback2_model in model
    assert len(trace["evidence_table"]) == 3 and trace["converged"] is True


@pytest.mark.asyncio
async def test_third_opinion_is_not_discarded(investigate):
    """The last allowed round can complete the agreement."""
    verdict, *_ = await investigate(
        THREE_ROUNDS, {OMNI: say("inconclusive"), SUPER: say("fake"), GEMINI: say("fake")})
    assert verdict["verdict"] == "fake"


@pytest.mark.asyncio
@pytest.mark.parametrize("after_agreement", [STOP, None, {"action": "nonsense"}, ask("unknown_tool")])
async def test_supervisor_cannot_undo_agreement(investigate, after_agreement):
    verdict, *_ = await investigate([ask(OMNI), ask(GEMINI), after_agreement],
                                    {OMNI: say("fake"), GEMINI: say("fake")})
    assert verdict["verdict"] == "fake"


# ── Conflicts (audit V5) ─────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("trusted", [None, OMNI, GEMINI])
async def test_conflicting_opinions_are_inconclusive_and_say_so(investigate, trusted):
    """The supervisor cannot pick a side, and the last opinion does not win."""
    verdict, _, trace, _ = await investigate(
        [ask(OMNI), ask(GEMINI), {**CONCLUDE, "capability": trusted}],
        {OMNI: say("fake", 0.95), GEMINI: say("real", 0.30)})
    assert verdict["verdict"] == "inconclusive"
    assert "disagree" in verdict["evidence"]
    assert len(verdict["conflicting_evidence"]) == 2
    assert trace["converged"] is False


@pytest.mark.asyncio
async def test_majority_does_not_hide_a_conflict(investigate):
    verdict, *_ = await investigate(
        THREE_ROUNDS, {OMNI: say("fake"), SUPER: say("fake"), GEMINI: say("real")})
    assert verdict["verdict"] == "inconclusive"


@pytest.mark.asyncio
async def test_model_disagreeing_with_detector_is_a_conflict(investigate):
    verdict, *_ = await investigate([ask(GEMINI), CONCLUDE], {GEMINI: say("real", 0.99)}, detector("fake", 0.78))
    assert verdict["verdict"] == "inconclusive"


# ── Independence ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_two_models_from_one_provider_are_one_source(investigate, monkeypatch):
    monkeypatch.setattr(settings, "google_api_key", "")
    verdict, *_ = await investigate([ask(OMNI), ask(SUPER), CONCLUDE], {OMNI: say("fake"), SUPER: say("fake")})
    assert verdict["verdict"] == "inconclusive"
    assert "one independent source" in verdict["evidence"]


@pytest.mark.asyncio
async def test_concluding_on_one_source_asks_an_independent_one(investigate):
    verdict, _, trace, _ = await investigate(
        [ask(OMNI), CONCLUDE, CONCLUDE], {OMNI: say("fake"), GEMINI: say("fake")})
    assert [e["capability"] for e in trace["evidence_table"]] == [OMNI, GEMINI]
    assert verdict["verdict"] == "fake"


@pytest.mark.asyncio
async def test_models_are_not_shown_the_detector_result(investigate):
    """An opinion formed after seeing the answer is not independent."""
    *_, prompts = await investigate([ask(GEMINI), CONCLUDE], {GEMINI: say("fake")}, detector("fake", 0.78))
    assert "PROMPT" in prompts


# ── Confidence (audit V10) ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_model_confidence_never_becomes_the_result(investigate):
    results = [
        (await investigate([ask(OMNI), ask(GEMINI), CONCLUDE], {OMNI: say("fake", c), GEMINI: say("fake", c)}))[0]
        for c in (0.1, 0.99)
    ]
    assert [r["confidence"] for r in results] == [0.5, 0.5]
    assert "placeholder" in results[0]["limitations"]


@pytest.mark.asyncio
async def test_agreement_does_not_change_the_detector_score(investigate):
    verdict, model, *_ = await investigate([ask(GEMINI), CONCLUDE], {GEMINI: say("fake", 0.99)}, detector("fake", 0.78))
    assert (verdict["verdict"], verdict["confidence"], model) == ("fake", 0.78, "sightengine")


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["high", None, 95, -1, float("nan"), True, [0.9]])
async def test_malformed_confidence_does_not_crash(investigate, bad):
    verdict, *_ = await investigate([ask(OMNI), ask(GEMINI), CONCLUDE], {OMNI: say("fake", bad), GEMINI: say("fake", bad)})
    assert (verdict["verdict"], verdict["confidence"]) == ("fake", 0.5)


# ── Case and malformed verdicts (V2) ─────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("raw,expected", [
    ("fake", "fake"), ("FAKE", "fake"), (" Fake\n", "fake"), ("real", "real"), ("REAL", "real")])
async def test_case_is_normalised(investigate, raw, expected):
    verdict, _, trace, _ = await investigate([ask(OMNI), ask(GEMINI), CONCLUDE], {OMNI: say(raw), GEMINI: say(raw)})
    assert verdict["verdict"] == expected
    assert {e["verdict"] for e in trace["evidence_table"]} == {expected}


BAD_VERDICTS = ["maybe", "", "authentic", "not real", "real or fake", None, 1, True, ["real"], {"verdict": "real"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", BAD_VERDICTS)
async def test_unusable_verdicts_are_not_evidence(investigate, raw):
    verdict, model, trace, _ = await investigate(THREE_ROUNDS, dict.fromkeys((OMNI, SUPER, GEMINI), say(raw)))
    assert (verdict["verdict"], verdict["confidence"], model) == ("inconclusive", 0.0, "none")
    assert trace["evidence_table"] == []


def _report(verdict):
    from app.reporting.report_service import build_report_json

    return build_report_json("r", verdict, {}, {}, 1.0, "m", False)


@pytest.mark.parametrize("raw", BAD_VERDICTS)
def test_final_report_never_passes_on_an_unknown_verdict(raw):
    report = _report({"verdict": raw, "confidence": 0.99})
    assert (report["verdict"], report["confidence"]) == ("inconclusive", 0.0)


def test_final_report_with_missing_verdict():
    report = _report({"confidence": 0.99})
    assert (report["verdict"], report["confidence"]) == ("inconclusive", 0.0)


@pytest.mark.parametrize("raw", ["REAL", "Fake", " Inconclusive "])
def test_final_report_normalises_case(raw):
    assert _report({"verdict": raw, "confidence": 0.8})["verdict"] == raw.strip().lower()


@pytest.mark.parametrize("confidence", ["high", None, 7, float("inf")])
def test_final_report_survives_bad_confidence(confidence):
    assert _report({"verdict": "fake", "confidence": confidence})["confidence"] == 0.0


def test_error_result_has_no_confidence():
    assert _report({"verdict": "error", "error": "x"})["confidence"] == 0.0


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", [[], "CONCLUDE", {"action": 5}, {"action": "conclude", "reasoning": None}])
async def test_malformed_supervisor_reply_does_not_crash(investigate, raw):
    verdict, *_ = await investigate([raw], {}, detector("inconclusive", 0.5))
    assert verdict["verdict"] == "inconclusive"


# ── Unvalidated forensic ranges (V4) ─────────────────────────────────

NORMAL = {"ela": {"mean_difference": 0.2}, "noise": {"noise_variance": 500}, "fft": {"high_freq_ratio": 0.01},
          "compression": {"estimated_quality": 90}}
EXTREME = {"ela": {"mean_difference": 9.9}, "noise": {"noise_variance": 99999}, "fft": {"high_freq_ratio": 0.99},
           "compression": {"estimated_quality": 5}}
INVALID = {"ela": {"mean_difference": "x"}, "noise": {"noise_variance": None}, "fft": {}, "exif": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("claimed", ["real", "fake"])
async def test_measurements_never_change_the_verdict_or_prompts(investigate, claimed):
    outcomes = [
        await investigate([ask(GEMINI), CONCLUDE], {GEMINI: say("real")}, detector(claimed, 0.78), forensic)
        for forensic in ({}, NORMAL, EXTREME, INVALID)
    ]
    assert all(o[0] == outcomes[0][0] for o in outcomes)
    assert all(o[3] == outcomes[0][3] for o in outcomes)
    assert all(len(o[2]["evidence_table"]) == 2 for o in outcomes)  # no shortcut past the second opinion


@pytest.mark.asyncio
async def test_full_prompt_contains_no_measurements_or_ranges(tmp_path, monkeypatch):
    from PIL import Image

    seen = {}

    async def capture(prompt, *args, **kwargs):
        seen["prompt"] = prompt
        return no_detector_verdict(), "none", False, {}

    monkeypatch.setattr(pipeline, "run_analysis_with_fallback", capture)
    path = tmp_path / "a.jpg"
    Image.effect_noise((200, 200), 90).convert("RGB").save(path)
    await pipeline.run_pipeline(str(path), path.read_bytes(), "image/jpeg", "a.jpg")
    from app.investigator.analysis_agent import PRIMARY_INSTRUCTION
    from app.reporting.report_agent import REPORT_INSTRUCTION
    from app.investigator.supervisor_agent import SUPERVISOR_INSTRUCTION

    text = seen["prompt"] + PRIMARY_INSTRUCTION + SUPERVISOR_INSTRUCTION
    for term in ("mean_difference", "MEAN DIFFERENCE", "ELA", "noise variance", "REFERENCE RANGE", "Reference range"):
        assert term not in text
    assert "authentic 0.05" not in REPORT_INSTRUCTION


# ── Detector unavailable ─────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("failed", [
    {"verdict": "error", "confidence": 0.0, "error": "quota"}, {}, {"verdict": "??", "confidence": 0.9}])
async def test_no_detector_response_has_zero_confidence(investigate, failed):
    verdict, model, *_ = await investigate([None], {}, failed)
    assert verdict["verdict"] == "inconclusive"
    assert verdict["confidence"] == 0.0


@pytest.mark.asyncio
async def test_unavailable_providers_give_zero_confidence_no_result(investigate):
    verdict, model, trace, _ = await investigate(THREE_ROUNDS, {})
    assert (verdict["verdict"], verdict["confidence"], model) == ("inconclusive", 0.0, "none")
    assert "No authenticity analysis" in verdict["evidence"]
    assert trace["converged"] is False


@pytest.mark.asyncio
async def test_detector_verdict_stands_when_no_second_opinion_is_available(investigate):
    verdict, *_ = await investigate([None], {}, detector("fake", 0.78))
    assert (verdict["verdict"], verdict["confidence"]) == ("fake", 0.78)


# ── Video frames (audit V11) ─────────────────────────────────────────


@pytest.fixture
def score_frames(monkeypatch):
    async def run(results):
        queue = iter(results)

        async def fake(*args, **kwargs):
            item = next(queue)
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(sightengine, "analyze_with_sightengine", fake)
        return await analyze_video_frames([b"f"] * len(results), "image/jpeg", 5)

    return run


FAILED = {"verdict": "error", "confidence": 0.0, "error": "quota"}


def frame(prob):
    return {"verdict": "real" if prob < 0.25 else "fake", "confidence": max(prob, 1 - prob), "raw_prob": prob}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError("down"), FAILED])
async def test_all_frames_failing_is_an_error_not_real(score_frames, failure):
    assert (await score_frames([failure] * 5))["verdict"] == "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("frames,expected", [
    ([frame(0.05)] * 5, "real"),
    ([frame(0.05)] * 4 + [FAILED], "inconclusive"),
    ([frame(0.05)] * 4 + [RuntimeError("down")], "inconclusive"),
    ([frame(0.95), FAILED, FAILED], "fake"),
])
async def test_missing_frames_never_support_real(score_frames, frames, expected):
    assert (await score_frames(frames))["verdict"] == expected


@pytest.mark.asyncio
async def test_detector_reply_without_a_score_is_an_error(monkeypatch, online):
    class Response:
        status = 200

        async def text(self):
            return '{"status": "success", "media": {"width": 1}}'

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(settings, "sightengine_api_user", "u")
    monkeypatch.setattr(settings, "sightengine_api_secret", "s")
    monkeypatch.setattr(sightengine.aiohttp.ClientSession, "post", lambda *a, **k: Response())
    result = await sightengine.analyze_with_sightengine(b"not an image")
    assert (result["verdict"], result["confidence"]) == ("error", 0.0)
    assert result["error"] == "Sightengine returned no score"


# ── Through the API ──────────────────────────────────────────────────


@pytest.mark.parametrize("raw,expected", [("FAKE", "fake"), ("REAL", "real"), ("genuine?", "inconclusive"), (None, "inconclusive")])
def test_api_returns_only_known_verdicts(monkeypatch, tmp_path, raw, expected):
    from fastapi.testclient import TestClient
    from PIL import Image

    from app.api import app

    async def stub(*args, **kwargs):
        return {"verdict": raw, "confidence": 0.9, "analysis_summary": "x"}, "m", False, {}

    monkeypatch.setattr(pipeline, "run_analysis_with_fallback", stub)
    path = tmp_path / "a.png"
    Image.new("RGB", (64, 64), "red").save(path)
    with TestClient(app) as client:
        body = client.post("/api/analyze", files={"file": ("a.png", path.read_bytes(), "image/png")}).json()
    assert body["verdict"] == expected
    assert body["confidence"] == (0.9 if expected in ("real", "fake") else 0.0)


def test_same_model_through_different_roles_is_one_source():
    assert evidence_source(OMNI) == evidence_source(SUPER) == pf.provider_of(settings.primary_model)
    assert evidence_source(GEMINI) != evidence_source(OMNI)
