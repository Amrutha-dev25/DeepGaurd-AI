# Project Status

Last updated: 2 January 2027. This file tracks the rebuild. The older engineering log is `deepguard-ai/PROJECT_STATUS.md`.

## Milestones

| Milestone | Status |
|---|---|
| Phase 0: audit | Done |
| Task 1: foundation and structural assessment | Done, awaiting review. Docker build and live providers not verified |
| Task 2.1: verdict logic | Done. Not checked with live providers |
| Backend architecture refactor | Done, merged |
| Frontend architecture refactor | Done, merged |
| Stage A0: safety fixes | Done, merged (PR #5) |
| Stage A1: state, trace and replay | Done, merged (PR #6) |
| Stage A2: intake, evidence storage, isolated tool runner | Done, merged (PR #7) |
| Stage A3: tool manifests, registry, approval, gate | Done, pushed on `stage-a/a3-tool-registry` |
| Stage A4: six forensic tools, health check, test reports | Done, pushed on `stage-a/a4-forensic-tools`. Five tools are approved, `scan_timeline` is not. Limits: `deepguard-ai/docs/FORENSIC_TOOLS.md` |
| Stage A5: claim policy, validator and report | Done, committed (465e210). Rules and limits: `deepguard-ai/docs/CLAIM_POLICY.md` |
| Stage A6: investigation loop, limits per case, recovery, switching off failing tools | Done on `stage-a/a6-investigation-loop` (60ecdd0), corrections awaiting review. **The planner is deterministic. There is no AI in it yet.** See `deepguard-ai/docs/INVESTIGATION_LOOP.md` |
| Consent for external services in `/api/analyze` | Done on `stage-a/a7-api-security`, awaiting review. Checked with the real provider libraries and a stand-in for the internet, not with live providers |
| Stage A7.1: queue, cancelling, recovery, scheduled deletion | Done (ca08309, PR #13). See `deepguard-ai/docs/SERVICE.md` |
| Stage A7.2: investigation API for this computer only | Done. The frontend does not use it yet. See `deepguard-ai/docs/API.md` |
| Stage A7.3: structured logs without private content, 20 MB at most | Done, awaiting review. Old debug prints of prompts and model answers are removed. See `deepguard-ai/docs/LOGGING.md` |
| Stage A7.4: hardened container | Planned, not started |
| Stage A8: evaluation cases | Not started |
| Stage B: local model as investigator | Not started |

## Current state

- Installs from a clean clone on Python 3.11, 3.12 and 3.13.
- Backend and frontend start without API keys and communicate.
- 3119 offline backend tests (on Linux; 8 more run only on Windows), 17 frontend unit tests and 17 browser tests pass.
- Final verdicts are decided by code in `backend/app/core/verdict.py`, not by a language model.
- The backend is split into packages; see `deepguard-ai/backend/app/README.md`.
- **No local deepfake detector.** The six forensic tools look for traces of edits; they cannot recognise generated media. Without external services every verdict is `inconclusive`. Each upload has to allow each service by name.
- Default models updated. None has been called with a real key.

## Known issues

| ID | Issue |
|---|---|
| ENV | `deepguard-ai/.env` still names withdrawn models |
| S1 | No authentication. Keep the app on your own machine. The investigation API refuses other computers and other websites. `/api/analyze` does not: another website can make your browser send it files and use up provider quota |
| S2 | An image at the 26-megapixel limit still needs about 2.2 GB of memory. 48 and 50 MP photos are refused |
| S3 | `/api/analyze` has no limit on video length, so a long video can keep the backend busy. New cases have one (300 s) |
| S4 | `/api/analyze` runs its checks in the backend process: a crash in a native library stops the backend. New cases use separate processes |
| S5 | Several large uploads at once can still use about 100 MB of temporary disk each |
| S7 | Text visible inside a picture still reaches the vision models |
| S6 | Each agent call now times out, but there is no limit for the whole request |
| S8 | The tool runner is a development-level safeguard, not a sandbox. Native code can still read other files and use the network. A hardened Linux container is required before public use (A7). See `deepguard-ai/docs/TOOL_RUNNER.md` |
| S9 | Stored cases are not encrypted, and there are no user accounts. Whoever has a case ID can read that case on this computer |
| S12 | The audit chain of `/api/analyze` is never deleted or rotated, so it keeps the SHA-256 of every analysed file. Retention is to be decided |
| S10 | The fingerprints detect changed tools. They do not stop someone who can edit both the code and `tools.lock`, and they do not cover installed libraries. Review every change to `tools.lock` |
| S11 | The forensic tools miss many edits and also report untouched files. See `deepguard-ai/docs/tool_reports/`. Hand-held phone videos and current phone photos are hardly tested |
| UI | Example counters and sample reports are invented, and labelled so; the contact form is disabled because nothing receives messages |
| NPM | `npm audit` reports 13 vulnerabilities |
| DOCKER | Image build not verified |

Details: `AUDIT_REPORT.md` and `TASK1_REPORT.md`.

## Next milestone

Stage A7, after A6 is reviewed.

## Commands

From `deepguard-ai/`:

```bash
uv sync                                                  # install
uv run pytest                                            # offline tests
cd frontend && npm test                                  # frontend unit tests
cd frontend && npm run lint && npm run typecheck          # frontend checks
cd frontend && npm run test:e2e                          # browser tests, offline backend
cd backend && uv run uvicorn app.api:app --port 8000     # backend
cd frontend && npm ci && npm run dev                     # frontend, port 3000
```

In Windows PowerShell 5.1, run the parts joined by `&&` as separate lines.
