# DeepGuard AI — Architecture

This page describes the system that runs today, behind `POST /api/analyze`.

A new investigation system is being built beside it in small steps. **It contains no AI.** Its routes are described in [API.md](API.md), and the frontend does not use them yet. Its investigation loop is driven by a deterministic planner; a local model comes in Stage B. It is not approved for public use.

| Step | Content | State |
|---|---|---|
| A1 | Case state, trace, replay: [INVESTIGATION_TRACE.md](INVESTIGATION_TRACE.md) | Done |
| A2 | Intake and case storage: [CASE_STORAGE.md](CASE_STORAGE.md). Isolated tool runner: [TOOL_RUNNER.md](TOOL_RUNNER.md) | Done |
| A3 | Tool manifests, registry, approval, gate: [TOOL_REGISTRY.md](TOOL_REGISTRY.md) | Done |
| A4 | Six forensic tools: [FORENSIC_TOOLS.md](FORENSIC_TOOLS.md) | Done. Five are approved, `scan_timeline` is not |
| A5 | Claim policy, validator and report: [CLAIM_POLICY.md](CLAIM_POLICY.md) | Done |
| A6 | Investigation loop with a deterministic planner, limits, recovery: [INVESTIGATION_LOOP.md](INVESTIGATION_LOOP.md) | Done, awaiting review |
| A7.1 | Queue, cancelling, recovery and scheduled deletion: [SERVICE.md](SERVICE.md) | Done |
| A7.2 | API for this computer only: [API.md](API.md) | Done |
| A7.3 | Logs without private content: [LOGGING.md](LOGGING.md) | Done, awaiting review |
| A7.4 | Hardened Linux container | Not started |
| B | Local model that makes the investigation decisions | Not started |

## Request Flow

