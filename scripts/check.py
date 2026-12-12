"""One command for the offline quality checks (Day 11): lint, then the unit tests.

    python scripts/check.py          # ruff, then pytest -q -x; prints a short summary
    python scripts/check.py --quick  # ruff only
    python scripts/check.py --hook   # for the Claude Code hook: silent when fine

No API calls, no cost. Exit code 0 means everything passed, 1 a check failed. In `--hook` mode
a failure prints the lint output to stderr and exits 2, which Claude Code shows to the model
(it only runs ruff, which takes a second; the full tests are too slow to run after every edit,
and it ignores edits to files that are not Python). The project's virtual environment is used
when it exists, so the hook works even if Claude Code was started outside the venv.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINT_PATHS = ["src", "tests", "mcp_servers", "scripts", "evals"]
Runner = Callable[[list[str]], tuple[int, str]]


def python_executable() -> str:
    """The project's venv interpreter if there is one, else the current interpreter."""
    for candidate in (ROOT / ".venv" / "Scripts" / "python.exe", ROOT / ".venv" / "bin" / "python"):
        if candidate.exists():
            return str(candidate)
    return sys.executable


def run_command(command: list[str]) -> tuple[int, str]:
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    return done.returncode, (done.stdout + done.stderr).strip()


def lint_command() -> list[str]:
    return [python_executable(), "-m", "ruff", "check", *LINT_PATHS]


def test_command() -> list[str]:
    return [python_executable(), "-m", "pytest", "-q", "-x"]


def last_lines(text: str, count: int) -> str:
    return "\n".join(text.splitlines()[-count:])


def run_checks(*, quick: bool, runner: Runner = run_command) -> tuple[bool, list[str]]:
    """Run the checks in order and stop at the first failure. Returns (ok, report lines)."""
    report: list[str] = []
    steps = [("ruff", lint_command())]
    if not quick:
        steps.append(("pytest", test_command()))
    for name, command in steps:
        code, output = runner(command)
        if code != 0:
            report.append(f"FAILED: {name}")
            report.append(last_lines(output, 40))
            return False, report
        report.append(f"ok: {name} ({last_lines(output, 1)})")
    return True, report


def edited_file(stdin_text: str) -> str | None:
    """The file path a Claude Code hook event is about (None if there is none)."""
    try:
        data = json.loads(stdin_text)
        path = (data.get("tool_input") or {}).get("file_path")
    except (ValueError, AttributeError):
        return None
    return path if isinstance(path, str) else None


def main(argv: list[str], stdin_text: str = "", runner: Runner = run_command) -> int:
    if "--hook" in argv:
        path = edited_file(stdin_text)
        if path is not None and not path.endswith(".py"):
            return 0  # a doc, JSON or Markdown edit needs no lint
        ok, report = run_checks(quick=True, runner=runner)
        if not ok:
            print("\n".join(report), file=sys.stderr)
            return 2
        return 0
    ok, report = run_checks(quick="--quick" in argv, runner=runner)
    print("\n".join(report))
    print("ALL CHECKS PASSED" if ok else "CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    args = sys.argv[1:]
    # Only the hook gets an event on stdin; reading it otherwise could wait forever.
    raw = sys.stdin.read() if "--hook" in args and sys.stdin and not sys.stdin.isatty() else ""
    raise SystemExit(main(args, raw))
