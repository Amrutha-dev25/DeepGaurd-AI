"""Small generated files with exactly known content, for the forensic tool tests.

Nothing here is a real photo. Pictures are random shapes and texture, so that a test can
say with certainty what was edited and what was not.
"""

import struct
import zlib

import cv2
import numpy as np

# ── Pictures ─────────────────────────────────────────────────────────


def picture(seed: int = 1, width: int = 960, height: int = 720) -> np.ndarray:
    """A scene of shapes over natural-looking texture. The same seed gives the same picture."""
    random = np.random.default_rng(seed)
    image = np.zeros((height, width, 3), np.float32)
    for cells, strength in ((4, 60), (12, 35), (40, 20), (160, 12)):
        coarse = random.normal(0, 1, (cells * height // width + 2, cells + 2, 3)).astype(np.float32)
        image += strength * cv2.resize(coarse, (width, height), interpolation=cv2.INTER_CUBIC)
    image = np.clip(image + 120, 0, 255).astype(np.uint8)
    for _ in range(60):
        colour = tuple(int(c) for c in random.integers(0, 255, 3))
        x, y, size = int(random.integers(0, width)), int(random.integers(0, height)), int(random.integers(8, 60))
        if random.random() < 0.5:
            cv2.circle(image, (x, y), size // 2, colour, -1, cv2.LINE_AA)
        else:
            corners = (np.array([x, y]) + random.integers(-size, size, (4, 2))).astype(np.int32)
            cv2.fillPoly(image, [cv2.convexHull(corners)], colour, cv2.LINE_AA)
    noise = random.normal(0, 3, image.shape)
    return np.clip(image + noise, 0, 255).astype(np.uint8)


def jpeg(image: np.ndarray, quality: int = 85) -> bytes:
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    assert ok
    return data.tobytes()


def with_copy(image: np.ndarray, source=(100, 120), target=(600, 400), size=140, turn=0, scale=1.0) -> np.ndarray:
    """Copy an oval area. Positions are the left and top edge."""
    (x, y), (tx, ty) = source, target
    patch = image[y:y + size, x:x + size].copy()
    if turn or scale != 1:
        patch = cv2.warpAffine(patch, cv2.getRotationMatrix2D((size / 2, size / 2), turn, scale), (size, size),
                               borderMode=cv2.BORDER_REFLECT)
    oval = np.zeros((size, size), np.uint8)
    cv2.circle(oval, (size // 2, size // 2), size // 2 - 1, 255, -1)
    result = image.copy()
    result[ty:ty + size, tx:tx + size][oval > 0] = patch[oval > 0]
    return result


# ── EXIF and other parts ─────────────────────────────────────────────

MAKE, MODEL, SOFTWARE, MODIFIED = 0x010F, 0x0110, 0x0131, 0x0132
TAKEN, DIGITIZED, MAKER_NOTE, LATITUDE = 0x9003, 0x9004, 0x927C, 0x0002


def exif(main=None, photo=None, gps=None, thumbnail: bytes | None = None, order: str = "<") -> bytes:
    """An EXIF block with exactly these fields. Text and bytes only, besides the links between folders."""
    main, folders = dict(main or {}), []

    def folder(fields: dict, start: int, following: int = 0) -> bytes:
        head, body = struct.pack(order + "H", len(fields)), b""
        after = start + 2 + 12 * len(fields) + 4
        for tag, value in sorted(fields.items()):
            if isinstance(value, int):
                head += struct.pack(order + "HHII", tag, 4, 1, value)
                continue
            kind, raw = (2, value.encode() + b"\x00") if isinstance(value, str) else (7, value)
            inline = raw.ljust(4, b"\x00") if len(raw) <= 4 else struct.pack(order + "I", after + len(body))
            head += struct.pack(order + "HHI", tag, kind, len(raw)) + inline
            body += raw if len(raw) > 4 else b""
        return head + struct.pack(order + "I", following) + body

    def size(fields: dict) -> int:
        return len(folder(fields, 0))

    for tag, fields in ((0x8769, photo), (0x8825, gps)):
        if fields:
            main[tag] = 0
            folders.append((tag, fields))
    at = 8 + size(main)
    for tag, fields in folders:
        main[tag] = at
        at += size(fields)
    preview = {0x0201: 0, 0x0202: len(thumbnail)} if thumbnail else None
    result = folder(main, 8, at if preview else 0)
    for tag, fields in folders:
        result += folder(fields, main[tag])
    if preview:
        preview[0x0201] = at + size(preview)
        result += folder(preview, at) + thumbnail
    return {"<": b"II", ">": b"MM"}[order] + struct.pack(order + "HI", 42, 8) + result


def add_segment(data: bytes, marker: int, content: bytes) -> bytes:
    """Put a JPEG segment directly after the start of the file."""
    return data[:2] + bytes([0xFF, marker]) + struct.pack(">H", len(content) + 2) + content + data[2:]


def add_exif(data: bytes, block: bytes) -> bytes:
    return add_segment(data, 0xE1, b"Exif\x00\x00" + block)


def add_xmp(data: bytes, text: str) -> bytes:
    return add_segment(data, 0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + text.encode())


def thumbnail_of(image: np.ndarray, width: int = 160, height: int = 120) -> bytes:
    return jpeg(cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA), 80)


def png(image: np.ndarray, **texts: str) -> bytes:
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    data, extra = encoded.tobytes(), b""
    for key, value in texts.items():
        content = b"tEXt" + key.encode() + b"\x00" + value.encode()
        extra += struct.pack(">I", len(content) - 4) + content + struct.pack(">I", zlib.crc32(content))
    return data[:33] + extra + data[33:]  # after the first chunk


def webp(image: np.ndarray) -> bytes:
    ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, 80])
    assert ok
    return data.tobytes()


# ── Videos ───────────────────────────────────────────────────────────


def moving_frames(count: int = 150, seed: int = 3, width: int = 320, height: int = 180, still: bool = False) -> list:
    """One take: a slow pan over a scene, while two balls move on uneven paths."""
    scene = picture(seed, 960, 540)
    frames = []
    for n in range(count):
        x = 0 if still else round(150 + 140 * np.sin(n / 60) + n / 3)
        frame = scene[60:60 + height, x:x + width].copy()
        for k, speed in enumerate((0.071, 0.113)):
            centre = (round(width * (0.5 + 0.4 * np.sin(n * speed + k))), round(height * (0.5 + 0.35 * np.cos(n * speed * 1.7))))
            cv2.circle(frame, centre, 14, (30, 60, 220) if k else (240, 240, 40), -1, cv2.LINE_AA)
        frames.append(frame)
    return frames


def save_video(path, frames: list, rate: float = 25.0):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), rate, (frames[0].shape[1], frames[0].shape[0]))
    for frame in frames:
        writer.write(frame)
    writer.release()
    return path


