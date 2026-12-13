# TriageDesk web demo. Build: docker build -t triagedesk .
# Run:   docker run --rm -p 8000:8000 --env-file .env -e TRUSTED_PROXY=false triagedesk
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    AUDIT_LOG_PATH=/tmp/audit.jsonl

WORKDIR /app

# Dependencies first, so this layer is cached until requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only what the web app and the two MCP server subprocesses need.
# No .env, no tests, no docs, no eval reports (see .dockerignore).
COPY src ./src
COPY mcp_servers ./mcp_servers
COPY data ./data
COPY evals/tickets.jsonl ./evals/tickets.jsonl

RUN useradd --create-home app && chown -R app /app
USER app

EXPOSE 8000

# Render sets $PORT; locally it falls back to 8000.
CMD ["sh", "-c", "uvicorn src.web.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
