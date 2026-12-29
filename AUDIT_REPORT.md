# DeepGaurd-AI: Phase 0 Engineering Audit

| | |
|---|---|
| Audited | 29 December 2026 |
| Repository root | `D:\adk-workspace` (remote `Amrutha-dev25/DeepGaurd-AI`, branch `main`) |
| Local commit | `f47d444`, one commit behind `origin/main` (`7616dc5`, which only deletes `docs/IMAGE_VEDIO_RUN.pdf`) |
| Scope | Audit only. No source, dependency, configuration or existing documentation file was changed. |

Paths below are relative to `deepguard-ai/` unless they start with `/`, which means the repository root.

**Evidence labels**

- **RAN**: I executed the project's own code, or parsed its own logs, and observed the result.
- **READ**: established from the source at the cited lines.
- **PARTIAL**: implemented only in part.
- **UNVERIFIED**: could not be confirmed in this audit.

---

## 1. Executive summary

DeepGaurd-AI is a FastAPI and React application that sends media to a commercial detector (Sightengine) and wraps the result in LLM calls. It has no locally run detection model. Its classical forensic measurements are genuine local code, but the reference ranges used to interpret them are wrong, and they push the LLM fallback towards calling real photos fake.

**Five findings matter most.**

1. **A clean install cannot start.** `litellm` is imported at startup but is not a declared dependency. It works on your machine only because of a hand-made `.pth` file in the virtual environment. The Docker image has the same gap.
2. **The forensic ranges flag every image.** On all 10 of your evaluation images, real and fake alike, 5 or 6 of the 8 metrics land in the "suspicious" zone. Your audit logs show the consequence: the NVIDIA fallback called your *real* photos fake in 16 of 20 logged runs.
3. **Several code paths return a wrong verdict.** Three agreeing "fake" opinions become "inconclusive". A verdict of `"FAKE"` in capitals is shown to the user as "VERIFIED GENUINE".
4. **The interface shows invented facts.** The home page claims "99.2%" accuracy and "12,482" scans. Your own evaluation measured 65% on 20 files. The PDF carries a "blockchain" seal that is a timestamp.
5. **The default LLMs are gone or restricted.** Groq shut down `llama-3.3-70b-versatile` on 16 August 2026 for free and developer tiers. Google limits `gemini-2.5-flash`, the only supervisor model, to accounts that already used it.

**Verdicts on the two headline questions**

- **Genuinely agentic?** PARTIAL. There is one real LLM-controlled decision (the supervisor loop). The rest is a fixed pipeline, and the supervisor is skipped whenever Sightengine is confident, including when it is confidently wrong.
- **Meaningful local AI?** No. There is local signal processing and OpenCV's stock Haar face detector, but no local deepfake model.

---

## 2. Current architecture

```mermaid
flowchart TD
    U[React upload: utils/api.ts] -->|POST /api/analyze| A[api.py analyze]
    A --> V[Validation: extension blocklist, size, MIME, integrity]
    V --> P[runner.run_pipeline]
    P --> PRE[Preprocessing: image_pipeline or video_pipeline<br/>chosen by MIME type]
    PRE --> F[collect_forensic_context: 10 fixed tools]
    F --> S[security_checkpoint: regex redaction]
    S --> R[Router LLM + 2 tools]
    R -->|output barely used| SE[Sightengine REST API]
    SE -->|confidence >= 0.8| REP
    SE -->|0.55-0.79 and metrics agree| REP
    SE -->|otherwise, or API failed| SUP{Supervisor LLM<br/>max 3 rounds}
    SUP -->|GET_SECOND_OPINION| VLM[Vision LLM: NVIDIA Omni, NVIDIA Nano or Gemini]
    VLM --> SUP
    SUP -->|CONCLUDE| REP[Report LLM + search_web]
    SUP -->|INCONCLUSIVE_STOP or failure| REP
    REP --> O[JSON + Markdown + PDF + audit log]
    O --> X[API response]
    X --> UI[Verdict, findings, overlays]
    O -.->|PDF bytes dropped| D1[Never returned]
    O -.->|investigation_trace dropped| D1
    X -.->|report_text returned| D2[Never displayed]
```

| Concern | Actual implementation |
|---|---|
| Backend entry point | `backend/app/api.py:91`, started with `uvicorn app.api:app` |
| Frontend entry point | `frontend/src/main.tsx` to `App.tsx` |
| Routes | `GET /`, `/health`, `/health/ready`, `/livez`, `/readyz`; `POST /api/analyze` |
| Agents | Router, Analysis, Supervisor, Report (12 ADK `Agent` objects once fallbacks are counted) |
| Agent tools | Router: `validate_upload`, `detect_faces`. Report: `search_web`. Analysis and Supervisor: none |
| State | `InvestigationState` dataclass, one request only. Every agent call gets a new `InMemorySessionService` (`runner.py:169`), so there is no memory |
| Persistence | A JSONL audit file. No database, job store or saved reports |
| External services | Sightengine, Groq, NVIDIA NIM, Gemini, Tavily (optional) |
| Error handling | Each stage catches broadly and moves to the next provider |
| Deployment files | Dockerfile, compose, a Cloud Run workflow, Terraform. Whether anything is live is UNVERIFIED |

