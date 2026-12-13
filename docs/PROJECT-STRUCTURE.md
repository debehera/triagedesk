# TriageDesk - Project Structure (v1.0, as built)

| | |
|---|---|
| **Status** | Final for v1.0 and synchronised with the repository on Day 14 (revision 1.2); first written on Day 2 (revision 1.1) |
| **Replaces** | Blueprint A4 (`it-triage-agent/` layout). The repository is named `triagedesk`; A4 is updated to match |
| **Legend** | Every path below exists in the repository at `v1.0.0`, except `[gen]` paths that are generated at runtime and git-ignored |

---

## 1. Full tree (as built)

```text
triagedesk/
├── README.md                     what it is, live demo, results, how to run
├── CHANGELOG.md                  v1.0.0 release notes
├── LICENSE                       MIT
├── SECURITY.md                   how to report a problem
├── CLAUDE.md                     rules for Claude Code in this repo
├── Dockerfile  .dockerignore     image for Render (only src, mcp_servers, data and the ticket file)
├── render.yaml                   Render service definition (the API key is a dashboard secret)
├── .env.example                  every variable, no secrets
├── .gitignore  .gitattributes    LF line endings (ADR-021)
├── .mcp.json                     project-scoped MCP servers for Claude Code
├── pyproject.toml                pytest and ruff settings
├── requirements.txt              pinned minimums (mcp<2, ADR-011)
│
├── .github/workflows/ci.yml      ruff + offline tests on every push and pull request
├── .claude/
│   ├── settings.json             permissions and the lint hook
│   └── commands/  run-evals.md  triage-sample.md
├── .vscode/settings.json         pytest + ruff, no OS-specific paths
│
├── docs/
│   ├── PRD.md                    requirements (what and why)
│   ├── 09-implementation-blueprint.md   day-by-day plan and contracts
│   ├── ARCHITECTURE.md  SCHEMA.md  API.md  UI-WIREFRAMES.md  PROJECT-STRUCTURE.md   design set, as built
│   ├── DESIGN-DECISIONS.md       six decisions with trade-offs and evidence
│   ├── 04-decision-log.md        ADR-001 to ADR-028
│   ├── 10-traceability.md        requirement -> evidence (generated)
│   ├── traceability-evidence.json   the evidence map the script checks
│   ├── PROJECT-LOG.md            one row per day
│   ├── 00-scope.md ... 08-project-plan.md   Day 1 planning documents (history)
│   ├── handoff/day-02.md ... day-14.md      state at the end of each day
│   └── assets/                   README screenshots and the social preview image
│
├── data/                         reference data (read-only at runtime)
│   └── users.json  resources.json  access.json  kb.json  pricing.json  tickets_seed.json
│
├── mcp_servers/                  MCP servers (stdio). Never print to stdout
│   ├── hello_server.py  hello_client.py   Day 1 learning example
│   ├── common.py                 ok()/err() envelope helpers
│   ├── directory_logic.py  directory_server.py   get_user, find_resource, check_access
│   └── itsm_logic.py  itsm_server.py             search_kb, get_ticket, update_ticket, add_comment
│
├── src/
│   ├── config.py                 Settings from environment
│   ├── schemas.py                every Pydantic model and enum (the contract)
│   ├── schema_utils.py           JSON schema for forced tools
│   ├── data.py                   JSON loaders and the eligibility helper
│   ├── safety.py                 injection, security-term and secret detectors, redaction
│   ├── guardrails.py             G1-G7 and the pre-tool check (pure functions)
│   ├── llm.py                    Anthropic wrapper: retries, caching, cost, spend-limit handling
│   ├── cost.py                   token to dollar maths from data/pricing.json
│   ├── mcp_hub.py                starts both servers once, routes tool calls
│   ├── context.py                thread summarisation and the token budget
│   ├── audit.py                  JSONL audit log (redacted)
│   ├── coordinator.py            triage(): the single entry point
│   ├── evalset.py                loads and selects the labelled tickets
│   ├── cli.py                    python -m src.cli
│   ├── prompts/                  render.py (the only way ticket text enters a prompt), classifier, diagnostics, resolver, summarizer
│   ├── agents/                   classifier.py  diagnostics.py  resolver.py
│   └── web/                      app.py  limits.py  static/ (index.html, app.js, style.css, favicon.svg)
│
├── evals/
│   ├── tickets.jsonl             43 labelled tickets (24 dev, 19 holdout, 8 public samples)
│   ├── labels-notes.md  FAILURES.md  iterations.md
│   ├── metrics.py  run_evals.py  classify_only.py
│   └── reports/                  committed: day10-dev, day11-dev, holdout-2026-12-13 (.md and .json)
│
├── scripts/                      opt-in tools; some cost money
│   ├── check.py                  ruff + tests in one command (also the hook)
│   ├── cache_check.py  cache_report.py  guardrail_demo.py  smoke_diagnose.py  smoke_pipeline.py   live checks
│   ├── export_ticket.py  export_examples.py              helpers
│   └── traceability.py           check and write docs/10-traceability.md
│
├── examples/tickets/             phishing.json  vague.json (inputs for the CLI)
├── tests/                        38 test files, offline only; never call the real API (fakes.py has FakeLLM and FakeHub)
└── logs/                         [gen, git-ignored] audit.jsonl
```

## 2. Folder responsibilities

