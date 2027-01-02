# 🛡️ DeepGuard AI

> **Multi-Agent Deepfake Detection Pipeline**

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/FastAPI-0.136-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=white" alt="React 19">
  <img src="https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/Google%20ADK-2.2-4285F4?logo=google&logoColor=white" alt="Google ADK">
  <img src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white" alt="Docker">
  <img src="https://img.shields.io/badge/Cloud%20Run-4285F4?logo=googlecloud&logoColor=white" alt="Cloud Run">
  <img src="https://img.shields.io/badge/Vercel-000000?logo=vercel&logoColor=white" alt="Vercel">
  <img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="MIT License">
  <br>
  <a href="#"><img src="https://img.shields.io/github/stars/your-org/deepguard-ai?style=social" alt="⭐ Star"></a>
</p>


```text

██████╗ ███████╗███████╗██████╗  ██████╗ ██╗   ██╗ █████╗ ██████╗ ██████╗      █████╗ ██╗
██╔══██╗██╔════╝██╔════╝██╔══██╗██╔════╝ ██║   ██║██╔══██╗██╔══██╗██╔══██╗    ██╔══██╗██║
██║  ██║█████╗  █████╗  ██████╔╝██║  ███╗██║   ██║███████║██████╔╝██║  ██║    ███████║██║
██║  ██║██╔══╝  ██╔══╝  ██╔═══╝ ██║   ██║██║   ██║██╔══██║██╔══██╗██║  ██║    ██╔══██║██║
██████╔╝███████╗███████╗██║     ╚██████╔╝╚██████╔╝██║  ██║██║  ██║██████╔╝    ██║  ██║██║
╚═════╝ ╚══════╝╚══════╝╚═╝      ╚═════╝  ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚═════╝     ╚═╝  ╚═╝╚═╝

```

---

## 📋 Project Overview

**DeepGuard AI** is a multi-agent deepfake detection system built on Google's **ADK (Agent Development Kit)**. It uses a pipeline of four specialized AI agents — **Router**, **Analysis**, **Supervisor**, and **Report** — to detect manipulated media (images and videos) with high accuracy and explainability. The Supervisor agent drives a bounded investigation loop (max 2 rounds) that requests specific analysis capabilities until the evidence converges or no further resolution is possible.

### The Problem

Deepfakes — AI-generated or manipulated media that convincingly replaces a person's likeness — have become a serious threat to trust in digital content. From political disinformation and financial fraud to identity theft and non-consensual imagery, the ability to generate photorealistic fakes has outpaced traditional detection methods. Modern generative models (GANs, diffusion models) can produce media indistinguishable from reality to the human eye.

### Why an Agentic Pipeline?

Deepfake detection requires more than a single model or API call. It requires:
- **Reasoning** about context (metadata, lighting, compression artifacts)
- **Fusion** of multiple forensic signals (frequency analysis, noise patterns, EXIF inspection)
- **Graceful degradation** — if one provider is down or rate-limited, the system should fall through to the next

DeepGuard meets these needs with a **modular, agent-driven architecture**. Each agent has a specific responsibility, fault-tolerant fallback chains, and session isolation so that failures in one stage don't cascade. The pipeline is extensible — new providers or forensic tools can be added without touching existing agent logic.

---

## ✨ Key Features

| Feature | Description |
|---------|-------------|
| 🤖 **AI Agent Pipeline** | Four Google ADK agents (Router → Analysis → Supervisor → Report) with isolated sessions; Supervisor drives a bounded investigation loop for conflicting evidence |
| 🔄 **Multi-Provider LLM Fallback** | Router & Report agents fall through Groq → NVIDIA NIM → Gemini → Deterministic |
| 🔌 **Sightengine Integration** | REST API-based deepfake/genAI detection as the analysis primary |
| 🔬 **Hybrid Forensic Analysis** | 8+ computer vision tools: ELA, FFT, noise profiling, EXIF, JPEG artifact analysis, clone detection, wavelet decomposition, edge detection |
| ⚖️ **Evidence Sufficiency Gate + Supervisor Loop** | Sightengine `≥0.8` returns directly; `<0.8` enters evidence sufficiency gate; conflicting evidence triggers Supervisor-driven multi-round investigation with capability-based fallback (max 2 rounds) |
| 🧩 **Fallback Architecture** | Every provider stage has 3+ fallbacks; network failures, rate limits, and timeouts are handled transparently |
| 🖥️ **Interactive Frontend** | React 19 + TypeScript + Tailwind CSS dashboard for file upload, result visualization, and report download |
| 📄 **Multi-Format Reports** | Structured JSON, formatted Markdown, and printable PDF outputs with audit trail |
| 🚀 **Deployment-Ready** | Docker images, Google Cloud Run config, Vercel frontend, optional Terraform infrastructure |