---

## 3. Implemented versus claimed

| Claim | Where claimed | Reality | Status |
|---|---|---|---|
| "System Accuracy 99.2%", "Total Handled Scans 12,482" | `frontend/src/App.tsx:414-416` | Hard-coded strings. Your recorded result is 13/20 | FALSE |
| "Military-grade", "blockchain hash", "certified" seal | `App.tsx:150, 283-289`; `ReportPane.tsx:103, 223-229` | The "SHA256" seal is `deepguard-<Date.now()>` (`utils/api.ts:100`) | FALSE |
| Sample case reports with findings | `frontend/src/data/samples.ts` | Invented findings attached to Unsplash stock photos. The two "videos" are still images | FALSE |
| Landmark extraction, facial meshes, light-direction analysis | `App.tsx:486-488` | No such code exists. `LoggerPane.tsx` adds phoneme alignment and a deepfake registry search, but is never rendered | FALSE |
| Analyse media by URL | `UploadZone.tsx:58-73` | `App.tsx:84` handles only files, so a URL does nothing and shows no error | FALSE |
| "Contact" ticket filed | `App.tsx:106-112` | Generates a random ID and sends nothing, then crashes (V8) | FALSE |
| ELA/FFT ranges "empirically calibrated" | `runner.py:1967` | They contradict values already recorded in the repo (section 5.2) | FALSE |
| Investigation trace in the response | `docs/ARCHITECTURE.md:236-240` | `api.py:231-289` omits it | FALSE |
| PDF report from the backend | `README.md:63` | Built for each request (`runner.py:2187-2194`), never returned. The UI builds a different one | PARTIAL |
| Web search context in reports | `README`, `docs/ARCHITECTURE.md:46` | `tavily` is not a declared dependency and is not in your venv, so search returns nothing | PARTIAL |
| Schema enforcement on LLM output | `guardrails/README.md` | `schema.py` is used only by tests | FALSE |
| Moderation of toxic content | `guardrails/README.md` | `moderation.py` checks confidence ranges and is never called | FALSE |
| "HMAC authentication prevents log forgery" | `services/README.md:16` | There is no HMAC anywhere | FALSE |
| Tamper detection on the audit log | `audit_service.py:69` | Reports every intact log as tampered (V9) | BROKEN |
| Optical flow, face tracking, scene change | `preprocessing/README.md` | Computed, then unused (section 5.4) | PARTIAL |
| `_fuse_confidence` removed | `docs/ARCHITECTURE.md:296` | Still at `runner.py:415`, uncalled | FALSE |
| Supervisor "max 2 rounds" | README and several other docs | `runner.py:1391` uses 3 | STALE |
| Google ADK 0.4 | `README.md:10, 178` | `pyproject.toml:13` needs 2.x; 2.2.0 is installed | STALE |
| `KNOWN_LIMITATIONS.md` | Referenced in 4 docs | Deleted from the repo | BROKEN LINK |

---

## 4. Agentic system assessment

### 4.1 Per agent

| | Router | Analysis | Supervisor | Report |
|---|---|---|---|---|
| File | `agents/router_agent.py` | `agents/analysis_agent.py` | `agents/supervisor_agent.py` | `agents/report_agent.py` |
| Real job | Restates file type and size | Vision LLM gives a verdict | Chooses stop, continue or give up | Turns the verdict into prose |
| Tools | 2 | 0 | 0 | 1, non-functional as shipped |
| Input | Filename, MIME type, local path | Image (first frame for video), metrics, Sightengine result | Text summary of evidence | Verdict plus the first 3,000 characters of tool JSON |
| Output contract | JSON in prompt; code checks only `file_type` | JSON in prompt; code checks only that `verdict` exists | JSON in prompt; parsed, not validated | Free text |
| Memory | None | None | Evidence table within one request | None |
| Decision authority | **None in practice** | A verdict, if called | **Real**: picks the action and the capability | None, by design |
| Handoff | Fixed code order | Called by the supervisor | Code maps capability to agent | Fixed code order |
| Retry | Next provider | 2 retries on rate limit | 2 retries on rate limit, no fallback model | Next provider |
| Can request more analysis | No | No | Yes, from 3 vision LLMs only | No |
| Observable | Logs | Logs | Trace is built, then dropped by the API | Logs |

**The Router is not a router.** The image or video pipeline is chosen from the MIME type at `runner.py:1818`, before the Router runs at line 1912. The code checks `viable_for_analysis` (line 1939), but the Router's prompt never asks for that field (`router_agent.py:74-86`), so it can only stop the pipeline by accident. `is_corrupt` is ignored. Its two tools repeat work already done.