def box(kind: str, content: bytes) -> bytes:
    return struct.pack(">I", len(content) + 8) + kind.encode("latin-1") + content


def mp4_bytes(seconds=3_800_000_000, frame_lengths=((100, 40),), edits=1, camera="", index_first=True,
              fragmented=False, track_seconds: int | None = None) -> bytes:
    """An MP4 index without playable media: exact values for the structure and metadata tests."""
    frames = sum(n for n, _ in frame_lengths)
    length = sum(n * d for n, d in frame_lengths)

    def header(extra: bytes, when: int, stated: int) -> bytes:
        return struct.pack(">IIIII", 0, when, when, 1000, stated) + extra

    stbl = box("stbl", box("stts", struct.pack(">II", 0, len(frame_lengths)) + b"".join(
        struct.pack(">II", n, d) for n, d in frame_lengths)) + box("stss", struct.pack(">II", 0, 3) + b"\x00" * 12)
        + box("stsz", struct.pack(">III", 0, 10, frames)))
    media = box("mdia", box("mdhd", header(b"\x00" * 4, track_seconds or seconds, length))
                + box("hdlr", b"\x00" * 8 + b"vide" + b"\x00" * 13) + box("minf", stbl))
    track = box("trak", box("edts", box("elst", struct.pack(">II", 0, edits) + b"\x00" * 12 * edits)) + media)
    about = box("udta", box("\xa9mak", struct.pack(">HH", len(camera), 0) + camera.encode())) if camera else b""
    moov = box("moov", box("mvhd", header(b"\x00" * 80, seconds, length)) + track + about)
    mdat, start = box("mdat", b"\x01" * 100), box("ftyp", b"isom\x00\x00\x02\x00isom")
    rest = box("moof", b"\x00" * 8) + mdat if fragmented else mdat
    return start + (moov + rest if index_first else rest + moov)
