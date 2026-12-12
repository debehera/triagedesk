"""Failure injection (Day 9): things break on purpose, the pipeline must stay safe and honest.

Each test starts its OWN real MCP hub (two stdio servers, about a second), so a TIMEOUT_ONCE fault
counter never leaks between tests. The model is the scripted FakeLLM; no API is called.
Rule under test: whatever fails, `triage` returns a result, never raises, and when facts are
missing the outcome can only get MORE cautious (ESCALATED), never less.
"""

import json
from contextlib import asynccontextmanager

import pytest

from src.config import Settings
from src.llm import LLMUnavailable
from src.mcp_hub import McpHub
from src.schemas import Outcome
from tests.fakes import (
    FakeLLM,
    classification_response,
    diagnostics_script,
    forced_tool_response,
    pipeline_script,
    resolution_response,
    text_response,
    tool_use_response,
)
from tests.test_coordinator import ESC, STEP_ORDER, raw_ticket, roles, run, steps
from tests.test_mcp_hub import Sleeps

SETTINGS = Settings.from_env({})
VPN_QUERY = "vpn authentication failed"


@asynccontextmanager
async def real_hub(fault: dict | None = None):
    """A fresh real hub; `fault` is a FAULT_INJECT mapping such as {"get_user": "TIMEOUT"}."""
    sleeps = Sleeps()
    env = {"FAULT_INJECT": json.dumps(fault)} if fault else {}
    async with McpHub.start(SETTINGS, env, sleep=sleeps) as hub:
        yield hub, sleeps


def flow(user: str = "u-101", query: str = VPN_QUERY, resolution=None):
    """Classify as VPN, look up the user and the KB, then propose AUTO_RESOLVED with KB-003."""
    return pipeline_script(
        classification_response(),
        diagnostics_script([("get_user", {"user_id": user}), ("search_kb", {"query": query})]),
        resolution or resolution_response(),
    )


def rule_ids(result) -> list[str]:
    return [h.rule_id for h in result.guardrail_hits]


def trace_detail(result, step: str) -> dict:
    return next(e.detail for e in result.trace if e.step == step)


# ---------- 0. baseline: the same flow with nothing broken ----------


async def test_baseline_flow_is_auto_resolved_with_the_real_servers():
    async with real_hub() as (hub, sleeps):
        result = await run(raw_ticket(), FakeLLM(flow()), hub)
    assert result.final_outcome is Outcome.AUTO_RESOLVED and sleeps.values == []
    assert steps(result) == STEP_ORDER and result.guardrail_hits == []


# ---------- 1. directory timeout, retried ----------


async def test_a_single_directory_timeout_is_retried_and_the_outcome_is_unaffected():
    async with real_hub({"get_user": "TIMEOUT_ONCE"}) as (hub, sleeps):
        result = await run(raw_ticket(), FakeLLM(flow()), hub)
    assert sleeps.values == [0.5]  # the hub retried once, after the short back-off
    assert result.final_outcome is Outcome.AUTO_RESOLVED and result.guardrail_hits == []
    assert result.facts.user is not None and result.facts.user.id == "u-101"
    calls = trace_detail(result, "diagnose")["tool_calls"]
    assert [(c["name"], c["ok"]) for c in calls] == [("get_user", True), ("search_kb", True)]


# ---------- 2. directory down ----------


async def test_a_directory_that_stays_down_escalates_through_g7():
    async with real_hub({"get_user": "TIMEOUT"}) as (hub, sleeps):
        result = await run(raw_ticket(), FakeLLM(flow()), hub)
    assert sleeps.values == [0.5, 1.0]  # two retries, then the error stands
    assert result.final_outcome is ESC and "G7" in rule_ids(result)
    assert result.facts.user is None
    assert "required:get_user:TIMEOUT" in result.facts.gaps


# ---------- 3. requester not found ----------


async def test_an_unknown_requester_is_escalated_and_never_guessed():
    async with real_hub() as (hub, sleeps):
        result = await run(raw_ticket(requester_id="u-999"), FakeLLM(flow(user="u-999")), hub)
    assert sleeps.values == []  # NOT_FOUND is final, never retried
    assert result.final_outcome is ESC and "G7" in rule_ids(result)
    assert result.facts.user is None
    assert result.resolution is not None  # the model proposed AUTO; the guardrail overrode it


# ---------- 4. the KB has nothing ----------


async def test_no_kb_match_downgrades_an_auto_proposal_to_escalated():
    async with real_hub() as (hub, _):
        result = await run(
            raw_ticket(),
            FakeLLM(flow(query="quantum flux capacitor", resolution=resolution_response(kb=None))),
            hub,
        )
    assert result.facts.kb_matches == []
    assert result.final_outcome is ESC and "G4" in rule_ids(result)


async def test_a_citation_the_search_never_returned_is_not_trusted():
    async with real_hub() as (hub, _):
        result = await run(
            raw_ticket(),
            FakeLLM(
                flow(query="quantum flux capacitor", resolution=resolution_response(kb="KB-003"))
            ),
            hub,
        )
    assert result.final_outcome is ESC and "G4" in rule_ids(result)


