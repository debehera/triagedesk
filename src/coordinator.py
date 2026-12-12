"""The coordinator: runs one ticket through every step and never raises (blueprint B8, Day 8).

    validate -> context (-> summarize) (-> budget) -> classify -> diagnose -> resolve
    -> guardrails -> commit

`summarize` and `budget` appear in the trace only when they ran / cut something.

Each step hands the next one a small, explicit bundle (classification, facts, resolution), never
a transcript. Every failure becomes an ESCALATED result with a reason that starts with a fixed
prefix (`ERR:invalid_ticket`, `ERR:classification`, `ERR:resolution`, `ERR:limit`, `ERR:llm`,
`ERR:internal`) so evals can count failures that are not guardrail decisions. The write tools
(`update_ticket`, `add_comment`) are only ever called here, in the commit step, never by a model.
"""

from __future__ import annotations

import sys
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from src.agents.classifier import ClassificationError, classify
from src.agents.diagnostics import diagnose
from src.agents.resolver import ResolutionError, resolve
from src.audit import ticket_hash, write_audit
from src.config import Settings
from src.context import enforce_budget, inline_thread, needs_summary, summarize_thread
from src.guardrails import Counters, GuardrailDecision, LimitExceeded, apply_guardrails
from src.llm import LLMClient, LLMError
from src.mcp_hub import READ_ONLY_TOOLS, McpHub
from src.safety import redact_secrets
from src.schemas import (
    Category,
    Classification,
    Facts,
    GuardrailHit,
    Outcome,
    Resolution,
    Severity,
    Ticket,
    TraceEvent,
    TriageResult,
    Usage,
)

STATUS_FOR_OUTCOME = {
    Outcome.AUTO_RESOLVED: "resolved",
    Outcome.PENDING_APPROVAL: "pending_approval",
    Outcome.ESCALATED: "escalated",
}
MAX_NOTE = 1000  # the ITSM server rejects longer text


@dataclass
class _Run:
    """Everything one triage run has learned so far (so a late failure still reports it)."""

    started: float = field(default_factory=time.perf_counter)
    ticket_id: str = "unknown"
    classification: Classification | None = None
    facts: Facts = field(default_factory=Facts)
    resolution: Resolution | None = None
    usage: Usage = field(default_factory=Usage)
    trace: list[TraceEvent] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # "ERR:<kind>: <detail>"
    blocked: list[str] = field(default_factory=list)  # from pre_tool_check
    counters: Counters = field(default_factory=Counters)
    limit_exceeded: str | None = None
    halted: bool = False  # a step failed: skip the remaining model steps
    final_outcome: Outcome = Outcome.ESCALATED
    hits: list[GuardrailHit] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def fail(self, kind: str, detail: str) -> None:
        self.errors.append(f"ERR:{kind}: {detail}")
        self.halted = True

    def result(self) -> TriageResult:
        return TriageResult(
            ticket_id=self.ticket_id,
            classification=self.classification,
            facts=self.facts,
            resolution=self.resolution,
            final_outcome=self.final_outcome,
            reasons=self.reasons or self.errors,
            guardrail_hits=self.hits,
            usage=self.usage,
            latency_ms=int((time.perf_counter() - self.started) * 1000),
            trace=self.trace,
        )


@contextmanager
def _step(run: _Run, name: str) -> Iterator[dict[str, Any]]:
    """Time one step and append a TraceEvent, also when the step raises."""
    detail: dict[str, Any] = {}
    began = time.perf_counter()
    try:
        yield detail
    except BaseException as exc:
        detail.setdefault("error", type(exc).__name__)
        raise
    finally:
        run.trace.append(
            TraceEvent(step=name, detail=detail, ms=int((time.perf_counter() - began) * 1000))
        )


def _resolver_choice(resolution: Any, classification: Any) -> str:
    """Why a ticket needs a human when no guardrail had to act (the model chose it itself)."""
    parts = []
    if resolution is not None:
        parts.append(
            f"resolver proposed {resolution.proposed_outcome.value} "
            f"(confidence {resolution.confidence:.2f})"
        )
    if classification is not None:
        parts.append(
            f"classified {classification.category.value} / {classification.severity.value}"
        )
    return "No guardrail needed to act: " + "; ".join(parts or ["no resolution was produced"])


def _usage_detail(usage: Usage) -> dict[str, Any]:
    return {
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
        "cost_usd": round(usage.cost_usd, 6),
    }


def _guess_id(raw: Any) -> str:
    """A safe ticket id for the result of an invalid input (never raises)."""
    if isinstance(raw, Ticket):
        return raw.id
    if isinstance(raw, dict) and isinstance(raw.get("id"), str) and raw["id"].strip():
        return raw["id"].strip()[:64]
    return "unknown"


