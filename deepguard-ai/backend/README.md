# DeepGuard AI — Backend

The backend is a **FastAPI** application that receives media files, runs forensic analysis through a multi-stage pipeline, and returns structured reports. It uses **Google ADK** agents with fallback chains across Sightengine, Groq, NVIDIA NIM, and Gemini.

---

## Folder Layout

```
backend/
├── app/
│   ├── api/            # FastAPI app, routes, upload checks, response shape
│   ├── core/           # settings and verdict rules
│   ├── media/          # file validation, frames, metadata, hashes
│   ├── forensics/      # ELA, FFT, noise and other measurements
│   ├── detectors/      # Sightengine client
│   ├── llm/            # model providers, agent calls, JSON parsing
│   ├── investigator/   # pipeline, agents, supervisor loop
│   └── reporting/      # report text, JSON, PDF, audit log
├── tests/
│   ├── unit/
│   ├── integration/
│   └── live/           # needs real services; never run by pytest
└── logs/               # audit log
```

[`app/README.md`](app/README.md) lists every module, the request flow, the import rules and where to add things.

---

## Setup

```powershell
# Prerequisites: Python 3.11+, uv
cd backend
uv sync                          # install all dependencies
Copy-Item ..\.env.example ..\.env   # optional: add your keys
uv run uvicorn app.api:app --reload --port 8000
```

## Testing

```powershell
cd backend
uv run pytest                                          # all offline tests
uv run pytest tests/unit                               # fast tests only
uv run python tests/live/eval/run_evaluation.py --dry-run
```

See [`tests/README.md`](tests/README.md).

---

## Dependencies

| Requirement | Notes |
|---|---|
| Python ≥3.11, <3.14 | defined in `pyproject.toml` |
| uv | fast Python package manager |
| FastAPI + uvicorn | web server |
| Google ADK | agent framework (`google-adk[gcp]`) |
| OpenCV (`opencv-python-headless`) | image/video processing |
| Pillow, numpy | imaging & numerical ops |
| aiohttp / httpx | HTTP clients (Sightengine, LiteLlm) |
| Sightengine API key | primary analysis provider |
| Groq API key | Router + Report agents |
| NVIDIA NIM API key | analysis fallback chain |
| Google/Gemini API key | optional Gemini fallback |
| fpdf2 | PDF report generation |

Full list in `pyproject.toml` under `[project.dependencies]` and `[project.optional-dependencies]`.

---

> For a deep-dive on the architecture, provider fallback strategy, and evaluation methodology, see [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).
