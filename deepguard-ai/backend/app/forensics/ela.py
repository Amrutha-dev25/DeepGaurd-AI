"""Error Level Analysis tool — measures JPEG recompression artifacts."""

import io
import os
from pathlib import Path
from typing import Any

import numpy as np
from google.adk.tools import FunctionTool
from PIL import Image, ImageChops

from app.media.frames import VIDEO_EXTENSIONS, first_frame_jpeg


def analyze_ela(file_path: str) -> dict[str, Any]:
    target = file_path
    tmp_path: str | None = None
    if Path(file_path).suffix.lower() in VIDEO_EXTENSIONS:
        tmp_path = first_frame_jpeg(file_path)
        target = tmp_path
    try:
        img = Image.open(target).convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=95)
        buf.seek(0)
        compressed = Image.open(buf)
        diff = ImageChops.difference(img, compressed)
        arr = np.array(diff)
        mean_diff = float(arr.mean())
        max_diff = float(arr.max())
        bbox = diff.getbbox()
        evidence = f"ELA mean difference {mean_diff:.3f}, max {max_diff:.3f}." if mean_diff > 1.8 else f"Compression artifacts are uniform (mean diff {mean_diff:.3f})."
        return {
            "mean_difference": round(mean_diff, 4),
            "max_difference": round(max_diff, 4),
            "diff_bbox": list(bbox) if bbox else None,
            "evidence": evidence,
        }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


ela_tool = FunctionTool(func=analyze_ela)
