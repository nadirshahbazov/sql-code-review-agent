# Project demonstration

SQL Code Review Agent statically inspects SQL and SQL diffs. It reports dialect-aware findings with source locations, confidence and test ideas. Use the browser for pasted SQL and diffs, or the CLI for local Git revisions.

See [architecture](ARCHITECTURE.md) for the validation boundaries and
[evaluation](EVALUATION.md) for the measured fixture results.

## Two-minute walkthrough

Load the NULL comparison example, select the finding and show the highlighted
predicate. Review the valid aggregate ratio, then inspect the join-risk example with
its supplied contract. Paste a partial diff and explain the coverage result. Download SARIF.

The sample runs with `sql-review serve` and the default offline configuration.