---

## 🏗️ System Architecture

### Agent Pipeline Flow

```mermaid
flowchart LR
    U[User] --> FA[FastAPI Gateway]
    FA --> G[Guardrails<br/>Injection Detection<br/>PII Redaction<br/>File Validation]
    G --> PP[Preprocessing<br/>OpenCV / PIL<br/>Frame Extraction]
    PP --> FC[Forensic Context<br/>ELA · FFT · Noise · EXIF<br/>JPEG Artifacts · Clone<br/>Wavelet · Edge Detection]
    FC --> RA[Router Agent<br/>Media Classification]
    RA --> AA[Analysis Agent<br/>Deepfake Scoring]
    AA -->|verdict + evidence| EG{Evidence Sufficiency Gate}
    EG -->|sufficient| SV{Supervisor Agent<br/>Bounded Loop ≤2 rounds}
    EG -->|Sightengine ≥0.8| SV
    SV -->|CONCLUDE| RepA[Report Agent<br/>Explanation + Report]
    SV -->|GET_SECOND_OPINION| AA
    SV -->|INCONCLUSIVE_STOP| RepA
    RepA --> OA[Output Assembly<br/>JSON / MD / PDF]
    OA --> R[Response]

    style RA fill:#4a90d9,color:#fff
    style AA fill:#e65c4f,color:#fff
    style SV fill:#ff9800,color:#fff
    style RepA fill:#4caf50,color:#fff
```

### Provider Fallback Chains

**Router & Report Agents:**

```mermaid
flowchart LR
    P1[Groq<br/>gpt-oss-120b] -->|fail| P2[NVIDIA NIM<br/>Nemotron Omni]
    P2 -->|fail| P3[Gemini 3.5 Flash-Lite<br/>* conditional]
    P3 -->|fail| P4[Deterministic<br/>Rule-based]
    style P1 fill:#f7931e,color:#fff
    style P2 fill:#76b900,color:#fff
    style P3 fill:#4285f4,color:#fff
    style P4 fill:#666,color:#fff
```

> **Note:** The Gemini fallback requires `ENABLE_GEMINI_FALLBACK=true` and a valid `GOOGLE_API_KEY`.

**Analysis Agent:**

```mermaid
flowchart TD
    A1[Sightengine API<br/>Deepfake + GenAI] -->|score ≥ 0.8| RETURN[Return Directly]
    A1 -->|score < 0.8| GATE{Evidence Sufficiency Gate}
    GATE -->|clear direction + corroboration| CONV[CONCLUDE]
    GATE -->|conflict / uncertainty| SUP[Supervisor Agent<br/>Bounded Loop 1-2 rounds]
    SUP -->|CONCLUDE| CONV
    SUP -->|GET_SECOND_OPINION| A2[NVIDIA NIM<br/>Nemotron Omni]
    SUP -->|INCONCLUSIVE_STOP| INC[Inconclusive]
    A1 -->|fail| A2
    A2 -->|fail| A3[NVIDIA NIM<br/>Nemotron 3.5 Super VL]
    A3 -->|fail| A4[Gemini 3.5 Flash-Lite<br/>* conditional]
    A4 -->|fail| INC
    A2 --> GATE
    A3 --> GATE
    A4 --> GATE
    style A1 fill:#00bcd4,color:#fff
    style RETURN fill:#4caf50,color:#fff
    style GATE fill:#ff9800,color:#fff
    style SUP fill:#ff5722,color:#fff
    style CONV fill:#4caf50,color:#fff
    style INC fill:#f44336,color:#fff
```

---

## 📁 Folder Structure

```
deepguard-ai/
├── backend/
│   ├── app/
│   │   ├── api/                # FastAPI app, routes, response shape
│   │   ├── core/               # Settings and verdict rules
│   │   ├── media/              # Upload checks, frames, metadata, hashes
│   │   ├── forensics/          # ELA, FFT, noise and other measurements
│   │   ├── detectors/          # Sightengine client
│   │   ├── llm/                # Model providers and agent calls
│   │   ├── investigator/       # Pipeline, agents, supervisor loop
│   │   └── reporting/          # Report text, JSON, PDF, audit log
│   ├── tests/                  # unit/, integration/, live/
├── frontend/                   # React 19 + Vite + TypeScript UI
├── deployment/                 # Docker, Cloud Run, Vercel, Terraform
├── docs/                       # Architecture docs, command reference
├── eval_dataset/               # Evaluation dataset and results
├── .env.example                # Environment variable template
├── .gitignore
├── Dockerfile
├── KNOWN_LIMITATIONS.md        # Documented system limitations
├── pyproject.toml
└── uv.lock
```

---

## 🛠️ Technology Stack

