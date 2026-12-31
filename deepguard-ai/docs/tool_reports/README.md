# Tool test reports

One report for each tool version. A contract test checks that the report is about exactly the code that is in the repository.

| Report | Targets |
|---|---|
| [read_metadata](read_metadata-1.0.1.md) | Met |
| [check_file_structure](check_file_structure-1.0.0.md) | Met |
| [inspect_frames](inspect_frames-1.0.0.md) | Met |
| [compare_thumbnail](compare_thumbnail-1.0.0.md) | Met |
| [find_copied_regions](find_copied_regions-1.0.0.md) | One of two missed, narrowly |
| [scan_timeline](scan_timeline-1.0.0.md) | **Two of three missed** |

## How the measuring was done

1. The rules and targets were written first: [`evaluation/tools/targets.json`](../../evaluation/tools/targets.json). A test fails if that file changes.
2. The files were split by their content into **tuning** (30%) and **final** (70%).
3. The tools were built and adjusted with generated files, the tuning files and the ten photos and seven videos in `eval_dataset/`.
4. The code was frozen. Then the final files were measured **once**.

Every edit was made by our own script, so we know exactly what was changed. Whether a source file is "really" authentic is not known and not claimed.

## Material

| Set | Source |
|---|---|
| Photos | 332 JPEG files from [metadata-extractor-images](https://github.com/drewnoakes/metadata-extractor-images), a free collection of camera files |
| Videos | 14 of the 16 final videos come from Intel's [sample-videos](https://github.com/intel-iot-devkit/sample-videos), 2 from the collection above |

None of these files is in this repository. Two videos were left out before measuring, because they are a compiled tutorial and an animation and not one camera take.

## Weak points of this evaluation

**These numbers are not a real-world accuracy.** They describe simple edits, made by a script, on a limited public collection.

- **Many photos are old.** Few come from current phones, which change pictures heavily by themselves.
- **The videos are alike.** Most show a fixed camera in a quiet place. Hand-held phone videos are nearly absent.
- **One of the 16 videos is a `.mov` file.** The app accepts only MP4, so that file could not be submitted as a case.
- **The edits are simple.** Real forgers choose the place, blend edges and hide traces. Expect worse results.
- **Small numbers.** The 95% range next to each rate shows how uncertain it is.
- **"Untouched" is an assumption.** A few source files may have been changed by others. They still count as false alarms here.

To measure with your own media, see [`evaluation/tools/README.md`](../../evaluation/tools/README.md).
