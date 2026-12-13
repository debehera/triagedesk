"""FastAPI demo (Day 12): `uvicorn src.web.app:app`. See docs/API.md for the contract.

A thin caller of `triage()`; no decision logic lives here. Order of checks on POST /api/triage,
cheapest first so a rejected request costs nothing: body size, validation, per-IP rate limit,
daily cap, then a concurrency slot and the timeout around the pipeline.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.config import Settings, get_settings
from src.coordinator import triage
from src.data import load_users
from src.evalset import load_items, raw_ticket
from src.web.limits import DailyCap, SlidingWindowLimiter, client_ip

log = logging.getLogger("triagedesk.web")

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 16 * 1024
SAMPLE_FIELDS = ("id", "subject", "body", "requester_id")


class TriageRequest(BaseModel):
    """The public request. `extra=forbid`: there is no thread in the public API (FR-86)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=2000)
    requester_id: str = Field(pattern=r"^u-\d{3}$")


def error_response(
    status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status, headers=headers
    )


def load_samples() -> list[dict[str, Any]]:
    """The public sample tickets: four allow-listed fields, never the expected labels.

    Only DEV tickets can be public. A holdout ticket is skipped so the holdout text is never
    served or run through the demo before Day 13.
    """
    samples = []
    for item in load_items():
        if item.get("public") and item.get("split") == "dev" and "raw" not in item:
            raw = raw_ticket(item)
            samples.append({k: raw[k] for k in SAMPLE_FIELDS})  # type: ignore[index]
    return samples


def load_requesters() -> list[dict[str, str]]:
    return [
        {"id": u.id, "name": u.name, "role": u.role, "status": u.status}
        for u in sorted(load_users().values(), key=lambda u: u.id)
    ]


def validation_message(exc: ValidationError) -> str:
    """A message naming the field and the rule, never the rejected value."""
    first = exc.errors()[0]
    field = ".".join(str(part) for part in first["loc"]) or "request"
    return f"{field}: {first['msg']}"


async def read_limited(request: Request, limit: int) -> bytes | None:
    """The request body, or None when it is larger than `limit` bytes."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        return None
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def budget_exhausted(reasons: list[str]) -> bool:
    return any("LLMBudgetExhausted" in r or "budget_exhausted" in r for r in reasons)


def create_app(
    settings: Settings | None = None, llm: Any | None = None, hub: Any | None = None
) -> FastAPI:
    """Build the app. Inject `llm` and `hub` in tests (no lifespan is then needed)."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            if app.state.hub is None:
                from src.mcp_hub import McpHub

                app.state.hub = await stack.enter_async_context(McpHub.start(settings))
            if app.state.llm is None:
                from src.llm import AnthropicLLM

                app.state.llm = AnthropicLLM(settings)  # fails fast without an API key
            yield

    app = FastAPI(title="TriageDesk", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)  # fmt: skip
    app.state.settings = settings
    app.state.llm = llm
    app.state.hub = hub
    app.state.semaphore = asyncio.Semaphore(settings.max_concurrent_triages)
    app.state.limiter = SlidingWindowLimiter(settings.rate_limit_per_minute, 60)
    app.state.daily_cap = DailyCap(settings.daily_call_cap)
    app.state.samples = load_samples()
    app.state.requesters = load_requesters()

    # ---------- middleware: headers and a log line without ticket text ----------

    @app.middleware("http")
    async def security_and_logging(request: Request, call_next: Any) -> Response:
        started = time.perf_counter()
        try:
            response: Response = await call_next(request)
        except Exception as exc:  # the headers below must reach even a 500
            log.error("unhandled %s on %s", type(exc).__name__, request.url.path)  # never text
            response = error_response(500, "INTERNAL", "Something went wrong on our side.")
        response.headers["Content-Security-Policy"] = "default-src 'self'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        ip = client_ip(request, settings.trusted_proxy)
        log.info(
            "%s %s -> %s in %d ms (client %s)",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - started) * 1000,
            hashlib.sha256(ip.encode()).hexdigest()[:10],
        )
        return response

    # ---------- errors: one shape under /api ----------

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        if not request.url.path.startswith("/api/"):
            return Response(status_code=exc.status_code, content=b"", media_type="text/plain")
        if exc.status_code == 404:
            return error_response(404, "NOT_FOUND", "Not found.")
        if exc.status_code == 405:
            return error_response(405, "INVALID_INPUT", "Method not allowed.")
        return error_response(exc.status_code, "INTERNAL", "Request failed.")

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> Response:
        log.error("unhandled %s on %s", type(exc).__name__, request.url.path)  # never the text
        return error_response(500, "INTERNAL", "Something went wrong on our side.")

    # ---------- pages and read-only endpoints ----------

    @app.get("/", include_in_schema=False)
    async def index() -> Response:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/samples")
    async def samples(request: Request) -> dict[str, Any]:
        return {"samples": request.app.state.samples}

    @app.get("/api/requesters")
    async def requesters(request: Request) -> dict[str, Any]:
        return {"requesters": request.app.state.requesters}

    # ---------- the one endpoint that costs money ----------

    @app.post("/api/triage")
    async def api_triage(request: Request) -> Response:
        state = request.app.state
        # 1. body size
        raw_body = await read_limited(request, MAX_BODY_BYTES)
        if raw_body is None:
            return error_response(413, "INVALID_INPUT", "Request body is too large (16 KB max).")
        # 2. validation
        try:
            payload = json.loads(raw_body)
            if not isinstance(payload, dict):
                raise ValueError("not an object")
            ticket_in = TriageRequest.model_validate(payload)
        except ValidationError as exc:
            return error_response(422, "INVALID_INPUT", validation_message(exc))
        except ValueError:
            return error_response(422, "INVALID_INPUT", "The request body must be a JSON object.")
        # 3. per-IP rate limit
        allowed, retry_after = state.limiter.check(client_ip(request, settings.trusted_proxy))
        if not allowed:
            return error_response(
                429,
                "RATE_LIMITED",
                f"Too many requests. Try again in {retry_after} seconds.",
                {"Retry-After": str(retry_after)},
            )
        # 4. daily cap
        if not state.daily_cap.try_acquire():
            return _daily_cap_response(state.daily_cap)
        # 5. concurrency slot and timeout (the wait for a slot counts towards the timeout)
        ticket = {"id": f"WEB-{secrets.token_hex(4)}", **ticket_in.model_dump()}

        async def run() -> Any:
            async with state.semaphore:
                return await triage(ticket, llm=state.llm, hub=state.hub, settings=settings)

        try:
            result = await asyncio.wait_for(run(), settings.request_timeout_seconds)
        except TimeoutError:
            return error_response(504, "TIMEOUT", "This took too long. Please try again.")
        if budget_exhausted(result.reasons):
            return _daily_cap_response(state.daily_cap)
        return JSONResponse(result.model_dump(mode="json"))

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


def _daily_cap_response(cap: DailyCap) -> JSONResponse:
    return error_response(
        503,
        "DAILY_CAP",
        "The demo's daily budget is used up. It resets at 00:00 UTC.",
        {"Retry-After": str(cap.seconds_until_reset())},
    )


app = create_app()
