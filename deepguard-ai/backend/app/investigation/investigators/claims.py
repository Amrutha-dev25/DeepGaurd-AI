"""What the user's words claim, as far as two claims can contradict each other.

This is reading of key words, not understanding. So it is careful in one direction: a claim
that is unclear, limited to a part of the picture, or about something else says nothing here.
A conflict can be missed, but two claims that can both be true should not be linked.
"""

import re
from dataclasses import dataclass

from app.investigation.models import ConflictReason as Reason

_FILE = r"(?:photo|photograph|picture|image|video|file|clip|footage|recording|movie)"
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
           "december")

# With one of these, the sentence does not simply say that something is so.
_UNCLEAR = re.compile(r"\b(?:maybe|perhaps|may (?:have|be|not)|might|could|possibly|probably|if|whether|unless|except|think|believe|unsure|"
                      r"not sure|says?|said|claims?|claimed|originally|converted|almost|about|around|nearly|roughly)\b")
_NO_DOUBT = re.compile(r"\b(?:no doubt|not only|without (?:a |any )?doubt)\b")
_NOT = re.compile(r"\b(?:not|never|no|nobody|none|without)\b")
# The claim is about a part, or about another file.
_PARTLY = re.compile(r"\b(?:first|second|third|last|other|another|parts?|some|half|section|segment|background|foreground|sky|"
                     r"face|audio|sound|thumbnail|preview|frame|lens|screenshot|copy)\b")
# Words that do not limit a sentence about the whole file.
_PLAIN = set("""a an the it its this that is are was were be been being has have had and really truly completely totally
    entirely fully in any at all ever way or of by does do did anyone anybody not never no nobody none without actually simply just
    photo photograph picture image video file clip footage recording movie original raw""".split())

_EDIT = r"(?:edited|altered|changed|modified|manipulated|retouched|photoshopped|doctored|tampered)"
_EDITS = r"(?:edits?|editing|changes|alterations?|retouching|manipulation)"
_AI = r"(?:ai|artificial intelligence|midjourney|dall-?e|stable diffusion)"
_BY_AI = re.compile(rf"\b{_AI}[- ](?:generated|made|created)\b|\b(?:generated|made|created) (?:by|with|using) (?:an )?{_AI}\b")
_REAL = re.compile(rf"\ba (?:real|genuine|actual) {_FILE}\b")
_CAPTURED = re.compile(r"\b(?:taken|shot|filmed|recorded|captured|photographed)\b")
_FORMATS = {"jpg": "jpeg", "tif": "tiff"}
_FORMAT = re.compile(r"\b(jpe?g|png|webp|mp4|heic|gif|tiff?|bmp|mov|avi)\b")
_ONE_TAKE = re.compile(r"\b(?:(?:one|a single|single|one single|one continuous) take|uncut|unbroken)\b")
_CUTS = re.compile(r"\b(?:(?:jump )?cuts|spliced|splices|(?:two|three|several|multiple|many) takes)\b")
_NUMBER = re.compile(
    r"(?:(at least|at most|more than|less than|over|under|up to) )?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?) ?"
    r"(frames (?:per|a) second|fps|frames?|seconds?|minutes?)\b")
_SIZE = re.compile(r"\b(\d{3,5}) ?(?:x|\u00d7|by) ?(\d{3,5})\b")
_YEAR = re.compile(r"\b((?:19|20)\d\d)\b")
_MONTH = re.compile(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?)?({'|'.join(_MONTHS)})\b(?: (\d{{1,2}})(?:st|nd|rd|th)?\b(?!\d))?")
_SPAN = re.compile(r"\b(?:since|between|until|before|after|from \w+ to)\b")

# Word in a claim: maker, and the model if the word names one.
_DEVICES = {
    "iphone": ("apple", "iphone"), "ipad": ("apple", "ipad"), "apple": ("apple",), "canon": ("canon",), "nikon": ("nikon",),
    "sony": ("sony",), "samsung": ("samsung",), "galaxy": ("samsung",), "google pixel": ("google",), "gopro": ("gopro",),
    "fujifilm": ("fujifilm",), "huawei": ("huawei",), "xiaomi": ("xiaomi",), "oneplus": ("oneplus",), "leica": ("leica",),
    "panasonic": ("panasonic",), "olympus": ("olympus",), "motorola": ("motorola",),
}
_DEVICE = re.compile(rf"\b({'|'.join(sorted(_DEVICES, key=len, reverse=True))}|pixel(?= \d))\b(?: (\d+))?")
_TAKEN_WITH = re.compile(
    rf"{_CAPTURED.pattern}[^,]*?\b(?:on|with|from|by|using)\b|\b(?:straight|directly|direct) (?:from|out of)\b|"
    rf"\b(?:which|what|whose) (?:phone|camera|device|smartphone)\b")
