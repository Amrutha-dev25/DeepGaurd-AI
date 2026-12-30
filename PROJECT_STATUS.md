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
| Stage A0: safety fixes | Done on `stage-a/a0-safety-fixes`, not merged yet |
| Stage A1: state, trace and replay | Done, awaiting review. Infrastructure only: no agent exists yet |

## Current state

- Installs from a clean clone on Python 3.11, 3.12 and 3.13.
- Backend and frontend start without API keys and communicate.
- 542 offline backend tests, 15 frontend unit tests and 16 browser tests pass.
- Final verdicts are decided by code in `backend/app/core/verdict.py`, not by a language model.
- The backend is split into nine packages; see `deepguard-ai/backend/app/README.md`.
- **No local deepfake detector.** Without external services every verdict is `inconclusive`.
- Default models updated. None has been called with a real key.

## Known issues

| ID | Issue |
|---|---|
| ENV | `deepguard-ai/.env` still names withdrawn models |
| S1 | No authentication. Keep the app on your own machine |
| S2 | An image at the 26-megapixel limit still needs about 2.2 GB of memory. 48 and 50 MP photos are refused |
| S3 | No limit on video length, so a long video can keep the backend busy (planned for A2) |
| S4 | Checks share one process: a crash in a native library stops the backend (separate processes planned for A2) |
| S5 | Several large uploads at once can still use about 100 MB of temporary disk each |
| S7 | Text visible inside a picture still reaches the vision models |
| S6 | Each agent call now times out, but there is no limit for the whole request |
| UI | Example counters and sample reports are invented, and labelled so; the contact form is disabled because nothing receives messages |
| NPM | `npm audit` reports 13 vulnerabilities |
| DOCKER | Image build not verified |

Details: `AUDIT_REPORT.md` and `TASK1_REPORT.md`.

## Next milestone

To be chosen. See `PROPOSED_ARCHITECTURE.md`.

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
