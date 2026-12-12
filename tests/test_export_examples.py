"""scripts/export_examples.py picks one AUTO and one ESCALATED row (Day 11). Offline."""

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "export_examples", ROOT / "scripts/export_examples.py"
)
mod = importlib.util.module_from_spec(spec)
sys.modules["export_examples"] = mod
spec.loader.exec_module(mod)


def row(ticket_id, outcome):
    return {"ticket": {"id": ticket_id}, "result": {"final_outcome": outcome}}


REPORT = {
    "meta": {"name": "r"},
    "rows": [
        row("A", "PENDING_APPROVAL"),
        row("B", "ESCALATED"),
        row("C", "AUTO_RESOLVED"),
        row("D", "ESCALATED"),
    ],  # fmt: skip
}


def test_the_first_row_of_each_outcome_is_picked():
    out = mod.build(REPORT)
    assert out["auto_resolved"]["ticket"]["id"] == "C"
    assert out["escalated"]["ticket"]["id"] == "B" and out["source"] == "r"


def test_main_writes_the_file_and_reports_problems(tmp_path, capsys):
    src, dst = tmp_path / "r.json", tmp_path / "o.json"
    src.write_text(json.dumps(REPORT), encoding="utf-8")
    assert mod.main(["x", str(src), str(dst)]) == 0
    assert json.loads(dst.read_text(encoding="utf-8"))["escalated"]["ticket"]["id"] == "B"
    src.write_text(json.dumps({"rows": [row("A", "ESCALATED")]}), encoding="utf-8")
    assert mod.main(["x", str(src), str(dst)]) == 1
    assert mod.main(["x", str(tmp_path / "missing.json"), str(dst)]) == 2
    assert mod.main(["x"]) == 2
