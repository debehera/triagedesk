"""Audit log: one JSON line per triaged ticket (blueprint B11, Day 9).

The log answers "what did the system decide, why, and what did it cost" WITHOUT keeping the ticket:
no subject, no body, no names, no emails. The ticket is identified by a short hash of its text.
Free text that does get logged (the reasons) is passed through `redact_pii` and `redact_secrets`.

`write_audit` NEVER raises: a full disk or a read-only path must not break triage. It reports the
problem on stderr and returns False.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.config import Settings
from src.safety import redact_secrets
from src.schemas import TriageResult

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")

_write_lock = threading.Lock()  # tasks and threads in this process never interleave a line


def redact_pii(text: str) -> str:
    """Emails become [EMAIL], phone-like digit runs become [PHONE]."""
    return PHONE_RE.sub("[PHONE]", EMAIL_RE.sub("[EMAIL]", text))


def _clean(text: str) -> str:
    return redact_pii(redact_secrets(text))


def ticket_hash(subject: str, body: str) -> str:
    """12 hex characters of sha256(subject + newline + body). Stable; not reversible in practice."""
    return hashlib.sha256(f"{subject}\n{body}".encode()).hexdigest()[:12]


def build_record(result: TriageResult, settings: Settings, *, hash_: str) -> dict[str, Any]:
    cls = result.classification
    usage = result.usage
    return {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "ticket_id": result.ticket_id,
        "ticket_hash": hash_,
        "category": cls.category.value if cls else None,
        "severity": cls.severity.value if cls else None,
        "confidence": cls.confidence if cls else None,
        "risk_flags": [f.value for f in cls.risk_flags] if cls else [],
        "tools": [{"name": c.name, "ok": c.ok, "ms": c.ms} for c in result.facts.tool_calls],
        "guardrail_hits": [{"rule_id": h.rule_id} for h in result.guardrail_hits],
        "final_outcome": result.final_outcome.value,
        "reasons": [_clean(r) for r in result.reasons],
        "usage": {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_tokens": usage.cache_read_tokens,
            "cache_write_tokens": usage.cache_write_tokens,
            "cost_usd": round(usage.cost_usd, 6),
        },
        "latency_ms": result.latency_ms,
        "models": settings.models,
    }


def write_audit(result: TriageResult, settings: Settings, *, hash_: str) -> bool:
    """Append one line to the audit log. True when written, False (never an exception) if not."""
    path = Path(settings.audit_log_path)
    try:
        line = json.dumps(build_record(result, settings, hash_=hash_), ensure_ascii=False)
        with _write_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except Exception as exc:
        print(f"audit: could not write {path}: {type(exc).__name__}", file=sys.stderr)
        return False
    return True
