# Proposed Architecture

**Status, 29 December 2026:** Phase 2 (backend moves) is done, and so are step 3.1 (frontend) and the fixes in Phase 1 except step 1.3. The investigator, local detector and the rest of Phase 3 are not built. Each remaining phase needs your approval.

## 1. Recommendation

Keep one backend and one frontend. Do not add services or agents. Make three changes:

1. **Put every detector behind one interface**, so a local model and Sightengine are interchangeable.
2. **Turn the supervisor into one bounded investigator** that chooses between different kinds of evidence.
3. **Let tested code produce the verdict.** The language model picks the next step and explains the result; it never sets the probability.

## 2. Folder structure

```
/                              repository root
├── backend/
│   ├── app/                   name kept, so most imports survive
│   │   ├── api/               routes, request and response schemas
│   │   ├── core/              config, Evidence, Verdict, decision policy
│   │   ├── media/             upload checks, limits, frames, metadata, hashing
│   │   ├── forensics/         ELA, FFT, noise, JPEG, clone, temporal, faces
│   │   ├── detectors/         base.py, sightengine.py, later local/
│   │   ├── investigator/      agent loop, budget, tool wrappers, prompts
│   │   ├── llm/               provider factory
│   │   └── reporting/         report, PDF, audit log
│   └── tests/                 unit/, integration/, live/
├── evaluation/                dataset manifest, runner, results
├── frontend/src/              pages/, components/, api/, types/
├── infra/                     Docker, compose, Cloud Run
├── docs/
└── .github/workflows/
```

This differs from the sketch in `AUDIT_REPORT.md` section 11 in one way: it keeps the package name `app` instead of `deepguard`. Renaming would change every import for little benefit.

## 3. Responsibilities

| Folder | Does | Must not |
|---|---|---|
| `api/` | HTTP, validation, limits | Contain analysis logic |
| `core/` | Types and the decision policy | Call networks or models |
| `media/` | Turn an upload into safe frames and metadata | Judge authenticity |
| `forensics/` | Return measurements with quality notes | Label anything "abnormal" without validation |
| `detectors/` | Return a score, version and quality | Know about agents |
| `investigator/` | Choose the next check within a budget | Set the final probability |
| `llm/` | Build models, report availability | Hold prompts |
| `reporting/` | Present evidence | Add new claims |

## 4. Bounded investigator

```mermaid
flowchart TD
    B[Baseline, always run: detector, metadata, measurements] --> Q{Is something unresolved<br/>and is budget left?}
    Q -->|no| P[Decision policy in code]
    Q -->|yes| A[Agent picks ONE listed tool and states why]
    A --> C{Valid tool, not already run?}
    C -->|no| P
    C -->|yes| T[Run tool with a timeout]
    T --> E[(Evidence list)]
    E --> Q
    P --> V[real, fake or inconclusive]
    V --> R[Report cites evidence IDs]
```

**Limits, enforced in code**

| Limit | Starting value |
|---|---|
| Tool calls per case | 4 |
| Time per tool | 30 s |
| Time per case | 90 s |
| Paid API calls per case | 2 |
| Same tool with the same input | Once |

These are starting points to tune, not measured optimums.

**Tools:** score more frames; crop a face and score again; run another detector; check metadata and compression history; ask a vision model to *describe* a region.

**Evidence record** returned by every tool:

```python
class Evidence(BaseModel):
    id: str
    source: str            # "sightengine", "local_detector", "metadata"
    kind: Literal["detector", "measurement", "metadata", "description"]
    score: float | None    # detectors only: 0 real, 1 fake
    quality: Literal["good", "limited", "failed"]
    detail: str
    version: str
    latency_ms: int
```

**Without a language model**, a fixed order of tools runs instead. **Without a detector**, the verdict is `inconclusive`, as it is today.

This would be a limited tool-choosing agent, and should be described that way.

## 5. Integration flow

```mermaid
flowchart LR
    UI[Frontend] -->|upload| API[api]
    API -->|case ID| UI
    API --> JOB[Background task]
    JOB --> M[media] --> D[detectors] & F[forensics]
    D & F --> I[investigator] --> C[core policy] --> R[reporting]
    UI -->|poll status| API
    R --> API
```

