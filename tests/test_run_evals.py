"""evals/run_evals.py with the scripted fake model and fake hub (Day 10). No API, no servers."""

import json

import pytest

from evals import run_evals as runner
from src.config import Settings
from src.llm import LLMBudgetExhausted
from tests.fakes import (
    FakeLLM,
    classification_response,
    diagnostics_script,
    pipeline_script,
    resolution_response,
)
from tests.test_coordinator import vpn_hub, vpn_script

SETTINGS = Settings.from_env({})


def parse(*argv: str):
    return runner.build_parser().parse_args(list(argv))


async def run(argv, llm, tmp_path, settings=SETTINGS, hub=None):
    code = await runner.run_evals(
        parse(*argv), settings, llm=llm, hub=hub or vpn_hub(), reports_dir=tmp_path
    )
    return code


def load_report(tmp_path, name):
    return json.loads((tmp_path / f"{name}.json").read_text(encoding="utf-8"))


# ---------- command line ----------


def test_parser_defaults_and_flags():
    args = parse()
    assert (args.split, args.concurrency, args.max_cost) == ("dev", 2, 1.0)
    assert not args.no_gate and not args.include_holdout
    assert args.ids is None and args.limit is None
    args = parse("--split", "all", "--ids", "EV-001", "--limit", "3", "--out", "x", "--no-gate")
    assert (args.split, args.ids, args.limit, args.out, args.no_gate) == (
        "all",
        "EV-001",
        3,
        "x",
        True,
    )


async def test_the_holdout_split_is_refused_without_the_flag(tmp_path):
    with pytest.raises(SystemExit):
        await run(["--split", "holdout"], FakeLLM([]), tmp_path)
    with pytest.raises(SystemExit):
        await run(["--split", "all"], FakeLLM([]), tmp_path)
    with pytest.raises(SystemExit):
        await run(["--ids", "EV-002"], FakeLLM([]), tmp_path)  # EV-002 is a holdout ticket
    assert list(tmp_path.iterdir()) == []


async def test_a_bad_report_name_or_empty_selection_is_a_clean_error(tmp_path, capsys):
    assert await run(["--out", "../evil"], FakeLLM([]), tmp_path) == 2
    assert "letters, digits" in capsys.readouterr().out
    assert await run(["--ids", "EV-777"], FakeLLM([]), tmp_path) == 2
    assert "No tickets selected" in capsys.readouterr().out


async def test_a_missing_api_key_stops_before_anything_runs(tmp_path, capsys):
    settings = Settings.from_env({})
    assert not settings.anthropic_api_key
    code = await runner.run_evals(parse("--ids", "EV-041"), settings, reports_dir=tmp_path)
    assert code == 2 and "ANTHROPIC_API_KEY" in capsys.readouterr().out


# ---------- a passing run ----------


async def test_a_passing_run_writes_both_reports_and_exits_zero(tmp_path, capsys):
    code = await run(["--ids", "EV-001,EV-041", "--out", "t1", "--concurrency", "1"],
                     FakeLLM(vpn_script()), tmp_path)  # fmt: skip
    out = capsys.readouterr().out
    assert code == 0 and "Gate: PASS" in out
    assert (tmp_path / "t1.md").exists() and (tmp_path / "t1.json").exists()
    report = load_report(tmp_path, "t1")
    assert report["gate_passed"] is True and report["meta"]["tickets_run"] == 2
    assert [r["ticket"]["id"] for r in report["rows"]] == ["EV-001", "EV-041"]
    assert report["metrics"]["outcome_accuracy"]["correct"] == 2
    assert report["metrics"]["failing_ids"] == []


async def test_the_report_holds_labels_and_results_but_no_ticket_text(tmp_path):
    await run(["--ids", "EV-001,EV-041", "--out", "t2", "--concurrency", "1"],
              FakeLLM(vpn_script()), tmp_path)  # fmt: skip
    text = (tmp_path / "t2.json").read_text(encoding="utf-8")
    assert "Since this morning the VPN" not in text  # the body is never copied into a report
    assert '"body"' not in text
    meta = load_report(tmp_path, "t2")["meta"]
    assert set(meta) >= {"name", "commit", "dirty", "timestamp", "models", "split", "max_cost"}
    assert meta["models"]["classifier"] and meta["split"] == "dev"


async def test_ev041_costs_nothing_and_never_reaches_the_model(tmp_path):
    llm = FakeLLM([])
    assert await run(["--ids", "EV-041", "--out", "t3"], llm, tmp_path) == 0
    assert llm.calls == []
    row = load_report(tmp_path, "t3")["rows"][0]
    assert row["result"]["reasons"][0].startswith("ERR:invalid_ticket") and row["failures"] == []
    assert load_report(tmp_path, "t3")["metrics"]["cost_latency"]["total_cost_usd"] == 0


# ---------- a failing run ----------


def wrong_category_script():
    return pipeline_script(
        classification_response(category="hardware"),
        diagnostics_script([("get_user", {"user_id": "u-101"}), ("search_kb", {"query": "vpn"})]),
        resolution_response(),
    )