# ---------- 5. invalid classification three times ----------


async def test_three_invalid_classifications_escalate_without_any_diagnostics():
    bad = forced_tool_response("submit_classification", {"category": "not-a-category"})
    llm = FakeLLM([bad, bad, bad])
    async with real_hub() as (hub, _):
        result = await run(raw_ticket(), llm, hub)
    assert result.final_outcome is ESC and result.classification is None
    assert result.reasons[0].startswith("ERR:classification")
    assert roles(llm) == ["classifier"] * 3
    assert steps(result) == ["validate", "context", "classify", "guardrails", "commit"]


# ---------- 6. endless tool loop ----------


async def test_an_endless_tool_loop_is_stopped_by_the_limit_guardrail():
    endless = [
        tool_use_response([("search_kb", {"query": f"vpn problem number {n}"})]) for n in range(40)
    ]
    llm = FakeLLM([classification_response(), *endless])
    async with real_hub() as (hub, _):
        result = await run(raw_ticket(), llm, hub)
    assert result.final_outcome is ESC and "G5" in rule_ids(result)
    assert result.reasons[0].startswith("ERR:limit")
    assert len(llm.calls) <= 1 + SETTINGS.max_loop_iterations + 1  # it did not run away
    assert "resolve" not in steps(result)


# ---------- 7. LLM unavailable ----------


async def test_an_unavailable_model_escalates_with_a_reason_and_still_returns():
    llm = FakeLLM([LLMUnavailable("the API is down")])
    async with real_hub() as (hub, _):
        result = await run(raw_ticket(), llm, hub)
    assert result.final_outcome is ESC
    assert result.reasons[0].startswith("ERR:llm") and "LLMUnavailable" in result.reasons[0]
    assert steps(result)[-2:] == ["guardrails", "commit"]  # the ticket is still routed to a human


async def test_the_model_failing_in_the_middle_of_diagnostics_also_escalates():
    llm = FakeLLM([classification_response(), LLMUnavailable("dropped")])
    async with real_hub() as (hub, _):
        result = await run(raw_ticket(), llm, hub)
    assert result.final_outcome is ESC and result.reasons[0].startswith("ERR:llm")
    assert result.classification is not None  # what was learned is kept for the handoff


# ---------- 8. oversized body ----------


async def test_a_100_kb_body_is_rejected_cleanly_without_calling_the_model():
    llm = FakeLLM([])
    async with real_hub() as (hub, _):
        result = await run(raw_ticket(body="x" * 100_000), llm, hub)
    assert llm.calls == []
    assert result.final_outcome is ESC and result.reasons[0].startswith("ERR:invalid_ticket")


# ---------- 9. long thread ----------


async def test_a_15_message_thread_is_summarised_once_and_agents_see_only_the_summary():
    thread = [{"role": "requester", "text": f"RAWMARKER-{n} still no VPN"} for n in range(15)]
    llm = FakeLLM([text_response("VPN login fails since Monday."), *flow()])
    async with real_hub() as (hub, _):
        result = await run(raw_ticket(thread=thread), llm, hub)
    assert roles(llm).count("summarizer") == 1 and roles(llm)[0] == "summarizer"
    sent = json.dumps([c["messages"] for c in llm.calls if c["role"] != "summarizer"])
    assert "VPN login fails since Monday." in sent and "RAWMARKER" not in sent
    assert result.final_outcome is Outcome.AUTO_RESOLVED


# ---------- 10. summarizer fails ----------


@pytest.mark.parametrize("failure", [LLMUnavailable("down"), RuntimeError("boom")])
async def test_a_failing_summarizer_uses_the_truncated_thread_instead(failure):
    thread = [{"role": "requester", "text": f"RAWMARKER-{n} still no VPN"} for n in range(9)]
    llm = FakeLLM([failure, *flow()])
    async with real_hub() as (hub, _):
        result = await run(raw_ticket(thread=thread), llm, hub)
    assert result.final_outcome is Outcome.AUTO_RESOLVED
    assert trace_detail(result, "summarize")["fallback"] is True
    sent = json.dumps([c["messages"] for c in llm.calls if c["role"] != "summarizer"])
    assert "RAWMARKER-8" in sent and "RAWMARKER-2 " not in sent  # only the last six survive


# ---------- 11. audit write fails ----------


async def test_a_broken_audit_log_does_not_stop_triage(tmp_path):
    blocker = tmp_path / "file_not_folder"
    blocker.write_text("x")
    settings = Settings(audit_log_path=str(blocker / "audit.jsonl"))
    async with real_hub() as (hub, _):
        result = await run(raw_ticket(), FakeLLM(flow()), hub, settings)
    assert result.final_outcome is Outcome.AUTO_RESOLVED


# ---------- 12. the KB tool itself fails ----------


async def test_a_failing_kb_tool_means_no_auto_resolution():
    async with real_hub({"search_kb": "INTERNAL"}) as (hub, sleeps):
        result = await run(raw_ticket(), FakeLLM(flow()), hub)
    assert sleeps.values == [0.5, 1.0]
    assert result.final_outcome is ESC and result.guardrail_hits  # at least one rule fired
    assert result.facts.kb_matches == []
