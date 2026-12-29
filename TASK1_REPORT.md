# Task 1 Report: Foundation, Reproducibility and Structural Assessment

29 December 2026. IDs such as V1 refer to `AUDIT_REPORT.md`.

## 1. Summary

| Before | After |
|---|---|
| A clean install could not start: LiteLLM was not declared | Installs and starts on Python 3.11, 3.12 and 3.13 |
| Default models had been withdrawn by their providers | Defaults point to models currently listed. **Not called with real keys** |
| Failed providers could look like a real investigation, "inconclusive, 50%" | The result says no analysis was performed: confidence 0, model `none` |
| Test collection stopped with 8 errors | 101 passed, 0 failed, 0 skipped, all offline |

**Not verified:** the Docker image build, any real provider, and running on your Windows machine.

**There is still no local deepfake detector.** Offline mode measures files; it does not detect.

## 2. Repository protection

- Repository: `D:\adk-workspace`, branch `main`, commit `f47d444`. One commit behind GitHub, which only removes a PDF.
- Before the changes there were no modified tracked files. Untracked: the two audit documents, `DEEPGUARD/` and `DEEPGUARD.zip`.
- Work was done and tested in a separate clone, then copied in.
- Nothing was committed, moved, renamed or deleted, and no `.env` file was changed. Only variable names, whether each had a value, and non-secret model, URL and switch lines were read.
- Changes are uncommitted on `main`. Proposed branch, which keeps them: `git switch -c task1-foundation`.

## 3. Files changed

| File | Reason |
|---|---|
| `pyproject.toml`, `uv.lock` | Declare missing packages; support Python 3.13 |
| `backend/app/config.py` | Current models, `OFFLINE_MODE`, supervisor fallback, placeholders treated as empty |
| `backend/app/agents/provider_factory.py` | One place for provider rules, availability and startup status |
| `backend/app/agents/supervisor_agent.py` | Removed a hardcoded Groq URL |
| `analysis_agent.py`, `report_agent.py`, `router_agent.py` | Model names in descriptions |
| `backend/app/api.py` | Startup and readiness report the mode |
| `backend/app/runner.py` | Skip unusable providers, enforce the agent timeout, supervisor fallback, honest no-result |
| `backend/app/tools/search.py` | Respects `OFFLINE_MODE` |
| `.env.example`, `/.env.example` | Current models; comments no longer load as keys; new settings |
| `Dockerfile`, `.dockerignore` (new) | Install from `uv.lock`; keep secrets out of the image |
| `/docker-compose.yml` | Optional `.env`; correct audit log path; separate `node_modules` |
| `/start_all.bat` | Correct frontend port in the message |
| `.gitignore` | Ignore renamed environments such as `.venv-old` |
| `frontend/package.json`, `package-lock.json` | Declare `@playwright/test` |
| `backend/tests/conftest.py` (new) | Tests never use your keys or your audit log |
| `backend/tests/test_foundation.py` (new) | 38 test cases for this task |
| `backend/tests/test_pipeline.py` | New model names; one broken test corrected |
| `backend/tests/e2e/conftest.py` | Test server no longer writes to your audit log |
| `README.md`, `/README.md` | Setup, modes, variables, limits |

New at the repository root: this report, `CURRENT_ARCHITECTURE.md`, `PROPOSED_ARCHITECTURE.md` and `PROJECT_STATUS.md`.

## 4. Dependency issues

| Issue | Fix |
|---|---|
| `litellm` missing: **the cause of the startup failure** | Declared `>=1.83.7,<1.86.0`, locked at 1.85.4 |
| `tavily-python` missing, so search silently returned nothing | Declared |
| `requests` used by scripts but undeclared | Added to development packages |
| NumPy limited to below 2.0, which has no Windows build for Python 3.13 | Range widened; lock updated |
| `@playwright/test` missing | Declared |
| Dockerfile had its own unpinned package list | Uses `uv.lock` |

**LiteLLM version.** ADK 2.2.0's optional extra asks for 1.83.14 or lower. Following that would have downgraded 12 other packages, so the already locked 1.85.4 was kept. The suite, including the real ADK and LiteLLM code calling a local test server, passes with both versions.

**The `.pth` workaround is no longer needed.** `uv sync` removes packages that are not declared, such as torch and tensorflow in your current environment. Rename `.venv` before running it.

**Not changed:** `npm audit` lists 13 vulnerabilities (2 critical, 7 high, 4 moderate). Unused frontend packages remain. Both need a separate decision.

## 5. Provider configuration

Checked against the providers' own pages:

| Role | Old default | Status | New default |
|---|---|---|---|
| Router, report | Groq `llama-3.3-70b-versatile` | Shut down for free and developer accounts | `groq/openai/gpt-oss-120b` |
| Vision fallback | NVIDIA `nemotron-nano-12b-v2-vl` | Free endpoint deprecated | `nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b` |
| Supervisor, fallback | `gemini-2.5-flash` | Limited to existing users | `gemini-3.5-flash-lite` |
| Primary vision | NVIDIA Nemotron Omni | Available | Unchanged |

Pages: console.groq.com/docs/deprecations, build.nvidia.com, ai.google.dev/gemini-api/docs/models.

**Behaviour now**

- No key, a placeholder key or an unknown model name: the stage is skipped with a clear startup message.
- `OFFLINE_MODE=true` blocks all external calls, even with keys set.
- `GET /health/ready` reports `offline`, `degraded` or `full`. It checks settings, not whether keys work.
- If the Gemini supervisor fails, the Groq supervisor is tried. The code documented this but did not do it (V3).
- `detection_available: true` means some service can give a verdict. A vision language model counts, although it is not a validated detector.