_ANY_DEVICE = re.compile(rf"{_DEVICE.pattern}|\b(?:phone|camera|smartphone|device)\b")


@dataclass(frozen=True)
class Claim:
    """One thing that a part of a statement says. `holds` is False if it is denied."""

    topic: str
    value: tuple = ()
    holds: bool = True


def _plain(text: str) -> str:
    text = text.lower().replace("\u2019", "'").replace("n't", " not").replace("'s ", " is ")
    return _NO_DOUBT.sub(" ", " ".join(text.split()))


def _whole_file(clause: str, *also: str) -> bool:
    """Whether the clause is only about the file as a whole. `also` holds the words of the claim itself."""
    clause = re.sub(rf"\b(?:my|our|his|her|their) (?={_FILE}\b)", "", clause)
    for pattern in also:
        clause = re.sub(pattern, " ", clause)
    return set(re.findall(r"[a-z0-9]+", clause)) <= _PLAIN


def about_a_device(part: str) -> bool:
    """Whether it says, or asks, which camera or phone took the file."""
    text = _plain(part)
    return any(_TAKEN_WITH.search(c) and _ANY_DEVICE.search(c) for c in _clauses(text)) or bool(
        re.search(rf"(?:{_DEVICE.pattern}) {_FILE}\b", text))


def _clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r",(?!\d{3}\b)|;|\band\b|\bbut\b|\bthen\b", text) if c.strip()]


def read(part: str) -> tuple[Claim, ...]:
    """Everything in one sentence that another claim could contradict."""
    text = _plain(part)
    if _UNCLEAR.search(text):
        return ()
    found = []
    for clause in _clauses(text):
        found += [c for reader in (_edited, _generated, _takes, _format, _quantity) if (c := reader(clause, text))]
        if _CAPTURED.search(clause) or "straight" in clause or "direct" in clause or _DEVICE.search(clause):
            found += [c for reader in (_date, _device) if (c := reader(clause, text))]
    # A sentence that says both is unclear itself.
    return tuple(c for c in dict.fromkeys(found) if not any(_clash(c, other) for other in found))


def _edited(clause: str, text: str) -> Claim | None:
    un = re.search(r"\b(?:un-?(?:edited|altered|modified|retouched|touched))\b", clause)
    denied = bool(_NOT.search(clause))
    if un or re.search(rf"\b(?:no|without) (?:any )?{_EDITS}\b", clause) or (denied and re.search(rf"\b{_EDIT}\b", clause)):
        if un and denied:
            return None
        # "Nobody edited it" rules out every edit. "I did not edit it" and "The face was not edited" do not.
        whole = _whole_file(clause, r"\bun-?\w+\b", rf"\b{_EDIT}\b", rf"\b{_EDITS}\b")
        return Claim("edited", (), False) if whole else None
    done = re.search(rf"\b(?:was|is|were|been|got) (?:\w+ly )?{_EDIT}\b|\b{_EDIT} (?:it|this|in|with|using)\b|^{_EDIT}\b", clause)
    about = re.search(rf"\b(?:it|this|{_FILE})\b", text)
    return Claim("edited") if done and about and not re.search(r"\b(?:other|another|first|second)\b", clause) else None


def _generated(clause: str, text: str) -> Claim | None:
    if _BY_AI.search(clause):
        whole = _whole_file(clause, _BY_AI.pattern)
        return Claim("generated", (), not _NOT.search(clause)) if whole else None
    return Claim("generated", (), False) if _REAL.search(clause) and not _NOT.search(clause) else None


def _takes(clause: str, text: str) -> Claim | None:
    one, cut = _ONE_TAKE.search(clause), _CUTS.search(clause)
    if bool(one) == bool(cut) or not _whole_file(
            clause, _ONE_TAKE.pattern, _CUTS.pattern, _CAPTURED.pattern, r"\b(?:contains|with|several|many|from)\b"):
        return None
    return Claim("one_take", (), bool(one) != bool(_NOT.search(clause)))


def _format(clause: str, text: str) -> Claim | None:
    names = {_FORMATS.get(f, f) for f in _FORMAT.findall(text)}
    if len(names) != 1 or not _FORMAT.search(clause) or not _whole_file(clause, _FORMAT.pattern, r"\b(?:format|type)\b"):
        return None
    return Claim("format", tuple(names), not _NOT.search(clause))


