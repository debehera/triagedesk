"""Explain the prompt-cache numbers of an eval report (Day 11). Free: reads a file, no API calls.

    python scripts/cache_report.py evals/reports/day10-dev.json

The headline `cache read ratio` in a report divides cache reads by ALL prompt-side tokens, and
most of those are ticket-specific text that can never be cached, so it is always well below
100%. This script splits the numbers per agent step and also shows the reuse of the part that CAN
be cached: reads / (reads + writes). A write means a cold cache; a read means a reuse.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

STEPS = ("classify", "diagnose", "resolve", "summarize")


def collect(report: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Per step: tickets that ran it, tickets with a cache write, and the summed token counts."""
    out = {s: dict(tickets=0, cold_tickets=0, input=0, read=0, write=0) for s in STEPS}
    for row in report.get("rows", []):
        for event in row["result"].get("trace", []):
            usage = (event.get("detail") or {}).get("usage")
            if event.get("step") not in out or not isinstance(usage, dict):
                continue
            entry = out[event["step"]]
            entry["tickets"] += 1
            entry["input"] += int(usage.get("input_tokens", 0))
            entry["read"] += int(usage.get("cache_read_tokens", 0))
            entry["write"] += int(usage.get("cache_write_tokens", 0))
            if int(usage.get("cache_write_tokens", 0)) > 0:
                entry["cold_tickets"] += 1
    return out


def render(report: dict[str, Any]) -> str:
    data = collect(report)
    lines = [
        f"Cache report for '{report.get('meta', {}).get('name', '?')}'",
        "",
        f"{'step':10} {'tickets':>7} {'cold':>5} {'uncached in':>12} {'cache read':>11} "
        f"{'cache write':>12} {'reuse':>7}",
    ]
    for step, e in data.items():
        if not e["tickets"]:
            continue
        cacheable = e["read"] + e["write"]
        reuse = f"{e['read'] / cacheable:.0%}" if cacheable else "n/a"
        lines.append(
            f"{step:10} {e['tickets']:>7} {e['cold_tickets']:>5} {e['input']:>12,} "
            f"{e['read']:>11,} {e['write']:>12,} {reuse:>7}"
        )
    lines += [
        "",
        "cold = tickets where this step wrote to the cache (first use, or the 5 minute cache "
        "had expired, or a parallel ticket wrote it first).",
        "reuse = cache read / (cache read + cache write): how much of the cacheable prefix was "
        "reused.",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python scripts/cache_report.py evals/reports/<name>.json")
        return 2
    path = Path(argv[1])
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Could not read {path}: {type(exc).__name__}")
        return 2
    print(render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
