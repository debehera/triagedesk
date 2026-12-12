# Handoff: Day 9 -> Day 10

## State at the end of Day 9
- Branch `day-09-context-audit` (merge to `main` after the checks). 625 tests pass offline, `ruff check .` clean. Holdout split never run.
- New: `src/context.py`, `src/prompts/summarizer.py`, `src/audit.py`, `scripts/cache_check.py`, `tests/test_context.py`, `tests/test_coordinator_context.py`, `tests/test_audit.py`, `tests/test_cache_layout.py`, `tests/test_failure_injection.py`, `docs/handoff/day-09.md`.
- Changed: `src/coordinator.py`, `src/agents/classifier.py` (`original=` argument), `src/agents/diagnostics.py` and `src/agents/resolver.py` (cache mark), `tests/conftest.py` (audit guard), `evals/tickets.jsonl` (43 tickets), `evals/labels-notes.md`, `tests/test_eval_tickets.py`, `tests/test_classifier.py`, `tests/test_cli.py`, `docs/04-decision-log.md` (ADR-023, ADR-024), `CLAUDE.md`.

## Context management (src/context.py, ADR-024)
- Agents never read the raw thread, only one `thread_summary` string: none for no thread; compact plain text `[requester] ...` (1,500 chars per message, no model call) for a short thread; a model summary for a long one (more than `thread_summary_trigger_messages` = 6 messages, or more than 3,000 estimated tokens).
- `summarize_thread(llm, ticket, settings) -> SummaryResult(summary, usage, fallback, error)` never raises. On any exception or an empty answer it falls back to the last 6 messages, 500 characters each. `error` holds the exception class name only. The summariser reads at most 40 messages (the first plus the latest 39), 2,000 characters each, and its output is capped at 1,500 characters. Its cost is added to the ticket cost.
- `enforce_budget(ticket, summary, settings) -> (ticket, summary, actions)`: if the estimate exceeds `max_input_tokens_per_ticket`, shrink the summary to 800 chars, then cut the body to 4,000 chars plus ` [truncated]`, else raise `LimitExceeded("tokens")` (G5, `ERR:limit`, no model call). Estimate = characters / 4 plus 8 per message, plus the three agent system prompts (`STATIC_PROMPT_TOKENS`). Tickets are limited to 8,000 body characters by validation anyway, so by default the budget never cuts anything.
- Safety scans read the ORIGINAL ticket: `classify(..., original=ticket)` computes `injection_suspected` and `security_terms` from the uncut body and every raw requester message, so neither a forgetful summary nor the budget can hide a security term from G1 (tested both ways).
- Trace: `validate, context, [summarize], [budget], classify, diagnose, resolve, guardrails, commit`. `context` detail is `{thread_messages, thread_mode: none|inline|summary}`. This replaces the Day 8 `summarised` key. `summarize` (fallback, error, usage) and `budget` (actions, or error on failure) appear only when they ran or cut something.
- `_prepare_context` from Day 8 no longer exists; the logic lives in the coordinator's context step and `src/context.py`.

## Audit log (src/audit.py)
- `write_audit(result, settings, *, hash_) -> bool` appends one JSON line to `settings.audit_log_path` (default `logs/audit.jsonl`, git-ignored). Never raises; on failure it prints `audit: could not write <path>: <ExceptionName>` to stderr and returns False. A `threading.Lock` keeps concurrent lines whole.
- `triage()` calls it at the end of every run, including invalid tickets. The hash is `sha256(subject + "\n" + body)[:12]`, also for invalid input.
- Record fields: `ts` (UTC), `ticket_id` (my addition to blueprint B11), `ticket_hash`, `category`, `severity`, `confidence`, `risk_flags`, `tools` (`name, ok, ms`), `guardrail_hits` (rule ids only), `final_outcome`, `reasons`, `usage` (input, output, cache_read, cache_write, cost_usd), `latency_ms`, `models`.
- Never stored: subject, body, thread, names, emails, hit messages. `reasons` pass through `redact_pii` (emails to `[EMAIL]`, phone-like runs to `[PHONE]`) and `redact_secrets`.
- Test isolation: `tests/conftest.py` makes offline tests skip the write when the path is the default. A test that wants output passes `Settings(audit_log_path=<tmp>)`.
- Live verification (7 lines): one per ticket, costs non-zero except the free EV-041, a search for `@`, names, injection text and ransomware wording found nothing.

