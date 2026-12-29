# DeepGaurd-AI: Project Inventory

Companion to `AUDIT_REPORT.md`. IDs such as B1, V4 and S15 refer to that report. Paths are relative to `deepguard-ai/` unless they start with `/`, which means the repository root `D:\adk-workspace`.

**Nothing here has been deleted or moved.** "Later action" is a proposal for your approval.

| Label | Meaning |
|---|---|
| CORE | Essential to the working application |
| USEFUL | Valuable support |
| REDUNDANT | Duplicates something else |
| OBSOLETE | No longer relevant |
| UNUSED | No reference found from running code |
| GENERATED | Build, cache or runtime output |
| UNKNOWN | Not enough evidence |

"Unused" was checked by searching all Python, TypeScript, JavaScript, script and workflow files for references.

---

## 1. Backend application (`backend/app/`)

| File | Class | Evidence | Later action |
|---|---|---|---|
| `__init__.py` | CORE | Imports the FastAPI app, so importing any `app.*` module loads the whole server | Empty it |
| `api.py` | CORE | The only API entry point | Split routes, schemas and upload handling |
| `runner.py` | CORE | Called by `api.py:212`. 2,228 lines, 99 `print` calls | Split |
| `config.py` | CORE | Imported throughout. `rate_limit_per_minute`, `router_api_key` and `image_target_size` are never read by the app | Remove or connect them |
| `agents/provider_factory.py` | CORE | Creates every model | Keep the idea; one configurable function can replace 11 |
| `agents/analysis_agent.py` | CORE | Used by the supervisor loop. Contains the invalid ranges (V4) | Rewrite prompt |
| `agents/supervisor_agent.py` | CORE | The one real agent decision. `create_supervisor_agent()` never runs | Evolve into the investigator |
| `agents/report_agent.py` | USEFUL | Runs on every request, but its text is never displayed. The templated fallback is good | Keep; show output |
| `agents/router_agent.py` | REDUNDANT | Its output does not choose the route | Merge or remove |
| `providers/sightengine.py` | CORE | The only real detector today | Move to `detectors/external/`; fix V7 |
| `preprocessing/image_pipeline.py` | CORE | Supplies metrics and diagnostic images. Normalise, face crop, CLAHE and denoise results are discarded | Merge into `vision/` |
| `preprocessing/video_pipeline.py` | UNUSED (results) | Runs on every video, but no code reads its frames, flow or face counts | Replace |
| `tools/forensics.py` | CORE | `collect_forensic_context` is called by the runner. `all_forensic_tools` is used only by a test | Keep the collector |
| `tools/ela.py`, `fft.py`, `noise.py`, `jpeg.py`, `clone.py`, `exif.py` | USEFUL | Called by the collector. The code runs; the interpretation is unvalidated | Keep as features for a trained model |
| `tools/temporal.py` | USEFUL | Called by the collector. Mean frame difference only | Replace with a real temporal method |
| `tools/search.py` | USEFUL | Attached to the report agent. `tavily` is undeclared, so it returns nothing | Declare it or remove |
| `tools/security.py` | REDUNDANT | Never imported. Near copy of `guardrails/injection.py` | Remove |
| `guardrails/validation.py` | CORE | Used by `api.py` and the runner | Keep; change to an allow-list |
| `guardrails/injection.py` | CORE | Used by `api.py` and the runner. Weak and prone to false alarms (S11) | Replace the approach |
| `guardrails/schema.py` | UNUSED | Referenced only by tests. Its min/max checks sit outside the loop, so they test only the last field | Replace with Pydantic |
| `guardrails/moderation.py` | UNUSED | Two functions are used by tests; none by the app. The README describes features it lacks | Remove |
| `services/report_service.py` | CORE | Builds the response and Markdown | Keep |
| `services/audit_service.py` | USEFUL | Writes every run. Writing works; `verify_chain` is wrong (V9) | Fix |
| `services/pdf_service.py` | USEFUL | Runs on every request; output is discarded. Skips table rows and does not wrap long lines | Return it, or drop it |
| `uploads/` | GENERATED | Runtime folder, currently empty | Move outside the source tree |

