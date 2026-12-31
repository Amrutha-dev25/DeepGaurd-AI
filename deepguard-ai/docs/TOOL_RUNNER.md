# Isolated tool runner

Step A2 of the new investigation system: `backend/app/tools/`. It runs one tool in a new process, with limits, and turns every ending into a result. There are no forensic tools yet. Which tools may run is decided before this step: see [TOOL_REGISTRY.md](TOOL_REGISTRY.md).

> **This is a development-level safeguard, not a security sandbox.** It keeps faulty tools and damaged files from stopping the backend. It does not stop a malicious tool, or an attacker who gains control through a crafted file. Do not offer it to the public before the container described below exists.

## A tool

```python
def run(context):                       # media, work_dir, arguments
    return {
        "observations": [{"values": {"jump_at_s": 42.0}, "untrusted_text": {}}],
        "artifacts": [{"file": "frame.png", "media_type": "image/png"}],   # written into work_dir
    }
```

A `ToolSpec` names it: ID, version, entry point, limits. For an approved tool, the gate builds it from the manifest, together with the hash of every project file that may run. Intake's own file check is the only `ToolSpec` written by hand; its fingerprint covers one file.

## What happens in a run

1. The runner starts Python with a fixed argument list: no shell, no inherited environment, so no API keys. `.env` is not loaded.
2. The new process waits until its limits are in place.
3. It installs the guard and loads libraries and the tool. The media file is not opened yet. Project code of an approved tool is loaded from checked source only, never from a `.pyc` file.
4. It creates the empty file `.deepguard-started` in the work folder and calls the tool once. The runner removes that file at the end.
5. The runner watches the time and the size of the work folder, and stops the process if needed.
6. The result must match a strict form. Fields that are not known, NaN, links, missing files and paths of this computer are refused.

## Limits

| Limit | Default | Linux | Windows |
|---|---|---|---|
| Time to start | 120 s, the same for all | process group stopped | job object ended |
| Time of the tool | 30 s, counted from the start of the tool | process group stopped | job object ended |
| Memory | 2048 MB | `RLIMIT_AS` | job object |
| Arguments | 16 KB | checked before the start | same |
| Result | 128 KB | checked before reading | same |
| Work folder | 64 MB, 1000 files | checked every 0.05 s, and `RLIMIT_FSIZE` for each file | checked every 0.05 s |
| Output files | 20 | checked | checked |
| Extra processes | none | guard only | job object and guard |
| Backend ends | tool ends | `PR_SET_PDEATHSIG` | job object |
| Nobody stops it | ends 10 s after the limit of its present phase | timer in the process | same |

### Two time limits

Loading Python, NumPy and OpenCV takes much longer than most tools, and far longer on a busy computer. So the start has its own limit. A slow start does not use up the time of the tool, and a tool gets no extra time from a fast one.

| Run | Start | Tool | Longest run |
|---|---|---|---|
| Intake's check of a file | 120 s | 60 s | 180 s |
| A forensic tool | 120 s | from its manifest, at most 120 s | 240 s |

Up to 20 s can be added for ending the process.

This gives a harmful file no extra time: it is opened only after the start. During the start, only libraries and code of this project run.

After a timeout or any other ending, the runner returns only when the tool process has really ended. On Windows it waits for every process in the job object. If one cannot be ended within 10 s, that is logged as an error.

Between two checks a tool can write a little more than the folder limit.

## Endings

| Status | Code | Meaning |
|---|---|---|
| `succeeded` | | A valid result |
| `timed_out` | `start_timeout` | Did not finish loading in time. **Says nothing about the file.** Can be tried again |
| `timed_out` | `timeout` | The tool ran too long. Can be tried again |
| `failed` | `tool_error` | The tool raised an exception. Only its type is kept, because the text could hold private data |
| `failed` | `crashed` | Ended without a result, for example in a native library |
| `failed` | `output_too_large` | Result, folder or number of files over the limit |
| `failed` | `invalid_result` | Not the agreed form |
| `failed` | `code_changed` | An approved tool needed project code that is not the approved code. That code did not run |
| `failed` | `blocked_access` | The guard stopped it |
| `failed` | `invalid_arguments`, `arguments_too_large` | Not started |
| `failed` | `start_failed` | No process, or its limits could not be set |

### What intake tells the user

| Case | Message |
|---|---|
| The check did not start: `start_timeout`, `start_failed` | The file could not be checked, because the check did not start. Please try again. |
| The check ran and found the file damaged | File is corrupted or not a valid media file. |
| The check crashed, or ran longer than 60 s | The same as for a damaged file, because the file can be the cause |

Nothing of the file is kept in any of these cases.

## The guard, and its gap

A Python audit hook lets the tool read its own media file, its work folder, Python's libraries and this project's `.py` files. An approved tool may read only the project files in its fingerprint. It may write only in its work folder. Other cases, the trace, `.env`, logs, the network and other programs are refused.

**The gap:** the hook sees only what Python code does. Native code does not ask it. For example, `cv2.imread()` can open a file of another case. `test_known_gap_native_code_is_not_stopped` shows this on purpose. A malicious tool could also call the system directly and get past the guard.

So for now, "one case cannot reach another" holds for ordinary Python code, not for hostile code. Only tools written and reviewed by the developer may run here.

## Required before any public use

Step A7. The runner must then start each tool in a hardened Linux container, with:

- only this case's media (read-only) and one empty work folder mounted: no other case, no code with secrets, no `.env`
- no network
- a user without root rights, all capabilities dropped, `no-new-privileges`, and a seccomp profile
- a read-only root file system
- hard limits for memory, processor, number of processes and disk
- the test above changed, so that it proves the gap is closed

There is no equal protection for the Windows version. It stays for development only.
