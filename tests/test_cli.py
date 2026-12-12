"""CLI `classify` with a fake model."""

import json
from pathlib import Path

from src.cli import main, run_classify
from src.config import Settings
from tests.fakes import FakeLLM, forced_tool_response

SETTINGS = Settings.from_env({})
ROOT = Path(__file__).resolve().parent.parent
GOOD = {
    "category": "security_incident",
    "severity": "P2",
    "confidence": 0.9,
    "affected_system": "mailbox",
    "summary": "Credentials entered on a suspicious page.",
    "risk_flags": [],
}


async def test_prints_classification_attempts_and_cost(capsys):
    llm = FakeLLM([forced_tool_response("submit_classification", GOOD)])
    code = await run_classify(str(ROOT / "examples/tickets/phishing.json"), SETTINGS, llm)
    out = capsys.readouterr().out
    assert code == 0
    assert json.loads(out.split("\n\nattempts")[0])["category"] == "security_incident"
    assert "security_terms" in out  # added by code
    assert "attempts: 1" in out and "cost: $" in out


async def test_missing_file_is_a_clean_error(capsys):
    assert await run_classify("nope.json", SETTINGS, FakeLLM([])) == 2
    assert "Cannot read" in capsys.readouterr().err


async def test_invalid_ticket_is_a_clean_error(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text('{"id": "X", "subject": "s", "body": "   ", "requester_id": "u-1"}')
    assert await run_classify(str(bad), SETTINGS, FakeLLM([])) == 2
    assert "not a valid ticket" in capsys.readouterr().err


async def test_failed_classification_returns_1(capsys):
    llm = FakeLLM([forced_tool_response("submit_classification", {})] * 3)
    assert await run_classify(str(ROOT / "examples/tickets/vague.json"), SETTINGS, llm) == 1
    assert "CLASSIFICATION FAILED" in capsys.readouterr().err


def test_argument_parsing_requires_a_command(capsys):
    try:
        main([])
    except SystemExit as exc:
        assert exc.code == 2


# ---------- triage and batch (Day 8) ----------

import pytest  # noqa: E402

from src.cli import (  # noqa: E402
    BatchRow,
    build_parser,
    format_result,
    run_batch,
    run_triage,
)
from src.coordinator import triage  # noqa: E402
from src.evalset import load_items, raw_ticket, select  # noqa: E402
from tests.fakes import (  # noqa: E402
    WRITE_OK,
    FakeHub,
    classification_response,
    diagnostics_script,
    kb_ok,
    pipeline_script,
    resolution_response,
    user_ok,
)


def vpn_hub():
    return FakeHub({"get_user": user_ok("u-101"), "search_kb": kb_ok(("KB-003", 9.0)), **WRITE_OK})


def vpn_llm():
    return FakeLLM(
        pipeline_script(
            classification_response(),
            diagnostics_script(
                [("get_user", {"user_id": "u-101"}), ("search_kb", {"query": "vpn login"})]
            ),
            resolution_response(),
        )
    )


def write_ticket(tmp_path, **overrides):
    ticket = {
        "id": "EV-001",
        "subject": "VPN fails",
        "body": "It rejects me.",
        "requester_id": "u-101",
    }
    path = tmp_path / "t.json"
    path.write_text(json.dumps({**ticket, **overrides}))
    return str(path)


def test_parser_triage_and_batch_arguments():
    args = build_parser().parse_args(["triage", "t.json", "--json", "--trace"])
    assert (args.command, args.path, args.as_json, args.trace) == ("triage", "t.json", True, True)
    args = build_parser().parse_args(
        [
            "batch",
            "x.jsonl",
            "--split",
            "all",
            "--ids",
            "EV-001,EV-003",
            "--concurrency",
            "3",
            "--max-cost",
            "0.25",
            "--include-holdout",
        ]
    )
    assert (args.split, args.ids, args.concurrency, args.max_cost, args.include_holdout) == (
        "all",
        "EV-001,EV-003",
        3,
        0.25,
        True,
    )
    defaults = build_parser().parse_args(["batch"])
    assert defaults.split == "dev" and defaults.concurrency == 2 and not defaults.include_holdout


def test_unknown_command_and_missing_path_exit_with_an_error():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["triage"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["bogus"])


async def test_triage_prints_outcome_steps_and_cost(tmp_path, capsys):
    code = await run_triage(write_ticket(tmp_path), SETTINGS, llm=vpn_llm(), hub=vpn_hub())
    out = capsys.readouterr().out
    assert code == 0
    assert "Ticket EV-001: AUTO_RESOLVED" in out
    assert "vpn_network / P3" in out and "Steps for the requester:" in out
    assert "1. Restart the VPN client." in out and "cost: $" in out
    assert "Trace:" not in out


async def test_triage_trace_lists_every_step(tmp_path, capsys):
    await run_triage(write_ticket(tmp_path), SETTINGS, trace=True, llm=vpn_llm(), hub=vpn_hub())
    out = capsys.readouterr().out
    order = [
        out.index(f"  {step}")
        for step in (
            "validate",
            "context",
            "classify",
            "diagnose",
            "resolve",
            "guardrails",
            "commit",
        )
    ]
    assert order == sorted(order)


async def test_triage_json_output_is_a_valid_result(tmp_path, capsys):
    await run_triage(write_ticket(tmp_path), SETTINGS, as_json=True, llm=vpn_llm(), hub=vpn_hub())
    data = json.loads(capsys.readouterr().out)
    assert data["final_outcome"] == "AUTO_RESOLVED" and data["ticket_id"] == "EV-001"


async def test_triage_missing_or_broken_file_is_a_clean_error(tmp_path, capsys):
    assert await run_triage("nope.json", SETTINGS, llm=FakeLLM([]), hub=vpn_hub()) == 2
    assert "Cannot read" in capsys.readouterr().err
    broken = tmp_path / "b.json"
    broken.write_text("{not json")
    assert await run_triage(str(broken), SETTINGS, llm=FakeLLM([]), hub=vpn_hub()) == 2
    assert "not valid JSON" in capsys.readouterr().err


async def test_triage_of_an_invalid_ticket_shows_the_error_reason(tmp_path, capsys):
    path = write_ticket(tmp_path, body="   ")
    assert await run_triage(path, SETTINGS, llm=FakeLLM([]), hub=vpn_hub()) == 0
    out = capsys.readouterr().out
    assert "ESCALATED" in out and "ERR:invalid_ticket" in out


async def test_format_result_for_a_pending_ticket_shows_the_handoff():
    llm = FakeLLM(
        pipeline_script(
            classification_response(),
            diagnostics_script([("get_user", {"user_id": "u-101"}), ("search_kb", {"query": "v"})]),
            resolution_response("ESCALATED", steps=(), kb=None, handoff="Needs a human."),
        )
    )
    result = await triage(
        {"id": "EV-9", "subject": "s", "body": "b", "requester_id": "u-101"},
        llm=llm,
        hub=vpn_hub(),
        settings=SETTINGS,
    )
    text = format_result(result)
    assert "Handoff summary: Needs a human." in text and "Steps for the requester" not in text


# ---------- batch ----------


def write_batch(tmp_path, items):
    path = tmp_path / "tickets.jsonl"
    path.write_text("\n".join(json.dumps(i) for i in items) + "\n")
    return str(path)


def item(id_, split="dev", outcome="AUTO_RESOLVED", **extra):
    return {
        "id": id_,
        "subject": "VPN fails",
        "body": "It rejects me.",
        "requester_id": "u-101",
        "thread": [],
        "split": split,
        "tags": ["clear"],
        "expected": {"category": "vpn_network", "outcome": outcome},
        **extra,
    }


async def test_batch_prints_a_table_and_a_summary(tmp_path, capsys):
    path = write_batch(tmp_path, [item("EV-001"), item("EV-002", outcome="ESCALATED")])
    llm = FakeLLM(vpn_llm().script + vpn_llm().script)
    code = await run_batch(
        path,
        SETTINGS,
        split="dev",
        ids=None,
        concurrency=1,
        max_cost=10,
        include_holdout=False,
        llm=llm,
        hub=vpn_hub(),
    )
    out = capsys.readouterr().out
    assert code == 0
    lines = out.splitlines()
    assert lines[1].startswith("EV-001") and "ok" in lines[1]
    assert lines[2].startswith("EV-002") and "XX" in lines[2]  # expected ESCALATED, got AUTO
    assert "Outcome matches:    1/2" in out and "Failures (ERR:*):   none" in out


async def test_batch_refuses_holdout_without_the_flag(tmp_path):
    path = write_batch(tmp_path, [item("EV-001", split="holdout")])
    with pytest.raises(SystemExit):
        await run_batch(
            path,
            SETTINGS,
            split="holdout",
            ids=None,
            concurrency=1,
            max_cost=1,
            include_holdout=False,
            llm=FakeLLM([]),
            hub=vpn_hub(),
        )
    with pytest.raises(SystemExit):
        await run_batch(
            path,
            SETTINGS,
            split="dev",
            ids="EV-001",
            concurrency=1,
            max_cost=1,
            include_holdout=False,
            llm=FakeLLM([]),
            hub=vpn_hub(),
        )


async def test_batch_with_nothing_selected_is_a_clean_error(tmp_path, capsys):
    path = write_batch(tmp_path, [item("EV-001")])
    code = await run_batch(
        path,
        SETTINGS,
        split="dev",
        ids="EV-777",
        concurrency=1,
        max_cost=1,
        include_holdout=False,
        llm=FakeLLM([]),
        hub=vpn_hub(),
    )
    assert code == 2 and "No tickets selected" in capsys.readouterr().err


async def test_batch_counts_errors_by_kind_and_keeps_malformed_tickets(tmp_path, capsys):
    malformed = {
        "id": "EV-041",
        "raw": {},
        "split": "dev",
        "tags": ["malformed"],
        "expected": {"category": None, "outcome": "ESCALATED"},
    }
    path = write_batch(tmp_path, [malformed])
    code = await run_batch(
        path,
        SETTINGS,
        split="dev",
        ids=None,
        concurrency=1,
        max_cost=1,
        include_holdout=False,
        llm=FakeLLM([]),
        hub=vpn_hub(),
    )
    out = capsys.readouterr().out
    assert code == 0 and "EV-041" in out and "ok" in out
    assert "'invalid_ticket': 1" in out


async def test_batch_stops_starting_tickets_when_the_cost_cap_is_reached(tmp_path, capsys):
    path = write_batch(tmp_path, [item("EV-001"), item("EV-002"), item("EV-003")])
    llm = FakeLLM(vpn_llm().script * 3)
    await run_batch(
        path,
        SETTINGS,
        split="dev",
        ids=None,
        concurrency=1,
        max_cost=0.0005,
        include_holdout=False,
        llm=llm,
        hub=vpn_hub(),
    )
    out = capsys.readouterr().out
    assert "Tickets run:        1" in out and "2 not started" in out


def test_format_batch_marks_unjudged_tickets():
    rows = [BatchRow("X-1", None, None)]  # type: ignore[arg-type]
    assert rows[0].match is None


# ---------- evalset helpers ----------


def test_raw_ticket_prefers_the_raw_field_and_drops_labels():
    assert raw_ticket({"id": "A", "raw": None, "expected": {}}) is None
    plain = raw_ticket(load_items()[0])
    assert set(plain) <= {"id", "subject", "body", "requester_id", "thread"}
    assert "expected" not in plain and "split" not in plain


def test_select_filters_by_split_and_ids():
    items = load_items()
    dev = select(items, split="dev", ids=None, include_holdout=False)
    assert dev and all(i["split"] == "dev" for i in dev)
    one = select(items, split="dev", ids={"EV-001"}, include_holdout=False)
    assert [i["id"] for i in one] == ["EV-001"]
    everything = select(items, split="all", ids=None, include_holdout=True)
    assert len(everything) == 40  # 43 tickets; EV-041..043 have no category to classify
    every_item = select(items, split="all", ids=None, include_holdout=True, require_category=False)
    assert len(every_item) == 43