**Check with real keys:** `gpt-oss-120b` spends tokens on reasoning, and the 1,024-token limit may cut off its answers.

### You need to edit your `.env`

Your settings override the new defaults, and still name the old models. In `deepguard-ai/.env`:

```
ROUTER_MODEL=groq/openai/gpt-oss-120b
REPORT_MODEL=groq/openai/gpt-oss-120b
FALLBACK1_MODEL=nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b
FALLBACK2_MODEL=gemini-3.5-flash-lite
SUPERVISOR_MODEL=gemini-3.5-flash-lite
```

Docker now reads this file too, so `/.env` is no longer used.

## 6. Startup verification

Tested on Linux, not on your Windows machine.

| Check | Result |
|---|---|
| Original code, clean install | **Failed**: LiteLLM import error |
| Backend with no `.env` | Started, `offline` |
| Backend with the unedited template | Started, `offline` |
| Backend with invalid model names | Started; bad names listed and skipped |
| All five GET routes | 200 |
| Image and video upload, offline | 200, `inconclusive`, 6.7 s and 15.4 s |
| `.exe` upload | 400 |
| Frontend `npm ci`, build, dev server | Worked, port 3000 |
| Upload through the page in Chrome | Worked; page showed "Inconclusive", 0%, and the explanation |
| Windows packages for Python 3.11-3.13 | Resolve without compiling; not installed on Windows |
| Compose file | Valid |
| Dockerfile's Python install steps, run directly on 3.11 | Worked; app imports |
| **Docker image build** | **Not verified**: Docker Hub was blocked in the test environment |

**Provider failures**, using a local server that imitates them:

| Situation | Result |
|---|---|
| Refused connection, 410, 429 or 500 from language models | 200, `inconclusive`, 10-12 s |
| Language models never answer | 200, `inconclusive`, but after **250 s** |
| Sightengine returns 500 | 200, `inconclusive`, confidence 0 |
| Sightengine imitation returns 0.97 | `fake`, 0.97, passed through correctly |

## 7. Commands executed

```bash
git clone https://github.com/Amrutha-dev25/DeepGaurd-AI.git
uv lock --upgrade-package numpy
uv sync --frozen                              # Python 3.11, 3.12, 3.13
uv sync --frozen --no-dev --no-install-project # Dockerfile step
uv run pytest -q
cd backend && uv run uvicorn app.api:app --port 8000
curl http://localhost:8000/health/ready       # and the other GET routes
curl -F "file=@<media>" http://localhost:8000/api/analyze
cd frontend && npm ci && npm run build && npm run dev
npm install -D @playwright/test@1.62.0
npm run lint && npm audit
docker compose config -q
docker build --check .                        # blocked: Docker Hub
```

`uv run` is shown for readability; the environment's own Python was called directly.

## 8. Test results

| | Original | Original, with LiteLLM added and scratch scripts skipped | Now |
|---|---|---|---|
| Passed | 0 | 62 | **101** |
| Failed | 8 collection errors | 1 | **0** |
| Skipped | 0 | 0 | **0** |

The same 101 pass on Python 3.11, 3.12 and 3.13.

**What these tests do not show**

- **No test contacted a real provider.** Provider behaviour was imitated or absent.
- The existing pipeline tests (6) and "E2E" tests (9) run without a detector here. They check the structure of the response and accept any verdict, so they say nothing about detection.

| Needs live credentials | Not executed because |
|---|---|
| The same tests with `RUN_LIVE_TESTS=1` | No keys were used, to avoid spending your quota |
| New model names, answer format, token limits | Same |
| `run_evaluation.py` on the 20 files | Same. Accuracy after the model change is unknown |

| Not executed | Reason |
|---|---|
| Seven scratch scripts | They call paid APIs, open fixed `D:/` paths and assert nothing |
| `e2e_verify_all.py` | Manual script, not part of the suite |
| Playwright test | Uses port 5173, a missing `sample.mp4` and page elements that do not exist |

`npm run lint` reports one error: `Check` is not imported in `App.tsx`. The build still works. It was left alone because it does not block startup.

## 9. Behaviour changes to review

1. With no detector, confidence is now 0 instead of 0.5 and `model_used` is `none`.
2. Agent timeouts are now enforced. A slow model that used to finish late is now cut off.
3. LiteLLM no longer loads `.env` files by itself; the app passes its settings.
4. `/health/ready` and the analysis response have extra fields. None were removed.

## 10. Remaining blockers

| Blocker | Who |
|---|---|
| `.env` names withdrawn models | You |
| New models untested with real keys | You, or with your permission |
| Docker build | You: `docker compose up --build` |
| Verdict errors V1, V2, V4, V5, V10 | Next task |
| No limit on total request time | Next task |
| `start_all.bat` still opens an `adk web` window with no agent to load | Harmless; next task |
| No local detector | Later milestone |

## 11. Decisions needed

1. Create the `task1-foundation` branch and commit these changes?
2. What should happen to `DEEPGUARD/`, `DEEPGUARD.zip` and the nested `.git`? Until then, avoid `git add .`.
3. Approve the target structure and migration order in `PROPOSED_ARCHITECTURE.md`?
4. Approve fixing the verdict errors before moving files or adding a model?
5. Update vulnerable and unused frontend packages?