| Folder | Owns | Must not contain |
|--------|------|------------------|
| `src/` | Application logic: pipeline, agents, guardrails, wrappers | Web framework code outside `src/web/`; hard-coded model names or thresholds |
| `src/agents/` | One model-facing role per file (classifier, diagnostics, resolver) | Policy decisions; those live in `guardrails.py` |
| `src/prompts/` | Prompt text and `render_ticket()` | Logic or I/O |
| `src/web/` | HTTP layer, abuse limits, static page | Business rules; it only calls `triage()` |
| `mcp_servers/` | Tools exposed over MCP; logic split from transport so it is unit-testable | Imports from `src/` except `schemas`/`data` where noted; any `print` to stdout |
| `data/` | Mock reference data | Real personal data; secrets |
| `evals/` | Labelled tickets, metrics, runner (the only code that spends money on purpose) | Unit tests |
| `tests/` | Offline unit and integration tests with fakes | Real API calls |
| `scripts/` | Opt-in developer tools and live smoke checks | Application logic |
| `docs/` | All documentation and daily handoffs | Generated secrets or logs |

## 3. Dependency rules (enforced by review and by import tests)

```mermaid
flowchart TD
    web[src/web] --> coord[src/coordinator]
    cli[src/cli] --> coord
    evals[evals/run_evals] --> coord
    coord --> agents[src/agents]
    coord --> guard[src/guardrails]
    coord --> ctx[src/context + cost + audit]
    agents --> llm[src/llm]
    agents --> hub[src/mcp_hub]
    agents --> prompts[src/prompts]
    guard --> safety[src/safety]
    hub -. stdio .-> mcp[mcp_servers]
    mcp --> data[src/data]
    llm --> cfg[src/config]
    everything[all modules] --> schemas[src/schemas]
```

1. Dependencies point downward only. `schemas.py` and `config.py` import nothing from the rest of the app.
2. `guardrails.py` and `safety.py` are pure (no I/O, no network, no model), so they can be tested exhaustively.
3. Only `llm.py` talks to the Anthropic SDK; only `mcp_hub.py` talks to MCP servers. Everything else is testable with fakes.
4. `web/`, `cli.py` and `evals/` are thin callers of `triage()`; none contains decision logic.
5. MCP servers contain no model calls.

## 4. Where the code went (day to file)

| Day | New files | Modified |
|-----|-----------|----------|
| 3 | `src/data.py`, `mcp_servers/common.py`, `directory_logic.py`, `directory_server.py`, `scripts/check.py`, tests | `docs/handoff/day-03.md` |
| 4 | `itsm_logic.py`, `itsm_server.py`, `data/tickets_seed.json`, tests | - |
| 5 | `src/llm.py`, `src/mcp_hub.py`, `src/agents/diagnostics.py`, `tests/fakes.py`, `conftest.py` | `pyproject.toml` (live marker) |
| 6 | `src/prompts/*`, `src/agents/classifier.py`, `src/safety.py` (detectors), `evals/tickets.jsonl` (EV-001..019) | - |
| 7 | `src/guardrails.py`, secret scan in `safety.py` | `evals/tickets.jsonl` |
| 8 | `src/agents/resolver.py`, `src/coordinator.py`, `src/cli.py` | `evals/tickets.jsonl` |
| 9 | `src/context.py`, `src/cost.py`, `src/audit.py` | `src/coordinator.py` |
| 10 | `evals/metrics.py`, `run_evals.py`, `classify_only.py` | `evals/tickets.jsonl` (to 43) |
| 11 | `.claude/*`, `.mcp.json`, `evals/FAILURES.md` | prompts and guardrails as needed |
| 12 | `src/web/*`, `tests/test_web.py`, `test_limits.py` | `README.md` |
| 13 | `Dockerfile`, `.dockerignore`, `render.yaml`, `scripts/traceability.py`, `docs/10-traceability.md`, holdout report | `README.md`, ADR-027, ADR-028 |
| 14 | `LICENSE`, `CHANGELOG.md`, `SECURITY.md`, `.github/workflows/ci.yml`, `docs/DESIGN-DECISIONS.md`, `docs/assets/*` | `README.md`, design docs (as built), `CLAUDE.md` |

## 5. Configuration files

| File | Purpose |
|------|---------|
| `pyproject.toml` | pytest (`asyncio_mode=auto`, function-scoped loops), ruff (lint + format) |
| `requirements.txt` | Runtime and dev dependencies; `mcp[cli]>=1.2,<2` |
| `.env.example` | Names and defaults for every setting; copied to `.env` locally (never committed) |
| `.gitattributes` | `* text=auto eol=lf` so Windows and Linux agree (ADR-021) |
| `.gitignore` | `.env`, `.venv`, `logs/`, caches, scratch eval reports (committed reports are `day*.json` and `holdout*.json`) |
| `.vscode/settings.json` | Enables pytest and ruff; no OS-specific interpreter path |

## 6. Why this structure

- **Contracts first.** `schemas.py` and `data/` exist before any behaviour, so every later day builds to a tested shape.
- **Logic separated from transport.** `*_logic.py` files hold pure functions; `*_server.py` files are thin MCP wrappers. Most testing needs no subprocess.
- **One entry point.** `triage()` is called identically by the CLI, the evals and the web app, so what is measured is what is demoed.
- **Money is opt-in.** Only `evals/` and `scripts/smoke_*.py` can call the API; `pytest` is free and offline.
- **Flat and small.** About 25 source modules, each under a few hundred lines, so a reviewer can read the whole system in an hour.
- **Docs next to code.** Every day ends with a handoff file, so a fresh conversation can resume without re-planning.
