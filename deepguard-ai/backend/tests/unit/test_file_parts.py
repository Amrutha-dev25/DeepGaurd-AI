"""Reading JPEG, PNG, WebP, EXIF and MP4 parts, with a focus on files that lie about lengths."""

import struct

import numpy as np
import pytest

from app.media.file_parts import (
    Damaged,
    exif_block,
    read_exif,
    read_jpeg,
    read_mp4,
    read_png,
    read_webp,
)
from tests import media_samples as s

PICTURE = s.picture(1, 200, 150)


def test_the_end_of_a_jpeg_is_found_despite_an_inner_picture():
    data = s.add_exif(s.jpeg(PICTURE), s.exif({s.MAKE: "A"}, thumbnail=s.thumbnail_of(PICTURE, 80, 60)))
    parsed = read_jpeg(data + b"after")
    assert parsed.end == len(data) and parsed.scans == 1


@pytest.mark.parametrize("read,data", [(read_jpeg, b"GIF89a"), (read_png, b"\xff\xd8"), (read_webp, b"RIFF1234WAVE"),
                                       (read_exif, b""), (read_exif, b"II+\x00\x08\x00\x00\x00")])
def test_another_format_is_refused(read, data):
    with pytest.raises(Damaged):
        read(data)


@pytest.mark.parametrize("order", ["<", ">"])
def test_exif_folders_and_thumbnail(order):
    preview = s.thumbnail_of(PICTURE, 80, 60)
    seen = read_exif(s.exif({s.MAKE: "Acme"}, {s.TAKEN: "2026:01:01 00:00:00"}, {s.LATITUDE: b"x" * 24}, preview, order))
    assert seen.main[s.MAKE] == "Acme" and seen.photo[s.TAKEN].startswith("2026") and s.LATITUDE in seen.gps
    assert seen.thumbnail == preview


def test_exif_is_found_in_every_image_format():
    block = s.exif({s.MAKE: "Acme"})
    chunk = b"eXIf" + block
    png = s.png(PICTURE)
    import zlib

    with_chunk = png[:33] + struct.pack(">I", len(block)) + chunk + struct.pack(">I", zlib.crc32(chunk)) + png[33:]
    webp = s.webp(PICTURE)
    content = webp[12:] + b"EXIF" + struct.pack("<I", len(block)) + block + b"\x00" * (len(block) % 2)
    with_part = b"RIFF" + struct.pack("<I", len(content) + 4) + b"WEBP" + content
    for data in (s.add_exif(s.jpeg(PICTURE), block), with_chunk, with_part):
        assert read_exif(exif_block(data)).main == {s.MAKE: "Acme"}
    assert exif_block(png) is exif_block(webp) is exif_block(s.jpeg(PICTURE)) is None


@pytest.mark.parametrize("change", [
    lambda b: b[:4] + b"\xff\xff\xff\x7f" + b[8:], lambda b: b[:8] + b"\xff\xff" + b[10:], lambda b: b[:15],
])
def test_exif_with_wrong_positions_does_no_harm(change):
    try:
        read_exif(change(s.exif({s.MAKE: "Acme Camera"}, {s.TAKEN: "x" * 20})))
    except Damaged:
        pass


def test_an_exif_folder_that_points_to_itself_ends():
    block = bytearray(s.exif({0x8769: 8}))
    assert read_exif(bytes(block)).photo == read_exif(bytes(block)).main


@pytest.mark.parametrize("size", [0, 1, 7, 2**31, 2**32 - 1])
def test_mp4_boxes_with_wrong_sizes_end(size):
    data = s.mp4_bytes()
    at = data.index(b"moov") - 4
    boxes, whole = read_mp4(data[:at] + struct.pack(">I", size) + data[at + 4:])
    assert boxes[0].path == "ftyp" and (whole is False or size == 0)


def test_mp4_boxes_have_paths_and_tracks():
    boxes, whole = read_mp4(s.mp4_bytes())
    assert whole and [b.path for b in boxes if "/" not in b.path] == ["ftyp", "moov", "mdat"]
    assert {b.track for b in boxes if b.path.startswith("moov/trak")} == {1}


def test_random_changes_never_cause_other_errors():
    random = np.random.default_rng(0)
    samples = [(read_jpeg, s.add_exif(s.jpeg(PICTURE), s.exif({s.MAKE: "A"}))), (read_png, s.png(PICTURE, a="b")),
               (read_webp, s.webp(PICTURE)), (read_mp4, s.mp4_bytes(camera="A")),
               (read_exif, s.exif({s.MAKE: "Acme"}, {s.TAKEN: "x" * 20}, {s.LATITUDE: b"y" * 24}, b"z" * 50))]
    for read, good in samples:
        for _ in range(150):
            data = bytearray(good[:int(random.integers(1, len(good) + 1))] if random.random() < 0.3 else good)
            for at in random.integers(0, len(data), 8):
                data[at] = int(random.integers(0, 256))
            try:
                read(bytes(data))
            except Damaged:
                pass
