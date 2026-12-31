"""Compares a JPEG with the small preview stored inside it.

Some programs change the picture and leave the old preview. Most update or remove it, so
a match, or a missing preview, says nothing about editing.

Only brightness is compared, and overall brightness and contrast are evened out first.
So a change of colour, or a darker or lighter version, is usually not seen.
"""

import cv2
import numpy as np

from app.media.file_parts import Damaged, exif_block, read_exif, read_jpeg

_GRID = (96, 72)  # both pictures are compared at this size
_BLOCK = 12  # 8 by 6 areas
_SHIFT = 3  # previews are often a little displaced
_LEAST_LIKENESS = 0.80
_LARGEST_LOCAL = 15.0
_SHAPE_TOLERANCE = 0.03
_DARK = 40
_LEAST_SIDE = 16  # pixels of the preview, and of the picture at half its size
_MOST_PREVIEW_PIXELS = 4_000_000  # a tiny file can claim any size
_FRAME_HEADERS = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def _pairs(picture: np.ndarray, preview: np.ndarray):
    """Ways in which a camera makes a preview of another shape: black bars, or cut edges."""
    height, width = preview.shape
    wanted = picture.shape[1] / picture.shape[0]
    ratio = wanted / (width / height)
    if abs(ratio - 1) <= _SHAPE_TOLERANCE:
        yield picture, preview, True
        return
    # Bars: the whole picture sits in a part of the preview, and the rest is dark.
    inner = (round(width / wanted), width) if ratio > 1 else (height, round(height * wanted))
    space = (height - inner[0], width - inner[1])
    for part in (0, 0.5, 1):
        top, left = round(space[0] * part), round(space[1] * part)
        rest = preview.astype(np.float32).copy()
        rest[max(0, top - 1):top + inner[0] + 1, max(0, left - 1):left + inner[1] + 1] = 0
        if rest.max() <= _DARK:
            yield picture, preview[top + 1:top + inner[0] - 1, left:left + inner[1]], True
    # Cut edges: the preview shows the middle of the picture.
    if ratio > 1:
        keep = round(picture.shape[0] * width / height)
        start = (picture.shape[1] - keep) // 2
        yield picture[:, start:start + keep], preview, False
    else:
        keep = round(picture.shape[1] * height / width)
        start = (picture.shape[0] - keep) // 2
        yield picture[start:start + keep], preview, False


