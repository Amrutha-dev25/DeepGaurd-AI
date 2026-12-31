# check_file_structure 1.0.0

Report how the file is built: parts, extra data, compression and video timing.

| | |
|---|---|
| Code measured | `cb8aad9fa3b70a88f20781d6b091ca45747a3fe823b5cfbccb5eb916eebf33b1` |
| Rules | `targets.json`, version 1, fixed on 30 December 2026 |
| Measured on | 30 December 2026, Linux, Python 3.13 |
| Strength of its evidence | `weak`, whatever the numbers below are |

Extra data, damage, compression settings, edit lists and frame timing were put into generated files. The cases are in `test_forensic_tools_images.py` and `test_forensic_tools_video.py`.

The code was corrected after a review and before anybody approved it. The first code passed all of its cases and still had ten faults, because no case covered them. 53 cases were added for them.

## Results

| | Result | Target | Met |
|---|---|---|---|
| Planted cases correct | 79 of 79 | all | **yes** |

These are the tests that the tool was developed with. They show that it reads known structures correctly, not how it does on unknown files.

**Compared with ffprobe:** the number of frames was the same for all 45 public MP4 and MOV files (**tuning** and **final** files together).

No file is judged here, so there are no detection or false alarm rates. The question is how normal such facts are. From 223 camera files of the **final** set (none was used for tuning), counted again with the corrected code:

| Seen in camera files | |
|---|---|
| Data after the end of the picture | 50 of 223 (22%): pictures 30, not recognised 15, padding 3, video 1, a picture and an archive 1 |
| The common compression tables | 83 of 223 (37%) |
| Bytes between the blocks | 2 of 223 (2 and 14 bytes) |
| End of the picture missing | 1 of 223 |
| Unreadable | 0 of 223 |

**The first row is probably higher than in real life.** The files come from a public collection, and at least 2 of them hold data that no camera writes: pieces of the Windows registry in one, and a ZIP file of game sounds in another. Nobody knows which other files were changed. At least 13 were opened by an editing program.

The only PNG and video files at hand were 88 PNG files and 45 videos, mostly test samples of other projects. None had extra data. That says nothing about files from cameras and phones, and no WebP file was measured.

## How to read a result

- `complete` means that picture or video data is there and its end was found. It says nothing about damage inside it.
- `extra_data` is `unknown` if the end was not found. `extra_bytes` is then 0, because nothing could be counted.
- `extra_data` names what was recognised by its own headers. `several` means more than one kind. The fields `extra_has_...` list them. Other data may stand beside them.
- A block is reported as absent only if every place for it was read. Otherwise the field is left out.
- `frame_table` says why the frame facts are missing: `not_present`, `in_fragments`, `too_large` or `contradictory`.
- `has_content_credentials` means only that such a block is there. **It is not checked, so it is no sign that the file is genuine or generated.**

## Size limits

| | Limit | What happens beyond it |
|---|---|---|
| Parts of a file | 100,000 | `too_many_parts`, and nothing else is reported |
| Table of frame lengths | 1,000,000 entries | `frame_table` is `too_large` |
| Places in extra data that are checked for each kind | 1,000 | The rest is not checked |

## Limits

- It cannot show that a file was edited: messaging apps and websites change its structure too. Nor who saved it again, or why.
- It cannot show that extra data was added later: many cameras store previews and videos there.
- It cannot show that a file is unedited, because its structure is regular.
- It cannot show that the picture inside is undamaged. A JPEG that was cut in half and got a new end mark counts as `complete`.
- It cannot show that nothing is hidden. Comments, private blocks, video data and the picture itself are not searched.
- It cannot show everything that a full parser such as ffprobe can read.
- `unusual_frame_lengths` is often above 0 in untouched videos: one uneven last frame, or a change from 30 to 60 frames per second in half of the video.
- A single line break after the end counts as `other`. Look at `extra_bytes` too.
- The quality estimate is exact only if `standard_table` is true.
- EXIF that a PNG stores as text is not seen.
- A video whose last block has no stated size gives no answer about its end.
- The lengths and frames of a fragmented video are not counted.
