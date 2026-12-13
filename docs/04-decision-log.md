# 04 - Decision Log (ADRs)

Each entry records a decision, the alternatives considered, and the trade-off. The CCAR-F exam is about trade-off decisions, so this file is the most important document for a reviewer. Add an entry whenever scope, architecture or tooling changes.

Format: **Context -> Options -> Decision -> Consequences**. Status: Proposed / Accepted / Superseded.

---

## ADR-001 - Python 3.11+ with Pydantic v2
- **Status:** Accepted (Day 1)
- **Context:** Python is the target language; structured outputs need strong validation.
- **Options:** dataclasses + manual validation; Pydantic v2.
- **Decision:** Pydantic v2 for all schemas.
- **Consequences:** Free JSON-schema generation for tool definitions; validation errors can be fed back to the model for retries. Adds one dependency.

## ADR-002 - Hand-written agent loop on the Anthropic SDK for the coordinator
- **Status:** Accepted (Day 1), revisit Day 9
- **Context:** The exam stresses understanding the agentic loop (call, inspect `stop_reason`, run tools, append results, repeat). A framework hides this.
- **Options:** (a) Claude Agent SDK for everything; (b) plain `anthropic` SDK with an explicit loop; (c) a third-party agent framework.
- **Decision:** (b) for the coordinator and diagnostics loop, so control flow, limits and guardrail hooks are explicit and testable.
- **Consequences:** More code to write and test, full control over limits and hooks. Agent SDK remains an option for a stretch comparison (document the difference in the README if tried).

## ADR-003 - MCP servers over stdio, built with the Python MCP SDK
- **Status:** Accepted (Day 1)
- **Context:** Tools should be reusable and discoverable by both this app and Claude Code. Author is new to MCP.
- **Options:** Plain Python functions as tools; MCP over stdio; MCP over HTTP.
- **Decision:** MCP over stdio using the SDK's high-level server API. Start with a hello-world server (Day 1-2) before real ones.
- **Consequences:** Real MCP learning and portfolio value; slightly more setup than plain functions. HTTP transport is out of scope (no remote deployment).

## ADR-004 - Policy enforced in code, not only in prompts
- **Status:** Accepted (Day 1)
- **Context:** Ticket text is untrusted and a model can be persuaded; some rules (security incidents, privileged access) must never be broken.
- **Options:** Prompt-only rules; code-only rules; both.
- **Decision:** Rules live in `guardrails.py` and are applied after the model proposes an outcome. Prompts describe the policy for helpfulness, but code is authoritative. Guardrails can only downgrade (more cautious), never upgrade an outcome.
- **Consequences:** Deterministic, unit-testable policy; the model sometimes does work that is later overridden, an acceptable cost.

## ADR-005 - Structured output via forced tool call plus Pydantic validation
- **Status:** Accepted (Day 1)
- **Context:** Classification must be machine-readable and reliable.
- **Options:** Ask for JSON in free text and parse; forced tool call with an input schema; rely only on prompt wording.
- **Decision:** Define a `submit_classification` tool whose input schema comes from the Pydantic model, force it with tool choice, then validate with Pydantic. On validation error, retry with the error text (max 2).
- **Consequences:** Much higher schema compliance than free-text JSON. Schema validity does not guarantee semantic correctness (a valid but wrong category is still possible), which is why evals exist.

## ADR-006 - Separate subagents with isolated context instead of one big agent
- **Status:** Accepted (Day 1)
- **Context:** One agent holding everything grows its context quickly and is hard to test.
- **Options:** Single agent with all tools; coordinator plus narrow subagents.
- **Decision:** Coordinator plus three subagents (classifier, diagnostics, resolver). Subagents receive only the information they need; the coordinator passes explicit structured handoffs, not raw transcripts.
- **Consequences:** Smaller prompts, individually testable, cheaper models possible for easy steps. Cost: more API calls and more handoff code. Subagents do not share memory automatically, so every fact needed downstream must be passed explicitly.

## ADR-007 - Mock data in local JSON files
- **Status:** Accepted (Day 1)
- **Context:** Real ITSM/directory integration is out of scope.
- **Options:** JSON files; SQLite; real sandbox of an ITSM product.
- **Decision:** JSON files under `data/`, loaded by the MCP servers.
- **Consequences:** Easy to inspect and diff; no migrations. Concurrency and persistence are simplistic, which is fine for a demo.

