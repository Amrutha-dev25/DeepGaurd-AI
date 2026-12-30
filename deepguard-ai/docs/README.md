# Documentation Index

The `docs/` folder contains architectural documentation and developer references for DeepGuard AI.

## Contents

| Document | Description |
|----------|-------------|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Full system architecture — request flow, fallback chains, agent design, forensic tools, guardrails, env vars |
| [`COMMANDS.md`](COMMANDS.md) | Command reference — backend, frontend, tests, eval, Docker, deployment, Git workflow |
| [`INVESTIGATION_TRACE.md`](INVESTIGATION_TRACE.md) | Records, trace format and replay contract of the new investigation system (step A1) |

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
