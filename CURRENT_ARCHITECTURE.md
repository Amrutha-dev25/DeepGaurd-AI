# Current Architecture

State after the backend and frontend refactors, 29 December 2026. IDs such as V1 or S6 refer to `AUDIT_REPORT.md`; `PROJECT_INVENTORY.md` classifies every file. Paths are relative to `deepguard-ai/` unless they start with `/`.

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
    UI[React, port 3000] -->|POST /api/analyze| API[api/: name, size, type checks]
    API --> RUN[investigator/pipeline.py]
    RUN --> PRE[Preprocessing: OpenCV, PIL]
    PRE --> FOR[Forensic measurements]
    FOR --> ROUT[Router LLM: result does not affect the route]
    ROUT --> SE[Sightengine API]
    SE -->|0.80 or higher| REP
    SE -->|otherwise| SUP{Supervisor LLM, up to 3 rounds}
    SUP -->|second opinion| VLM[Vision LLMs: Omni, Super VL, Gemini]
    VLM --> SUP
    SUP -->|conclude or stop| VER[core/verdict.py decides]
    VER --> REP
    SE -->|no detector returned anything| NONE[inconclusive, confidence 0, model none]
    NONE --> REP[Report LLM or template]
    REP --> OUT[JSON, Markdown, audit log]
```

## 3. Backend

`runner.py` (1,801 lines) no longer exists. Every module is listed in `deepguard-ai/backend/app/README.md`.

| Package | Lines | Responsibility |
|---|---|---|
| `api/` | 368 | Routes, upload handling, response shape |
| `core/` | 311 | Settings and verdict rules |
| `media/` | 442 | File checks, frames, metadata, hashes |
| `forensics/` | 1,198 | Measurements and diagnostic images |
| `detectors/` | 551 | Sightengine and frame scoring |
| `llm/` | 765 | Providers, agent calls, JSON parsing |
| `investigator/` | 1,636 | Pipeline, agents, supervisor loop, prompts |
| `reporting/` | 887 | Report text, JSON, PDF, audit log. `verify_chain` detects edited, removed and reordered entries |

**Routes:** `GET /`, `/health`, `/livez`, `/health/ready`, `/readyz`; `POST /api/analyze`. There is no database, authentication or job queue. Results are stored only as audit entries in `backend/logs/audit_chain.jsonl`.

**Unused in the running app:** `llm/schema.py`, `llm/moderation.py`, `forensics/confidence_fusion.py`, and most of the output of `forensics/video_pipeline.py`.

## 4. Frontend

React 19, TypeScript in strict mode, Vite, Tailwind. Four pages switched by component state, with no router. `App.tsx` went from 1,044 lines to 50. `deepguard-ai/frontend/README.md` lists every folder.

| Folder | Responsibility |
|---|---|
| `app/` | Active tab, state shared between pages, crash message |
| `pages/` | One file per page |
| `components/` | Reusable layout, viewer and message components |
| `features/` | Home, samples, upload, investigation, reports, contact |
| `services/` | The only backend call, error messages, response mapping |
| `types/`, `utils/` | Backend and display types; verdict rules and styles |

**Remaining problems:** invented example counters and sample reports (labelled as such), a disabled contact form, no request timeout, and a progress bar that is only an animation.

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
    api --> investigator & llm & media
    investigator --> detectors & forensics & media & llm & reporting
    forensics --> media
    reporting --> llm
    api & investigator & detectors & forensics & media & llm & reporting --> core
```

- **Layers are tested.** `tests/unit/test_architecture.py` fails if a package imports from a layer above it or if a cycle appears.
- **Importing settings no longer loads the server.** `app/__init__.py` is empty.
- **Frontend and backend** share only the JSON response. No schema keeps the two in step.

| External service | Used by | Without it |
|---|---|---|
| Sightengine | `detectors/sightengine.py` | No real detector |
| Groq | Router, report, supervisor fallback | Fixed routing, templated report |
| NVIDIA NIM | Vision second opinions | Fewer opinions |
| Gemini | Supervisor, vision fallback | Groq supervisor is used |
| Tavily | Report agent search | Search returns nothing |

## 7. Duplicate and suspicious components

None of these has been deleted.

| Item | What was found |
|---|---|
| `DEEPGUARD/` | Copy of the project. Differs only in `README.md` and one log file |
| `DEEPGUARD.zip` | 251 files, about 165 MB. Contains no `.env`. Not ignored by Git, so `git add .` would stage it |
| `deepguard-ai/.git` | A second repository pointing at `DEEPGUARD-AI`. Its branches hold older history of the same project, including two local commits |
| `deepguard-ai/docker-compose.yml`, `start_all.bat` | Old copies of the root files. Their paths do not work from that folder |
| `/.env.example` and `.env.example` | Two templates that must be kept in step |
| `/.env` and `.env` | Two settings files. Since Task 1, both the app and Docker use `deepguard-ai/.env` |
| ELA, FFT, EXIF and face detection in `forensics/` | Each exists twice, with **different settings and results**, so they are not duplicates. Kept |
| `forensics/confidence_fusion.py`, `llm/schema.py`, `llm/moderation.py` | Not used by the application. Kept |
| `tests/live/manual/` | API experiments, not tests. Never run by pytest |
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
2. The measurements in `forensics/` have no validated ranges. They no longer affect the verdict, but the anomaly boxes still use them.
3. `run_analysis_with_fallback` is still one function of about 300 lines.
4. Language model agreement is weak evidence; see the limits in `core/verdict.py`.
5. Long requests: with every language model hanging, one image took 250 seconds.
6. No authentication on an endpoint that spends API quota (S1).
