"""Report stage: tries each report model, then the template."""

import logging
from typing import Any

from google.adk.agents import Agent

from app.core.config import settings
from app.llm.agent_runner import run_agent_safe

logger = logging.getLogger(__name__)


async def run_report_with_fallback(
    report_prompt: str,
    report_agent: Agent,
    report_fb1: Agent,
    report_fb2: Agent,
    report_fb3: Agent,
    verdict: dict[str, Any],
    forensic_context: dict[str, Any],
    model_used: str,
    fallback_used: bool,
) -> tuple[str, str, bool]:
    """Run Report Agent with Groq -> NVIDIA Omni -> Gemini -> Deterministic fallback.

    Returns (report_text, report_model, report_degraded).
    """
    report_text = ""
    report_model = "none"
    report_degraded = False

    # Primary: Groq
    try:
        report_text, ok = await run_agent_safe(
            report_agent, report_prompt, timeout=settings.request_timeout_seconds,
        )
        if ok and report_text.strip():
            report_model = settings.report_model
            return report_text, report_model, report_degraded
        logger.warning("provider_gave_nothing", extra={"stage": "report", "service": "groq"})
    except Exception as exc:
        logger.warning("provider_failed", extra={"stage": "report", "service": "groq", "error": type(exc).__name__})

    # Fallback 1: NVIDIA Omni
    try:
        report_text, ok = await run_agent_safe(
            report_fb1, report_prompt, timeout=settings.request_timeout_seconds,
        )
        if ok and report_text.strip():
            report_model = settings.report_fallback2_model
            report_degraded = True
            return report_text, report_model, report_degraded
        logger.warning("provider_gave_nothing", extra={"stage": "report", "service": "nvidia"})
    except Exception as exc:
        logger.warning("provider_failed", extra={"stage": "report", "service": "nvidia", "error": type(exc).__name__})

    # Fallback 2: Gemini
    if settings.enable_gemini_fallback and settings.google_api_key:
        try:
            report_text, ok = await run_agent_safe(
                report_fb3, report_prompt, timeout=settings.request_timeout_seconds,
            )
            if ok and report_text.strip():
                report_model = settings.report_fallback1_model
                report_degraded = True
                return report_text, report_model, report_degraded
            logger.warning("provider_gave_nothing", extra={"stage": "report", "service": "gemini"})
        except Exception as exc:
            logger.warning("provider_failed", extra={"stage": "report", "service": "gemini", "error": type(exc).__name__})

    # Fallback 3: Deterministic report
    from app.reporting.report_agent import generate_deterministic_report
    report_text = generate_deterministic_report(verdict, forensic_context, model_used, fallback_used)
    report_model = "deterministic"
    report_degraded = True
    return report_text, report_model, report_degraded
