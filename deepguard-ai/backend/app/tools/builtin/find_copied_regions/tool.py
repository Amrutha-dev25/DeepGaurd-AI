"""Looks for an area that appears twice in one image.

First, distinctive points that look alike are grouped by how one area would have to be
moved, turned and scaled to give the other. Then the two areas are compared pixel by
pixel, because repeated windows or tiles also give many similar points.

Smooth areas, such as sky or skin, have hardly any such points, so a copy there is not
seen. The summary says how much of the picture has enough of them.
"""

import cv2
import numpy as np

from app.media.file_parts import Damaged, read_jpeg, read_png, read_webp

_LONG_SIDE = 1600
_POINTS = 12_000
_NEIGHBOURS = 6
_LEAST_DISTANCE = 0.03  # of the long side: closer points are simply the same thing
_RATIO = 0.75
_LARGEST_ANGLE = 0.45
_TOLERANCE = 4.0  # pixels
_LEAST_POINTS = 4
_WINDOW = 11
_LEAST_LIKENESS = 0.92
_LEAST_CONTRAST = 4.0
# A real copy differs only by compression. Natural repeats, such as windows, differ more.
# The more points agree, the less the areas have to.
_LEAST_AVERAGE = ((50, 0.94), (12, 0.96), (0, 0.98))  # points, average likeness
_MOST_BRIGHTNESS = 5.0  # usual difference in brightness, 0 to 255: a copy keeps its light
_LEAST_SHARPNESS = 0.1  # how much worse a shift of 3 pixels fits: near 0 for plain edges
_LEAST_AREA = 0.0012  # of the picture
_LEAST_AREA_MANY_POINTS = 0.0008
_MOST_GROUPS = 12
_MOST_LISTED = 5
# Only for the summary, not for the search. In the tuning files, no copied area with fewer points was found.
_DETAIL_CELL = 0.1  # of the long side
_DETAIL_POINTS = 30


def _points(grey: np.ndarray):
    points, descriptors = cv2.SIFT_create(nfeatures=_POINTS, contrastThreshold=0.01).detectAndCompute(grey, None)
    if descriptors is None or len(points) < 20:
        return None
    root = np.sqrt(descriptors / np.maximum(descriptors.sum(axis=1, keepdims=True), 1e-6))
    place = np.float32([(*p.pt, p.size, np.deg2rad(p.angle)) for p in points])
    return place, root.astype(np.float32)


def _alike(place: np.ndarray, root: np.ndarray, least: float) -> tuple[np.ndarray, np.ndarray]:
    """Pairs of points whose surroundings look alike, and unlike anything else."""
    first, second = [], []
    for start in range(0, len(root), 1024):
        scores = root[start:start + 1024] @ root.T
        rows = np.arange(len(scores))
        distance = np.hypot(place[start:start + 1024, None, 0] - place[None, :, 0],
                            place[start:start + 1024, None, 1] - place[None, :, 1])
        scores[distance < least] = -1
        best = np.argpartition(-scores, _NEIGHBOURS, axis=1)[:, :_NEIGHBOURS]
        order = np.argsort(-scores[rows[:, None], best], axis=1, kind="stable")
        best = np.take_along_axis(best, order, axis=1)
        angle = np.arccos(np.clip(np.take_along_axis(scores, best, axis=1), -1, 1))
        good = (angle[:, 0] < _LARGEST_ANGLE) & (angle[:, 0] < _RATIO * angle[:, 1])
        first.append(rows[good] + start)
        second.append(best[good, 0])
    return np.concatenate(first), np.concatenate(second)


def _groups(a: np.ndarray, b: np.ndarray, reach: float):
    """Each group is one possible move of an area. The largest come first."""
    scale, turn = b[:, 2] / a[:, 2], b[:, 3] - a[:, 3]
    cos, sin = scale * np.cos(turn), scale * np.sin(turn)
    free = np.ones(len(a), bool)
    for _ in range(_MOST_GROUPS):
        dx, dy = a[None, :, 0] - a[:, None, 0], a[None, :, 1] - a[:, None, 1]
        error = np.hypot(b[:, None, 0] + cos[:, None] * dx - sin[:, None] * dy - b[None, :, 0],
                         b[:, None, 1] + sin[:, None] * dx + cos[:, None] * dy - b[None, :, 1])
        near = np.hypot(dx, dy) < reach
        fits = (error < _TOLERANCE + 0.05 * np.hypot(dx, dy)) & near & free[None, :] & free[:, None]
        counts = fits.sum(axis=1)
        seed = int(counts.argmax())
        if counts[seed] < _LEAST_POINTS:
            return
        members = np.where(fits[seed])[0]
        free[members] = False
        if len({(round(x), round(y)) for x, y in a[members, :2]}) >= _LEAST_POINTS:
            yield members


