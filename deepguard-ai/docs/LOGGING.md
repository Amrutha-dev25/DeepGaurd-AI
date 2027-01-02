# Operational logs

Step A7.3: `core/logs.py` and `api/request_log.py` in `backend/app/`. They say what the app is doing and what went wrong. They hold nothing about the content of a case.

| Record | Where | Holds |
|---|---|---|
| Operational log | Console, and `backend/logs/app.jsonl` | Events, codes, times. Described here |
| Evidence trace | `backend/data/cases/<case>/trace.jsonl` | Everything about one case. See [INVESTIGATION_TRACE.md](INVESTIGATION_TRACE.md) |
| Audit chain | `backend/logs/audit_chain.jsonl` | One entry for each `/api/analyze`. See below |

## A line

```json
{"time":"2027-01-02T13:55:26.035+00:00","level":"INFO","logger":"app.investigation.service","event":"case_ended","case":"3f9c1a77b0de","state":"completed","stop_reason":"no_useful_step","count":4,"duration_ms":5210}
```

One JSON object a line, ASCII only, at most 4 KB.

## The rule: named fields only

The log does not search for secrets to remove. It works the other way round: a line can hold the name of an event, and the fields listed in `FIELDS` in `core/logs.py`. Each field has an exact form, such as a number, a short code or a model name. Everything else is dropped, and `dropped` counts it.

So these have no place in a log: uploaded files and their names, metadata, claims, prompts, answers of models, verdicts, findings, reports, request bodies, headers, addresses, queries, keys, paths, and the messages of exceptions. There is no setting that changes this. `LOG_LEVEL=DEBUG` adds events, not content.

| Source | What is written |
|---|---|
| Our code | The event and its fields. Free text becomes `message_withheld`, with the line number |
| Other libraries | Only from `WARNING` on, and only which library and line. Never their text |
| Exceptions | Type, module, function and line. Never the message |
| Web server | That it runs, and where. Its own request lines are switched off |

Tests check the source code: no `print()`, no free text in a log call, no unknown field.

## Requests

`request` lines hold method, pattern of the route, status, duration and, for a refusal, its code. Successful health checks, and successful questions for the state of a case, appear only with `DEBUG`.

## Finding a case or an error

- **Case:** the log holds a reference, not the case ID, because the ID gives access to the case. To find the lines of a case you know, run this from `backend/`:

  ```
  uv run python -c "from app.core.logs import case_ref; print(case_ref('case-...'))"
  ```

- **Error 500:** the answer names a reference. Search for it in the log. The line shows the type of the error and where it happened.

## Files and limits

| | |
|---|---|
| Size | `app.jsonl` and at most three older `app-<time>.jsonl`, 5 MB each: 20 MB |
| Age | No limit. Lines go when newer ones need the space |
| One event | At most 300 lines a minute. `lines_left_out` counts the others |
| Waiting lines | At most 1,000 for each output. `log_lines_lost` counts the others |

| Setting | Default | |
|---|---|---|
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`, for our own events |
| `LOG_TO_FILE` | `true` | `false` keeps only the console |
| `LOG_DIR` | empty | Empty means `backend/logs`. Also moves the audit chain |

## When writing fails

Writing happens in threads of its own. Nobody waits for it, and no error comes back.

| Situation | What happens |
|---|---|
| Full disk | Lines are lost and counted. It is tried again after 5 seconds. Half a line never stays |
| A frozen or closed console | Only the console loses lines. The file goes on |
| Another program holds a file open (Windows) | A full file is renamed first, and the oldest is deleted only after that. If one of them fails, nothing is deleted, and writing pauses until it works. The limit holds |
| A second backend with the same folder | It logs to its console only |
| The backend is killed | The last lines can be missing. The evidence trace does not depend on this log |

## The audit chain of `/api/analyze`

Format and retention are unchanged in A7.3. Each analysis adds one entry of about 0.5 KB: request ID, SHA-256 of the file, verdict, confidence, model, fallbacks, duration, time and two hashes.

- **Nothing ever deletes or rotates it.** So the hash of each analysed file is kept without limit, longer than the 7 days of a case. Removing old entries would break the chain. How long to keep it is still to be decided.
- A failed entry is logged as `audit_entry_not_written`, and the analysis goes on.

## Known limits

- Messages of errors are hidden from the developer too. The place in the code is what is left.
- A value of the right form passes: a single lower-case word would be accepted as a `code`. The tests of the source code are there to keep such values out.
- Lines that libraries print while Python loads them come before the log is set up. Today that is a fixed notice from LiteLLM about a missing AWS package.
- The reference of a case can be computed by anybody who has its ID.
- The files are not encrypted, and not protected against changes.
