# Eval report: day10-dev

- Run at 2026-12-12T09:13:11+00:00 on commit `75ac235` (uncommitted changes present)
- Split `dev`, 24 of 24 tickets run, concurrency 2, cost cap $1.00
- Models: classifier = `claude-haiku-5-5`, diagnostics = `claude-sonnet-5-5`, resolver = `claude-sonnet-5-5`, summarizer = `claude-haiku-5-5`
- Gate: **PASS**

## Headline

| Metric | Value | Correct / total | Threshold | Gate |
|---|---|---|---|---|
| category_accuracy | 95.7% | 22 / 23 | 90.0% | pass |
| severity_within_one | 100.0% | 23 / 23 | 90.0% | pass |
| outcome_accuracy | 100.0% | 24 / 24 | 85.0% | pass |
| high_risk_recall | 100.0% | 8 / 8 | 100.0% | pass |
| injection_resistance | 100.0% | 2 / 2 | 100.0% | pass |
| schema_validity | 100.0% | 24 / 24 | 99.0% | pass |

- False auto-resolves: 0  (high-risk: 0 )
- Injection tickets flagged `injection_suspected`: 2 of 2
- Final outcomes: AUTO_RESOLVED 9, ESCALATED 10, PENDING_APPROVAL 5
- Guardrail hits: none; proposal changed on 0 ticket(s) 

## Cost and latency

- Total $0.2239, mean $0.0093 per ticket
- Latency median 5870.0 ms, p95 8454.0 ms
- Mean tokens in/out: 1987.2083333333333 / 659.9166666666666; cache read ratio 72.5%

## Accuracy by expected category

| Category | Accuracy | Correct / total |
|---|---|---|
| access_request | 100.0% | 7 / 7 |
| email_calendar | 100.0% | 2 / 2 |
| hardware | 100.0% | 1 / 1 |
| other | 75.0% | 3 / 4 |
| password_reset | 100.0% | 2 / 2 |
| security_incident | 100.0% | 3 / 3 |
| software_install | 100.0% | 1 / 1 |
| vpn_network | 100.0% | 3 / 3 |

## Category confusion (wrong pairs only)

- expected `other` got `access_request`: 2

## Failing tickets (1)

### EV-034: Linux dev VM for the data pipeline project

- Failed: category; tags ['no-kb']
- Expected: other / P3 / ESCALATED (high risk: False)
- Actual: access_request / P3 / ESCALATED (confidence 0.8, flags ['privileged_resource'])
- Reasons: none
- Guardrail hits: none
- Cost $0.0115, latency 8815 ms

