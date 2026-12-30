# Investigation state, trace and replay

Step A1 of the new investigation system. Step A2 stores and fills these traces. It lives in `backend/app/investigation/`.

**This is infrastructure only.** There is no agent, investigation loop, model call or forensic tool yet, and no API route uses it.

## The idea

The trace is the only source of truth. State is always computed from it:

```
state after event n  =  apply_event(state after event n-1, event n)
```

Recording and replaying use the same function, so they cannot disagree.

| File | Holds |
|---|---|
| `models.py` | Typed, frozen records: input, objectives, plan, tool calls, evidence, findings, validation, report |
| `events.py` | The 15 event types, and who may write each one |
| `transitions.py` | `apply_event()`: a pure function that refuses steps that are not allowed |
| `trace.py` | `TraceRecorder`, `iter_trace()`, `replay_steps()`, `replay()` |

These four files import nothing else from `app`. A test enforces this. The same package also holds `storage.py`, `intake.py` and `execution.py` from step A2, which write traces. See [CASE_STORAGE.md](CASE_STORAGE.md).

## A case from start to end

```mermaid
stateDiagram-v2
    [*] --> investigating: case_opened
    investigating --> investigating: objective, plan, tool call, evidence, finding
    investigating --> stopped: investigation_stopped
    stopped --> stopped: finding_validated
    stopped --> completed: report_completed
    investigating --> failed: case_failed
    stopped --> failed: case_failed
```

Input modes: `media_only`, `claim`, `claims`, `question`. The mode says what the user sent. One claim can still lead to several objectives.

## Who decides

Every event names an actor: its kind, name and version.

| Actor | May write |
|---|---|
| `model` or `rules` | `objective_added`, `plan_set`, `tool_requested`, `evidence_assessed`, `finding_proposed`, `investigation_stopped` |
| `code` | `case_opened`, `control_changed`, `model_called`, `tool_accepted`, `tool_refused`, `tool_finished`, `finding_validated`, `report_completed`, `case_failed`, and `investigation_stopped` for limits, invalid replies and cancelling |

- Only the investigator **in control** may decide. If the rules take over from a model, a `control_changed` event must come first. A hidden rescue is therefore refused.
- A model cannot approve its own tool call, write its own tool result or validate its own finding.

## Main rules

- Every objective names its source: the user's exact words, a fact from intake, or earlier evidence.
- A plan must exist before the first tool call. A revised plan names the tool call that caused it.
- One tool call is open at a time.
- Evidence must match the tool, version and file of the call that produced it.
- A supported or contradicted finding must cite evidence that exists.
- Validation may keep a status or lower it to `unresolved`. It can never raise one.
- The report must match the validated findings exactly. There is no "authentic" result.

These are structural rules. Whether evidence is *strong enough* for a claim is decided by the claim policy, which comes in step A5.

## The file

One JSON object a line, UTF-8, `\n` line endings, written with sorted keys and no extra spaces.

| Field | Meaning |
|---|---|
| `schema_id` | `deepguard.trace/1` |
| `case_id`, `seq` | The case, and the position. Order comes from `seq`, not from the clock |
| `at` | Time in UTC |
| `actor`, `payload` | Who, and what happened. `payload.type` names the event |
| `previous_hash` | Hash of the line before, or `null` |
| `hash` | SHA-256 of this line without `hash` |

Large outputs are not stored. The trace names them by hash and size (`ArtifactRef`). A line may hold 256 KB at most.

**Privacy:** there is no field for a path or file name. Prompts and model replies are kept only as hashes. A model gives a reason of at most 400 characters, and its private reasoning has no place in the format. `untrusted_text` can hold text from the file, so treat a trace as private data.

## Replay contract

1. Replay reads one file. It runs no tool, calls no model and uses no network or clock.
2. The same file always gives the same state. `state_hash()` compares two states.
3. Every line is checked before use: form, hash, link to the previous line, fields and transition rules.
4. Any problem raises `TraceError` with the line or event number. Nothing is repaired or skipped.
5. Replay repeats what was **recorded**. Asking a model again may give a different investigation.

```python
with TraceRecorder(path, case_id, opened, code_actor) as recorder:
    recorder.record(actor, payload)      # checked, written to disk, then applied
    saved_head = recorder.head

state = replay(path, expected_head=saved_head)
```

## What the hash chain can and cannot show

| Change | Detected? |
|---|---|
| A line edited, removed, moved or repeated | Yes |
| Lines cut from the end | The case is then unfinished. Detected directly with `expected_head` |
| Whole file rewritten with new hashes | Only with an `expected_head` kept somewhere else. Impossible steps are still refused |

## Changing the format

| Change | How |
|---|---|
| A new tool, evidence type, argument or fact | Nothing to do. These are open values |
| A new optional field with a default | Allowed. Old traces stay valid, because hashes cover the text as written. Older versions of the app refuse the new traces |
| A new event type | Add the record, its owner in `ALLOWED_ACTORS` and its rule in `transitions.py`. A test fails if one is missing |
| Removing, renaming or changing the meaning of a field, or tightening a rule | Needs `deepguard.trace/2`, and the reader for version 1 must stay |

`tests/unit/data/trace_v1.jsonl` is a saved version 1 trace. If its test fails, fix the code, not the sample.

## Not done yet

- Repairing an unfinished last line. It is reported, and the events before it stay readable, but such a case cannot be continued yet (A6). `TraceRecorder.resume()` continues a trace that is complete.
- The claim policy (A5), limits and the loop (A6), API access (A7).
- One recorder is for one thread. Two processes must not share a case.