| Category | Technology | Purpose |
|----------|-----------|---------|
| **Language** | Python 3.11+ | Backend runtime |
| **Web Framework** | FastAPI 0.136 | REST API server |
| **Agent Framework** | Google ADK 2.2 | Multi-agent orchestration |
| **LLM Providers** | Groq (gpt-oss-120b) | Router & Report primary LLM |
| **LLM Providers** | NVIDIA NIM (Nemotron Omni + Super VL) | Fallback LLM inference |
| **LLM Providers** | Gemini 3.5 Flash-Lite | Conditional fallback LLM |
| **Analysis API** | Sightengine | Deepfake/genAI REST API |
| **Forensics** | OpenCV, Pillow (PIL) | Image processing & CV tools |
| **Reports** | fpdf2 | PDF generation |
| **Async HTTP** | aiohttp | Async API calls |
| **Frontend** | React 19 + Vite + TypeScript | Web UI |
| **Styling** | Tailwind CSS | UI component styling |
| **Container** | Docker | Local containerization |
| **Deployment** | Google Cloud Run | Backend serverless hosting |
| **Deployment** | Vercel | Frontend static hosting |
| **Infrastructure** | Terraform (optional) | IaC provisioning |
| **Package Manager** | uv | Python dependency management |

---

## 🚀 Installation

### Prerequisites

