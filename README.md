# DeepGuard AI

Multi-agent deepfake media forensics system.

- **4 ADK agents** — Router, Analysis, Supervisor, Report
- **Sightengine REST API** for primary analysis
- **NVIDIA NIM fallback** (Nemotron Omni → Nemotron 3.5 Super VL)
- **Groq LLM** for routing and report generation
- **FastAPI** backend with async upload pipeline
- **React** frontend with real-time results

## Quick start

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and Node.js 20+. API keys are optional.

```bash
cd deepguard-ai
uv sync

# Backend
cd backend
uv run uvicorn app.api:app --reload --port 8000

# Frontend (second terminal, from deepguard-ai/)
cd frontend
npm ci
npm run dev
```

Without keys the app runs in offline mode: it measures files but cannot judge whether they are real or fake. There is no local deepfake detector. For keys, Windows and Linux/macOS commands, and modes, see [deepguard-ai/README.md](deepguard-ai/README.md#-installation).

## Docker

```bash
docker compose up --build
```

- Backend: http://localhost:8000
- Frontend: http://localhost:3000

Needs Docker Compose 2.24 or newer. It reads `deepguard-ai/.env` if that file exists.

## Docs

See [deepguard-ai/docs/](deepguard-ai/docs/) for architecture and detailed documentation.

## Structure

```
D:\adk-workspace/
├── .env.example             # Template with all variable names
├── docker-compose.yml
└── deepguard-ai/
    ├── .env                 # API keys (gitignored, optional)
    ├── .venv/               # Python virtual environment
    ├── backend/             # FastAPI + ADK agents
    │   ├── app/             # Router, Analysis, Report agents + API
    │   └── tests/           # E2E and unit tests
    ├── frontend/            # React + Vite + TypeScript
    ├── docs/                # Architecture and setup docs
    ├── deployment/          # Cloud Run / CI/CD configs
    ├── Dockerfile
    └── pyproject.toml       # Single dependency source (uv)
```
