"""The measuring script: fixed rules, exact edits, honest counting."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from tests import media_samples as s

FOLDER = Path(__file__).resolve().parents[3] / "evaluation" / "tools"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, FOLDER / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


edits = _load("make_edits")
measure = _load("measure")


def test_the_targets_are_the_ones_fixed_before_measuring():
    """Do not change this hash together with the file. New rules get a new version of the file."""
    data = (FOLDER / "targets.json").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == "4312262b96d40f5aa592c3f65a7384840ff3ce6a96151ca5889479e187c3670f"


def test_the_split_depends_on_the_content_only():
    files = [bytes([n % 256, n // 256]) * 10 for n in range(2000)]
    tuning = sum(edits.split_of(f) == "tuning" for f in files) / len(files)
    assert 0.26 < tuning < 0.34 and edits.split_of(files[0]) == edits.split_of(bytes(files[0]))


def test_copies_are_made_where_they_are_said_to_be():
    image = s.picture(1)
    for name in ("copy_large", "copy_small", "copy_turned"):
        copy, again = (edits.copy_area(image, b"file", name) for _ in range(2))
        assert np.array_equal(copy.image, again.image) and copy.source == again.source
        changed = np.argwhere(np.abs(copy.image.astype(int) - image).sum(axis=2) > 0)
        x, y, width, height = copy.target
        assert changed.min(axis=0).tolist() >= [y, x] and (changed.max(axis=0) < [y + height, x + width]).all()
        assert len(changed) > 0.4 * width * height
    copy = edits.copy_area(image, b"file", "copy_large")
    (x, y, w, h), (u, v, *_) = copy.source, copy.target
    middle = slice(h // 2 - 5, h // 2 + 5), slice(w // 2 - 5, w // 2 + 5)
    assert np.array_equal(copy.image[v:v + h, u:u + w][middle], image[y:y + h, x:x + w][middle])


def test_a_picture_without_room_or_detail_gives_no_edit():
    assert edits.copy_area(np.full((700, 700, 3), 90, np.uint8), b"x", "copy_large") is None
    assert edits.replace_area(np.zeros((20, 700, 3), np.uint8), b"x") is None


def test_a_finding_counts_only_in_the_right_places():
    copy = edits.Copy(np.zeros((100, 200, 3), np.uint8), (0, 0, 20, 20), (150, 60, 20, 20))

    def pair(ax, ay, bx, by):
        return {f"{side}_{k}": v for side, x, y in (("first", ax, ay), ("second", bx, by))
                for k, v in (("x", x / 200), ("y", y / 100), ("width", 0.05), ("height", 0.1))}

    assert measure.copy_found([pair(5, 5, 155, 65)], copy) and measure.copy_found([pair(155, 65, 5, 5)], copy)
    for wrong in (pair(5, 5, 100, 65), pair(5, 5, 5, 5), pair(155, 65, 155, 65)):
        assert not measure.copy_found([wrong], copy)
    assert not measure.copy_found([], copy)


@pytest.mark.parametrize("name,length,at", [("freeze", 165, 50), ("long_cut", 120, 50), ("short_cut", 142, 50),
                                            ("repeat", 180, 80)])
def test_video_edits_have_the_stated_length_and_place(name, length, at):
    frames = [np.full((4, 4, 3), n, np.uint8) for n in range(150)]
    changed, place = edits.edit_video(frames, name)
    numbers = [int(f[0, 0, 0]) for f in changed]
    assert (len(changed), place) == (length, at)
    steps = [i + 1 for i in range(len(numbers) - 1) if numbers[i + 1] - numbers[i] != 1]
    assert all(at <= step <= at + 15 for step in steps) and steps


def test_misses_failures_and_skipped_files_are_all_counted():
    summary = measure.summarise([
        {"false_alarm": False, "copy_large": True}, {"false_alarm": True, "copy_large": False}, {"failed": "ValueError"},
        {"skipped": "no thumbnail"}, {"skipped": "no thumbnail"}])
    assert (summary["files_used"], summary["failed"], summary["skipped"]) == (3, 1, {"no thumbnail": 2})
    assert summary["rates"]["false_alarm"]["count"] == 1 and summary["rates"]["copy_large"]["rate"] == 0.5


@pytest.mark.parametrize("hits,total,low,high", [(0, 40, 0.0, 0.088), (40, 40, 0.912, 1.0), (5, 10, 0.237, 0.763)])
def test_the_range_reflects_the_sample_size(hits, total, low, high):
    assert measure.interval(hits, total) == pytest.approx((low, high), abs=0.002)


def test_a_whole_run_on_generated_files(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "photos"
    folder.mkdir()
    for seed in range(1, 6):
        image = s.picture(seed)
        (folder / f"{seed}.jpg").write_bytes(s.add_exif(s.jpeg(image), s.exif({s.MAKE: "A"}, thumbnail=s.thumbnail_of(image))))
    small = cv2.resize(s.picture(1), (100, 80))
    (folder / "small.jpg").write_bytes(s.jpeg(small))
    monkeypatch.setattr(edits, "split_of", lambda data: "final")
    monkeypatch.setattr(measure, "ProcessPoolExecutor", _InThisProcess)
    monkeypatch.setattr(measure.sys, "argv", ["measure.py", "--images", str(folder), "--split", "final", "--tool",
                                              "compare_thumbnail", "--tool", "find_copied_regions", "--out", str(tmp_path)])
    assert measure.main() == 0
    result = json.loads((tmp_path / "find_copied_regions-final.json").read_text())
    assert result["files_used"] == 5 and result["skipped"] == {"too small or unreadable": 1}
    assert result["rates"]["false_alarm"]["count"] == 0 and result["rates"]["copy_large"]["of"] == 5
    assert result["code_sha256"] == measure.code_hash("find_copied_regions")
    assert "95% range" in capsys.readouterr().out


class _InThisProcess:
    def __init__(self, workers):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    map = staticmethod(map)