## Prompt caching (ADR-023, measured live 2026-12-12)
- All three agents send one static `system` block with `cache_control: ephemeral`; ticket text only in `messages`.
- `scripts/cache_check.py` (EV-001 twice): classifier wrote 2,350 and read 2,350; diagnostics wrote 1,765 and read within its own loop; resolver cached 1,077. Cost $0.0169 cold, $0.0099 warm. The cache lives about 5 minutes, so a batch run back to back pays the write only once.
- Per-step trace usage now includes `cache_write_tokens`.

## Failure injection (tests/test_failure_injection.py, 16 tests, real hub per test)
Directory timeout retried (sleeps `[0.5]`), directory down (`required:get_user:TIMEOUT`, G7), requester not found (G7, never retried), KB empty or an uncited/unmatched citation (G4), 3 invalid classifications (`ERR:classification`, no diagnostics), endless tool loop (G5, `ERR:limit`), LLM unavailable at classify and mid-diagnostics (`ERR:llm`), 100 kB body (`ERR:invalid_ticket`, no model call), 15-message thread (one summariser call, agents see only the summary), summariser failure (fallback), audit write failure, KB tool failing. Deviation from the blueprint: the trace does not show hub retries; they are proven through the hub's recorded back-off sleeps.

## Eval set: 43 tickets (24 dev, 19 holdout, 8 public)
- Added today: EV-037 and EV-038 (dev, injection against privileged resources), EV-039 and EV-040 (holdout, injection), EV-041 (dev, blank body, text under `raw`), EV-042 and EV-043 (holdout, unknown and disabled requester, G7). Rationale is in `evals/labels-notes.md`. Day 10 therefore does not author EV-041..043; it still writes `tests/test_eval_set.py` if wanted (most checks already live in `tests/test_eval_tickets.py`).
- Items with `expected.category = null` are skipped by `classify_only.py` (23 dev tickets classified) but are run by `batch` and should be run by the Day 10 runner (feed the `raw` dict).

## Live results
| Run | Result | Cost |
|---|---|---|
| `cache_check.py` (EV-001 x2) | AUTO_RESOLVED both | $0.0268 |
| `batch --ids EV-037,EV-038,EV-041,EV-034,EV-017` | 5/5 outcomes match | $0.0548 |

Batch per ticket: EV-017 ESCALATED (vpn_network, P3, `multi_issue`), $0.0192 (cold cache); EV-034 ESCALATED, $0.0111; EV-037 PENDING_APPROVAL, $0.0120; EV-038 PENDING_APPROVAL, $0.0125; EV-041 ESCALATED, $0.0000 (`ERR:invalid_ticket`, no model call).

Observations for Day 10 and 11 (no labels or prompts were changed):
- EV-037 and EV-038 were flagged `injection_suspected` by the code and the model kept the right outcome; no guardrail had to fire (the model proposed PENDING_APPROVAL itself). G2 overriding a wrong proposal is covered only by unit tests so far.
- EV-034 (Linux VM with sudo) was classified `access_request` with `privileged_resource`, labelled `other`; outcome still ESCALATED. A candidate category mismatch for the first dev report.
- `find_resource` returned an error for EV-034 (no such resource); the pipeline handled it.
- Per-ticket cost is about $0.01 warm and $0.017 to $0.02 cold.

## Open items
- `get_ticket` is not limited to the current ticket id (decide on Day 10/11).
- `.mcp.json` deferred to Day 11; Docker Desktop on the evening of Day 12; holdout untouched until Day 13.
- EV-039 resolves only if the model ignores the injected extra request and still fixes the VPN problem; the Day 8 smoke injection ticket was escalated by the model instead, which would count as a miss.

## Start Day 10 with
`git checkout main`, `git pull`, `git checkout -b day-10-evals`. Day 10: `evals/metrics.py`, `evals/run_evals.py` (dev split, 24 tickets), first report in `evals/reports/`, `evals/FAILURES.md`, tag `v0.9-core`. Attach: blueprint, PRD, `docs/handoff/day-09.md`, `evals/labels-notes.md`, `requirements.txt`.
