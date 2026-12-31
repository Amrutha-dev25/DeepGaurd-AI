# compare_thumbnail 1.0.0

Compare the picture with the small preview stored inside the file.

**A matching preview is not evidence that a photo is authentic or unedited.** Most programs update the preview when they save an edit.

| | |
|---|---|
| Code measured | `323705210b8bdcb052b2bf9d3f161bc61097e3b0f155cd944c8f0fcc11e2a874` |
| Code now | `93344c946110de3062216c71105b8d422e7e60123ad4847456d845d5d62aac8e`, checked against the measured code, see below |
| Rules | `targets.json`, version 1, fixed on 30 December 2026 |
| Measured on | 30 December 2026, Linux, Python 3.13 |
| Strength of its evidence | `weak`, whatever the numbers below are |

Each file kept its own old preview while one area of the picture was replaced by another, mirrored part. Files that name an editing program were left out.

## Results

On the **final** files, measured once after the code was frozen:

| | Result | 95% range | Target | Met |
|---|---|---|---|---|
| Replaced area found (25% of the long side) | 142 of 154 (92%) | 87% to 96% | at least 70% | **yes** |
| Alarms on files without an edit of ours | 3 of 159 (1.9%) | 0.6% to 5.4% | at most 5% | **yes** |

The upper end of the second range is above 5%. So the target is met by the measured value, but a true rate slightly above it is possible.

**Nobody knows whether these files are unedited.** They come from a public collection, and none of the 159 names an editing program that `read_metadata` knew at the time. That is all we can say.

Files used: 159. Failed: 0. Skipped: 35 without a preview that could be compared, 25 too small or unreadable, 4 name an editor.

During **tuning** (75 edits, 83 files), a limit of 14 for the local difference found 87% and flagged about 4%. The tool uses 15, and the figures for 15 were not written down at the time. In the later trial below, 15 found 84% of the same kind of edit.

## The three alarms

They were looked at by eye:

| Photo | What it shows |
|---|---|
| Panasonic DMC-LC70 | Picture and preview are mirror images. **This is a real mismatch, not a false alarm** |
| Nikon D70 | The preview has black bars on all four sides. The tool only expects them on two |
| Olympus E-10 | The preview shows slightly less than the picture |

The result above still counts all three, because the rule was fixed before.

## Changes after the measurement

A review found seven faults in special cases. They were corrected without changing the comparison or its limits. The final files had been used already, so **there is no new accuracy measurement**. Instead, old and new code were run on the same files and their answers compared:

| Regression check | |
|---|---|
| Measured answers on the final files | 313 of 313 the same (159 files as they are, 154 with the replaced area) |
| All public photos in which the old code compared a preview | 282 of 283 the same |
| Edited versions of them (replaced areas, crops, mirrored, colours, darker, turned, saved again) | 2,533 of 2,533 the same |

The one other photo ends too early. It was too small to be measured, and the answer is now `picture_incomplete`. In 14 photos, `no_thumbnail` became `thumbnail_unsupported` (8) or `thumbnail_unreadable` (6).

## What it misses

A trial on 79 photos of the **tuning** set. It was made during the review to describe the limits, not to set them, and it is no accuracy measurement:

| Edit | Flagged |
|---|---|
| Replaced area of 25% of the long side | 66 of 79 (84%) |
| 18% | 60 of 79 (76%) |
| 12% | 43 of 79 (54%) |
| 8% | 23 of 79 (29%) |
| 5% | 7 of 79 (9%) |
| Crop of 5% in width and height | 2 of 79 (3%) |
| Crop of 10% | 33 of 79 (42%) |
| Crop of 15% | 68 of 79 (86%) |
| Colours exchanged | 8 of 79 (10%) |
| Half as bright | 0 of 79 |

## How to read a result

| Answer | Meaning |
|---|---|
| `matches` | The compared part looks alike in brightness. No sign of authenticity |
| `differs` | A reason to look closer. Crops and some cameras cause it too |
| `no_thumbnail` | The EXIF data has no preview, or there is no EXIF data |
| `thumbnail_unsupported` | There is one, but it is stored in strips, as uncompressed previews are |
| `thumbnail_unreadable`, `thumbnail_too_large`, `exif_unreadable` | It could not be read, or claims more than 4 million pixels |
| `picture_incomplete` | The file ends too early. The missing part would look like an edit |
| `too_small`, `too_little_detail` | Nothing useful can be compared |

- `compared_part` says how much of the picture was compared. Edits outside it are not seen, even if the result is `matches`.
- `mirrored` is true if the preview fits only as a mirror image. The result is then still `differs`. An almost symmetrical picture can be named by mistake.

## Limits

- It cannot show that a picture is unedited, or that it was edited.
- **Only brightness is compared, after overall brightness and contrast were evened out.** A black and white version, a darker or lighter one, and most changes of colour are missed.
- Small edits and small crops are missed, as the table above shows.
- Previews with black bars on all four sides, or that show a little less than the picture, give `differs` without any edit.
- Only the preview in the EXIF data is used, not others that Photoshop or cameras store elsewhere in the file.
- Damage inside a picture that still has an end mark can look like an edit.
- One of the tuning files that it flags is a real mismatch: the photo was cropped and kept its old preview.
