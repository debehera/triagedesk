"""scripts/cache_report.py reads a report file only (Day 11). No API."""

import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "cache_report", Path(__file__).resolve().parent.parent / "scripts" / "cache_report.py"
)
cache_report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cache_report)


def step(name, read, write, inp=100):
    usage = {"input_tokens": inp, "cache_read_tokens": read, "cache_write_tokens": write}
    return {"step": name, "detail": {"usage": usage}, "ms": 1}


REPORT = {
    "meta": {"name": "t"},
    "rows": [
        {"result": {"trace": [step("classify", 0, 2000), step("resolve", 0, 1000)]}},
        {"result": {"trace": [step("classify", 2000, 0), step("resolve", 1000, 0)]}},
        {"result": {"trace": [{"step": "validate", "detail": {}}]}},
    ],
}


def test_collect_sums_reads_writes_and_cold_tickets_per_step():
    data = cache_report.collect(REPORT)
    assert data["classify"] == dict(tickets=2, cold_tickets=1, input=200, read=2000, write=2000)
    assert data["resolve"]["read"] == 1000 and data["diagnose"]["tickets"] == 0


def test_render_shows_reuse_and_skips_steps_that_never_ran():
    text = cache_report.render(REPORT)
    assert "classify" in text and "resolve" in text and "diagnose" not in text.split("\n\n")[1]
    assert "50%" in text  # 2000 read of 4000 cacheable


def test_main_reads_a_file_and_reports_bad_input(tmp_path, capsys):
    path = tmp_path / "r.json"
    path.write_text(json.dumps(REPORT), encoding="utf-8")
    assert cache_report.main(["x", str(path)]) == 0
    assert "Cache report for 't'" in capsys.readouterr().out
    assert cache_report.main(["x", str(tmp_path / "missing.json")]) == 2
    assert cache_report.main(["x"]) == 2
