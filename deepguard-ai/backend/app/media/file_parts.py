"""Reads how a file is built: JPEG, PNG, WebP and MP4 parts, and EXIF fields.

Pure Python, no decoding of pictures. Every length in a file is checked, because a
damaged or hostile file can claim anything. It covers what the forensic tools need and
far less than a program such as ffprobe.
"""

import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any

MAX_PARTS = 100_000


class Damaged(ValueError):
    """The file breaks its own format at a point where reading cannot go on."""


# ── JPEG ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Jpeg:
    segments: list[tuple[int, bytes]]  # marker and content, up to the first picture data
    scans: int
    end: int | None  # position after the first picture, or None if its end is missing


_NEXT_MARKER = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")


def read_jpeg(data: bytes) -> Jpeg:
    if data[:2] != b"\xff\xd8":
        raise Damaged("not a JPEG")
    position, segments, scans = 2, [], 0
    while len(segments) + scans < MAX_PARTS:
        found = _NEXT_MARKER.search(data, position)
        if not found or found.start() + 2 > len(data):
            return Jpeg(segments, scans, None)
        marker, position = data[found.start() + 1], found.start() + 2
        if marker == 0xD9:
            return Jpeg(segments, scans, position)
        if marker in (0x01, 0xD8):
            continue
        if position + 2 > len(data):
            return Jpeg(segments, scans, None)
        size = int.from_bytes(data[position:position + 2], "big")
        if size < 2 or position + size > len(data):
            return Jpeg(segments, scans, None)
        if marker == 0xDA:
            scans += 1
        else:
            segments.append((marker, data[position + 2:position + size]))
        position += size
    raise Damaged("too many parts")


# ── PNG and WebP ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class Chunks:
    items: list[tuple[str, bytes]]
    end: int | None
    wrong_checksums: int = 0


def read_png(data: bytes) -> Chunks:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise Damaged("not a PNG")
    position, items, wrong = 8, [], 0
    while position + 12 <= len(data) and len(items) < MAX_PARTS:
        size = int.from_bytes(data[position:position + 4], "big")
        end = position + 12 + size
        if end > len(data):
            break
        kind, content = data[position + 4:position + 8], data[position + 8:end - 4]
        wrong += zlib.crc32(kind + content) != int.from_bytes(data[end - 4:end], "big")
        items.append((kind.decode("latin-1"), content))
        position = end
        if kind == b"IEND":
            return Chunks(items, position, wrong)
    return Chunks(items, None, wrong)


def read_webp(data: bytes) -> Chunks:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise Damaged("not a WebP")
    stop = 8 + int.from_bytes(data[4:8], "little")
    position, items = 12, []
    while position + 8 <= min(stop, len(data)) and len(items) < MAX_PARTS:
        size = int.from_bytes(data[position + 4:position + 8], "little")
        if position + 8 + size > len(data):
            return Chunks(items, None)
        items.append((data[position:position + 4].decode("latin-1"), data[position + 8:position + 8 + size]))
        position += 8 + size + size % 2
    return Chunks(items, stop if stop <= len(data) else None)


# ── EXIF ─────────────────────────────────────────────────────────────


def exif_block(data: bytes) -> bytes | None:
    """The EXIF data of a JPEG, PNG or WebP."""
    if data[:2] == b"\xff\xd8":
        return next((c[6:] for m, c in read_jpeg(data).segments if m == 0xE1 and c[:6] == b"Exif\x00\x00"), None)
    if data[:4] == b"\x89PNG":
        return next((c for name, c in read_png(data).items if name == "eXIf"), None)
    block = next((c for name, c in read_webp(data).items if name == "EXIF"), None)
    return block.removeprefix(b"Exif\x00\x00") if block else None


_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}


