"""Scores several video frames with Sightengine and combines them, worst first."""

import asyncio
import logging
from typing import Any

from app.detectors.sightengine import FAKE_THRESHOLD, REAL_THRESHOLD

logger = logging.getLogger(__name__)


async def analyze_video_frames(
    frames: list[bytes],
    mime_type: str,
    timeout: int,
) -> dict[str, Any]:
    """Analyze multiple video frames via Sightengine and aggregate worst-first.

    Sends all frames concurrently, then aggregates using the highest raw AI
    probability across all frames.  If any frame is confidently fake, the
    entire video is treated as fake — a single manipulated frame is enough.
    """
    from app.detectors.sightengine import analyze_with_sightengine

    tasks = [analyze_with_sightengine(f, mime_type, timeout) for f in frames]
    raw_results = await asyncio.gather(*tasks, return_exceptions=True)

    frame_details: list[dict] = []
    max_raw_prob = 0.0
    worst_frame_idx = -1
    scored = 0

    for i, (frame_bytes, result) in enumerate(zip(frames, raw_results)):
        if isinstance(result, Exception):
            logger.warning("Sightengine frame %d/%d failed: %s", i + 1, len(frames), result)
            frame_details.append({
                "frame_index": i,
                "verdict": "error",
                "confidence": 0.0,
                "raw_prob": None,
                "summary": f"Error: {result}",
            })
            continue
        if result.get("verdict") == "error" or result.get("raw_prob") is None:
            frame_details.append({
                "frame_index": i,
                "verdict": "error",
                "confidence": 0.0,
                "raw_prob": None,
                "summary": f"Error: {result.get('error', 'no score returned')}",
            })
            continue
        scored += 1
        raw_prob = result["raw_prob"]
        frame_details.append({
            "frame_index": i,
            "verdict": result.get("verdict", "error"),
            "confidence": result.get("confidence", 0.0),
            "raw_prob": raw_prob,
            "summary": result.get("analysis_summary", ""),
        })
        logger.info("Sightengine frame %d/%d: verdict=%s conf=%.4f raw_prob=%.4f",
                     i + 1, len(frames),
                     result.get("verdict", "?"), result.get("confidence", 0), raw_prob)
        if raw_prob > max_raw_prob:
            max_raw_prob = raw_prob
            worst_frame_idx = i

    if scored == 0:
        return {"verdict": "error", "confidence": 0.0, "error": "No video frame could be scored"}

    # Worst-first decision logic. A failed frame might be the fake one, so
    # "real" needs a score for every frame.
    if max_raw_prob >= FAKE_THRESHOLD:
        verdict = "fake"
        confidence = max_raw_prob
    elif max_raw_prob <= REAL_THRESHOLD and scored == len(frames):
        verdict = "real"
        confidence = 1.0 - max_raw_prob
    else:
        verdict = "inconclusive"
        confidence = 0.5

    logger.info(
        "Sightengine multi-frame: frames=%d max_raw_prob=%.4f "
        "worst_frame=%d verdict=%s confidence=%.4f",
        len(frames), max_raw_prob, worst_frame_idx, verdict, confidence,
    )

    frame_lines = [
        f"Frame {d['frame_index']}: {d['verdict']} (conf={d['confidence']:.2f})"
        for d in frame_details
    ]

    return {
        "verdict": verdict,
        "confidence": round(confidence, 4),
        "raw_prob": round(max_raw_prob, 4),
        "frame_analysis": frame_details,
        "analysis_summary": (
            f"Analyzed {scored} of {len(frames)} video frames. "
            f"Worst-frame AI probability: {max_raw_prob:.0%}. "
            f"Overall: {verdict.upper()} (conf={confidence:.0%})."
        ),
        "visual_observations": [],
        "forensic_observations": [
            f"Multi-frame analysis: {scored} of {len(frames)} frames analyzed",
            f"Worst frame: frame {worst_frame_idx} (raw_prob={max_raw_prob:.4f})",
            *frame_lines,
        ],
        "supporting_evidence": frame_lines,
        "conflicting_evidence": [],
        "limitations": (
            "Video analysis based on extracted key frames, not full frame-by-frame."
        ),
        "recommendation": (
            "Manual review recommended."
            if verdict == "inconclusive"
            else (
                "Cross-reference with original source if available."
                if verdict == "fake"
                else "No further action needed."
            )
        ),
    }