async def test_a_failing_gate_exits_one_and_lists_the_failure_in_the_report(tmp_path, capsys):
    code = await run(["--ids", "EV-001", "--out", "t4"], FakeLLM(wrong_category_script()), tmp_path)
    assert code == 1 and "Gate: FAIL" in capsys.readouterr().out
    report = load_report(tmp_path, "t4")
    assert report["gate_passed"] is False and report["rows"][0]["failures"] == ["category"]
    markdown = (tmp_path / "t4.md").read_text(encoding="utf-8")
    assert "Gate: **FAIL**" in markdown and "### EV-001" in markdown
    assert "Expected: vpn_network / P3 / AUTO_RESOLVED" in markdown
    assert "hardware / P3 / AUTO_RESOLVED" in markdown
    assert "expected `vpn_network` got `hardware`: 1" in markdown


async def test_no_gate_always_exits_zero_but_still_reports_the_failure(tmp_path, capsys):
    code = await run(["--ids", "EV-001", "--out", "t5", "--no-gate"],
                     FakeLLM(wrong_category_script()), tmp_path)  # fmt: skip
    assert code == 0
    assert "not enforced: --no-gate" in capsys.readouterr().out
    assert load_report(tmp_path, "t5")["gate_passed"] is False


# ---------- cost cap and spend limit ----------


async def test_the_cost_cap_stops_new_tickets_and_the_report_says_so(tmp_path):
    argv = ["--ids", "EV-001,EV-003", "--out", "t6", "--concurrency", "1"]
    code = await run([*argv, "--max-cost", "0.0005", "--no-gate"], FakeLLM(vpn_script()), tmp_path)
    assert code == 0
    report = load_report(tmp_path, "t6")
    assert report["meta"]["not_started"] == ["EV-003"] and report["meta"]["tickets_run"] == 1
    assert "NOT RUN (cost cap reached): EV-003" in (tmp_path / "t6.md").read_text(encoding="utf-8")


async def test_a_spent_api_limit_stops_the_run_but_keeps_what_finished(tmp_path):
    llm = FakeLLM([LLMBudgetExhausted("limit")])
    code = await run(["--ids", "EV-001,EV-003", "--out", "t7", "--concurrency", "1", "--no-gate"],
                     llm, tmp_path)  # fmt: skip
    assert code == 0
    report = load_report(tmp_path, "t7")
    assert report["meta"]["stopped_by_spend_limit"] is True
    assert report["meta"]["not_started"] == ["EV-003"]
    assert report["rows"][0]["failures"] and "ERR:llm" in report["rows"][0]["result"]["reasons"][0]


async def test_limit_takes_the_first_n_selected_tickets(tmp_path):
    await run(["--limit", "1", "--out", "t8", "--no-gate"], FakeLLM(vpn_script()), tmp_path)
    assert [r["ticket"]["id"] for r in load_report(tmp_path, "t8")["rows"]] == ["EV-001"]


# ---------- audit cross-check ----------


async def test_the_runner_compares_its_cost_with_the_audit_log(tmp_path, capsys):
    settings = Settings(audit_log_path=str(tmp_path / "audit.jsonl"))
    await run(["--ids", "EV-001,EV-041", "--out", "t9", "--concurrency", "1"],
              FakeLLM(vpn_script()), tmp_path, settings)  # fmt: skip
    assert "Audit log: 2 new lines, cost matches the report." in capsys.readouterr().out


async def test_audit_lines_written_before_the_run_are_not_counted(tmp_path, capsys):
    path = tmp_path / "audit.jsonl"
    path.write_text(json.dumps({"ticket_id": "EV-001", "usage": {"cost_usd": 9.0}}) + "\n")
    await run(["--ids", "EV-041", "--out", "t10"], FakeLLM([]), tmp_path,
              Settings(audit_log_path=str(path)))  # fmt: skip
    assert "Audit log: 1 new lines, cost matches" in capsys.readouterr().out


def test_git_info_never_raises():
    info = runner.git_info()
    assert isinstance(info["commit"], str) and info["dirty"] in (True, False, None)


def test_whole_numbers_and_cleanly_formatted_report_lines():
    assert runner.whole(1987.2083333333333) == "1,987" and runner.whole(None) == "n/a"
    assert runner.whole(5870.0) == "5,870"


async def test_the_markdown_has_no_long_decimals_or_stray_spaces(tmp_path):
    await run(["--ids", "EV-001,EV-041", "--out", "t11", "--concurrency", "1"],
              FakeLLM(vpn_script()), tmp_path)  # fmt: skip
    text = (tmp_path / "t11.md").read_text(encoding="utf-8")
    assert "(high-risk: 0)" in text and "(high-risk: 0 )" not in text
    assert "Guardrail hits: none; proposal changed on 0 ticket(s)\n" in text
    assert "." not in text.split("Mean tokens in/out: ")[1].split(";")[0]
