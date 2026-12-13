"""Static checks of the deployment files (Day 13). No Docker, no network.

They catch the mistakes that otherwise only show up after a 5-minute cloud build:
a secret copied into the image, a missing folder, an env var the app never reads.
"""

from __future__ import annotations

import re
from pathlib import Path

from src.config import Settings

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
DOCKERIGNORE = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
RENDER = (ROOT / "render.yaml").read_text(encoding="utf-8")
CONFIG = (ROOT / "src" / "config.py").read_text(encoding="utf-8")


def _copied_paths() -> list[str]:
    return [
        line.split()[1]
        for line in DOCKERFILE.splitlines()
        if line.startswith("COPY ") and not line.startswith("COPY --")
    ]


def test_image_contains_everything_the_app_and_mcp_servers_import():
    copied = _copied_paths()
    for needed in ("src", "mcp_servers", "data", "evals/tickets.jsonl", "requirements.txt"):
        assert needed in copied, f"Dockerfile does not COPY {needed}"
    for path in (ROOT / "src", ROOT / "mcp_servers"):  # top-level packages the code imports
        for py in path.rglob("*.py"):
            for match in re.finditer(r"^(?:from|import) (\w+)", py.read_text("utf-8"), re.M):
                top = match.group(1)
                if top in {"evals", "scripts", "tests"}:
                    raise AssertionError(f"{py.name} imports {top}, which is not in the image")


def test_no_secret_or_dev_folder_is_copied_into_the_image():
    for bad in (".env", "logs", "tests", "docs", ".git", "evals/reports"):
        assert bad not in _copied_paths()
    for must_ignore in (".env", ".git", ".venv", "logs", "evals/reports", "uv.lock"):
        assert must_ignore in DOCKERIGNORE, f".dockerignore must list {must_ignore}"
    assert "COPY . " not in DOCKERFILE  # copying everything would bypass the list above


def test_container_runs_as_non_root_and_binds_to_port_variable():
    assert "USER app" in DOCKERFILE
    assert "--host 0.0.0.0" in DOCKERFILE and "${PORT:-8000}" in DOCKERFILE
    assert "AUDIT_LOG_PATH=/tmp/audit.jsonl" in DOCKERFILE  # the app directory is not the place


def test_render_blueprint_declares_health_check_and_keeps_the_key_secret():
    assert "runtime: docker" in RENDER and "plan: free" in RENDER
    assert "healthCheckPath: /healthz" in RENDER
    key_block = RENDER.split("key: ANTHROPIC_API_KEY", 1)[1].split("- key:", 1)[0]
    assert "sync: false" in key_block and "value:" not in key_block
    assert "sk-ant" not in RENDER and "sk-" not in RENDER.replace("triagedesk", "")


def test_render_env_vars_are_all_read_by_settings_and_match_the_defaults():
    pairs = re.findall(r'- key: (\w+)\n\s+(?:value: "?([^"\n]+)"?|sync: false)', RENDER)
    keys = {k: v for k, v in pairs}
    for key in keys:
        assert key in CONFIG, f"render.yaml sets {key} but Settings never reads it"
    d = Settings()
    assert keys["TRUSTED_PROXY"] == "true"  # behind Render's proxy, or every visitor shares one IP
    assert int(keys["DAILY_CALL_CAP"]) == d.daily_call_cap
    assert int(keys["RATE_LIMIT_PER_MINUTE"]) == d.rate_limit_per_minute
    assert int(keys["MAX_CONCURRENT_TRIAGES"]) == d.max_concurrent_triages
    assert float(keys["REQUEST_TIMEOUT_SECONDS"]) == d.request_timeout_seconds
    assert keys["MODEL_CLASSIFIER"] == d.model_classifier
    assert keys["MODEL_RESOLVER"] == d.model_resolver
    assert keys["AUDIT_LOG_PATH"].startswith("/tmp/")


def test_holdout_report_json_can_be_committed():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "!evals/reports/holdout*.json" in ignore
    assert "evals/reports/*.json" in ignore  # scratch reports stay local
