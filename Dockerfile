FROM python:3.13-slim AS build
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src src
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim
RUN useradd --create-home app
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY migrations migrations
ENV PATH=/app/.venv/bin:$PATH MIGRATIONS_DIR=/app/migrations PYTHONUNBUFFERED=1
USER app
EXPOSE 5129
CMD ["haulway-payouts", "serve"]
