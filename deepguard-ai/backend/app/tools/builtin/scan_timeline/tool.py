"""Looks for sudden jumps, frozen pictures and repeated moments in a time window.

A finding says that something happened, not why. A normal cut, a pause in a screen
recording or a lost frame looks the same as an edit. Short cuts are often missed.
"""

import cv2
import numpy as np

_SIZE = (64, 36)  # each frame is compared at this size
_BLOCK = 4  # 16 by 9 areas
_MOST_PIXELS = 8_000_000_000  # decoding stops here, so that a run always ends in time
_LONGEST_FINE_S = 60.0
_NEAR = 12  # frames before and after that show what is usual
_LEAST_MOTION = 0.15  # average change per frame that counts as movement
_LONGEST_GAP_S = 10.0  # between two showings of the same moment
_MOST_FINDINGS = 20

# Coarse: fewer false alarms. Fine: also shorter and weaker events.
_RULES = {
    "coarse": {"freeze_s": 0.25, "freeze_frames": 6, "jump_factor": 2.5, "jump_blocks": 2, "jump_least": 6.0},
    "fine": {"freeze_s": 0.1, "freeze_frames": 3, "jump_factor": 1.8, "jump_blocks": 1, "jump_least": 4.0},
}


def _read(path: str, start_s: float, end_s: float) -> tuple[np.ndarray, int, float, bool]:
    """Small grey frames of the window, the number of the first one, frame rate, and whether all were read."""
    capture = cv2.VideoCapture(path)
    rate = capture.get(cv2.CAP_PROP_FPS)
    if not capture.isOpened() or not 0 < rate < 1000:
        capture.release()
        raise ValueError("the video cannot be read")
    first, last = round(start_s * rate), round(min(end_s, 1e6) * rate)
    budget = _MOST_PIXELS // max(1, int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) * capture.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    frames, number, more = [], 0, True
    while number < min(last, budget):
        more = capture.grab()
        if not more:
            break
        if number >= first:
            ok, frame = capture.retrieve()
            if ok:
                grey = cv2.cvtColor(cv2.resize(frame, _SIZE, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
                frames.append(grey)
        number += 1
    capture.release()
    if not frames:
        return np.zeros((0, _SIZE[1], _SIZE[0]), np.float32), first, rate, not more or number >= last
    return np.stack(frames).astype(np.float32), first, rate, not more or number >= last


def _freezes(change: np.ndarray, rate: float, rule: dict) -> list[tuple[int, int]]:
    """Frames that do not change although the picture moves before and after."""
    shortest = max(rule["freeze_frames"], round(rule["freeze_s"] * rate))
    found, at = [], 4
    while at < len(change) - 4:
        before = float(np.percentile(change[max(0, at - _NEAR):at], 75))
        limit = max(0.02, 0.12 * before)
        if before < _LEAST_MOTION or change[at] > limit:
            at += 1
            continue
        still, end = change <= limit, at
        while end < len(change) and still[end]:
            end += 1
            # Encoders refresh the picture now and then: up to two restless frames are no end.
            for restless in (1, 2):
                if end < len(change) and not still[end] and still[end + restless:end + restless + 2].sum() == 2:
                    end += restless
        after = change[end:end + _NEAR]
        if end - at >= shortest and len(after) >= 4 and np.percentile(after, 75) >= _LEAST_MOTION:
            found.append((at, end))
        at = end
    return found


def _jumps(frames: np.ndarray, rule: dict) -> list[tuple[int, int]]:
    """Areas that change far more between two frames than they, or areas beside them, do otherwise."""
    count, height, width = len(frames), _SIZE[1] // _BLOCK, _SIZE[0] // _BLOCK
    if count < _NEAR:
        return []
    change = np.abs(np.diff(frames, axis=0)).reshape(count - 1, height, _BLOCK, width, _BLOCK).mean(axis=(2, 4))
    wide = np.stack([cv2.dilate(c, np.ones((3, 3), np.uint8)) for c in change])
    found = []
    for at in range(3, count - 4):
        usual = np.maximum(wide[max(0, at - _NEAR):at].max(axis=0), wide[at + 1:at + 1 + _NEAR].max(axis=0))
        odd = (change[at] > rule["jump_factor"] * usual + 1) & (change[at] > rule["jump_least"])
        if odd.sum() >= rule["jump_blocks"]:
            found.append((at + 1, int(odd.sum())))
    return found


def _repeats(frames: np.ndarray, change: np.ndarray, rate: float) -> list[tuple[int, int, int]]:
    """A moving moment that is shown again: start of the second showing, its length, and the distance."""
    length = max(12, round(0.5 * rate))
    small = frames.reshape(len(frames), _SIZE[1] // 2, 2, _SIZE[0] // 2, 2).mean(axis=(2, 4)).reshape(len(frames), -1)
    longest = min(len(small) - length - 3, round(_LONGEST_GAP_S * rate))

    def differences(lag: int) -> np.ndarray:
        total = np.cumsum(np.concatenate([[0.0], np.abs(small[lag:] - small[:-lag]).mean(axis=1)]))
        return (total[length:] - total[:-length]) / length

    if longest <= length:
        return []
    moving = np.cumsum(np.concatenate([[0.0], change]))
    moving = (moving[length - 1:] - moving[:-(length - 1)]) / (length - 1)
    near = {lag: differences(lag) for lag in range(length - 2, length + 3)}
    hits = []
    for lag in range(length, longest):
        here, sides = near[lag], np.full(len(near[lag]), np.inf)
        for other in (lag - 2, lag + 2):
            n = min(len(sides), len(near[other]))
            sides[:n] = np.minimum(sides[:n], near[other][:n])
        ratio = here / np.maximum(sides, 1e-3)
        ratio[moving[:len(ratio)] < 0.3] = 1
        at = int(ratio.argmin())
        if ratio[at] < 0.5:
            hits.append((float(ratio[at]), at, lag, int((ratio < 0.6).sum())))
        near.pop(lag - 2)
        near[lag + 3] = differences(lag + 3)
    found: list[tuple[int, int, int]] = []
    for _, at, lag, windows in sorted(hits):
        if all(abs(at + lag - start) > size for start, size, _ in found):
            found.append((at + lag, length + min(windows, lag) - 1, lag))
    return found[:5]


def run(context):
    cv2.setNumThreads(1)
    arguments = context.arguments
    detail, start = arguments["detail"], float(arguments.get("start_s", 0.0))
    end = float(arguments.get("end_s", 1e9))
    if detail == "fine":
        end = min(end, start + _LONGEST_FINE_S)
    frames, first, rate, all_read = _read(str(context.media), start, end)
    complete = all_read and (detail == "coarse" or len(frames) < _LONGEST_FINE_S * rate or "end_s" in arguments)
    summary = {"kind": "summary", "frame_rate": round(rate, 3), "frames_examined": len(frames),
               "start_s": round(first / rate, 3), "end_s": round((first + len(frames)) / rate, 3)}
    if len(frames) < 2 * _NEAR:
        return {"observations": [{"values": summary | {"result": "too_short", "complete": complete, "finding_count": 0}}]}

    rule = _RULES[detail]
    change = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))

    def seconds(frame: int) -> float:
        return round((first + frame) / rate, 3)

    findings = [{"kind": "freeze", "start_s": seconds(a), "end_s": seconds(b + 1)} for a, b in _freezes(change, rate, rule)]
    findings += [{"kind": "jump", "start_s": seconds(at - 1), "end_s": seconds(at), "areas": areas}
                 for at, areas in _jumps(frames, rule)]
    findings += [{"kind": "repeat", "start_s": seconds(at), "end_s": seconds(at + size),
                  "first_shown_s": seconds(at - lag)} for at, size, lag in _repeats(frames, change, rate)]
    findings.sort(key=lambda f: (f["start_s"], f["kind"]))
    return {"observations": [
        {"values": summary | {"result": "found" if findings else "nothing_found", "complete": complete,
                              "finding_count": len(findings)}},
        *({"values": f} for f in findings[:_MOST_FINDINGS])]}