def _prepared(image: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(cv2.resize(image, _GRID, interpolation=cv2.INTER_AREA).astype(np.float32), (0, 0), 1.5)


def _compare(picture: np.ndarray, preview: np.ndarray) -> tuple[float, float, bool]:
    """Likeness from -1 to 1, the largest difference of one area after matching brightness, and
    whether both have enough detail for the likeness to mean anything."""
    a, b = _prepared(picture), _prepared(preview)
    spread = float(a.std() * b.std())
    likeness = float(((a - a.mean()) * (b - b.mean())).mean()) / spread if spread > 1 else 1.0
    slope = float(np.clip(likeness * a.std() / max(float(b.std()), 1e-3), 0.5, 2.0))
    b = (b - b.mean()) * slope + a.mean()
    padded = np.pad(b, _SHIFT, mode="edge")
    least = None
    for dy in range(2 * _SHIFT + 1):
        for dx in range(2 * _SHIFT + 1):
            difference = np.abs(a - padded[dy:dy + _GRID[1], dx:dx + _GRID[0]])
            blocks = difference.reshape(_GRID[1] // _BLOCK, _BLOCK, _GRID[0] // _BLOCK, _BLOCK).mean(axis=(1, 3))
            least = blocks if least is None else np.minimum(least, blocks)
    return likeness, float(least.max()), spread > 1


def _plain_gap(picture: np.ndarray, preview: np.ndarray) -> float:
    """Largest difference of one area as it is, for plain pictures: evening them out makes all of them alike."""
    difference = np.abs(_prepared(picture) - _prepared(preview))
    return float(difference.reshape(_GRID[1] // _BLOCK, _BLOCK, _GRID[0] // _BLOCK, _BLOCK).mean(axis=(1, 3)).max())


def _best(picture: np.ndarray, preview: np.ndarray) -> tuple[dict | None, bool]:
    """The best fit in any direction, and whether a direction was left out because too little would be compared."""
    best, left_out = None, False
    for turns in range(4):  # some programs turn the picture and not the preview
        for part, shown, whole in _pairs(picture, np.rot90(preview, turns)):
            if min(shown.shape) < _LEAST_SIDE or not part.size:
                left_out = True
                continue
            likeness, local, detailed = _compare(part, shown)
            matches = likeness >= _LEAST_LIKENESS and local <= _LARGEST_LOCAL
            rank = (matches, detailed, likeness, -turns)
            if best is None or rank > best["rank"]:
                best = {"rank": rank, "matches": matches, "detailed": detailed, "likeness": likeness, "local": local,
                        "whole": whole, "part": part.size / picture.size, "side": min(part.shape), "turned": turns != 0,
                        "plain_gap": 0.0 if detailed else _plain_gap(part, shown)}
    return best, left_out


def _stored_preview(data: bytes) -> tuple[str, bytes]:
    """The stored preview, or why there is none to compare."""
    try:
        block = exif_block(data)
        exif = read_exif(block) if block else None
    except Damaged:
        return "exif_unreadable", b""
    if exif is None:
        # The headers may lie in the missing part of a file
        jpeg = read_jpeg(data)
        return "no_thumbnail" if jpeg.scans or jpeg.end is not None else "picture_incomplete", b""
    if exif.thumbnail:
        return "", exif.thumbnail
    if {0x0201, 0x0202} <= exif.preview.keys():  # the stated place lies outside the block
        return "thumbnail_unreadable", b""
    if 0x0111 in exif.preview:  # stored in strips, as uncompressed previews are
        return "thumbnail_unsupported", b""
    return "no_thumbnail", b""


def _stated_pixels(jpeg: bytes) -> int:
    """From the headers, before anything is decoded. 0 if there is no size."""
    try:
        headers = [c for m, c in read_jpeg(jpeg).segments if m in _FRAME_HEADERS and len(c) >= 5]
    except Damaged:
        return 0
    return max((int.from_bytes(c[1:3], "big") * int.from_bytes(c[3:5], "big") for c in headers), default=0)


def _answer(result: str, **values) -> dict:
    return {"observations": [{"values": {"result": result, **values}}]}


def run(context):
    cv2.setNumThreads(1)
    data = context.media.read_bytes()
    problem, stored = _stored_preview(data)
    if problem:
        return _answer(problem)
    pixels = _stated_pixels(stored)
    if pixels > _MOST_PREVIEW_PIXELS:
        return _answer("thumbnail_too_large")
    preview = cv2.imdecode(np.frombuffer(stored, np.uint8), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION
                           ) if pixels else None
    if preview is None or min(preview.shape) < _LEAST_SIDE:
        return _answer("thumbnail_unreadable")
    if read_jpeg(data).end is None:  # the missing part would look like an edit
        return _answer("picture_incomplete")
    picture = cv2.imread(str(context.media), cv2.IMREAD_REDUCED_GRAYSCALE_2 | cv2.IMREAD_IGNORE_ORIENTATION)
    if picture is None:
        raise ValueError("the picture cannot be read")
    if min(picture.shape) < _LEAST_SIDE:
        return _answer("too_small")

    best, left_out = _best(picture, preview)
    size = {"thumbnail_width": int(preview.shape[1]), "thumbnail_height": int(preview.shape[0])}
    if best is None or (not best["matches"] and (left_out or best["side"] < _LEAST_SIDE)):
        return _answer("too_small", **size)
    if best["matches"] and not best["detailed"] and best["plain_gap"] > _LARGEST_LOCAL:
        return _answer("too_little_detail", **size)  # alike only because the brightness was evened out
    values = {"largest_local_difference": round(best["local"], 1), "shows_whole_picture": best["whole"],
              "compared_part": round(best["part"], 3), "mirrored": False, **size}
    if best["detailed"]:
        values["likeness"] = round(best["likeness"], 3)
    if best["matches"]:
        return _answer("matches", **values, turned=best["turned"])
    mirror, _ = _best(picture, preview[:, ::-1])
    if mirror and mirror["matches"] and mirror["detailed"]:
        values |= {"mirrored": True, "turned": mirror["turned"]}
    return _answer("differs", **values)
