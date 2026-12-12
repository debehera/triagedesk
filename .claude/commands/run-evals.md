---
description: Run the TriageDesk eval suite and summarize the result
argument-hint: [--split dev] [--ids EV-001,EV-003] [--out NAME]
allowed-tools: Bash(python scripts/check.py:*), Bash(python evals/run_evals.py:*), Bash(python scripts/cache_report.py:*), Read
---

Run the TriageDesk evals and report the result. Arguments from the user: $ARGUMENTS

1. Run `python scripts/check.py` first. If it fails, stop and show the failure. Do not run the evals.
2. Check the arguments. NEVER run `--split holdout`, `--split all` or `--include-holdout` unless the user explicitly asked for the holdout in this conversation. The holdout is a one-shot measurement on Day 13. If the arguments ask for it by accident, stop and say so.
3. Run `python evals/run_evals.py $ARGUMENTS`. It calls the real API and costs money (about 1 cent per ticket); tell the user the number of tickets first when it is a whole split. Without arguments it runs the dev split.
4. Summarize in a short table: the headline metrics against their thresholds, the gate result, the total cost, and the report file written under `evals/reports/`.
5. List every failing ticket with the expected and the actual outcome or category, and a one-line guess at the root cause (prompt, tool description, data or KB, guardrail code, coordinator code, label error, inherent ambiguity). Read `evals/FAILURES.md` for the classes already known.
6. Do not edit prompts, labels, thresholds or guardrails as part of this command. Only report. Never change a gate threshold to make a run pass.
