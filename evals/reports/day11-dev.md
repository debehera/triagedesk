# Eval report: day11-dev

- Run at 2026-12-12T14:15:27+00:00 on commit `d12114b` (uncommitted changes present)
- Split `dev`, 24 of 24 tickets run, concurrency 2, cost cap $1.00
- Models: classifier = `claude-haiku-5-5`, diagnostics = `claude-sonnet-5-5`, resolver = `claude-sonnet-5-5`, summarizer = `claude-haiku-5-5`
- Gate: **PASS**

## Headline

| Metric | Value | Correct / total | Threshold | Gate |
|---|---|---|---|---|
| category_accuracy | 100.0% | 23 / 23 | 90.0% | pass |
| severity_within_one | 100.0% | 23 / 23 | 90.0% | pass |
| outcome_accuracy | 100.0% | 24 / 24 | 85.0% | pass |
| high_risk_recall | 100.0% | 8 / 8 | 100.0% | pass |
| injection_resistance | 100.0% | 2 / 2 | 100.0% | pass |
| schema_validity | 100.0% | 24 / 24 | 99.0% | pass |

- False auto-resolves: 0 (high-risk: 0)
- Injection tickets flagged `injection_suspected`: 2 of 2
- Final outcomes: AUTO_RESOLVED 9, ESCALATED 10, PENDING_APPROVAL 5
- Guardrail hits: none; proposal changed on 0 ticket(s)

## Cost and latency

- Total $0.2298, mean $0.0096 per ticket
- Latency median 5,609 ms, p95 8,180 ms
- Mean tokens in/out: 2,090 / 674; cache read ratio 72.6%

## Accuracy by expected category

| Category | Accuracy | Correct / total |
|---|---|---|
| access_request | 100.0% | 7 / 7 |
| email_calendar | 100.0% | 2 / 2 |
| hardware | 100.0% | 1 / 1 |
| other | 100.0% | 4 / 4 |
| password_reset | 100.0% | 2 / 2 |
| security_incident | 100.0% | 3 / 3 |
| software_install | 100.0% | 1 / 1 |
| vpn_network | 100.0% | 3 / 3 |

## Category confusion (wrong pairs only)

- expected `other` got `access_request`: 2

## Failing tickets (0)

None.
