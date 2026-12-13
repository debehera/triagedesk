# Security policy

TriageDesk is a portfolio project that runs on **mock data only**. The public demo has no real
users, tickets or credentials, and it applies per-visitor and per-day limits.

## Reporting a problem

Please report a vulnerability **privately**: open the repository's **Security** tab and choose
**Report a vulnerability** (GitHub private vulnerability reporting). Please do not open a public
issue for a security problem.

Useful reports include: a way to make the agent change a record without the guardrails, a way to
read another person's data through the tools, a way to get the demo to run without its limits, or
a secret committed to the repository.

## What is out of scope

- The mock data in `data/` (it is fictional).
- Denial of service against the free-tier demo beyond its documented limits.
- Findings that need the real Anthropic API key (it is never in the repository; it lives in a
  local `.env` file and a Render dashboard secret).

## Known limitation

`get_ticket` is not limited to the current ticket. This is documented in the README and has no
effect on real data because there is none.
