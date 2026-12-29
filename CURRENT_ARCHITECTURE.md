# Current Architecture

State after Task 1, 29 December 2026. IDs such as V1 or S6 refer to `AUDIT_REPORT.md`; `PROJECT_INVENTORY.md` classifies every file. Paths are relative to `deepguard-ai/` unless they start with `/`.

## In one paragraph

DeepGuard is a FastAPI backend with a React frontend. An upload is measured with classical image-forensics code and sent to one commercial detector, Sightengine. Language models can then give second opinions and write the report. **The project contains no deepfake detection model of its own.** If Sightengine and the language models are unavailable, it cannot judge authenticity.

## 1. Project structure

```
D:\adk-workspace\                 main Git repository (DeepGaurd-AI)
├── docker-compose.yml, start_all.bat, README.md, .env.example
└── deepguard-ai\                 the application, plus a SECOND nested .git
    ├── backend\app\              FastAPI and pipeline
    ├── backend\tests\            pytest, e2e, evaluation, scratch scripts
    ├── frontend\src\             React app
    ├── deployment\               Cloud Run and Vercel guides, unrelated Terraform
    ├── docs\, eval_dataset\
    └── DEEPGUARD\, DEEPGUARD.zip   untracked copies of the project
```

## 2. Request flow

```mermaid
flowchart TD
    UI[React, port 3000] -->|POST /api/analyze| API[api.py: name, size, type checks]
    API --> RUN[runner.py run_pipeline]
    RUN --> PRE[Preprocessing: OpenCV, PIL]
    PRE --> FOR[Forensic measurements]
    FOR --> ROUT[Router LLM: result does not affect the route]
    ROUT --> SE[Sightengine API]
    SE -->|0.80 or higher| REP
    SE -->|0.55-0.79 and forensics agree| REP
    SE -->|otherwise| SUP{Supervisor LLM, up to 3 rounds}
    SUP -->|second opinion| VLM[Vision LLMs: Omni, Super VL, Gemini]
    VLM --> SUP
    SUP -->|conclude or stop| REP
    SE -->|no detector returned anything| NONE[inconclusive, confidence 0, model none]
    NONE --> REP[Report LLM or template]
    REP --> OUT[JSON, Markdown, audit log]
```

## 3. Backend

| Module | Lines | Responsibility | Assessment |
|---|---|---|---|
| `runner.py` | 2,280 | Everything between upload and result | Too many jobs: orchestration, prompts, policy, video, formatting, logging |
| `api.py` | 334 | Routes, upload checks, health | Fine; should be split later |
| `config.py` | 157 | All settings, read from `deepguard-ai/.env` | Good |
| `agents/provider_factory.py` | 295 | Builds models; knows which providers are usable | Good, rewritten in Task 1 |
| `agents/*_agent.py` | 131-462 | Router, analysis, supervisor, report prompts | See section 5 |
| `providers/sightengine.py` | 422 | Detector client | Reusable |
| `preprocessing/` | 629 | Resizing, faces, frames, diagnostic images | Overlaps `tools/` |
| `tools/` | about 680 | ELA, FFT, noise, JPEG, clone, EXIF, temporal, search | Reusable as features |
| `guardrails/` | 452 | Upload checks, injection filter, two unused modules | Partly used |
| `services/` | 342 | Report, PDF, audit log | Reusable; `verify_chain` is wrong (V9) |

**Routes:** `GET /`, `/health`, `/livez`, `/health/ready`, `/readyz`; `POST /api/analyze`. There is no database, authentication or job queue. Results are stored only as audit entries in `backend/logs/audit_chain.jsonl`.

**Unused in the running app:** `guardrails/schema.py`, `guardrails/moderation.py`, `tools/security.py`, the output of `video_pipeline.py`, and `_fuse_confidence` and `evidence_sufficient` in `runner.py`.

## 4. Frontend

React 19, TypeScript, Vite, Tailwind. Four pages held in one file and switched by component state, with no router.

| File | Lines | Role |
|---|---|---|
| `src/App.tsx` | 1,044 | All pages, all state, PDF export, contact form |
| `src/utils/api.ts` | 116 | The only backend call. No request timeout |
| `src/components/InteractiveViewer.tsx` | 419 | Media and diagnostic images |
| `src/components/UploadZone.tsx` | 158 | Upload |
| `src/components/ReportPane.tsx` | 494 | Imported, never rendered |
| `src/components/LoggerPane.tsx` | 167 | Never imported |
| `src/data/samples.ts` | 182 | Invented sample reports |

