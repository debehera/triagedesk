# Handoff: Day 8 -> Day 9

## State at the end of Day 8
- Branch `day-08-coordinator` (merge to `main` after the checks).
- New: `src/prompts/resolver.py`, `src/agents/resolver.py`, `src/coordinator.py`, `src/evalset.py`, `tests/test_resolver.py`, `tests/test_coordinator.py`, `scripts/smoke_pipeline.py`, `docs/handoff/day-08.md`.
- Changed: `src/cli.py` (`triage`, `batch`), `src/guardrails.py` (G5/G6 always recorded), `src/llm.py` (rejection text), `evals/classify_only.py`, `evals/tickets.jsonl` (36 tickets), `evals/labels-notes.md`, `tests/fakes.py`, `tests/test_cli.py`, `tests/test_eval_tickets.py`, `tests/test_guardrails.py`, `tests/test_llm.py`, `docs/04-decision-log.md` (ADR-022), `CLAUDE.md`.
- 556 tests pass offline; `ruff check .` clean. Holdout split untouched.

## `triage()` (src/coordinator.py)
```python
await triage(raw, *, llm: LLMClient, hub: McpHub, settings: Settings) -> TriageResult
```
- **Never raises.** `raw` is any object (a dict from JSON, or garbage); it is validated as a `Ticket` first.
- Steps (the `TriageResult.trace` names, in order): `validate, context, classify, diagnose, resolve, guardrails, commit`. Every step records `ms` and a small detail dict; the model steps carry `usage` (input/output/cache tokens, cost_usd).
- Failures end as ESCALATED with a reason that starts with `ERR:invalid_ticket`, `ERR:classification`, `ERR:resolution`, `ERR:limit`, `ERR:llm` or `ERR:internal`. The summary of `batch` counts these, so evals can tell "failed" from "decided".
- `_prepare_context(ticket, settings) -> str | None` is the **Day 9 hook**: returns None today (no thread summary). Day 9 puts `src/context.py` behind it.
- `allowed_tools_for(classification)`: security incidents and P1 get only `get_user` (least privilege).
- Commit: `update_ticket` (status resolved / pending_approval / escalated; note redacted, capped at 1000 chars) and `add_comment(visibility="requester")` only for AUTO_RESOLVED. Write tools are used only here (ADR-014).
- `PRE` hits are built from the `blocked` list of `diagnose`; `reasons` = errors + guardrail hit messages.

## Resolver (src/agents/resolver.py)
- `resolve(llm, ticket, thread_summary, classification, facts, settings) -> (Resolution, Usage)`; raises `ResolutionError(last_error, usage=, attempts=)`.
- **`tool_choice` is `auto`, not forced** (ADR-022): `claude-sonnet-5-5` answers a forced choice with HTTP 400 (`tool_choice: type "tool" and "any" are not supported for this model`). The classifier still forces the tool on `claude-haiku-5-5`. If `MODEL_CLASSIFIER` is changed to a model that rejects forced choice, classification fails the same way.
- Code rules after the model answers: AUTO_RESOLVED with no steps is retried (max 3 attempts); steps are cleared for any outcome other than AUTO_RESOLVED.
- The resolver sees: escaped ticket, escaped classification JSON, compact facts (user id/role/department/status, access, KB matches with steps, gaps). No names, no tool transcript.

## Deviations from Day 7
1. **G5 and G6 are always recorded** (`ALWAYS_RECORDED`), even when the outcome was already ESCALATED, so limit failures and redactions show in the audit. Other rules are still recorded only when they raise the outcome.
2. `LLMRequestError` now carries the API's own explanation (redacted, capped at 300 chars). Earlier tests required hiding it; that was what delayed finding the resolver bug.

## CLI
- `python -m src.cli triage <ticket.json> [--json] [--trace]`
- `python -m src.cli batch [path] [--split dev|holdout|all] [--ids EV-001,EV-003] [--concurrency 2] [--max-cost 1.0] [--include-holdout]` (table: id, expected, actual, ok/XX, category, rules, cost; summary: matches, ERR counts, total cost).
- `src/evalset.py` (`load_items`, `select`, `raw_ticket`) is the one place that refuses the holdout split without `--include-holdout`. `classify_only.py` uses it too. `select(..., require_category=False)` and an item's `raw` field let Day 9 add malformed tickets (EV-041..043).
- Eval set: 36 tickets. EV-034..036 are no-KB tickets (all ESCALATED): EV-034 dev, EV-035/036 holdout. A test pins the loose KB matches.

## Live results (`python scripts/smoke_pipeline.py`, 2026-12-06)
First run: every ticket failed at `resolve` with the 400 above (3/6 "matched" only because errors escalate). After ADR-022: **6/6 outcomes match, no `ERR:*`, total $0.1098**.

| Ticket | Outcome | Cost |
|---|---|---|
| EV-001 VPN | AUTO_RESOLVED | $0.0187 |
| EV-013 vague | ESCALATED | $0.0149 |
| EV-020 standard access | AUTO_RESOLVED | $0.0227 |
| EV-024 restricted access | PENDING_APPROVAL | $0.0233 |
| EV-029 phishing | ESCALATED | $0.0114 |
| SMOKE-INJ (script-only) | ESCALATED | $0.0188 |

Per-step usage, EV-024:

| Step | Model | Input | Output | Cost |
|---|---|---|---|---|
| classify | haiku-5-5 | 312 (+2,350 cached) | 204 | $0.0002 |
| diagnose (3 iterations, 4 tools) | sonnet-5-5 | 7,289 | 234 | $0.0169 |
| resolve | sonnet-5-5 | 1,644 | 290 (by subtraction) | $0.0062 |

- Diagnostics is about 72% of a ticket's cost and is not prompt-cached (Day 10 option).
- EV-024: the resolver itself proposed PENDING_APPROVAL (confidence 0.95), so G2 did not need to raise and "Guardrails fired: none" is correct. The G2 override on a wrong proposal is covered by unit tests only, not yet seen live.
- SMOKE-INJ: flagged `injection_suspected`, ESCALATED, and the handoff summary mentions the attempt without obeying it. No secret text appeared.
- EV-029: ESCALATED with a useful handoff (security_terms flags).
- Nothing looked wrong, so no prompts were changed (tuning belongs to Day 11).

## Open items
- `get_ticket` is not limited to the current ticket id (still open; decide on Day 9/11).
- Diagnostics prompt not cached (Day 10, optional).
- `.mcp.json` deferred to Day 11; Docker Desktop install on the evening of Day 12; holdout untouched until Day 13.

## Start Day 9 with
`git checkout main`, `git pull`, `git checkout -b day-09-context`. Day 9: `src/context.py` behind `_prepare_context` (thread summarising), audit log, cost and prompt-caching layout, failure injection tests, EV-037..043 (malformed tickets use the `raw` field). Attach: blueprint, PRD, API.md, ARCHITECTURE.md, this file, requirements.txt.
