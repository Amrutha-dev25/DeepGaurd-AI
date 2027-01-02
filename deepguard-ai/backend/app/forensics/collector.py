"""Runs every forensic measurement on one file and returns them together."""

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.forensics.clone import clone_tool, detect_clones
from app.forensics.ela import analyze_ela, ela_tool
from app.forensics.faces import detect_faces
from app.forensics.fft import analyze_fft, fft_tool
from app.forensics.jpeg import (
    analyze_compression,
    analyze_jpeg_artifacts,
    compression_tool,
    jpeg_artifact_tool,
)
from app.forensics.noise import analyze_noise, noise_tool
from app.forensics.temporal import analyze_temporal, temporal_tool
from app.media.exif import exif_tool, extract_exif
from app.media.frames import VIDEO_EXTENSIONS, first_frame_jpeg
from app.media.hashing import compute_hash

logger = logging.getLogger(__name__)

all_forensic_tools = [
    exif_tool,
    ela_tool,
    noise_tool,
    jpeg_artifact_tool,
    clone_tool,
    compression_tool,
    fft_tool,
    temporal_tool,
]


NOT_COMPLETED = "This check could not be completed for this file."


def _run_check(name: str, check: Callable[[str], dict[str, Any]], path: str | None) -> dict[str, Any]:
    """Run one check. An error in it is recorded as missing evidence.

    This contains Python exceptions only. All checks share one process, so a crash
    inside a native library, an endless loop or running out of memory still
    affects the whole backend. Separate processes are planned for step A2.
    """
    if path is None:
        return {"evidence": NOT_COMPLETED}
    try:
        return check(path)
    except Exception as exc:
        # Type only: messages can contain server paths or text from the file.
        logger.warning("check_failed", extra={"check": name, "error": type(exc).__name__})
        return {"evidence": NOT_COMPLETED}


def collect_forensic_context(file_path: str) -> dict[str, Any]:
    cached_frame: str | None = None
    # Image checks on a video use its first frame. None means no frame could be read.
    still: str | None = file_path
    try:
        if Path(file_path).suffix.lower() in VIDEO_EXTENSIONS:
            try:
                still = cached_frame = first_frame_jpeg(file_path)
            except Exception as exc:
                logger.warning("no_video_frame", extra={"error": type(exc).__name__})
                still = None
        return {
            "exif": _run_check("exif", extract_exif, still),
            "ela": _run_check("ela", analyze_ela, still),
            "noise": _run_check("noise", analyze_noise, still),
            "jpeg_artifacts": _run_check("jpeg_artifacts", analyze_jpeg_artifacts, still),
            "clones": _run_check("clones", detect_clones, still),
            "faces": _run_check("faces", detect_faces, still),
            "compression": _run_check("compression", analyze_compression, still),
            "hash": _run_check("hash", compute_hash, file_path),
            "frames": _run_check("frames", analyze_temporal, file_path),
            "fft": _run_check("fft", analyze_fft, still),
        }
    finally:
        if cached_frame and os.path.exists(cached_frame):
            try:
                os.unlink(cached_frame)
            except Exception:
                pass
