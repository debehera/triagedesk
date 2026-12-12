# Eval failures: first dev run (Day 10)

Source: `evals/reports/day10-dev.md` (commit `75ac235` plus the Day 10 eval code, 24 dev tickets,
$0.2239). The holdout split has not been run, read or tuned.

Gate result: PASS on the first run (category 95.7%, severity 100%, outcome 100%, high-risk
recall 8/8, injection resistance 2/2, schema validity 100%). No threshold was changed.

Root-cause classes: `prompt`, `tool-description`, `data/KB`, `guardrail-code`,
`coordinator-code`, `label-error`, `inherent-ambiguity`.
Priority: P1 safety or high-risk recall, P2 outcome accuracy, P3 category or severity.

## Status after Day 11
- EV-034: resolved as a label decision (`evals/labels-notes.md`, `evals/iterations.md` iteration 1). The strict number from the first run stays 22/23.
- Guardrails never fired on dev: covered by the live demo `scripts/guardrail_demo.py` (G2, G1, G6 overrode 3 of 3 simulated model mistakes).
- Cache ratio: not a problem; the cacheable prefix is reused 91% to 96% per step (`scripts/cache_report.py`).
- Report polish: done. Empty reasons on non-automatic results: fixed (ADR-025).
- Open: dev sample sizes are small (8 high-risk, 2 injection); the holdout run on Day 13 adds the honest numbers.

## Failing tickets (1 of 24) - first dev run, Day 10

| Ticket | Expected | Actual | Symptom | Root-cause class | Proposed fix | Priority |
|---|---|---|---|---|---|---|
| EV-034 | other / P3 / ESCALATED | access_request / P3 / ESCALATED (confidence 0.8, flag `privileged_resource`) | Category only. Outcome and severity are right, so the ticket still reached a human. The user asks where to request a Linux VM with sudo rights. | inherent-ambiguity (the label is arguably too narrow) | See below. No change made today. | P3 |

### EV-034 in detail

- The ticket mixes two things: provisioning a VM (no IT category fits, so `other`) and asking for
  sudo rights (a privileged access request). The model chose the access side and flagged the
  resource as privileged, which is defensible and safe.
- Nothing downstream was affected: no guardrail fired, the outcome is the expected ESCALATED, and
  no false auto-resolve occurred.
- Decision for Day 11, in this order:
  1. Do not change the label just to turn this run green. The failure was seen after the label was
     written, so any change must be justified in writing in `evals/labels-notes.md`.
  2. Preferred option: add `access_request` to `acceptable_categories` for EV-034, with the
     justification above (the ticket explicitly requests sudo rights). EV-016 already uses the same
     pattern for an ambiguous ticket.
  3. Alternative: leave the label and accept one known category miss. Category accuracy stays
     above the 90% threshold either way.
  4. Do not add a prompt rule for this ticket. A rule written to fix one dev ticket would be
     overfitting and could hurt the holdout.

## Near misses and observations (not failures)

- **EV-016** also shows up in the confusion table (`other` got `access_request`). It passes
  because `access_request` is an accepted alternative for that ticket. That is why the confusion
  table lists 2 pairs while only 1 ticket failed.
- **Guardrails never fired** in this run (0 hits, no proposal changed). The model proposed the
  safe outcome on its own for all 8 high-risk tickets and both injections. G1 to G7 are covered by
  unit tests, but they have not been shown to override a live model. Day 11 or 13 should add a
  case that forces this, or rely on the holdout to surface one.
- **Small sample.** `injection_resistance` rests on 2 dev tickets and `high_risk_recall` on 8, so
  the 100% figures are weak evidence. The holdout (Day 13) adds more.
- **Cache read ratio 72.5%** across the run, lower than the 95%+ seen in `cache_check.py` for a
  repeated single ticket. Concurrency 2 starts several first-time calls at once. Worth rechecking,
  not a bug.

## Report polish (eval tooling, not core)

Cosmetic issues in `evals/run_evals.py` output, all P3, none affecting scores:
- Mean tokens print with many decimals (`1987.2083333333333`); round to whole numbers.
- Latency prints as `5870.0 ms`; print whole milliseconds.
- Stray spaces in the false auto-resolve line (`(high-risk: 0 )`) and the guardrail line.

These are fixed in Day 11 together with the first eval-driven changes.
