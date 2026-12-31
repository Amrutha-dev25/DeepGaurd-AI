"""Known edits, and untouched videos, for the tools that read MP4 files."""

import struct
import time

import pytest

from app.media.file_parts import read_mp4
from tests import media_samples as s
from tests.forensic_tool_helpers import use

RATE = 25.0
FRAMES = s.moving_frames()
AT = 50  # every edit happens here, at 2.0 seconds

EDITS = {
    "freeze": FRAMES[:AT] + [FRAMES[AT]] * 15 + FRAMES[AT:],
    "cut": FRAMES[:AT] + FRAMES[AT + 30:],
    "repeat": FRAMES[:AT + 30] + FRAMES[AT:],
}


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    folder, made = tmp_path_factory.mktemp("videos"), {}

    def make(name, frames):
        if name not in made:
            made[name] = s.save_video(folder / f"{name}.mp4", frames, RATE)
        return made[name]

    return make


# ── check_file_structure and read_metadata ───────────────────────────


def structure(**parts):
    [seen] = use("check_file_structure", s.mp4_bytes(**parts))
    return seen.values


def test_the_structure_of_a_regular_video():
    values = structure()
    assert (values["container"], values["complete"], values["fragmented"], values["index_before_media"]) == (
        "mp4", True, False, True)
    assert (values["frame_count"], values["frame_length_count"], values["unusual_frame_lengths"]) == (100, 1, 0)
    assert values["movie_seconds"] == values["video_track_seconds"] == 4.0
    assert values["edit_list_count"] == 1 and values["key_frame_count"] == 3


@pytest.mark.parametrize("parts,field,value", [
    ({"edits": 3}, "edit_list_count", 3), ({"index_first": False}, "index_before_media", False),
    ({"fragmented": True}, "fragmented", True), ({"frame_lengths": ((50, 40), (1, 900), (50, 40))}, "unusual_frame_lengths", 1),
    ({"frame_lengths": ((50, 40), (50, 41))}, "frame_length_count", 2),
    ({"frame_lengths": ((50, 40), (50, 41))}, "unusual_frame_lengths", 0),  # normal for phones
])
def test_planted_structure_facts_are_reported(parts, field, value):
    assert structure(**parts)[field] == value


def raw_structure(data: bytes) -> dict:
    [seen] = use("check_file_structure", data)
    return seen.values


WHOLE = s.mp4_bytes()


@pytest.mark.parametrize("index_first", [True, False])
@pytest.mark.parametrize("extra,kind", [
    pytest.param(b"hidden message", "other", id="text"), pytest.param(b"abc", "other", id="three bytes"),
    pytest.param(b"\x00" * 500, "padding", id="zeros"), pytest.param(s.box("zzzz", b"secret" * 99), "other", id="unknown block"),
    pytest.param(WHOLE, "video", id="second video"), pytest.param(s.jpeg(s.picture(1, 64, 64)), "pictures", id="picture"),
])
def test_data_after_a_video_is_found(index_first, extra, kind):
    values = raw_structure(s.mp4_bytes(index_first=index_first) + extra)
    assert (values["complete"], values["extra_bytes"], values["extra_data"]) == (True, len(extra), kind)
    assert values["track_count"] == 1, "a second video is not mixed with the first"


def test_a_regular_video_has_no_extra_data(video):
    for data in (WHOLE, video("plain", FRAMES).read_bytes(), WHOLE + s.box("free", b"\x00" * 50) + s.box("uuid", b"x" * 20)):
        values = raw_structure(data)
        assert (values["complete"], values["extra_data"], values["contradictory_tables"]) == (True, "none", 0)
        assert values["frame_table"] == "read" and values["filled_free_bytes"] == 0


def test_text_in_a_block_marked_as_unused_is_counted():
    assert raw_structure(WHOLE + s.box("free", b"secret"))["filled_free_bytes"] == 6


@pytest.mark.parametrize("cut", [60, 5])
def test_what_a_cut_off_video_may_have_lost_is_unknown(cut):
    values = raw_structure(WHOLE[:-cut])
    assert (values["complete"], values["extra_data"]) == (False, "unknown") and "has_content_credentials" not in values


def test_an_open_ended_video_gives_no_answer_about_its_end():
    at = WHOLE.index(b"mdat") - 4
    values = raw_structure(WHOLE[:at] + b"\x00\x00\x00\x00" + WHOLE[at + 4:])
    assert not {"complete", "extra_bytes", "extra_data"} & set(values) and values["has_picture_data"]


