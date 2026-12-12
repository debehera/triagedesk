"""Pick two example results from an eval report for the Day 12 UI (Day 11). Free, reads a file.

    python scripts/export_examples.py evals/reports/day11-dev.json docs/handoff/day-11-examples.json

Writes the first AUTO_RESOLVED and the first ESCALATED row: ticket id, labels and the full
`TriageResult`. A result holds no ticket text, so the file is safe to commit.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def pick(report: dict[str, Any], outcome: str) -> dict[str, Any] | None:
    for row in report.get("rows", []):
        if row["result"].get("final_outcome") == outcome:
            return {"ticket": row["ticket"], "result": row["result"]}
    return None


def build(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": report.get("meta", {}).get("name"),
        "auto_resolved": pick(report, "AUTO_RESOLVED"),
        "escalated": pick(report, "ESCALATED"),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: python scripts/export_examples.py <report.json> <out.json>")
        return 2
    try:
        report = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Could not read {argv[1]}: {type(exc).__name__}")
        return 2
    examples = build(report)
    if examples["auto_resolved"] is None or examples["escalated"] is None:
        print("The report has no AUTO_RESOLVED or no ESCALATED row.")
        return 1
    Path(argv[2]).write_text(json.dumps(examples, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {argv[2]}: {examples['auto_resolved']['ticket']['id']} (AUTO_RESOLVED), "
          f"{examples['escalated']['ticket']['id']} (ESCALATED)")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
