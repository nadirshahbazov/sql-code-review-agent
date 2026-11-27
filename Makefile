.PHONY: setup run demo lint test evaluate check

setup:
	uv sync --frozen --group dev
	uv run playwright install chromium

run:
	uv run sql-review serve --host 127.0.0.1 --port 8000

demo:
	uv run sql-review demo

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest

evaluate:
	uv run python evals/run.py

check: lint test evaluate
	uv build
