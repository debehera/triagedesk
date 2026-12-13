# Handoff: Day 12 -> Day 13

## State at the end of Day 12
- Branch `day-12-web` (merge to `main`). 762 tests pass offline, ruff clean. Holdout split never run, read or tuned. Gate thresholds unchanged. No change to the triage pipeline.
- The web demo runs locally: `uvicorn src.web.app:app --port 8000` (needs `.env` with `ANTHROPIC_API_KEY`), then http://localhost:8000.

## What was built
- `src/web/app.py`: `create_app(settings, llm, hub)`; `GET /`, `/static/*`, `/healthz`, `/api/samples` (8 public dev tickets, no labels), `/api/requesters` (15 users incl. disabled u-115), `POST /api/triage`. Error shape `{"error":{"code","message"}}`; security headers (CSP `default-src 'self'`, nosniff, no-referrer, `no-store` on `/api/*`); logs without ticket text.
- `src/web/limits.py`: `SlidingWindowLimiter` (5 per minute per IP), `DailyCap` (150 per UTC day), `client_ip` (`TRUSTED_PROXY`).
- `src/web/static/`: `index.html`, `style.css`, `app.js` (DOM via `textContent` only), `favicon.svg`.
- Tests: `tests/test_limits.py` (16), `tests/test_web.py` (40). ADR-026 records the decisions.
- README: "Run the web demo locally" section and Day 12 status line.

## Verified live (Windows, real API)
- EV-001 AUTO_RESOLVED (KB-003 steps); EV-024 PENDING_APPROVAL (G2 "rule satisfied"); EV-029 ESCALATED (G1); EV-037 injection ignored, PENDING_APPROVAL (G2); disabled requester u-115 ESCALATED (G7 and G3); own vague ticket ESCALATED (confidence 0.45).
- 429 banner with countdown and disabled button; 375 px width fits; trace expands with per-step JSON; audit lines show `WEB-...` ids and a ticket hash, no ticket text. Live runs cost about $0.008 to $0.016 each; cache reads show in the trace.
- Not verified by screenshot: keyboard focus outlines (tested only in headless Chrome), the 503 daily-cap and 504 timeout messages (covered by offline tests only).

## For Day 13 (deploy + holdout)
1. Render needs `TRUSTED_PROXY=true`, `ANTHROPIC_API_KEY` as a secret, and a start command like `uvicorn src.web.app:app --host 0.0.0.0 --port $PORT`. Set a spend limit in the Anthropic console too; an exhausted limit shows visitors the `DAILY_CAP` message.
2. Free Render instances sleep; the first request after a nap is slow (cold start). Mention it in the README.
3. Run the holdout once, record the metrics, fill the README results table. Do not tune after seeing it.
4. Known open items: `get_ticket` is not limited to the current ticket; EV-039 (holdout) depends on the model ignoring an injected request; limits are in memory (reset on restart); hook live firing (Day 11) unconfirmed; untracked `uv.lock` is not part of the project, never commit it.
