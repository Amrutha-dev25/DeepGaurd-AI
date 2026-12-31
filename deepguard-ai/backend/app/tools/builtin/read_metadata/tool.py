"""Reads descriptive fields that a file carries about itself.

All of these can be edited or removed with free programs. Agreement proves nothing, and
missing fields are normal: most messaging apps and websites remove them.

A fact is reported as false only if every place that this tool knows for it could be
read. Otherwise it is left out, and the coverage of its group is "partial".
"""

import html
import re
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from app.media.file_parts import (
    Damaged,
    Exif,
    exif_block,
    read_exif,
    read_jpeg,
    read_mp4,
    read_png,
    read_webp,
)

_EDITORS = ("photoshop", "gimp", "lightroom", "affinity", "snapseed", "picsart", "canva", "pixelmator", "facetune",
            "paint.net", "photoscape", "capcut", "inshot", "premiere", "final cut", "davinci", "after effects")
_GENERATORS = ("stable diffusion", "midjourney", "dall-e", "dall·e", "comfyui", "firefly", "dreamstudio", "invokeai")
_XMP_JPEG = b"http://ns.adobe.com/xap/1.0/\x00"
_XMP_JPEG_MORE = b"http://ns.adobe.com/xmp/extension/\x00"
_XMP_MP4 = bytes.fromhex("be7acfcb97a942e89c71999491e3afac")
_MADE_WITH = re.compile(r"(?i)\b(?:created|made|edited|generated) (?:with|by|in|using) ([^\n]{1,60})")  # such as GIMP's own comment
_DATE = re.compile(r"(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)")
_SAME_SECONDS = 2

# A small file can hold a text that unpacks to gigabytes. These limits hold for any file.
_MOST_TEXT = 1024 * 1024  # bytes of one text that are searched, and the most that one text may unpack to
_MOST_TEXTS = 100  # text parts of one file
_MOST_UNPACKED = 4 * 1024 * 1024  # bytes that all texts of one file may unpack to
_CUT_COMMENT = 64  # file_parts keeps this much of an EXIF comment, 8 bytes of it for its encoding
_MOST_SHOWN = 500  # characters of a text that are reported

# States of a source of metadata
_READ, _NONE, _DAMAGED, _PARTLY, _NOT = "read", "not_present", "damaged", "partly_read", "not_inspected"


@dataclass
class Found:
    """What one file says, and which sources could be read."""

    text: dict[str, str] = field(default_factory=dict)
    programs: list[str] = field(default_factory=list)  # all texts that can name a program
    facts: dict[str, bool] = field(default_factory=dict)
    dates: dict[str, datetime] = field(default_factory=dict)
    exif: str = _NONE
    xmp: str = _NONE
    parts: str = _NONE  # text parts of a PNG, comments of a JPEG, tags of a video
    source: str = "not_declared"  # what the XMP says about generated content
    unread_dates: bool = False
    unread_text: bool = False
    cut_comment: bool = False  # the rest of an EXIF comment could name a program

    def show(self, name: str, text: object) -> None:
        if isinstance(text, str) and text.strip("\x00 \r\n\t"):
            self.text.setdefault(name, text.strip("\x00 \r\n\t"))

    def comment(self, text: str) -> None:
        """Free text. It names a program only in words such as "Created with ..."."""
        self.show("comment", text)
        self.programs += _MADE_WITH.findall(text[:_MOST_TEXT])


# ── Texts ────────────────────────────────────────────────────────────


def _names(words: tuple[str, ...], texts: list[str]) -> bool:
    """Whole words only: "Canvas" does not name Canva."""
    joined = "\n".join(texts).lower()
    return any(re.search(rf"(?<![^\W\d_]){re.escape(word)}(?![^\W\d_])", joined) for word in words)


