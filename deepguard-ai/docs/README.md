# Documentation Index

The `docs/` folder contains architectural documentation and developer references for DeepGuard AI.

## Contents

| Document | Description |
|----------|-------------|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Full system architecture — request flow, fallback chains, agent design, forensic tools, guardrails, env vars |
| [`COMMANDS.md`](COMMANDS.md) | Command reference — backend, frontend, tests, eval, Docker, deployment, Git workflow |
| [`INVESTIGATION_TRACE.md`](INVESTIGATION_TRACE.md) | Records, trace format and replay contract of the new investigation system (step A1) |
| [`CASE_STORAGE.md`](CASE_STORAGE.md) | Intake, case folders, evidence and deletion in the new system (step A2) |
| [`TOOL_RUNNER.md`](TOOL_RUNNER.md) | How a tool runs in its own process, its limits, and what this does not protect against (step A2) |
| [`TOOL_REGISTRY.md`](TOOL_REGISTRY.md) | Tool manifests, approval, fingerprints and the gate (step A3) |
| [`FORENSIC_TOOLS.md`](FORENSIC_TOOLS.md) | The six forensic tools, what they cannot show, and how to read their evidence (step A4) |
| [`CLAIM_POLICY.md`](CLAIM_POLICY.md) | What evidence may support, how proposals are checked, and the report (step A5) |
| [`INVESTIGATION_LOOP.md`](INVESTIGATION_LOOP.md) | The loop, its deterministic planner, limits, failures and recovery (step A6) |
| [`SERVICE.md`](SERVICE.md) | Queue, limits, cancelling, recovery and deletion of investigations (step A7.1) |
| [`API.md`](API.md) | The investigation API: endpoints, who may use it, errors (step A7.2) |
| [`LOGGING.md`](LOGGING.md) | Operational logs: what they hold, what they never hold, limits and failures (step A7.3) |
| [`tool_reports/`](tool_reports/README.md) | Measured hits, misses and false alarms of each tool |

## Quick Links

- **Root README**: [`../README.md`](../README.md) — project overview, features, installation, deployment
- **Known Limitations**: [`../KNOWN_LIMITATIONS.md`](../KNOWN_LIMITATIONS.md) — honest documentation of trade-offs
- **Backend README**: [`../backend/README.md`](../backend/README.md) — backend package layout and setup
- **Frontend README**: [`../frontend/README.md`](../frontend/README.md) — frontend setup and component overview
- **Deployment Guide**: [`../deployment/README.md`](../deployment/README.md) — Cloud Run + Vercel deployment
- **Eval Results**: [`../eval_dataset/results.md`](../eval_dataset/results.md) — current evaluation metrics

## Notes

- These docs are **beginner-friendly** — technical terms are explained on first mention.
- Architecture diagrams use **Mermaid** for GitHub rendering.
- All commands in COMMANDS.md are verified against the actual repository.