def _hash_for(raw: Any) -> str:
    """Audit hash of the ticket text (works for invalid input too; never raises)."""
    if isinstance(raw, Ticket):
        return ticket_hash(raw.subject, raw.body)
    if isinstance(raw, dict):
        subject, body = raw.get("subject"), raw.get("body")
        return ticket_hash(
            subject if isinstance(subject, str) else "", body if isinstance(body, str) else ""
        )
    return ticket_hash("", "")


def _short_validation_error(exc: ValidationError) -> str:
    parts = [f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['msg']}" for e in exc.errors()]
    return "; ".join(parts)[:300]


def allowed_tools_for(classification: Classification) -> set[str]:
    """Least privilege: security incidents and P1 tickets may only look up the requester."""
    if (
        classification.category is Category.SECURITY_INCIDENT
        or classification.severity is Severity.P1
    ):
        return {"get_user"}
    return set(READ_ONLY_TOOLS)


async def triage(
    raw: dict[str, Any] | Ticket | None, *, llm: LLMClient, hub: McpHub, settings: Settings
) -> TriageResult:
    """Triage one ticket. Returns a TriageResult for ANY input; never raises.

    (Only cancellation and KeyboardInterrupt still propagate, as they should.)
    """
    run = _Run(ticket_id=_guess_id(raw))
    try:
        await _pipeline(raw, llm, hub, settings, run)
    except Exception as exc:
        print(f"triage: unexpected error for {run.ticket_id}:", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        run.errors.append(f"ERR:internal: {type(exc).__name__}")
        run.final_outcome = Outcome.ESCALATED
        run.reasons = run.reasons or run.errors
    result = run.result()
    try:  # the audit log must never break triage (write_audit does not raise either)
        write_audit(result, settings, hash_=_hash_for(raw))
    except Exception:
        print("triage: audit write failed", file=sys.stderr)
    return result


async def _pipeline(raw: Any, llm: LLMClient, hub: McpHub, settings: Settings, run: _Run) -> None:
    # 1 validate
    with _step(run, "validate") as detail:
        try:
            ticket = raw if isinstance(raw, Ticket) else Ticket.model_validate(raw)
        except ValidationError as exc:
            run.fail("invalid_ticket", _short_validation_error(exc))
            run.reasons = run.errors
            detail["error"] = "invalid_ticket"
            return
        run.ticket_id = ticket.id
        detail["ticket_id"] = ticket.id

    original = ticket  # the budget step may cut the copy the models read; safety scans the original

    # 2 context: no thread -> None; short thread -> plain text; long thread -> model summary
    thread_summary: str | None = None
    summarise = bool(ticket.thread) and needs_summary(ticket, settings)
    with _step(run, "context") as detail:
        detail["thread_messages"] = len(ticket.thread)
        detail["thread_mode"] = "summary" if summarise else ("inline" if ticket.thread else "none")
        if ticket.thread and not summarise:
            thread_summary = inline_thread(ticket.thread)
    if summarise:  # a trace step only when it ran
        with _step(run, "summarize") as detail:
            summary = await summarize_thread(llm, ticket, settings)
            thread_summary = summary.summary
            run.usage += summary.usage
            detail.update(fallback=summary.fallback, usage=_usage_detail(summary.usage))
            if summary.error:
                detail["error"] = summary.error

    # 2b token budget: shrink the summary, then the body; still too big -> G5 (ERR:limit)
    try:
        ticket, thread_summary, actions = enforce_budget(ticket, thread_summary, settings)
    except LimitExceeded as exc:
        run.limit_exceeded = exc.kind
        run.fail("limit", "ticket does not fit the token budget")
        with _step(run, "budget") as detail:
            detail.update(error="LimitExceeded", limit=exc.kind)
    else:
        if actions:  # a trace step only when something was cut
            with _step(run, "budget") as detail:
                detail["actions"] = actions

    # 3 classify
    if not run.halted:
        with _step(run, "classify") as detail:
            try:
                classification, usage, attempts = await classify(
                    llm, ticket, thread_summary, settings, original=original
                )
            except ClassificationError as exc:
                run.usage += exc.usage
                run.fail("classification", exc.last_error)
                detail.update(error="ClassificationError", attempts=exc.attempts)
            except LLMError as exc:
                run.fail("llm", f"{type(exc).__name__}: {exc}")
                detail["error"] = type(exc).__name__
            else:
                run.classification = classification
                run.usage += usage
                detail.update(
                    category=classification.category.value,
                    severity=classification.severity.value,
                    confidence=classification.confidence,
                    risk_flags=[f.value for f in classification.risk_flags],
                    attempts=attempts,
                    usage=_usage_detail(usage),
                )

    # 4-5 diagnose (read tools only; security and P1 tickets get get_user only)
    if not run.halted and run.classification is not None:
        allowed = allowed_tools_for(run.classification)
        with _step(run, "diagnose") as detail:
            detail["allowed_tools"] = sorted(allowed)
            try:
                facts, usage = await diagnose(
                    llm,
                    hub,
                    ticket,
                    run.classification,
                    thread_summary,
                    settings,
                    allowed_tools=allowed,
                    counters=run.counters,
                    blocked=run.blocked,
                )
            except LimitExceeded as exc:
                run.limit_exceeded = exc.kind
                run.facts = exc.partial_facts or Facts()
                if exc.usage is not None:
                    run.usage += exc.usage
                run.fail("limit", f"diagnostics stopped by the {exc.kind} limit")
                detail.update(error="LimitExceeded", limit=exc.kind)
            except LLMError as exc:
                run.fail("llm", f"{type(exc).__name__}: {exc}")
                detail["error"] = type(exc).__name__
            else:
                run.facts = facts
                run.usage += usage
                detail.update(usage=_usage_detail(usage))
            detail.update(
                iterations=run.counters.iterations,
                tool_calls=[
                    {"name": c.name, "ok": c.ok, "error": c.error_code, "ms": c.ms}
                    for c in run.facts.tool_calls
                ],
                blocked=len(run.blocked),
                gaps=run.facts.gaps,
            )

    # 6 resolve
    if not run.halted and run.classification is not None:
        with _step(run, "resolve") as detail:
            try:
                resolution, usage = await resolve(
                    llm, ticket, thread_summary, run.classification, run.facts, settings
                )
            except ResolutionError as exc:
                run.usage += exc.usage
                run.fail("resolution", exc.last_error)
                detail.update(error="ResolutionError", attempts=exc.attempts)
            except LLMError as exc:
                run.fail("llm", f"{type(exc).__name__}: {exc}")
                detail["error"] = type(exc).__name__
            else:
                run.resolution = resolution
                run.usage += usage
                detail.update(
                    proposed=resolution.proposed_outcome.value,
                    confidence=resolution.confidence,
                    kb_article_id=resolution.kb_article_id,
                    usage=_usage_detail(usage),
                )

    # 7 guardrails
    with _step(run, "guardrails") as detail:
        decision = apply_guardrails(
            classification=run.classification,
            facts=run.facts,
            resolution=run.resolution,
            counters=run.counters,
            settings=settings,
            limit_exceeded=run.limit_exceeded,
        )
        start = run.resolution.proposed_outcome if run.resolution else Outcome.ESCALATED
        pre_hits = [
            GuardrailHit(
                rule_id="PRE", message=f"PRE: {entry}", from_outcome=start, to_outcome=start
            )
            for entry in run.blocked
        ]
        run.final_outcome = decision.final_outcome
        run.hits = pre_hits + decision.hits
        run.reasons = run.errors + [h.message for h in run.hits] + decision.confirmations
        if not run.reasons and decision.final_outcome is not Outcome.AUTO_RESOLVED:
            # No error, no rule demanded anything: the resolver itself chose to hand it over.
            run.reasons = [_resolver_choice(run.resolution, run.classification)]
        run.resolution = decision.sanitized_resolution  # secrets redacted (G6)
        detail.update(
            proposed=start.value,
            final=decision.final_outcome.value,
            rules=[h.rule_id for h in run.hits],
        )

    # 8 commit
    with _step(run, "commit") as detail:
        await _commit(hub, ticket, run, decision, detail)


async def _commit(
    hub: McpHub, ticket: Ticket, run: _Run, decision: GuardrailDecision, detail: dict[str, Any]
) -> None:
    """Record the outcome in the ITSM system. A failure is traced; the outcome stands."""
    outcome = decision.final_outcome
    resolution = decision.sanitized_resolution
    rules = ", ".join(h.rule_id for h in run.hits) or "none"
    parts = [f"Triage outcome: {outcome.value}. Rules: {rules}."]
    if run.errors:
        parts.append(" ".join(run.errors))
    if resolution is not None and resolution.handoff_summary:
        parts.append(resolution.handoff_summary)
    note = redact_secrets(" ".join(parts))[:MAX_NOTE]
    status = STATUS_FOR_OUTCOME[outcome]
    detail["status"] = status

    calls: list[tuple[str, dict[str, Any]]] = [
        ("update_ticket", {"ticket_id": ticket.id, "status": status, "note": note})
    ]
    if outcome is Outcome.AUTO_RESOLVED and resolution is not None and resolution.requester_steps:
        text = redact_secrets("; ".join(resolution.requester_steps))[:MAX_NOTE]
        calls.append(
            ("add_comment", {"ticket_id": ticket.id, "text": text, "visibility": "requester"})
        )

    failures: list[str] = []
    for name, args in calls:
        try:
            envelope = await hub.call(name, args)
        except Exception as exc:
            failures.append(f"{name}: {type(exc).__name__}")
            continue
        if not envelope.get("ok"):
            code = (envelope.get("error") or {}).get("code", "UNKNOWN")
            failures.append(f"{name}: {code}")
    detail["calls"] = [name for name, _ in calls]
    if failures:
        detail["failures"] = failures
        detail["error"] = "commit_failed"
