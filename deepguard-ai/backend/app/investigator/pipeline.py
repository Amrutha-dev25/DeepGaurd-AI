"""The full case: checks, measurements, router, analysis, report, result.

Each agent stage runs in its own session with its own fallbacks, so one
provider failing cannot stop the pipeline.
"""

import json
import logging
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.core.consent import ExternalService, permit
from app.core.verdict import sanitize_result
from app.forensics.collector import collect_forensic_context
from app.forensics.image_pipeline import run_image_pipeline
from app.forensics.trace_output import log_forensic_summary, print_forensic_features
from app.forensics.video_pipeline import run_video_pipeline
from app.investigator.agent_set import build_pipeline_agents
from app.investigator.analysis import run_analysis_with_fallback
from app.investigator.prompts import (
    build_analysis_prompt,
    build_report_prompt,
    build_router_prompt,
)
from app.investigator.routing import run_router_with_fallback
from app.media.frames import extract_key_frames
from app.media.injection import security_checkpoint
from app.media.references import media_reference
from app.media.validation import validate_file
from app.reporting.report_runner import run_report_with_fallback
from app.reporting.result import build_final_result, error_result

logger = logging.getLogger(__name__)


def _new_request_id() -> str:
    return uuid4().hex[:16]


async def run_pipeline(
    file_path: str,
    file_bytes: bytes,
    mime_type: str,
    filename: str,
    external_services: frozenset[ExternalService] = frozenset(),
) -> dict[str, Any]:
    """Analyse one file. Only `external_services` may receive anything about it."""
    with permit(external_services):
        return await _run_pipeline(file_path, file_bytes, mime_type, filename)