def _quantity(clause: str, text: str) -> Claim | None:
    filler = (r"\b(?:runs?|lasts?|long|with|for|duration|length|resolution|size|rate|contains|measures|pixels?|exactly)\b",)
    if sizes := _SIZE.findall(text):
        if len(sizes) == 1 and _SIZE.search(clause) and _whole_file(clause, _SIZE.pattern, *filler):
            return Claim("size", tuple(sorted(map(int, sizes[0]))), not _NOT.search(clause))
        return None
    number = _NUMBER.search(clause)
    if not number or not _whole_file(clause, _NUMBER.pattern, *filler):
        return None
    bound, digits, unit = number[1], number[2].replace(",", ""), number[3]
    topic = ("frame_rate" if ("second" in unit and "frame" in unit) or unit == "fps" else
             "frame_count" if unit.startswith("frame") else "duration")
    value = float(digits)
    # "30" can stand for 29.97. Only numbers of frames are exact.
    margin = 0.0 if topic == "frame_count" else 0.5 * 10 ** -len(digits.partition(".")[2])
    factor = 60 if unit.startswith("minute") else 1
    low, high = (value - margin) * factor, (value + margin) * factor
    if bound in ("at least", "more than", "over"):
        low, high = low if bound == "at least" else low + (1 if topic == "frame_count" else 0), float("inf")
    elif bound:
        low, high = 0.0, high - (1 if topic == "frame_count" and bound in ("less than", "under") else 0)
    return Claim(topic, (low, high), not _NOT.search(clause))


def _date(clause: str, text: str) -> Claim | None:
    years = set(_YEAR.findall(text))
    months = [m for m in _MONTH.finditer(text) if m[2] != "may" or m[1] or m[3] or re.search(r"\b(?:in|of) may\b|may \d{4}", text)]
    if len(years) > 1 or len({m[2] for m in months}) > 1 or not (years or months):
        return None
    if _NOT.search(clause) or _SPAN.search(text) or _PARTLY.search(clause) or not _CAPTURED.search(clause):
        return None
    if not (_YEAR.search(clause) or any(m[2] in clause for m in months)):
        return None
    month = months[0] if months else None
    day = (month[1] or month[3]) if month else None
    return Claim("date", (next(iter(years), None), month[2] if month else None, int(day) if day else None))


def _device(clause: str, text: str) -> Claim | None:
    def named(match: re.Match) -> tuple[str, ...]:
        return (*_DEVICES.get(match[1], ("google",)), *([match[2]] if match[2] and match[1] == "iphone" else []))

    devices = {named(m) for m in _DEVICE.finditer(text)}
    if len(devices) != 1 or not _DEVICE.search(clause) or not about_a_device(clause) or _PARTLY.search(clause):
        return None
    if _NOT.search(clause) and re.search(r"\b(?:my|our|his|her|their)\b", clause):
        return None  # "not taken with my iPhone": perhaps with another one
    return Claim("device", next(iter(devices)), not _NOT.search(clause))


# ── Two claims together ──────────────────────────────────────────────

_EXCLUSIVE = {"format": Reason.DIFFERENT_FORMATS, "size": Reason.DIFFERENT_NUMBERS, "frame_rate": Reason.DIFFERENT_NUMBERS,
              "frame_count": Reason.DIFFERENT_NUMBERS, "duration": Reason.DIFFERENT_NUMBERS, "date": Reason.DIFFERENT_DATES,
              "device": Reason.DIFFERENT_DEVICES}


def _differ(a: Claim, b: Claim) -> bool:
    if a.topic in ("frame_rate", "frame_count", "duration"):
        return a.value[1] < b.value[0] or b.value[1] < a.value[0]  # the two ranges do not meet
    if a.topic == "date":
        return any(x and y and x != y for x, y in zip(a.value, b.value, strict=True))
    if a.topic == "device":  # "Apple" and "iPhone 13" fit, "iPhone 13" and "iPhone 15" do not
        return any(x != y for x, y in zip(a.value, b.value, strict=False))
    return a.value != b.value


def _denies(no: Claim, yes: Claim) -> bool:
    """Whether everything that `yes` allows is ruled out by `no`."""
    if no.topic in ("frame_rate", "frame_count", "duration"):
        return no.value[0] <= yes.value[0] and yes.value[1] <= no.value[1]
    return yes.value[:len(no.value)] == no.value


def _clash(a: Claim, b: Claim) -> Reason | None:
    if {a.topic, b.topic} == {"generated", "device"}:
        return Reason.GENERATED_OR_TAKEN if a.holds and b.holds else None
    if a.topic != b.topic:
        return None
    if a.holds and b.holds:
        return _EXCLUSIVE.get(a.topic) if _differ(a, b) else None
    if a.holds != b.holds:
        yes, no = (a, b) if a.holds else (b, a)
        return Reason.OPPOSITE if _denies(no, yes) else None
    return None


def conflict(first: tuple[Claim, ...], second: tuple[Claim, ...]) -> tuple[str, Reason] | None:
    """Why two parts cannot both be true, and what it is about. None: no reason was found."""
    for b in second:
        for a in first:
            if reason := _clash(a, b):
                return b.topic, reason
    return None
