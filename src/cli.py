"""Command line interface (Day 6: `classify`; Day 8: `triage` and `batch`).

python -m src.cli classify path/to/ticket.json
python -m src.cli triage path/to/ticket.json [--json] [--trace]
python -m src.cli batch evals/tickets.jsonl [--split dev] [--ids EV-001,EV-003] [--concurrency 2]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.agents.classifier import ClassificationError, classify
from src.config import Settings, get_settings
from src.coordinator import triage
from src.evalset import TICKETS_PATH, load_items, raw_ticket, select
from src.llm import AnthropicLLM, LLMBudgetExhausted, LLMClient, LLMError
from src.mcp_hub import McpHub
from src.schemas import Outcome, Ticket, TriageResult


async def run_classify(path: str, settings: Settings, llm: LLMClient | None = None) -> int:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        ticket = Ticket.model_validate(raw)
    except OSError as exc:
        print(f"Cannot read {path}: {exc.strerror}", file=sys.stderr)
        return 2
    except (json.JSONDecodeError, ValidationError) as exc:
        print(f"{path} is not a valid ticket: {exc}", file=sys.stderr)
        return 2

    try:
        client = llm or AnthropicLLM(settings)
        classification, usage, attempts = await classify(client, ticket, None, settings)
    except ClassificationError as exc:
        print(f"CLASSIFICATION FAILED: {exc}", file=sys.stderr)
        return 1
    except LLMError as exc:
        print(f"MODEL ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(classification.model_dump_json(indent=2))
    print(f"\nattempts: {attempts}")
    print(f"tokens in/out: {usage.input_tokens}/{usage.output_tokens}")
    print(f"cache read/write: {usage.cache_read_tokens}/{usage.cache_write_tokens}")
    print(f"cost: ${usage.cost_usd:.4f}")
    return 0


# ---------- triage (one ticket) ----------


def format_result(result: TriageResult, *, trace: bool = False) -> str:
    """A readable report of one triage result (the result holds no ticket text)."""
    lines = [f"Ticket {result.ticket_id}: {result.final_outcome.value}"]
    if result.classification is not None:
        c = result.classification
        flags = ", ".join(f.value for f in c.risk_flags) or "none"
        lines.append(
            f"Category: {c.category.value} / {c.severity.value} "
            f"(confidence {c.confidence:.2f}, flags: {flags})"
        )
    lines.append("Reasons:")
    lines += [f"  - {reason}" for reason in result.reasons] or ["  - (none)"]
    rules = ", ".join(h.rule_id for h in result.guardrail_hits) or "none"
    lines.append(f"Guardrails fired: {rules}")
    resolution = result.resolution
    if result.final_outcome is Outcome.AUTO_RESOLVED and resolution is not None:
        lines.append("Steps for the requester:")
        lines += [f"  {n}. {step}" for n, step in enumerate(resolution.requester_steps, 1)]
    if resolution is not None and resolution.handoff_summary:
        lines.append(f"Handoff summary: {resolution.handoff_summary}")
    u = result.usage
    lines.append(
        f"Tokens in/out: {u.input_tokens}/{u.output_tokens}   cache read/write: "
        f"{u.cache_read_tokens}/{u.cache_write_tokens}   cost: ${u.cost_usd:.4f}   "
        f"latency: {result.latency_ms} ms"
    )
    if trace:
        lines.append("Trace:")
        for event in result.trace:
            lines.append(
                f"  {event.step:<11}{event.ms:>6} ms  "
                f"{json.dumps(event.detail, separators=(',', ':'), default=str)}"
            )
    return "\n".join(lines)


def _hub_context(settings: Settings, hub: Any | None) -> AbstractAsyncContextManager[Any]:
    """The real MCP hub (starts both servers), or an injected one (tests)."""
    return nullcontext(hub) if hub is not None else McpHub.start(settings)


async def run_triage(
    path: str,
    settings: Settings,
    *,
    as_json: bool = False,
    trace: bool = False,
    llm: LLMClient | None = None,
    hub: Any | None = None,
) -> int:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"Cannot read {path}: {exc.strerror}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"{path} is not valid JSON: {exc}", file=sys.stderr)
        return 2

    client = llm or AnthropicLLM(settings)
    async with _hub_context(settings, hub) as active_hub:
        result = await triage(raw, llm=client, hub=active_hub, settings=settings)
    print(result.model_dump_json(indent=2) if as_json else format_result(result, trace=trace))
    return 0


# ---------- batch (many tickets) ----------


@dataclass
class BatchRow:
    id: str
    expected: str | None
    result: TriageResult

    @property
    def match(self) -> bool | None:
        return None if self.expected is None else self.result.final_outcome.value == self.expected


async def run_batch_items(
    items: list[dict],
    settings: Settings,
    llm: LLMClient,
    hub: Any,
    *,
    concurrency: int,
    max_cost: float,
) -> list[BatchRow]:
    gate = asyncio.Semaphore(concurrency)
    spent = 0.0

    async def one(item: dict) -> BatchRow | None:
        nonlocal spent
        async with gate:
            if spent >= max_cost:
                return None  # cost cap reached: do not start new tickets
            result = await triage(raw_ticket(item), llm=llm, hub=hub, settings=settings)
            spent += result.usage.cost_usd
            return BatchRow(item["id"], (item.get("expected") or {}).get("outcome"), result)

    rows = await asyncio.gather(*(one(i) for i in items))
    return sorted((r for r in rows if r is not None), key=lambda r: r.id)


def format_batch(rows: list[BatchRow], *, skipped: int = 0) -> str:
    lines = [f"{'id':7} {'expected':17} {'actual':17} {'':3} {'category':18} {'rules':12} cost"]
    for row in rows:
        r = row.result
        category = r.classification.category.value if r.classification else "-"
        rules = ",".join(h.rule_id for h in r.guardrail_hits) or "-"
        mark = {True: "ok", False: "XX", None: "--"}[row.match]
        lines.append(
            f"{row.id:7} {row.expected or '-':17} {r.final_outcome.value:17} {mark:3} "
            f"{category:18} {rules:12} ${r.usage.cost_usd:.4f}"
        )
    judged = [r for r in rows if r.match is not None]
    errors = Counter(
        reason.split(":")[1]
        for row in rows
        for reason in row.result.reasons
        if reason.startswith("ERR:")
    )
    lines += [
        "",
        f"Tickets run:        {len(rows)}"
        + (f"  ({skipped} not started: cost cap)" if skipped else ""),
        f"Outcome matches:    {sum(bool(r.match) for r in judged)}/{len(judged)}",
        f"Failures (ERR:*):   {dict(errors) or 'none'}",
        f"Total cost:         ${sum(r.result.usage.cost_usd for r in rows):.4f}",
    ]
    return "\n".join(lines)


async def run_batch(
    path: str,
    settings: Settings,
    *,
    split: str,
    ids: str | None,
    concurrency: int,
    max_cost: float,
    include_holdout: bool,
    llm: LLMClient | None = None,
    hub: Any | None = None,
) -> int:
    try:
        items = select(
            load_items(Path(path)),
            split=split,
            ids=set(ids.split(",")) if ids else None,
            include_holdout=include_holdout,
            require_category=False,
        )
    except OSError as exc:
        print(f"Cannot read {path}: {exc.strerror}", file=sys.stderr)
        return 2
    if not items:
        print("No tickets selected.", file=sys.stderr)
        return 2

    client = llm or AnthropicLLM(settings)
    try:
        async with _hub_context(settings, hub) as active_hub:
            rows = await run_batch_items(
                items, settings, client, active_hub, concurrency=concurrency, max_cost=max_cost
            )
    except LLMBudgetExhausted:
        print("API spend limit reached. Stopping.", file=sys.stderr)
        return 1
    print(format_batch(rows, skipped=len(items) - len(rows)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="triagedesk")
    sub = parser.add_subparsers(dest="command", required=True)

    p_classify = sub.add_parser("classify", help="classify one ticket JSON file (calls the API)")
    p_classify.add_argument("path", help="ticket JSON file")

    p_triage = sub.add_parser("triage", help="run the full pipeline on one ticket (calls the API)")
    p_triage.add_argument("path", help="ticket JSON file")
    p_triage.add_argument(
        "--json", action="store_true", dest="as_json", help="print the raw result"
    )
    p_triage.add_argument("--trace", action="store_true", help="also print the step trace")

    p_batch = sub.add_parser("batch", help="run the pipeline on many tickets (calls the API)")
    p_batch.add_argument("path", nargs="?", default=str(TICKETS_PATH), help="tickets .jsonl file")
    p_batch.add_argument("--split", default="dev", choices=["dev", "holdout", "all"])
    p_batch.add_argument("--ids", help="comma-separated ticket ids, e.g. EV-001,EV-003")
    p_batch.add_argument("--concurrency", type=int, default=2)
    p_batch.add_argument("--max-cost", type=float, default=1.0, help="stop starting tickets (USD)")
    p_batch.add_argument("--include-holdout", action="store_true", help="NOT before Day 13")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    if args.command == "classify":
        return asyncio.run(run_classify(args.path, settings))
    if args.command == "triage":
        return asyncio.run(run_triage(args.path, settings, as_json=args.as_json, trace=args.trace))
    if args.command == "batch":
        return asyncio.run(
            run_batch(
                args.path,
                settings,
                split=args.split,
                ids=args.ids,
                concurrency=args.concurrency,
                max_cost=args.max_cost,
                include_holdout=args.include_holdout,
            )
        )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