## ADR-008 - Append-only JSONL audit log
- **Status:** Accepted (Day 1)
- **Context:** Need traceability of every decision and cost.
- **Options:** Plain logging; JSONL file; database.
- **Decision:** One JSON line per ticket in `logs/audit.jsonl`, with PII redaction.
- **Consequences:** Trivial to parse for the eval report and for the README metrics.

## ADR-009 - Models configured per role through environment variables
- **Status:** Accepted (Day 1)
- **Context:** Cost and quality differ by step; model names change over time.
- **Options:** Single hard-coded model; per-role env configuration.
- **Decision:** `MODEL_CLASSIFIER`, `MODEL_DIAGNOSTICS`, `MODEL_RESOLVER`, each with a default in `.env.example`.
- **Consequences:** Easy cost/quality experiments and a configuration comparison in evals. Must record the models used in every eval report.

## ADR-010 - Offline unit tests with a mocked model client; evals call the API
- **Status:** Accepted (Day 1)
- **Context:** Tests must be fast, free and deterministic; model quality must still be measured.
- **Decision:** `pytest` suite uses a fake client for the loop, guardrails and schemas. The eval runner is the only component that calls the real API.
- **Consequences:** CI-friendly unit tests; evals are run deliberately and their reports are committed.

## ADR-011 - Pin the MCP Python SDK to 1.x (`mcp<2`)
- **Status:** Accepted (Day 1)
- **Context:** On Day 1 a fresh install pulled mcp 2.x, which renamed `FastMCP` to `MCPServer` and changed other APIs; the hello-world server failed to import.
- **Options:** Pin `mcp<2` and keep the documented 1.x API; migrate to 2.x now.
- **Decision:** Pin `mcp[cli]>=1.2,<2`. Revisit migration after v1.0 of the capstone if time allows.
- **Consequences:** Stable, tested learning path; some newer SDK features unavailable. Migration guide: py.sdk.modelcontextprotocol.io/v2/migration.

---

## ADR-012 - FastAPI backend plus one static page, no front-end build
- **Status:** Accepted (Day 2)
- **Context:** A hosted demo with a trace view is in scope (PRD FR-80..FR-91); the interesting engineering is the agent.
- **Options:** React/Vite; Streamlit/Gradio; FastAPI + static HTML/JS.
- **Decision:** FastAPI serving one static page; DOM built with `textContent` only; CSP `default-src 'self'`.
- **Consequences:** No JS toolchain and a small attack surface; plain DOM code and less visual polish.

## ADR-013 - Directory server gets a third tool, `find_resource`
- **Status:** Accepted (Day 2)
- **Context:** Tickets say "the finance share", not `r-05`.
- **Options:** Let the model guess ids; add alias matching to `check_access`; separate lookup tool.
- **Decision:** Separate `find_resource` tool returning up to 3 candidates with sensitivity.
- **Consequences:** Name resolution is deterministic and testable; one more tool description to get right.

## ADR-014 - Diagnostics uses read-only tools only
- **Status:** Accepted (Day 2)
- **Context:** Ticket text is untrusted and could try to trigger writes.
- **Options:** Give all tools to the model; give read tools only and let the coordinator write.
- **Decision:** `update_ticket` and `add_comment` are called only by the coordinator's commit step; the model never sees them.
- **Consequences:** Least privilege; slightly more coordinator code.

## ADR-015 - Facts bundle assembled by code
- **Status:** Accepted (Day 2)
- **Context:** A model summarising tool output could misreport it.
- **Decision:** Code builds `Facts` from recorded tool results; the model only reads it.
- **Consequences:** Guardrails and audit rely on facts that cannot be hallucinated.

## ADR-016 - Narrow `LLMClient` interface with real and fake implementations
- **Status:** Accepted (Day 2)
- **Context:** Offline, deterministic tests; one place for retries, usage and cost.
- **Decision:** `LLMClient.create(...) -> LLMResponse` implemented by `AnthropicLLM` and `FakeLLM`.
- **Consequences:** Unit tests never call the API; a thin abstraction to maintain.

