"""Measures the forensic tools on media that you supply. Everything stays on your computer.

    python evaluation/tools/measure.py --images <folder> --videos <folder> --split final

See README.md in this folder. The rules and targets are in targets.json.
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1] / "backend"
sys.path[:0] = [str(HERE), str(BACKEND)]

import cv2  # noqa: E402
import make_edits as edits  # noqa: E402
import numpy as np  # noqa: E402

RULES = edits.RULES
IMAGE_TOOLS = ("compare_thumbnail", "find_copied_regions")
_IMAGE_TYPES, _VIDEO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}, {".mp4", ".mov", ".m4v"}
_READ = cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION


def code_hash(tool: str) -> str:
    """Of the code that decides the result. The manifest is left out, because it names the report."""
    files = [*sorted((BACKEND / "app/tools/builtin" / tool).glob("*.py")), BACKEND / "app/media/file_parts.py"]
    return hashlib.sha256(b"\x00".join(f.read_bytes().replace(b"\r\n", b"\n") for f in files)).hexdigest()


def run_tool(tool: str, media: Path, **arguments) -> list[dict]:
    with tempfile.TemporaryDirectory() as work:
        output = import_module(f"app.tools.builtin.{tool}.tool").run(
            SimpleNamespace(media=media, work_dir=Path(work), arguments=arguments))
    return [o["values"] for o in output["observations"]]


def copy_found(pairs: list[dict], copy: edits.Copy) -> bool:
    height, width = copy.image.shape[:2]

    def inside(pair: dict, side: str, box) -> bool:
        x = (pair[f"{side}_x"] + pair[f"{side}_width"] / 2) * width - box[0]
        y = (pair[f"{side}_y"] + pair[f"{side}_height"] / 2) * height - box[1]
        return 0 <= x <= box[2] and 0 <= y <= box[3]

    return any(inside(p, one, copy.source) and inside(p, two, copy.target)
               for p in pairs for one, two in (("first", "second"), ("second", "first")))


def names_editor(path: Path) -> bool:
    return run_tool("read_metadata", path, group="software")[0].get("names_editor", False)


def measure_image(path: Path, tool: str) -> dict:
    data = path.read_bytes()
    image = cv2.imdecode(np.frombuffer(data, np.uint8), _READ)
    if image is None or max(image.shape) < RULES["images"]["shortest_long_side"]:
        return {"skipped": "too small or unreadable"}
    first = run_tool(tool, path)
    result: dict = {"original": first[0]["result"]}
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "edited.jpg"
        if tool == "find_copied_regions":
            result["false_alarm"] = first[0]["result"] == "found"
            for name in ("copy_large", "copy_small", "copy_turned"):
                copy = edits.copy_area(image, data, name)
                if copy:
                    edits.save_jpeg(copy.image, file)
                    result[name] = copy_found(run_tool(tool, file)[1:], copy)
        else:
            if first[0]["result"] not in ("matches", "differs"):
                return {"skipped": "no thumbnail"}
            if names_editor(path):
                return {"skipped": "names an editor, so it may not be an original"}
            result["false_alarm"] = first[0]["result"] == "differs"
            edited = edits.replace_area(image, data)
            if edited is not None and not result["false_alarm"]:
                file.write_bytes(edits.with_new_picture(data, edited))
                result["replaced_area"] = run_tool(tool, file)[0]["result"] == "differs"
    return result


def measure_video(path: Path) -> dict:
    frames, rate = edits.read_frames(path)
    if len(frames) < RULES["videos"]["fewest_frames"] or rate <= 0:
        return {"skipped": "too short or unreadable"}
    found = run_tool("scan_timeline", path, detail="coarse")
    result: dict = {"original": [(f["kind"], f["start_s"]) for f in found[1:]], "false_alarm": len(found) > 1}
    if not found[0]["complete"]:
        result["not_fully_examined"] = True
    kinds = {"freeze": "freeze", "long_cut": "jump", "short_cut": "jump", "repeat": "repeat"}
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "edited.mp4"
        for name, kind in kinds.items():
            changed, at = edits.edit_video(frames, name)
            edits.save_video(changed, rate, file)
            result[name] = any(f["kind"] == kind and f["start_s"] - 0.5 <= at / rate <= f["end_s"] + 0.5
                               for f in run_tool("scan_timeline", file, detail="coarse")[1:])
    return result


def _one(job: tuple[str, str]) -> tuple[str, str, dict]:
    tool, name = job
    path = Path(name)
    try:
        return tool, name, measure_video(path) if tool == "scan_timeline" else measure_image(path, tool)
    except Exception as exc:  # a tool that fails on a file is a result too
        return tool, name, {"failed": type(exc).__name__}


def summarise(rows: list[dict]) -> dict:
    used = [r for r in rows if "skipped" not in r]
    summary: dict = {"files_used": len(used), "skipped": dict(Counter(r["skipped"] for r in rows if "skipped" in r)),
                     "failed": sum("failed" in r for r in used), "rates": {}}
    for name in sorted({k for r in used for k, v in r.items() if isinstance(v, bool)}):
        values = [r[name] for r in used if name in r]
        low, high = interval(sum(values), len(values))
        summary["rates"][name] = {"count": sum(values), "of": len(values), "rate": round(sum(values) / len(values), 3),
                                  "low": low, "high": high}
    return summary


def interval(hits: int, total: int) -> tuple[float, float]:
    """Wilson 95% interval: where the true rate plausibly lies, given the sample size."""
    z, p = 1.96, hits / total
    middle, spread = p + z * z / (2 * total), z * (p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5
    return round(max(0, middle - spread) / (1 + z * z / total), 3), round((middle + spread) / (1 + z * z / total), 3)


def files_in(folders: list[Path], types: set[str], split: str) -> list[Path]:
    seen, chosen = set(), []
    for path in sorted(p for f in folders for p in f.rglob("*") if p.suffix.lower() in types and p.is_file()):
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest not in seen and edits.split_of(data) == split:
            chosen.append(path)
        seen.add(digest)
    return chosen


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure the forensic tools on your own unedited media.")
    parser.add_argument("--images", type=Path, action="append", default=[])
    parser.add_argument("--videos", type=Path, action="append", default=[])
    parser.add_argument("--split", choices=["tuning", "final"], required=True)
    parser.add_argument("--tool", choices=[*IMAGE_TOOLS, "scan_timeline"], action="append")
    parser.add_argument("--out", type=Path, default=HERE / "results", help="default: evaluation/tools/results (not in Git)")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    chosen = parser.parse_args()
    wanted = chosen.tool or [*IMAGE_TOOLS, "scan_timeline"]
    images = files_in(chosen.images, _IMAGE_TYPES, chosen.split)
    videos = files_in(chosen.videos, _VIDEO_TYPES, chosen.split)
    jobs = [(t, str(p)) for t in wanted for p in (videos if t == "scan_timeline" else images)]
    if not jobs:
        print("No usable files in this split.")
        return 1
    rows: dict[str, dict[str, dict]] = {}
    with ProcessPoolExecutor(chosen.workers) as pool:
        for done, (tool, name, row) in enumerate(pool.map(_one, jobs), start=1):
            rows.setdefault(tool, {})[Path(name).name] = row
            print(f"\r{done} of {len(jobs)}", end="", flush=True)
    print()
    chosen.out.mkdir(parents=True, exist_ok=True)
    for tool, files in rows.items():
        result = {"tool": tool, "split": chosen.split, "code_sha256": code_hash(tool), "rules_version": RULES["version"],
                  "targets": RULES["targets"][tool], **summarise(list(files.values())), "files": files}
        (chosen.out / f"{tool}-{chosen.split}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"\n{tool} ({chosen.split}): {result['files_used']} files, {result['failed']} failed")
        for name, r in result["rates"].items():
            print(f"  {name:15} {r['count']:4} of {r['of']:4}  {r['rate']:6.1%}   95% range {r['low']:.0%} to {r['high']:.0%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
