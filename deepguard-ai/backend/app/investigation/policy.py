"""The claim policy: the most that evidence can support. Fixed rules, no model.

It answers four questions:
  - How strong is a record, and which of its values are measured?   ToolRule
  - What do its values show about an objective?                     ToolRule.readings, compare()
  - Which status does that allow?                                   allowed_statuses()
  - What can be said about the whole case?                          validator.overall_result()

A record of a tool without a ToolRule is weak, and no status can rest on it: nobody
has checked what its values mean. New rules are code, with their own review.

Readings use typed values only. Text copied from a file never reaches them.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from app.investigation.models import (
    ClaimStatus,
    Comparison,
    EvidenceStrength,
    ObjectiveKind,
    PropertyCheck,
    Relation,
    WeighedEvidence,
)

Kind = ObjectiveKind
Values = Mapping[str, Any]

# All neural detectors look at the same learned traces, so they can never confirm each other.
NEURAL_DETECTORS = "neural_detectors"
DETECTOR_SCORE = "detector_score"

# What a status refers to. "Contradicted" always means that the evidence speaks against this sentence.
PROPOSITIONS: Mapping[Kind, str] = MappingProxyType({
    Kind.METADATA_CONSISTENCY: "The dates stored in the file agree with each other.",
    Kind.EDITING_SOFTWARE: "The file carries no mark of an editing program.",
    Kind.FILE_STRUCTURE: "The file is built in a regular way.",
    Kind.RESAVING: "The file carries no sign that the picture or video was changed after it was taken.",
    Kind.LOCAL_DUPLICATION: "No area of the picture appears twice.",
    Kind.VIDEO_CONTINUITY: "The video shows no cut, freeze or repeat.",
    Kind.PROVENANCE_MARK: "The file carries no mark of an image generator.",
    Kind.MEASURABLE_PROPERTY: "A property of the file has the expected value.",
    Kind.OUTSIDE_CONTEXT: "Something that cannot be seen in the file.",
    Kind.OTHER: "A question that no rule of the claim policy covers.",
})

INTEGRITY = frozenset({
    Kind.METADATA_CONSISTENCY, Kind.EDITING_SOFTWARE, Kind.FILE_STRUCTURE, Kind.RESAVING, Kind.LOCAL_DUPLICATION,
    Kind.VIDEO_CONTINUITY, Kind.PROVENANCE_MARK,
})
# They ask only whether things fit together. Every other integrity kind asks whether a trace is
# missing, and finding none does not show that there is none: those can never be supported.
CONSISTENCY_ONLY = frozenset({Kind.METADATA_CONSISTENCY, Kind.FILE_STRUCTURE})

_DECISIVE = frozenset({EvidenceStrength.MEASURED, EvidenceStrength.STRONG})


def applicable_kinds(media_type: str) -> tuple[Kind, ...]:
    """The integrity checks that make sense for this kind of file."""
    only_video, only_image = {Kind.VIDEO_CONTINUITY}, {Kind.LOCAL_DUPLICATION}
    leave_out = only_image if media_type.startswith("video/") else only_video
    return tuple(k for k in Kind if k in INTEGRITY - leave_out)


@dataclass(frozen=True)
class Reading:
    """What the values of one record show about a proposition."""

    relation: Relation
    statement: str
    completed: bool = True  # the check ran to its end, so it does not count as a gap


def _supports(text: str) -> Reading:
    return Reading(Relation.SUPPORTS, text)


def _contradicts(text: str) -> Reading:
    return Reading(Relation.CONTRADICTS, text)


def _neutral(text: str) -> Reading:
    return Reading(Relation.NEUTRAL, text)


def _uncertain(text: str) -> Reading:
    return Reading(Relation.UNCERTAIN, text, completed=False)


ReadingRule = Callable[[Values], Reading | None]  # None: the values say nothing about this


# ── Readings of the approved tools ───────────────────────────────────
# The limits behind them are measured: docs/tool_reports.

_TIME_ZONES_S = 14 * 3600  # read_metadata does not compare time zones


def _dates(v: Values) -> Reading | None:
    if "date_count" not in v:
        return None
    if v.get("dates_agree") is False:
        gap = v.get("largest_date_gap_s", 0)
        if gap > _TIME_ZONES_S:
            return _contradicts(f"The stored dates are up to {gap / 3600:,.0f} hours apart. Dates can be edited freely.")
        return _uncertain("The stored dates differ by less than 15 hours, which can be a difference of time zones.")
    if v.get("dates_coverage") != "complete":
        return _uncertain("Not every place for dates could be read.")
    if v.get("dates_agree") is True:
        return _supports(f"All {v['date_count']} stored dates agree. Dates can be edited freely.")
    return _neutral("The file holds fewer than two readable dates, so there is nothing to compare.")


def _editor(v: Values) -> Reading | None:
    if "software_coverage" not in v:
        return None
    if v.get("names_editor") is True:
        return _contradicts("The metadata names an editing program. It may only have opened or converted the file.")
    if v.get("has_edit_history") is True:
        return _contradicts("The metadata lists editing steps.")
    if v["software_coverage"] != "complete" or v.get("names_editor") is not False:
        return _uncertain("Not every place for program names could be read.")
    return _neutral("No known editing program is named. Many programs leave no name.")


def _generator(v: Values) -> Reading | None:
    if "software_coverage" not in v:
        return None
    if v.get("names_generator") is True or v.get("declared_source", "not_declared") != "not_declared":
        return _contradicts("The metadata names an image generator or declares generated content. Anybody can add such a note.")
    if v["software_coverage"] != "complete" or v.get("names_generator") is not False:
        return _uncertain("Not every place for the mark of a generator could be read.")
    return _neutral("No mark of a known image generator was found. Such marks are easily lost or removed.")


def _changed_later(v: Values) -> Reading | None:
    if "date_count" not in v:
        return None
    if v.get("modified_after_taken") is True:
        return _contradicts("The stored change date is later than the date taken.")
    if v.get("dates_coverage") != "complete":
        return _uncertain("Not every place for dates could be read.")
    if v.get("modified_after_taken") is False:
        return _neutral("The stored change date is not later than the date taken. Dates can be edited freely.")
    return _neutral("The file holds no pair of a date taken and a change date.")


def _structure(v: Values) -> Reading | None:
    if v.get("result") != "read":
        return _uncertain("The structure of the file could not be read completely.")
    if v.get("extra_has_archive") is True:
        return _contradicts("An archive is stored after the end of the picture or video.")
    if v.get("wrong_checksums", 0) > 0:
        return _contradicts(f"{v['wrong_checksums']} parts of the file have a wrong checksum.")
    if v.get("contradictory_tables", 0) > 0:
        return _contradicts(f"{v['contradictory_tables']} tables of the video contradict themselves.")
    if v.get("complete") is not True or v.get("has_picture_data") is not True or v.get("extra_data") not in ("none", "padding", "pictures", "video"):
        return _uncertain("The file is incomplete, or holds data that was not recognised.")
    if v.get("bytes_between_parts", 0) > 0:
        return _uncertain(f"{v['bytes_between_parts']} bytes belong to no part of the file.")
    if v["extra_data"] in ("pictures", "video"):
        return _neutral("A picture or video is stored after the end. Many cameras store previews there.")
    return _supports("The parts of the file are complete, and no unexplained data was found.")


def _preview(v: Values) -> Reading | None:
    match v.get("result"):
        case "differs":
            mirrored = " It fits only as a mirror image." if v.get("mirrored") is True else ""
            return _contradicts(f"The picture differs from the preview stored in the file.{mirrored} "
                                "Cropping and some cameras also cause this.")
        case "matches":
            return _neutral("The compared part matches the preview stored in the file. Most programs update the "
                            "preview, so this is no sign that the picture is unedited.")
        case "no_thumbnail":
            return _neutral("The file holds no preview to compare with.")
    return _uncertain("The preview stored in the file could not be compared.")


def _copies(v: Values) -> Reading | None:
    if v.get("kind") == "pair":
        return _contradicts("Two areas of the picture look the same. Windows, patterns, letters and labels can really do so.")
    # A condition of the exception for this tool: these three always go with its result.
    shown = (f" Part with enough detail: {v.get('part_with_detail', 0):.0%}. Scale searched: "
             f"{v.get('scale_searched', 0):.0%}. Picture complete: {'yes' if v.get('picture_complete') else 'no'}.")
    if v.get("result") == "found":
        return _contradicts(f"{v.get('pair_count', 0)} pairs of areas look the same." + shown)
    if v.get("result") == "nothing_found" and v.get("picture_complete") is True and v.get("searched_part") == 1:
        return _neutral("No repeated area was found. This tool misses about 3 of 10 large copies, and nearly all in "
                        "smooth areas." + shown)
    return _uncertain("The picture could not be searched completely." + shown)


# ── Tool rules ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class ToolRule:
    """Trusted facts about one version of a tool. A new version starts without any."""

    strength: EvidenceStrength = EvidenceStrength.WEAK
    measured: frozenset[str] = frozenset()  # values that are counted or read directly, not estimated
    readings: Mapping[Kind, ReadingRule] = field(default_factory=dict)
    neural_detector: bool = False

    def __post_init__(self) -> None:
        if self.neural_detector and (self.strength is not EvidenceStrength.WEAK or self.measured):
            raise ValueError("a detector score is always weak")


_RULES: dict[tuple[str, str], ToolRule] = {
    ("read_metadata", "1.0.1"): ToolRule(readings={
        Kind.METADATA_CONSISTENCY: _dates, Kind.EDITING_SOFTWARE: _editor, Kind.PROVENANCE_MARK: _generator,
        Kind.RESAVING: _changed_later}),
    ("check_file_structure", "1.0.0"): ToolRule(
        readings={Kind.FILE_STRUCTURE: _structure},
        measured=frozenset({
            "container", "extra_bytes", "part_count", "progressive", "has_jfif", "has_exif", "has_xmp",
            "has_colour_profile", "has_photoshop_block", "has_content_credentials", "track_count", "fragmented",
            "fragment_count", "index_before_media", "edit_list_count", "frame_count", "key_frame_count"})),
    # Not among them: movie_seconds and video_track_seconds, which the file only states about itself.
    ("compare_thumbnail", "1.0.0"): ToolRule(
        readings={Kind.RESAVING: _preview}, measured=frozenset({"thumbnail_width", "thumbnail_height"})),
    ("find_copied_regions", "1.0.0"): ToolRule(readings={Kind.LOCAL_DUPLICATION: _copies}),
    ("inspect_frames", "1.0.0"): ToolRule(measured=frozenset({"brightness", "contrast"})),
}


@dataclass(frozen=True)
class ClaimPolicy:
    version: str
    rules: Mapping[tuple[str, str], ToolRule]

    def rule(self, tool_id: str, version: str) -> ToolRule:
        return self.rules.get((tool_id, version), _NO_RULE)

    def strength(self, tool_id: str, version: str) -> EvidenceStrength:
        return self.rule(tool_id, version).strength


_NO_RULE = ToolRule()
POLICY = ClaimPolicy(version="claims-1", rules=MappingProxyType(_RULES))


# ── Checks of a measurable property ──────────────────────────────────


def _is_number(value: Any) -> bool:
    return type(value) in (int, float)


def _holds(check: PropertyCheck, value: Any) -> bool | None:
    """Whether the comparison is true. None: the two cannot be compared."""
    expected = check.expected
    if _is_number(expected) and _is_number(value):
        match check.comparison:
            case Comparison.AT_LEAST:
                return value >= expected
            case Comparison.AT_MOST:
                return value <= expected
        # "60" means 60 to the nearest whole number, "29.97" to two decimals.
        digits = len(str(expected).partition(".")[2]) if type(expected) is float and expected % 1 else 0
        return round(value, digits) == expected
    if type(expected) is type(value) and check.comparison is Comparison.EQUALS:
        return value.casefold() == expected.casefold() if isinstance(value, str) else value == expected
    return None


def stated_in(check: PropertyCheck, quote: str) -> bool:
    """Whether the expected value is in the user's own words. A check must not put words in their mouth."""
    if _is_number(check.expected):
        numbers = re.findall(r"\d+(?:[.,]\d+)*", quote)
        as_floats = set()
        for text in numbers:
            plain = text.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", text) else text.replace(",", ".")
            if plain.count(".") <= 1:
                as_floats.add(float(plain))
        return float(check.expected) in as_floats
    if isinstance(check.expected, str):
        return re.search(rf"(?<!\w){re.escape(check.expected)}(?!\w)", quote, re.IGNORECASE) is not None
    return False


