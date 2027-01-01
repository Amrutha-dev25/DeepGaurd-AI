"""Helpers for the evidence table. The verdict itself is decided in app.core.verdict."""

from typing import Any

from app.core.config import settings
from app.core.verdict import DETECTOR, agreement
from app.investigator.supervisor_agent import InvestigationState
from app.llm.provider_factory import provider_of


def capability_to_model_name(capability_id: str | None) -> str:
    """Resolve a capability ID to a model name string."""
    if not capability_id:
        return "deterministic"
    cap_to_model = {
        "sightengine": "sightengine",
        "large_multimodal_reasoning": settings.primary_model,
        "lightweight_multimodal_verifier": settings.fallback1_model,
        "general_multimodal_verifier": settings.fallback2_model,
    }
    return cap_to_model.get(capability_id, "deterministic")


def evidence_source(capability_id: str) -> str:
    """Who really produced an opinion. Models from one provider are one source."""
    if capability_id == DETECTOR:
        return DETECTOR
    return provider_of(capability_to_model_name(capability_id)) or capability_id


def check_convergence(state: "InvestigationState") -> str | None:
    """Agreement summary given to the supervisor as context, or None if too early.

    Counts independent sources, not models. Inconclusive opinions are abstentions.
    """
    if len(state.evidence_table) < 2:
        return None
    status = agreement(state.evidence_table)
    return status if status in ("AGREE", "SPLIT") else "SINGLE_OPINION"


_SUPERVISOR_ACTIONS = ("CONCLUDE", "GET_SECOND_OPINION", "INCONCLUSIVE_STOP")


def clean_supervisor_decision(raw: Any) -> dict[str, Any] | None:
    """Validated supervisor decision, or None if it is unusable."""
    if not isinstance(raw, dict):
        return None
    action = str(raw.get("action", "")).strip().upper()
    if action not in _SUPERVISOR_ACTIONS:
        return None
    capability = raw.get("capability")
    return {
        "action": action,
        "capability": capability if isinstance(capability, str) else None,
        "reasoning": str(raw.get("reasoning") or ""),
    }


def build_investigation_trace(state: "InvestigationState") -> dict:
    """Build the trace dict returned in the API response."""
    return {
        "rounds_completed": state.rounds_completed,
        "providers_tried": list(state.providers_tried),
        "evidence_table": [
            {
                "round": e.get("round", 0),
                "capability": e.get("capability", "unknown"),
                "source": e.get("source", "unknown"),
                "verdict": e.get("verdict", "unknown"),
                "confidence": e.get("confidence", 0),
                "analysis_summary": e.get("analysis_summary", "")[:200] if e.get("analysis_summary") else "",
            }
            for e in state.evidence_table
        ],
        "reasoning_log": list(state.reasoning_log),
        "converged": state.converged,
    }


def no_detector_verdict() -> dict[str, Any]:
    """Honest result for offline/degraded mode: nothing judged authenticity.

    The project has no local deepfake detector, so without an external service
    only measurements, metadata and hashes can be reported.
    """
    message = (
        "No authenticity analysis was performed: no detection service returned a result. "
        "The measurements, metadata and hashes in this report were computed locally, "
        "but they do not show whether the media is real or fake."
    )
    return {
        "verdict": "inconclusive",
        "confidence": 0.0,
        "evidence": message,
        "analysis_summary": message,
        "key_indicators": [],
        "limitations": "This version has no local deepfake detector.",
        "recommendation": "Configure a detection service, allow it for this file, and run the analysis again.",
    }


def log_reasoning(state: InvestigationState, round_num: int, decision: str, detail: str) -> None:
    """Append a structured reasoning entry to the investigation log."""
    evidence_summary = ""
    if state.evidence_table:
        lines = []
        for e in state.evidence_table:
            cap = e.get("capability", "?")
            ver = e.get("verdict", "?")
            conf = e.get("confidence", 0)
            lines.append(f"  - {cap}: {ver} (conf={conf:.2f})")
        evidence_summary = "\n".join(lines)

    state.reasoning_log.append(
        f"Round {round_num}: {decision}\n"
        f"Evidence:\n{evidence_summary}\n"
        f"Reasoning: {detail}"
    )
