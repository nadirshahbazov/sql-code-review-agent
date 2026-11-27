# Working in sql-code-review-agent

Use Python 3.12, uv, Ruff and pytest. Read [the implementation spec](docs/IMPLEMENTATION_SPEC.md)
and [the build contract](docs/BUILD_CONTRACT.md) when changing a product contract.
Keep CLI and API domain behavior aligned. Leave the deterministic offline path independent
of configured providers and add synthetic cases for new semantics. Run the frozen install,
Ruff checks, pytest including Chromium, and `uv run python evals/run.py` before publishing.
Use `sql-review --help` to inspect the installed command. Keep live credentials and user data untracked.