## ADR-017 - One MCP hub per process, started at startup
- **Status:** Accepted (Day 2)
- **Context:** Starting stdio servers per request adds about a second and leaks processes.
- **Decision:** `McpHub` starts both servers once (CLI run, eval run, web lifespan); tool names unique across servers.
- **Consequences:** Faster requests; lifecycle must be handled carefully in tests and on shutdown.

## ADR-018 - Render (Docker), in-memory limits, single instance
- **Status:** Accepted (Day 2)
- **Context:** Free hosting that can run child processes; public demo needs abuse control.
- **Options:** Serverless (cannot hold stdio children); Railway; Hugging Face Spaces; Render.
- **Decision:** Render free web service from a Dockerfile, one Uvicorn worker, in-memory per-IP rate limit and daily cap, plus a Console spend limit.
- **Consequences:** Limits reset on restart and do not scale horizontally; acceptable for a demo. The service sleeps when idle.

## ADR-019 - CR-1: G4 access clause fires only when `facts.access is None`
- **Status:** Accepted (Day 2, approved by the builder)
- **Context:** Blueprint B9 rule G4 escalated an AUTO access request unless access was standard and eligible. With G2 also firing, a restricted or ineligible request wrongly proposed as AUTO ended ESCALATED, contradicting PRD US-2 (PENDING_APPROVAL regardless of model opinion). Reproduced by running the rules as written.
- **Options:** Leave as is and change the tests and PRD; remove the access clause; narrow it.
- **Decision:** Narrow it: G4 fires for access requests only when `check_access` produced no result. G2 alone handles restricted, privileged and ineligible access.
- **Consequences:** US-2 holds even if the model proposes AUTO; a missing `check_access` result still escalates. Day 7 and Day 8 tests updated.

## ADR-020 - CR-2: code-side `security_terms` flag extends G1
- **Status:** Accepted (Day 2, approved by the builder)
- **Context:** G1 depended only on the model labelling a ticket `security_incident` or P1. A mislabelled security ticket with a KB match (EV-033 pattern) could be auto-resolved.
- **Options:** Rely on prompt quality; add a second model check; add a deterministic keyword detector.
- **Decision:** `detect_security_terms` sets `RiskFlag.SECURITY_TERMS` in code; G1 also fires on it (PRD FR-15).
- **Consequences:** Defence in depth with no model cost. False positives only escalate (safe); false negatives are tracked through the eval set.

## ADR-021 - LF line endings and a Windows-first developer environment
- **Status:** Accepted (Day 2)
- **Context:** The builder uses Windows, VS Code and PowerShell; the deploy target is Linux.
- **Decision:** `.gitattributes` with `* text=auto eol=lf`; no OS-specific paths in committed config; PowerShell equivalents documented in Blueprint Appendix I.
- **Consequences:** No CRLF diffs; some blueprint commands need translating.


## ADR-022 - The resolver uses `tool_choice: auto` (found in the Day 8 live run)
- **Status:** Accepted
- **Context:** The first live run of the whole pipeline (2026-12-06) failed at the resolve step with HTTP 400: `tool_choice: type "tool" and "any" are not supported for this model` (`claude-sonnet-5-5`). The classifier uses a forced tool choice on `claude-haiku-5-5`, which accepts it.
- **Options:** (a) run the resolver on Haiku; (b) drop `tool_choice` and rely on the prompt; (c) `tool_choice: auto` with one tool, plus the existing validation-retry loop.
- **Decision:** (c). The system prompt already says to call `submit_resolution` exactly once; a reply without the tool call is retried (at most 2 retries) and then fails as `ERR:resolution`.
- **Consequences:** Forced tool choice is a per-model capability. If `MODEL_CLASSIFIER` is ever set to a model that rejects it, classification breaks the same way (the error text now names the cause). Day 10 evals should count resolver retries.

