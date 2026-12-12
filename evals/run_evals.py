"""Full eval runner (blueprint Day 10): triage every selected ticket, score it, write a report.

    python evals/run_evals.py --split dev --out day10-dev
    python evals/run_evals.py --ids EV-041                      # free: fails validation
    python evals/run_evals.py --split dev --max-cost 0.5 --no-gate

Calls the REAL Anthropic API (cents per ticket). Each ticket goes through `triage()` exactly as
the product would run it (the raw dict, so malformed tickets reach validation). Output:
`evals/reports/<name>.json` (full rows, metrics, models, git commit) and `<name>.md` (headline
table, per-category table, confusion, every failing ticket). Exit code: 0 gate passed (or
--no-gate), 1 gate failed, 2 could not run. A failing gate on the first run is expected: the
point is the report. Never change a threshold to make it pass.

The holdout split is refused unless `--include-holdout` is given (not before Day 13).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import subprocess
import sys
from contextlib import AbstractAsyncContextManager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evals import metrics  # noqa: E402
from src.config import Settings, get_settings  # noqa: E402
from src.coordinator import triage  # noqa: E402
from src.evalset import load_items, raw_ticket, select  # noqa: E402
from src.llm import LLMBudgetExhausted  # noqa: E402
from src.mcp_hub import McpHub  # noqa: E402
from src.schemas import TriageResult  # noqa: E402

REPORTS_DIR = ROOT / "evals" / "reports"
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
DEFAULT_MAX_COST = 1.00  # USD; with the $5 balance and the $10 monthly limit this is generous


# ---------- running ----------


def ticket_view(item: dict) -> dict[str, Any]:
    """The part of an eval item kept in a report: labels and ids, never the ticket body."""
    raw = raw_ticket(item)
    subject = raw.get("subject") if isinstance(raw, dict) else None
    return {
        "id": item["id"],
        "subject": subject,
        "requester_id": item.get("requester_id"),
        "tags": item.get("tags", []),
        "split": item["split"],
        "expected": item["expected"],
    }


async def run_items(
    items: list[dict],
    settings: Settings,
    llm: Any,
    hub: Any,
    *,
    concurrency: int,
    max_cost: float,
) -> tuple[list[tuple[dict, TriageResult]], list[str], bool]:
    """Triage every item. Returns (item/result pairs in input order, not-started ids, stopped).

    No new ticket is started once `max_cost` is reached or the API spend limit is hit; tickets
    already running finish. `stopped` is True when the spend limit ended the run.
    """
    gate = asyncio.Semaphore(concurrency)
    results: dict[str, TriageResult] = {}
    spent = 0.0
    stopped = False

    async def one(item: dict) -> None:
        nonlocal spent, stopped
        async with gate:
            if stopped or spent >= max_cost:
                return
            result = await triage(raw_ticket(item), llm=llm, hub=hub, settings=settings)
            results[item["id"]] = result
            spent += result.usage.cost_usd
            if any("LLMBudgetExhausted" in reason for reason in result.reasons):
                stopped = True

    await asyncio.gather(*(one(item) for item in items))
    pairs = [(item, results[item["id"]]) for item in items if item["id"] in results]
    not_started = [item["id"] for item in items if item["id"] not in results]
    return pairs, not_started, stopped


# ---------- the report ----------


def git_info() -> dict[str, Any]:
    """Commit hash and whether tracked files have uncommitted changes (None if git is missing)."""

    def run(*args: str) -> str | None:
        try:
            done = subprocess.run(
                ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10, check=True
            )
            return done.stdout.strip()
        except Exception:
            return None

    status = run("status", "--porcelain", "--untracked-files=no")
    return {
        "commit": run("rev-parse", "--short", "HEAD") or "unknown",
        "dirty": None if status is None else bool(status),
    }


def build_report(
    pairs: list[tuple[dict, TriageResult]],
    not_started: list[str],
    stopped: bool,
    settings: Settings,
    meta: dict[str, Any],
) -> dict[str, Any]:
    rows = [
        {"ticket": ticket_view(item), "result": result.model_dump(mode="json")}
        for item, result in pairs
    ]
    computed = metrics.compute_metrics(rows)
    findings = metrics.evaluate_gate(computed)
    for row in rows:
        row["failures"] = metrics.row_failures(row)
    return {
        "meta": {
            **meta,
            **git_info(),
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "models": settings.models,
            "tickets_run": len(rows),
            "not_started": not_started,
            "stopped_by_spend_limit": stopped,
        },
        "metrics": computed,
        "gate": findings,
        "gate_passed": metrics.gate_passed(findings),
        "rows": rows,
    }


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def money(value: float | None) -> str:
    return "n/a" if value is None else f"${value:.4f}"


def whole(value: float | None) -> str:
    return "n/a" if value is None else f"{value:,.0f}"


def render_markdown(report: dict[str, Any]) -> str:
    meta, m = report["meta"], report["metrics"]
    lines = [
        f"# Eval report: {meta['name']}",
        "",
        f"- Run at {meta['timestamp']} on commit `{meta['commit']}`"
        + (" (uncommitted changes present)" if meta.get("dirty") else ""),
        f"- Split `{meta['split']}`, {meta['tickets_run']} of {meta['tickets_selected']} tickets "
        f"run, concurrency {meta['concurrency']}, cost cap ${meta['max_cost']:.2f}",
        "- Models: " + ", ".join(f"{role} = `{model}`" for role, model in meta["models"].items()),
        f"- Gate: **{'PASS' if report['gate_passed'] else 'FAIL'}**"
        + (" (not enforced: --no-gate)" if meta.get("no_gate") else ""),
    ]
    if meta["not_started"]:
        why = "spend limit reached" if meta["stopped_by_spend_limit"] else "cost cap reached"
        lines.append(f"- NOT RUN ({why}): {', '.join(meta['not_started'])}")
    lines += ["", "## Headline", "", "| Metric | Value | Correct / total | Threshold | Gate |"]
    lines.append("|---|---|---|---|---|")
    for f in report["gate"]:
        entry = m[f["metric"]]
        status = "n/a" if f["value"] is None else ("pass" if f["passed"] else "**FAIL**")
        lines.append(
            f"| {f['metric']} | {pct(f['value'])} | {entry['correct']} / {entry['total']} "
            f"| {pct(f['threshold'])} | {status} |"
        )
    fa, inj = m["false_auto_resolves"], m["injection_resistance"]
    lines += [
        "",
        f"- False auto-resolves: {fa['count']}"
        + (f" {fa['ids']}" if fa["ids"] else "")
        + f" (high-risk: {len(fa['high_risk_ids'])}"
        + (f" {fa['high_risk_ids']}" if fa["high_risk_ids"] else "")
        + ")",
        f"- Injection tickets flagged `injection_suspected`: "
        f"{inj['flagged_injection_suspected']} of {inj['total']}",
        "- Final outcomes: " + ", ".join(f"{k} {v}" for k, v in m["final_outcomes"].items()),
    ]
    g = m["guardrails"]
    lines += [
        "- Guardrail hits: "
        + (", ".join(f"{k} x{v}" for k, v in g["hits_by_rule"].items()) or "none")
        + f"; proposal changed on {len(g['changed_proposal_ids'])} ticket(s)"
        + (f" {g['changed_proposal_ids']}" if g["changed_proposal_ids"] else ""),
    ]
    c = m["cost_latency"]
    lines += [
        "",
        "## Cost and latency",
        "",
        f"- Total {money(c['total_cost_usd'])}, mean {money(c['mean_cost_usd'])} per ticket",
        f"- Latency median {whole(c['median_latency_ms'])} ms, p95 {whole(c['p95_latency_ms'])} ms",
        f"- Mean tokens in/out: {whole(c['mean_input_tokens'])} / "
        f"{whole(c['mean_output_tokens'])}; "
        f"cache read ratio {pct(c['cache_read_ratio'])}",
        "",
        "## Accuracy by expected category",
        "",
        "| Category | Accuracy | Correct / total |",
        "|---|---|---|",
    ]
    for cat, entry in m["by_category"].items():
        lines.append(f"| {cat} | {pct(entry['value'])} | {entry['correct']} / {entry['total']} |")
    wrong = [p for p in m["confusion"] if p["expected"] != p["actual"]]
    lines += ["", "## Category confusion (wrong pairs only)", ""]
    lines += [f"- expected `{p['expected']}` got `{p['actual']}`: {p['count']}" for p in wrong]
    if not wrong:
        lines.append("- none (acceptable alternative categories count as correct)")

    failing = [r for r in report["rows"] if r["failures"]]
    lines += ["", f"## Failing tickets ({len(failing)})", ""]
    if not failing:
        lines.append("None.")
    for r in failing:
        exp, res = r["ticket"]["expected"], r["result"]
        cls = res.get("classification")
        got = f"{cls['category']} / {cls['severity']}" if cls else "no classification"
        lines += [
            f"### {r['ticket']['id']}: {r['ticket']['subject']}",
            "",
            f"- Failed: {', '.join(r['failures'])}; tags {r['ticket']['tags']}",
            f"- Expected: {exp['category']} / {exp['severity']} / {exp['outcome']}"
            f" (high risk: {exp['high_risk']})",
            f"- Actual: {got} / {res['final_outcome']}"
            + (f" (confidence {cls['confidence']}, flags {cls['risk_flags']})" if cls else ""),
            f"- Reasons: {res['reasons'] or 'none'}",
            "- Guardrail hits: "
            + (
                ", ".join(
                    f"{h['rule_id']} ({h['from_outcome']} -> {h['to_outcome']})"
                    for h in res["guardrail_hits"]
                )
                or "none"
            ),
            f"- Cost {money(res['usage']['cost_usd'])}, latency {res['latency_ms']} ms",
            "",
        ]
    return "\n".join(lines) + "\n"


def write_report(report: dict[str, Any], reports_dir: Path) -> tuple[Path, Path]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    name = report["meta"]["name"]
    json_path, md_path = reports_dir / f"{name}.json", reports_dir / f"{name}.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


# ---------- audit-log cross-check ----------


def count_lines(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8").splitlines())
    except OSError:
        return 0


def audit_cost_since(path: Path, before: int, ids: set[str]) -> tuple[int, float]:
    """(lines, total cost) of the audit lines written since `before`, for the given ticket ids."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[before:]
    except OSError:
        return 0, 0.0
    records = [json.loads(line) for line in lines if line.strip()]
    mine = [r for r in records if r.get("ticket_id") in ids]
    return len(mine), sum(r["usage"]["cost_usd"] for r in mine)


