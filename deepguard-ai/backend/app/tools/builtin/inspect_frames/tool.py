"""Measures up to four moments of a video, and keeps a small still of each.

These are measurements. They do not say whether a frame is authentic.

The time of a frame is the one that the file states, counted from the first frame. Many
phones and screen recorders do not space their frames evenly, so it cannot be calculated.
"""

from dataclasses import dataclass, field

import cv2
import numpy as np

_SMALL = (64, 36)
_STILL_SIDE = 640
_MOST_PIXELS = 8_000_000_000


def _small(frame: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(cv2.resize(frame, _SMALL, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)


def _difference(one: np.ndarray, two: np.ndarray) -> float:
    return round(float(np.abs(one - two).mean()), 3)


def _frame_values(frame: np.ndarray) -> dict:
    height, width = frame.shape[:2]
    scale = min(1.0, _STILL_SIDE / max(height, width))
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    grey = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else grey
    return {"brightness": round(float(grey.mean()), 2), "contrast": round(float(grey.std()), 2),
            "sharpness": round(float(cv2.Laplacian(grey, cv2.CV_64F).var()), 2)}


@dataclass
class _Seen:
    """What was read of the video."""

    chosen: dict[float, int] = field(default_factory=dict)  # asked time: nearest frame
    times: dict[int, float] = field(default_factory=dict)  # only of the chosen frames
    small: dict[int, np.ndarray] = field(default_factory=dict)
    values: dict[int, dict] = field(default_factory=dict)
    artifacts: list[dict] = field(default_factory=list)
    last: int = -1
    last_s: float = 0.0
    stopped: str = ""  # why reading ended before every time was reached
    even: bool = False  # the file states no usable times, so they were calculated


def _read(capture, asked: list[float], rate: float, budget: int, folder) -> _Seen:
    """Read from the start: jumping to a time is not exact in many files."""
    seen, waiting = _Seen(), list(asked)
    recent: dict[int, np.ndarray | None] = {}  # the last three frames
    times: dict[int, float] = {}

    def choose(time_s: float, number: int) -> None:
        seen.chosen[time_s], seen.times[number] = number, times[number]
        for n in (number - 1, number, number + 1):
            if recent.get(n) is not None:
                seen.small.setdefault(n, _small(recent[n]))
        if number in seen.values or recent[number] is None:
            return
        frame, name = recent[number], f"frame_{number}.png"
        side = min(1.0, _STILL_SIDE / max(frame.shape[:2]))
        still = cv2.resize(frame, None, fx=side, fy=side, interpolation=cv2.INTER_AREA)
        if cv2.imwrite(str(folder / name), still):
            seen.artifacts.append({"file": name, "media_type": "image/png"})
        seen.values[number] = _frame_values(frame)

    while waiting or seen.last in seen.chosen.values():  # one frame more, to compare with
        number = seen.last + 1
        if number > budget:
            seen.stopped = "limit_reached"
            break
        if not capture.grab():
            seen.stopped = "ended"
            break
        time_s = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000 if number else 0.0
        if number and not time_s > seen.last_s:
            time_s, seen.even = seen.last_s + 1 / rate, True
        ok, frame = capture.retrieve()
        recent[number], times[number] = frame if ok else None, time_s
        recent.pop(number - 3, None)
        times.pop(number - 3, None)
        if number - 1 in seen.chosen.values() and ok:
            seen.small.setdefault(number, _small(frame))
        while waiting and time_s >= waiting[0]:
            wanted = waiting.pop(0)
            before = number - 1
            choose(wanted, before if number and wanted - times[before] <= time_s - wanted else number)
        seen.last, seen.last_s = number, time_s

    # The last frame is shown for a moment too. If more was to come, the next one could be nearer.
    stated_end = capture.get(cv2.CAP_PROP_FRAME_COUNT) / rate
    if seen.stopped == "ended" and stated_end - seen.last_s > 2.5 / rate:
        seen.stopped = "unreadable"
    reach = seen.last_s + (1 if seen.stopped == "ended" else 0.5) / rate
    while waiting and seen.last >= 0 and waiting[0] < reach:
        choose(waiting.pop(0), seen.last)
    return seen


def run(context):
    cv2.setNumThreads(1)
    capture = cv2.VideoCapture(str(context.media))
    rate = capture.get(cv2.CAP_PROP_FPS)
    if not capture.isOpened() or not 0 < rate < 1000:
        capture.release()
        raise ValueError("the video cannot be read")
    pixels = max(1, int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) * capture.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    asked = sorted(float(t) for t in context.arguments["times_s"])
    stated_s = capture.get(cv2.CAP_PROP_FRAME_COUNT) / rate
    seen = _read(capture, asked, rate, _MOST_PIXELS // pixels, context.work_dir)
    capture.release()
    if seen.last < 0:
        raise ValueError("the video cannot be read")

    observations, reported = [], set()
    for time_s in asked:
        n = seen.chosen.get(time_s)
        if n is None or n not in seen.values:
            reason = "unreadable" if n is not None else seen.stopped
            if n is None and 0 < stated_s < time_s:  # beyond the end that the file states, nothing is missing
                reason = "ended"
            observations.append({"values": {
                "kind": "not_reached", "reason": reason, "asked_s": round(time_s, 3), "time_s": round(seen.last_s, 3),
                "frame": seen.last}})
            continue
        place = {"asked_s": round(time_s, 3), "time_s": round(seen.times[n], 3), "frame": n}
        if n in reported:
            observations.append({"values": {"kind": "same_frame", **place}})
            continue
        reported.add(n)
        beside = {f"change_{side}": _difference(seen.small[n], seen.small[m])
                  for side, m in (("before", n - 1), ("after", n + 1)) if m in seen.small}
        observations.append({"values": {"kind": "frame", **place, "times_from_file": not seen.even, **seen.values[n], **beside}})
    reached = sorted(reported)
    for i, one in enumerate(reached):
        for two in reached[i + 1:]:
            observations.append({"values": {
                "kind": "pair", "time_s": round(seen.times[one], 3), "frame": one,
                "other_time_s": round(seen.times[two], 3), "difference": _difference(seen.small[one], seen.small[two])}})
    return {"observations": observations, "artifacts": seen.artifacts}
