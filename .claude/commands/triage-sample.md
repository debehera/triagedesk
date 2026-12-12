---
description: Triage one dev eval ticket and explain the outcome in plain language
argument-hint: EV-024
allowed-tools: Bash(python scripts/export_ticket.py:*), Bash(python -m src.cli triage:*), Read
---

Triage the dev eval ticket `$ARGUMENTS` and explain what happened. This calls the real API (about 1 cent).

1. Run `python scripts/export_ticket.py $ARGUMENTS`. It writes the ticket to `logs/sample-ticket.json` and refuses unknown ids and holdout tickets (the holdout stays untouched until Day 13). If it refuses, stop and tell the user.
2. Run `python -m src.cli triage logs/sample-ticket.json --trace`.
3. Explain the result for a beginner, in short paragraphs:
   - what the ticket asked for and how it was classified (category, severity, confidence, risk flags);
   - which tools the diagnostics agent called, and which facts it found (user, access, knowledge-base article);
   - what the resolver proposed and what the FINAL outcome is;
   - every guardrail that fired (G1 to G7, PRE) and why, and whether it changed the proposal;
   - the cost and the latency.
4. Compare the final outcome with `expected.outcome` for that ticket in `evals/tickets.jsonl` (reading the dev ticket's label is fine) and say whether they match.
5. Do not change any file.