- **Python 3.11+** installed ([download](https://python.org))
- **uv** package manager: `pip install uv` or `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **Node.js 20+** (for frontend)
- Optional: a **Sightengine** account, needed for real or fake verdicts — get API credentials at [sightengine.com](https://sightengine.com)

### Setup Steps

All commands start from the `deepguard-ai/` folder. API keys are optional: without them the app starts in [offline mode](#offline-and-degraded-mode).

**1. Clone and install**

```bash
git clone https://github.com/Amrutha-dev25/DeepGaurd-AI.git
cd DeepGaurd-AI/deepguard-ai
uv sync
```

`uv sync` creates `.venv` and installs the exact versions in `uv.lock`. It also **removes** packages that are not listed there. If your existing `.venv` holds packages you added by hand, rename it first (`Rename-Item .venv .venv-old` in PowerShell, `mv .venv .venv-old` elsewhere). No `.pth` file or manual `pip install` is needed.

**2. Create the settings file (optional)**

| Windows PowerShell | Linux / macOS |
|---|---|
| `Copy-Item .env.example .env` | `cp .env.example .env` |

The app reads only `deepguard-ai/.env`. Never commit it.

**3. Start the backend**

```bash
cd backend
uv run uvicorn app.api:app --reload --port 8000
```

**4. Start the frontend** in a second terminal

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:3000. The upload page is **Test**.

**5. Check the backend**

| Windows PowerShell | Linux / macOS |
|---|---|
| `Invoke-RestMethod http://localhost:8000/health/ready` | `curl http://localhost:8000/health/ready` |

The reply names the current mode and which provider stages are configured. It never contains key values.

### Environment Variables

None are required to start. To get real or fake verdicts you need Sightengine, or a vision model plus a supervisor, and each upload has to allow them: see [External services](#external-services).

| Variable | Needed for |
|---|---|
| `SIGHTENGINE_ENABLED` | `false` by default. Sightengine is used only if this is `true` |
| `SIGHTENGINE_API_USER`, `SIGHTENGINE_API_SECRET` | Detection. This is the only actual deepfake detector in the project |
| `GROQ_API_KEY` | Router, report text, and the text-only supervisor fallback |
| `PRIMARY_API_KEY`, `FALLBACK1_API_KEY` | NVIDIA vision models (second opinions) |
| `GOOGLE_API_KEY` | Gemini supervisor and vision fallback |
| `TAVILY_API_KEY` | Web search in the report agent |
| `OFFLINE_MODE` | `true` blocks every external call, even when keys are set and an upload allows it |
| `*_MODEL` | Model for each stage. Defaults are in `backend/app/core/config.py` |

Model names start with `groq/`, `nvidia_nim/` or `gemini`. Any other name is reported at startup and skipped. Providers withdraw models regularly, so an old name in your `.env` can stop working.

### External Services

Nothing about an uploaded file is sent to an external service unless that upload names the service. Keys are not consent.

- In the browser, tick the services before you choose the file. No box is ticked at first, and the ticks are cleared after each file.
- In the API, send the form field `external_services`, for example `sightengine,groq`. Missing or empty means none. Any other value is refused with status 400.

| Name | Receives | Also receives what other services said |
|---|---|---|
| `sightengine` | The original picture file with its hidden data, or up to 5 video frames. Pictures over 2,048 pixels are normally sent as a smaller copy | No |
| `nvidia` | The original picture file with its hidden data, or one video frame. Also facts about the file, including whether camera, software and date are recorded | Yes |
| `gemini` | The same as `nvidia` | Yes |
| `groq` | Facts about the file, such as hashes, measurements and number of faces. Not the picture | Yes |
| `tavily` | Search words written by the report model. They can describe the picture, and can include hashes, measurements, software names and other technical details | Yes |

**Hidden data:** picture files often contain metadata such as the GPS location, camera details, author and comments. It is not removed before sending. A video file itself is never sent, only frames taken from it.

Consent for one service never covers another, also when the app looks for a replacement. A supervisor (`gemini` or `groq`) is needed for opinions from `nvidia`, and a report model for `tavily`.

Each service can be reached only at its own official HTTPS address, which is fixed in `backend/app/core/consent.py`. Redirects are refused. If an `*_ENDPOINT` setting names another host, such as a model server of your own, its requests are refused and the log says so at startup. System proxy settings are not used for model calls.

### Offline and Degraded Mode

| Mode | When | What you get |
|---|---|---|
| `offline` | No keys, or `OFFLINE_MODE=true`. In a result also: the upload allowed no configured service | Hashes, metadata, forensic measurements and images. The verdict is always `inconclusive` with confidence 0 |
| `degraded` | Some providers are missing | Whatever the configured providers can do |
| `full` | Every stage has a configured provider | The complete pipeline. This checks settings, not whether the keys work |

**There is no local deepfake detector.** Offline mode never judges whether media is real or fake.

### API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Health check |
| `GET` | `/livez` | Liveness probe |
| `GET` | `/health/ready` | Readiness check |
| `GET` | `/readyz` | Readiness probe (alias) |
| `POST` | `/api/analyze` | Submit media for analysis. Optional form field `external_services` |
| | `/api/v1/investigations` | New investigation system, for your own computer only: see [docs/API.md](docs/API.md) |

### Running Tests

```bash
uv run pytest
```

Tests run offline and ignore the keys in your `.env`. Passing tests do not show that any provider works. To let the end-to-end tests use the keys in your `.env`, set `RUN_LIVE_TESTS=1` and name the allowed services, for example `LIVE_TEST_SERVICES=sightengine,groq`. That spends API quota.

---

## 📦 Deployment

| Method | Target | Guide |
|--------|--------|-------|
| 🐳 **Docker** | Local container | `deployment/docker/README.md` |
| ☁️ **Cloud Run** | Backend (serverless) | `deployment/cloud_run/README.md` |
| ▲ **Vercel** | Frontend (static) | `deployment/vercel/README.md` |
| 🏗️ **Terraform** | Full infrastructure (optional) | `deployment/terraform/README.md` |
| 🔀 **Hybrid** | Cloud Run + Vercel | `deployment/README.md` |

---

## 📊 Evaluation Results

| Metric | Value |
|--------|-------|
| **Overall Accuracy** | **65%** |
| Image Accuracy | 100% |
| Video Accuracy | 30% |
| Dataset Size | 20 files (10 images, 10 videos) |

> These figures were recorded before the default models changed and have not been measured again. Twenty files is too few to estimate real accuracy.
>
> **⚠️ Known Limitation:** Video accuracy (30%) is significantly lower than image accuracy due to temporal inconsistencies and frame-to-frame analysis challenges. See [eval_dataset/results.md](eval_dataset/results.md) for detailed evaluation data.

---

## 🗺️ Roadmap

- [x] Multi-agent pipeline with Google ADK
- [x] Sightengine API integration
- [x] Forensic tool suite (ELA, FFT, noise, etc.)
- [x] PDF/MD/JSON report generation
- [x] Docker + Cloud Run + Vercel deployment
- [ ] **Video accuracy improvement** — Temporal coherence analysis, frame fusion strategies
- [ ] **ML ensemble fusion** — Weighted voting across multiple detection signals
- [ ] **Custom model fine-tuning** — Train specialized classifiers on curated deepfake datasets
- [ ] **Multi-language reports** — Localized output for international users
- [ ] **Real-time streaming** — WebSocket-based live analysis pipeline
- [ ] **CI/CD pipeline** — Automated testing, build, and deployment with GitHub Actions

---

## 🤝 Contributing

Contributions are welcome! To get started:

1. **Fork** the repository
2. **Create a feature branch**: `git checkout -b feature/your-feature`
3. **Commit your changes**: `git commit -m "feat: add your feature"`
4. **Push to the branch**: `git push origin feature/your-feature`
5. **Open a Pull Request**

Please ensure your code passes existing tests (`uv run pytest`) and follows the project's coding conventions. For major changes, open an issue first to discuss what you'd like to change.

---

## 📄 License

```
MIT License

Copyright (c) 2026 DeepGuard AI

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

<p align="center">
  Built with ❤️ using <a href="https://google.github.io/adk-docs/">Google ADK</a>
</p>
