"""Makes files with one exactly known edit, from media that you supply.

The edits follow targets.json, which was fixed before any tool was measured. Each edit
is decided by the content of the file alone, so a second run makes the same edits.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

RULES = json.loads(Path(__file__).with_name("targets.json").read_text(encoding="utf-8"))
_IMAGES, _VIDEOS = RULES["images"], RULES["videos"]


def split_of(data: bytes) -> str:
    number = int(hashlib.sha256(data).hexdigest()[:8], 16) % 100
    return "tuning" if number < RULES["split"]["tuning_percent"] else "final"


def _random(data: bytes, name: str) -> np.random.Generator:
    return np.random.default_rng(int(hashlib.sha256(data + name.encode()).hexdigest()[:16], 16))


def save_jpeg(image: np.ndarray, path: Path) -> None:
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, _IMAGES["saved_as_jpeg_quality"]])
    assert ok
    path.write_bytes(encoded.tobytes())


@dataclass(frozen=True)
class Copy:
    image: np.ndarray
    source: tuple[int, int, int, int]  # x, y, width, height
    target: tuple[int, int, int, int]


def copy_area(image: np.ndarray, data: bytes, name: str) -> Copy | None:
    """Copy an oval area to another place. None if no place gives a visible edit."""
    rule = _IMAGES[name]
    random, (height, width) = _random(data, name), image.shape[:2]
    size = round(rule["part_of_long_side"] * max(height, width))
    if size + 2 >= min(height, width):
        return None
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    turn = cv2.getRotationMatrix2D((size / 2, size / 2), rule["rotate_degrees"], rule["scale"])
    oval = np.zeros((size, size), np.uint8)
    cv2.ellipse(oval, (size // 2, size // 2), (size // 2 - 2, size // 2 - 2), 0, 0, 360, 255, -1)
    for _ in range(300):
        x, tx = random.integers(0, width - size, 2)
        y, ty = random.integers(0, height - size, 2)
        if abs(x - tx) < size and abs(y - ty) < size:
            continue
        here, there = grey[y:y + size, x:x + size], grey[ty:ty + size, tx:tx + size]
        if here.std() < _IMAGES["least_texture"] or np.abs(here - there).mean() < _IMAGES["least_visible_change"]:
            continue
        patch = image[y:y + size, x:x + size].copy()
        if rule["rotate_degrees"]:
            patch = cv2.warpAffine(patch, turn, (size, size), borderMode=cv2.BORDER_REFLECT)
        edited = image.copy()
        edited[ty:ty + size, tx:tx + size][oval > 0] = patch[oval > 0]
        return Copy(edited, (int(x), int(y), size, size), (int(tx), int(ty), size, size))
    return None


def replace_area(image: np.ndarray, data: bytes) -> np.ndarray | None:
    """Cover one area with another part of the picture, mirrored. The stored thumbnail stays old."""
    random, (height, width) = _random(data, "thumbnail_edit"), image.shape[:2]
    size = round(_IMAGES["thumbnail_edit"]["part_of_long_side"] * max(height, width))
    if size + 2 >= min(height, width):
        return None
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    for _ in range(300):
        x, tx = random.integers(0, width - size, 2)
        y, ty = random.integers(0, height - size, 2)
        if np.abs(grey[y:y + size, x:x + size] - grey[ty:ty + size, tx:tx + size]).mean() < 2 * _IMAGES[
                "least_visible_change"]:
            continue
        edited = image.copy()
        edited[ty:ty + size, tx:tx + size] = image[y:y + size, x:x + size][:, ::-1]
        return edited
    return None


def with_new_picture(original: bytes, edited: np.ndarray) -> bytes:
    """The edited picture with the EXIF block, and so the thumbnail, of the original."""
    ok, encoded = cv2.imencode(".jpg", edited, [cv2.IMWRITE_JPEG_QUALITY, _IMAGES["saved_as_jpeg_quality"]])
    assert ok
    at = original.index(b"Exif\x00\x00") - 2
    size = int.from_bytes(original[at:at + 2], "big")
    return b"\xff\xd8\xff\xe1" + original[at:at + size] + encoded.tobytes()[2:]


def read_frames(path: Path) -> tuple[list[np.ndarray], float]:
    capture, frames = cv2.VideoCapture(str(path)), []
    rate = capture.get(cv2.CAP_PROP_FPS)
    while len(frames) < _VIDEOS["first_frames_used"]:
        ok, frame = capture.read()
        if not ok:
            break
        scale = min(1, _VIDEOS["width"] / frame.shape[1])
        size = round(frame.shape[1] * scale) // 2 * 2, round(frame.shape[0] * scale) // 2 * 2
        frames.append(cv2.resize(frame, size, interpolation=cv2.INTER_AREA))
    capture.release()
    return frames, rate


def save_video(frames: list[np.ndarray], rate: float, path: Path) -> None:
    size = frames[0].shape[1], frames[0].shape[0]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), rate, size)
    for frame in frames:
        writer.write(frame)
    writer.release()


def edit_video(frames: list[np.ndarray], name: str) -> tuple[list[np.ndarray], int]:
    """The edited frames, and the frame at which the edit shows."""
    at, count = len(frames) // 3, _VIDEOS[f"{name}_frames"]
    if name == "freeze":
        return frames[:at] + [frames[at]] * count + frames[at:], at
    if name == "repeat":  # the same moment is shown twice
        return frames[:at + count] + frames[at:], at + count
    return frames[:at] + frames[at + count:], at