### Unused code inside files that are in use

| Item | Location |
|---|---|
| `_fuse_confidence` (115 lines) | `runner.py:415` |
| `evidence_sufficient` | `runner.py:1069` |
| First `_new_request_id`, silently replaced by the second | `runner.py:144` and `572` |
| `timeout` parameter | `runner.py:153` |
| `create_supervisor_agent` | `supervisor_agent.py:208` |
| `security_tools`, `search_tool` and most exported `*_tool` objects | `tools/` |
| 14 unused imports and 3 unused variables (ruff) | 8 files |

### Duplicate implementations

| Function | Copies |
|---|---|
| `_first_frame_jpeg` | 6: `clone`, `ela`, `fft`, `forensics`, `jpeg`, `noise` |
| ELA, FFT, SHA-256, pHash, EXIF, face detection | 2 each: `tools/` and `preprocessing/` |
| JSON extraction from LLM text | 2: `runner.py:580`, `supervisor_agent.py:431` |
| Redaction and injection check | 2: `tools/security.py`, `guardrails/injection.py` |
| File validation | 3: `api.py`, `guardrails/validation.py`, `tools/forensics.py` |
| Reference ranges | 3, with differing meaning: `runner.py:973`, `runner.py:1967`, `analysis_agent.py:89` |
| Provider fallback loops | 2 near-identical: router and report |
| PDF generation | 3: one backend, two frontend |

---

## 2. Tests (`backend/tests/`)