@dataclass
class Exif:
    main: dict[int, Any] = field(default_factory=dict)
    photo: dict[int, Any] = field(default_factory=dict)
    gps: dict[int, Any] = field(default_factory=dict)
    preview: dict[int, Any] = field(default_factory=dict)  # the folder that describes the thumbnail
    thumbnail: bytes | None = None


def read_exif(block: bytes) -> Exif:
    order = {b"II": "<", b"MM": ">"}.get(block[:2])
    if order is None or len(block) < 8 or struct.unpack(order + "H", block[2:4])[0] != 42:
        raise Damaged("not an EXIF block")

    def folder(position: int) -> tuple[dict[int, Any], int]:
        if not 8 <= position <= len(block) - 2:
            raise Damaged("an EXIF folder lies outside the block")
        count = struct.unpack_from(order + "H", block, position)[0]
        fields: dict[int, Any] = {}
        for n in range(count):
            at = position + 2 + 12 * n
            if at + 12 > len(block):
                break
            tag, kind, items = struct.unpack_from(order + "HHI", block, at)
            size = _SIZES.get(kind, 0) * items
            start = at + 8 if size <= 4 else struct.unpack_from(order + "I", block, at + 8)[0]
            if size and start + size <= len(block):
                fields[tag] = _value(block[start:start + size], kind, order)
        after = position + 2 + 12 * count
        following = struct.unpack_from(order + "I", block, after)[0] if after + 4 <= len(block) else 0
        return fields, following

    result = Exif()
    result.main, following = folder(struct.unpack_from(order + "I", block, 4)[0])
    for tag, name in ((0x8769, "photo"), (0x8825, "gps")):
        if isinstance(result.main.get(tag), int):
            try:
                setattr(result, name, folder(result.main[tag])[0])
            except Damaged:
                pass  # the other fields are still worth reading
    if following:
        try:
            result.preview = folder(following)[0]
        except Damaged:
            pass
        start, size = result.preview.get(0x0201), result.preview.get(0x0202)
        if isinstance(start, int) and isinstance(size, int) and 0 < size <= len(block) - start:
            result.thumbnail = block[start:start + size]
    return result


def _value(raw: bytes, kind: int, order: str) -> Any:
    if kind == 2:
        return raw.split(b"\x00")[0].decode("utf-8", "replace").strip()
    if kind in (3, 4, 9):
        numbers = struct.unpack(f"{order}{len(raw) // _SIZES[kind]}{'?HI'[kind - 2] if kind < 9 else 'i'}", raw)
        return numbers[0] if len(numbers) == 1 else numbers[:64]
    return raw[:64]  # only its presence matters


# ── MP4 ──────────────────────────────────────────────────────────────

_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"udta"}


@dataclass(frozen=True)
class Box:
    path: str  # such as moov/trak/mdia/mdhd
    start: int  # of its content
    end: int
    track: int  # 0 outside a track


def read_mp4(data: bytes) -> tuple[list[Box], bool]:
    """All boxes in file order, and whether every length was plausible."""
    boxes: list[Box] = []
    whole = True
    tracks = 0

    def walk(position: int, stop: int, parent: str, track: int) -> None:
        nonlocal whole, tracks
        while position + 8 <= stop and len(boxes) < MAX_PARTS:
            size, kind = struct.unpack_from(">I4s", data, position)
            header = 8
            if size == 1 and position + 16 <= stop:
                size, header = struct.unpack_from(">Q", data, position + 8)[0], 16
            elif size == 0:
                size = stop - position
            if size < header or position + size > stop:
                whole = False
                return
            path = f"{parent}{kind.decode('latin-1')}"
            here = track
            if path == "moov/trak":
                tracks += 1
                here = tracks
            boxes.append(Box(path, position + header, position + size, here))
            if kind in _CONTAINERS and path.count("/") < 8:
                walk(position + header, position + size, f"{path}/", here)
            position += size
        if position != stop and stop - position >= 8:
            whole = False

    walk(0, len(data), "", 0)
    return boxes, whole
