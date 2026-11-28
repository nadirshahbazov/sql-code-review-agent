# SQL Code Review Agent

SQL Code Review Agent statically inspects SQL and SQL diffs. It reports dialect-aware findings with source locations, confidence and test ideas. Use the browser for pasted SQL and diffs, or the CLI for local Git revisions.

[Run locally](#start-in-offline-mode) to try a built-in review.

![Offline SQL review showing the highlighted name = NULL predicate, its NULL001 finding and export controls](docs/screenshots/workflow.png)

The built-in example intentionally shows a failed review gate for `name = NULL`.

## Start in offline mode

The app runs on your computer. **Offline rules** is the default and needs no API key.

1. **Install.** With Git, Python 3.12 and `uv` installed, run these commands in a terminal. If you already have the repository, run the last command from its directory. [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

   ```sh
   git clone https://github.com/nadirshahbazov/sql-code-review-agent.git
   cd sql-code-review-agent
   uv sync --frozen --no-dev
   ```

2. **Start the server.** Leave this terminal open while you use the app.

   ```sh
   uv run --frozen --no-dev sql-review serve
   ```

   The terminal reports readiness with `Uvicorn running on http://127.0.0.1:8000`.

3. **Run the example.** Copy `http://127.0.0.1:8000` into a browser on the computer
   running the server. If you started it on a remote machine, use a browser
   there or run the setup on your computer. Select **NULL comparison**, then
   **Run review**. The result shows `NULL001`. Select **example.sql · line 3**
   to highlight the predicate, or choose **JSON**, **Markdown**, or **SARIF**
   to download the report.

   To find rows with missing names, change `name = NULL` to `name IS NULL` and review again. The join example shows how a preservation contract can change a finding's status.

### If the page does not open

The address `127.0.0.1` points to the computer where you open the browser. Check
that the server is still running and that the browser uses the port shown in
the terminal. Add `/health` to the running address for a JSON response containing
`"status":"ok"`.

If port 8000 is in use, start on port 8002 and open `http://127.0.0.1:8002`
after the startup line appears.

```sh
uv run --frozen --no-dev sql-review serve --port 8002
```

Stop the server with **Ctrl+C** in its terminal.

Run the offline example directly in your terminal.

```sh
uv run --frozen --no-dev sql-review demo
```

## CLI and HTTP

```sh
uv run sql-review file examples/valid_ratio.sql --dialect postgres --format sarif
uv run sql-review diff examples/change.patch --dialect trino --format json
uv run sql-review git --repo /path/to/repo --base main --head HEAD --dialect postgres
uv run sql-review evaluate --suite all --output artifacts/evaluation.json
```

Run `uv run --frozen --no-dev sql-review --help` for commands and `--help` on a
subcommand for its options. Add `/docs` to the running server address for its
OpenAPI documentation.

For a reusable assistant review procedure, see the [Skill Scout SQL change example](https://github.com/nadirshahbazov/skill-scout/tree/main/examples/skills/review-sql-change).

## Docker

```sh
docker compose up --build
```

Compose publishes to loopback on port 8000. If running all three portfolio
apps together, keep the CSV agent on 8000, use 8001 for requirements, and
8002 for SQL. Pass `--port` to the CLI or set `HOST_PORT` for Compose.

## Live AI

Configure `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_MODEL` and,
when required, `LLM_API_KEY` in the server process environment. Choose a model
supported by your provider. Keep the key out of browser forms. See
[provider setup and verification](docs/PROVIDERS.md).

## Supported inputs and limits

Supports documented SELECT, CTE, join, aggregation, UNION, UPDATE and DELETE
patterns in PostgreSQL, Oracle and Trino. Input is limited to 1 MiB, 50 files,
20,000 lines and 200 statements, plus 256 KiB of optional metadata. Procedural
SQL and missing diff context can make coverage incomplete. No submitted SQL
is executed. Database-version and connector behavior require separate verification.

By default, confirmed deterministic errors fail a review. For diffs, the default
gate considers introduced findings. Risk and live suggestions remain advisory.
CLI exits are 0 for an adequately reviewed passing gate, 1 for a failed gate,
2 for invalid input, 3 for an operational/provider failure and 4 for required
complete coverage that could not be established.

## Kurz auf Deutsch

Die Anwendung prüft SQL und SQL-Diffs für PostgreSQL, Oracle und Trino ohne
Ausführung der Abfragen. Befunde verweisen auf den Quelltext und lassen sich
als JSON, Markdown oder SARIF exportieren.

## Verification and design

```sh
uv sync --frozen --group dev
uv run playwright install chromium
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run python evals/run.py
uv build
```

On Linux, add `--with-deps` to the Playwright install command when system
browser dependencies are missing. See [contributing](CONTRIBUTING.md) for the
container smoke command.

[Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALUATION.md) ·
[Delivery report](docs/DELIVERY_REPORT.md) · [Specification](docs/IMPLEMENTATION_SPEC.md) ·
[Demo script](docs/PORTFOLIO.md) · [Rule and dialect matrix](docs/RULES.md) · [Schemas](docs/SCHEMAS.md)

The independent MIT-licensed implementation draws inspiration from [PR-Agent](https://github.com/The-PR-Agent/pr-agent).
