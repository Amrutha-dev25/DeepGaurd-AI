"""Verdict rules: the only place where opinions become a final verdict.

No network, no language model. Three rules hold everywhere:

1. Anything that is not a recognised verdict is never "real".
2. Confidence comes from the detector's own score. A language model's stated
   confidence is kept in the trace but never becomes the result.
3. Models from the same provider count as one source.
"""

import math
from typing import Any

VERDICTS = ("real", "fake", "inconclusive")
DETECTOR = "sightengine"

# Shown when there is no measured confidence. It is a placeholder, not a probability.
UNMEASURED_CONFIDENCE = 0.5


def normalize_verdict(value: Any) -> str | None:
    """Return "real", "fake", "inconclusive" or "error"; None if unrecognised."""
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    return value if value in (*VERDICTS, "error") else None


def normalize_confidence(value: Any) -> float | None:
    """Return a number from 0 to 1, or None. Out-of-range values are not guessed at."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and 0.0 <= number <= 1.0 else None


def sanitize_result(result: dict[str, Any]) -> dict[str, Any]:
    """Last check before a result leaves the backend."""
    clean = dict(result)
    verdict = normalize_verdict(result.get("verdict"))
    confidence = normalize_confidence(result.get("confidence"))
    if verdict is None:
        verdict, confidence = "inconclusive", 0.0
        clean["limitations"] = "The analysis returned a missing or unrecognised verdict, so it was not used."
    elif verdict == "error" or confidence is None:
        confidence = 0.0
    clean["verdict"], clean["confidence"] = verdict, confidence
    return clean


def parse_opinion(parsed: Any) -> dict[str, Any] | None:
    """Turn a language model's JSON into an opinion, or None if it gave no valid verdict."""
    if not isinstance(parsed, dict):
        return None
    verdict = normalize_verdict(parsed.get("verdict"))
    if verdict not in VERDICTS:
        return None
    conflicts = parsed.get("conflicting_evidence")
    return {
        "verdict": verdict,
        "confidence": normalize_confidence(parsed.get("confidence")) or 0.0,
        "analysis_summary": str(parsed.get("analysis_summary") or ""),
        "conflicting_evidence": [str(c) for c in conflicts] if isinstance(conflicts, list) else [],
    }


def _directional(opinions: list[dict]) -> list[dict]:
    return [o for o in opinions if o.get("verdict") in ("real", "fake")]


def _sources(opinions: list[dict]) -> set[str]:
    return {o.get("source") or o.get("capability", "unknown") for o in opinions}


def agreement(opinions: list[dict]) -> str:
    """NONE, SPLIT, SINGLE_SOURCE or AGREE. Inconclusive opinions are abstentions."""
    voting = _directional(opinions)
    if not voting:
        return "NONE"
    if len({o["verdict"] for o in voting}) > 1:
        return "SPLIT"
    return "AGREE" if len(_sources(voting)) > 1 else "SINGLE_SOURCE"


def needs_another_source(opinions: list[dict]) -> bool:
    """True when the only support for a verdict is one language model provider."""
    return agreement(opinions) == "SINGLE_SOURCE" and DETECTOR not in _sources(_directional(opinions))


def decide_verdict(
    opinions: list[dict],
    detector_result: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Combine opinions into a final verdict. None means there was nothing to combine."""
    if not opinions:
        return None
    lines = [f"{o.get('capability', 'unknown')}: {o.get('verdict')}" for o in opinions]
    status = agreement(opinions)
    voting = _directional(opinions)

    if status == "SPLIT":
        reason = "The sources disagree: at least one says real and at least one says fake."
        return _inconclusive(reason, conflicting=lines)
    if status == "NONE":
        if detector_result is not None and len(opinions) == 1:
            return dict(detector_result)
        return _inconclusive("No source could tell whether the media is real or fake.", supporting=lines)
    if DETECTOR in _sources(voting) and detector_result is not None:
        # The detector's own verdict and score. Agreement does not raise the score.
        return dict(detector_result)
    if status == "SINGLE_SOURCE":
        reason = (
            f"Only one independent source gave an opinion ({voting[0]['verdict']}). "
            "Models from the same provider count as one source, and one language model "
            "opinion is not enough for a verdict."
        )
        return _inconclusive(reason, supporting=lines)

    verdict = voting[0]["verdict"]
    reason = f"{len(_sources(voting))} independent sources agree: {verdict}."
    details = " ".join(o["analysis_summary"] for o in voting if o.get("analysis_summary"))
    return {
        "verdict": verdict,
        "confidence": UNMEASURED_CONFIDENCE,
        "evidence": reason,
        "analysis_summary": f"{reason} {details}".strip(),
        "supporting_evidence": lines,
        "key_indicators": lines,
        "conflicting_evidence": [c for o in voting for c in o.get("conflicting_evidence", [])],
        "limitations": (
            "This verdict comes from general vision-language models, not a deepfake detector. "
            "They give no measured confidence, so 50% is a placeholder."
        ),
        "recommendation": "Manual review recommended.",
    }


def _inconclusive(
    reason: str, supporting: list[str] | None = None, conflicting: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "verdict": "inconclusive",
        "confidence": UNMEASURED_CONFIDENCE,
        "evidence": reason,
        "analysis_summary": reason,
        "supporting_evidence": supporting or [],
        "conflicting_evidence": conflicting or [],
        "key_indicators": conflicting or supporting or [],
        "recommendation": "Manual review recommended.",
    }
