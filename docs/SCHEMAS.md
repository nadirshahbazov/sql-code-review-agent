# Review input and output schemas

The running application publishes [the OpenAPI schema](http://127.0.0.1:8000/openapi.json) and a same-origin [interactive reference](http://127.0.0.1:8000/docs). Python callers use the Pydantic models in `src/sql_review_agent/core/models.py`. Every request and structured export shown below uses schema version `1.0`.

## Requests

A SQL review's `input_kind` is `sql` and its `files` array holds objects containing a repository-relative `path` and UTF-8 SQL `content`. A diff review's `input_kind` is `diff` and its `unified_diff` string contains the patch. For complete diff classification, include both `base_files` and `head_files` arrays, using an empty array for a side with no files and including the full source contents for each changed file on a side where it exists. The diff must agree with these snapshots. SQL paths use forward slashes and a `.sql` extension.

A snapshot can use its filename when it uniquely identifies a changed file on that side. For duplicate filenames, provide their full relative paths through the API or the CLI snapshot directories. The complete review shows changed lines from the verified patch hunks.

Both input types require `dialect`. Optional fields are `metadata`, `mode`, `enabled_rules`, `suppressions` and `fail_on`. Omit `enabled_rules` to run the catalogue. The array must contain at least one rule when supplied. A versioned error response gives `code`, `message`, `details`, `request_id` and `retryable`.

## Metadata

[The sample schema and contract](../examples/schema.json) demonstrates column types, nullability, unique keys and preserved aliases. A table or column key is an SQL identifier. Put literal quotes into the JSON string to express a quoted identifier, for example `"\"MixedCase\""`. Omitted column attributes are unknown. Declare composite unique keys as a single inner array of all participating columns.

Each contract selects a relative file and one-based `statement_index` with default 1. The `preserve_unmatched_aliases` field checks left-join preservation in the selected query scope. A `measure_grains` entry uses `source_alias`, `measure_column` and the nonempty array `key`, all referencing declared columns in the selected statement's resolved scope. It asserts one direct SUM contribution per source key. Descriptions are context for reviewers. Unknown contract aliases and columns produce coverage diagnostics. One metadata document can hold contracts for multiple files, and a review applies those whose file it inspects.

## Suppression configuration

Use `--config` with a versioned JSON or YAML file. For Git review, the CLI also looks for a single `.sql-review.yml`, `.sql-review.yaml` or `.sql-review.json` in the selected repository. For direct file and diff review it checks the current directory.

```yaml
schema_version: "1.0"
suppressions:
  - rule_id: DML001
    file: maintenance/rebuild_snapshot.sql
    statement_index: 1
    reason: A checked runbook requires rebuilding the entire synthetic snapshot.
    expires: "2099-01-01"
```

A suppression can name a rule, a finding fingerprint, or both. The file and statement narrow its scope. A reason is required. The date, when present, is an inclusive UTC expiry. YAML aliases and anchors are rejected.

## Responses and exports

A review contains the exact mode, dialect, coverage, diagnostics, active and suppressed findings, gate, source manifest, counts and provider verification state. Source entries identify the side and whether the supplied content is complete. A hunk's `start_line` maps its first line to the corresponding file line.

Finding fingerprints use the rule, dialect, relative file path, normalized expression, query scope and a one-based occurrence counter. Serialize the object with sorted keys, compact separators and UTF-8, then prefix the first 24 SHA-256 hex digits with `sr_`. Leading whitespace does not change the fingerprint, while structural changes to queries and paths can. An intentionally distinct fingerprint is emitted in a renamed file, with diff classification using equivalence evidence across its old and new paths.

Markdown preserves source as HTML-escaped preformatted text. SARIF includes rule metadata, review coverage, finding provenance, supported suppression details and Unicode source regions. Tests validate it against the unmodified [OASIS SARIF 2.1.0 JSON schema](../tests/unit/fixtures/sarif-schema-2.1.0.json) with the [associated notice](../tests/unit/fixtures/SARIF-NOTICE.txt). The application produces exports locally for manual inspection and integration.
