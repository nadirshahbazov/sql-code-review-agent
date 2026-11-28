# SQL Code Review Agent

SQL Code Review Agent statically inspects SQL and SQL diffs. It reports dialect-aware findings with source locations, confidence and test ideas. Use the browser for pasted SQL and diffs, or the CLI for local Git revisions.

![SQL Code Review Agent showing the built-in example](docs/screenshots/workflow.png)

## Start in offline mode

Install Python 3.12 and [uv](https://docs.astral.sh/uv/), then run from this repository.

```sh
uv sync --frozen
uv run sql-review serve --host 127.0.0.1 --port 8000
```

Open [the local application](http://127.0.0.1:8000). The default **Offline rules**
mode uses deterministic logic and requires no API key. **Live AI** is optional.

Select the null-comparison example. The predicate `name = NULL` produces a
confirmed `NULL001` error. Change it to `name IS NULL` when the intent is to find
missing names, review the new result and export SARIF. Try the join example to see
how a supplied preserve-unmatched contract changes the finding's status.

For a command-line demonstration that writes no data to the server:

```sh
uv run sql-review demo
```

## CLI and HTTP

```sh
uv run sql-review file examples/valid_ratio.sql --dialect postgres --format sarif
uv run sql-review diff examples/change.patch --dialect trino --format json
uv run sql-review git --repo /path/to/repo --base main --head HEAD --dialect postgres
uv run sql-review evaluate --suite all --output artifacts/evaluation.json
```

Run `uv run sql-review --help` for commands and `--help` on a subcommand for
its options. The running app provides [local OpenAPI documentation](http://127.0.0.1:8000/docs)
and [health](http://127.0.0.1:8000/health).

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
