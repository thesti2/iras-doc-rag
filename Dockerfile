# The API image: only what answering questions needs. Ingestion (Docling, PyTorch) and the
# evals (RAGAS) run outside Docker; see the dependency groups in pyproject.toml.
FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first: this layer is rebuilt only when the lock file changes.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-default-groups --no-install-project --no-cache

COPY src ./src
COPY configs ./configs
COPY data/sources.yaml ./data/sources.yaml
RUN uv sync --frozen --no-default-groups --no-cache

# Run without root rights. data/cache holds the embedding cache (a volume in compose).
RUN useradd --create-home app && mkdir -p data/cache && chown -R app data
USER app

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
EXPOSE 8000
# 0.0.0.0 inside the container; docker-compose publishes it on this machine only.
CMD ["iras-doc-rag", "serve", "--host", "0.0.0.0"]