```
User Upload (multipart POST /api/analyze)
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 1. Guardrails  (app/media/)                          │
│    • validate_extension — reject .exe, .zip, .scr    │
│    • validate_path_traversal — reject ../ in filename │
│    • file name: logged if it looks like instructions  │
│    • upload size — stops reading > MAX_FILE_SIZE_MB  │
│    • type from the content, not the name or header   │
│    • image size — reject > MAX_IMAGE_MEGAPIXELS      │
│    • Media integrity check (cv2.VideoCapture / PIL)  │
└──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 2. Preprocessing  (app/forensics/)                   │
│    ┌─ Image: resize → CLAHE → denoise → ELA → FFT    │
│    │         → DCT → wavelet → edge maps → metadata  │
│    │         → hashing (SHA-256 + pHash)              │
│    └─ Video: adaptive frame extraction (max N frames,│
│              scene-change detection) → face tracking  │
│              → optical flow → informative frame       │
│              selection                                │
│    Output: preprocessing_result + diagnostic_images   │
│            (base64 ELA, edges, FFT, DCT, wavelet)     │
└──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 3. Forensic Context  (app/forensics/)                │
│    • collect_forensic_context() calls every tool:     │
│      - ELA (Error Level Analysis)                     │
│      - EXIF metadata extraction                       │
│      - FFT (frequency domain)                         │
│      - Noise analysis (Laplacian variance)            │
│      - JPEG artifact detection                        │
│      - Clone detection (ORB keypoint matching)        │
│      - Temporal frame analysis (videos)              │
│      - Face detection (Haar cascade)                  │
│      - Compression analysis                           │
│      - Search (web lookup via Tavily, optional)       │
│    • Security checkpoint redacts PII from context     │
│    • Instruction-like text is logged, never blocked   │
└──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 4. Router Agent  (app/investigator/router_agent.py)  │
│    Classifies: file_type, face_present, viable, etc.  │
│    ┌─ Primary: Groq (llama-3.3-70b-versatile)        │
│    ├─ Fallback 1: Gemini (2.5-flash) [conditional]   │
│    ├─ Fallback 2: NVIDIA NIM (Nemotron Omni)          │
│    └─ Fallback 3: Deterministic routing               │
│    Each fallback runs in an isolated ADK session.     │
│    Non-viable files short-circuit to error response.  │
└──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 5. Analysis Agent (app/investigator/analysis.py)     │
│    Produces verdict: fake/real/inconclusive           │
│    ┌─ Primary: Sightengine REST API (deepfake+genai) │
│    │   • For images: single API call                 │
│    │   • For videos: 5 key frames, concurrent calls, │
│    │     worst-first aggregation                     │
│    ├─ Fallback 1: NVIDIA NIM Omni (LLM vision)       │
│    ├─ Fallback 2: NVIDIA NIM Nano (LLM vision)       │
│    └─ Fallback 3: Hardcoded inconclusive (last resort)│
│    Confidence: provider's own calibrated score, used  │
│    directly — no heuristic fusion is applied.         │
└──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 5b. Detector gate (app/investigator/analysis.py)     │
│    • Sightengine ≥0.8 → verdict final, skip supervisor│
│    • Anything lower, or no Sightengine result         │
│      → enter Supervisor loop                          │
└──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 5c. Supervisor (app/investigator/supervisor_agent.py)│
│    Bounded investigation loop (max 3 rounds).         │
│    Reasons about CAPABILITIES, not provider names:    │
│    • large_multimodal_reasoning — high-accuracy       │
│      forensic analysis of fine visual detail          │
│    • lightweight_multimodal_verifier — fast           │
│      confirm/challenge of existing hypothesis         │
│    • general_multimodal_verifier — independent        │
│      third opinion when the first two disagree        │
│                                                        │
│    Supervisor action=CONCLUDE → stop; the verdict is  │
│      decided in app/core/verdict.py                   │
│    Supervisor action=GET_SECOND_OPINION → run another │
│      provider with the requested capability           │
│    Supervisor action=INCONCLUSIVE_STOP → no untried   │
│      capability would help; stop. The verdict is still│
│      decided in app/core/verdict.py                   │
│                                                        │
│    Convergence check each round:                       │
│    • AGREE — all providers agree on direction          │
│    • SPLIT — providers disagree (real vs fake)         │
│    • PARTIAL — mixed or inconclusive evidence          │
└──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 6. Report Agent  (app/reporting/report_agent.py)     │
│    Generates narrative forensic report (readable      │
│    text, does NOT re-decide the verdict).             │
│    ┌─ Primary: Groq (llama-3.3-70b-versatile)        │
│    ├─ Fallback 1: Gemini (2.5-flash) [conditional]   │
│    ├─ Fallback 2: NVIDIA NIM (Nemotron Omni)          │
│    └─ Fallback 3: Deterministic template report       │
└──────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────────────────────────────────────┐
│ 7. Output  (app/reporting/result.py + app/api/)      │
│    • build_report_json() — structured JSON            │
│    • format_report_markdown() — human-readable MD     │
│    • generate_pdf() — PDF via fpdf2                   │
│    • write_entry() — audit log entry                  │
│    Returns: verdict + report + diagnostics + metadata │
└──────────────────────────────────────────────────────┘
```

## Fallback Chains

Each agent stage has a complete fallback chain. A stage's failure never blocks the
pipeline — the next provider in the chain handles it.

| Stage | Primary | FB1 | FB2 | FB3 |
|-------|---------|-----|-----|-----|
| Router | Groq | NVIDIA Omni | Gemini* | Deterministic |
| Analysis | Sightengine (conf≥0.8 return, <0.8 enter gate†) | NVIDIA Omni | NVIDIA Nano | Gemini* → inconclusive |
| Supervisor | Gemini 2.5 Flash | — | — | — |
| Report | Groq | NVIDIA Omni | Gemini* | Deterministic |

\* Gemini fallback is conditional on `ENABLE_GEMINI_FALLBACK=true` + `GOOGLE_API_KEY` set.
† Sightengine result passes through the Evidence Sufficiency Gate. If the direction is clear
  (forensic evidence corroborates Sightengine), the pipeline CONCLUDEs without supervisor
  investigation. If conflicting or uncertain, the Supervisor agent drives a bounded loop
  (max 3 rounds) requesting specific analysis capabilities until convergence or
  INCONCLUSIVE_STOP.

