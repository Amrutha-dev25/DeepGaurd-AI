"""Counts faces with OpenCV's Haar cascade."""

import os
from pathlib import Path
from typing import Any

import cv2

from app.media.frames import VIDEO_EXTENSIONS, first_frame_jpeg


def detect_faces(file_path: str) -> dict[str, Any]:
    target = file_path
    tmp_path: str | None = None
    if Path(file_path).suffix.lower() in VIDEO_EXTENSIONS:
        tmp_path = first_frame_jpeg(file_path)
        target = tmp_path
    try:
        img = cv2.imread(target)
        if img is None:
            return {"face_count": 0, "evidence": "Could not read file for face detection."}
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        cascade = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4)
        count = len(faces)
        return {"face_count": count, "face_locations": [list(map(int, f)) for f in faces], "evidence": f"Detected {count} face(s) in the media."}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
