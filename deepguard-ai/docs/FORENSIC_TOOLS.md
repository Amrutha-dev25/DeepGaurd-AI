# The six forensic tools

Step A4 of the new investigation system: `backend/app/tools/builtin/`. **Each tool must be approved by you before it can run**: see [TOOL_REGISTRY.md](TOOL_REGISTRY.md). The [investigation API](API.md) is the way to use them. The [investigation loop](INVESTIGATION_LOOP.md) chooses among them.

They use only code in this project, OpenCV and NumPy. No network, no paid service, no trained model.

## What each one does

| Tool | Files | Question it answers |
|---|---|---|
| `read_metadata` | JPEG, PNG, WebP, MP4 | What does the file say about its camera, dates, software and text? |
| `check_file_structure` | JPEG, PNG, WebP, MP4 | How is the file built? Is it complete, and is there extra data? |
| `compare_thumbnail` | JPEG | Does the stored preview show the same picture? |
| `find_copied_regions` | JPEG, PNG, WebP | Does one area appear twice? |
| `scan_timeline` | MP4 | Are there jumps, freezes or repeated moments? |
| `inspect_frames` | MP4 | What can be measured at up to four chosen moments? |

## What no result can show

- **Metadata never proves that a file is authentic.** Free programs can change every field.
- **"Nothing found" never means "unedited".** Each tool misses edits, and the reports say how many.
- **A finding does not prove an edit.** Each tool also reports untouched files.
- **No tool gives a verdict, a score or a probability.** A test checks the field names.

## Measured quality

**These numbers are not a real-world accuracy.** They describe simple edits, made by a script, on a limited public collection.

Reports: [tool_reports/](tool_reports/README.md). Read them before you approve a tool.

| Tool | Edits found | False alarms | Targets |
|---|---|---|---|
| `read_metadata`, `check_file_structure`, `inspect_frames` | All planted cases | Not a detector | Met |
| `compare_thumbnail` | 92% of large replaced areas. Most small edits, small crops and colour changes are missed | 2%. One of the three is a real mismatch | Met |
| `find_copied_regions` | 69.5% of large copies, 52% of small ones. Hardly any in smooth areas, and no mirrored ones | 3.5% | **One missed**, by one file |
| `scan_timeline` | 69% of freezes, 62.5% of long cuts, 38% of short cuts, 44% of repeats | **38%** | **Two of three missed** |

**`find_copied_regions` 1.0.0 is accepted as an exception**, for limited use as weak evidence. It missed its detection target (69.5% instead of 70%), and the target remains missed. All limits and conditions in [its report](tool_reports/find_copied_regions-1.0.0.md) apply.

**Do not approve `scan_timeline` 1.0.0.** It mistakes quiet scenes for freezes, and calls a damaged video completely examined. A version 2 with new tuning and final videos is needed. [Its report](tool_reports/scan_timeline-1.0.0.md) lists the faults and what version 2 needs.

"Tested" in a manifest means only that such a report exists. **All evidence stays `weak`**, whatever the numbers are. The [claim policy](CLAIM_POLICY.md) decides what evidence may support.

## Normal files that look suspicious

From 223 camera files that were not used for tuning:

| What was seen | How often |
|---|---|
| Extra data after the picture | 50 of 223 (22%). 31 of them hold a picture, usually a preview |
| Dates that disagree | 32 of 196 files with two or more dates (16%) |
| An editing program is named | 13 of 223 (6%) |
| No metadata found | 8 of 223 (4%). In 3 of them, not every known place could be read |

The files come from a public collection, and some were changed before we got them. At least 13 were opened by an editing program, and two hold extra data that no camera writes. So the first number is probably too high for real cameras. PNG, WebP and video files from cameras were not measured.

So these facts say little by themselves. The tools report them and do not judge.

## Rules for reading evidence

- Every observation has an evidence ID, and names the tool, version, code fingerprint, media hash and report.
- `result` separates "nothing found" from "could not be searched" (`too_little_detail`, `too_small`, `too_short`, `no_thumbnail`, `picture_incomplete`).
- `read_metadata` reports a fact as `false` only if it could read every place that it knows. Otherwise it leaves the fact out, and the coverage is `partial`. **"Not inspected" is not "absent".**
- `check_file_structure` says with `complete` only that the picture or video data has an end, not that it is undamaged. If the end was not found, `extra_data` is `unknown`.
- **A matching preview is not evidence that a photo is authentic.** `compare_thumbnail` compares only brightness, and only the part given in `compared_part`.
- `read_metadata` does not compare time zones, so a gap of some hours between two dates can be normal.
- **`nothing_found` of `find_copied_regions` is no sign that a picture is unedited.** `part_with_detail` says where a copy could have been noticed at all, and `scale_searched` whether the picture was shrunk.
- `inspect_frames` uses the nearest frame and the time that the file states. `not_reached` says why: `ended`, `unreadable` or `limit_reached`.
- `complete` of `scan_timeline` 1.0.0 is not reliable for damaged videos. Large or long videos are cut off at a fixed amount of data, not at a time, so that results stay the same on every computer.
- `scan_timeline` and `inspect_frames` share the group `video_frames`. Together they count as one source.
- Findings are listed one by one. Nothing is averaged, and tools do not see each other's results. If two tools disagree, both stay in the case.
- Text from the file is kept in `untrusted_text`. A stored position is mentioned, but never given.

## Failure

| Situation | What is recorded |
|---|---|
| Damaged metadata or structure | A result: `damaged` for that part, `unreadable` if nothing is left, or `complete: false` |
| A picture or video that cannot be decoded | A failed tool run, `tool_error`. No evidence |
| Too slow, too large or crashed | `timeout`, `output_too_large` or `crashed`. No evidence |

## Reading files without ffprobe

Tools may not start other programs, so `app/media/file_parts.py` reads the file parts in Python. It covers much less than `ffprobe`: no codec details, no Apple metadata keys, and no check of the media data itself.

## Health check

`app/tools/health.py` runs each approved tool once on a small bundled file and switches a broken one off until the next start. It finds a broken installation. It says nothing about detection quality. The [service](SERVICE.md) calls it when it starts.

## Changing a tool

1. Change the code and raise `version` in its manifest, also in `validation.report`.
2. Tune only with `--split tuning`. Then run `--split final` once.
3. Write the new report. A contract test fails while the report is about other code.
4. Approve the new version.
