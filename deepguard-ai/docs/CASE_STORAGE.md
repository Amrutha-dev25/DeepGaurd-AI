# Intake and case storage

Step A2 of the new investigation system: `storage.py`, `intake.py` and `execution.py` in `backend/app/investigation/`.

**No API route uses this yet.** `/api/analyze` works as before and stores nothing here. The [investigation loop](INVESTIGATION_LOOP.md) (A6) has a deterministic planner and no AI model yet.

## One case, one folder

```
backend/data/cases/              setting CASE_STORAGE_DIR
└── case-<32 hex digits>/
    ├── media.jpg                the uploaded file, unchanged and read-only
    ├── trace.jsonl              the whole case, see INVESTIGATION_TRACE.md
    ├── artifacts/<sha256>       files produced by tools, named by their hash
    ├── work/<action>/           scratch folder, removed after each tool run
    └── cancel                   empty: the user cancelled this case
```

There is no database. The project had none, and the trace already holds the case, the media reference, every tool run and all evidence. A second copy could disagree with it.

| Asked for | Where it is |
|---|---|
| Investigation case | The folder and its `case_opened` event |
| Media reference | `Media` in that event: ID, SHA-256, type, size, basic facts |
| Execution record | `tool_requested`, `tool_accepted` or `tool_refused`, `tool_finished`: tool, version, fingerprint, arguments, outcome, error, duration |
| Evidence record | Inside `tool_finished`: names the tool run, the tool version and the hash of the file |

## Opening a case

```python
store = CaseStore()
with open_case(store, upload, "claim", controller, ("One take.",)) as case:
    ...
```

1. The text must fit the input mode: `media_only`, `claim`, `claims` or `question`.
2. The type comes from the content, never from the name. The original name is not stored.
3. The file is copied up to `MAX_FILE_SIZE_MB`, and hashed while copying.
4. A separate process opens it, checks it and measures plain facts such as size and duration. A file that crashes the decoder cannot stop the backend.
5. Videos longer than `MAX_VIDEO_SECONDS` (300) are refused. This limit applies to new cases only, not to `/api/analyze`.
6. The trace is written last. If anything fails before that, the folder is removed.

`IntakeError` messages are safe to show to a user.

## Running a tool

`execute_requested(case, registry)` handles the one tool call that the case is waiting for. The gate decides first, and a refusal is recorded as `tool_refused`: see [TOOL_REGISTRY.md](TOOL_REGISTRY.md). `execute()` is the internal step after the gate.

- The stored file is hashed before and after the run. If it changed, there is no evidence, only the error `media_changed`.
- Output must match the tool's manifest. If not, there is no evidence, only the error `invalid_result`.
- Success, failure, timeout and crash all end in one recorded event. The case can go on.
- Evidence is always recorded as `weak`, because no tool is validated. A tool cannot say how strong its own evidence is.
- Text copied from the file is kept apart, in `untrusted_text`.

## Reopening

`store.open(case_id)` checks the whole trace, then continues it. A tool run that was under way when the backend stopped is recorded as `interrupted`; one that had not started is `refused`. Nothing is run again by itself.

If the backend died while writing a line, that unfinished line is removed, and the case continues from the line before. Any other damage is refused, and nothing is changed.

## Privacy

- Case and media IDs are random. `CaseStore` turns an ID into a path in one place only, and refuses anything that is not an exact ID.
- Traces, evidence and error messages hold no paths. A tool result that mentions a path in the case or code folder is refused.
- An artifact can be found only through a case whose trace names it.
- The folder is ignored by Git and left out of the Docker build.
- Files are **not encrypted**. Anyone who can use this computer account, and any administrator, can read them.
- On Windows, Python 3.13 or newer closes the case folder to other users. Older versions do not, so there the folder has the rights of the folder above it.

## Deleting

`store.delete(case_id)` removes everything in a case. `store.clean_up()` removes cases untouched for `CASE_RETENTION_DAYS` (7), intakes that did not finish, and deletions that stopped halfway. The [service](SERVICE.md) calls it at its start and every hour. `case.remove_files()` deletes media and tool output of an ended case, and keeps the trace.

## Limits

- One backend process per storage folder. The check for "already open" works inside one process only. The [service](SERVICE.md) locks the folder against a second process. Code that uses `CaseStore` directly does not.
- There is no user account or permission yet. Whoever holds a case ID and can call this code can read the case. Access control belongs to step A7.