**The second opinions are not independent.** The Sightengine verdict is placed in front of the analysis prompt with instructions to reconcile and to report at least 0.80 if they agree (`runner.py:1343-1360`). The same agent's system prompt says never to consider upstream verdicts (`analysis_agent.py:62`).

### 4.2 Capability check

| Capability | Status | Evidence |
|---|---|---|
| Evidence-driven planning | PARTIAL | The supervisor reasons over evidence but can only choose another vision LLM |
| Dynamic tool selection | PARTIAL | All 10 forensic tools always run. `all_forensic_tools` is referenced only by a test |
| Conditional handoffs | PARTIAL | Supervisor loop only |
| Multi-stage analysis | YES | |
| Conflict resolution | PARTIAL | Conflicts are described to the supervisor, not tested further |
| Verification of evidence | NO | No claim from an LLM is checked against a measured value |
| Uncertainty handling | PARTIAL | Inconclusive exists, but confidence values are uncalibrated |
| Controlled termination | YES | Hard limit of 3 rounds |
| Human escalation | NO | Only the text "manual review recommended" |

### 4.3 Decorative or redundant behaviour

- The Router costs one LLM call per request and does not change the route.
- The Report agent's text is never shown. The UI does not reference `report_text`, and `ReportPane`, the only component that could show the trace, is imported but never rendered (`App.tsx:12`).
- Eleven agents are built for each request. Two (`router_fb2`, `report_fb2`) are passed in and never tried.
- `create_supervisor_agent()` is documented as a fallback but never runs. Only its model name is printed (`runner.py:1259, 1415`).
- `start_all.bat` runs `adk web`, but there is no `root_agent` for it to load.

### 4.4 The structural problem

The supervisor runs only when Sightengine is *unsure*. Your post-fix video run shows the failures are elsewhere: Sightengine answered 5 videos, all at 96% or higher, and **3 of the 5 were wrong** (`eval_dataset/results_video.md`). Every one of those bypasses the agents. An agent layer that never sees the confident errors cannot correct them.

### 4.5 Recommendation

Use one investigator agent with real, varied tools: a local spatial detector, frame-level scoring, provenance, metadata and the external API. Let deterministic code own validation, scoring and stopping rules. Let the LLM choose what to examine next and explain the result, and never let it produce the probability. Section 11 has the design.

---

## 5. AI/ML and computer vision assessment

### 5.1 What is really here

| Category | Components |
|---|---|
| 1. Locally implemented engineering | Pipeline orchestration, supervisor loop, ELA, FFT ratio, Haar wavelet, DCT and edge maps, JPEG block ratio, ORB clone check |
| 2. Open-source pretrained models | OpenCV Haar face cascade only. **No deepfake model** |
| 3. External inference | Sightengine `deepfake,genai` |
| 4. LLM reasoning | Groq Llama 3.3, NVIDIA Nemotron Omni and Nano, Gemini 2.5 Flash |
| 5. Deterministic processing | Hashing, EXIF, resizing, frame sampling, templated report |

Your virtual environment also holds `torch`, `transformers`, `tensorflow`, `timm`, `insightface`, `deepface` and `retina_face`. No code imports them. The pytest cache still lists removed "ML ensemble" tests, so these look like leftovers from an abandoned local-model attempt.

### 5.2 The forensic ranges are invalid (RAN)

I ran your own functions on your 10 evaluation images and compared the results with the ranges at `runner.py:1967-1982`.

| Image | ELA | Noise | FFT | DCT | JPEG | Quality | Canny | Suspicious (of 8) |
|---|---|---|---|---|---|---|---|---|
| *Authentic range* | *0.05-0.50* | *100-1500* | *0.001-0.05* | *0.5-5* | *0.3-0.7* | *75-98* | *0.01-0.10* | |
| img1_r (real) | 0.30 | 549 | **0.72** | **52.2** | **1.08** | **40** | **35.1** | 5 |
| img2_r (real) | 0.24 | 280 | **0.58** | **55.5** | **1.28** | **40** | **31.8** | 5 |
| img3_r (real) | 0.22 | 225 | **0.64** | **51.6** | **1.18** | **40** | **35.6** | 5 |
| img4_r (real) | 0.05 | **32** | **0.60** | **37.8** | **1.57** | **40** | **10.0** | 6 |
| img5_r (real) | 0.06 | **5** | **0.35** | **35.1** | **1.76** | 67 | **7.7** | 5 |
| img6_f (fake) | 0.96 | **41** | **0.47** | **30.0** | **1.05** | 97 | **8.0** | 5 |
| img7_f (fake) | **1.12** | 78 | **0.50** | **33.8** | **1.09** | 97 | **9.6** | 5 |
| img8_f (fake) | **1.09** | 103 | **0.56** | **34.5** | **1.08** | 90 | **12.7** | 5 |
| img9_f (fake) | 0.48 | **9** | **0.43** | **44.3** | **1.04** | 95 | **15.9** | 5 |
| img10_f (fake) | 0.75 | 238 | **0.54** | **48.9** | **1.16** | **55** | **39.7** | 5 |

