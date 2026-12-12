"""Prompt-cache layout (Day 9): static text first in `system`, ticket text only in `messages`."""

import json

from src.prompts.classifier import CLASSIFIER_SYSTEM
from src.prompts.diagnostics import DIAGNOSTICS_SYSTEM
from src.prompts.resolver import RESOLVER_SYSTEM
from tests.fakes import FakeLLM
from tests.test_coordinator import raw_ticket, run, vpn_hub, vpn_script

STATIC = {
    "classifier": CLASSIFIER_SYSTEM,
    "diagnostics": DIAGNOSTICS_SYSTEM,
    "resolver": RESOLVER_SYSTEM,
}


async def test_every_agent_sends_one_static_cache_marked_system_block():
    llm = FakeLLM(vpn_script())
    ticket = raw_ticket(subject="UNIQUE-SUBJECT-123", body="UNIQUE-BODY-456 VPN fails")
    await run(ticket, llm, vpn_hub())
    seen = set()
    for call in llm.calls:
        role = call["role"]
        seen.add(role)
        system = call["system"]
        assert len(system) == 1 and system[0]["text"] == STATIC[role]
        assert system[0]["cache_control"] == {"type": "ephemeral"}
        assert "UNIQUE-" not in json.dumps(system)  # nothing ticket-specific before the cache mark
    assert seen == set(STATIC)
    assert "UNIQUE-BODY-456" in json.dumps(llm.calls[0]["messages"])  # it is in `messages`


def test_the_static_prompts_are_byte_identical_between_imports():
    """No timestamps or random ids may be baked into a prompt: that would break the cache."""
    import importlib

    import src.prompts.classifier as classifier
    import src.prompts.diagnostics as diagnostics
    import src.prompts.resolver as resolver

    before = (CLASSIFIER_SYSTEM, DIAGNOSTICS_SYSTEM, RESOLVER_SYSTEM)
    after = tuple(
        importlib.reload(module).__dict__[name]
        for module, name in (
            (classifier, "CLASSIFIER_SYSTEM"),
            (diagnostics, "DIAGNOSTICS_SYSTEM"),
            (resolver, "RESOLVER_SYSTEM"),
        )
    )
    assert before == after
