"""Intake's check of an uploaded file. Runs in the isolated process, see tools/worker.py.

It decides whether the file can be opened safely and measures a few plain facts. It is
not a forensic tool: it does not look for editing.
"""

from pathlib import Path
from typing import Any

import cv2
from PIL import Image

from app.core.config import settings
from app.media.validation import (
    validate_image_dimensions,
    validate_image_integrity,
    validate_video_integrity,
)


def _image_facts(path: Path) -> dict[str, Any]:
    with Image.open(path) as img:
        return {"width": img.width, "height": img.height, "has_exif": bool(img.getexif())}


def _video_facts(path: Path) -> dict[str, Any]:
    cap = cv2.VideoCapture(str(path))
    try:
        fps, frames = cap.get(cv2.CAP_PROP_FPS), int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        size = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        readable = cap.read()[0]
    finally:
        cap.release()
    if not readable or fps <= 0 or frames <= 0:
        return {}
    return {"width": size[0], "height": size[1], "frame_rate": round(fps, 3), "frame_count": frames,
            "duration_s": round(frames / fps, 3)}


def probe(context) -> dict[str, Any]:
    """Return {"problem": ...} or the facts, as the values of one observation."""
    path: Path = context.media
    settings.max_image_megapixels = context.arguments["max_image_megapixels"]  # .env is not read here
    if context.arguments["media_type"].startswith("image/"):
        with path.open("rb") as source:
            check = validate_image_dimensions(source)
        if check.valid:
            check = validate_image_integrity(path.read_bytes())
        read = _image_facts
    else:
        check, read = validate_video_integrity(str(path)), _video_facts
    if not check.valid:
        values = {"problem": check.error}
    else:
        values = read(path) or {"problem": "File is corrupted or not a valid media file."}
        limit = context.arguments["max_video_seconds"]
        if values.get("duration_s", 0) > limit:
            values = {"problem": f"Video is too long to analyse. The limit is {limit} seconds."}
    return {"observations": [{"values": values}]}
