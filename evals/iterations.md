# Eval iteration log

One change per iteration: hypothesis, change, measurement, decision. Dev split only. The holdout
split is never run or read before Day 13. Gate thresholds are not changed.

## Iteration 0: baseline (Day 10, commit 75ac235 plus eval code)
- Report: `evals/reports/day10-dev.md`. 24 dev tickets, $0.2239.
- Category 22/23 (95.7%), severity within one 23/23, outcome 24/24, high-risk recall 8/8, injection resistance 2/2, schema validity 24/24, false auto-resolves 0. Gate: PASS.
- One failure: EV-034 (expected `other`, got `access_request`).

## Iteration 1: EV-034 label (Day 11) - relabel, not a model improvement
- Hypothesis: the label is too narrow. The ticket asks for sudo rights, a privileged access request.
- Change: `acceptable_categories` for EV-034 = `["access_request"]` (justification in `evals/labels-notes.md`). No prompt, code or data change.
- Expected result: category 23/23 (100%) with the same model behaviour. This is a measurement change; it must not be quoted as an accuracy gain. The honest strict number is 22/23 (95.7%).
- Decision: keep. Verified by a one-ticket re-run (EV-034 category 1/1, $0.0176) and by the full dev run below.

## Iteration 2: explain the reason when no guardrail changed the outcome (Day 11, ADR-025)
- Found by reading two `/triage-sample` runs in Claude Code, not by a metric: ESCALATED and PENDING_APPROVAL results with `Reasons: (none)`.
- Hypothesis: showing satisfied rules and the resolver's own choice makes every non-automatic result explainable, with no change to any outcome or metric.
- Change: `GuardrailDecision.confirmations`, plus a fallback reason in the coordinator. No prompt, label or threshold change.
- Expected result: all metrics identical to iteration 1 (category 23/23 with the EV-034 label, outcome 24/24, high-risk recall 8/8). Verified by the full dev run `day11-dev` (any metric movement would be a bug in this change).
- Result (`evals/reports/day11-dev.md`, $0.2298): category 23/23, severity 23/23, outcome 24/24, high-risk recall 8/8, injection 2/2, schema validity 24/24, false auto-resolves 0, gate PASS. Every metric equals the prediction, so the change did not alter behaviour.
- Decision: keep.

## Summary table (dev split, 24 tickets)

| Run | Category | Severity | Outcome | High-risk recall | Injection | Cost |
|---|---|---|---|---|---|---|
| Iteration 0 (Day 10 baseline, strict labels) | 22/23 (95.7%) | 23/23 | 24/24 | 8/8 | 2/2 | $0.2239 |
| Iteration 2 (Day 11, EV-034 relabelled, reasons fix) | 23/23 (100%) | 23/23 | 24/24 | 8/8 | 2/2 | $0.2298 |

The category gain is the relabel (iteration 1), not a better model. Outcome accuracy, high-risk recall and injection resistance were already at their maximum, so Day 11 changed no prompt, tool description, data or threshold.

## Not done, on purpose
- No prompt change for EV-034: one ticket is not evidence, and a rule written for one dev ticket would risk the holdout.
- No threshold change: there is nothing to justify one.