Bold means "suspicious" under the project's own prompt. The eighth metric, wavelet HH, was never suspicious. My img1 values match those already in `backend/tests/eval/verify_results.json` exactly.

- **FFT, DCT, JPEG and Canny are out of range on 10 of 10 images.** The ranges appear to be on a different scale from the functions. For example, Canny is averaged on a 0-255 image but compared with 0.01-0.10.
- **The corroboration gate cannot work.** `_forensics_corroborate` never supported "real" for any image (0 of 10), but supported "fake" for 2 of 5 real photos.
- **ELA is lower on the real images here**, but this is probably confounded: four of the five real files read as JPEG quality 40, while the fakes read 55-97. Ten images cannot settle it.

**Consequence in your logs (RAN).** I matched file hashes in your two audit logs to the evaluation folders. These runs span several code versions and repeat some files, so treat them as diagnostic, not as a benchmark.

| Provider | Real images | Fake images |
|---|---|---|
| Sightengine | 8 of 8 runs correct | 6 of 6 runs correct |
| NVIDIA Omni | **16 of 20 runs said fake**, 3 real, 1 inconclusive | 8 of 10 correct, 2 inconclusive |

NVIDIA Omni can look like a stronger detector when tested on fakes, because it says "fake" most of the time.

### 5.3 "Anomaly" boxes appear on every image (RAN)

`_generate_anomaly_regions` (`image_pipeline.py:245-338`) boxes the brightest 2-5% of pixels, and every image has a brightest 5%. All 10 test images got four red "ANOMALY" boxes, real photos included.

- ELA boxes covered 83-100% of image width.
- Wavelet boxes can only fall in the top-left quarter, because a half-size map is divided by the full size (lines 290-294).
- FFT boxes plot frequency coordinates on the photo, which has no spatial meaning (lines 319-336).
- The UI then centres each box on what is actually its top-left corner, sized in fixed pixels (`InteractiveViewer.tsx:203-209`).

### 5.4 Component review

| Component | Location | Used in the verdict? | Main limitations |
|---|---|---|---|
| Sightengine client | `providers/sightengine.py` | Yes, dominant | Reported sub-scores are wrong (V7). Frames are scored one by one as images; Sightengine's separate video endpoint is not used |
| Vision LLMs | `agents/analysis_agent.py` | Only if the supervisor asks | Not trained as detectors, confidence is self-reported, and they see one video frame |
| Face detection | `tools/forensics.py:76` | No, count only | Frontal Haar cascade. It counted 19 faces in a photo of 3 people, and 12 in a silhouette scene with no visible face (img3_r, img1_r) |
| Face alignment | None | | Missing |
| Face crop, CLAHE, denoise, normalise | `image_pipeline.py:358-372` | **No** | Computed, then discarded |
| Frame extraction | `runner.py:611` | Yes | Asks for 5 frames, returned 6 for 6 of the 7 clips tested |
| Informative-frame selection | `video_pipeline.py:82` | **No** | `best_frame_bytes` is never read. The LLM gets frame 0 |
| Optical flow | `video_pipeline.py:110` | **No** | Its output is never read. Video preprocessing, which includes it, took 9-53 s per clip in my sandbox |
| Temporal consistency | `tools/temporal.py` | Mean frame difference only | Not a deepfake signal |
| DCT, wavelet, edges for video | None | | Missing for video |
| Audio, audio-video sync | None | | `extract_audio_metadata` returns video FPS and duration, no audio |
| Provenance (C2PA) | None | | Missing |
| Metadata | `tools/exif.py` | Prompt text only | Checks only the EXIF software tag, so PNG text and XMP are missed |
| Ensemble | None | | "Worst frame wins" for video |

---

## 6. External API dependency assessment

**Dependency on Sightengine is excessive.** In the 20-file evaluation, 13 verdicts came from Sightengine at 96% or higher and were returned directly. It also produced 12 of the 13 correct answers. Those results measure Sightengine, not this project.

| Service | Role | If it is unavailable |
|---|---|---|
| Sightengine | Only real detector | Falls to vision LLMs with invalid ranges |
| Gemini 2.5 Flash | Only supervisor | **All fallback analysis stops** (V3) |
| Groq Llama 3.3 | Router and report primary | NVIDIA, then Gemini if enabled, then deterministic |
| NVIDIA NIM | Fallback everywhere | Inconclusive |
| Tavily | Report search | Already non-functional as shipped |

Provider status as of this audit:

