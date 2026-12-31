# Measuring the forensic tools

These scripts make known edits from unedited files, run the tools and count hits, misses and false alarms. **Everything stays on your computer.** Results go to `evaluation/tools/results/`, which Git ignores.

| File | Purpose |
|---|---|
| `targets.json` | Edit rules, split and targets. Fixed before the first measurement. Do not change it after seeing results |
| `make_edits.py` | Makes the edits |
| `measure.py` | Runs the tools and counts |

## With your own photos and videos (optional)

1. Copy unedited files straight from the phone by cable. Messaging apps remove metadata and compress again. Videos should be single takes of at least 120 frames.
2. Put them in a folder outside the repository.
3. From `deepguard-ai/`:

```bash
python evaluation/tools/measure.py --images <photo folder> --videos <video folder> --split final
```

Expect about 10 to 20 seconds for each photo. `--tool find_copied_regions` measures one tool, and `--workers 1` uses less memory.

## Rules

- `--split tuning` is for improving a tool. `--split final` is for the result, once for each version.
- Which split a file belongs to depends on its content alone.
- Report the misses, false alarms and number of files, also when a target is missed.
- Results of your own files can differ a lot from the published reports. That is useful to know, so keep them.
