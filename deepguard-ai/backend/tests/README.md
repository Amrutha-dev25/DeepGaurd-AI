# Backend tests

```
tests/
├── conftest.py            Blanks API keys, isolates the audit log, shared fixtures
├── unit/
│   ├── test_components.py            Tools, guardrails, agents, reports, settings
│   ├── test_config_and_providers.py  Keys, modes, model names
│   ├── test_sightengine_parser.py    Sightengine reply formats
│   ├── test_json_output.py           Reading JSON from model replies
│   ├── test_investigation_state.py   Records, and which steps a case may take
│   ├── test_investigation_trace.py   Trace format, integrity, replay
│   ├── investigation_cases.py        A scripted case for both (no model or tool runs)
│   ├── test_claim_policy.py          Statuses, strength, readings of tool values, checks
│   ├── test_validator.py             Forged evidence, lowered findings, the four results
│   ├── test_case_report.py           Citations, hostile text, wording
│   ├── test_evidence_records.py      Every required field, exact links, replay, tampering
│   ├── test_rules_investigator.py    How claims and facts become objectives
│   ├── test_claim_conflicts.py       Which claims cannot both be true, and above all which can
│   ├── claim_cases.py                Scripted cases for these four (no model or tool runs)
│   ├── runner_tools.py               Small tools that misbehave on purpose, for the runner tests
│   ├── test_file_parts.py            Reading file parts, also damaged ones
│   ├── test_tool_measurement.py      The measuring script in evaluation/tools/
│   ├── test_tool_registry.py         Manifests, fingerprints, registry, approval command
│   ├── data/                         Saved trace in format version 1. Never regenerate it
│   ├── test_logs.py                  Form of a log line, rotation, full disks, frozen outputs
│   └── test_architecture.py          Imports, layers, cycles, routes, file locations
├── media_samples.py                  Generated pictures, videos and file parts with known content
├── forensic_tool_helpers.py          Runs one built-in tool and checks it against its manifest
├── contract/                         Every tool must pass test_tool_contract.py
│   ├── sample_tools/                 TEST ONLY: a harmless tool. It is never approved
│   └── workspace.py                  Disposable copy of the code, to tamper with
├── integration/
│   ├── test_pipeline.py              Whole pipeline without keys
│   ├── test_verdict.py               Verdict regression tests
│   ├── test_consent.py               Nothing leaves without consent: services, fallbacks, redirects, parallel uploads
│   ├── external_stub.py              Stands in for the internet there. The real provider libraries run
│   ├── test_failures_and_startup.py  Failing providers, startup, API
│   ├── test_tool_runner.py           Isolated tool processes: limits, failures, blocked access
│   ├── test_forensic_tools_images.py Known edits and false alarms, image tools
│   ├── test_forensic_tools_video.py  The same for video tools
│   ├── test_tool_health.py           All six through approval, gate and evidence; health check
│   ├── test_tool_gate.py             Unapproved, changed or misused tools never run
│   ├── test_claims_with_real_tools.py  From a real file to a report; only the investigator is scripted
│   ├── test_loop.py                  The loop: modes, reactions, hostile planners, limits, crashes at every event
│   ├── loop_cases.py                 Scripted planners and tool results for it. A simulation, no AI
│   ├── test_investigation_cases.py   Intake, case storage, recorded and interrupted tool runs
│   ├── test_investigation_api.py     Who may use the new API, errors, restarts, nothing private
│   ├── test_log_leaks.py             Plants secrets everywhere and searches every output for them
│   ├── test_no_user_data.py          Tests never touch the developer's own logs and cases
│   └── e2e/                          Starts a local server and uploads files
├── live/                  Never collected by pytest: needs keys or a running server
│   ├── eval/              run_evaluation.py and helpers
│   └── manual/            Old API experiments with fixed D:/ paths
├── test_diag.png          Fixtures. They stay here because scripts in live/manual/
└── test_video.mp4         and frontend/_browser_test.mjs use these exact paths
```

## Running

```bash
# From backend/ or deepguard-ai/
uv run pytest

# From backend/
uv run pytest tests/unit
uv run pytest tests/integration/test_verdict.py
```

Tests run offline. To let the `e2e/` tests use the keys in `.env`, set `RUN_LIVE_TESTS=1` and name the services that may receive the generated test files, for example `LIVE_TEST_SERVICES=sightengine,groq`. That spends API quota. Passing offline tests say nothing about detection accuracy.

## Evaluation

Needs a running backend. A real run uses paid API calls.

```bash
uv run python tests/live/eval/run_evaluation.py --dry-run
uv run python tests/live/eval/run_evaluation.py --url http://localhost:8000
```

See [`eval_dataset/README.md`](../../eval_dataset/README.md).

## Naming parametrized cases

Give large or binary parameters a short name: `pytest.param(data, id="cut off")`. Without one, pytest puts the whole value into the test name, which fails on Windows. `conftest.py` stops the run if a name has more than 250 characters.

## Patching in tests

Patch a name where it is used, not where it is defined. For example, the supervisor loop calls `app.investigator.analysis.run_agent_safe`.
