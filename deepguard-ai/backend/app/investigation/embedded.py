"""What a file says about its own camera. It is an observation about the file, never proof of the device.

Used by the planner, to know whether the question was looked up, and by the report.
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

CAMERA_TEXTS = ("make", "model")


class Lookup(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    INSUFFICIENT = "insufficient"


STATEMENTS: Mapping[Lookup, str] = {
    Lookup.PRESENT: "The metadata of the file names a camera. Anybody can write such a name into a file, so this does not "
                    "show which device took it.",
    Lookup.ABSENT: "The metadata of the file names no camera. Many programs and apps remove it, so this does not speak "
                   "against the claim.",
    Lookup.INSUFFICIENT: "The places for a camera name could not be read completely, so nothing is known about it.",
}


def camera(values: Mapping[str, Any]) -> Lookup | None:
    """None: the record is not about the camera at all."""
    if "camera_coverage" not in values and "has_camera_name" not in values:
        return None
    if values.get("has_camera_name") is True:
        return Lookup.PRESENT
    if values.get("has_camera_name") is False and values.get("camera_coverage") == "complete":
        return Lookup.ABSENT
    return Lookup.INSUFFICIENT
