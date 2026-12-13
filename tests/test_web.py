"""The web API with a scripted fake model and fake hub (Day 12). No network, no real servers."""

import asyncio
import json
import logging
import re
from pathlib import Path

import httpx
import pytest

import src.web.app as web
from src.config import Settings
from src.coordinator import triage
from src.llm import LLMBudgetExhausted
from tests.fakes import FakeLLM
from tests.test_coordinator import raw_ticket, vpn_hub, vpn_script

STATIC = Path(web.__file__).parent / "static"
GOOD = {"subject": "VPN says authentication failed", "body": "Since this morning the VPN fails.",
        "requester_id": "u-101"}  # fmt: skip


def make_settings(tmp_path, **kw):
    return Settings(audit_log_path=str(tmp_path / "audit.jsonl"), **kw)


def client_for(app):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
async def canned():
    """One real TriageResult (from the fake pipeline) for tests that stub `triage`."""
    return await triage(raw_ticket(), llm=FakeLLM(vpn_script()), hub=vpn_hub(),
                        settings=Settings.from_env({}))  # fmt: skip


@pytest.fixture
def stub_triage(monkeypatch, canned):
    """Replace `triage` with a counter that returns the canned result (no model, instant)."""
    calls = []

    async def fake(ticket, *, llm, hub, settings):
        calls.append(ticket)
        return canned

    monkeypatch.setattr(web, "triage", fake)
    return calls


@pytest.fixture
async def app_client(tmp_path, stub_triage):
    app = web.create_app(make_settings(tmp_path), llm=FakeLLM([]), hub=vpn_hub())
    async with client_for(app) as client:
        yield client


# ---------- read-only endpoints ----------


async def test_healthz_is_ok_and_never_calls_the_model(tmp_path):
    llm = FakeLLM([])
    app = web.create_app(make_settings(tmp_path), llm=llm, hub=vpn_hub())
    async with client_for(app) as client:
        response = await client.get("/healthz")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
    assert llm.calls == []


async def test_samples_are_the_eight_public_dev_tickets_without_labels(app_client):
    data = (await app_client.get("/api/samples")).json()
    samples = data["samples"]
    assert len(samples) == 8
    assert all(set(s) == {"id", "subject", "body", "requester_id"} for s in samples)
    assert "expected" not in json.dumps(data) and "split" not in json.dumps(data)


def test_a_public_holdout_ticket_is_never_served(monkeypatch):
    items = [
        {"id": "EV-900", "split": "holdout", "public": True, "subject": "s", "body": "b",
         "requester_id": "u-101"},
        {"id": "EV-901", "split": "dev", "public": True, "subject": "s", "body": "b",
         "requester_id": "u-101"},
        {"id": "EV-902", "split": "dev", "public": False, "subject": "s", "body": "b",
         "requester_id": "u-101"},
    ]  # fmt: skip
    monkeypatch.setattr(web, "load_items", lambda: items)
    assert [s["id"] for s in web.load_samples()] == ["EV-901"]


async def test_requesters_lists_15_users_including_the_disabled_one(app_client):
    users = (await app_client.get("/api/requesters")).json()["requesters"]
    assert len(users) == 15 and all(set(u) == {"id", "name", "role", "status"} for u in users)
    assert [u["id"] for u in users if u["status"] == "disabled"] == ["u-115"]
    assert "email" not in json.dumps(users)


async def test_the_index_page_and_static_files_are_served(app_client):
    page = await app_client.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert (await app_client.get("/static/app.js")).status_code == 200
    assert (await app_client.get("/static/style.css")).status_code == 200
    assert (await app_client.get("/static/nope.js")).status_code == 404


# ---------- headers and errors ----------


async def test_security_headers_everywhere_and_no_store_only_on_the_api(app_client):
    for path in ("/", "/healthz", "/api/samples", "/static/app.js"):
        h = (await app_client.get(path)).headers
        assert h["content-security-policy"] == "default-src 'self'"
        assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer"
    assert (await app_client.get("/api/samples")).headers["cache-control"] == "no-store"
    assert "cache-control" not in (await app_client.get("/")).headers


