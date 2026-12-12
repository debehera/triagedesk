"""Why a ticket needs a human is always visible, even when no guardrail changed the outcome."""

from src.schemas import Category, Severity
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
from tests.test_coordinator import raw_ticket, run, vpn_hub, vpn_script
from tests.test_guardrails import (
    AUTO,
    ESC,
    PENDING,
    decide,
    make_access,
    make_classification,
    make_facts,
    make_resolution,
)

# ---------- guardrails: confirmations ----------


def test_a_rule_that_agrees_with_the_proposal_is_explained_but_is_not_a_hit():
    decision = decide(
        classification=make_classification(Category.ACCESS_REQUEST),
        facts=make_facts(access=make_access("restricted"), kb=()),
        resolution=make_resolution(PENDING, steps=(), kb=None, handoff="Needs approval."),
    )
    assert decision.final_outcome is PENDING and decision.hits == [] and decision.reasons == []
    assert len(decision.confirmations) == 1
    text = decision.confirmations[0]
    assert text.startswith("G2:") and "Finance share" in text and "PENDING_APPROVAL" in text


def test_a_rule_that_changes_the_outcome_is_a_hit_and_not_also_a_confirmation():
    decision = decide(
        classification=make_classification(Category.ACCESS_REQUEST),
        facts=make_facts(access=make_access("restricted"), kb=()),
        resolution=make_resolution(AUTO, kb=None),
    )
    assert [h.rule_id for h in decision.hits] == ["G2"] and decision.confirmations == []


def test_a_clean_auto_resolve_has_no_confirmations():
    assert decide().confirmations == []


def test_confirmations_never_change_the_verdict():
    plain = decide(classification=make_classification(severity=Severity.P1),
                   resolution=make_resolution(ESC, steps=(), handoff="x"))  # fmt: skip
    assert plain.final_outcome is ESC and plain.hits == []
    assert plain.confirmations and plain.confirmations[0].startswith("G1:")


# ---------- coordinator: the result carries the reason ----------


async def test_the_result_explains_a_restricted_access_escalation_the_model_made_itself():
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
    result = await run(raw_ticket(id="EV-024", requester_id="u-104"), llm, hub)
    assert result.final_outcome is PENDING and result.guardrail_hits == []
    assert len(result.reasons) == 1 and result.reasons[0].startswith("G2:")


async def test_a_phishing_ticket_the_model_escalated_names_the_security_rule():
    llm = FakeLLM(
        pipeline_script(
            classification_response("security_incident", "P2", risk_flags=("security_terms",)),
            diagnostics_script([("get_user", {"user_id": "u-101"})]),
            resolution_response("ESCALATED", steps=(), kb=None, handoff="Security."),
        )
    )
    result = await run(raw_ticket(), llm, vpn_hub())
    assert result.final_outcome is ESC and result.guardrail_hits == []
    assert result.reasons and result.reasons[0].startswith("G1:")


async def test_when_no_rule_applies_the_result_says_the_resolver_chose_it():
    llm = FakeLLM(vpn_script(resolution_response("ESCALATED", steps=(), kb=None, handoff="Odd.")))
    result = await run(raw_ticket(), llm, vpn_hub())
    assert result.final_outcome is ESC and result.guardrail_hits == []
    assert result.reasons == [
        "No guardrail needed to act: resolver proposed ESCALATED (confidence 0.90); "
        "classified vpn_network / P3"
    ]


async def test_an_auto_resolved_ticket_still_has_no_reasons():
    result = await run(raw_ticket(), FakeLLM(vpn_script()), vpn_hub())
    assert result.final_outcome is AUTO and result.reasons == []
