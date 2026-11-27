# Contributing

Use Python 3.12 and uv. Install Chromium once before running the browser suite.

```sh
uv sync --frozen --group dev
uv run playwright install --with-deps chromium
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run python evals/run.py
uv build
sh scripts/container-smoke.sh
```

Use synthetic fixtures and independently authored expectations. Exercise changes through
the shared domain service and the affected CLI or API entry point. Keep default tests offline
and deterministic. Use a controlled test transport for provider failures. Never include
credentials, uploaded source data or generated user artefacts in a contribution.

See [implementation scope](docs/IMPLEMENTATION_SPEC.md) and
[architecture](docs/ARCHITECTURE.md).
