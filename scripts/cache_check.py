"""Opt-in live check of prompt caching (Day 9, blueprint step 5).

Calls the REAL Anthropic API (about 4 cents). Run from the project root:

    python scripts/cache_check.py

Runs the same dev ticket (EV-001) through the whole pipeline TWICE, back to back (the cache lives
for about 5 minutes), and prints for each step of each run how many input tokens were written to
and read from the cache. Call 1 should WRITE the classifier prefix; call 2 should READ it. A step
that shows 0 and 0 on both runs is not cached, usually because its static prefix (tool
definitions + system prompt) is shorter than the model's minimum cacheable length. That is a
finding to record, not a bug: do not pad a prompt to make caching happen.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_settings  # noqa: E402
from src.coordinator import triage  # noqa: E402
from src.evalset import load_items, raw_ticket, select  # noqa: E402
from src.llm import AnthropicLLM, LLMBudgetExhausted  # noqa: E402
from src.mcp_hub import McpHub  # noqa: E402

TICKET_ID = "EV-001"
MODEL_STEPS = ("summarize", "classify", "diagnose", "resolve")


def usage_rows(result) -> dict[str, dict]:
    rows = {}
    for event in result.trace:
        usage = event.detail.get("usage")
        if event.step in MODEL_STEPS and usage:
            rows[event.step] = usage
    return rows


def show(label: str, result) -> None:
    print(f"\n{label}: outcome {result.final_outcome.value}, cost ${result.usage.cost_usd:.4f}")
    print(f"  {'step':10} {'input':>7} {'output':>7} {'cache write':>12} {'cache read':>11}")
    for step, u in usage_rows(result).items():
        print(
            f"  {step:10} {u['input_tokens']:>7} {u['output_tokens']:>7} "
            f"{u['cache_write_tokens']:>12} {u['cache_read_tokens']:>11}"
        )


def verdict(first: dict, second: dict) -> list[str]:
    lines = []
    for step in first:
        wrote = first[step]["cache_write_tokens"]
        read = second.get(step, {}).get("cache_read_tokens", 0)
        if wrote and read:
            lines.append(f"  {step}: CACHED (wrote {wrote} tokens, read {read} on the next run)")
        elif read:
            lines.append(f"  {step}: read {read} (already cached before call 1)")
        else:
            lines.append(f"  {step}: not cached (0 written / 0 read): prefix likely too short")
    return lines


async def main() -> int:
    settings = get_settings()
    if not settings.anthropic_api_key:
        print("ANTHROPIC_API_KEY is not set. Create .env first (see .env.example).")
        return 2
    (item,) = select(load_items(), split="dev", ids={TICKET_ID}, include_holdout=False)
    raw = raw_ticket(item)
    llm = AnthropicLLM(settings)
    try:
        async with McpHub.start(settings) as hub:
            first = await triage(raw, llm=llm, hub=hub, settings=settings)
            second = await triage(raw, llm=llm, hub=hub, settings=settings)
    except LLMBudgetExhausted:
        print("API spend limit reached. Stopping.")
        return 1
    show("Call 1", first)
    show("Call 2", second)
    print("\nVerdict per step:")
    print("\n".join(verdict(usage_rows(first), usage_rows(second))))
    print(f"\nTotal cost of both runs: ${first.usage.cost_usd + second.usage.cost_usd:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