| File | Class | Evidence | Later action |
|---|---|---|---|
| `test_pipeline.py` | CORE | 47 tests. One fails as written. Six call live APIs if keys are set | Split unit and live tests |
| `test_sightengine_parser.py` | CORE | 7 useful tests. None use a recorded real response | Extend |
| `e2e/` (conftest and 2 files) | USEFUL | 9 live API tests | Keep, mark as opt-in |
| `eval/run_evaluation.py` | USEFUL | The working evaluation script | Move to `evaluation/`; extend |
| `eval/verify_results.json` | GENERATED | 627 KB of captured output. The README calls it "expected results", but no test reads it. Contains a photographer's name from EXIF | Archive or remove |
| `eval/verify_steps.py`, `eval/run_with_server.py` | OBSOLETE | One-off scripts with fixed `D:\` paths | Remove after review |
| `e2e_verify_all.py` | USEFUL | Manual script. Its "authentic" and "deepfake" samples are drawn rectangles and solid colours | Move useful checks into pytest |
| `test_11b_final.py`, `test_adk_format.py`, `test_nim_response.py`, `test_real_image.py`, `test_response_format_real.py`, `test_system_vs_user.py`, `test_user_instruction.py` | OBSOLETE | API experiments with no assertions. They open fixed `D:/` paths on import. Six name Llama 3.2 models no longer in the config; `test_nim_response.py` uses one only as a default | Move out of `tests/`, or remove |
| `gen_test_image.py` | OBSOLETE | The path contains `\t`, which Python reads as a tab, so it writes to the wrong name | Remove |
| `run_e2e_tests.ps1` | OBSOLETE | Fixed paths; searches for log text the app no longer prints | Remove |
| `test_diag.png`, `test_video.mp4` | USEFUL | Small fixtures | Keep |
| `integration/` (local only) | OBSOLETE | Empty folder. The pytest cache lists tests from it that no longer exist | Remove |

---

## 3. Frontend (`frontend/`)

| File | Class | Evidence | Later action |
|---|---|---|---|
| `src/main.tsx`, `src/index.css` | CORE | Entry point and styles | Keep |
| `src/App.tsx` | CORE | 1,044 lines: four pages, PDF export, fake statistics, fake contact form, missing import (V8) | Split; remove invented content |
| `src/utils/api.ts` | CORE | The only API client. Unknown verdicts become Real (V2) | Fix |
| `src/types.ts` | CORE | `ForensicLog` is unused | Keep |
| `components/UploadZone.tsx` | CORE | Upload works; the URL field does nothing. Says 50 MB and WEBM; the backend allows 100 MB and rejects WEBM | Fix |
| `components/InteractiveViewer.tsx` | CORE | Shows media and real diagnostic images. Box placement is wrong | Fix |
| `components/Header.tsx`, `Footer.tsx` | USEFUL | Rendered. Contain claims such as "Secure cryptographic workspace" | Edit text |
| `components/SpaceBackgroundGrid.tsx` | USEFUL | Decorative | Optional |
| `components/ReportPane.tsx` | UNUSED | Imported by `App.tsx` but never rendered. Holds the only trace display and a second copy of the PDF code | **Reuse** the trace view |
| `components/LoggerPane.tsx` | UNUSED | Never imported. Shows made-up progress steps | Remove |
| `src/data/samples.ts` | OBSOLETE | Invented reports on stock photos | Replace with real, labelled runs |
| `tests/e2e/upload-and-verify.spec.ts`, `playwright.config.ts` | USEFUL | Cannot pass today; the intent is right | Repair |
| `_browser_test.mjs` | OBSOLETE | One-off script with fixed paths | Remove |
| `metadata.json` | OBSOLETE | Left over from Google AI Studio | Remove |
| `index.html` | CORE | Title is still "My Google AI Studio App" | Edit |
| `vite.config.ts`, `tsconfig.json`, `package.json`, `package-lock.json` | CORE | Build configuration. Package name is still `react-example` | Clean up |
| `.env.example`, `.env.production.example` | USEFUL | Clear and correct | Keep |
| `dist/`, `node_modules/` | GENERATED | Ignored by Git | Leave |

---

## 4. Dependencies

| Item | Problem |
|---|---|
| `litellm` | **Missing.** Required at startup (B1) |
| `tavily-python` | **Missing.** Imported by `tools/search.py` |
| `requests` | Used by the evaluation and deployment scripts; present only indirectly |
| `@playwright/test` | **Missing** from `package.json` |
| `Dockerfile` package list | Second, unpinned copy of `pyproject.toml` |
| `httpx`, `python-dotenv` | Used directly only by tests and scratch scripts |
| `opentelemetry-instrumentation-google-genai`, `google-adk[gcp]` | No use found in app code. Confirm ADK does not need them before removing |
| `@google/genai`, `express`, `dotenv`, `@types/express`, `tsx`, `esbuild`, `autoprefixer` | No use found in the frontend source or scripts |
| `playwright` | Listed as a runtime dependency; used only by a scratch script |
| `vite` | Listed twice |

**Your local virtual environment has drifted.** It holds numpy 2.4.6, although the project requires below 2.0. It has two conflicting OpenCV packages (4.13 and headless 5.0.0) in the same folder. It also has unused `torch`, `tensorflow`, `transformers`, `insightface` and `deepface`. Rebuild it once B1 is fixed.

---

## 5. Deployment and infrastructure

| File | Class | Evidence | Later action |
|---|---|---|---|
| `Dockerfile` | CORE | Would not start as written (B1, B2) | Fix |
| `/docker-compose.yml` | USEFUL | Correct location and paths. Audit log volume is wrong (S15) | Fix |
| `docker-compose.yml` | REDUNDANT | Byte-identical copy; its paths do not resolve from this folder | Remove |
| `/start_all.bat` | USEFUL | Works from the root, but prints the wrong port and starts `adk web` with no agent to load | Fix |
| `start_all.bat` | REDUNDANT | Byte-identical copy with broken paths | Remove |
| `.github/workflows/deploy.yml` | UNUSED | Not in the repository root, so GitHub never runs it | Move and fix; add tests before deploy |
| `deployment/CLOUD_RUN.md`, `VERCEL.md`, `README.md` | USEFUL | Clear guides. The README links to a missing Terraform guide | Merge |
| `deployment/verify_deploy.py` | USEFUL | Checks endpoints. Its "providers" step checks nothing | Improve |
| `deployment/terraform/` (14 files) | OBSOLETE | Starter template for a Vertex AI agent; its entry module does not exist here | Remove |

---

## 6. Documentation

| File | Class | Evidence | Later action |
|---|---|---|---|
| `README.md` | USEFUL | Good structure; several false or stale claims, placeholder `your-org` links, and dead links to `deployment/docker/`, `cloud_run/` and others | Rewrite as the single README |
| `/README.md` | REDUNDANT | Shorter overlapping copy; says 3 agents, not 4 | Merge |
| `PROJECT_STATUS.md` | USEFUL | An honest engineering log, including untested cases | Keep in `docs/` |
| `docs/agentic-supervisor-spec.md` | USEFUL | Records rejected options and why. Names two settings that no longer exist | Keep; mark as history |
| `docs/ARCHITECTURE.md` | USEFUL | Detailed, partly inaccurate | Correct after the redesign |
| `docs/COMMANDS.md`, `docs/README.md` | REDUNDANT | Mostly repeats the README | Merge |
| `docs/IMAGE_VEDIO_RUN.pdf` | OBSOLETE | 11 pages of screenshots. Already deleted on GitHub, still present locally | Pull the change |
| `backend/README.md` and 7 READMEs in `backend/app/` | REDUNDANT | Repeat each other; three describe features that do not exist | Reduce to one |
| `backend/tests/README.md`, `frontend/README.md` | USEFUL | Partly inaccurate | Correct |
| `eval_dataset/README.md` | USEFUL | Clear labelling rule; no sources or licences | Extend |
| `eval_dataset/results.md`, `results_video.md` | USEFUL | The only measured results. Four broken image links | Keep as history |
| `LICENSE`, `/LICENSE` | USEFUL / REDUNDANT | Identical MIT files | Keep the root copy |

---

## 7. Environment files and local-only items

| Item | Class | Evidence | Later action |
|---|---|---|---|
| `/.env`, `.env` | CORE | Not opened. The app reads only `deepguard-ai/.env` (`config.py:9`), while the root README tells you to create the root one. Compose reads the root one | Keep one |
| `/.env.example`, `.env.example` | REDUNDANT | Two templates that differ | Keep one |
| `/.gitignore`, `.gitignore` | REDUNDANT | Overlapping rules | Merge |
| `.git/` inside `deepguard-ai/` | OBSOLETE | A **second repository** on branch `agentic-supervisor`, pointing to a different remote, `DEEPGUARD-AI`. Easy to commit to the wrong one | Confirm nothing unique is in it, back it up, then remove |
| `DEEPGUARD/` | REDUNDANT | Copy of the project inside itself, including evaluation media | Remove after a check |
| `DEEPGUARD.zip` (165 MB) | REDUNDANT | Not ignored by Git, so `git add .` would stage it. Contents UNVERIFIED | Move out of the repository now |
| `eval_dataset/images`, `videos` | USEFUL | 20 local files, correctly ignored by Git | Add a manifest |
| `backend/logs/audit_chain.jsonl` | GENERATED | 201 entries, valid. Useful history | Keep a copy |
| `logs/`, `backend/app/logs/` | GENERATED | Older logs from earlier versions | Archive |
| `.venv/`, `.pytest_cache/`, `__pycache__/` | GENERATED | | Leave |

---

## 8. Worth preserving

1. The supervisor loop's shape: bounded, asks what is unresolved, and allows "inconclusive"
2. Provider abstraction and isolated agent sessions
3. The Sightengine client's error handling and max-score logic
4. Forensic feature functions, as inputs to a trained model
5. The hash-chained audit log, once `verify_chain` is fixed
6. The templated report generator
7. The evaluation script and labelled folder convention
8. Upload, viewer and diagnostic image display
9. `PROJECT_STATUS.md` and the supervisor spec, which document honest reasoning
