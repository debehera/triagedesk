"""Shared pytest fixtures (extended on Day 5 with fakes)."""

import pytest

from mcp_servers.common import reset_faults


@pytest.fixture(autouse=True)
def _clean_fault_injection(monkeypatch):
    """No test may inherit a FAULT_INJECT setting, and TIMEOUT_ONCE state never leaks."""
    monkeypatch.delenv("FAULT_INJECT", raising=False)
    reset_faults()
    yield
    reset_faults()


@pytest.fixture(autouse=True)
def _no_default_audit_log(monkeypatch):
    """Offline tests never write to the real logs/audit.jsonl.

    A test that wants to see audit output passes Settings(audit_log_path=<tmp file>).
    """
    import src.coordinator as coordinator
    from src.config import Settings

    real_write = coordinator.write_audit
    default_path = Settings().audit_log_path

    def guarded(result, settings, **kwargs):
        if settings.audit_log_path == default_path:
            return False
        return real_write(result, settings, **kwargs)

    monkeypatch.setattr(coordinator, "write_audit", guarded)
