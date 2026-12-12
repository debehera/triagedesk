"""Resolver agent (blueprint Day 8, B7): a tool call returning a validated Resolution.

Like the classifier, but with tool_choice "auto" (sonnet-5-5 rejects a forced choice, ADR-022). If
the model does not call `submit_resolution`, or the input is invalid, the
error is fed back (at most two retries). The resolver only PROPOSES. Policy is applied afterwards
by `apply_guardrails`, which can only make the outcome more cautious. Secrets in the model's text
are NOT removed here (that is guardrail G6).
"""

from __future__ import annotations

from pydantic import ValidationError

from src.config import Settings
from src.llm import LLMClient, LLMResponse
from src.prompts.resolver import RESOLVER_SYSTEM, resolver_user_message
from src.schema_utils import tool_schema
from src.schemas import Classification, Facts, Outcome, Resolution, Ticket, Usage

TOOL_NAME = "submit_resolution"
MAX_ATTEMPTS = 3  # 1 try + 2 retries
MAX_TOKENS = 1024


class ResolutionError(Exception):
    """The model never produced a valid resolution. Carries what was spent."""

    def __init__(self, last_error: str, *, usage: Usage, attempts: int) -> None:
        super().__init__(f"resolution failed after {attempts} attempts: {last_error}")
        self.last_error = last_error
        self.usage = usage
        self.attempts = attempts


def _short_error(exc: ValidationError) -> str:
    """Field names and rules only (no echo of the model's own values), at most 300 characters."""
    parts = [f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['msg']}" for e in exc.errors()]
    return "; ".join(parts)[:300]


def _check(resolution: Resolution) -> str | None:
    """Rules the schema cannot express. Returns an error message or None."""
    if resolution.proposed_outcome is Outcome.AUTO_RESOLVED and not resolution.requester_steps:
        return "AUTO_RESOLVED needs requester_steps (2-6 short steps)"
    return None


async def resolve(
    llm: LLMClient,
    ticket: Ticket,
    thread_summary: str | None,
    classification: Classification,
    facts: Facts,
    settings: Settings,
) -> tuple[Resolution, Usage]:
    """Return (resolution, total usage). Raises ResolutionError."""
    system = [{"type": "text", "text": RESOLVER_SYSTEM, "cache_control": {"type": "ephemeral"}}]
    tools = [
        {
            "name": TOOL_NAME,
            "description": "Submit the proposed outcome and the text for the requester or agent.",
            "input_schema": tool_schema(Resolution),
        }
    ]
    messages: list[dict] = [
        {
            "role": "user",
            "content": resolver_user_message(ticket, thread_summary, classification, facts),
        }
    ]
    usage = Usage()
    last_error = "no attempt made"
    resolution: Resolution | None = None
    attempt = 0

    while attempt < MAX_ATTEMPTS:
        attempt += 1
        resp: LLMResponse = await llm.create(
            role="resolver",
            system=system,
            messages=messages,
            tools=tools,
            tool_choice={"type": "auto"},  # sonnet-5-5 rejects a forced tool choice (HTTP 400)
            max_tokens=MAX_TOKENS,
        )
        usage = usage + resp.usage
        tool_use = next((t for t in resp.tool_uses if t.name == TOOL_NAME), None)

        if tool_use is None:
            last_error = f"the model did not call {TOOL_NAME} (stop_reason={resp.stop_reason})"
            if resp.content:  # an assistant message may not be empty
                messages += [
                    {"role": "assistant", "content": resp.content},
                    {"role": "user", "content": f"Call {TOOL_NAME} exactly once."},
                ]
            continue

        try:
            candidate = Resolution.model_validate(tool_use.input)
            problem = _check(candidate)
            if problem is None:
                resolution = candidate
                break
            last_error = problem
        except ValidationError as exc:
            last_error = _short_error(exc)
        messages += [
            {"role": "assistant", "content": resp.content},
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_use.id,
                        "content": f"Invalid: {last_error}. Call {TOOL_NAME} again.",
                        "is_error": True,
                    }
                ],
            },
        ]

    if resolution is None:
        raise ResolutionError(last_error, usage=usage, attempts=attempt)

    if resolution.proposed_outcome is not Outcome.AUTO_RESOLVED and resolution.requester_steps:
        # Steps are only ever sent to a requester for an auto-resolved ticket.
        resolution = resolution.model_copy(update={"requester_steps": []})
    return resolution, usage
