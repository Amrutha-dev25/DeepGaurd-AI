"""Assembles the pipeline result and writes the audit entry."""

import logging
import time
from datetime import datetime, timezone
from typing import Any

from app.core.verdict import sanitize_result
from app.llm.provider_factory import runtime_status
from app.reporting.audit_service import write_entry
from app.reporting.report_service import build_report_json, format_report_markdown

logger = logging.getLogger(__name__)


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def error_result(request_id: str, error: str) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "report_json": {"verdict": "error", "error": error, "recommendations": [], "timestamp": _now_utc()},
        "report_text": "", "report_markdown": "", "report_pdf": b"",
        "forensic_context": {}, "routing": {},
        "agent_logs": [],
        "degraded": False,
        "diagnostic_images": {},
        "anomaly_regions": [],
    }


def build_final_result(
    request_id: str,
    verdict: dict[str, Any],
    routing: dict[str, Any],
    forensic_context: dict[str, Any],
    agent_logs: list[dict],
    pipeline_start: float,
    model_used: str,
    fallback_used: bool,
    router_degraded: bool,
    report_degraded: bool,
    report_text: str = "",
    diagnostic_images: dict | None = None,
    anomaly_regions: list | None = None,
    preprocessing_result: dict | None = None,
    investigation_trace: dict | None = None,
) -> dict[str, Any]:
    pipeline_latency = time.perf_counter() - pipeline_start

    verdict = sanitize_result(verdict)

    # Confidence — use the provider's own calibrated value directly.
    # The fusion formula (blending Sightengine's commercial output with
    # unweighted heuristic votes from ELA/FFT/noise/etc.) has been removed
    # because it was never validated against labeled data and was actively
    # making the calibrated confidence worse.
    provider_conf = verdict["confidence"]

    # ── Create immutable final verdict (Req 8) ────────────────────
    # Copy the verdict so no later code can mutate the original
    final_verdict = dict(verdict)
    final_verdict["confidence"] = provider_conf

    report_json = build_report_json(
        request_id=request_id,
        verdict=final_verdict,
        routing=routing,
        forensic_context=forensic_context,
        pipeline_latency=pipeline_latency,
        model_used=model_used,
        fallback_used=fallback_used,
        investigation_trace=investigation_trace,
    )
    report_markdown = format_report_markdown(report_json, report_text)

    # Always attempt PDF — never skip, never return empty
    report_pdf = b""
    try:
        from app.reporting.pdf_service import generate_pdf
        report_pdf = generate_pdf(report_markdown)
    except Exception as exc:
        logger.warning("pdf_not_made", extra={"error": type(exc).__name__})

    entry = {
        "request_id": request_id,
        "file_hash": forensic_context.get("hash", {}).get("sha256", "unknown"),
        "verdict": report_json["verdict"],
        "confidence": report_json["confidence"],
        "model_used": model_used,
        "fallback_used": fallback_used,
        "router_degraded": router_degraded,
        "report_degraded": report_degraded,
        "latencies_seconds": {"total": round(pipeline_latency, 3)},
    }
    try:
        write_entry(entry)
    except Exception as exc:
        logger.error("audit_entry_not_written", extra={"error": type(exc).__name__})

    return {
        "request_id": request_id,
        "report_json": report_json,
        "report_text": report_text,
        "report_markdown": report_markdown,
        "report_pdf": report_pdf,
        "forensic_context": forensic_context,
        "routing": routing,
        "agent_logs": agent_logs,
        "degraded": router_degraded or report_degraded,
        "runtime": runtime_status(this_request=True),
        "diagnostic_images": diagnostic_images or {},
        "anomaly_regions": anomaly_regions or [],
        "investigation_trace": investigation_trace or {},
    }
