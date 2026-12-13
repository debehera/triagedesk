# Day 14 handoff (final)

**Date:** 2026-12-13. **Branch:** `day-14-release`. **Result:** project complete; tag `v1.0.0`.

## What was done
- Design docs synchronised with the build (revision 1.2): ARCHITECTURE (new section 16 "As built", measured cost, ADR-022 to ADR-028 in the table), SCHEMA, API, UI-WIREFRAMES, PROJECT-STRUCTURE (tree rewritten from the repository), CLAUDE.md hard rule 1 (holdout used once, never again).
- README rewritten for a public audience: badges, live demo, screenshots, mermaid diagram, six design decisions, results with the holdout failure, quickstart, layout, limitations, security, license.
- New files: `docs/DESIGN-DECISIONS.md` (replaces `docs/readme-design-draft.md`, now with holdout numbers), `CHANGELOG.md`, `LICENSE` (MIT), `SECURITY.md`, `.github/workflows/ci.yml`, `docs/assets/*` (4 screenshots, social preview), `tests/test_docs_links.py` (3 tests).
- `pyproject.toml` version 0.1.0 -> 1.0.0. Tests: 775 offline, ruff clean. Traceability regenerated and OK.
- No prompt, rule, label or gate threshold was changed; the holdout was not run.

## Known limitations (unchanged)
EV-039 injection-resistance miss (holdout gate fails, reported as measured); small eval sets; mock data; free hosting sleeps; in-memory demo limits; `get_ticket` not limited to the current ticket; cold start observed once on 2026-12-13 (Render log: wake-up 16:52:52, instance starting 16:53:06, about 14 s); Docker never built locally; the phone font fix is deployed but not re-checked on a phone; Day 11 hook live firing unconfirmed.

## If someone continues
Any change made because of the holdout result must be labelled "post-holdout" and reported next to the original numbers. Do not edit `evals/reports/holdout-2026-12-13.*`.
