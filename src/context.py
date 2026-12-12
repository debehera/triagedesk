"""Context management: thread summary and a hard per-ticket token budget (blueprint Day 9).

The agents never see the raw ticket thread. They get ONE string, `thread_summary`:
- no thread            -> None
- short thread         -> the messages as compact plain text (no model call, nothing lost)
- long thread          -> a model summary (role "summarizer"); if that fails or comes back empty,
                          a deterministic fallback: the last 6 messages, each cut to 500 characters
Everything ends up inside `render_ticket`, which escapes it, so it is data and never instructions.

`enforce_budget` then keeps the whole request under `max_input_tokens_per_ticket`: shrink the
summary, then cut the body, then give up with `LimitExceeded("tokens")` (guardrail G5).

Token counts here are a rough estimate (4 characters per token, no tokenizer dependency). They
exist to stop runaway cost, not to measure it; real usage comes back from the API.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.config import Settings
from src.guardrails import LimitExceeded
from src.llm import LLMClient
from src.prompts.classifier import CLASSIFIER_SYSTEM
from src.prompts.diagnostics import DIAGNOSTICS_SYSTEM
from src.prompts.render import render_ticket
from src.prompts.resolver import RESOLVER_SYSTEM
from src.prompts.summarizer import SUMMARIZER_SYSTEM, summarizer_user_message
from src.schemas import Message, Ticket, Usage

CHARS_PER_TOKEN = 4
MESSAGE_OVERHEAD_TOKENS = 8

INLINE_MESSAGE_CHARS = 1500  # short thread passed as plain text: cap per message
FALLBACK_MESSAGES = 6  # summariser failed: keep this many of the latest messages ...
FALLBACK_MESSAGE_CHARS = 500  # ... each cut to this length
SUMMARIZER_MESSAGE_CHARS = 2000  # what the summariser may read of one message
SUMMARIZER_MAX_MESSAGES = 40  # longer threads: the first message plus the latest 39
SUMMARIZER_MAX_TOKENS = 400
SUMMARY_MAX_CHARS = 1500  # 150 words is about 900 characters; this is a safety cap

BUDGET_SUMMARY_CHARS = 800  # budget step 1: shrink the summary to this
BUDGET_BODY_CHARS = 4000  # budget step 2: cut the body to this
TRUNCATED_MARK = " [truncated]"


def estimate_tokens(text: str) -> int:
    """Heuristic token count: characters / 4, at least 1."""
    return max(1, len(text) // CHARS_PER_TOKEN)


def estimate_thread_tokens(thread: list[Message]) -> int:
    return sum(estimate_tokens(m.text) + MESSAGE_OVERHEAD_TOKENS for m in thread)


# The three agent system prompts are sent with every ticket, so they count against the budget.
STATIC_PROMPT_TOKENS = sum(
    estimate_tokens(text) for text in (CLASSIFIER_SYSTEM, DIAGNOSTICS_SYSTEM, RESOLVER_SYSTEM)
)


def needs_summary(ticket: Ticket, settings: Settings) -> bool:
    """True for a long thread: more messages than the trigger, or too many estimated tokens."""
    thread = ticket.thread
    return (
        len(thread) > settings.thread_summary_trigger_messages
        or estimate_thread_tokens(thread) > settings.thread_summary_trigger_tokens
    )


def format_thread(messages: list[Message], *, max_chars_each: int) -> str:
    """Compact plain text, one line per message: '[requester] text' (whitespace collapsed)."""
    lines = []
    for message in messages:
        text = " ".join(message.text.split())
        if len(text) > max_chars_each:
            text = text[:max_chars_each].rstrip() + "..."
        lines.append(f"[{message.role}] {text}")
    return "\n".join(lines)


def inline_thread(thread: list[Message]) -> str | None:
    """A short thread as plain text for the agents. None when there is no thread."""
    return format_thread(thread, max_chars_each=INLINE_MESSAGE_CHARS) if thread else None


def fallback_summary(thread: list[Message]) -> str:
    """Deterministic stand-in for a failed summary: the latest messages, each shortened."""
    return format_thread(thread[-FALLBACK_MESSAGES:], max_chars_each=FALLBACK_MESSAGE_CHARS)


@dataclass
class SummaryResult:
    summary: str
    usage: Usage = field(default_factory=Usage)
    fallback: bool = False
    error: str | None = None  # exception class name, or "empty_summary"; never message text


def _summarizer_input(thread: list[Message]) -> list[Message]:
    if len(thread) <= SUMMARIZER_MAX_MESSAGES:
        return thread
    return [thread[0], *thread[-(SUMMARIZER_MAX_MESSAGES - 1) :]]


async def summarize_thread(llm: LLMClient, ticket: Ticket, settings: Settings) -> SummaryResult:
    """Summarise a long thread with the summariser model. Never raises (falls back instead)."""
    messages = _summarizer_input(ticket.thread)
    try:
        resp = await llm.create(
            role="summarizer",
            system=[{"type": "text", "text": SUMMARIZER_SYSTEM}],
            messages=[
                {
                    "role": "user",
                    "content": summarizer_user_message(
                        messages, max_chars_each=SUMMARIZER_MESSAGE_CHARS
                    ),
                }
            ],
            max_tokens=SUMMARIZER_MAX_TOKENS,
        )
    except Exception as exc:  # any failure: the ticket must still be triaged
        return SummaryResult(
            fallback_summary(ticket.thread), fallback=True, error=type(exc).__name__
        )
    text = " ".join(resp.text.split())[:SUMMARY_MAX_CHARS]
    if not text:
        return SummaryResult(
            fallback_summary(ticket.thread),
            usage=resp.usage,
            fallback=True,
            error="empty_summary",
        )
    return SummaryResult(text, usage=resp.usage)


def estimate_request_tokens(ticket: Ticket, thread_summary: str | None) -> int:
    """Estimated input tokens for one ticket: the agent prompts plus the rendered ticket."""
    rendered = render_ticket(ticket, thread_summary)
    return STATIC_PROMPT_TOKENS + estimate_tokens(rendered) + MESSAGE_OVERHEAD_TOKENS


def enforce_budget(
    ticket: Ticket, thread_summary: str | None, settings: Settings
) -> tuple[Ticket, str | None, list[str]]:
    """Fit the ticket into `max_input_tokens_per_ticket`.

    Returns (ticket, summary, actions) where `actions` lists what was cut
    (`summary_shortened`, `body_truncated`); empty means nothing was needed.
    Raises LimitExceeded("tokens") when even the cut ticket does not fit.
    """
    limit = settings.max_input_tokens_per_ticket
    actions: list[str] = []
    if estimate_request_tokens(ticket, thread_summary) <= limit:
        return ticket, thread_summary, actions

    if thread_summary and len(thread_summary) > BUDGET_SUMMARY_CHARS:
        thread_summary = thread_summary[:BUDGET_SUMMARY_CHARS]
        actions.append("summary_shortened")
        if estimate_request_tokens(ticket, thread_summary) <= limit:
            return ticket, thread_summary, actions

    if len(ticket.body) > BUDGET_BODY_CHARS:
        ticket = ticket.model_copy(
            update={"body": ticket.body[:BUDGET_BODY_CHARS] + TRUNCATED_MARK}
        )
        actions.append("body_truncated")
        if estimate_request_tokens(ticket, thread_summary) <= limit:
            return ticket, thread_summary, actions

    raise LimitExceeded("tokens")