def same_value(check: PropertyCheck, value: Any) -> bool:
    """Whether the expected value is exactly this one."""
    return type(value) in (int, float, bool, str) and (
        _is_number(value) == _is_number(check.expected) and value == check.expected)


def describe(check: PropertyCheck) -> str:
    words = {Comparison.EQUALS: "equals", Comparison.AT_LEAST: "is at least", Comparison.AT_MOST: "is at most"}
    return f"{check.value_name} {words[check.comparison]} {check.expected}"


def compare(check: PropertyCheck, values: Values, rule: ToolRule) -> Reading | None:
    """Run a check on one record. The names of values are open; only trust in them is not."""
    if check.value_name not in values:
        return None
    if check.value_name not in rule.measured:
        return _uncertain(f"{check.value_name} is not a directly measured value of this tool.")
    value = values[check.value_name]
    holds = _holds(check, value)
    if holds is None:
        return _uncertain(f"{check.value_name} cannot be compared in this way.")
    place = f" at {values['time_s']} s" if "time_s" in values else ""
    text = f"Measured: {check.value_name} is {value}{place}. Checked only: {describe(check)}."
    return _supports(text) if holds else _contradicts(text)


# ── Which status the evidence allows ─────────────────────────────────


@dataclass(frozen=True)
class Item:
    """One accepted record, weighed for one objective."""

    weighed: WeighedEvidence
    group: str
    detector: bool = False


