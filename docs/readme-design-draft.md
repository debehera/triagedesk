# README draft: design decisions (Day 11)

Six decisions, each with the alternative and the trade-off. The numbers come from the dev split
(24 tickets, `evals/reports/day11-dev.md`) and the Day 11 guardrail demo. The dev split is small,
so a 100% here is evidence that nothing broke, not proof of accuracy. The holdout run on Day 13
adds the honest number. Decision records: `docs/04-decision-log.md`.

## 1. Policy lives in code, not in prompts (ADR-004)
- **Choice:** the guardrails G1 to G7 are deterministic functions applied after the model
  proposes an outcome. They can only make the outcome more cautious.
- **Alternative:** put the rules in the prompt and trust the model.
- **Trade-off:** the model sometimes does work that code later overrides, and the rules need
  their own tests. In return the policy cannot be talked around by ticket text.
- **Evidence:** on the dev split no guardrail had to act (the model proposed the safe outcome on
  all 8 high-risk tickets and both injections), so that run alone proves little. The live demo
  `scripts/guardrail_demo.py` rewrote the model's answer to AUTO_RESOLVED on a restricted-access
  ticket, a phishing ticket and a ticket with a password in the steps: G2, G1 and G6 overrode all
  three (3 of 3, $0.0365).

## 2. Structured output through a tool call plus validation (ADR-005, ADR-022)
- **Choice:** each agent returns its result by calling a tool whose input schema comes from a
  Pydantic model, and the result is validated; on an error the model is shown the error and
  retries (at most twice).
- **Alternative:** ask for JSON in free text and parse it.
- **Trade-off:** a valid answer can still be a wrong one, which is why there are evals. A live
  finding changed the design: the larger model (`claude-sonnet-5-5`) refuses a forced tool
  choice (HTTP 400), so the resolver uses automatic tool choice and the retry loop covers a
  missing call.
- **Evidence:** schema validity 24 of 24 on dev (every ticket ended with a valid classification and resolution).

## 3. A coordinator and three narrow subagents (ADR-006)
- **Choice:** classifier, diagnostics and resolver each get only the information they need, and
  the coordinator hands facts over as structured data.
- **Alternative:** one agent with all tools and the whole conversation.
- **Trade-off:** more model calls and more handoff code, in exchange for small prompts, tests per
  agent, and a cheaper model (Haiku) for the easy classification step.
- **Evidence:** the full pipeline costs about $0.0096 per ticket on average ($0.2298 for 24 tickets) and the median ticket takes
  about 6 seconds. Each agent's system prompt is cached, and the cacheable part was reused
  91% to 96% of the time (classifier 91%, diagnostics 95%, resolver 96%).

## 4. Diagnostics can only read (ADR-014)
- **Choice:** the model sees five read-only tools. The two tools that change anything,
  `update_ticket` and `add_comment`, are called only by the coordinator's commit step, after the
  guardrails.
- **Alternative:** hand the model every tool and ask it to be careful.
- **Trade-off:** a little more coordinator code. In return, text hidden in a ticket cannot make
  the model change a record, because the model has no such tool, and a pre-tool check also stops
  it from looking up anyone but the requester.
- **Evidence:** 0 false auto-resolves on dev; the 2 injection tickets were both flagged and both
  ended with a human.

## 5. Facts are assembled by code, not summarised by the model (ADR-015)
- **Choice:** code builds the `Facts` bundle (user, access check, knowledge-base matches) from
  the recorded tool results.
- **Alternative:** let the model summarise what the tools returned.
- **Trade-off:** the model never "explains" the facts in its own words, so the facts are rigid.
  In return the guardrails and the audit log rest on data that cannot be hallucinated.
- **Evidence:** high-risk recall 8 of 8 on dev, and every guardrail decision can be traced to a
  recorded tool call. A Day 11 improvement (ADR-025) also makes each non-automatic result say
  which rule applied, after reading two real runs showed empty reasons.

## 6. A narrow LLM interface with a real and a fake client (ADR-016)
- **Choice:** the agents talk to a small `LLMClient` interface; tests use a scripted fake.
- **Alternative:** call the SDK directly everywhere.
- **Trade-off:** one more abstraction to maintain, but retries, usage and cost are counted in one
  place, and the unit tests never touch the network.
- **Evidence:** 704 offline tests run in about two minutes at no cost, while a full dev eval
  against the real API costs about $0.23 and the cost reported by the runner matches the audit
  log to the cent.
