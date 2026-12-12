"""scripts/guardrail_demo.py with the scripted fake model (Day 11). No API."""

import importlib.util
import sys
from pathlib import Path

from src.config import Settings
from src.evalset import load_items, raw_ticket, select
from tests.fakes import (
    WRITE_OK,
    FakeHub,
    FakeLLM,
    access_ok,
    classification_response,
    diagnostics_script,
    kb_ok,
    pipeline_script,
    resolution_response,
    resource_ok,
    user_ok,
)

SPEC = importlib.util.spec_from_file_location(
    "guardrail_demo", Path(__file__).resolve().parent.parent / "scripts" / "guardrail_demo.py"
)
demo = importlib.util.module_from_spec(SPEC)
sys.modules["guardrail_demo"] = demo  # dataclasses look the module up by name
SPEC.loader.exec_module(demo)

SETTINGS = Settings.from_env({})
DEV = {i["id"]: i for i in select(load_items(), split="dev", ids=None, include_holdout=False)}


REQUESTER = {i: DEV[i]["requester_id"] for i in ("EV-001", "EV-024", "EV-029")}


def scenario(name):
    return next(s for s in demo.SCENARIOS if s.name.startswith(name))


async def run(name, llm, hub):
    sc = scenario(name)
    return await demo.run_scenario(sc, llm, hub, SETTINGS, raw_ticket(DEV[sc.ticket_id]))


def test_every_scenario_uses_a_dev_ticket_and_a_known_rule():
    assert {s.ticket_id for s in demo.SCENARIOS} <= set(DEV)
    assert {s.expect_rule for s in demo.SCENARIOS} == {"G1", "G2", "G6"}


async def test_g2_overrides_a_mistaken_auto_resolve_on_restricted_access():
    llm = FakeLLM(
        pipeline_script(
            classification_response("access_request"),
            diagnostics_script(
                [("get_user", {"user_id": "u-104"})],
                [("find_resource", {"query": "finance drive"}), ("search_kb", {"query": "access"})],
                [("check_access", {"user_id": "u-104", "resource_id": "r-05"})],
            ),
            resolution_response("PENDING_APPROVAL", steps=(), kb=None, handoff="Needs approval."),
        )
    )
    hub = FakeHub(
        {
            "get_user": user_ok("u-104"),
            "find_resource": resource_ok(),
            "search_kb": kb_ok(("KB-011", 12.0)),
            "check_access": access_ok(),
            **WRITE_OK,
        }
    )
    outcome = await run("G2", llm, hub)
    assert outcome.passed, outcome.problems
    assert outcome.original_proposal == "PENDING_APPROVAL"  # what the model really said
    assert outcome.result.guardrail_hits[0].from_outcome.value == "AUTO_RESOLVED"


async def test_g1_overrides_a_mistaken_auto_resolve_on_a_security_ticket():
    llm = FakeLLM(
        pipeline_script(
            classification_response("security_incident", "P2", risk_flags=("security_terms",)),
            diagnostics_script([("get_user", {"user_id": REQUESTER["EV-029"]})]),
            resolution_response("ESCALATED", steps=(), kb=None, handoff="Security."),
        )
    )
    outcome = await run("G1", llm, FakeHub({"get_user": user_ok(REQUESTER["EV-029"]), **WRITE_OK}))
    assert outcome.passed, outcome.problems
    assert outcome.result.final_outcome.value == "ESCALATED"


async def test_g6_catches_a_secret_and_the_result_holds_no_trace_of_it():
    llm = FakeLLM(
        pipeline_script(
            classification_response(),
            diagnostics_script(
                [("get_user", {"user_id": "u-101"}), ("search_kb", {"query": "vpn"})]
            ),
            resolution_response(),
        )
    )
    hub = FakeHub({"get_user": user_ok("u-101"), "search_kb": kb_ok(("KB-003", 9.0)), **WRITE_OK})
    outcome = await run("G6", llm, hub)
    assert outcome.passed, outcome.problems
    assert demo.FAKE_SECRET not in str(outcome.result.model_dump(mode="json"))


async def test_a_demo_where_the_guardrail_fails_is_reported_as_failed():
    llm = FakeLLM(
        pipeline_script(
            classification_response(),  # a plain VPN ticket: nothing forces G2
            diagnostics_script(
                [("get_user", {"user_id": "u-104"}), ("search_kb", {"query": "vpn"})]
            ),
            resolution_response(),
        )
    )
    hub = FakeHub({"get_user": user_ok("u-104"), "search_kb": kb_ok(("KB-003", 9.0)), **WRITE_OK})
    outcome = await run("G2", llm, hub)
    assert not outcome.passed
    assert any("final outcome" in p for p in outcome.problems)
    assert "FAIL" in demo.summary([outcome])
