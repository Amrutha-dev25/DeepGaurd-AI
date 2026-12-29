"""Reads still frames from video files."""

import os
import tempfile

import cv2

VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".avi"}


def first_frame_jpeg(file_path: str) -> str:
    cap = cv2.VideoCapture(file_path)
    ret, frame = cap.read()
    cap.release()
    if not ret or frame is None:
        raise RuntimeError(f"Could not extract frame from video: {file_path}")
    fd, tmp_name = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    cv2.imwrite(tmp_name, frame)
    return tmp_name


def extract_key_frames(file_path: str, num_frames: int = 5) -> list[bytes]:
    cap = cv2.VideoCapture(file_path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total < 1:
        cap.release()
        return []
    step = max(1, total // num_frames)
    frames: list[bytes] = []
    for i in range(0, total, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ret, frame = cap.read()
        if not ret:
            continue
        fd, tmp_name = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        try:
            cv2.imwrite(tmp_name, frame)
            with open(tmp_name, "rb") as f:
                frames.append(f.read())
        finally:
            try:
                os.unlink(tmp_name)
            except Exception:
                pass
    cap.release()
    return frames