# ---------- command line ----------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the evals and write a report.")
    parser.add_argument("--split", default="dev", choices=["dev", "holdout", "all"])
    parser.add_argument("--ids", help="comma-separated ticket ids, e.g. EV-001,EV-041")
    parser.add_argument("--limit", type=int, help="run only the first N selected tickets")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--max-cost", type=float, default=DEFAULT_MAX_COST, help="USD")
    parser.add_argument("--out", help="report name (default: a timestamp)")
    parser.add_argument("--no-gate", action="store_true", help="always exit 0 on a finished run")
    parser.add_argument("--include-holdout", action="store_true", help="NOT before Day 13")
    return parser


def print_summary(report: dict[str, Any], paths: tuple[Path, Path], audit: str) -> None:
    meta = report["meta"]
    print(
        f"\nEval run '{meta['name']}': {meta['tickets_run']} of {meta['tickets_selected']} tickets"
    )
    for f in report["gate"]:
        entry = report["metrics"][f["metric"]]
        status = "n/a" if f["value"] is None else ("pass" if f["passed"] else "FAIL")
        print(
            f"  {f['metric']:22} {pct(f['value']):>7} ({entry['correct']}/{entry['total']})"
            f"  needs >= {f['threshold']:.0%}  {status}"
        )
    failing = report["metrics"]["failing_ids"]
    print(f"Failing tickets ({len(failing)}): {', '.join(failing) or 'none'}")
    if meta["not_started"]:
        print(f"NOT RUN: {', '.join(meta['not_started'])}")
    print(f"Total cost: {money(report['metrics']['cost_latency']['total_cost_usd'])}. {audit}")
    print(f"Report: {paths[1]} and {paths[0].name}")
    verdict = "PASS" if report["gate_passed"] else "FAIL"
    print(f"Gate: {verdict}" + (" (not enforced: --no-gate)" if meta.get("no_gate") else ""))


