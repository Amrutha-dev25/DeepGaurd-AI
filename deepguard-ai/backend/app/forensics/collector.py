"""Runs every forensic measurement on one file and returns them together."""

import logging
import os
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


def collect_forensic_context(file_path: str) -> dict[str, Any]:
    _cached_frame: str | None = None
    try:
        if Path(file_path).suffix.lower() in VIDEO_EXTENSIONS:
            _cached_frame = first_frame_jpeg(file_path)
            fp = _cached_frame
            logger.info("Video frame extracted once to %s, shared across %d tools", fp, 6)
        else:
            fp = file_path
        return {
            "exif": extract_exif(fp),
            "ela": analyze_ela(fp),
            "noise": analyze_noise(fp),
            "jpeg_artifacts": analyze_jpeg_artifacts(fp),
            "clones": detect_clones(fp),
            "faces": detect_faces(fp),
            "compression": analyze_compression(fp),
            "hash": compute_hash(file_path),
            "frames": analyze_temporal(file_path),
            "fft": analyze_fft(fp),
        }
    finally:
        if _cached_frame and os.path.exists(_cached_frame):
            try:
                os.unlink(_cached_frame)
            except Exception:
                pass
