# Run SQL Code Review Agent locally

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
   running the server. Select **NULL comparison**, then **Run review**. The result shows
   `NULL001`. Select **example.sql · line 3** to highlight the predicate, or choose
   **JSON**, **Markdown**, or **SARIF** to download the report.

   To find rows with missing names, change `name = NULL` to `name IS NULL` and review
   again. The **Join contract** example shows how a preservation contract can change
   a finding's status.

To review a complete diff, select **Unified diff**, paste the patch, then open
**Complete base and head files** and attach both sets of SQL files. Select a finding
to highlight its source on the corresponding side.

### If the page does not open

The address `127.0.0.1` points to the computer where you open the browser. Run the server
on that computer, or use a browser on the machine where you started it. Check that the
server is still running and that the browser uses the port shown in the terminal. Add
`/health` to the running address for a JSON response containing `"status":"ok"`.

If port 8000 is in use, choose port 8002 and open `http://127.0.0.1:8002` after the
startup line appears.

```sh
uv run --frozen --no-dev sql-review serve --port 8002
```

Stop the server with **Ctrl+C** in its terminal.

## CLI and HTTP

Run the offline example directly in your terminal.

```sh
uv run --frozen --no-dev sql-review demo
```

Other CLI workflows cover individual files, patches, Git revisions and evaluation.

```sh
uv run --frozen --no-dev sql-review file examples/valid_ratio.sql --dialect postgres --format sarif
uv run --frozen --no-dev sql-review diff examples/change.patch --dialect trino --format json
uv run --frozen --no-dev sql-review git --repo /path/to/repo --base main --head HEAD --dialect postgres
uv run --frozen --no-dev sql-review evaluate --suite all --output artifacts/evaluation.json
```

Run `uv run --frozen --no-dev sql-review --help` for commands and `--help` on a
subcommand for its options. Add `/docs` to the running server address for its
OpenAPI documentation.

By default, confirmed deterministic errors fail a review. For diffs, the default
gate considers introduced findings. Risk and live suggestions remain advisory.

| Exit code | Meaning |
|---|---|
| 0 | The review passed, or complete coverage was optional for an incomplete review |
| 1 | The review gate failed |
| 2 | The input or command arguments are invalid |
| 3 | An operational or provider error occurred |
| 4 | The requested complete coverage could not be established |

## Docker

```sh
docker compose up --build
```

Compose publishes to loopback on port 8000. If running all three portfolio
apps together, keep the CSV agent on 8000, use 8001 for requirements, and 8002
for SQL. Pass `--port` to the CLI or set `HOST_PORT` for Compose.

## Live AI

Set `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_MODEL` and, when
required, `LLM_API_KEY` in the server process environment. Choose a model
supported by your provider. Keep credentials in the process environment. [Provider setup and verification](PROVIDERS.md)

## Development checks

```sh
uv sync --frozen --group dev
uv run playwright install chromium
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run python evals/run.py
uv build
```

On Linux, add `--with-deps` to the Playwright install command when system browser
dependencies are missing. [Contributing and container smoke test](../CONTRIBUTING.md)