def _likeness(one: np.ndarray, two: np.ndarray) -> np.ndarray:
    """How alike the surroundings of each pixel are, from -1 to 1. Flat areas count as unlike."""
    def mean(x):
        return cv2.boxFilter(x, cv2.CV_32F, (_WINDOW, _WINDOW))

    m1, m2 = mean(one), mean(two)
    v1, v2 = mean(one * one) - m1 * m1, mean(two * two) - m2 * m2
    result = (mean(one * two) - m1 * m2) / np.sqrt(np.maximum(v1 * v2, 1e-3))
    result[(v1 < _LEAST_CONTRAST**2) | (v2 < _LEAST_CONTRAST**2)] = 0
    return result


def _confirm(grey: np.ndarray, a: np.ndarray, b: np.ndarray):
    """The two areas, if they really are alike pixel by pixel."""
    move, _ = cv2.estimateAffinePartial2D(a[:, :2].copy(), b[:, :2].copy(), ransacReprojThreshold=3, maxIters=2000)
    if move is None:
        return None
    size = float(np.hypot(move[0, 0], move[1, 0]))
    if not 0.4 < size < 2.5:
        return None
    height, width = grey.shape
    moved = cv2.warpAffine(grey, move, (width, height), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=0)
    inside = cv2.warpAffine(np.ones_like(grey), move, (width, height), flags=cv2.WARP_INVERSE_MAP, borderValue=0) > 0.99
    values = _likeness(grey, moved)
    alike = (values > _LEAST_LIKENESS) & inside
    alike = cv2.morphologyEx(alike.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(alike)
    held = np.bincount(labels[a[:, 1].astype(int), a[:, 0].astype(int)], minlength=count)
    held[0] = 0
    area = int(held.argmax())
    least = (_LEAST_AREA_MANY_POINTS if held[area] >= 12 else _LEAST_AREA) * grey.size
    if held[area] < 3 or stats[area, cv2.CC_STAT_AREA] < least:
        return None
    x, y, w, h, pixels = (int(v) for v in stats[area])
    here = (labels == area) & (values > _LEAST_LIKENESS)
    average = float(values[here].mean())
    sharp = min(average - float(_likeness(grey, np.roll(moved, shift, axis=(0, 1)))[here].mean())
                for shift in ((0, 3), (3, 0), (3, 3), (3, -3)))
    lighting = np.abs(cv2.boxFilter(grey - moved, cv2.CV_32F, (_WINDOW, _WINDOW)))[here]
    if sharp < _LEAST_SHARPNESS or np.median(lighting) > _MOST_BRIGHTNESS or average < next(
            wanted for points, wanted in _LEAST_AVERAGE if held[area] >= points):
        return None
    corners = np.float32([[x, y], [x + w, y], [x + w, y + h], [x, y + h]]) @ move[:, :2].T + move[:, 2]
    x2, y2 = corners.min(axis=0)
    x3, y3 = corners.max(axis=0)
    turned = float(np.rad2deg(np.arctan2(move[1, 0], move[0, 0])))
    return {"points": int(held[area]), "likeness": average, "pixels": pixels, "size": size, "turned": turned,
            "a": (x, y, w, h), "b": (float(x2), float(y2), float(x3 - x2), float(y3 - y2))}


def find(grey: np.ndarray) -> tuple[list[dict], np.ndarray]:
    """All confirmed pairs, and the points that could be compared."""
    found = _points(grey)
    if found is None:
        return [], np.zeros((0, 4), np.float32)
    place, root = found
    long_side = max(grey.shape)
    first, second = _alike(place, root, _LEAST_DISTANCE * long_side)
    if len(first) < _LEAST_POINTS:
        return [], place
    order = np.lexsort((second, first))[:4000]
    a, b = place[first[order]], place[second[order]]
    values, pairs = grey.astype(np.float32), []
    for members in _groups(a, b, 0.2 * long_side):
        pair = _confirm(values, a[members], b[members])
        if pair and not any(_same(pair, other) for other in pairs):
            pairs.append(pair)
    return sorted(pairs, key=lambda p: -p["pixels"]), place


def _centre(box) -> tuple[float, float]:
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def _same(one: dict, two: dict) -> bool:
    """The same pair, seen from the other side."""
    def close(p, q):
        (x, y), (u, v) = _centre(p), _centre(q)
        return abs(x - u) < max(p[2], q[2]) / 2 and abs(y - v) < max(p[3], q[3]) / 2

    return (close(one["a"], two["a"]) and close(one["b"], two["b"])) or (
        close(one["a"], two["b"]) and close(one["b"], two["a"]))


def _detailed_part(place: np.ndarray, shape: tuple[int, int]) -> float:
    """How much of the picture has enough points for a copy to be noticed, from 0 to 1."""
    cell = _DETAIL_CELL * max(shape)
    rows, columns = max(1, round(shape[0] / cell)), max(1, round(shape[1] / cell))
    counts, _, _ = np.histogram2d(place[:, 1], place[:, 0], (rows, columns), ((0, shape[0]), (0, shape[1])))
    return float((counts >= _DETAIL_POINTS).mean())


def _is_complete(data: bytes) -> bool:
    """Whether the file has its end. The decoder fills a missing part with grey and says nothing."""
    read = read_jpeg if data[:2] == b"\xff\xd8" else read_png if data[:4] == b"\x89PNG" else read_webp
    try:
        return read(data).end is not None
    except Damaged:
        return False


def run(context):
    cv2.setNumThreads(1)
    cv2.setRNGSeed(0)
    grey = cv2.imread(str(context.media), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
    complete = _is_complete(context.media.read_bytes())
    if grey is None:
        if not complete:
            return {"observations": [{"values": {"kind": "summary", "result": "picture_incomplete",
                                                 "picture_complete": False, "searched_part": 0.0}}]}
        raise ValueError("the picture cannot be read")
    arguments = context.arguments
    height, width = grey.shape
    x, y = arguments.get("x", 0.0), arguments.get("y", 0.0)
    left, top = min(int(x * width), width - 1), min(int(y * height), height - 1)
    right = min(width, max(left + 1, round((x + arguments.get("width", 1.0)) * width)))
    bottom = min(height, max(top + 1, round((y + arguments.get("height", 1.0)) * height)))
    part = grey[top:bottom, left:right]
    summary = {"kind": "summary", "searched_part": round(part.size / grey.size, 4), "picture_complete": complete}
    if min(part.shape) < 64:
        return {"observations": [{"values": summary | {"result": "too_small", "points_compared": 0, "pair_count": 0,
                                             "pairs_listed": 0}}]}
    scale = min(1.0, _LONG_SIDE / max(part.shape))
    if scale < 1:
        part = cv2.resize(part, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    pairs, place_of = find(part)
    points = len(place_of)
    result = "found" if pairs else "picture_incomplete" if not complete else (
        "nothing_found" if points >= 100 else "too_little_detail")
    observations = [{"values": summary | {"result": result, "points_compared": points, "pair_count": len(pairs),
                                         "pairs_listed": min(len(pairs), _MOST_LISTED), "scale_searched": round(scale, 3),
                                         "part_with_detail": round(_detailed_part(place_of, part.shape), 3)}}]

    def place(box, prefix):  # as parts of the whole picture, from 0 to 1
        px, py, w, h = (v / scale for v in box)
        px, py = max(0.0, px + left), max(0.0, py + top)
        return {f"{prefix}_x": round(px / width, 4), f"{prefix}_y": round(py / height, 4),
                f"{prefix}_width": round(min(w, width - px) / width, 4),
                f"{prefix}_height": round(min(h, height - py) / height, 4)}

    for pair in pairs[:_MOST_LISTED]:
        observations.append({"values": {
            "kind": "pair", "matching_points": pair["points"], "likeness": round(pair["likeness"], 3), "scale": round(pair["size"], 2),
            "turned_degrees": round(pair["turned"], 1), **place(pair["a"], "first"), **place(pair["b"], "second")}})
    return {"observations": observations}
