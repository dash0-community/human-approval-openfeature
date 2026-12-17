FROM ghcr.io/astral-sh/uv:0.9-python3.13-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-install-project
COPY agents agents
COPY scripts/check_traces.py scripts/span_tree.py scripts/
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
WORKDIR /app/agents
