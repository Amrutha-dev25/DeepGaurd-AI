"""Router stage: classifies the upload, with a rule-based last resort."""

import logging
from typing import Any

from google.adk.agents import Agent

from app.core.config import settings
from app.llm.agent_runner import run_agent_safe
from app.llm.json_output import extract_json

logger = logging.getLogger(__name__)


def _deterministic_routing(mime_type: str, pipeline_type: str) -> dict[str, Any]:
    """Last-resort deterministic routing when all LLM providers fail."""
    is_image = mime_type.startswith("image/")
    return {
        "file_type": "image" if is_image else "video",
        "is_corrupt": False,
        "face_present": False,
        "faces": 0,
        "face_description": "unknown (deterministic routing)",
        "resolution": "unknown",
        "quality": "unknown",
        "needs_preprocessing": True,
        "pipeline": pipeline_type,
        "viable_for_analysis": True,
        "early_exit_reason": None,
    }


_ROUTER_REQUIRED_KEYS: set[str] = {"file_type"}


def _router_json_valid(parsed: dict[str, Any] | None) -> bool:
    """Check that parsed router JSON has the minimum required keys.

    Prevents accepting tool-call fragments or cut-off responses as
    valid routing decisions.
    """
    if parsed is None:
        return False
    return _ROUTER_REQUIRED_KEYS.issubset(parsed.keys())


async def run_router_with_fallback(
    router_prompt: str,
    router_agent: Agent,
    router_fb1: Agent,
    router_fb2: Agent,
    router_fb3: Agent,
    mime_type: str,
    pipeline_type: str,
) -> tuple[dict[str, Any], str, bool]:
    """Run Router Agent with Groq -> NVIDIA Omni -> Gemini -> Deterministic fallback."""
    logger.info("RUNNING: %s", __file__)
    logger.info("Function: run_router_with_fallback()")
    routing: dict[str, Any] = _deterministic_routing(mime_type, pipeline_type)
    model_used = "deterministic"
    fallback_used = False
    router_text = ""

    # Primary: Groq
    logger.info("Trying Router Primary: Groq (%s)", settings.router_model)
    try:
        router_text, ok = await run_agent_safe(
            router_agent, router_prompt, timeout=settings.request_timeout_seconds,
        )
        if ok and router_text.strip():
            parsed = extract_json(router_text)
            if _router_json_valid(parsed):
                routing = parsed
                model_used = settings.router_model
                logger.info("Router Primary succeeded: %s", routing)
                return routing, model_used, fallback_used
            logger.warning("Router Primary (Groq) returned invalid/missing keys: %s",
                           parsed.keys() if parsed else "None")
        logger.warning("Router Primary (Groq) FAILED")
    except Exception as exc:
        logger.warning("Router Primary (Groq) FAILED: %s", str(exc).split('\n')[0][:200])

    # Fallback 1: NVIDIA Omni
    logger.info("Trying Router Fallback 1: NVIDIA Omni (%s)", settings.router_fallback2_model)
    try:
        router_text, ok = await run_agent_safe(
            router_fb1, router_prompt, timeout=settings.request_timeout_seconds,
        )
        if ok and router_text.strip():
            parsed = extract_json(router_text)
            if _router_json_valid(parsed):
                routing = parsed
                model_used = settings.router_fallback2_model
                fallback_used = True
                logger.info("Router Fallback 1 (NVIDIA) succeeded: %s", routing)
                return routing, model_used, fallback_used
            logger.warning("Router Fallback 1 (NVIDIA) returned invalid/missing keys: %s",
                           parsed.keys() if parsed else "None")
        logger.warning("Router Fallback 1 (NVIDIA) FAILED")
    except Exception as exc:
        logger.warning("Router Fallback 1 (NVIDIA) FAILED: %s", str(exc).split('\n')[0][:200])

    # Fallback 2: Gemini
    if settings.enable_gemini_fallback and settings.google_api_key:
        logger.info("Trying Router Fallback 2: Gemini (%s)", settings.router_fallback1_model)
        try:
            router_text, ok = await run_agent_safe(
                router_fb3, router_prompt, timeout=settings.request_timeout_seconds,
            )
            if ok and router_text.strip():
                parsed = extract_json(router_text)
                if _router_json_valid(parsed):
                    routing = parsed
                    model_used = settings.router_fallback1_model
                    fallback_used = True
                    logger.info("Router Fallback 2 (Gemini) succeeded: %s", routing)
                    return routing, model_used, fallback_used
                logger.warning("Router Fallback 2 (Gemini) returned invalid/missing keys: %s",
                               parsed.keys() if parsed else "None")
            logger.warning("Router Fallback 2 (Gemini) FAILED")
        except Exception as exc:
            logger.warning("Router Fallback 2 (Gemini) FAILED: %s", str(exc).split('\n')[0][:200])
    else:
        logger.info("Router Fallback 2 (Gemini) skipped — not configured")

    # Fallback 3: Deterministic
    logger.info("Trying Router Fallback 3: Deterministic routing (last resort)")
    routing = _deterministic_routing(mime_type, pipeline_type)
    fallback_used = True
    logger.info("Router Fallback 3 succeeded: deterministic routing")
    return routing, "deterministic", fallback_used
