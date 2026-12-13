"""Relative links and images in the README and design docs must point at real files."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [
    ROOT / "README.md",
    ROOT / "CHANGELOG.md",
    ROOT / "SECURITY.md",
    ROOT / "docs" / "DESIGN-DECISIONS.md",
    ROOT / "docs" / "ARCHITECTURE.md",
    ROOT / "docs" / "PROJECT-STRUCTURE.md",
]
REPORTS = ROOT / "evals" / "reports"
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")


def _relative_targets(path: Path):
    for target in LINK.findall(path.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        yield target.split("#", 1)[0]


def test_relative_links_and_images_exist():
    missing = []
    for doc in DOCS:
        for target in _relative_targets(doc):
            if not target or target.startswith("evals/reports/") and not REPORTS.exists():
                continue  # reports are committed in the repository, not in every export
            if not (doc.parent / target).exists():
                missing.append(f"{doc.name}: {target}")
    assert not missing, missing


def test_readme_screenshots_are_small_and_present():
    assets = ROOT / "docs" / "assets"
    pngs = sorted(assets.glob("screenshot-*.png"))
    assert len(pngs) >= 3
    for png in pngs:
        assert png.stat().st_size < 500_000, png.name


def test_readme_has_the_live_url_and_license():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "https://triagedesk-c40b.onrender.com" in text
    assert (ROOT / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
