"""Router Agent — classifies media, delegates to Analysis Agent via transfer tool.

Uses fallback chain: Groq -> Gemini -> NVIDIA -> Deterministic.
NEVER predicts fake/real — only classifies and routes.
"""

import logging
from typing import Any

from google.adk.agents import Agent
from google.adk.tools import FunctionTool

from app.forensics.faces import detect_faces as count_faces
from app.llm.provider_factory import (
    get_router_fallback1_model,
    get_router_fallback2_model,
    get_router_fallback3_model,
    get_router_model,
)
from app.media.references import resolve_media
from app.media.validation import validate_upload as check_upload

logger = logging.getLogger(__name__)

_UNKNOWN_MEDIA = "Unknown media ID."


# The model chooses the argument, so these take an identifier and never a path.
def validate_upload(media_id: str) -> dict[str, Any]:
    """Check that the uploaded file is readable and complete.

    Args:
        media_id: The media ID given in the request.
    """
    path = resolve_media(media_id)
    return check_upload(path) if path else {"valid": False, "error": _UNKNOWN_MEDIA}


def detect_faces(media_id: str) -> dict[str, Any]:
    """Count the faces in the uploaded file.

    Args:
        media_id: The media ID given in the request.
    """
    path = resolve_media(media_id)
    if not path:
        return {"error": _UNKNOWN_MEDIA}
    try:
        return count_faces(path)
    except Exception as exc:
        logger.warning("check_failed", extra={"check": "faces", "error": type(exc).__name__})
        return {"error": "Faces could not be counted for this file."}


router_tools = [
    FunctionTool(func=validate_upload),
    FunctionTool(func=detect_faces),
]

ROUTER_INSTRUCTION = """PRIMARY OBJECTIVE

Maximize forensic correctness.

Never sacrifice correctness for autonomy, speed, confidence, completeness, elegance, or consistency.

An incorrect classification means the wrong analysis pipeline is used — this causes missed forgeries.

---

MISSION

Classify the media file so it reaches the correct forensic pipeline.

You are NOT a forensic investigator. You do NOT determine authenticity.

Your role ends once the file is classified and routed.

---

RESPONSIBILITIES

1. Identify the file type (image, video, audio, document, unknown).
2. Detect file corruption.
3. Detect faces in images (count only — no expression, identity, or demographics).
4. Assess basic quality indicators.
5. Determine which analysis pipeline to route to.

---

FORBIDDEN

- Never determine if media is real or fake. Zero authenticity judgment.
- Never output verdict, confidence, or manipulation assessment.
- Never act as a forensic investigator.
- Never describe image content in detail.
- Never express doubt or certainty about forensic findings.

---

DECISION CRITERIA

- File type determines the pipeline. Misclassification is the worst error.
- A corrupt file must still report whatever metadata is available.
- Face count is metadata only — never use it to infer authenticity.
- If you cannot determine a field, return null. Never guess.

---

OUTPUT CONTRACT

Output ONLY valid JSON with these exact fields. No extra text, no markdown, no code fences.

{
  "file_type": "image" | "video" | "audio" | "document" | "unknown",
  "format": "jpg" | "png" | "mp4" | etc.,
  "is_corrupt": true | false,
  "corruption_details": "Description if corrupt, null if not",
  "width": null | integer,
  "height": null | integer,
  "duration_seconds": null | float,
  "face_present": true | false | null,
  "face_count": 0 | integer | null,
  "quality_assessment": "good" | "fair" | "poor",
  "quality_details": "Brief explanation"
}
"""


def create_router_agent() -> Agent:
    """Router Primary: Groq via LiteLlm."""
    model = get_router_model()
    return Agent(
        name="router_agent",
        model=model,
        instruction=ROUTER_INSTRUCTION,
        tools=list(router_tools),
    )


def create_router_fallback1_agent() -> Agent:
    """Router Fallback 2: NVIDIA via LiteLlm."""
    model = get_router_fallback1_model()
    return Agent(
        name="router_agent",
        model=model,
        instruction=ROUTER_INSTRUCTION,
        tools=list(router_tools),
    )


def create_router_fallback2_agent() -> Agent:
    """Router extra (NVIDIA Super VL) — retained for Analysis compatibility."""
    model = get_router_fallback2_model()
    return Agent(
        name="router_agent",
        model=model,
        instruction=ROUTER_INSTRUCTION,
        tools=list(router_tools),
    )


def create_router_fallback3_agent() -> Agent:
    """Router Fallback 1: Gemini (native ADK)."""
    model = get_router_fallback3_model()
    return Agent(
        name="router_agent",
        model=model,
        instruction=ROUTER_INSTRUCTION,
        tools=list(router_tools),
    )
