# inspect_frames 1.0.0

Measure up to four moments of the video and keep a small still of each.

| | |
|---|---|
| Code measured | `fb0171327237faa20dddf7737f4ab9fbf2400e9a9c2f1bede873cc6f9f902b1e` |
| Rules | `targets.json`, version 1, fixed on 30 December 2026 |
| Measured on | 30 December 2026, Linux, Python 3.13 |
| Strength of its evidence | `weak`, whatever the numbers below are |

Generated videos with a known freeze, a known repeat, a known end, uneven frame times and known damage. The cases are in `test_forensic_tools_video.py`.

The code was corrected after a review and before anybody approved it. The first code passed all of its 5 cases and still had five faults, because all cases used one regular video with 25 frames per second. 16 cases were added.

## Results

| | Result | Target | Met |
|---|---|---|---|
| Planted cases correct | 21 of 21 | all | **yes** |

These are the tests that the tool was developed with. They show that it measures known videos correctly, not how it does on unknown ones.

This tool only measures. There is nothing to find or to miss, so no **tuning** or **final** files were used.

**The measurements did not change.** Old and new code were run on the same frames of 43 public videos: 172 frames, 258 pairs and 172 stills were identical. The frame times were compared with ffprobe in 22 undamaged videos, and agreed to the millisecond. In one of them, the video library states a wrong time for the first frame. The tool does not use it, because times are counted from the first frame.

## How to read a result

- The **nearest** frame to each time is used. `asked_s` is the time that was asked for, and `time_s` the real time of the frame. A large distance between them means that the video has a gap there.
- `time_s` is the time that the file states. If the file states none, times are calculated, and `times_from_file` is false.
- `same_frame` means that a further time has the same nearest frame. It is measured only once.
- `not_reached` gives a reason, and the last frame that was read:

| Reason | Meaning |
|---|---|
| `ended` | The time lies after the end of the video |
| `unreadable` | The file states that the video goes on, but nothing more could be read. It is damaged or incomplete |
| `limit_reached` | The video goes on, but the tool stops there |

## Size limits

The tool reads from the start and stops after 8,000 million pixels:

| Video | Reads about |
|---|---|
| 3840 x 2160, 30 frames per second | 32 seconds |
| 1920 x 1080, 60 frames per second | 64 seconds |
| 1920 x 1080, 30 frames per second | 128 seconds |

## Limits

- It cannot show whether a frame is authentic.
- It cannot show what happens at times that were not asked for.
- It cannot show the cause of a difference between frames.
- **Small or local changes hardly show.** Frames are compared at 64 by 36 pixels. In a trial, inverting an area of 50 by 60 pixels in one frame of a 640 by 360 video moved the difference from 2.7 to 3.0.
- **Only brightness is measured.** A change of colour that keeps the brightness is not seen.
- **Sharpness depends on the size and compression of a video.** It can be compared within one video, not between videos.
- Damage that the decoder can cover up is not reported.
- After damage in the middle, later frames can be lost too, although they are intact. Their times are then `unreadable`.
- A fragmented video may state no length. If it is incomplete, the reason can be `ended` instead of `unreadable`.
- `scan_timeline` calculates its times from the frame rate. In videos with uneven timing, they do not fit the times here.
