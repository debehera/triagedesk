"""The audit log (Day 9): schema, redaction, concurrency, and failures that never break triage."""

import asyncio
import json
import re

from src.audit import build_record, redact_pii, ticket_hash, write_audit
from src.config import Settings
from src.schemas import Classification, GuardrailHit, Outcome, TriageResult, Usage
from tests.fakes import FakeLLM
from tests.test_coordinator import raw_ticket, run, vpn_hub, vpn_script

KEYS = {
    "ts", "ticket_id", "ticket_hash", "category", "severity", "confidence", "risk_flags", "tools",
    "guardrail_hits", "final_outcome", "reasons", "usage", "latency_ms", "models",
}  # fmt: skip


def settings_for(path) -> Settings:
    return Settings(audit_log_path=str(path))


def lines(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def simple_result(**overrides) -> TriageResult:
    base = {"ticket_id": "T-1", "final_outcome": Outcome.ESCALATED}
    return TriageResult(**{**base, **overrides})


# ---------- redact_pii and hash ----------


def test_redact_pii_replaces_emails_and_phone_numbers():
    text = "mail jane.doe+it@corp.example.com or call +1 (555) 123-4567 / 020 7946 0958 now"
    out = redact_pii(text)
    assert "[EMAIL]" in out and out.count("[PHONE]") == 2
    assert "@" not in out and "555" not in out and "7946" not in out
    assert redact_pii("error code 404 on u-101") == "error code 404 on u-101"


def test_ticket_hash_is_stable_short_hex_and_sensitive_to_the_text():
    a = ticket_hash("VPN down", "since morning")
    assert a == ticket_hash("VPN down", "since morning")
    assert re.fullmatch(r"[0-9a-f]{12}", a)
    assert a != ticket_hash("VPN down", "since morning!")
    assert a != ticket_hash("VPN", "down\nsince morning")


# ---------- the record ----------


async def test_a_triaged_ticket_writes_one_line_with_the_documented_fields(tmp_path):
    path = tmp_path / "logs" / "audit.jsonl"  # the folder does not exist yet
    result = await run(raw_ticket(), FakeLLM(vpn_script()), vpn_hub(), settings_for(path))
    (record,) = lines(path)
    assert set(record) == KEYS
    assert record["ticket_id"] == "EV-001" and record["final_outcome"] == "AUTO_RESOLVED"
    assert record["category"] == "vpn_network" and record["severity"] == "P3"
    assert [t["name"] for t in record["tools"]] == ["get_user", "search_kb"]
    assert all(set(t) == {"name", "ok", "ms"} for t in record["tools"])
    assert record["usage"]["cost_usd"] > 0 and record["usage"]["input_tokens"] > 0
    assert record["usage"]["cost_usd"] == round(result.usage.cost_usd, 6)
    assert set(record["usage"]) == {
        "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "cost_usd",
    }  # fmt: skip
    assert record["models"]["classifier"] and record["ts"].endswith("+00:00")
    assert record["ticket_hash"] == ticket_hash(
        "VPN says authentication failed", "Since this morning the VPN rejects my login."
    )


async def test_each_ticket_appends_one_line(tmp_path):
    path = tmp_path / "audit.jsonl"
    settings = settings_for(path)
    for n in range(3):
        await run(raw_ticket(id=f"T-{n}"), FakeLLM(vpn_script()), vpn_hub(), settings)
    assert [r["ticket_id"] for r in lines(path)] == ["T-0", "T-1", "T-2"]


async def test_an_invalid_ticket_is_logged_too_with_an_error_reason(tmp_path):
    path = tmp_path / "audit.jsonl"
    await run(raw_ticket(body="   "), FakeLLM([]), vpn_hub(), settings_for(path))
    (record,) = lines(path)
    assert record["final_outcome"] == "ESCALATED" and record["category"] is None
    assert record["reasons"][0].startswith("ERR:invalid_ticket")


async def test_guardrail_hits_are_logged_by_rule_id_only(tmp_path):
    path = tmp_path / "audit.jsonl"
    llm = FakeLLM(vpn_script())
    result = await run(
        raw_ticket(subject="my laptop was stolen", body="stolen from my car"),
        llm,
        vpn_hub(),
        settings_for(path),
    )
    (record,) = lines(path)
    assert record["guardrail_hits"] == [{"rule_id": h.rule_id} for h in result.guardrail_hits]
    assert any(h["rule_id"] == "G1" for h in record["guardrail_hits"])


# ---------- privacy ----------


async def test_no_ticket_text_or_pii_reaches_the_file(tmp_path):
    path = tmp_path / "audit.jsonl"
    subject = "Jane Doe cannot sign in, call me"
    body = "Reach me at jane.doe@corp.example.com or +44 20 7946 0958. My password is Tr0ub4dor&3"
    thread = [{"role": "requester", "text": "Secret thread sentence about ZEBRA-42"}]
    await run(
        raw_ticket(subject=subject, body=body, thread=thread),
        FakeLLM(vpn_script()),
        vpn_hub(),
        settings_for(path),
    )
    text = path.read_text(encoding="utf-8")
    for needle in ("Jane Doe", "cannot sign in", "jane.doe", "corp.example.com", "7946",
                   "Tr0ub4dor", "ZEBRA-42", "rejects my login"):  # fmt: skip
        assert needle not in text, needle


def test_reasons_are_redacted_before_they_are_written():
    key = "sk-ant-api03-" + "A1b2C3d4" * 6
    result = simple_result(
        reasons=[f"ERR:llm: contact bob@example.org or +1 555 123 4567 {key}"],
        guardrail_hits=[
            GuardrailHit(
                rule_id="G3", message="secret bob@example.org",
                from_outcome=Outcome.AUTO_RESOLVED, to_outcome=Outcome.ESCALATED,
            )
        ],
    )  # fmt: skip
    record = build_record(result, Settings(), hash_="abc")
    flat = json.dumps(record)
    assert "bob@example.org" not in flat and "555" not in flat and key not in flat
    assert "[EMAIL]" in flat and "[PHONE]" in flat
    assert record["guardrail_hits"] == [{"rule_id": "G3"}]  # messages are not logged at all


def test_a_result_without_a_classification_has_null_fields():
    record = build_record(simple_result(usage=Usage()), Settings(), hash_="h")
    assert record["category"] is None and record["confidence"] is None
    assert record["risk_flags"] == [] and record["tools"] == []
    cls = Classification(
        category="vpn_network", severity="P3", confidence=0.8, affected_system="x", summary="y"
    )
    assert (
        build_record(simple_result(classification=cls), Settings(), hash_="h")["confidence"] == 0.8
    )


# ---------- concurrency and failures ----------


async def test_fifty_concurrent_writes_make_fifty_valid_lines(tmp_path):
    path = tmp_path / "audit.jsonl"
    settings = settings_for(path)

    async def one(n: int) -> bool:
        result = simple_result(ticket_id=f"T-{n}", reasons=["x" * 2000])
        return await asyncio.to_thread(write_audit, result, settings, hash_=f"{n:012d}")

    assert all(await asyncio.gather(*(one(n) for n in range(50))))
    records = lines(path)  # every line must parse
    assert len(records) == 50 and len({r["ticket_id"] for r in records}) == 50


def test_an_unwritable_path_returns_false_and_does_not_raise(tmp_path, capsys):
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("I am a file")
    path = blocker / "audit.jsonl"  # a folder cannot be created below a file
    assert write_audit(simple_result(), settings_for(path), hash_="h") is False
    assert "audit: could not write" in capsys.readouterr().err


async def test_triage_still_returns_its_result_when_the_audit_write_fails(tmp_path):
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("I am a file")
    result = await run(
        raw_ticket(), FakeLLM(vpn_script()), vpn_hub(), settings_for(blocker / "audit.jsonl")
    )
    assert result.final_outcome is Outcome.AUTO_RESOLVED


async def test_triage_survives_even_if_write_audit_itself_raises(tmp_path, monkeypatch):
    import src.coordinator as coordinator

    def boom(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(coordinator, "write_audit", boom)
    result = await run(raw_ticket(), FakeLLM(vpn_script()), vpn_hub(), settings_for(tmp_path / "a"))
    assert result.final_outcome is Outcome.AUTO_RESOLVED


async def test_offline_tests_with_default_settings_write_no_log(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    await run(raw_ticket(), FakeLLM(vpn_script()), vpn_hub())  # default Settings
    assert not (tmp_path / "logs").exists()
