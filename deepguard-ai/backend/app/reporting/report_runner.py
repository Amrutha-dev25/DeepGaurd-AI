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
    logger.info("RUNNING: %s", __file__)
    logger.info("Function: run_report_with_fallback()")
    report_text = ""
    report_model = "none"
    report_degraded = False

    # Primary: Groq
    logger.info("Trying Report Primary: Groq (%s)", settings.report_model)
    try:
        report_text, ok = await run_agent_safe(
            report_agent, report_prompt, timeout=settings.request_timeout_seconds,
        )
        if ok and report_text.strip():
            report_model = settings.report_model
            logger.info("Report Primary succeeded: %d chars", len(report_text))
            return report_text, report_model, report_degraded
        logger.warning("Report Primary (Groq) FAILED")
    except Exception as exc:
        logger.warning("Report Primary (Groq) FAILED: %s", str(exc).split('\n')[0][:200])

    # Fallback 1: NVIDIA Omni
    logger.info("Trying Report Fallback 1: NVIDIA Omni (%s)", settings.report_fallback2_model)
    try:
        report_text, ok = await run_agent_safe(
            report_fb1, report_prompt, timeout=settings.request_timeout_seconds,
        )
        if ok and report_text.strip():
            report_model = settings.report_fallback2_model
            report_degraded = True
            logger.info("Report Fallback 1 (NVIDIA) succeeded: %d chars", len(report_text))
            return report_text, report_model, report_degraded
        logger.warning("Report Fallback 1 (NVIDIA) FAILED")
    except Exception as exc:
        logger.warning("Report Fallback 1 (NVIDIA) FAILED: %s", str(exc).split('\n')[0][:200])

    # Fallback 2: Gemini
    if settings.enable_gemini_fallback and settings.google_api_key:
        logger.info("Trying Report Fallback 2: Gemini (%s)", settings.report_fallback1_model)
        try:
            report_text, ok = await run_agent_safe(
                report_fb3, report_prompt, timeout=settings.request_timeout_seconds,
            )
            if ok and report_text.strip():
                report_model = settings.report_fallback1_model
                report_degraded = True
                logger.info("Report Fallback 2 (Gemini) succeeded: %d chars", len(report_text))
                return report_text, report_model, report_degraded
            logger.warning("Report Fallback 2 (Gemini) FAILED")
        except Exception as exc:
            logger.warning("Report Fallback 2 (Gemini) FAILED: %s", str(exc).split('\n')[0][:200])
    else:
        logger.info("Report Fallback 2 (Gemini) skipped — not configured")

    # Fallback 3: Deterministic report
    logger.info("Trying Report Fallback 3: Deterministic (last resort)")
    from app.reporting.report_agent import generate_deterministic_report
    report_text = generate_deterministic_report(verdict, forensic_context, model_used, fallback_used)
    report_model = "deterministic"
    report_degraded = True
    logger.info("Report Fallback 3 succeeded: deterministic report (%d chars)", len(report_text))
    return report_text, report_model, report_degraded