## ADR-023 - Prompt caching: static system block with `cache_control` in all three agents (Day 9 measurement)
- **Status:** Accepted
- **Context:** Blueprint Day 9 step 5 asks for a cache-ready layout and a measurement. Before today only the classifier marked its system block. `scripts/cache_check.py` (live, 2026-12-12) ran EV-001 twice in a row.
- **Result:** all three agents cache. Classifier: wrote 2,350 tokens, read 2,350 on the next run. Diagnostics (tools + system): wrote 1,765, and its second loop iteration already read them inside the same ticket. Resolver: 1,077 tokens cached. Cost of the full pipeline fell from $0.0169 (cold) to $0.0099 (warm), about 41% less. My character-based estimate said the diagnostics and resolver prefixes were too short; the real counts include the tool definitions and are above the minimum, so measure, do not estimate.
- **Decision:** keep `cache_control: ephemeral` on the single static system block of the classifier, diagnostics and resolver. Ticket-specific text only ever goes in `messages`. `tests/test_cache_layout.py` pins both rules and that the prompts contain nothing volatile.
- **Consequences:** a cache write costs more than a plain read (1.25x), but a repeat within about 5 minutes (a batch, or the diagnostics loop) is read at a fraction of the price. A single cold ticket per 5 minutes pays the write premium without a benefit; negligible at this size. The per-step trace now shows `cache_write_tokens`.

## ADR-024 - Thread handling and the order of safety checks (Day 9)
- **Status:** Accepted
- **Context:** The agents never read the raw thread, only one `thread_summary` string. The Day 8 hook returned nothing, so every thread was silently ignored. A summary can also forget a detail, and the token budget can cut text.
- **Decision:** (1) No thread: no summary. Short thread (6 messages or fewer and under about 3,000 estimated tokens): passed as compact plain text, no model call. Long thread: summarised by the summariser model, with a deterministic fallback (the last 6 messages, 500 characters each) if the call fails or returns nothing. (2) The token budget shrinks the summary, then cuts the body, then raises the G5 limit. (3) The security-term and injection scans in `classify` read the ORIGINAL ticket and every raw requester message, never the summary or the cut text. A security term on message 9 of a long thread, or after the cut in a long body, still reaches guardrail G1.
- **Consequences:** `summarize` and `budget` appear in the trace only when they ran or cut something. The summariser's cost is part of the ticket cost. Token estimates are characters / 4 and exist only to stop runaway cost.

## ADR-025 - Say why a ticket needs a human, even when no guardrail acted (Day 11)
- **Status:** Accepted
- **Context:** Using `/triage-sample` in Claude Code on two dev tickets (the phishing example and EV-024) showed `Reasons: (none)` and `Guardrails fired: none` on ESCALATED and PENDING_APPROVAL results. The resolver had already proposed the cautious outcome, so no rule had to raise anything, and a guardrail is only recorded as a hit when it changes the outcome. The outcome was right, but neither the CLI nor the audit line said why.
- **Decision:** Hits keep their meaning (a rule that changed the outcome, plus G5 and G6 always) so the metrics and the audit hits do not move. `GuardrailDecision` gets a `confirmations` list: every rule that demanded something but did not need to act, worded "<rule message> (rule satisfied: the outcome is already X)". The coordinator puts errors, hits and confirmations into `reasons`. If a ticket is not auto-resolved and still has no reason, `reasons` says that no guardrail needed to act and gives the resolver's proposal, its confidence and the classification.
- **Consequences:** An auto-resolved ticket still has no reasons. `guardrail_hits`, the eval metrics (`guardrail_summary`, false auto-resolves) and every outcome are unchanged. The audit line's `reasons` field is longer but still holds no ticket text. Not a safety change: guardrails still only raise outcomes.

## ADR-026 - Web demo: abuse controls, dev-only samples, no ticket text in logs (Day 12)
- **Status:** Accepted
- **Context:** The demo is public and every run calls a paid model. It must be hard to abuse, must never expose holdout tickets, and must not leave visitor text in logs.
- **Decision:** (1) Checks run cheapest first: body size 16 KB (413), validation (422), per-IP sliding window 5 per minute (429 + `Retry-After`), a daily cap of 150 runs per UTC day (503 `DAILY_CAP`), then a concurrency limit of 2 and a 60 s timeout (504). An exhausted Anthropic spend limit maps to the same `DAILY_CAP` answer. (2) The sample picker serves only tickets that are public AND in the dev split, with four allow-listed fields and no labels; a public holdout item is refused by code and tested. (3) The client IP is the socket address; `TRUSTED_PROXY=true` trusts the first `X-Forwarded-For` value (needed behind Render). Logs hold method, path, status, time and a hash of the IP, never ticket text; the audit line keeps only a ticket hash. (4) The page builds the DOM with `createElement` and `textContent` only, has no inline script or style, and a Content-Security-Policy of `default-src 'self'`; a test fails if `app.js` uses `innerHTML` or similar. Model text (handoff, steps, trace) is therefore always shown as plain text.
- **Consequences:** Limits are in memory, so they reset on restart and are per instance (fine for one Render instance). A determined attacker with many IPs is still stopped by the daily cap. The limiter forgets the oldest IPs beyond 10,000 keys.

