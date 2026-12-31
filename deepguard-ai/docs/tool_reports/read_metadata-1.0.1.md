# read_metadata 1.0.1

Read what the file says about its camera, dates, software and text.

| | |
|---|---|
| Code measured | `f18079b8c5c406c0796d48e97ca2c6d6d3ec5bc2bd6916bb23b35cdbc003d2a6` |
| Rules | `targets.json`, version 1, fixed on 30 December 2026 |
| Measured on | 31 December 2026, Linux, Python 3.13 |
| Strength of its evidence | `weak`, whatever the numbers below are |

Fields, dates and program names were written into generated files, so the right answer is known. The cases are in `test_forensic_tools_images.py` and `test_forensic_tools_video.py`.

The code was corrected after a review and before anybody approved it. The first code passed all of its 28 cases and still had nine faults, because no case covered them. 52 cases were added for them.

## Changed since 1.0.0

- **A cut EXIF comment is no longer called complete.** Only its first 56 characters are read. `text_coverage` is now `partial`, and so is `software_coverage`, because a program could be named in the rest.
- **EXIF comments are searched for program names**, like the comments of JPEG and PNG files.
- The manifest said that all comments are cut at 56 characters. That is true only for EXIF comments.

8 cases were added. In 549 public files, nothing else changed: 104 files have another text coverage, and in 7 of them the program names are no longer called checked. No named program, date or count is different.

## Results

| | Result | Target | Met |
|---|---|---|---|
| Planted cases correct | 88 of 88 | all | **yes** |

These are the tests that the tool was developed with. They show that it reads known fields correctly, not how it does on unknown files.

No picture is judged here, so there are no detection or false alarm rates. The question is how normal such facts are. From 223 camera files of the **final** set (none was used for **tuning**), counted again with the corrected code:

| Seen in camera files | |
|---|---|
| Dates that disagree | 32 of 196 with two or more dates (16%) |
| Changed later than taken, by its own dates | 25 of 223 (11%) |
| An editing program is named | 13 of 223 (6%) |
| A list of editing steps | 10 of 223 (4%) |
| Nothing found, and every known place was read | 5 of 223 (2%) |
| Nothing found, but not every known place was read | 3 of 223 (1%) |
| Program names could not be fully checked | 40 of 223 (18%) |
| Texts could not be fully checked | 102 of 223 (46%), mostly because of an EXIF comment |
| Unreadable | 0 of 223 |

These files come from a public collection. Nobody knows which of them were edited, and at least 13 were opened by an editing program.

## How to read a result

- A fact is `false` only if every place that this tool knows for it was read. Otherwise the fact is left out.
- `camera_coverage`, `software_coverage`, `dates_coverage` and `text_coverage` say `partial` if a place was damaged, too large or not inspected.
- `complete` refers only to the places that this tool knows. It never means that the file has no other metadata.
- `exif_status`, `xmp_status` and `text_status` give the reason: `read`, `not_present`, `partly_read`, `damaged` or `not_inspected`.

## Size limits

| | Limit | What happens beyond it |
|---|---|---|
| One text, also after unpacking | 1 MB | The rest is not searched: `partly_read` |
| All compressed texts of a file | 4 MB unpacked | The rest is not unpacked: `partly_read` |
| Text parts of a PNG, comments of a JPEG | 100 | The rest is not read: `partly_read` |
| Text in the result | 500 characters each | Cut, and counted in `shortened_texts` |

## Limits

- It cannot show whether any field is true: all of them can be edited with free programs.
- It cannot show that a file is authentic, even if every field agrees.
- It cannot show that a file was edited. A named editor may only have opened or converted it, and missing fields are normal.
- It cannot show that a picture was generated. Anybody can add or remove such a note.
- **Time zones are not compared.** EXIF dates are usually local time and video dates usually UTC. A gap of up to 14 hours can be normal, and `dates_agree` is then `false`.
- **Dates and descriptions that stand only in XMP are not read**, nor are the time parts of a PNG or IPTC fields. If they exist, the coverage is `partial`.
- Extended XMP in a JPEG and Apple or Android tags in a video are not read. If they exist, the coverage is `partial`.
- Private maker data and content credentials (C2PA) are not read, and the result does not mention them.
- **Only the first 56 characters of an EXIF comment are read.** The coverage is then `partial`, also if the comment has exactly 56. Many cameras reserve an empty comment: it makes only the text coverage `partial`.
- EXIF comments in UTF-16 are read correctly only for Latin letters, and only their first 28 characters.
- A single damaged EXIF field is skipped without a note.
- Known program names come from a short list. Others are shown as text, but do not set `names_editor`.
- Generator settings are recognised only in the forms that Stable Diffusion interfaces and ComfyUI use.
