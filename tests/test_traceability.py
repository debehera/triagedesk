"""The requirement-to-evidence table is complete, real and up to date (Day 13). Offline."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import traceability

ROOT = Path(__file__).resolve().parent.parent


def test_every_must_requirement_has_real_evidence():
    _, problems = traceability.build()
    assert problems == []


def test_the_committed_table_matches_the_generator():
    text, _ = traceability.build()
    committed = (ROOT / "docs" / "10-traceability.md").read_text(encoding="utf-8")
    assert committed == text, "run: python scripts/traceability.py --write"


def test_the_prd_is_fully_read():
    reqs = traceability.read_requirements((ROOT / "docs" / "PRD.md").read_text(encoding="utf-8"))
    ids = {r["id"] for r in reqs}
    assert {"FR-1", "FR-91", "US-1", "US-7", "NFR-1", "NFR-10"} <= ids
    assert len(ids) == len(reqs)  # no duplicates


def test_evidence_that_points_at_nothing_is_reported(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "PRD.md").write_text(
        "| FR-1 | M | Do the thing. |\n| FR-2 | C | Nice to have. |\n| FR-3 | M | Another. |\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_real():\n    pass\n", encoding="utf-8")
    (tmp_path / "docs" / "traceability-evidence.json").write_text(
        json.dumps(
            {"FR-1": [["tests/test_a.py", "def test_gone"]], "FR-9": [["tests/test_a.py", ""]]}
        ),
        encoding="utf-8",
    )
    table, problems = traceability.build(tmp_path)
    assert any("FR-1" in p and "test_gone" in p for p in problems)
    assert any("FR-3" in p and "no evidence" in p for p in problems)  # a Must with nothing
    assert any("FR-9" in p and "not in the PRD" in p for p in problems)
    assert not any("FR-2" in p for p in problems)  # a Could may be deferred
    assert "Not built (Could)" in table
