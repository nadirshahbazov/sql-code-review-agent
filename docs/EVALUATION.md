# Evaluation

Run the benchmark from a synchronized checkout.

```sh
uv run python evals/run.py --output artifacts/evaluation.json
uv run sql-review evaluate --suite all --output artifacts/evaluation.json
```

Both commands run the same deterministic suite without a provider request and exit nonzero if a required check or release target fails. The JSON report records the run date, coverage, gate, dialect and failed assertions for each case.

## Fixtures and metrics

The [fixture catalogue](../evals/fixtures/cases.json) contains 54 independently labelled examples. Cases 01–40 follow the implementation specification. Additional examples cover PostgreSQL cast syntax, Oracle and Trino constructs, parser bounds, malformed input, suppression expiry and full diff classification. Each fixture records an expected outcome and the SQL reasoning behind it. Dialect-independent rules run across PostgreSQL, Oracle and Trino wherever the tested SQL has a supported equivalent. A held-out subset is excluded from demos and provider prompts.

Precision and recall compare expected and observed confirmed deterministic errors for `NULL001`, `JOIN001`, `DIV001`, `SET001` and `SCOPE001`. Each label identifies the rule, severity, status and diff classification within a specific fixture and dialect. Repeated findings count separately. Advisory findings, suppression behavior and incomplete coverage have their own assertions. The false-block rate measures failing gates among fixtures explicitly marked valid. Diagnostic-only cases check coverage and allowed rule IDs without relying on the number of internal parser diagnostics.

Exact source checks compare reported quotes against the supplied text using independent Unicode code-point indexing. The browser suite checks that an astral character before a finding does not shift the highlight. The export test validates SARIF against the [pinned OASIS 2.1.0 schema](../tests/unit/fixtures/sarif-schema-2.1.0.json) and checks the declared coordinate unit, URI and fingerprint.

## Observed results

The 27 November 2026 offline verification for v0.1.0 included the following results.

| Check | Observed result |
| --- | --- |
| Required fixture runs | 129 of 129 passed across 54 cases |
| Held-out runs | 9 of 9 passed |
| Scoped deterministic error precision | 33/33, 100% |
| Scoped deterministic error recall | 33/33, 100% |
| False blocks on valid inputs | 0/59, 0% |
| Exact quote mapping checks | 56 passed |
| Expected partial or absent coverage | 9 runs |
| Live reviewed suggestions | 0 |
| Live suggestion correctness and harmful-suggestion rate | Unverified, JSON values `null` |

A harmful suggestion would violate an explicit contract, introduce a labelled defect or make a valid case fail. The ratio uses independently reviewed live suggestions as its denominator. Controlled transport tests exercise one advisory path with real validation and in-memory patch checking. Those tests do not supply a live suggestion-quality measurement.

These results apply to synthetic fixtures and the supported static rules. Database execution, actual row distributions, performance and provider behavior need separate evidence. [Delivery report](DELIVERY_REPORT.md)
