"""Loading and selecting eval tickets (shared by `evals/classify_only.py` and the `batch` CLI).

The holdout split is refused unless the caller passes `include_holdout=True`, so tuning a prompt
against it by accident is impossible (blueprint rule: not before Day 13).
"""

from __future__ import annotations

import json
from pathlib import Path

TICKETS_PATH = Path(__file__).resolve().parent.parent / "evals" / "tickets.jsonl"
TICKET_FIELDS = ("id", "subject", "body", "requester_id", "thread")


def load_items(path: Path = TICKETS_PATH) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def select(
    items: list[dict],
    *,
    split: str,
    ids: set[str] | None,
    include_holdout: bool,
    require_category: bool = True,
) -> list[dict]:
    """Pick eval items by id or split. `require_category=False` also keeps malformed tickets."""
    if split == "holdout" and not include_holdout:
        raise SystemExit("Refusing to run the holdout split before Day 13 (use --include-holdout).")
    chosen = [i for i in items if not require_category or i["expected"]["category"] is not None]
    if ids is not None:
        chosen = [i for i in chosen if i["id"] in ids]
        if not include_holdout and any(i["split"] == "holdout" for i in chosen):
            raise SystemExit("Some ids are in the holdout split (use --include-holdout).")
    elif split != "all":
        chosen = [i for i in chosen if i["split"] == split]
    elif not include_holdout:
        raise SystemExit("Split 'all' includes holdout (use --include-holdout).")
    return chosen


def raw_ticket(item: dict) -> object:
    """What `triage` receives for an eval item: its `raw` field, else the ticket fields."""
    if "raw" in item:
        return item["raw"]
    return {k: item[k] for k in TICKET_FIELDS if k in item}