async def test_unknown_api_paths_and_wrong_methods_use_the_error_shape(app_client):
    r = await app_client.get("/api/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    r = await app_client.get("/api/triage")
    assert r.status_code == 405 and r.json()["error"]["code"] == "INVALID_INPUT"
    assert (await app_client.get("/nope")).status_code == 404


async def test_an_unexpected_error_returns_a_generic_500_with_headers(tmp_path, monkeypatch):
    async def boom(ticket, *, llm, hub, settings):
        raise RuntimeError("secret detail C:\\private\\path")

    monkeypatch.setattr(web, "triage", boom)
    app = web.create_app(make_settings(tmp_path), llm=FakeLLM([]), hub=vpn_hub())
    async with client_for(app) as client:
        r = await client.post("/api/triage", json=GOOD)
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL"
    assert "secret" not in r.text and "private" not in r.text
    assert r.headers["content-security-policy"] == "default-src 'self'"


# ---------- POST /api/triage: success ----------


async def test_a_valid_ticket_returns_the_full_result_with_a_trace(app_client, stub_triage):
    r = await app_client.post("/api/triage", json=GOOD)
    assert r.status_code == 200
    body = r.json()
    assert body["final_outcome"] == "AUTO_RESOLVED" and body["trace"]
    assert {"classification", "facts", "resolution", "usage", "latency_ms"} <= set(body)
    ticket = stub_triage[0]
    assert ticket["id"].startswith("WEB-") and ticket["requester_id"] == "u-101"
    assert set(ticket) == {"id", "subject", "body", "requester_id"}  # no thread


async def test_the_real_pipeline_runs_end_to_end_through_the_api(tmp_path):
    app = web.create_app(make_settings(tmp_path), llm=FakeLLM(vpn_script()), hub=vpn_hub())
    async with client_for(app) as client:
        r = await client.post("/api/triage", json=GOOD)
    assert r.status_code == 200 and r.json()["final_outcome"] == "AUTO_RESOLVED"
    assert [s["step"] for s in r.json()["trace"]][0] == "validate"


async def test_an_unknown_but_well_formed_requester_is_valid_input(app_client):
    r = await app_client.post("/api/triage", json={**GOOD, "requester_id": "u-999"})
    assert r.status_code == 200  # the pipeline escalates it through G7; the API does not reject it


# ---------- POST /api/triage: validation ----------


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({k: v for k, v in GOOD.items() if k != "subject"}, "subject"),
        ({**GOOD, "body": "x" * 2001}, "body"),
        ({**GOOD, "subject": "x" * 201}, "subject"),
        ({**GOOD, "subject": "   "}, "subject"),
        ({**GOOD, "body": ""}, "body"),
        ({**GOOD, "requester_id": "101"}, "requester_id"),
        ({**GOOD, "requester_id": "u-1234"}, "requester_id"),
        ({**GOOD, "subject": 5}, "subject"),
        ({**GOOD, "thread": []}, "thread"),  # extra fields are rejected (FR-86)
    ],
)
async def test_invalid_input_is_a_422_that_names_the_field(app_client, stub_triage, payload, field):
    r = await app_client.post("/api/triage", json=payload)
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_INPUT"
    assert field in r.json()["error"]["message"] and stub_triage == []


async def test_the_limit_is_exactly_2000_characters(app_client):
    assert (
        await app_client.post("/api/triage", json={**GOOD, "body": "x" * 2000})
    ).status_code == 200
    assert (
        await app_client.post("/api/triage", json={**GOOD, "body": "x" * 2001})
    ).status_code == 422


@pytest.mark.parametrize("content", [b"not json", b"[1, 2]", b'"text"', b""])
async def test_a_body_that_is_not_a_json_object_is_a_422(app_client, content):
    r = await app_client.post("/api/triage", content=content)
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_INPUT"


