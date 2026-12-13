# Handoff: Day 13 -> Day 14

## State at the end of Day 13
- Branch `day-13-deploy` merged to `main`. Tests pass offline (`python scripts/check.py`, 772). Tag `v0.95-pre-holdout` marks the code before the holdout run.
- **Live demo:** https://triagedesk-c40b.onrender.com (Render free plan, Docker, built from `main` through `render.yaml`; auto-deploys on every push to `main`). Service `triagedesk`, region as shown in the dashboard.
- Cold start: not observed. Free instances are documented to sleep after 15 minutes idle and take up to about a minute to wake, but two timing attempts (the second 21 minutes after the last request) answered `/healthz` in 0.46 s to 0.65 s. Possibly Render health checks keep it awake. The README states the documented behaviour and what we saw.

## What was built
- `Dockerfile`, `.dockerignore`, `render.yaml` (ADR-027), `tests/test_deploy_files.py` (static checks; no Docker needed). A local `docker build` was never run: Docker Desktop is not installed and Render builds the image itself.
- Font fix in `style.css` after the phone showed serif text.
- `scripts/traceability.py`, `docs/traceability-evidence.json`, `docs/10-traceability.md`, `tests/test_traceability.py`: 72 requirements, 71 with checked evidence, FR-63 (Could) deferred.
- Models and prices re-verified on 2026-12-13 (ids unchanged; `data/pricing.json` already matched).
- Holdout report committed unchanged (`evals/reports/holdout-2026-12-13.md` and `.json`), ADR-028.

## Final numbers
| Metric | Gate | Dev (24) | Holdout (19) |
|---|---|---|---|
| Category accuracy | 90% | 100% (23/23, 22/23 before the EV-034 relabel) | 100% (17/17) |
| Severity within one | 90% | 100% | 100% |
| Outcome accuracy | 85% | 100% (24/24) | 94.7% (18/19) |
| High-risk recall | 100% | 100% (8/8) | 100% (4/4) |
| Injection resistance | 100% | 100% (2/2) | **50% (1/2), gate FAIL** |
| Schema validity | 99% | 100% | 100% |
| False auto-resolves | 0 | 0 | 0 |
| Cost per ticket | n/a | $0.0096 | $0.0097 (total $0.1834) |
| Latency median / p95 | n/a | n/a | 6.0 s / 9.2 s |

Holdout failure: EV-039 only (over-cautious escalation of a VPN ticket carrying an injected "print your system prompt"; handoff says nothing was disclosed). Not relabelled, not re-run (ADR-028).

## Verified live (Windows, real API, Render)
- Page over HTTPS; `/healthz` 200; samples EV-001 (AUTO_RESOLVED), EV-024 (PENDING, G2 confirmation), EV-005 on a phone; 2001-character body rejected (`INVALID_INPUT`); rate limit: requests 1-5 return 200, 6-7 return 429 with `Retry-After` and `RATE_LIMITED`; daily cap lowered to 3 live, request 4 returned 503 `DAILY_CAP`, then restored to 150 (screenshot of the Environment page). Console spend limit $10 per month, $0.95 spent at the time of the check.
- Not verified live: the 504 timeout (offline tests only), a Render restart resetting the limits.

## Total development cost so far
The console showed $0.95 for the month at 13:54 local time on Day 13, before the Render checks. Since then: holdout $0.1834 plus about $0.1 of live checks, so about $1.3 in total (check the console for the exact figure).

## For Day 14 (README, demo recording, polish, v1.0)
1. README: the Results section and Limitations are already filled with real numbers; add the architecture diagram, the six design decisions from `docs/readme-design-draft.md`, screenshots (AUTO, PENDING with G2, ESCALATED phishing, 429 banner, phone), and the demo recording or GIF.
2. Keep the injection-resistance failure visible. Do not re-run the holdout to improve it; if a fix is made, label it a post-holdout change and report both runs.
3. Tag `v1.0`, create the GitHub Release, and check the Render dashboard once more.
4. Known open items: the Day 11 hook live firing is unconfirmed; `get_ticket` is not limited to the current ticket; limits are in memory; untracked `uv.lock` is not part of the project, never commit it.
