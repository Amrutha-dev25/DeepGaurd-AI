# Project Status

Last updated: 29 December 2026. This file tracks the rebuild. The older engineering log is `deepguard-ai/PROJECT_STATUS.md`.

## Milestones

| Milestone | Status |
|---|---|
| Phase 0: audit | Done |
| Task 1: foundation and structural assessment | Done, awaiting review. Docker build and live providers not verified |
| Task 2.1: verdict logic | Done, awaiting review. Not checked with live providers |

## Current state

- Installs from a clean clone on Python 3.11, 3.12 and 3.13.
- Backend and frontend start without API keys and communicate.
- 183 offline backend tests and 3 frontend tests pass.
- Final verdicts are decided by code in `backend/app/verdict.py`, not by a language model.
- **No local deepfake detector.** Without external services every verdict is `inconclusive`.
- Default models updated. None has been called with a real key.

## Known issues

| ID | Issue |
|---|---|
| ENV | `deepguard-ai/.env` still names withdrawn models |
| V8 | Contact form crashes the page; `npm run lint` reports it |
| S1 | No authentication |
| S6 | Each agent call now times out, but there is no limit for the whole request |
| UI | Invented statistics; Playwright test cannot pass |
| NPM | `npm audit` reports 13 vulnerabilities |
| DOCKER | Image build not verified |

Details: `AUDIT_REPORT.md` and `TASK1_REPORT.md`.

## Next milestone

To be chosen. The verdict errors listed first in `PROPOSED_ARCHITECTURE.md`, Phase 1, are fixed; V8 remains.

## Commands

From `deepguard-ai/`:

```bash
uv sync                                                  # install
uv run pytest                                            # offline tests
cd frontend && npm test                                  # frontend verdict tests
cd backend && uv run uvicorn app.api:app --port 8000     # backend
cd frontend && npm ci && npm run dev                     # frontend, port 3000
```

In Windows PowerShell 5.1, run the parts joined by `&&` as separate lines.
