"""Creates the router, analysis and report agents with their fallbacks."""

import logging

from google.adk.agents import Agent

logger = logging.getLogger(__name__)


def build_pipeline_agents() -> tuple[
    Agent, Agent, Agent, Agent,
    Agent, Agent, Agent,
    Agent, Agent, Agent, Agent,
]:
    """Build all agents for Router, Analysis, and Report (each with fallbacks)."""
    logger.info("RUNNING: %s", __file__)
    logger.info("Function: build_pipeline_agents()")
    from app.investigator.router_agent import (
        create_router_agent,
        create_router_fallback1_agent,
        create_router_fallback2_agent,
        create_router_fallback3_agent,
    )
    from app.investigator.analysis_agent import (
        create_analysis_agent,
        create_fallback1_agent,
        create_gemini_fallback_agent,
    )
    from app.reporting.report_agent import (
        create_report_agent,
        create_report_fallback1_agent,
        create_report_fallback2_agent,
        create_report_fallback3_agent,
    )
    rtr = create_router_agent()
    rfb1 = create_router_fallback1_agent()
    rfb2 = create_router_fallback2_agent()
    rfb3 = create_router_fallback3_agent()
    ana = create_analysis_agent()
    afb1 = create_fallback1_agent()
    afb2 = create_gemini_fallback_agent()
    rep = create_report_agent()
    rpfb1 = create_report_fallback1_agent()
    rpfb2 = create_report_fallback2_agent()
    rpfb3 = create_report_fallback3_agent()
    logger.info("Router Primary: created")
    logger.info("Router FB1 (NVIDIA Omni): created")
    logger.info("Router FB2 (NVIDIA Super VL): created")
    logger.info("Router FB3 (Gemini): created")
    logger.info("Analysis Agent (NVIDIA Omni): created")
    logger.info("Analysis FB1 (NVIDIA Super VL): created")
    logger.info("Analysis FB2 (Gemini): created")
    logger.info("Report Primary: created")
    logger.info("Report FB1 (NVIDIA Omni): created")
    logger.info("Report FB2 (NVIDIA Super VL): created")
    logger.info("Report FB3 (Gemini): created")
    return (rtr, rfb1, rfb2, rfb3, ana, afb1, afb2, rep, rpfb1, rpfb2, rpfb3)