async def test_the_error_message_never_echoes_the_rejected_text(app_client):
    secret = "TOPSECRET-" + "x" * 2100
    r = await app_client.post("/api/triage", json={**GOOD, "body": secret})
    assert r.status_code == 422 and "TOPSECRET" not in r.text


async def test_an_oversized_body_is_a_413_by_content_length_and_when_chunked(app_client):
    r = await app_client.post("/api/triage", content=b"x" * 20_000)
    assert r.status_code == 413 and r.json()["error"]["code"] == "INVALID_INPUT"

    async def chunks():
        for _ in range(20):
            yield b"x" * 1000

    r = await app_client.post("/api/triage", content=chunks())  # no Content-Length
    assert r.status_code == 413


async def test_rejected_requests_do_not_use_up_the_rate_limit_or_the_cap(tmp_path, stub_triage):
    settings = make_settings(tmp_path, rate_limit_per_minute=2, daily_call_cap=2)
    app = web.create_app(settings, llm=FakeLLM([]), hub=vpn_hub())
    async with client_for(app) as client:
        for _ in range(10):
            assert (await client.post("/api/triage", json={**GOOD, "body": ""})).status_code == 422
        assert (await client.post("/api/triage", json=GOOD)).status_code == 200
    assert app.state.daily_cap.remaining == 1


# ---------- rate limit, daily cap, spend limit ----------


async def test_the_sixth_request_in_a_minute_is_429_with_retry_after(app_client, stub_triage):
    for _ in range(5):
        assert (await app_client.post("/api/triage", json=GOOD)).status_code == 200
    r = await app_client.post("/api/triage", json=GOOD)
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert 1 <= int(r.headers["retry-after"]) <= 60 and len(stub_triage) == 5


async def test_the_rate_limit_is_per_client_and_x_forwarded_for_only_counts_when_trusted(
    tmp_path, stub_triage
):
    def headers(ip):
        return {"X-Forwarded-For": ip}

    trusted = web.create_app(make_settings(tmp_path, rate_limit_per_minute=1, trusted_proxy=True),
                             llm=FakeLLM([]), hub=vpn_hub())  # fmt: skip
    async with client_for(trusted) as client:
        assert (
            await client.post("/api/triage", json=GOOD, headers=headers("1.1.1.1"))
        ).status_code == 200
        assert (
            await client.post("/api/triage", json=GOOD, headers=headers("2.2.2.2"))
        ).status_code == 200
        assert (
            await client.post("/api/triage", json=GOOD, headers=headers("1.1.1.1"))
        ).status_code == 429
    untrusted = web.create_app(make_settings(tmp_path, rate_limit_per_minute=1),
                               llm=FakeLLM([]), hub=vpn_hub())  # fmt: skip
    async with client_for(untrusted) as client:
        assert (
            await client.post("/api/triage", json=GOOD, headers=headers("1.1.1.1"))
        ).status_code == 200
        # a spoofed header must not give a fresh allowance
        assert (
            await client.post("/api/triage", json=GOOD, headers=headers("2.2.2.2"))
        ).status_code == 429


async def test_the_daily_cap_returns_503_with_a_retry_after(tmp_path, stub_triage):
    app = web.create_app(make_settings(tmp_path, daily_call_cap=2, rate_limit_per_minute=50),
                         llm=FakeLLM([]), hub=vpn_hub())  # fmt: skip
    async with client_for(app) as client:
        assert (await client.post("/api/triage", json=GOOD)).status_code == 200
        assert (await client.post("/api/triage", json=GOOD)).status_code == 200
        r = await client.post("/api/triage", json=GOOD)
    assert r.status_code == 503 and r.json()["error"]["code"] == "DAILY_CAP"
    assert int(r.headers["retry-after"]) >= 1 and len(stub_triage) == 2


async def test_an_exhausted_api_spend_limit_is_reported_as_503_daily_cap(tmp_path):
    app = web.create_app(make_settings(tmp_path), llm=FakeLLM([LLMBudgetExhausted("limit")]),
                         hub=vpn_hub())  # fmt: skip
    async with client_for(app) as client:
        r = await client.post("/api/triage", json=GOOD)
    assert r.status_code == 503 and r.json()["error"]["code"] == "DAILY_CAP"
    assert "LLMBudget" not in r.text