Rate-limit errors trigger immediate retry (exponential backoff, configurable count).
Non-rate-limit errors immediately advance to the next fallback.

## Evidence Sufficiency Gate & Supervisor Loop

Nothing described here is sent anywhere unless the upload names the service; see [Consent](#consent-for-external-services).

The Analysis Agent's primary detector is the Sightengine REST API. Sightengine's verdict
passes through an **evidence sufficiency gate** that decides whether to conclude immediately
or enter the Supervisor-driven investigation loop:

1. The image is sent to Sightengine for deepfake/genAI scoring. If the image exceeds
   2048px on its longest side, it is pre-resized using LANCZOS downsampling at JPEG
   quality 85 to stay within API limits.

2. **If Sightengine confidence >= 0.8**: The verdict is returned **directly** — no
   sufficiency gate or supervisor investigation occurs. This trusts Sightengine's calibrated
   commercial detector for clear-cut cases.

3. **If Sightengine confidence is 0.55–0.79**: The evidence sufficiency gate checks
   whether classical forensic signals (ELA mean difference, noise variance, FFT high-freq
   ratio, EXIF anomalies) **corroborate** Sightengine's direction. If they agree on
   direction (e.g., both point toward manipulation), the gate returns **CONCLUDE** —
   the evidence is sufficient without further investigation. This is the "clear direction"
   fast path.

4. **If Sightengine confidence < 0.55 OR forensic evidence conflicts**: The evidence is
   ambiguous or contradictory. The Supervisor agent is invoked to decide the next action.

### The Supervisor Investigation Loop

The Supervisor agent (`app/investigator/supervisor_agent.py`) runs inside a bounded loop
(max 3 rounds). It does NOT determine whether media is real or fake — it decides
whether to stop or continue gathering evidence, and what kind of evidence to request next.

The Supervisor reasons about **capabilities**, not provider names. The capability map:

| Capability ID | Description |
|---|---|
| `large_multimodal_reasoning` | High-accuracy multimodal model for detailed forensic analysis — best at examining fine visual detail and correlating with signal-based evidence |
| `lightweight_multimodal_verifier` | Efficient multimodal model for forensic verification — good at confirming or challenging an existing hypothesis quickly |
| `general_multimodal_verifier` | General-purpose multimodal model — provides an independent third opinion when the first two disagree |

Each round:

1. The Supervisor receives an **evidence table** (verdicts from providers consulted so far),
   forensic evidence (ELA, FFT, noise, DCT, wavelets, edge intensity, metadata), the list
   of untried capabilities, and the current round number.
2. It answers three questions in order:
   - **What specifically is unresolved?** (names the actual disagreement, e.g. "Sightengine
     says fake at 0.6 but ELA mean difference is in the authentic range")
   - **What evidence would actually reduce that uncertainty?** (would a different model
     catch something the first missed?)
   - **Does any untried capability plausibly provide that evidence?** (if not, stop)
3. It outputs a JSON decision:
   ```json
   {
     "action": "CONCLUDE" | "GET_SECOND_OPINION" | "INCONCLUSIVE_STOP",
     "capability": "large_multimodal_reasoning" | "lightweight_multimodal_verifier" | "general_multimodal_verifier" | null,
     "reasoning": "Verbatim explanation answering questions 1-3"
   }
   ```

### Outcomes

| Action | Meaning | Next Step |
|--------|---------|-----------|
| **CONCLUDE** | Evidence is sufficient; the best provider result is used as final verdict | Proceed to Report Agent |
| **GET_SECOND_OPINION** | An untried capability could resolve the uncertainty | Run a provider with that capability; increment round; re-enter gate |
| **INCONCLUSIVE_STOP** | No untried capability would resolve the disagreement | Mark final verdict as `inconclusive`; proceed to Report Agent |

### Convergence Check

After each round, the evidence direction is computed:
- **AGREE**: All consulted providers agree on direction (e.g., all say fake).
  Corroboration biases toward CONCLUDE if evidence is sufficiently strong.
- **SPLIT**: Providers disagree on direction (some real, some fake).
  Biases toward INCONCLUSIVE_STOP unless an untried capability could resolve it.
- **PARTIAL**: Some evidence is inconclusive or mixed.

Convergence status is fed into the Supervisor's context as additional signal but does not
override the Supervisor's own JSON decision.

### Investigation Trace

The full investigation history (`investigation_trace`) is included in the output. It
records each round's provider, capability, verdict, confidence, and the Supervisor
reasoning. This enables auditing exactly how the final verdict was reached.

### Fallback When Sightengine Fails

If Sightengine fails (quota exhausted, network error), the provider fallback chain
(NVIDIA Omni → NVIDIA Nano → Gemini → Inconclusive) runs, and each result enters the
same evidence sufficiency gate and Supervisor loop. The Supervisor never references
provider names — only capabilities.

### Multi-Frame Video

For videos, 5 key frames are extracted and sent concurrently to Sightengine. The
worst-frame (highest AI probability) dominates the Sightengine result. Per-frame scores
are logged and included in the report. The Supervisor loop treats the aggregated video
result as a single evidence entry.

### Parser v3 (current)

`backend/app/detectors/sightengine.py` implements parser version `v3`:

1. Explicitly reads `result["deepfake"]["prob"]` and `result["genai"]["prob"]`
2. Also reads legacy `result["type"]["{key}"]` shape (numeric values)
3. Falls back to recursive JSON search only if neither known key is present
4. Returns the MAX probability across all candidates

**Known limitation**: Does NOT support the `overall` override key — reading `overall.prob`
was removed in the v3 refactor. The explicit `deepfake`/`genai` keys are authoritative.

## ADK Session Isolation

Each agent call creates its own `InMemorySessionService`, session, and Runner.
This prevents conversation-history contamination between stages.

The generator from `runner.run_async()` (in `app/llm/agent_runner.py`) is explicitly `aclose()`'d in a `finally`
block to prevent OpenTelemetry context leaks when the generator is garbage-collected
in a different asyncio context.

## Forensic Tools

### What's Actually Implemented

| Tool | File | What It Checks | Notes |
|------|------|---------------|-------|
| **ELA** | `forensics/ela.py` | JPEG recompression error (mean_diff > 1.8 threshold) | Hardcoded threshold |
| **EXIF** | `media/exif.py` | Camera make/model, editing software, GPS, timestamps | Videos return empty (correct — no EXIF) |
| **FFT** | `forensics/fft.py` | High-frequency energy ratio — upsampling artifacts | |
| **Noise** | `forensics/noise.py` | Laplacian variance — inconsistent noise patterns | |
| **JPEG** | `forensics/jpeg.py` | Block boundary artifact ratio, quantization estimation | |
| **Clone** | `forensics/clone.py` | ORB keypoint matching — copy-move forgery | Hardcoded 35px distance, 5-match thresholds |
| **Face** | `forensics/faces.py` | Haar cascade face count | |
| **Hash** | `media/hashing.py` | SHA-256 + pHash | Video pHash returns "n/a (video)" |
| **Search** | `reporting/search.py` | Tavily web search (optional) | |
| **Temporal** | `forensics/temporal.py` | Video frame diff, motion score, scene changes | |

### What's NOT Implemented

- No ML ensemble or classifier fusion. An old, unvalidated attempt is kept unused in
  `forensics/confidence_fusion.py`
- No EXIF-based AI tool detection is data-driven (it checks known software names, not
  actual algorithmic detection)

## Guardrails (What They Actually Check)

| Guardrail | File | What It Checks | Returns |
|-----------|------|---------------|---------|
| Extension | `validation.py` | `.exe`, `.bat`, `.cmd`, `.com`, `.scr`, `.zip` blocked | `ValidationResult` |
| Path traversal | `validation.py` | `../`, `..\\`, absolute paths in filename | `ValidationResult` |
| File size | `api/upload_limit.py` | Stops receiving after `MAX_FILE_SIZE_MB` | HTTP 400 |
| Content type | `validation.py` | PNG/JPEG/WEBP/MP4 signatures. Name and Content-Type header are ignored | type or `None` |
| Zip bomb | `validation.py` | Tiny file with huge compression ratio | `bool` |
| Image dimensions | `validation.py` | Width x height from the header, before decoding, against `MAX_IMAGE_MEGAPIXELS` (default 26). Refused if it cannot be read | `ValidationResult` |
| Injection hint | `injection.py` | Known phrases. Only writes a log line: text in a file never blocks a case | `{"flagged": bool, "secured_context": dict}` |
| Prompt content | `investigator/prompts.py` | No file names, EXIF values or server paths go into any prompt | — |
| Schema | `schema.py` | Router/Agent JSON responses match expected schema | `bool` + error |

## Consent for External Services

`POST /api/analyze` takes `external_services`. `run_pipeline()` keeps it in a context variable that belongs to this one request and is empty everywhere else (`core/consent.py`). Two independent checks use it:

| Service | Before a request is built | When a request is sent |
|---|---|---|
| Groq, NVIDIA | `run_agent_safe()` | `GuardedTransport`, given to LiteLLM and the OpenAI library by `GuardedLiteLLMClient` |
| Gemini | `run_agent_safe()` | `GuardedTransport`, in `GuardedGemini` |
| Sightengine | `sightengine_permitted()` | `analyze_with_sightengine()` |
| Tavily | `search_web()` | `_GuardedSession` |

The second check compares scheme, host and port with the fixed address of that service, for every attempt. Redirects are never followed. Every fallback passes both checks for its own provider. `OFFLINE_MODE=true` overrides consent.

`app/llm/__init__.py` also stops LiteLLM from downloading its price list from GitHub at startup. That request contained no data about any file.

`tests/integration/test_consent.py` runs the real libraries against a recorder, and lists the modules that may use the network.

## Environment Variables (Full Reference)

See `backend/app/core/config.py:Settings` class for the full authoritative list. All are
loaded from `.env` file via `pydantic-settings`. Key groups:

```
# Required
SIGHTENGINE_ENABLED                            — must be "true" to use Sightengine
SIGHTENGINE_API_USER, SIGHTENGINE_API_SECRET  — Analysis primary
GROQ_API_KEY                                   — Router + Report primary

# Strongly recommended
PRIMARY_API_KEY — NVIDIA NIM (Analysis fallback + Router/Report fallback)
GOOGLE_API_KEY                 — Gemini (all Gemini agents, including Supervisor)

# Optional
SUPERVISOR_MODEL               — Gemini model for supervisor (default: gemini-2.5-flash)
ENABLE_GEMINI_FALLBACK         — must be "true" to enable Gemini
TAVILY_API_KEY                 — Web search tool
FALLBACK1_API_KEY              — NVIDIA Nano (Analysis fallback)

# Preprocessing defaults (all settable)
IMAGE_TARGET_SIZE=384
CLAHE_CLIP_LIMIT=2.0
DENOISE_STRENGTH=10
ELA_QUALITY=95
VIDEO_MAX_FRAMES=30
VIDEO_INFORMATIVE_FRAMES=10

# Pipeline
MAX_RETRIES_PRIMARY=2
REQUEST_TIMEOUT_SECONDS=240
MAX_FILE_SIZE_MB=100
RATE_LIMIT_PER_MINUTE=20
LOG_LEVEL=INFO   # see LOGGING.md
```

## Deployment

### Docker

```bash
cd deepguard-ai
docker build -t deepguard-ai .
docker run -p 8000:8000 --env-file .env deepguard-ai
```

## Testing

```
backend/tests/
├── unit/                     # Tools, settings, parsing, architecture rules
├── integration/              # Pipeline, verdicts, failures, local server
└── live/                     # Evaluation and manual scripts (not run by pytest)

frontend/tests/
├── unit/                     # Verdict display and response mapping
└── e2e/                      # Browser tests against the offline backend
```
