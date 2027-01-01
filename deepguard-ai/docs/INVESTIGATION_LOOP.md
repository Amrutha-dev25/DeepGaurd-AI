# The investigation loop

Step A6 of the new investigation system: `loop.py`, `limits.py` and `investigators/` in `backend/app/investigation/`.

> **There is no AI in it yet.** The decisions come from a deterministic planner, `rules.py`: fixed rules, no model, no network. A local AI model is planned for Stage B. No API route uses the loop, and it is not approved for public use. On Windows, the separation of tool processes is a development-level safeguard only: see [TOOL_RUNNER.md](TOOL_RUNNER.md).

```python
with open_case(store, upload, "claim", RulesInvestigator.actor, ("Nobody edited this.",)) as case:
    investigate(case, ToolRegistry())          # blocks until the case is completed
report = build_report(trace_path)
```

## One step

```
        ┌──────────────────────────────────────────────────────────────┐
        ▼                                                              │
   Briefing ──► investigator ──► reply (text) ──► check everything     │
   what is known,                                 on a copy of the     │
   what is left                                   case                 │
                                                     │                 │
                     recorded: objectives, readings of evidence,       │
                     a new or revised plan, findings                   │
                                                     │                 │
                          use a tool ──► limits ──► gate ──► own process
                          open tool details ───────────────────────────┤
                          finish ──► validator ──► report
```

After **every** tool run, control goes back to the investigator, who sees the new evidence. The loop knows no tool by name and no order of steps; a test checks that.

A reply is used completely or not at all. Its parts are first tried out on a copy of the case, with the same transition rules that the trace uses.

## The planner

| | Who | Recorded as |
|---|---|---|
| Today | `RulesInvestigator`: the working planner, and later the baseline for the model | `rules` |
| In tests only | `Scripted`: hostile and broken planners in the place of the model. A simulation | `model`, named `simulated-planner` |
| Stage B | A local model behind the same interface: one method, `decide(briefing) -> text` | `model` |

The rules choose by asking: which usable tool can say something about the most open objectives? What a tool can answer comes from the [claim policy](CLAIM_POLICY.md). So the order depends on the file, on the question and on what was found:

| Observation | Reaction |
|---|---|
| A sign of a change | What it leads to comes first. Related questions become new objectives, which name that evidence |
| A weak sign about an objective | A tool of another independence group is asked first |
| A picture had to be shrunk, and nothing was found | Its quarters are searched in full size |
| A temporary failure | One more try, then the plan goes on without the tool |
| Nothing new | The plan stays |

A revised plan is a new version that names the tool call that caused it.

## Where objectives come from

| Mode | Source |
|---|---|
| Media only | Facts from intake. Each objective names its fact. What the facts do not suggest is listed as "not investigated" |
| One claim, several claims | The user's words, split into sentences and kinds. Each objective quotes its part. Claims that cannot be true together, such as two different cameras, are linked before any tool runs |
| Question | The question, turned into checks |
| All modes | Later also evidence, if it raises a new question |

Who, where, when it really happened and with which device always stays unresolved: the file cannot show it.

## What an investigator sees

Mode, the user's words, type, size and facts of the file, objectives, plan, one line for each usable tool, earlier calls, evidence, findings, what is left, and why its last reply was refused. Arguments are described only for tools in the plan, used before, or opened. With more than 12 tools, only categories are listed.

It does **not** get a path, file name, case ID, hash, fingerprint, setting or key. Text from the file is marked, and cut to 200 characters. It gets a copy, and nothing it could call.

## Limits

| Limit | Setting | Start value |
|---|---|---|
| Tool calls that ran | `INVESTIGATION_TOOL_CALLS` | 10 |
| Questions to the planner, including bad replies | `INVESTIGATION_PLANNER_CALLS` | 14 |
| Time of the investigation | `INVESTIGATION_SECONDS` | 300 s |
| Time of one tool | `INVESTIGATION_TOOL_SECONDS` | 30 s |
| Memory of one tool | `INVESTIGATION_TOOL_MEMORY_MB` | 2048 MB |

They come from the architecture and are first guesses. The last two can only lower what a tool's manifest allows: `find_copied_regions` would allow itself 90 s and `inspect_frames` 120 s. A tool also gets no more time than the investigation has left. Used calls and time are counted from the trace, so a restart gives nothing back. Time in which the app was off does not count.

## When something goes wrong

| Situation | What happens |
|---|---|
| Invalid reply | Refused, with the reason in the next briefing. The second in a row ends the planner's control |
| Planner does not answer | The rules take over at once |
| Takeover | `control_changed` in the trace, and "degraded mode" in the report. Nothing after it is shown as the model's |
| The rules fail too | The case ends as inconclusive |
| Unknown, unapproved or changed tool, wrong arguments | The gate refuses. The planner sees why |
| The same step again | Refused, with the number of the earlier call. Spelling numbers differently does not help |
| A temporary failure, such as a timeout or crash | The same step may be asked for once more |
| Two failures in a row of one tool | It is not offered again in this case |
| Failures on three different files in a row | The tool is switched off until the next start |
| Cancelled, or a limit reached | The findings so far are validated and reported |
| App or computer stops | `store.open()` and `investigate()` continue. Finished tools do not run again. A half-written last line is removed, and `loop_started` records how many bytes |

## Known limits

- The rules understand **English key words**, not meaning. An unknown claim becomes "cannot be seen in the file". Somebody can phrase a claim so that they ask the wrong question.
- The rules read evidence with the same policy code as the validator. So with them, the validator rarely has to lower anything. It matters for a model.
- There is no way to ask the user something back. The architecture does not define one.
- Cancelling takes effect between steps. A running tool ends first, after 30 s at most, plus its start.
- A planner that hangs forever leaves a waiting thread behind. A model client must have its own time limit.
- `find_copied_regions` may need more than 30 s on a slow computer. It then counts as a temporary failure. Time it on your laptop before changing the limit.
- Nothing calls `health.py` or `clean_up()` yet. That comes with the API (A7).