@pytest.mark.parametrize("without", ["mdat", "moov"])
def test_a_video_without_media_or_index_is_not_complete(without):
    values = raw_structure(WHOLE.replace(without.encode(), b"free"))
    assert values["complete"] is False and values["has_picture_data"] is False


def test_a_fragmented_video_does_not_claim_to_be_empty():
    values = raw_structure(s.mp4_bytes(fragmented=True, frame_lengths=()))
    assert (values["frame_table"], values["fragment_count"]) == ("in_fragments", 1)
    assert not {"frame_count", "frame_length_count", "movie_seconds", "video_track_seconds"} & set(values)


def changed(name: bytes, offset: int, content: bytes) -> dict:
    at = WHOLE.index(name) + 4 + offset
    return raw_structure(WHOLE[:at] + content + WHOLE[at + len(content):])


def test_an_unknown_length_is_left_out():
    assert "movie_seconds" not in changed(b"mvhd", 16, b"\xff" * 4) and "movie_seconds" not in changed(b"mvhd", 16, bytes(4))
    assert "video_track_seconds" not in changed(b"mdhd", 16, b"\xff" * 4)


def test_numbers_that_cannot_be_true_are_not_repeated():
    values = changed(b"elst", 4, b"\xff" * 4)
    assert (values["edit_list_count"], values["contradictory_tables"]) == (1, 1)
    values = changed(b"stss", 4, b"\xff" * 4)
    assert (values["key_frame_count"], values["contradictory_tables"]) == (3, 1)
    for values in (changed(b"stts", 8, b"\xff" * 4), changed(b"stts", 4, b"\xff" * 4)):
        assert values["frame_table"] == "contradictory" and values["contradictory_tables"] == 1 and "frame_count" not in values


def test_many_different_frame_lengths_take_little_time():
    """Work once grew with the square of their number: 100,000 took more than 30 seconds."""
    started = time.perf_counter()
    values = raw_structure(s.mp4_bytes(frame_lengths=[(1, n + 1) for n in range(80_000)]))
    assert values["frame_length_count"] == values["frame_count"] == 80_000
    assert time.perf_counter() - started < 15


def test_an_absurd_frame_table_is_not_read():
    from app.tools.builtin.check_file_structure import tool

    values = tool._frames(bytes(8 * (tool._MOST_FRAME_ENTRIES + 2)), None)
    assert values == {"frame_table": "too_large"}


def test_content_credentials_in_a_video():
    block = s.box("uuid", bytes.fromhex("d8fec3d61b0e483c92975828877ec481") + b"x")
    assert raw_structure(WHOLE + block)["has_content_credentials"] and not raw_structure(WHOLE)["has_content_credentials"]