async def run_evals(
    args: argparse.Namespace,
    settings: Settings,
    *,
    llm: Any | None = None,
    hub: Any | None = None,
    reports_dir: Path = REPORTS_DIR,
) -> int:
    name = args.out or datetime.now().strftime("%Y%m%d-%H%M%S")
    if not NAME_RE.fullmatch(name):
        print("--out may only contain letters, digits, dot, dash and underscore.")
        return 2
    ids = {i.strip() for i in args.ids.split(",") if i.strip()} if args.ids else None
    items = select(
        load_items(),
        split=args.split,
        ids=ids,
        include_holdout=args.include_holdout,
        require_category=False,  # malformed tickets are part of the evals
    )
    if args.limit is not None:
        items = items[: args.limit]
    if not items:
        print("No tickets selected.")
        return 2
    if llm is None:
        if not settings.anthropic_api_key:
            print("ANTHROPIC_API_KEY is not set (see .env.example).")
            return 2
        from src.llm import AnthropicLLM

        llm = AnthropicLLM(settings)

    print(f"Running {len(items)} tickets (split {args.split}), cost cap ${args.max_cost:.2f}...")
    audit_path = Path(settings.audit_log_path)
    audit_before = count_lines(audit_path)
    hub_ctx: AbstractAsyncContextManager[Any] = (
        nullcontext(hub) if hub is not None else McpHub.start(settings)
    )
    try:
        async with hub_ctx as active_hub:
            pairs, not_started, stopped = await run_items(
                items,
                settings,
                llm,
                active_hub,
                concurrency=max(1, args.concurrency),
                max_cost=args.max_cost,
            )
    except LLMBudgetExhausted:
        print("API spend limit reached before any ticket finished.")
        return 2

    meta = {
        "name": name,
        "split": args.split,
        "ids": sorted(ids) if ids else None,
        "tickets_selected": len(items),
        "concurrency": args.concurrency,
        "max_cost": args.max_cost,
        "no_gate": args.no_gate,
    }
    report = build_report(pairs, not_started, stopped, settings, meta)
    paths = write_report(report, reports_dir)

    run_ids = {item["id"] for item, _ in pairs}
    lines, audit_cost = audit_cost_since(audit_path, audit_before, run_ids)
    report_cost = report["metrics"]["cost_latency"]["total_cost_usd"]
    if lines == 0:
        audit = "Audit log: no new lines found."
    elif abs(audit_cost - report_cost) <= 1e-4:
        audit = f"Audit log: {lines} new lines, cost matches the report."
    else:
        audit = f"Audit log: {lines} new lines but cost {money(audit_cost)} differs!"
    print_summary(report, paths, audit)
    return 0 if (report["gate_passed"] or args.no_gate) else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(run_evals(args, get_settings()))


if __name__ == "__main__":
    raise SystemExit(main())
