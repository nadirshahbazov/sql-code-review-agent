FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
COPY --from=ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d /uv /uvx /usr/local/bin/
WORKDIR /app
ENV UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi \
    && uv sync --frozen --no-dev --no-install-project
COPY README.md LICENSE ./
COPY src/ src/
COPY evals/fixtures/cases.json evals/fixtures/cases.json
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi \
    && uv sync --frozen --no-dev --no-editable \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin agent \
    && install -d -o agent -g agent -m 0700 /app/runtime
ENV PATH="/app/.venv/bin:$PATH" XDG_DATA_HOME=/app/runtime XDG_CACHE_HOME=/app/runtime
USER 10001
WORKDIR /app/runtime
EXPOSE 8000
CMD ["sql-review", "serve", "--host", "0.0.0.0", "--port", "8000"]
