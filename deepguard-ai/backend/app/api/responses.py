"""Shapes the pipeline result into the public /api/analyze response."""

from typing import Any


def build_analysis_response(result: dict[str, Any]) -> dict[str, Any]:
    report_json = result.get("report_json", {})
    fc = result.get("forensic_context", {})

    response = {
        "ela": {
            "summary": fc.get("ela", {}).get("evidence", ""),
            "diff_bbox": fc.get("ela", {}).get("diff_bbox"),
            "mean_difference": fc.get("ela", {}).get("mean_difference"),
        },
        "exif": {
            "summary": fc.get("exif", {}).get("evidence", ""),
            "exif": fc.get("exif", {}).get("tags", {}),
            "editing_software": fc.get("exif", {}).get("editing_software", []),
            "ai_generation_tools": fc.get("exif", {}).get("ai_generation_tools", []),
        },
        "hash": {
            "sha256": fc.get("hash", {}).get("sha256", ""),
            "phash": fc.get("hash", {}).get("phash", ""),
        },
        "noise": {
            "noise_variance": fc.get("noise", {}).get("noise_variance"),
            "evidence": fc.get("noise", {}).get("evidence", ""),
        },
        "compression": {
            "estimated_quality": fc.get("compression", {}).get("estimated_quality"),
            "evidence": fc.get("compression", {}).get("evidence", ""),
        },
        "fft": {
            "high_freq_ratio": fc.get("fft", {}).get("high_freq_ratio"),
            "evidence": fc.get("fft", {}).get("evidence", ""),
        },
        "temporal": {
            "frame_count": fc.get("frames", {}).get("frame_count", 0),
            "motion_score": fc.get("frames", {}).get("motion_score"),
            "evidence": fc.get("frames", {}).get("evidence", ""),
        },
        "verdict": report_json.get("verdict", "inconclusive"),
        "confidence": report_json.get("confidence", 0),
        "confidence_percent": report_json.get("confidence_percent", 0),
        "recommendations": report_json.get("recommendations", []),
        "explanation": report_json.get("evidence", ""),
        "key_indicators": report_json.get("key_indicators", []),
        "analysis_summary": report_json.get("analysis_summary", ""),
        "visual_observations": report_json.get("visual_observations", []),
        "forensic_observations": report_json.get("forensic_observations", []),
        "frame_analysis": report_json.get("frame_analysis"),
        "raw_prob": report_json.get("raw_prob"),
        "supporting_evidence": report_json.get("supporting_evidence", []),
        "conflicting_evidence": report_json.get("conflicting_evidence", []),
        "limitations": report_json.get("limitations", ""),
        "diagnostic_images": result.get("diagnostic_images", {}),
        "anomaly_regions": result.get("anomaly_regions", []),
        "pipeline": {
            "routing": result.get("routing", {}),
            "model_used": report_json.get("model_used", "unknown"),
            "pipeline_time_seconds": report_json.get("pipeline_time_seconds", 0),
            "fallback_triggered": report_json.get("fallback_triggered", False),
            "degraded": result.get("degraded", False),
            "mode": result.get("runtime", {}).get("mode", "unknown"),
            "detection_available": result.get("runtime", {}).get("detection_available", False),
        },
        "agent_logs": result.get("agent_logs", []),
        "request_id": result.get("request_id", ""),
    }

    if result.get("report_text"):
        response["report_text"] = result["report_text"]
    if result.get("report_markdown"):
        response["report_markdown"] = result["report_markdown"]

    return response