- Groq lists a 16 August 2026 shutdown for `llama-3.3-70b-versatile` ([Groq deprecations](https://console.groq.com/docs/deprecations)). It is still the default at `config.py:24, 56` and in `.env.example`. Your last logged run was 6 August.
- Google's page, last updated 22 October 2026, gives no shutdown date for `gemini-2.5-flash` but limits it to users who have used it before ([Gemini deprecations](https://ai.google.dev/gemini-api/docs/deprecations)). Anyone else cloning the repo is likely to lose the supervisor.
- I did not open your `.env`, so whether you override these model names is UNVERIFIED.

---

## 7. Critical defects

### 7.1 Blockers to running (P0)

**B1. `litellm` is undeclared, so a clean install fails at import**
- **Where:** `pyproject.toml:11-47`; `Dockerfile:24-32`; imported by `agents/provider_factory.py:15` and `agents/supervisor_agent.py:15`
- **Evidence (READ):** The installed ADK raises `ImportError: LiteLLM support requires: pip install google-adk[extensions]` when `litellm` is missing. `uv.lock` pulls it only through the optional `eval` extra. Your venv has no `litellm` package; it has `litellm_fix.pth`, which points at your Windows user site-packages.
- **Impact:** The server cannot start for anyone else, in CI or in Docker.
- **Action:** Declare `google-adk[extensions,gcp]`, re-lock, delete the `.pth` workaround and test from an empty environment.

**B2. Docker installs an OpenCV that lacks the Haar cascade**
- **Where:** `Dockerfile:28` (unpinned); used at `tools/forensics.py:87` and `image_pipeline.py:55`
- **Evidence (RAN):** The current headless wheel (5.1.0.95) has no cascade files and no `CascadeClassifier` in its type stubs. The locked 4.11.0.86 has both. The Dockerfile copies `uv.lock` but does not use it.
- **Impact:** `detect_faces` would fail outside any `try`, giving HTTP 500 on uploads. I inspected the wheels but did not build the image.
- **Action:** Install from the lock file. Pin OpenCV below 5, or replace Haar with a modern face detector.

**B3. Default models are retired or restricted**
- **Where:** `config.py:24, 29, 53, 56, 59, 110`; `.env.example`; asserted by `test_pipeline.py:401-404`
- **Evidence:** Section 6
- **Impact:** The Router and Report primaries fail on free and developer tiers. New Google accounts may have no supervisor.
- **Action:** Move to supported models and add a startup check that each configured model responds.

### 7.2 Wrong or misleading verdicts

I reproduced V1 to V5, V7 and V9 by running the project's own code with fake providers.

| ID | Priority | Defect and location | Evidence | Action |
|---|---|---|---|---|
| V1 | P0 | **Third opinion is discarded.** `runner.py:1617` continues past the final round, falling through to line 1662 | RAN: fake 0.95, 0.93 and 0.96 returned `inconclusive 0.5` | Decide after the last opinion |
| V2 | P0 | **Capitalised verdicts show as real.** `runner.py:1600` accepts any string; `utils/api.ts:28-41` treats anything not exactly `fake`, `inconclusive` or `error` as Real | RAN: the backend returned `FAKE`. READ: the UI then selects "Authentic Record". The prompt itself uses capitals (`runner.py:1964`) | Enforce an enum on both sides; unknown must never mean Real |
| V3 | P0 | **No Gemini means no fallback.** `runner.py:1192-1205` | RAN: with no Google key, no vision LLM was called, even with Sightengine down | Fall back to a deterministic policy |
| V4 | P0 | **Invalid ranges drive the LLM and the 0.55-0.79 gate.** `runner.py:973-1066, 1967-1982`; `analysis_agent.py:89-104` | Section 5.2 | Remove from the verdict path until validated |
| V5 | P1 | **CONCLUDE with no capability uses the last opinion, not the best.** `runner.py:1502-1503`; the prompt promises the best (`supervisor_agent.py:202`) | RAN: fake 0.95 then real 0.30 returned `real 0.30` | Select explicitly |
| V6 | P1 | **"Key indicators" is filled with conflicting evidence.** `runner.py:1117, 1510`. Supporting evidence and limitations are dropped at 1505-1511 | READ | Carry the full evidence record |
| V7 | P1 | **Sub-scores are always zero.** `sightengine.py:317-318` reads `genai.prob`; the documented response uses `type.ai_generated` ([docs](https://sightengine.com/docs/ai-generated-image-detection)) | RAN: a 0.97 AI score gave `verdict: fake, genai_prob: 0.0`. This contradiction is sent to the LLMs | Parse the documented format; store a real sample response as a fixture |
| V8 | P1 | **Contact form crashes the page.** `App.tsx:945` uses `Check`, which is not imported | RAN: `tsc` reports `Cannot find name 'Check'`. There is no error boundary | Import it, or remove the fake form. Run `tsc` in CI |
| V9 | P1 | **`verify_chain` flags every valid log.** `audit_service.py:96` hashes the previous entry including its own hash | RAN: two untouched entries returned `tampered`. In your real log, all 200 links are intact and all 200 are flagged | Compare with the stored `entry_hash` |
| V10 | P1 | **A non-numeric LLM confidence gives HTTP 500.** `runner.py:1692` | RAN: `"high"` raised `ValueError` | Validate with Pydantic |
| V11 | P1 | **Failed video frames become evidence.** `runner.py:291-326` | RAN: five API errors gave a Sightengine "inconclusive 0.5". If the calls raised instead, the result was **real, 100%**; the client normally catches errors, so that path is latent | Require a minimum number of scored frames |
| V12 | P2 | **Pipeline errors return HTTP 200.** `runner.py:2092`; `api.py:264` | READ | Use proper status codes |

---

## 8. Detection and evaluation gaps

### 8.1 What exists

`backend/tests/eval/run_evaluation.py` posts files from labelled folders to the live API and writes accuracy plus a confusion matrix. It is a useful start.

| Item | Status |
|---|---|
| Dataset | 20 files, 10 images and 10 videos, balanced |
| Provenance and licence | **Undocumented.** One real image carries a named artist in its EXIF data |
| Train, validation and test split | None. Prompts and thresholds were tuned on the same files, so results are optimistic |
| Baselines | None |
| Reproducible by others | No. Media is not committed and there is no manifest or hash list |

### 8.2 What the recorded results show

| Run | Result | 95% interval |
|---|---|---|
| Overall, 26 July | 13/20 (65%) | about 43-82% |
| Images | 10/10 | about 72-100% |
| Videos, 26 July | 3/10 | about 11-60% |
| Videos after fixes, 27 July | **2/10** (5 timed out) | about 6-51% |

- The README reports the 30% video figure but not the later 20%, and lists dataset size as "TBD".
- The confusion matrix leaves out timeouts, errors and inconclusives, so five failures are invisible in it.
- "Degraded" outscoring "Full" (76.5% against 0%) is an artefact: the three "full" rows are the failed requests.

### 8.3 Metric availability

| Metric | Reproducible today? |
|---|---|
| Accuracy | Only with your private files and live, paid APIs |
| Confusion matrix | PARTIAL, omits non-answers |
| Precision, recall, F1, FPR, FNR | Not computed, but derivable from the recorded table |
| ROC-AUC, calibration error | No. Raw scores are not saved by the evaluation script |
| Latency | PARTIAL, recorded per file with no percentiles |
| Throughput, CPU, memory, cost | No |

### 8.4 Recommended evaluation plan

1. **Manifest.** One row per file: SHA-256, label, manipulation type, source, licence, split, and source identity or source video.
2. **Datasets, subject to access and terms.** Faces: FaceForensics++, Celeb-DF v2, DFDC. Generated images: GenImage. Audio-visual: FakeAVCeleb, only if audio is added. Several need a signed request, so check current terms first.
3. **Splits.** Group by identity and source video to stop leakage. Keep one dataset entirely unseen for cross-dataset testing.
4. **Baselines.** Always-fake, Sightengine alone, each vision LLM alone, one open local detector. The agent system has to beat the best of these to justify its cost.
5. **Metrics.** ROC-AUC, balanced accuracy, F1, FPR and FNR at a chosen threshold, calibration error, abstention rate, p50/p95 latency, cost per file. Count non-answers and report confidence intervals.
6. **Robustness.** Re-test after JPEG compression, resizing and video re-encoding.
7. **Replay.** Cache raw provider responses so scoring can be repeated offline at no cost.

---

## 9. Security and production readiness

| ID | Priority | Finding | Location | Action |
|---|---|---|---|---|
| S1 | P1 | **No authentication on an endpoint that spends paid quota.** The workflow deploys with `--allow-unauthenticated` | `api.py:151`; `deploy.yml:33` | API key or login, plus daily quotas |
| S2 | P1 | **Uploads share one filename.** Two users sending `image.jpg` at once can overwrite each other, so one could get the other's result | `api.py:174` | Random server-side names |
| S3 | P1 | **EXIF goes to third parties unredacted.** RAN: GPS, artist and serial number passed through `security_checkpoint` unchanged. EXIF is first in the JSON sent to the report LLM | `injection.py:66`; `runner.py:2037`; `api.py:239` | Allow-list a few fields; strip location |
| S4 | P1 | **Size is checked after the whole file is on disk and read into memory** | `api.py:176-191` | Enforce the limit while streaming |
| S5 | P1 | **Heavy work blocks the server.** OpenCV runs inside the async handler, so health checks stall too | `runner.py:1820, 1832` | Worker thread or job queue |
| S6 | P1 | **Agent timeout is ignored.** `timeout` is accepted and never used | `runner.py:148-166` | `asyncio.wait_for` and one overall deadline |
| S7 | P1 | **Cloud Run would cut off most videos.** Limit is 120 s; 5 of 7 timed videos in `results.md` took longer | `deploy.yml:38` | Return a job ID and poll |
| S8 | P1 | **No limit on duration, resolution or pixel count** | `validation.py` | Add limits |
| S9 | P2 | Rate limit is fixed at 20/minute; the setting is ignored. Behind a proxy all users probably share one bucket (UNVERIFIED) | `api.py:82, 152` | Use the setting and trusted proxy headers |
| S10 | P2 | Extension check is a blocklist. RAN: an MP4 named `.jpg` raises an unhandled error | `validation.py:61`; `forensics.py:130` | Allow-list; use detected type everywhere |
| S11 | P2 | Injection filter is a keyword list. RAN: `password_reset.png` is blocked, while `ign0re previous instructions.jpg` passes | `injection.py:14-58` | Treat filenames as data; do not send them to LLMs |
| S12 | P2 | Full prompts and EXIF printed to stdout (99 `print` calls) | `runner.py` | Structured logs, no content by default |
| S13 | P2 | Internal exception text returned to clients | `api.py:179, 220` | Generic message plus request ID |
| S14 | P2 | Container runs as root; dependencies unpinned; no `.dockerignore` | `Dockerfile` | Fix all three |
| S15 | P2 | Compose mounts `backend/app/logs`, but the audit log is written to `backend/logs`, so it is lost with the container | `docker-compose.yml`; `audit_service.py:18` | Align paths |
| S16 | P2 | API keys passed as plain environment variables, though the docs recommend Secret Manager | `deploy.yml:42` | Secret Manager |
| S17 | P2 | Readiness probe always says ready | `api.py:135-148` | Check configuration and dependencies |

**Working correctly:** CORS uses an explicit origin list. `.env` files are ignored, and a pattern scan of the full git history found no keys. Uploads are deleted after processing.

**Deployment files that do nothing**

- `deploy.yml` sits in `deepguard-ai/.github/`. GitHub runs only workflows in the repository root, so it never executes. Its `verify-frontend` job also calls `gcloud` without authenticating.
- `deployment/terraform/` deploys a Vertex AI agent from `app.agent_runtime_app`, which does not exist. It is an unmodified starter template.
- `docker-compose.yml` and `start_all.bat` are duplicated inside `deepguard-ai/`, where their relative paths are wrong.
- The dev server runs on port 3000 (`package.json`), while the root README, `start_all.bat` and Playwright expect 5173.

**Dependency vulnerabilities:** UNVERIFIED. No scanner was run.

---

## 10. Testing status

### 10.1 What I ran

The project's test environment is a Windows virtual environment that I could not execute from here. I also chose not to trigger it another way: six tests in `TestPipelineGracefulDegrade` run the full pipeline with whatever keys are in `.env`, which would spend your API quota and append to your audit log.

Instead I ran a copy of the two offline test files in a separate sandbox, with ADK, LiteLLM and other missing packages replaced by stubs. **This is not a full test run.**

| Result | Count | Meaning |
|---|---|---|
| Passed | 44 | |
| Failed, genuine | 1 | `test_schema_analysis_valid`: the test sends `evidence`, but `schema.py:28` requires `analysis_summary` |
| Failed, caused by my stubs | 3 | Two agent-creation tests and the PDF test. Not evidence of a defect |
| Not run | 6 | The live pipeline tests |

E2E and Playwright tests: **not run**.

### 10.2 Quality of the suite

- **54 real unit tests**: 47 in `test_pipeline.py`, 7 in `test_sightengine_parser.py`. Plus 9 live API tests.
- **Many assertions cannot fail usefully.** The audit test accepts `ok`, `tampered` or `empty` (`test_pipeline.py:385`), which hid V9. The video test accepts `error` or `ok` (line 223).
- **Seven `test_*.py` files are not tests.** They are API scratch scripts with no assertions that open `D:/...` paths on import. On any other machine they break `pytest tests/`.
- **The Playwright tests cannot pass.** `@playwright/test` is not installed, port 5173 is wrong, `sample.mp4` is missing, and they read the result from a `verdict` CSS class that no component uses.

### 10.3 Missing

- Supervisor loop, convergence, evidence gate and frame aggregation: **zero tests**, although this is the core logic
- API upload handling, concurrency, oversized and mislabelled files
- Provider failures with recorded responses
- A regression test on detection quality
- Any CI

---

## 11. Proposed target architecture

A single deployable backend is right for this project. The aim is clearer boundaries, not more services.

```mermaid
flowchart TD
    API[API layer: upload, job status, report] --> JOB[Background job]
    JOB --> ING[Ingest: validate, probe, limits, safe metadata]
    ING --> BASE[Baseline evidence, always run<br/>local detector, metadata, provenance]
    BASE --> INV{Investigator agent<br/>bounded budget}
    INV -->|choose tool| T1[Dense frame or face-track scoring]
    INV -->|choose tool| T2[Region crop and re-score]
    INV -->|choose tool| T3[External detector]
    INV -->|choose tool| T4[Vision LLM description only]
    T1 & T2 & T3 & T4 --> EV[(Evidence store<br/>typed, with source and quality)]
    EV --> INV
    INV -->|stop| DEC[Calibrated decision<br/>deterministic code]
    DEC -->|conflict or low confidence| HUM[Human review]
    DEC --> REP[Report: every claim links to evidence]
    REP --> CHK[Check numbers against evidence]
```

**Design rules**

1. The probability comes from calibrated models. An LLM never produces it.
2. The agent has different *kinds* of tools, not three chatbots looking at the same pixels.
3. High confidence does not skip investigation when independent signals disagree.
4. Every tool returns the same typed record: score, quality, version, latency, error.
5. The trace is part of the product and is shown to the user.

**Folder structure**

```
/                              one repository root, no nested project folder
├── backend/
│   ├── src/deepguard/
│   │   ├── api/               routes, request and response schemas, auth
│   │   ├── core/              Evidence, Verdict, Case, decision policy
│   │   ├── media/             probing, limits, frames, metadata
│   │   ├── vision/            face detection, alignment, signal features
│   │   ├── detectors/         local/ and external/ behind one interface
│   │   ├── agents/            investigator, prompts, budget
│   │   ├── tools/             thin agent wrappers over vision/ and detectors/
│   │   ├── reporting/         JSON, Markdown, PDF, audit log
│   │   └── config.py
│   └── tests/                 unit/, integration/ (recorded responses), e2e/
├── evaluation/                manifests, runners, metrics, cached responses, results
├── frontend/
├── infra/                     Dockerfile, compose, Cloud Run
├── docs/
└── .github/workflows/
```

| Current | Action | Reason |
|---|---|---|
| `runner.py` (2,228 lines) | Split across `core/`, `agents/`, `reporting/` | Mixes orchestration, prompts, policy, video handling, formatting and logging |
| `agents/` | Merge into investigator and report writer | Router adds no decision |
| `tools/` and `preprocessing/` | Merge into `vision/` | ELA, FFT, face detection, hashing and EXIF are each implemented twice |
| `providers/` | Move to `detectors/external/` | |
| `guardrails/` | Move to `media/` and `api/`; Pydantic replaces `schema.py` | |
| `eval_dataset/`, `tests/eval/` | Move to `evaluation/` | |
| `deployment/terraform/` | Remove | Targets a different product |
| Nested `deepguard-ai/` level | Flatten, last | Fixes the CI path and duplicate root files |

`PROJECT_INVENTORY.md` covers individual files.

---

## 12. Prioritised roadmap

**P0: correctness, credibility, ability to run**

1. Declare `litellm`, install from the lock file, replace retired models (B1-B3).
2. Fix V1-V3 and enforce one typed verdict schema from LLM to UI.
3. Take the invalid ranges, corroboration gate and anomaly boxes out of the verdict and UI (V4, 5.3).
4. Remove invented statistics, seals and sample findings (section 3).

**P1: a credible working product**

5. Offline tests for the decision loop using recorded responses; CI at the repository root.
6. Evaluation harness with manifest, splits, baselines and full metrics.
7. First local detector with face detection and alignment, measured against Sightengine.
8. Proper video handling: more frames, robust aggregation, and removal of unused optical flow.
9. Safe uploads, authentication, deadlines, background jobs (S1-S8).
10. Fix V5-V11. Return and display the trace and the report.

**P2: quality and production**

11. Redesign the agent layer around the investigator, and keep it only if it beats the baselines.
12. Calibrated confidence and human review.
13. Split `runner.py`, remove dead code, flatten folders, reduce 15 READMEs to about four.
14. S9-S17, dependency scanning, observability.

**P3: optional**

15. C2PA provenance. 16. Audio and lip-sync. 17. Robustness benchmark. 18. Heatmaps from the local model.

### First five implementation tasks, in dependency order

| # | Task | Why this order | Done when |
|---|---|---|---|
| 1 | Reproducible start-up and supported models | Nothing can be tested until others can run it | A fresh clone and a Docker build both answer `/health` and analyse one image |
| 2 | Typed verdict contract, V1-V3 fixes, offline tests | Results are untrustworthy until the logic is right | Each defect has a test that failed before the fix |
| 3 | Remove invalid ranges, boxes and invented UI claims | They distort every later measurement | No number on screen lacks a source |
| 4 | Evaluation harness with baselines | You need a yardstick before adding a model | One command reproduces all metrics from cached responses |
| 5 | First local detector with face alignment | Gives the project its own AI, measured by task 4 | It has a published score beside Sightengine on held-out data |

The agent redesign comes after these five. Reworking it earlier would only rearrange calls to the same external models.

---

## 13. Limits of this audit

**UNVERIFIED**

- Values in `.env` (deliberately not opened)
- Live behaviour of every external API
- Whether any deployment exists
- The Docker build itself
- Dependency vulnerabilities
- Contents of the 165 MB `DEEPGUARD.zip`. Check it for a `.env` before sharing it

**Method**

- 135 of 139 tracked files were compared with `origin/main` and matched, ignoring line endings. The other four are empty `.gitkeep` files. I found no uncommitted edits to tracked files.
- Experiments ran on copies in an isolated sandbox. No provider was called.
- Sandbox OpenCV was 5.0.0 with the 4.11 cascade file added, so face counts and timings may differ slightly on your machine.
- Of your 10 evaluation videos, 7 were used. The three largest were not copied.