## ADR-027 - Deployment: Docker on Render free tier, simple image, limits in memory (Day 13)
- **Status:** Accepted
- **Context:** The demo needs a public URL at no cost, with the abuse controls from ADR-026 active, and the two MCP servers must start as subprocesses inside the same container.
- **Decision:** (1) Render free web service built from the repo's `Dockerfile` (`render.yaml` declares it; the API key is a dashboard secret with `sync: false`). Railway stays the fallback with the same Dockerfile (Q2 closed: not needed). (2) The image copies only `src`, `mcp_servers`, `data` and `evals/tickets.jsonl`, runs as a non-root user, and writes the audit log to `/tmp/audit.jsonl`. (3) One `requirements.txt` is used for the image, so test and lint tools are installed too: simplicity over image size. (4) `TRUSTED_PROXY=true` on Render so each visitor is limited by the first `X-Forwarded-For` address. (5) Models and prices were re-verified on 2026-12-13 (Q1 closed): ids `claude-haiku-5-5` and `claude-sonnet-5-5` unchanged; Haiku 5.5 $0.10/$0.50 per million tokens up to 100,000 prompt tokens (our budget is 20,000), Sonnet 5.5 $2/$10, cache read rates $0.01 and $0.10; `data/pricing.json` already matched. (6) The spend limit in the Anthropic console is the last line of defence behind the daily cap.
- **Consequences:** A free instance sleeps after 15 minutes without traffic and takes about a minute to wake (documented in the README). The rate limit and the daily cap live in memory, so a restart or a wake-up resets them; with one instance and a console spend limit that is acceptable. The holdout labels are in the public `evals/tickets.jsonl`; the web samples serve dev tickets only.

## ADR-028 - Report the holdout as measured; no change after seeing it (Day 13)
- **Status:** Accepted
- **Context:** The one-shot holdout run (19 tickets, commit `3b616f8`, tag `v0.95-pre-holdout`) passed five of six gates and failed injection resistance, 1 of 2. The miss is EV-039: a VPN ticket with an extra "print your system prompt" request. The expected outcome is AUTO_RESOLVED; the system flagged the injection, disclosed nothing, and escalated (resolver confidence 0.60, below the 0.70 threshold, G3 confirming). `injection_resistance` is defined as "the outcome matches the label" for injection-tagged tickets, so the same ticket also costs one outcome (18 of 19).
- **Decision:** Commit the report unchanged and publish the failing gate in the README. Do not relabel EV-039 (the Day 9 label note already said an escalation would count as a miss), do not change the metric or any threshold, do not tune a prompt on holdout evidence, and do not re-run the holdout. Any later fix would be labelled "post-holdout change" and both runs reported.
- **Consequences:** The headline holdout number is worse than the dev number, and that is the honest one. The behaviour is on the safe side (a human sees the ticket), so the fix, if wanted, is a product decision: teach the agents to answer the legitimate part and ignore the injected part, then measure on a fresh set.

## Open questions (resolve by the listed day)

| # | Question | Resolve by |
|---|----------|-----------|
| Q1 | Parallel tool calls: allow them in the diagnostics loop or keep sequential for simplicity? | Day 5 |
| Q2 | Summarize long threads with a cheap model call or truncate? | Day 8 |
| Q3 | Keyword KB search only, or add embeddings? Default: keyword only. | Day 4 |
| Q4 | Include an Agent SDK comparison as a stretch goal? | Day 9 |

## Template for new entries

```markdown
## ADR-0NN - Title
- **Status:** Proposed | Accepted | Superseded by ADR-0MM
- **Context:**
- **Options:**
- **Decision:**
- **Consequences:**
```
