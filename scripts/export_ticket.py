"""Write one DEV eval ticket to logs/sample-ticket.json (Day 11), for `/triage-sample`.

    python scripts/export_ticket.py EV-024

Prints the path. The holdout split is refused (not before Day 13), and so is an unknown id.
The output stays in the git-ignored `logs/` folder.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.evalset import load_items, raw_ticket, select  # noqa: E402

OUT = ROOT / "logs" / "sample-ticket.json"


def export(ticket_id: str, out: Path = OUT) -> Path:
    items = select(load_items(), split="dev", ids={ticket_id}, include_holdout=False,
                   require_category=False)  # fmt: skip
    if not items:
        raise SystemExit(f"{ticket_id} is not a dev eval ticket (unknown id, or holdout).")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(raw_ticket(items[0]), indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python scripts/export_ticket.py EV-024")
        return 2
    print(export(argv[1].strip()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
