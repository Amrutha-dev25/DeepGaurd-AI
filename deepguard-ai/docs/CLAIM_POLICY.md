# Claim policy, validator and report

Step A5 of the new investigation system: `policy.py`, `validator.py` and `report.py` in `backend/app/investigation/`. They decide what evidence may support. **They are fixed rules in code, without a model.** The [investigation API](API.md) is the way to use them. The [investigation loop](INVESTIGATION_LOOP.md) writes the cases.

The investigator (later a model or the rules) *proposes* links and findings. Code checks them, and can only keep or lower them.

```
trace ──► check_evidence() ──► review() ──► overall_result() ──► trace ──► build_report()
          is it real?          what may     one of four          decisions  JSON or Markdown
                               stand?       results              recorded
```

`conclude(case, registry)` does this once for a stopped case. It runs no tool and plans nothing.

## Is the evidence real?

Every record is checked again, even though the trace rules already refuse most mistakes. A record is **not used**, but stays visible with its problem, if:

| Problem | Meaning |
|---|---|
| `duplicate_id`, `unknown_tool_run` | The ID is used twice, or no tool run produced it |
| `tool_run_failed` | That run did not succeed |
| `other_case` | It names another case, or none |
| `other_media`, `wrong_media_type`, `media_changed` | It is about another file, or the stored file has changed |
| `other_tool`, `tool_not_approved`, `other_tool_version` | Another tool, or not the version and fingerprint approved now |
| `differs_from_manifest`, `malformed_values` | The type, group, values or text are not what the tool can return |
| `strength_too_high` | Stronger than the policy allows |

## Strength

| Strength | Today |
|---|---|
| Measured | Single *values* that a tool counts or reads directly, named in `policy.py`. For example `frame_count`, `container`, `progressive` |
| Strong | **No tool.** It needs a test report that meets the approved bar, including false alarms, and then a change of the policy |
| Weak | Every record of the five approved tools, and every tool or version that the policy does not know |
| Context | Settles nothing |

Strength belongs to a tool *version*. A new version starts as weak. Lengths such as `movie_seconds` are not measured: the file only states them.

## What a record shows

For each tool and each kind of objective, a small function in `policy.py` reads the **typed values**. It never sees text from the file. A record counts towards a status if the investigator linked it as what it shows, or cited it in the finding without another view of it. A contradiction that was passed over is still shown, and still prevents "supported".

## Statuses

| Status | Allowed when |
|---|---|
| Supported | A measured value satisfies the check, or a consistency question (`metadata_consistency`, `file_structure`) is confirmed. Nothing may contradict it |
| Contradicted | One measured conflict. Or one strong conflict. Or two weak conflicts of different independence groups. **Supporting evidence does not erase them**; both sides are shown |
| Unresolved | Everything else, with one of eight reasons |

- **No trace is never "supported".** The other integrity questions have no confirming reading at all.
- Conflicts are never averaged. A conflict that is too weak to contradict leaves the objective unresolved, however much supports it.
- Records of one independence group count once. All neural detectors share one group.
- A detector score is weak evidence like any other. With a weak conflict of *another* group it can contradict. Alone it cannot, however many detectors agree, and it never supports. No detector is connected today.
- `outside_context` and `other` always stay unresolved.

The reasons are: no relevant evidence, weak evidence only, conflicting evidence, tool unavailable, outside context, limit reached, insufficient measurement, and **not concluded**. Seven of them say what the evidence lacks. The last one says that it lacks nothing: it allows a conclusion that the investigator did not propose, or got wrong. Code may only lower a conclusion, so it does not draw this one itself. The report names it ("The policy would allow: ..."). It is never used when a correct proposal was made.

### Checks of a measurable property

An objective can carry a check, such as `frame_count equals 900`. There is no list of allowed properties: every measured value works. Code runs the comparison. The expected value must be in the user's own words, or be the fact or evidence that the objective names. Numbers are compared to the decimals that were stated.

## Overall result

| Result | When |
|---|---|
| Evidence of alteration | An integrity question is contradicted by measured or strong evidence |
| Suspicious findings, not established | Only weak signs, whether or not an objective asked about them |
| No alteration evidence found | Every check that applies was completed by every tool for it, and the investigation was not cut off. The report says that this is not proof |
| Inconclusive | Everything else: checks missing or not approved, a limit, a serious sign that was not concluded, or only detector scores point to an alteration |

There is no "authentic" result. `/api/analyze` keeps its own verdicts.

## The report

`build_report(trace)` needs only the trace, so the same trace always gives the same report. A later policy or approval cannot change a finished case. `to_markdown()` turns it into text.

- All sentences are fixed texts. The model's explanations stay in the trace.
- Every finding cites accepted evidence, or the report is refused.
- Text from the user or the file appears only as a marked quotation.
- Each entry is labelled: observed, inferred, needs outside context, or needs more evidence.
- It shows who proposed each finding (model or rules), what code lowered, and any change of control.

## What an evidence record holds

`evidence_records(trace)` gives one complete record for each piece of evidence, also before the case is finished.

| Field | Stored in |
|---|---|
| Evidence ID, case ID, media SHA-256, tool, version, fingerprint, provider, values, untrusted text, strength, group, limits | The evidence itself |
| Exact arguments, times of request, start and end | The trace events of the same tool run |
| Relation to each objective | The investigator's link, and the reading by code. Both are shown |
| Validation state | The report event: accepted, or refused with a problem |

Arguments and times are not copied, because two copies could differ. The link is exact: one tool call is open at a time, its ID is used once, and evidence must name that call, its tool, its version, this file and this case. The record names the number and hash of each event, so a changed argument or time is noticed.

## Adding a tool

An approved tool that the policy does not know gives weak evidence that settles nothing. To use it, add a `ToolRule` to `_RULES` with its readings, and the cases to `tests/unit/test_claim_policy.py`. Give the policy a new version. Only values that are counted or read directly belong in `measured`.

## Known limits

- **"Evidence of alteration" cannot be reached today**, because no tool is strong.
- Videos always end as inconclusive or suspicious: no approved tool checks continuity (`scan_timeline`).
- No approved tool measures a frame rate, so such a claim stays unresolved. Facts from intake are shown, but are not evidence.
- Code checks the number, not the meaning. If an investigator compares "900 frames" with the wrong property, the report shows exactly what was compared, and a person has to notice.
- `names_editor` and similar signs are weak: converting a file also leaves them.
- Withdrawing the approval of a tool before `conclude()` makes its evidence unusable.
- A case whose report would be larger than 256 KB fails openly, instead of hiding evidence.