**Reusable:** upload, viewer, the trace display inside `ReportPane`, styling. **Problem areas:** a missing `Check` import that crashes the contact confirmation (V8), unknown verdicts displayed as Real (V2), and invented statistics.

## 5. AI and forensics

What kind of processing each part really is:

| Kind | Where |
|---|---|
| **Genuine detection model** | Sightengine only, running on its servers |
| **Local neural network inference** | None |
| **Local classical vision** | OpenCV Haar face finder; ELA, FFT, noise, DCT, wavelet, JPEG and clone measurements |
| **Language model reasoning** | Router, supervisor, vision second opinions, report |
| **Fixed rules** | Thresholds, evidence gate, templated report |

A vision language model can give a real or fake opinion, but it is not a validated deepfake detector. `detection_available: true` in the health response means "something can return a verdict", not "the verdict is reliable".

| Agent | Genuine choice? | Note |
|---|---|---|
| Router | No | Its answer does not change the route |
| Analysis (three models) | No | Three models asked the same question |
| Supervisor | **Yes, limited** | Chooses to conclude, ask another model, or stop. The best starting point for the investigator |
| Report | No | Writes text. Falls back to a template |

## 6. Dependencies between modules

```mermaid
flowchart LR
    api --> runner
    api --> guardrails
    runner --> agents
    runner --> providers
    runner --> preprocessing
    runner --> tools
    runner --> services
    runner --> guardrails
    agents --> factory[provider_factory]
    agents --> tools
    api & runner & factory & providers & tools --> config
```

- **Circular imports: none** found between modules, by static analysis of every import.
- **Hidden coupling:** `app/__init__.py` imports the FastAPI app, so importing even `app.config` loads the whole server.
- **Central bottleneck:** `runner.py` imports 15 other modules. Any change there can affect everything.
- **Frontend and backend** share only the JSON response. No schema keeps the two in step.

| External service | Used by | Without it |
|---|---|---|
| Sightengine | `providers/sightengine.py` | No real detector |
| Groq | Router, report, supervisor fallback | Fixed routing, templated report |
| NVIDIA NIM | Vision second opinions | Fewer opinions |
| Gemini | Supervisor, vision fallback | Groq supervisor is used |
| Tavily | Report agent search | Search returns nothing |

## 7. Duplicate and suspicious components

Nothing here has been moved or deleted.

| Item | What was found |
|---|---|
| `DEEPGUARD/` | Copy of the project. Differs only in `README.md` and one log file |
| `DEEPGUARD.zip` | 251 files, about 165 MB. Contains no `.env`. Not ignored by Git, so `git add .` would stage it |
| `deepguard-ai/.git` | A second repository pointing at `DEEPGUARD-AI`. Its branches hold older history of the same project, including two local commits |
| `deepguard-ai/docker-compose.yml`, `start_all.bat` | Old copies of the root files. Their paths do not work from that folder |
| `/.env.example` and `.env.example` | Two templates that must be kept in step |
| `/.env` and `.env` | Two settings files. Since Task 1, both the app and Docker use `deepguard-ai/.env` |
| `tools/` and `preprocessing/` | ELA, FFT, hashing, EXIF and face detection implemented twice |
| Seven `tests/test_*.py` scripts | API experiments, not tests. Now skipped by pytest |
| `deployment/terraform/` | Template for a different product |
| `.github/workflows/deploy.yml` | In a subfolder, so GitHub never runs it |

## 8. Claimed versus actual

| Claim | Actual |
|---|---|
| Four AI agents detect deepfakes | One external API detects. One of the four agents makes a real decision |
| Every stage has 3+ fallbacks | True in code, but the fallbacks for detection are general language models |
| Forensic tools support the verdict | They run, but their "normal ranges" flagged every tested image, real or fake |
| Accuracy 65% | 13 of 20 files, recorded with the old models. Later video run: 2 of 10. Too small to generalise |
| Video deepfake detection | Five frames sent to an image detector, plus a frame-difference average |
| Terraform deployment | Not for this project |
| Works offline | It starts and measures offline. **It does not detect** |

## 9. Main weaknesses

1. No detector of its own, so no result without a paid or rate-limited service.
2. Verdict logic contains confirmed errors: V1, V2, V4, V5 and V10.
3. Invalid forensic ranges influence prompts and the 0.55-0.79 gate.
4. `runner.py` holds most of the logic, and most of its decision paths have no tests.
5. Long requests: with every language model hanging, one image took 250 seconds.
6. No authentication on an endpoint that spends API quota (S1).
