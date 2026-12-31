# scan_timeline 1.0.0

Look for jumps, frozen pictures and repeated moments in a time window.

**Do not approve this version.** It missed two of its three targets, and it calls damaged videos completely examined. A separately evaluated version 2 is needed, see the end.

| | |
|---|---|
| Code measured | `6f9e3a07fdc8f386fcfe023bc2c19f0cdd58dc4271fc12e8fe95f8bcfcb5bae0` |
| Rules | `targets.json`, version 1, fixed on 30 December 2026 |
| Measured on | 30 December 2026, Linux, Python 3.13 |
| Strength of its evidence | `weak`, whatever the numbers below are |

The first 300 frames were edited, made smaller (640 pixels wide) and saved again.

## Results

On the **final** files, measured once after the code was frozen:

| | Result | 95% range | Target | Met |
|---|---|---|---|---|
| Freezes found (15 frames) | 11 of 16 (69%) | 44% to 86% | at least 90% | **NO** |
| Cuts found (30 frames removed) | 10 of 16 (62.5%) | 39% to 82% | at least 60% | **yes** |
| Short cuts found (8 frames removed) | 6 of 16 (38%) | 18% to 61% | none | |
| Repeats found (30 frames) | 7 of 16 (44%) | 23% to 67% | none | |
| Alarms: videos without an edit of ours, with any finding | 6 of 16 (37.5%) | 18% to 61% | at most 10% | **NO** |

Files used: 16. Failed: 0. Skipped: none.

**Two of the three targets were missed.** Even the better ends of their ranges do not reach the targets. During **tuning** (10 videos) 9 freezes, 8 long cuts and 7 repeats were found, and two takes without an edit of ours were flagged. These figures come from runs while the code was still changing.

**One of the 11 freezes may not count.** In `head-pose-face-detection-female.mp4`, the tool also reports a freeze at that moment without our edit. So 10 of 16 clearly come from the edits.

**The videos are not known to be unedited.** 11 of the 16 list editing steps in their metadata, and all 6 alarms are among these. Most of the alarms still look like ordinary quiet scenes, see below.

## Why it fails

A review looked at the numbers behind each video:

- **It takes "quiet" for "still".** The limit for a freeze depends on how much moved just before. After somebody leaves, it is high, and the noise of the camera counts as still. In three of the flagged videos, the picture kept changing by about 0.3 for each frame. In really frozen parts it was 0.00 to 0.02.
- **It cannot find freezes in quiet scenes.** Movement below 0.15 is skipped by design. Three of the five missed freezes were in such scenes.
- **Saving a video hides freezes.** Encoders refresh the picture now and then, which interrupts a freeze.
- **In `people-detection.mp4`**, the quiet moment is as still as a real freeze. No limit of this kind can tell them apart.
- **`bolt-multi-size-detection.mp4` shows a conveyor belt**, where similar moments return by themselves.

The measurement was also uneven: edits were judged in the first 300 frames, alarms over the whole video. In the first 300 frames alone, 3 of 16 videos are flagged, which still misses the target. In all, there were 20 findings in 16.8 minutes.

14 of the 16 videos have a fixed camera. Two were longer than the tool can examine in one run, and only their first part was used for alarms.

## Known faults

They are recorded here and **not corrected** in this version:

| Severity | Fault |
|---|---|
| Critical | **Damage looks like a clean and complete scan.** In a video whose second half was destroyed, 459 of 901 frames were read, and the answer was `complete: true`, `nothing_found` |
| High | Quiet scenes are called freezes, and freezes and cuts in quiet scenes are missed |
| High | Times are calculated from the frame rate. With uneven timing they were up to 2.5 seconds off, and a gap of 3 seconds was not noticed |
| Medium | 300 damaged bytes caused 18 findings, mostly jumps |
| Medium | Only the first 32 seconds of a 4K video are examined, or 64 seconds at 1080p with 60 frames per second. A later window gives `too_short` |
| Medium | The stated end of a repeat can lie after the examined part |
| Medium | The `fine` search was never measured |
| Low | A tiny video with 120 frames per second took 94 of the allowed 120 seconds |

## Limits

- It cannot show: why something happened: normal cuts, pauses and lost frames look the same.
- It cannot show: that a video is one take: short cuts and cuts in still scenes are missed.
- It cannot show: repeats more than 10 seconds apart.
- It cannot show: changes inside a frame.
- **Do not rely on it for videos from a fixed camera**
- 16 videos are few. The ranges above are wide
- It cannot be relied on for damaged videos or videos with uneven frame timing

## Version 2

Changing the limits of this version would not help: the method is the problem, and the 16 final videos are used up. They were also looked at in detail, so they can no longer judge a new version. Version 2 needs:

1. **New videos**, separate for tuning and for the final test, and more than 16 for the final test. If possible, videos whose history is known, with quiet scenes, phones and uneven timing.
2. **New rules and targets**, fixed before measuring, as a new version of `targets.json`. Edits and alarms are judged over the same length of video.
3. **A measure of stillness** that uses the noise of the video itself.
4. **The real time of each frame**, and a check whether all frames could be read.
5. **Separate answers** for damaged, incomplete and limited scans.
6. **The `fine` search measured**, or removed.

Until then, this version stays unapproved.
