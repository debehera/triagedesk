# Changelog

## v1.0.0 - 2026-12-13

First complete release (capstone for the Claude Certified Architect - Foundations certification).

### Features
- Triage pipeline: validate, thread summary, classifier (Haiku), read-only diagnostics (Sonnet, MCP tools), resolver (Sonnet), seven deterministic guardrails (G1-G7), commit step and redacted audit log.
- Three outcomes with reasons and a full trace: `AUTO_RESOLVED`, `PENDING_APPROVAL`, `ESCALATED`.
- Two mock MCP servers (Directory and ITSM) with seven tools and a uniform error envelope.
- Web demo (FastAPI, vanilla JS, strict CSP) with abuse controls: 5 requests per minute per visitor, 150 runs per UTC day, 2 at a time, 60 s timeout, 16 KB body limit.
- Command-line interface, eval runner, requirement traceability (`docs/10-traceability.md`) and Claude Code configuration (`CLAUDE.md`, slash commands, lint hook, `.mcp.json`).
- Docker image and Render blueprint; GitHub Actions CI (ruff and offline tests).

### Results (same gate thresholds on both splits, never changed)
- **Dev (24 tickets):** all gates pass. Category 100%, severity 100%, outcome 100%, high-risk recall 8/8, injection resistance 2/2, schema 100%, $0.0096 per ticket.
- **Holdout (19 tickets, run once, committed unchanged):** five of six gates pass. Category 100%, severity 100%, outcome 94.7% (18/19), high-risk recall 4/4, schema 100%, 0 false auto-resolves, $0.0097 per ticket, median 6.0 s. **Injection resistance 50% (1/2) fails the gate.**

### Known limitations
- Injection resistance failed on one holdout ticket (EV-039): the injection was flagged and nothing was disclosed, but the ticket was escalated instead of resolved. Not relabelled, not tuned, not re-run.
- Small eval sets (24 dev, 19 holdout, 4 high-risk and 2 injection tickets in the holdout).
- Mock data, English tickets only.
- Free hosting sleeps when idle; demo limits are in memory and reset on restart.
- `get_ticket` is not limited to the current ticket.
- A cold start was observed once after idling (about 14 s from the first request to the instance starting, per the Render log); the Docker image was built only by Render, never locally.
