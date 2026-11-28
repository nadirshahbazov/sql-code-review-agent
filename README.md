# SQL Code Review Agent

Static SQL and diff review with line-level evidence for PostgreSQL, Oracle and Trino.

![Offline SQL review showing the highlighted name = NULL predicate and the NULL001 finding](docs/screenshots/workflow.png)

*An offline review highlights `name = NULL` and suggests a test for missing values.*

![Complete SQL diff review showing a passing gate and the resolved region = NULL finding on the base side](docs/screenshots/complete-diff.png)

*A complete diff marks `region = NULL` resolved after the change to `IS NULL`.*

[Local setup and usage](docs/GETTING_STARTED.md)

## Review workflows

- Paste SQL, upload files or review a unified diff in the browser. The CLI also reviews changes between local Git revisions.
- Supply complete base and head snapshots to distinguish introduced, pre-existing and resolved findings. Hunk-only reviews show which evidence is available and flag incomplete coverage.
- Inspect source highlights, supporting evidence, confidence and suggested tests. Export JSON, Markdown or SARIF.
- Start with **Offline rules**, which needs no API key. **Live AI** can add advisory suggestions with a configured provider. [Provider setup](docs/PROVIDERS.md)

Supported patterns include SELECT, CTEs, joins, aggregation, UNION, UPDATE and DELETE. Procedural SQL can make coverage incomplete. Database-specific behavior and execution validity require separate verification. Inputs are limited to 1 MiB, 50 files, 20,000 lines and 200 statements, with up to 256 KiB of optional metadata. [Rules and dialects](docs/RULES.md) · [Input and report schemas](docs/SCHEMAS.md)

## Kurz auf Deutsch

Die Anwendung prüft SQL und SQL-Diffs für PostgreSQL, Oracle und Trino ohne Ausführung der Abfragen. Befunde verweisen auf den Quelltext und lassen sich als JSON, Markdown oder SARIF exportieren.

## Project documentation

[Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALUATION.md) · [Delivery report](docs/DELIVERY_REPORT.md) · [Specification](docs/IMPLEMENTATION_SPEC.md) · [Demo script](docs/PORTFOLIO.md)

For a reusable assistant review procedure, see the [Skill Scout SQL change example](https://github.com/nadirshahbazov/skill-scout/tree/main/examples/skills/review-sql-change).

The independent MIT-licensed implementation draws inspiration from [PR-Agent](https://github.com/The-PR-Agent/pr-agent).