def allowed_statuses(kind: Kind, items: list[Item]) -> frozenset[ClaimStatus]:
    """Everything that may stand as the final status of an objective.

    Contradicted: one measured conflict, or one strong conflict, or two weak conflicts of
    different independence groups. Supporting evidence does not change this; it is shown.
    Supported: nothing may contradict it, not even a weak record that was not used.

    A detector score is a weak record like any other, and all detectors are one group. So it
    never contradicts alone. It also never supports: no score shows that a file is authentic.
    """
    allowed = {ClaimStatus.UNRESOLVED}
    if kind in (Kind.OUTSIDE_CONTEXT, Kind.OTHER):
        return frozenset(allowed)
    usable = [i for i in items if i.weighed.strength is not EvidenceStrength.CONTEXT]
    against = [i for i in usable if i.weighed.relation is Relation.CONTRADICTS]
    counted = [i for i in against if i.weighed.counted]
    if any(i.weighed.strength in _DECISIVE for i in counted) or len({i.group for i in counted}) >= 2:
        allowed.add(ClaimStatus.CONTRADICTED)
    if not against:
        confirming = {i.weighed.strength for i in usable
                      if i.weighed.counted and i.weighed.relation is Relation.SUPPORTS and not i.detector}
        if (kind is Kind.MEASURABLE_PROPERTY and EvidenceStrength.MEASURED in confirming) or (
                kind in CONSISTENCY_ONLY and confirming):
            allowed.add(ClaimStatus.SUPPORTED)
    return frozenset(allowed)


def confidence(kind: Kind, status: ClaimStatus, items: list[Item]) -> str | None:
    """In words, and only where a rule justifies it. There is no calibrated number yet."""
    if status is ClaimStatus.UNRESOLVED:
        return None
    strengths = {i.weighed.strength for i in items if i.weighed.counted}
    if EvidenceStrength.MEASURED in strengths and kind is Kind.MEASURABLE_PROPERTY:
        return "High, but only for the measured value that was compared."
    if status is ClaimStatus.SUPPORTED:
        return "Limited: this shows consistency, and the checked data can be edited."
    if strengths & _DECISIVE:
        return "Moderate to high: it rests on a measured value or a finding of a tool that met its targets."
    return "Low: it rests on weak findings of different kinds."
