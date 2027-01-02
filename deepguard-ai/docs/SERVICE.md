# The investigation service

Step A7.1 of the new investigation system: `service.py` in `backend/app/investigation/`. It accepts files, runs a few investigations at a time, continues them after a restart, and deletes what is no longer needed.

> **Nothing starts it yet.** No API route uses it, and the app does not create it at startup: both come with the API, the next step of A7. It has no access control, and it is not approved for public use.

```python
service = InvestigationService(CaseStore(), ToolRegistry())
service.start()                              # continues unfinished cases
case_id = service.submit(upload, "claim", ("Nobody edited this.",))
service.status(case_id)                      # queued, running, completed, ...
service.cancel(case_id)
service.report(case_id)
service.stop()
```

All methods can be called from any thread. `start`, `submit`, `cancel` and `stop` block, so async code calls them with `asyncio.to_thread`.

## Where the truth is

The queue is a list of case IDs in memory. Everything else about a case is in its trace. There is no queue file and no database that could disagree with it. The trace format, the loop, the gate and the validator are unchanged.

## Limits

| Limit | Setting | Value |
|---|---|---|
| Investigations at the same time | `INVESTIGATION_WORKERS` | 1 (at most 4) |
| Waiting investigations, including files in intake | `INVESTIGATION_QUEUE_SIZE` | 5 (at most 100) |
| Files checked at the same time | fixed | 1. Others wait up to 60 s, then `ServiceBusy` |
| Waiting for running tools at shutdown | `stop(timeout)` | 45 s |
| Cleaning up | fixed | at the start, then every hour |
| Keeping reports and traces | `CASE_RETENTION_DAYS` | 7 days, at least 1 |

- **Memory:** each worker and the one file check can need `INVESTIGATION_TOOL_MEMORY_MB` (2 GB) at the same time. With one worker that is 4 GB in the worst case. This is calculated from the limits, not measured.
- **Waiting time:** an investigation has 300 s, and one worker runs them one after another. The last of five waiting cases can therefore wait about 25 minutes, or longer after a restart.
- **Disk:** media exists only for unfinished cases. With the standard settings that is at most 7 files of 100 MB, plus interrupted and damaged cases.
- A full queue refuses a file before it is read. After a restart, all unfinished cases are queued, even if they are more than the limit. New files are refused until there is room.

## States

| State | Meaning |
|---|---|
| `queued` | Waiting, with its position |
| `running` | A worker has it |
| `cancelling` | Cancelled, but a running tool still has to end |
| `completed` | There is a report. `stop_reason` says why it ended: also `cancelled` or `limit_reached` |
| `failed` | Ended by an internal error, without a report |
| `interrupted` | Nobody works on it now. It continues after the next start |
| `unreadable` | Its trace is damaged. It is left as it is until the retention period ends |

## Cancelling and time limits

- A running tool may end. No other tool starts. What was found so far is validated and reported.
- A waiting case ends at once, also while all workers are busy.
- The cancellation is noted in the case folder, so a crash does not forget it.
- A case that has already ended stays as it is.
- The time limits of A2 and A6 apply unchanged. The time in the queue is not part of the 300 s.

## When something goes wrong

| Situation | What happens |
|---|---|
| Error inside one investigation | That case is `failed` with `internal_error`. Its media is deleted. The worker takes the next case |
| The trace cannot be written, for example because the disk is full | The case is `interrupted`, and its media stays. It continues after the next start, not before |
| The backend stops normally | Cases are paused between two steps. The trace shows no failure and no cancellation |
| A tool is still running after 45 s | `stop()` returns `False`. The storage stays locked until that thread ends or the process exits |
| The backend crashes or is killed | The next start continues. The tool run that was cut off is recorded as `interrupted`. Finished tools do not run again |
| A case stops the backend every time | It comes back after each start, until `CASE_RETENTION_DAYS` after the upload. Then it is deleted |
| One stored case is damaged | It is logged and skipped. The others continue |
| A file cannot be deleted, for example because a virus scanner has it open | Tried again every hour and at each start |
| A second backend uses the same folder | Its `start()` raises `StorageInUse` |
| A tool is broken on this computer | The health check at the start switches it off. Uploads are accepted meanwhile, but investigations wait for it |

## Locks

| Lock | Given back |
|---|---|
| Storage folder, `.in-use` | By the operating system when the process ends, however it ends. The file stays, and means nothing by itself |
| Open case | In memory only. Also if closing the trace fails |
| Place in the queue | Also if intake refuses the file or fails |

## What is deleted when

| | When |
|---|---|
| Media, tool output, scratch files | As soon as the case is `completed` or `failed` |
| Trace, and so the report | `CASE_RETENTION_DAYS` after its last entry |
| Intake that did not finish | After one hour, by the next cleanup |
| Unfinished case | `CASE_RETENTION_DAYS` after the upload, at the next start |

The report is built from the trace, so it is the same before and after the media is deleted. The trace does not record the deletion. Files are deleted normally, not overwritten.

## Known limits

- **A crash while the first objectives are written can lose some of them.** The planner writes them one after another. If the backend dies between two of them, the planner (A6) does not add the rest. A claim of the user can then stay unexamined, although the stop reason is `enough_evidence`. In the tested cases the overall result became `inconclusive`. A stop that ended in time cannot cause this.
- A thread cannot be stopped from outside. If the operating system never returns from a file access, that worker stays busy until the backend is restarted.
- The lock works on a local disk. Network folders were not tested.
- `/api/analyze` does not use the service. It has no queue, and a file in `backend/app/uploads` stays there if the backend is killed during an analysis.
