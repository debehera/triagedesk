"""scripts/check.py, scripts/export_ticket.py and the Claude Code config files (Day 11). Offline."""

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


check = load("check")
export_ticket = load("export_ticket")


class Recorder:
    def __init__(self, codes):
        self.codes = list(codes)
        self.commands = []

    def __call__(self, command):
        self.commands.append(command)
        return self.codes.pop(0), "line one\n12 passed in 3.2s"


# ---------- check.py ----------


def test_both_checks_run_in_order_and_pass():
    runner = Recorder([0, 0])
    ok, report = check.run_checks(quick=False, runner=runner)
    assert ok and [c[2] for c in runner.commands] == ["ruff", "pytest"]
    assert report == ["ok: ruff (12 passed in 3.2s)", "ok: pytest (12 passed in 3.2s)"]


def test_the_first_failure_stops_the_run():
    runner = Recorder([1])
    ok, report = check.run_checks(quick=False, runner=runner)
    assert not ok and len(runner.commands) == 1 and report[0] == "FAILED: ruff"


def test_quick_runs_only_ruff():
    runner = Recorder([0])
    assert check.run_checks(quick=True, runner=runner)[0] and len(runner.commands) == 1


def test_main_exit_codes_and_summary(capsys):
    assert check.main([], runner=Recorder([0, 0])) == 0
    assert "ALL CHECKS PASSED" in capsys.readouterr().out
    assert check.main([], runner=Recorder([0, 1])) == 1
    assert "CHECKS FAILED" in capsys.readouterr().out


def test_hook_mode_is_silent_when_fine_and_exits_two_on_a_lint_error(capsys):
    event = json.dumps({"tool_input": {"file_path": "src/x.py"}})
    assert check.main(["--hook"], event, Recorder([0])) == 0
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
    assert check.main(["--hook"], event, Recorder([1])) == 2
    assert "FAILED: ruff" in capsys.readouterr().err


def test_hook_mode_skips_files_that_are_not_python():
    runner = Recorder([])
    event = json.dumps({"tool_input": {"file_path": "docs/readme.md"}})
    assert check.main(["--hook"], event, runner) == 0 and runner.commands == []


@pytest.mark.parametrize("text", ["", "not json", "[]", '{"tool_input": null}'])
def test_edited_file_survives_bad_input(text):
    assert check.edited_file(text) is None


def test_the_hook_lints_everything_even_without_a_file_path():
    runner = Recorder([0])
    assert check.main(["--hook"], "", runner) == 0 and len(runner.commands) == 1


# ---------- export_ticket.py ----------


def test_export_writes_a_dev_ticket(tmp_path):
    path = export_ticket.export("EV-001", tmp_path / "t.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["id"] == "EV-001" and "expected" not in data and "split" not in data


def test_export_refuses_holdout_and_unknown_ids(tmp_path):
    with pytest.raises(SystemExit):
        export_ticket.export("EV-002", tmp_path / "t.json")  # a holdout ticket
    with pytest.raises(SystemExit):
        export_ticket.export("EV-777", tmp_path / "t.json")
    assert not (tmp_path / "t.json").exists()


# ---------- the Claude Code files ----------


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    head = text.split("---\n", 2)[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines()), text


@pytest.mark.parametrize("name", ["run-evals", "triage-sample"])
def test_slash_commands_have_the_required_frontmatter(name):
    meta, body = frontmatter(ROOT / ".claude" / "commands" / f"{name}.md")
    assert meta["description"] and meta["argument-hint"] and "$ARGUMENTS" in body


def test_run_evals_command_protects_the_holdout_and_the_thresholds():
    _, body = frontmatter(ROOT / ".claude" / "commands" / "run-evals.md")
    assert "NEVER run `--split holdout`" in body and "scripts/check.py" in body
    assert "Never change a gate threshold" in body


def test_the_hook_runs_check_after_edits_and_uses_a_valid_shape():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    (group,) = settings["hooks"]["PostToolUse"]
    assert group["matcher"] == "Edit|Write|MultiEdit"
    (hook,) = group["hooks"]
    assert hook["type"] == "command" and hook["command"] == "python scripts/check.py --hook"


def test_mcp_json_lists_both_servers_with_existing_scripts_and_no_secrets():
    text = (ROOT / ".mcp.json").read_text(encoding="utf-8")
    servers = json.loads(text)["mcpServers"]
    assert set(servers) == {"triagedesk-directory", "triagedesk-itsm"}
    for server in servers.values():
        assert server["type"] == "stdio" and (ROOT / server["args"][0]).is_file()
    assert not re.search(r"sk-[A-Za-z0-9_-]{20,}", text) and "API_KEY" not in text


def test_claude_md_states_the_hard_rules():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    for phrase in ("NEVER run, read or tune against the holdout", "NEVER weaken a guardrail",
                   "scripts/check.py", "src/schemas.py", "docs/handoff"):  # fmt: skip
        assert phrase in text


def test_a_normal_run_never_waits_for_stdin():
    """Regression: the script once blocked reading stdin when it was not in hook mode."""
    import subprocess

    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "check.py"), "--quick"],
        stdin=subprocess.PIPE,  # open and silent: a read would hang
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=ROOT,
    )
    try:
        assert proc.wait(timeout=120) == 0
    finally:
        proc.kill()