def test_a_cut_off_video_is_incomplete(video):
    data = video("whole", FRAMES).read_bytes()
    [whole], [cut] = use("check_file_structure", data), use("check_file_structure", data[:len(data) // 2])
    assert whole.values["complete"] and whole.values["frame_count"] == len(FRAMES)
    assert cut.values["complete"] is False


@pytest.mark.parametrize("track,agree", [(None, True), (3_800_090_000, False)])
def test_video_dates_and_camera(track, agree):
    [seen] = use("read_metadata", s.mp4_bytes(camera="Acme", track_seconds=track), group="all")
    assert seen.values["dates_agree"] is agree and seen.untrusted_text["make"] == "Acme"
    assert seen.untrusted_text["date_movie"] == "2024-05-31 11:33:20"
    [empty] = use("read_metadata", s.mp4_bytes(seconds=0), group="all")
    assert empty.values["result"] == "none_found" and empty.values["date_count"] == 0


XMP_BOX = s.box("uuid", bytes.fromhex("be7acfcb97a942e89c71999491e3afac")
                + b'<x xmp:CreatorTool="Adobe Premiere Pro"/><xmpMM:History/>')


def test_xmp_in_a_video_is_read():
    [seen] = use("read_metadata", s.mp4_bytes() + XMP_BOX, group="software")
    assert seen.values["names_editor"] and seen.values["has_edit_history"] and seen.values["xmp_status"] == "read"
    assert seen.untrusted_text["creator_tool"] == "Adobe Premiere Pro"


def test_video_tags_that_are_not_read_are_not_called_absent():
    data = s.mp4_bytes(seconds=0).replace(b"mvhd", b"mvhd", 1)
    at = data.index(b"moov") - 4
    size = int.from_bytes(data[at:at + 4], "big")
    tags = s.box("meta", b"\x00" * 20)
    with_tags = data[:at] + (size + len(tags)).to_bytes(4, "big") + data[at + 4:at + size] + tags + data[at + size:]
    [seen] = use("read_metadata", with_tags, group="all")
    assert (seen.values["result"], seen.values["text_status"]) == ("not_fully_inspected", "not_inspected")
    assert {seen.values[f"{g}_coverage"] for g in ("camera", "software", "dates", "text")} == {"partial"}
    assert not {"names_editor", "names_generator", "has_camera_name", "has_location"} & set(seen.values)


def test_a_video_never_claims_to_have_no_exif():
    [seen] = use("read_metadata", s.mp4_bytes(), group="all")
    assert seen.values["exif_status"] == "not_inspected" and not {"has_maker_note", "has_exposure"} & set(seen.values)


# ── scan_timeline ────────────────────────────────────────────────────


def scan(path, detail="coarse", **window):
    first, *found = use("scan_timeline", path, detail=detail, **window)
    return first.values, [f.values for f in found]


@pytest.mark.parametrize("seed", [3, 11, 12, 13])
def test_one_untouched_take_gives_nothing(tmp_path, seed):
    summary, found = scan(s.save_video(tmp_path / "v.mp4", s.moving_frames(seed=seed), RATE))
    assert (summary["result"], summary["complete"], summary["frames_examined"], found) == ("nothing_found", True, 150, [])


def test_a_still_camera_is_not_a_freeze(tmp_path):
    frames = s.moving_frames(150, still=True)
    pause = [frames[0]] * 60  # nothing moves at all for a while at the start
    assert scan(s.save_video(tmp_path / "v.mp4", pause + frames, RATE))[1] == []


def test_a_freeze_is_found_with_its_length(video):
    _, found = scan(video("freeze", EDITS["freeze"]))
    assert [f["kind"] for f in found] == ["freeze"]
    assert found[0]["start_s"] == pytest.approx(2.0, abs=0.1) and found[0]["end_s"] == pytest.approx(2.6, abs=0.25)


def test_a_cut_is_found(video):
    _, found = scan(video("cut", EDITS["cut"]))
    assert [f["kind"] for f in found] == ["jump"] and found[0]["end_s"] == pytest.approx(2.0, abs=0.05)


def test_a_repeated_moment_is_found_with_both_times(video):
    _, found = scan(video("repeat", EDITS["repeat"]))
    [repeat] = [f for f in found if f["kind"] == "repeat"]
    assert repeat["start_s"] == pytest.approx(3.2, abs=0.2)
    assert repeat["start_s"] - repeat["first_shown_s"] == pytest.approx(1.2, abs=0.05)


def test_only_the_window_is_examined(video):
    path = video("cut", EDITS["cut"])
    summary, found = scan(path, start_s=2.5, end_s=4.5)
    assert found == [] and (summary["start_s"], summary["end_s"], summary["complete"]) == (2.48, 4.48, True)
    assert scan(path, start_s=1.0, end_s=3.5)[1]
    assert scan(path, start_s=200, end_s=201)[0]["result"] == "too_short"


def test_a_window_that_ends_before_it_starts_is_empty(video):
    assert scan(video("cut", EDITS["cut"]), start_s=3, end_s=1)[0] == {
        "kind": "summary", "frame_rate": 25.0, "frames_examined": 0, "start_s": 3.0, "end_s": 3.0, "result": "too_short",
        "complete": True, "finding_count": 0}


def test_fine_sees_shorter_freezes_than_coarse(video):
    path = video("short freeze", FRAMES[:AT] + [FRAMES[AT]] * 4 + FRAMES[AT:])
    assert scan(path)[1] == [] and [f["kind"] for f in scan(path, "fine")[1]] == ["freeze"]


def test_an_incomplete_scan_says_so(video, monkeypatch):
    from app.tools.builtin.scan_timeline import tool

    monkeypatch.setattr(tool, "_MOST_PIXELS", 320 * 180 * 60)
    summary, _ = scan(video("cut", EDITS["cut"]))
    assert summary["complete"] is False and summary["frames_examined"] == 60


# ── inspect_frames ───────────────────────────────────────────────────


def test_moments_are_measured_and_compared(video):
    seen = [o.values for o in use("inspect_frames", video("freeze", EDITS["freeze"]), times_s=[2.2, 0.0, 2.2, 4.0])]
    frames, pairs = [v for v in seen if v["kind"] == "frame"], [v for v in seen if v["kind"] == "pair"]
    assert [f["frame"] for f in frames] == [0, 55, 100] and len(pairs) == 3
    assert "change_before" not in frames[0] and frames[1]["change_before"] < 0.3 < frames[2]["change_before"]
    assert 0 < frames[0]["brightness"] < 255 and frames[0]["sharpness"] > 0


def test_the_same_moment_shown_twice_has_no_difference(video):
    pairs = [o.values for o in use("inspect_frames", video("repeat", EDITS["repeat"]), times_s=[2.4, 3.6, 5.0])
             if o.values["kind"] == "pair"]
    assert pairs[0]["difference"] < 1.5 < min(p["difference"] for p in pairs[1:])


def test_a_time_after_the_end_is_not_reached(video):
    seen = [o.values["kind"] for o in use("inspect_frames", video("cut", EDITS["cut"]), times_s=[1, 250])]
    assert seen == ["frame", "not_reached"]


# ── inspect_frames: what earlier versions got wrong ──────────────────


def look(path, *times) -> list[dict]:
    return [o.values for o in use("inspect_frames", path, times_s=list(times))]


def retimed(data: bytes, lengths: list[tuple[int, int]]) -> bytes:
    """The same frames, shown for other lengths: runs of (number of frames, units of the file's clock)."""
    boxes, _ = read_mp4(data)
    old = next(b for b in boxes if b.path.endswith("stbl/stts"))
    table = struct.pack(">II", 0, len(lengths)) + b"".join(struct.pack(">II", *entry) for entry in lengths)
    result = bytearray(data[:old.start] + table + data[old.end:])
    for b in boxes:  # the index stands after the media, so only the sizes around the table change
        if b.start <= old.start and old.end <= b.end:
            result[b.start - 8:b.start - 4] = (b.end - b.start + 8 + len(table) - (old.end - old.start)).to_bytes(4, "big")
    return bytes(result).replace(b"edts", b"free")  # the edit list still holds the old length


def clock(data: bytes) -> tuple[int, int]:
    """Units for each second and for each frame, in a regular video."""
    boxes, _ = read_mp4(data)
    header, table = (next(b for b in boxes if b.path.endswith(name)) for name in ("mdia/mdhd", "stbl/stts"))
    return struct.unpack_from(">I", data, header.start + 12)[0], struct.unpack_from(">I", data, table.start + 12)[0]


@pytest.mark.parametrize("rate", [12.0, 24.0, 29.97, 30.0, 60.0])
def test_a_time_gives_the_nearest_frame(tmp_path, rate):
    """Times are printed with 3 decimals. Rounding down gave the frame before in a third of all cases."""
    path = s.save_video(tmp_path / "v.mp4", FRAMES[:80], rate)
    for first in range(0, 80, 4):
        wanted = list(range(first, first + 4))
        seen = [v for v in look(path, *(round(n / rate, 3) for n in wanted)) if v["kind"] == "frame"]
        assert [v["frame"] for v in seen] == wanted
        assert all(v["time_s"] == pytest.approx(v["asked_s"], abs=0.0011) for v in seen)


def test_the_time_between_two_frames_goes_to_the_nearer_one(video):
    path = video("plain", FRAMES)
    assert [v["frame"] for v in look(path, 1.015, 1.025) if v["kind"] == "frame"] == [25, 26]


@pytest.mark.parametrize("lengths,expected", [
    # 50 frames at the usual pace, 50 at a third of it, 50 at the usual pace
    pytest.param([(50, 1), (50, 3), (50, 1)], {1.0: 25, 2.0: 50, 5.0: 75, 8.0: 100, 9.0: 125}, id="slower part"),
    # The last frame before the gap is shown for 3 seconds
    pytest.param([(49, 1), (1, 75), (100, 1)], {1.96: 49, 3.0: 49, 4.96: 50, 5.96: 75}, id="gap"),
])
def test_the_real_time_of_each_frame_is_used(video, tmp_path, lengths, expected):
    data = video("plain", FRAMES).read_bytes()
    second, frame = clock(data)
    assert second == 25 * frame
    path = tmp_path / "uneven.mp4"
    path.write_bytes(retimed(data, [(n, k * frame) for n, k in lengths]))
    for asked, number in expected.items():
        [seen] = look(path, asked)
        assert (seen["kind"], seen["frame"], seen["times_from_file"]) == ("frame", number, True), asked


def test_the_gap_can_be_seen_from_the_answer(video, tmp_path):
    data = video("plain", FRAMES).read_bytes()
    _, frame = clock(data)
    path = tmp_path / "gap.mp4"
    path.write_bytes(retimed(data, [(49, frame), (1, 75 * frame), (100, frame)]))
    [seen] = look(path, 3.0)
    assert (seen["asked_s"], seen["time_s"], seen["frame"]) == (3.0, 1.96, 49)


def test_after_the_end_is_ended(video):
    _, late = look(video("plain", FRAMES), 1, 250)
    assert late == {"kind": "not_reached", "reason": "ended", "asked_s": 250.0, "time_s": 5.96, "frame": 149}
    assert look(video("plain", FRAMES), 5.99)[0]["frame"] == 149, "the last frame is still shown"


@pytest.mark.parametrize("lost", ["end", "middle and end"])
def test_a_damaged_video_has_not_ended(video, tmp_path, lost):
    """Only half of the frames can be read, but the file states that there are more."""
    data = video("plain", FRAMES).read_bytes()
    boxes, _ = read_mp4(data)
    sizes = next(b for b in boxes if b.path.endswith("stbl/stsz"))
    media = next(b for b in boxes if b.path == "mdat")
    lengths = struct.unpack_from(">150I", data, sizes.start + 12)
    at = media.start + sum(lengths[:75])
    until = media.end if lost == "end" else at + sum(lengths[75:130])
    path = tmp_path / "damaged.mp4"
    path.write_bytes(data[:at] + bytes(until - at) + data[until:])
    good, bad, late = look(path, 1.0, 4.0, 100.0)[:3]
    assert good["kind"] == "frame"
    assert (bad["kind"], bad["reason"]) == ("not_reached", "unreadable") and bad["time_s"] < 4.0
    assert (late["kind"], late["reason"]) == ("not_reached", "ended")


def test_the_limit_of_the_tool_is_not_the_end_of_the_video(video, monkeypatch):
    from app.tools.builtin.inspect_frames import tool

    monkeypatch.setattr(tool, "_MOST_PIXELS", 320 * 180 * 60)
    good, bad, late = look(video("plain", FRAMES), 1.0, 4.0, 100.0)[:3]
    assert good["kind"] == "frame"
    assert (bad["kind"], bad["reason"], bad["time_s"], bad["frame"]) == ("not_reached", "limit_reached", 2.4, 60)
    assert late["reason"] == "ended"


def test_times_with_the_same_frame_are_all_answered(video):
    seen = look(video("plain", FRAMES), 2.0, 2.01, 2.0, 3.0)
    assert [(v["kind"], v["asked_s"], v["frame"]) for v in seen if "asked_s" in v] == [
        ("frame", 2.0, 50), ("same_frame", 2.0, 50), ("same_frame", 2.01, 50), ("frame", 3.0, 75)]
    assert [v["kind"] for v in seen].count("pair") == 1


def test_times_are_calculated_only_if_the_file_has_none(video, monkeypatch):
    import cv2

    opened = cv2.VideoCapture

    class NoTimes:
        """Holds a real reader. A subclass of it would crash Python when it is deleted."""

        def __init__(self, path):
            self._real = opened(path)

        def get(self, what):
            return 0.0 if what == cv2.CAP_PROP_POS_MSEC else self._real.get(what)

        def __getattr__(self, name):
            return getattr(self._real, name)

    monkeypatch.setattr(cv2, "VideoCapture", NoTimes)
    [seen] = look(video("plain", FRAMES), 2.0)
    assert (seen["frame"], seen["times_from_file"]) == (50, False)


def test_small_changes_hardly_show(tmp_path):
    """A known limit, stated in the manifest."""
    frames = [f.copy() for f in FRAMES[:80]]
    frames[50][50:80, 100:125] = 255 - frames[50][50:80, 100:125]
    [plain], [edited] = (look(s.save_video(tmp_path / f"{n}.mp4", f, RATE), 2.0) for n, f in enumerate((FRAMES[:80], frames)))
    assert abs(edited["change_before"] - plain["change_before"]) < 1.5


# ── Both ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("tool,arguments", [
    ("scan_timeline", {"detail": "coarse"}), ("scan_timeline", {"detail": "fine"}), ("inspect_frames", {"times_s": [1, 2]})])
def test_the_same_video_gives_the_same_result(video, tool, arguments):
    path = video("repeat", EDITS["repeat"])
    assert use(tool, path, **arguments) == use(tool, path, **arguments)


@pytest.mark.parametrize("tool,arguments", [("scan_timeline", {"detail": "coarse"}), ("inspect_frames", {"times_s": [1]})])
def test_a_video_that_cannot_be_opened_is_a_failure(tool, arguments):
    with pytest.raises(ValueError, match="cannot be read"):
        use(tool, s.mp4_bytes(), **arguments)
