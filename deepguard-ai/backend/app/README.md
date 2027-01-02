# `app/`: backend package

```
app/
├── __init__.py          Empty on purpose: importing settings does not start the server
├── api/                 HTTP only
│   ├── main.py          FastAPI app, logging, CORS, rate limiting
│   ├── request_log.py   One log line for each request, without its address
│   ├── routes.py        Health routes and POST /api/analyze
│   ├── uploads.py       Upload folder, type detection, integrity check
│   ├── responses.py     Shapes the public JSON response
│   ├── investigations.py  /api/v1/investigations, and starting its service
│   └── local_only.py    Lets only this computer and the app's own pages use it
├── core/                Imports nothing else from app
│   ├── config.py        All settings, read from deepguard-ai/.env
│   ├── logs.py          The only way out for log lines: named events and fields, never text
│   └── verdict.py       The only place opinions become a verdict
├── media/               Uploads: checks, frames, metadata, hashes
│   ├── validation.py    Extension, size, magic bytes, zip bomb, integrity
│   ├── file_parts.py    Reads JPEG, PNG, WebP, EXIF and MP4 parts in Python, for the new tools
│   ├── probe.py         Checks an uploaded file for intake, in an isolated process
│   ├── injection.py     Suspicious text check and redaction
│   ├── frames.py        Video frames
│   ├── exif.py          EXIF metadata
│   └── hashing.py       SHA-256 and perceptual hash
├── forensics/           Measurements only, no judgement
│   ├── ela.py, fft.py, noise.py, jpeg.py, clone.py, temporal.py, faces.py
│   ├── collector.py     Runs them all: collect_forensic_context()
│   ├── image_pipeline.py, video_pipeline.py
│   ├── trace_output.py  Empty since A7.3
│   └── confidence_fusion.py   Not used; kept for reference
├── detectors/           Services that score media
│   ├── sightengine.py   Sightengine client and thresholds
│   └── video_frames.py  Combines the scores of several frames
├── llm/                 Language model access
│   ├── provider_factory.py   Builds models, reports availability
│   ├── agent_runner.py  One isolated, time-limited agent call
│   ├── json_output.py   Finds JSON in a reply
│   └── schema.py, moderation.py   Output checks; used only by tests
├── investigator/        Runs the case
│   ├── pipeline.py      run_pipeline(): the whole request
│   ├── routing.py, router_agent.py       Router stage
│   ├── analysis.py, analysis_agent.py    Detector and supervisor loop
│   ├── supervisor_agent.py               Decides when to stop
│   ├── evidence.py      Evidence table helpers
│   ├── prompts.py       Prompt text
│   └── agent_set.py     Creates the agents
├── investigation/       New system, steps A1, A2, A5 and A6. Not used by any route yet
│   ├── models.py        Typed records of a case
│   ├── events.py        Trace events, and who may write each one
│   ├── transitions.py   apply_event(): the only way state changes
│   ├── trace.py         Recorder, integrity check, replay
│   ├── storage.py       CaseStore: private case folders, reopening, deleting
│   ├── intake.py        open_case(): checks a file and binds it to a new case
│   ├── execution.py     execute_requested(): gate, run, record the outcome
│   ├── loop.py          investigate(): asks the investigator, checks, carries out, records
│   ├── limits.py        What a case may use, and what is left
│   ├── investigators/   base.py: the interface. rules.py: the deterministic planner.
│   │                    claims.py: which claims cannot both be true. No model yet
│   ├── embedded.py      What a file says about its own camera. Never proof
│   ├── policy.py        What evidence may support. Fixed rules
│   ├── validator.py     conclude(): checks evidence and findings, can only lower them
│   └── report.py        build_report(): the report of a completed case, from its trace
├── tools/               New system, steps A2 to A4
│   ├── manifest.py      Strict form of a tool's manifest.json
│   ├── fingerprint.py   Finds and hashes all project code that a tool runs
│   ├── registry.py      Which tools are approved and unchanged
│   ├── gate.py          Decides on each requested tool call
│   ├── approve.py       Command for the developer. The app never imports it
│   ├── tools.lock       Approved versions and fingerprints. Only the developer changes it
│   ├── health.py        Runs each approved tool once on a small sample
│   ├── builtin/         The six forensic tools: one folder each, with code and manifest
│   ├── contract.py      What a tool is, receives and may return
│   ├── runner.py        run_isolated(): starts, limits and stops the process
│   ├── worker.py        Runs inside that process: guard, Linux limits, the tool itself
│   └── windows_job.py   Windows limits
└── reporting/           Output
    ├── report_agent.py, report_runner.py, search.py   Report text
    ├── report_service.py, pdf_service.py              JSON, Markdown, PDF
    ├── result.py        Final result and audit entry
    └── audit_service.py Hash-chained audit log
```

`uploads/` is created at runtime and holds a file only while it is being analysed.

## Request flow

```
POST /api/analyze
  api/routes.py               check name, size, type and integrity
  core/consent.py             which external services this upload allows
  investigator/pipeline.py    run the case
    media, forensics          validate, measure, hash
    investigator/routing.py   router agent (its answer does not change the route)
    investigator/analysis.py  Sightengine; below 0.80, up to 3 supervisor rounds
    core/verdict.py           decide the verdict in code
    reporting/                report text, JSON, PDF, audit entry
  api/responses.py            build the response
```

## Import rules

`tests/unit/test_architecture.py` enforces these, and that there are no circular imports.

| Package | May import from |
|---|---|
| `core` | nothing |
| `tools` | nothing. Only the built-in tools may use `media/file_parts.py` |
| `media`, `detectors`, `llm` | `core` |
| `forensics` | `core`, `media` |
| `investigation` | `core`, `media`, `tools`. Its trace files (`models`, `events`, `transitions`, `trace`): nothing |
| `reporting` | `core`, `llm` |
| `investigator` | everything except `api` |
| `api` | `core`, `media`, `llm`, `investigator` |

## Where to add things

| To add | Do this |
|---|---|
| A measurement | New file in `forensics/`, then call it in `collector.py` |
| A detector | New file in `detectors/`, then use it in `investigator/analysis.py` |
| A language model provider | `llm/provider_factory.py` and `core/config.py` |
| An upload check | `media/validation.py` |
| A route | `api/routes.py` |
| A trace event | `investigation/`. Read `docs/INVESTIGATION_TRACE.md` first |
| A tool for the new system | New folder in `tools/builtin/`, then your approval. See `docs/TOOL_REGISTRY.md` |

## Things to know

- **`investigator/` and `investigation/` are different.** The first is the current pipeline. The second is the new system and has no agent yet, and its tools work only after your approval.
- **Sightengine is the only real detector.** Language models give opinions, and the measurements in `forensics/` have no validated normal range.
- **`forensics/ela.py` and `fft.py` are not copies of the versions in `image_pipeline.py`.** The first set measures the full-size image; the second makes 384-pixel diagnostic pictures. Their numbers differ.
