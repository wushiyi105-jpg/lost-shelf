FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    LOST_SHELF_DB=/app/data/lost-shelf.db \
    LOST_SHELF_PHOTOS=/app/data/photos

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY lost_shelf ./lost_shelf
COPY migrations ./migrations
COPY alembic.ini ./
COPY templates ./templates
COPY static ./static
COPY prompts ./prompts

RUN uv sync --locked --no-dev \
    && groupadd --system app \
    && useradd --system --gid app --home /app --no-create-home app \
    && mkdir -p /app/data /app/data/photos \
    && chown -R app:app /app

ENV PATH="/app/.venv/bin:$PATH"

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).read()"

CMD ["python", "-m", "lost_shelf", "web", "--host", "0.0.0.0", "--port", "8000"]
