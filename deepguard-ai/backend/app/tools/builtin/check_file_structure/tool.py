"""Reports how a file is built. These are plain facts, not signs of editing by themselves.

Extra data after a picture is common in camera files: previews, short videos and maker
data are stored there. So this tool names what it finds and does not judge.

A fact is reported as absent only if the part of the file where it would stand was read.
Otherwise it is left out, or its value is "unknown".
"""

import re
import struct
from collections import Counter

from app.media.file_parts import (
    MAX_PARTS,
    Damaged,
    read_jpeg,
    read_mp4,
    read_png,
    read_webp,
)

# The example tables of the JPEG standard for brightness and colour, in stored order.
_BRIGHTNESS = (16, 11, 12, 14, 12, 10, 16, 14, 13, 14, 18, 17, 16, 19, 24, 40, 26, 24, 22, 22, 24, 49, 35, 37, 29, 40,
               58, 51, 61, 60, 57, 51, 56, 55, 64, 72, 92, 78, 64, 68, 87, 69, 55, 56, 80, 109, 81, 87, 95, 98, 103,
               104, 103, 62, 77, 113, 121, 112, 100, 120, 92, 101, 103, 99)
_COLOUR = (17, 18, 18, 24, 21, 24, 47, 26, 26, 47, 99, 66, 56, 66) + (99,) * 50

