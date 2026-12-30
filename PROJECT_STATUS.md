# Project Status

Last updated: 30 December 2026. This file tracks the rebuild. The older engineering log is `deepguard-ai/PROJECT_STATUS.md`.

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
| Stage A2: intake, evidence storage, isolated tool runner | Done, pushed on `stage-a/a2-intake-runner`, not merged yet. No route uses it yet |
| Stage A3: tool manifests, registry, approval, gate | Done on `stage-a/a3-tool-registry`, awaiting review. `tools.lock` is empty: no tool is approved |
| Stage A4: forensic tools, health checks | Not started |
| Stage A5: claim policy and report | Not started |
| Stage A6: investigation loop, limits per case, recovery, switching off failing tools | Not started. **No agent exists yet** |
| Stage A7: API, scheduled deletion, hardened container | Not started |
| Stage A8: evaluation cases | Not started |
| Stage B: local model as investigator | Not started |

## Current state

- Installs from a clean clone on Python 3.11, 3.12 and 3.13.
- Backend and frontend start without API keys and communicate.
- 894 offline backend tests (on Linux; 8 more run only on Windows), 15 frontend unit tests and 16 browser tests pass.
- Final verdicts are decided by code in `backend/app/core/verdict.py`, not by a language model.
- The backend is split into packages; see `deepguard-ai/backend/app/README.md`.
- **No local deepfake detector.** Without external services every verdict is `inconclusive`.
- Default models updated. None has been called with a real key.

## Known issues

| ID | Issue |
|---|---|
| ENV | `deepguard-ai/.env` still names withdrawn models |
| S1 | No authentication. Keep the app on your own machine |
| S2 | An image at the 26-megapixel limit still needs about 2.2 GB of memory. 48 and 50 MP photos are refused |
| S3 | `/api/analyze` has no limit on video length, so a long video can keep the backend busy. New cases have one (300 s) |
| S4 | `/api/analyze` runs its checks in the backend process: a crash in a native library stops the backend. New cases use separate processes |
| S5 | Several large uploads at once can still use about 100 MB of temporary disk each |
| S7 | Text visible inside a picture still reaches the vision models |
| S6 | Each agent call now times out, but there is no limit for the whole request |
| S8 | The tool runner is a development-level safeguard, not a sandbox. Native code can still read other files and use the network. A hardened Linux container is required before public use (A7). See `deepguard-ai/docs/TOOL_RUNNER.md` |
| S9 | Stored cases are not encrypted, have no access control, and are not deleted automatically yet (A7) |
| S10 | The fingerprints detect changed tools. They do not stop someone who can edit both the code and `tools.lock`, and they do not cover installed libraries. Review every change to `tools.lock` |
| UI | Example counters and sample reports are invented, and labelled so; the contact form is disabled because nothing receives messages |
| NPM | `npm audit` reports 13 vulnerabilities |
| DOCKER | Image build not verified |

Details: `AUDIT_REPORT.md` and `TASK1_REPORT.md`.

## Next milestone

Stage A4, after A3 is reviewed.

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