# ---------- timeout and concurrency ----------


async def test_a_pipeline_that_takes_too_long_is_a_504(tmp_path, monkeypatch, canned):
    async def slow(ticket, *, llm, hub, settings):
        await asyncio.sleep(5)
        return canned

    monkeypatch.setattr(web, "triage", slow)
    app = web.create_app(make_settings(tmp_path, request_timeout_seconds=0.1),
                         llm=FakeLLM([]), hub=vpn_hub())  # fmt: skip
    async with client_for(app) as client:
        r = await client.post("/api/triage", json=GOOD)
    assert r.status_code == 504 and r.json()["error"]["code"] == "TIMEOUT"


async def test_at_most_the_configured_number_of_triages_run_at_once(tmp_path, monkeypatch, canned):
    running = peak = 0

    async def tracked(ticket, *, llm, hub, settings):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        return canned

    monkeypatch.setattr(web, "triage", tracked)
    settings = make_settings(tmp_path, max_concurrent_triages=2, rate_limit_per_minute=50)
    app = web.create_app(settings, llm=FakeLLM([]), hub=vpn_hub())
    async with client_for(app) as client:
        responses = await asyncio.gather(*(client.post("/api/triage", json=GOOD) for _ in range(5)))
    assert [r.status_code for r in responses] == [200] * 5
    assert peak == 2


# ---------- privacy and front-end rules ----------


async def test_no_ticket_text_reaches_the_logs(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    app = web.create_app(make_settings(tmp_path), llm=FakeLLM(vpn_script()), hub=vpn_hub())
    payload = {**GOOD, "subject": "UNIQUE-SUBJECT-31337", "body": "UNIQUE-BODY-31337 vpn fails"}
    async with client_for(app) as client:
        await client.post("/api/triage", json=payload)
        await client.post("/api/triage", json={**payload, "requester_id": "bad"})
    assert "31337" not in caplog.text
    assert "POST /api/triage -> 200" in caplog.text
    assert "audit" not in caplog.text.lower() or "31337" not in caplog.text


def test_app_js_never_uses_innerhtml_or_other_html_injection():
    code = (STATIC / "app.js").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert forbidden not in code


def test_the_page_has_no_inline_script_or_style():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)  # every script has a src
    assert "<style" not in html and not re.search(r"\sstyle\s*=", html)
    assert not re.search(r"\son[a-z]+\s*=", html)  # no inline event handlers
    assert "http://" not in html and "https://cdn" not in html  # no third-party assets


def test_the_page_has_the_copy_deck_text_and_the_accessibility_basics():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for text in (
        "Demo system - mock data",
        "Runs on mock data. Do not enter real personal or company information.",
        "Each run calls a paid model; demo limits apply (5 per minute per visitor).",
        "Nothing yet. Pick a sample ticket on the left, or write your own, then press Triage.",
    ):
        assert text in html
    for field in ("sample", "requester", "subject", "body"):
        assert f'<label for="{field}">' in html  # every input has a visible label
    assert 'aria-live="polite"' in html and 'role="status"' in html
    assert 'maxlength="200"' in html and 'maxlength="2000"' in html
    assert '<html lang="en">' in html and 'name="viewport"' in html


def test_app_js_uses_the_documented_endpoints_and_the_exact_error_copy():
    code = (STATIC / "app.js").read_text(encoding="utf-8")
    for needle in ("/api/samples", "/api/requesters", "/api/triage", "Retry-After", "textContent",
                   "Too many requests. Try again in ", "00:00 UTC", "This took too long.",
                   "Could not reach the server.", "Something went wrong on our side.",
                   "(disabled account)"):  # fmt: skip
        assert needle in code


async def test_the_favicon_is_served_so_browsers_do_not_log_a_404(app_client):
    r = await app_client.get("/static/favicon.svg")
    assert r.status_code == 200 and "svg" in r.headers["content-type"]