Background tasks change the API contract, because the upload would return a case ID instead of a result. They are therefore a late, separate step.

## 6. Migration plan

Each step is one commit, with all tests passing before and after. Moves use `git mv`, with a one-line re-export left at the old path until the phase ends.

### Phase 1: correct behaviour before moving anything

| Order | Change | API change | Tests | Risk |
|---|---|---|---|---|
| 1.1 | Fix V1, V2, V5, V8 and V10 | None intended; some verdicts will change because they were wrong | One failing test per defect first | Medium |
| 1.2 | Remove the invalid forensic ranges from the verdict path (V4) | `anomaly_regions` may be empty | Gate tests | Medium |
| 1.3 | Add `Evidence` and `Verdict` types | None | Schema tests | Low |

### Phase 2: backend moves (done)

The result differs from the table in four places. `verdict.py` is the policy module, so `core/policy.py` was not needed. The supervisor loop is in `investigator/analysis.py`. `provider_factory.py` kept its name. Only the helpers proven identical were merged: the ELA, FFT, EXIF and face functions give different results, so they stay separate.

| Order | Current location | Destination | Reason | Import changes | API change | Test changes | Risk |
|---|---|---|---|---|---|---|---|
| 2.1 | `app/__init__.py` content | Empty file | Stops every import loading the server | Uvicorn already uses `app.api:app` | None | None expected | Low |
| 2.2 | `app/config.py` | `core/config.py` | Shared by every layer | 12 modules, tests | None | Import paths | Low |
| 2.3 | `agents/provider_factory.py` | `llm/factory.py` | Not an agent | 4 agents, `api`, `runner` | None | `test_foundation.py` | Low |
| 2.4 | `providers/sightengine.py` | `detectors/sightengine.py` | Common detector interface | `runner` | None | Parser tests | Low |
| 2.5 | `services/*` | `reporting/` | Clear name | `runner` | None | Audit fixtures | Low |
| 2.6 | `guardrails/validation.py`, `injection.py` | `media/`, `api/` | Belong beside uploads | `api`, `runner` | None | `test_pipeline.py` | Low |
| 2.7 | `tools/*` and `preprocessing/*` | `forensics/`, `media/` | Removes six duplicated functions | `runner`, `router_agent` | None | Compare outputs on fixed images | Medium |
| 2.8 | `runner.py` policy and gate | `core/policy.py` | Testable without networks | `runner` | None | New unit tests | **High** |
| 2.9 | `runner.py` supervisor loop | `investigator/loop.py` | Base for the investigator | `runner` | None | Loop tests | **High** |
| 2.10 | `api.py` | `api/` package | Separate routes and schemas | Keep `app.api:app` working | None | Route tests | Medium |

### Phase 3: the rest

| Order | Current location | Destination | Risk |
|---|---|---|---|
| 3.1 (done) | Pages inside `frontend/src/App.tsx` | `frontend/src/pages/` and `features/` | Medium |
| 3.2 | `backend/tests/eval/`, `eval_dataset/` | `evaluation/` | Low; update script paths |
| 3.3 | `deepguard-ai/*` | Repository root | **High**: affects `.env`, Docker, CI, the nested `.git` and every documented command. Do this last |

### Decide before Phase 3; remove only with approval

`DEEPGUARD/`, `DEEPGUARD.zip`, the nested `.git`, `deployment/terraform/`, the seven scratch scripts, the duplicate `docker-compose.yml` and `start_all.bat`, `guardrails/schema.py`, `guardrails/moderation.py` and `tools/security.py`.

## 7. Risks

| Risk | Reduction |
|---|---|
| Splitting `runner.py` changes verdicts | Phase 1 tests first; compare saved results before and after each move |
| Losing history or work in the nested repository | Back it up and compare its commits before touching it |
| A local detector performs poorly on new kinds of fakes | Test on held-out sources; allow `inconclusive`; publish the result either way |
| Language models are withdrawn again | Settings only, startup warnings, and fixed-order operation without one |
| The investigator adds cost but no accuracy | Compare against running the baseline alone. Keep it only if it helps |
| Twenty files are too few to measure anything | Build the evaluation set before choosing a model |