async def _run_pipeline(
    file_path: str,
    file_bytes: bytes,
    mime_type: str,
    filename: str,
) -> dict[str, Any]:
    logger.info("RUNNING: %s", __file__)
    logger.info("Function: run_pipeline()")
    request_id = _new_request_id()
    pipeline_start = time.perf_counter()
    agent_logs: list[dict] = []
    router_degraded = False
    report_degraded = False

    if not Path(file_path).exists():
        return error_result(request_id, "File does not exist.")

    # ═══════════════════════════════════════════════════════════════
    # Deterministic Stages (no ADK agents)
    # ═══════════════════════════════════════════════════════════════

    stage_start = time.perf_counter()
    validation = validate_file(file_bytes, filename, mime_type, file_path)
    if not validation.valid:
        return error_result(request_id, validation.error or "File validation failed")
    agent_logs.append({
        "agent": "security_layer", "valid": True,
        "latency_seconds": round(time.perf_counter() - stage_start, 3),
    })

    stage_start = time.perf_counter()
    pipeline_type = "image_pipeline"
    preprocessing_result: dict[str, Any] = {"status": "skipped"}
    try:
        if mime_type.startswith("video/"):
            pipeline_type = "video_pipeline"
            preprocessing_result = run_video_pipeline(file_path)
        else:
            preprocessing_result = run_image_pipeline(file_path)
    except Exception as exc:
        preprocessing_result = {"status": "error", "error": str(exc)}
    agent_logs.append({
        "agent": "preprocessing", "pipeline": pipeline_type,
        "status": preprocessing_result.get("status"),
        "latency_seconds": round(time.perf_counter() - stage_start, 3),
    })

    stage_start = time.perf_counter()
    forensic_context = collect_forensic_context(file_path)
    secured_context = security_checkpoint(forensic_context)["secured_context"]
    agent_logs.append({
        "agent": "forensic_tools", "tool_count": len(forensic_context),
        "latency_seconds": round(time.perf_counter() - stage_start, 3),
    })

    # Log forensic summary
    log_forensic_summary(secured_context, preprocessing_result)

    print_forensic_features(secured_context, preprocessing_result)

    # Diagnostic images and anomaly regions from preprocessing
    diagnostic_images = preprocessing_result.get("diagnostic_images", {})
    anomaly_regions = preprocessing_result.get("anomaly_regions", [])

    # Video frame extraction
    image_for_analysis: bytes | None = file_bytes
    analysis_frames: list[bytes] | None = None
    analysis_mime = mime_type
    ext = Path(file_path).suffix.lower()
    if ext in {".mp4", ".webm", ".mov", ".avi"}:
        frames = extract_key_frames(file_path, num_frames=5)
        if frames:
            image_for_analysis = frames[0]   # first frame for LLM fallbacks
            analysis_frames = frames          # all frames for Sightengine multi-frame
            analysis_mime = "image/jpeg"

    # ═══════════════════════════════════════════════════════════════
    # ADK Agent Chain — Each stage in its OWN isolated session
    # ═══════════════════════════════════════════════════════════════

    (router_agent, router_fb1, router_fb2, router_fb3,
     analysis_agent, analysis_fb1, analysis_fb2,
     report_agent, report_fb1, report_fb2, report_fb3) = build_pipeline_agents()

    # ── Stage: Router Agent (with fallback chain) ────────────────
    stage_start = time.perf_counter()
    with media_reference(file_path) as media_id:
        router_prompt = build_router_prompt(media_id, mime_type, len(file_bytes))
        routing, router_model_used, router_fb = await run_router_with_fallback(
            router_prompt, router_agent, router_fb1, router_fb2, router_fb3,
            mime_type, pipeline_type,
        )

    # === STAGE 1: ROUTER RESULT ===
    print(f"\n{'='*60}")
    print("STAGE 1 — ROUTER RESULT")
    print(f"{'='*60}")
    print(f"Model used: {router_model_used}")
    print(f"Fallback: {router_fb}")
    print(f"Router JSON:\n{json.dumps(routing, indent=2)}")
    print(f"{'='*60}\n")

    router_latency = time.perf_counter() - stage_start
    router_degraded = router_fb or (router_model_used == "deterministic")
    agent_logs.append({
        "agent": "router_agent",
        "model_used": router_model_used,
        "latency_seconds": round(router_latency, 3),
        "routing": routing,
        "degraded": router_degraded,
    })
    logger.info("=== PIPELINE: Router stage complete ===")
    logger.info("  model=%s degraded=%s viable=%s",
                router_model_used, router_degraded, routing.get("viable_for_analysis"))

    if not routing.get("viable_for_analysis", True):
        return build_final_result(
            request_id=request_id, verdict={"verdict": "error",
                "error": routing.get("early_exit_reason", "Not viable")},
            routing=routing, forensic_context=secured_context,
            agent_logs=agent_logs, pipeline_start=pipeline_start,
            model_used=router_model_used, fallback_used=router_fb,
            router_degraded=router_degraded, report_degraded=False,
            diagnostic_images=diagnostic_images,
            anomaly_regions=anomaly_regions,
            preprocessing_result=preprocessing_result,
            report_text="",
        )

    # ── Stage: Analysis Agent (with fallback chain) ──────────────
    _file_type = routing.get("file_type", "image")
    stage_start = time.perf_counter()
    analysis_prompt = build_analysis_prompt(routing, secured_context, preprocessing_result)
    # === STAGE 3: ANALYSIS PROMPT (fully rendered) ===
    print(f"\n{'='*60}")
    print("STAGE 3 — ANALYSIS PROMPT (fully rendered)")
    print(f"{'='*60}")
    print(analysis_prompt)
    print(f"{'='*60}\n")

    verdict, model_used, fallback_used, investigation_trace = await run_analysis_with_fallback(
        analysis_prompt, image_for_analysis, analysis_mime,
        analysis_agent, analysis_fb1, analysis_fb2,
        analysis_frames=analysis_frames,
        forensic_context=secured_context,
        file_type=_file_type,
    )
    verdict = sanitize_result(verdict)

    analysis_latency = time.perf_counter() - stage_start
    agent_logs.append({
        "agent": "analysis_agent",
        "model_used": model_used,
        "fallback_used": fallback_used,
        "verdict": verdict.get("verdict", "inconclusive"),
        "latency_seconds": round(analysis_latency, 3),
    })
    logger.info("=== PIPELINE: Analysis stage complete ===")
    logger.info("  incoming verdict=%s confidence=%.4f model=%s fallback=%s",
                verdict.get("verdict", "?"), verdict.get("confidence", 0),
                model_used, fallback_used)

    # ── Stage: Report Agent (with fallback chain) ───────────────
    stage_start = time.perf_counter()
    report_prompt = build_report_prompt(
        verdict, secured_context, routing, model_used, fallback_used,
    )
    report_text, report_model_used, report_degraded = await run_report_with_fallback(
        report_prompt, report_agent, report_fb1, report_fb2, report_fb3,
        verdict, secured_context, model_used, fallback_used,
    )

    report_latency = time.perf_counter() - stage_start
    agent_logs.append({
        "agent": "report_agent",
        "model_used": report_model_used,
        "latency_seconds": round(report_latency, 3),
        "degraded": report_degraded,
    })
    logger.info("=== PIPELINE: Report stage complete ===")
    logger.info("  model=%s degraded=%s", report_model_used, report_degraded)

    # ═══════════════════════════════════════════════════════════════
    # Output Assembly
    # ═══════════════════════════════════════════════════════════════
    logger.info("=== PIPELINE: Entering output assembly ===")
    logger.info("  incoming verdict=%s confidence=%.4f",
                verdict.get("verdict", "?"), verdict.get("confidence", 0))
    return build_final_result(
        request_id=request_id,
        verdict=verdict,
        routing=routing,
        forensic_context=secured_context,
        agent_logs=agent_logs,
        pipeline_start=pipeline_start,
        model_used=model_used,
        fallback_used=fallback_used,
        router_degraded=router_degraded,
        report_degraded=report_degraded,
        report_text=report_text,
        diagnostic_images=diagnostic_images,
        anomaly_regions=anomaly_regions,
        preprocessing_result=preprocessing_result,
        investigation_trace=investigation_trace,
    )