_FRAME_HEADERS = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_NOT_VIDEO = (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis")  # pictures
_MOST_CANDIDATES = 1000  # places in extra data that are checked for a picture or video
_MOST_FRAME_ENTRIES = 1_000_000  # about 9 hours of a phone video
_VIDEO_BLOCKS = {"ftyp", "styp", "moov", "mdat", "moof", "mfra", "free", "skip", "wide", "uuid", "sidx", "ssix", "prft",
                 "emsg", "meta", "pdin", "pnot", "PICT", "udta"}
_C2PA_BLOCK = bytes.fromhex("d8fec3d61b0e483c92975828877ec481")


# ── JPEG compression tables ──────────────────────────────────────────


def _table_for(quality: int, standard: tuple[int, ...] = _BRIGHTNESS) -> list[int]:
    scale = 5000 // quality if quality < 50 else 200 - 2 * quality
    return [min(255, max(1, (v * scale + 50) // 100)) for v in standard]


def _quality(table: list[int]) -> tuple[int, bool]:
    """The nearest quality setting of the common encoder, and whether the table is exactly that."""
    distances = {q: sum(abs(a - b) for a, b in zip(table, _table_for(q), strict=True)) for q in range(1, 101)}
    best = min(distances, key=lambda q: (distances[q], -q))
    return best, distances[best] == 0


def _compression(segments: list[tuple[int, bytes]]) -> dict:
    """From the tables that the picture itself refers to, in whatever order they are stored."""
    tables: dict[int, list[int]] = {}
    for content in (c for m, c in segments if m == 0xDB):
        at = 0
        while at < len(content):
            wide, number = content[at] >> 4, content[at] & 15
            size = 128 if wide else 64
            if at + 1 + size > len(content):
                break
            if not wide:
                tables.setdefault(number, list(content[at + 1:at + 65]))
            at += 1 + size
    header = next((c for m, c in segments if m in _FRAME_HEADERS), b"")
    used = [header[at + 2] for at in range(6, len(header) - 2, 3)]  # one table number for each colour part
    if not used or used[0] not in tables:
        return {}
    quality, standard = _quality(tables[used[0]])
    colour = _table_for(quality, _COLOUR)
    return {"quality_estimate": quality, "standard_table": standard and all(
        tables.get(number) == colour for number in used[1:3])}


# ── Data after the end ───────────────────────────────────────────────


def _is_jpeg(data: bytes, at: int) -> bool:
    """Whether a JPEG with proper headers starts here."""
    at, header = at + 2, False
    for _ in range(200):
        for _ in range(16):  # filling, kept short because the file decides its length
            at += data[at:at + 2] == b"\xff\xff"
        if at + 4 > len(data) or data[at] != 0xFF:
            return False
        if data[at + 1] == 0xDA:
            return header
        header |= data[at + 1] in _FRAME_HEADERS
        at += 2 + max(2, int.from_bytes(data[at + 2:at + 4], "big"))
    return False


def _zip(data: bytes) -> tuple[int, int] | None:
    """Start and end of a ZIP file, by the index at its end."""
    index = data.rfind(b"PK\x05\x06")
    if index >= 0 and index + 22 <= len(data):
        size, position = struct.unpack_from("<II", data, index + 12)
        start = index - size - position
        if start >= 0 and data[start:start + 4] == b"PK\x03\x04" and data[index - size:index - size + 4] == b"PK\x01\x02":
            return start, index + 22
    return None


def _is_video(data: bytes, at: int) -> bool:
    """Whether an MP4 file starts 4 bytes before its name `ftyp`, with a proper first block."""
    if at < 4 or data[at + 4:at + 8] in _NOT_VIDEO:
        return False
    size = int.from_bytes(data[at - 4:at], "big")
    return 16 <= size <= min(1024, len(data) - at + 4) and size % 4 == 0 and re.fullmatch(
        rb"[ -~]{4}", data[at + 4:at + 8]) is not None


def _extra(rest: bytes) -> dict:
    """Everything that is recognised, by its own headers and not by a word that it contains."""
    if not rest:
        return {"extra_bytes": 0, "extra_data": "none"}
    if not rest.strip(b"\x00") or not rest.strip(b"\xff"):
        return {"extra_bytes": len(rest), "extra_data": "padding"}
    archive = _zip(rest)

    def seen(pattern: bytes, check) -> bool:
        for n, found in enumerate(re.finditer(pattern, rest)):
            if n >= _MOST_CANDIDATES:
                return False
            inside = archive is not None and archive[0] <= found.start() < archive[1]  # belongs to the archive
            if not inside and check(rest, found.start()):
                return True
        return False

    kinds = {"pictures": seen(rb"\xff\xd8\xff", _is_jpeg) or seen(rb"\x89PNG\r\n\x1a\n", lambda *_: True),
             "video": seen(rb"ftyp", _is_video),
             "archive": archive is not None or rest.startswith((b"PK\x03\x04", b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07"))}
    names = [name for name, there in kinds.items() if there]
    return {"extra_bytes": len(rest), "extra_data": "several" if len(names) > 1 else names[0] if names else "other",
            **{f"extra_has_{name}": there for name, there in kinds.items()}}


def _end(data: bytes, end: int | None, picture: bool) -> dict:
    if end is None:  # where the extra data would begin is not known
        return {"complete": False, "has_picture_data": picture, "extra_bytes": 0, "extra_data": "unknown"}
    return {"complete": picture, "has_picture_data": picture, **_extra(data[end:])}


# ── Pictures ─────────────────────────────────────────────────────────


def _known(facts: dict[str, bool], everything: bool) -> dict:
    """An absent block is only reported if every place for it was read."""
    return {name: there for name, there in facts.items() if there or everything}


_MARKER = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")


def _between(data: bytes) -> int:
    """Bytes before the picture data that belong to no block. The reader jumps over them."""
    at, stray = 2, 0
    while found := _MARKER.search(data, at):
        stray += len(data[at:found.start()].strip(b"\xff"))
        marker, at = data[found.start() + 1], found.start() + 2
        if marker in (0xDA, 0xD9):
            break
        if marker not in (0x01, 0xD8):
            at += max(2, int.from_bytes(data[at:at + 2], "big"))
    return stray


def _jpeg(data: bytes) -> dict:
    jpeg = read_jpeg(data)
    names = {(0xE0, b"JFIF"): "has_jfif", (0xE1, b"Exif"): "has_exif", (0xE1, b"http://ns.adobe.com/xap"): "has_xmp",
             (0xE2, b"ICC_PROFILE"): "has_colour_profile", (0xED, b"Photoshop"): "has_photoshop_block"}
    facts = {field: any(m == marker and c.startswith(start) for m, c in jpeg.segments)
             for (marker, start), field in names.items()}
    facts["has_content_credentials"] = any(
        m == 0xEB and c.startswith(b"JP") and b"jumb" in c[:64] and b"c2pa" in c[:128] for m, c in jpeg.segments)
    frame = any(m in _FRAME_HEADERS for m, _ in jpeg.segments)
    facts["progressive"] = any(m == 0xC2 for m, _ in jpeg.segments)
    headers = jpeg.scans > 0 or jpeg.end is not None  # all of them come before the picture data
    values = _known(facts, headers) | _end(data, jpeg.end, frame and jpeg.scans > 0) | _compression(jpeg.segments)
    values["part_count"] = len(jpeg.segments)
    if headers:
        values["bytes_between_parts"] = _between(data)
    return values


def _chunks(data: bytes) -> dict:
    is_png = data[:4] == b"\x89PNG"
    parts = read_png(data) if is_png else read_webp(data)
    if len(parts.items) >= MAX_PARTS:
        raise Damaged("too many parts")
    names = {name for name, _ in parts.items}
    picture = {"IHDR", "IDAT"} <= names if is_png else bool(names & {"VP8 ", "VP8L", "ANMF"})
    values = _end(data, parts.end, picture) | {"part_count": len(parts.items)} | _known({
        "has_exif": bool(names & {"eXIf", "EXIF"}),
        "has_xmp": "XMP " in names or any(c.startswith(b"XML:com.adobe.xmp") for n, c in parts.items if n == "iTXt"),
        "has_colour_profile": bool(names & {"iCCP", "ICCP"}),
        "has_content_credentials": bool(names & {"caBX", "C2PA"})}, parts.end is not None)
    if is_png:  # WebP has no checksums
        values["wrong_checksums"] = parts.wrong_checksums
    return values


# ── Videos ───────────────────────────────────────────────────────────


def _duration(content: bytes) -> float | None:
    """From mvhd or mdhd. Zero and all ones mean that the length is not stated."""
    try:
        long = content[0] == 1
        scale, length = struct.unpack_from(">IQ" if long else ">II", content, 20 if long else 12)
    except (struct.error, IndexError):
        return None
    return length / scale if scale and 0 < length < (2**40 if long else 2**32 - 1) else None


def _blocks(data: bytes) -> tuple[int | None, bool]:
    """Where the video ends, and whether a block is cut off. The end is None if it cannot be known."""
    at, seen = 0, set()
    for _ in range(MAX_PARTS):
        media = "moov" in seen and bool(seen & {"mdat", "moof"})  # what follows may be extra
        if at + 8 > len(data):
            return at, at < len(data) and not media
        size, kind = struct.unpack_from(">I4s", data, at)
        name, head = kind.decode("latin-1"), 8
        if media and (name not in _VIDEO_BLOCKS or name == "ftyp"):
            return at, False
        if size == 1 and at + 16 <= len(data):
            size, head = struct.unpack_from(">Q", data, at + 8)[0], 16
        elif size == 0:  # reaches to the end of the file, wherever that is
            return None, False
        if size < head or at + size > len(data):
            return at, True
        seen.add(name)
        at += size
    raise Damaged("too many parts")


def _listed(content: bytes, entry: int) -> tuple[int, bool]:
    """Entries that a table really holds, and whether its stated number is true."""
    stated, room = int.from_bytes(content[4:8], "big"), max(0, len(content) - 8) // entry
    return min(stated, room), stated <= room


def _frames(table: bytes, sizes: bytes | None) -> dict:
    """Runs of frames with the same length."""
    if (len(table) - 8) // 8 > _MOST_FRAME_ENTRIES:
        return {"frame_table": "too_large"}
    count, right = _listed(table, 8)
    lengths: Counter[int] = Counter()
    for frames, length in struct.iter_unpack(">II", table[8:8 + 8 * count]):
        lengths[length] += frames
    total = sum(lengths.values())
    if not right or (sizes is not None and int.from_bytes(sizes[8:12], "big") != total):
        return {"frame_table": "contradictory"}
    values = {"frame_table": "read", "frame_count": total, "frame_length_count": len(lengths)}
    if total:
        usual = max(lengths, key=lambda length: (lengths[length], -length))
        values["unusual_frame_lengths"] = sum(n for d, n in lengths.items() if abs(d - usual) > usual / 2)
    return values


def _mp4(data: bytes) -> dict:
    end, cut = _blocks(data)
    boxes, whole = read_mp4(data[:end] if end is not None and not cut else data)
    if len(boxes) >= MAX_PARTS:
        raise Damaged("too many parts")
    paths = [b.path for b in boxes]
    first = {p: at for at, p in reversed(list(enumerate(paths)))}

    def content(box) -> bytes:
        return data[box.start:box.end]

    video = next((b.track for b in boxes if b.path == "moov/trak/mdia/hdlr" and content(b)[8:12] == b"vide"), None)
    mine = {b.path.rpartition("/")[2]: b for b in boxes if video and b.track == video}
    picture = "moov" in first and any(b.path == "mdat" and b.end > b.start for b in boxes)
    values: dict = {"part_count": len(boxes), "track_count": paths.count("moov/trak"), "fragmented": "moof" in first,
                    "has_picture_data": picture}
    if end is not None:
        values |= {"complete": whole and not cut and picture} | (
            {"extra_bytes": 0, "extra_data": "unknown"} if cut else _extra(data[end:]))
    elif not (whole and picture):
        values["complete"] = False
    if picture:
        values["index_before_media"] = first["moov"] < first["mdat"]
    values |= _known({"has_content_credentials": any(
        b.path == "uuid" and data[b.start:b.start + 16] == _C2PA_BLOCK for b in boxes)}, whole and not cut)
    values["filled_free_bytes"] = sum(
        b.end - b.start for b in boxes if b.path in ("free", "skip") and content(b).strip(b"\x00"))
    if "moov" not in first:
        return values

    wrong = 0
    if "elst" in mine:
        edits = content(mine["elst"])
        values["edit_list_count"], right = _listed(edits, 20 if edits[:1] == b"\x01" else 12)
        wrong += not right
    elif video:
        values["edit_list_count"] = 0
    if "stss" in mine:
        values["key_frame_count"], right = _listed(content(mine["stss"]), 4)
        wrong += not right
    if values["fragmented"]:  # the index then holds no frames, or only some of them
        values |= {"frame_table": "in_fragments", "fragment_count": paths.count("moof")}
    else:
        movie = next((_duration(content(b)) for b in boxes if b.path == "moov/mvhd"), None)
        track = _duration(content(mine["mdhd"])) if "mdhd" in mine else None
        values |= {name: round(length, 3) for name, length in (
            ("movie_seconds", movie), ("video_track_seconds", track)) if length is not None}
        values |= _frames(content(mine["stts"]), content(mine["stsz"]) if "stsz" in mine else None) if (
            "stts" in mine) else {"frame_table": "not_present"}
        wrong += values["frame_table"] == "contradictory"
    values["contradictory_tables"] = wrong
    return values


def run(context):
    data = context.media.read_bytes()
    kind, read = ("mp4", _mp4) if data[4:8] == b"ftyp" else ("jpeg", _jpeg) if data[:2] == b"\xff\xd8" else (
        "png" if data[:4] == b"\x89PNG" else "webp", _chunks)
    try:
        values = {"result": "read", **read(data)}
    except Damaged as error:
        values = {"result": "too_many_parts" if "too many" in str(error) else "unreadable"}
    return {"observations": [{"values": {"container": kind, **values}}]}
