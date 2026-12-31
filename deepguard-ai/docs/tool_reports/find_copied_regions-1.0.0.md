# find_copied_regions 1.0.0

Look for an area that appears twice in the picture.

**This tool missed one of its two targets.** It may be approved only as an exception, which is recorded here.

## Approved as an exception

| | |
|---|---|
| Decision | The project owner accepted version 1.0.0 for limited use as weak evidence, although it missed its detection target of 70% |
| Date | 31 December 2026 |
| Target missed | At least 70% of copies of 10% of the long side. Result: 137 of 197 (69.5%), one file too few |
| Target met | At most 5% alarms. Result: 7 of 198 (3.5%), with a 95% range up to 7.1% |

**The target was not changed, and it remains missed.** All limits in this report apply, and so do these conditions:

1. A finding is a reason to look at the two places, never proof of an edit.
2. `nothing_found` never counts as a sign that a picture is unedited.
3. Every use shows `part_with_detail`, `scale_searched` and `picture_complete` together with the result.
4. These limits stay known: hardly any copies are found in smooth areas such as sky or skin, and none that are mirrored or clearly darker or lighter. Windows, patterns, letters and labels cause alarms.
5. The exception holds for version 1.0.0 only. A changed search needs new pictures, a new measurement and a new decision.

| | |
|---|---|
| Code measured | `9a10ec4a3b861dd91d0bb883612897605e7afb13f365c1fdeeb4293928588585` |
| Code now | `75f6ce3a55f988891ef9971fd65e290edcccd285f43adf7aaef081fbc104b339`, checked against the measured code, see below |
| Rules | `targets.json`, version 1, fixed on 30 December 2026 |
| Measured on | 30 December 2026, Linux, Python 3.13 |
| Strength of its evidence | `weak`, whatever the numbers below are |

One oval area was copied to another place in the same picture. The picture was then saved as JPEG with quality 80. A copy counts as found only if both places are right.

## Results

On the **final** files, measured once after the code was frozen:

| | Result | 95% range | Target | Met |
|---|---|---|---|---|
| Copies found, 10% of the long side | 137 of 197 (69.5%) | 62.8% to 75.5% | at least 70% | **NO** |
| Copies found, 6% | 102 of 197 (51.8%) | 44.8% to 58.7% | none | |
| Copies found, 10%, turned 15° and enlarged 15% | 133 of 197 (67.5%) | 60.7% to 73.7% | none | |
| Alarms on pictures without an edit of ours | 7 of 198 (3.5%) | 1.7% to 7.1% | at most 5% | **yes** |

Files used: 198. Failed: 0. Skipped: 25 too small or unreadable.

**The first target was missed by one file.** 138 of 197 would have been needed. During **tuning** (90 files) it was 73%, with 3% false alarms. A lower final result is normal, because the limits were chosen on the tuning files.

The upper end of the last range is above 5%. So the second target is met by the measured value, but a true rate above it is possible.

**Nobody knows whether these pictures are unedited.** They come from a public collection.

## Why copies were missed

The misses are not chance. They depend on how much detail the copied area has:

| Distinctive points in the copied area | Found, final files | Found, tuning files |
|---|---|---|
| below 30 | 3 of 38 | 0 of 14 |
| 30 to 99 | 30 of 51 (59%) | 15 of 23 (65%) |
| 100 or more | 104 of 108 (96%) | 51 of 53 (96%) |

So the tool works well in detailed areas and hardly at all in smooth ones, such as sky, skin or walls. Of the 60 misses, 18 had fewer than 4 matching points, and 42 were dropped by the checks that prevent false alarms.

The final files have now been looked at in detail. **They cannot be used to judge a changed search.** That needs new pictures.

## The seven alarms

They were looked at by eye. All show things that really repeat, and none looks like a copy:

| Picture | What repeats |
|---|---|
| Canon PowerShot A85, HP PhotoSmart C812 | Windows and arches |
| Leica T (Typ 701) | A chain |
| Nikon D90 | A printed pattern on a book |
| Issue 211, Issue 258 (dotnet) | Digits of a date, letters |
| Olympus PEN E-P3 | Two labels with the same text |

## Changes after the measurement

The answers were made clearer: how much of the picture has enough detail, whether the file is complete, whether it was shrunk, and whether more pairs exist than are listed. **The search and its limits did not change**, and there is no new accuracy measurement. Old and new code were run on the same files:

| Regression check | |
|---|---|
| Measured answers on the final files | 789 of 789 the same (198 files as they are, 197 with each of the three edits) |
| All public pictures as they are, with every place and number | 428 of 429 the same |
| Pictures with each of the three edits, tuning and final, with every place and number | 999 of 999 the same |

The one other picture ends too early. It was too small to be measured, and `too_little_detail` became `picture_incomplete`.

## How to read a result

- `found` is a reason to look at the two places. It does not prove an edit.
- **`nothing_found` is no sign that a picture is unedited.** `part_with_detail` says how much of the searched area has at least 30 distinctive points in a square of 10% of the long side. Copies in the rest are hardly ever noticed.
- `scale_searched` below 1 means that the area was shrunk to 1600 pixels. Small copies are then missed. Search smaller parts with `x`, `y`, `width` and `height`: in a trial, a copy in a panorama of 9600 pixels was found only that way.
- `picture_incomplete` means that the file ends too early and nothing was found in the part that can be read. If a copy was found there, the result is `found` and `picture_complete` is false.
- At most 5 pairs are listed. If `pair_count` is higher than `pairs_listed`, more exist.

## Limits

- It cannot show that a picture is unedited. It misses about 3 of 10 large copies and half of the small ones.
- It cannot show content that comes from another picture or from an image generator.
- It cannot show which of the two areas is the original.
- It cannot show that a repeat was made by editing: windows, patterns, letters and labels can really look the same.
- **Mirrored copies are not found** (0 of 10 in a trial with generated pictures).
- **Copies made clearly darker or lighter are not found** (10 levels darker: 0 of 10).
- Strong compression or shrinking afterwards hides copies (quality 25: 1 of 10 found, shrunk to 30%: 3 of 10).
- If only a part is searched, a copy whose original lies outside it is not found.
- Only JPEG files were measured. PNG and WebP are supported, but were tried only with generated pictures.
- The edits were placed at random, also in smooth areas.