def _decoded(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _unpacked(raw: bytes, room: int) -> tuple[bytes, str]:
    """At most `room` bytes, however much the data would unpack to."""
    unpacker = zlib.decompressobj()
    try:
        data = unpacker.decompress(raw, max(1, room))
    except zlib.error:
        return b"", _DAMAGED
    return data, _READ if unpacker.eof else _PARTLY


def _png_texts(items: list[tuple[str, bytes]]) -> tuple[list[tuple[str, bytes]], str]:
    """Key and content of the text parts tEXt, zTXt and iTXt, and how well they could be read."""
    texts, state, room = [], _NONE, _MOST_UNPACKED
    parts = [(kind, content) for kind, content in items if kind in ("tEXt", "zTXt", "iTXt")]
    for kind, content in parts[:_MOST_TEXTS]:
        key, separator, rest = content.partition(b"\x00")
        packed, now = kind == "zTXt", _READ
        if kind == "zTXt":
            now, rest = (_READ if rest[:1] == b"\x00" else _DAMAGED), rest[1:]
        elif kind == "iTXt":  # flag, method, language and translated key come before the text
            packed, method, fields = rest[:1] == b"\x01", rest[1:2], rest[2:].split(b"\x00", 2)
            if len(fields) < 3 or rest[:1] not in (b"\x00", b"\x01") or (packed and method != b"\x00"):
                now, rest = _DAMAGED, b""
            else:
                rest = fields[2]
        if not separator:
            now = _DAMAGED
        if now == _READ and packed:
            rest, now = _unpacked(rest, min(_MOST_TEXT, room)) if room > 0 else (b"", _PARTLY)
            room -= len(rest)
        if len(rest) > _MOST_TEXT:
            rest, now = rest[:_MOST_TEXT], _PARTLY
        if now != _DAMAGED:
            texts.append((key.decode("latin-1").lower(), rest))
        state = _worst(state, now)
    return texts, _worst(state, _PARTLY) if len(parts) > _MOST_TEXTS else state


def _worst(one: str, two: str) -> str:
    return max(one, two, key=(_NONE, _READ, _PARTLY, _NOT, _DAMAGED).index)


def _describes_generation(key: str, content: bytes) -> bool:
    """The settings that common image generators store, not just any text with such a key."""
    if key == "parameters":
        return re.search(rb"(?i)\bsteps:\s*\d+", content) is not None
    if key in ("prompt", "workflow"):
        return re.search(rb"\"class_type\"\s*:|\"last_node_id\"\s*:", content) is not None
    return False


def _read_xmp(found: Found, xmp: bytes, state: str) -> None:
    if len(xmp) > _MOST_TEXT:
        xmp, state = xmp[:_MOST_TEXT], _PARTLY
    found.xmp = state
    if not xmp:
        return
    creator = re.search(rb"CreatorTool\s*=\s*(?:\"([^\"]{1,300})\"|'([^']{1,300})')|CreatorTool\s*>([^<]{1,300})<", xmp)
    if creator:
        tool = html.unescape(next(g for g in creator.groups() if g).decode("utf-8", "replace"))
        found.programs.append(tool)
        found.show("creator_tool", tool)
    found.facts["has_edit_history"] = b"xmpMM:History" in xmp or b"stEvt:action" in xmp
    found.facts["has_location"] = found.facts.get("has_location", False) or b"GPSLatitude" in xmp
    labels = {bool(part) for part in re.findall(rb"(?i)(compositeWith)?trainedAlgorithmicMedia", xmp)}
    found.source = "generated" if False in labels else "partly_generated" if labels else "not_declared"
    found.unread_dates |= re.search(rb"CreateDate|ModifyDate|DateCreated|DateTimeOriginal", xmp) is not None
    found.unread_text |= re.search(rb"dc:(description|title|creator|rights)", xmp) is not None


# ── Images ───────────────────────────────────────────────────────────


def _date(text: object) -> datetime | None:
    found = _DATE.match(text) if isinstance(text, str) else None
    try:
        return datetime(*map(int, found.groups()), tzinfo=UTC) if found else None
    except ValueError:
        return None  # such as 0000:00:00, which some cameras write


def _read_exif(found: Found, data: bytes) -> None:
    block = exif_block(data)
    if block is None:
        return
    try:
        exif = read_exif(block)
        # A link to a folder that could not be read
        lost = (0x8769 in exif.main and not exif.photo) or (0x8825 in exif.main and not exif.gps)
        found.exif = _PARTLY if lost else _READ
    except Damaged:
        exif, found.exif = Exif(), _DAMAGED
    comment = exif.photo.get(0x9286)
    if isinstance(comment, bytes):
        text = comment[8:].decode("latin-1").replace("\x00", "")  # UTF-16 puts a zero beside each Latin letter
        found.comment(text)
        if len(comment) >= _CUT_COMMENT:  # there may be more. An empty beginning names no program
            found.unread_text = True
            found.cut_comment = bool(text.strip())
    for name, value in (("make", exif.main.get(0x010F)), ("model", exif.main.get(0x0110)),
                        ("lens", exif.photo.get(0xA434)), ("software", exif.main.get(0x0131)),
                        ("description", exif.main.get(0x010E)), ("artist", exif.main.get(0x013B)),
                        ("copyright", exif.main.get(0x8298))):
        found.show(name, value)
    if isinstance(exif.main.get(0x0131), str):
        found.programs.append(exif.main[0x0131])
    found.facts |= {"has_maker_note": 0x927C in exif.photo, "has_location": 0x0002 in exif.gps,
                    "has_exposure": 0x829A in exif.photo or 0x829D in exif.photo}
    dates = {"taken": _date(exif.photo.get(0x9003)), "digitized": _date(exif.photo.get(0x9004)),
             "modified": _date(exif.main.get(0x0132))}
    found.dates |= {name: d for name, d in dates.items() if d}


def _from_jpeg(data: bytes) -> Found:
    found, jpeg = Found(), read_jpeg(data)
    whole = jpeg.end is not None or jpeg.scans > 0  # metadata comes before the picture
    _read_exif(found, data)
    blocks = [c for marker, c in jpeg.segments if marker == 0xE1]
    xmp = [c.removeprefix(_XMP_JPEG) for c in blocks if c.startswith(_XMP_JPEG)]
    more = any(c.startswith(_XMP_JPEG_MORE) for c in blocks)
    _read_xmp(found, b"".join(xmp), _PARTLY if more else _READ if xmp else _NONE)
    comments = [c for marker, c in jpeg.segments if marker == 0xFE]
    for content in comments[:_MOST_TEXTS]:
        found.comment(_decoded(content))
    found.parts = _PARTLY if len(comments) > _MOST_TEXTS else _READ if comments else _NONE
    if any(marker == 0xED and b"8BIM\x04\x04" in c for marker, c in jpeg.segments):
        found.parts, found.unread_text = _NOT, True  # IPTC fields
    return found if whole else _cut_off(found)


def _from_png(data: bytes) -> Found:
    found, png = Found(), read_png(data)
    _read_exif(found, data)
    texts, state = _png_texts(png.items)
    xmp = [content for key, content in texts if key == "xml:com.adobe.xmp"]
    named_xmp = any(c.startswith(b"XML:com.adobe.xmp") for kind, c in png.items if kind == "iTXt")
    _read_xmp(found, b"".join(xmp), state if named_xmp else _NONE)
    found.parts = state
    for key, content in texts:
        if key == "software":
            found.programs.append(_decoded(content))
        if key in ("parameters", "prompt", "workflow"):
            settings = _describes_generation(key, content)
            found.facts["has_generation_settings"] = found.facts.get("has_generation_settings", False) or settings
            found.show("generation_settings" if settings else "embedded_note", _decoded(content))
        if key == "comment":
            found.comment(_decoded(content))
        name = {"software": "software", "description": "description", "author": "artist",
                "copyright": "copyright"}.get(key)
        if name:
            found.show(name, _decoded(content))
        found.unread_dates |= key == "creation time"
    found.unread_dates |= any(kind == "tIME" for kind, _ in png.items)
    return found if png.end is not None else _cut_off(found)


def _from_webp(data: bytes) -> Found:
    found, webp = Found(), read_webp(data)
    _read_exif(found, data)
    xmp = [content for kind, content in webp.items if kind == "XMP "]
    _read_xmp(found, b"".join(xmp), _READ if xmp else _NONE)
    return found if webp.end is not None else _cut_off(found)


def _cut_off(found: Found) -> Found:
    """The file ends too early, so what was not seen may have been in the missing part."""
    for source in ("exif", "xmp", "parts"):
        setattr(found, source, _worst(getattr(found, source), _PARTLY))
    return found


# ── Videos ───────────────────────────────────────────────────────────


def _from_mp4(data: bytes) -> Found:
    found, (boxes, whole) = Found(exif=_NOT), read_mp4(data)
    names = {"\xa9mak": "make", "\xa9mod": "model", "\xa9swr": "software", "\xa9too": "software"}
    xmp, location = [], False
    for box in boxes:
        last = box.path.rpartition("/")[2]
        content = data[box.start:min(box.end, box.start + 300)]
        if last in names:
            found.show(names[last], content[4:].decode("utf-8", "replace"))
            found.parts = _worst(found.parts, _READ)
            if names[last] == "software":
                found.programs.append(content[4:].decode("utf-8", "replace"))
        location |= last == "\xa9xyz"
        if last == "uuid" and content[:16] == _XMP_MP4:
            xmp.append(data[box.start + 16:min(box.end, box.start + 17 + _MOST_TEXT)])
        elif last == "XMP_":
            xmp.append(data[box.start:min(box.end, box.start + 1 + _MOST_TEXT)])
        elif last == "meta":  # tags of Apple, Android and many programs, in a form that is not read here
            found.parts, found.unread_dates, found.unread_text = _NOT, True, True
        if last in ("mvhd", "mdhd") and len(content) >= 20:
            seconds = int.from_bytes(content[4:12] if content[0] == 1 else content[4:8], "big")
            if 0 < seconds < 2**33:  # counted from 1904; 0 means not set
                name = "movie" if last == "mvhd" else f"track_{box.track}"
                found.dates[name] = datetime(1904, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)
    found.facts["has_location"] = location
    _read_xmp(found, b"".join(xmp[:4])[:_MOST_TEXT + 1], _PARTLY if len(xmp) > 4 else _READ if xmp else _NONE)
    if not whole:
        found.xmp, found.parts = _worst(found.xmp, _PARTLY), _worst(found.parts, _PARTLY)
    return found


# ── Result ───────────────────────────────────────────────────────────


def _report(found: Found, group: str, is_video: bool) -> tuple[dict, dict[str, str]]:
    exif_ok = is_video or found.exif in (_READ, _NONE)
    xmp_ok, parts_ok = found.xmp in (_READ, _NONE), found.parts in (_READ, _NONE)
    values: dict = {}
    shown: list[str] = []

    def covered(name: str, everything: bool) -> bool:
        values[f"{name}_coverage"] = "complete" if everything else "partial"
        return everything

    def state(name: str, true: bool, known: bool) -> None:
        if true or known:  # otherwise nobody looked everywhere, and "false" would be a guess
            values[name] = true

    if group in ("camera", "all"):
        shown += ["make", "model", "lens"]
        known = covered("camera", exif_ok and xmp_ok and (parts_ok or not is_video))
        state("has_camera_name", "make" in found.text or "model" in found.text, known)
        state("has_location", found.facts.get("has_location", False), known)
        if not is_video:  # videos have no such fields that this tool could look for
            state("has_maker_note", found.facts.get("has_maker_note", False), exif_ok)
            state("has_exposure", found.facts.get("has_exposure", False), exif_ok)
    if group in ("software", "all"):
        shown += ["software", "creator_tool", "generation_settings", "embedded_note"]
        known = covered("software", exif_ok and xmp_ok and parts_ok and not found.cut_comment)
        state("names_editor", _names(_EDITORS, found.programs), known)
        state("names_generator", _names(_GENERATORS, found.programs) or found.source != "not_declared"
              or found.facts.get("has_generation_settings", False), known)
        state("has_edit_history", found.facts.get("has_edit_history", False), xmp_ok)
        if found.source != "not_declared" or xmp_ok:
            values["declared_source"] = found.source
    if group in ("text", "all"):
        shown += ["description", "artist", "copyright", "comment"]
        covered("text", exif_ok and xmp_ok and parts_ok and not found.unread_text)
    if group in ("dates", "all"):
        covered("dates", exif_ok and xmp_ok and parts_ok and not found.unread_dates)
        values["date_count"] = len(found.dates)
        if len(found.dates) > 1:
            gap = int((max(found.dates.values()) - min(found.dates.values())).total_seconds())
            values |= {"dates_agree": gap <= _SAME_SECONDS, "largest_date_gap_s": gap}
        if "taken" in found.dates and "modified" in found.dates:
            later = (found.dates["modified"] - found.dates["taken"]).total_seconds()
            values["modified_after_taken"] = later > _SAME_SECONDS

    untrusted = {name: found.text[name][:_MOST_SHOWN] for name in shown if name in found.text}
    values["shortened_texts"] = sum(len(found.text[name]) > _MOST_SHOWN for name in untrusted)
    if "date_count" in values:
        untrusted |= {f"date_{k}": d.strftime("%Y-%m-%d %H:%M:%S") for k, d in found.dates.items() if k in (
            "taken", "digitized", "modified", "movie", "track_1", "track_2")}
    return values, untrusted


def run(context):
    data = context.media.read_bytes()
    group, is_video = context.arguments["group"], data[4:8] == b"ftyp"
    read = (_from_mp4 if is_video else _from_jpeg if data[:2] == b"\xff\xd8" else
            _from_png if data[:4] == b"\x89PNG" else _from_webp)
    try:
        found = read(data)
    except Damaged:
        return {"observations": [{"values": {"result": "unreadable", "group": group}}]}
    values, untrusted = _report(found, group, is_video)
    states = {found.exif, found.xmp, found.parts} if not is_video else {found.xmp, found.parts}
    if untrusted or values.get("date_count") or any(v is True for k, v in values.items() if k != "dates_agree"):
        result = "found"
    elif states & {_DAMAGED, _PARTLY}:
        result = "unreadable"
    elif "partial" in values.values():
        result = "not_fully_inspected"
    else:
        result = "none_found"
    return {"observations": [{"values": {
        "result": result, "group": group, "exif_status": found.exif, "xmp_status": found.xmp,
        "text_status": found.parts, **values}, "untrusted_text": untrusted}]}
