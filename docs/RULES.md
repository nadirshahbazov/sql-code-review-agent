# Deterministic SQL rules

Static checks share the same Pydantic finding model, parser and gate in the CLI and web application. Database version, execution validity, data distributions and undocumented intent remain unverified. Schema and contracts are assertions supplied by the reviewer.

| Rule | Default severity | Trigger and evidence | Exclusions and counterexamples |
|---|---|---|---|
| PARSE001 | Error diagnostic, insufficient evidence | SQLGlot or the bounded worker cannot inspect the displayed statement in the selected scope. The review records the unchecked region and incomplete coverage. | Procedural syntax, opaque vendor commands and statements outside the feature matrix can produce this diagnostic. Database validity remains unverified. |
| NULL001 | Error, confirmed | Direct parsed equality or inequality compares to literal `NULL`. The ordinary comparison yields unknown as a null test. | `IS NULL`, `IS NOT NULL` and supported null-safe equality are valid. An `UPDATE SET column = NULL` assignment is excluded. |
| NULL002 | Warning, risk or insufficient evidence | `NOT IN` contains an explicit null or a projected subquery column that may be null. A separately established nullable left operand can yield unknown when the right side is nonempty. | A direct RHS `IS NOT NULL` conjunct or an asserted non-null projection without outer-join null extension removes the RHS risk. Missing RHS metadata yields uncertainty without asserting a null occurrence. |
| JOIN001 | Warning, risk. Error, confirmed under a preservation contract. | A supported `WHERE` conjunct in the same scope rejects null-extended rows from a left join. An applicable preservation contract identifies when the filter contradicts stated intent. | A filter in `ON`, a null-preserving `OR`, and the `WHERE right_column IS NULL` anti-join pattern are excluded. Complex functions, full/right join trees and expressions requiring additional inference are outside this rule's proof. |
| JOIN002 | Warning, risk | An explicit grain contract binds a direct `SUM(alias.column)` to a source key, and the supported join-key comparison cannot establish at-most-one match. | Equating every component of an asserted unique key to columns of the matching source can prove a safe bound. Partial composite-key matching, missing keys and foreign keys leave cardinality unverified. |
| DIV001 | Warning, risk. Error, confirmed for supported direct literal-zero division. | A supported denominator lacks a relevant guard. Direct division of a provably non-null numeric value by literal zero confirms the arithmetic issue. | `NULLIF(denominator, 0)`, a supported nonzero row-filter conjunct for a projection, Trino `TRY`, `CASE` branches and a null numerator are excluded from unconditional claims. Unknown values do not establish the presence of zero. |
| SET001 | Error, confirmed | A positional `UNION` or `UNION ALL` has explicit operands with mismatched projection counts. | Wildcards, unresolved expansions and name alignment such as Trino `CORRESPONDING` yield a coverage diagnostic. |
| DML001 | Warning, confirmed | A parsed `UPDATE` or `DELETE` has no `WHERE` clause. The statement's source span is shown. | An explicit `WHERE` clause excludes this rule. An intended full-table operation can carry a reasoned suppression. No SQL is executed. |
| SCOPE001 | Error, confirmed | An unqualified column is declared on multiple fully known tables in one supported query scope. Evidence cites each table assertion. | `USING` coalesced names, `NATURAL` joins, projection aliases, deferred grouping/order binding and derived or unknown sources are excluded from the proof. |
| SELECT001 | Info, confirmed | An output projection contains a wildcard and depends on the source's schema shape. | An explicit output projection or an aggregate argument such as `COUNT(*)` is excluded. The maintenance notice is below the default gate threshold. |

## Supported feature matrix

| Feature | PostgreSQL | Oracle | Trino |
|---|---|---|---|
| Direct SELECT, CTE, basic joins and aggregation | Supported static AST patterns | Supported static AST patterns | Supported static AST patterns |
| UNION, UNION ALL, UPDATE and DELETE | Supported static AST patterns | Supported static AST patterns | Supported static AST patterns |
| Unquoted identifier case | Lower case | Upper case | Lower case |
| Quoted identifier resolution | SQLGlot dialect normalization | SQLGlot dialect normalization | SQLGlot dialect normalization |
| Vendor features | Dollar-quoted lexical handling via SQLGlot | Supported SELECT syntax, including examples using DUAL. PL/SQL yields a coverage diagnostic. | Supported SELECT syntax and protected `TRY` division. Connector-specific runtime behavior remains unknown. |

Every review declares a single dialect. Scope analysis can bind direct, qualified tables. CTE, derived and correlated scopes are inspected for pattern rules that need no base-table inference, with qualified metadata proofs limited to resolved table sources. Qualify names in metadata exactly as they appear in SQL when using schema or catalog names.

## Classification and gate

Complete changes compare original and current SQL. Findings classify as introduced, pre-existing, resolved or indeterminate. Matching uses exact unchanged source lines first, then rule identities. Rename matching compares the two paths. A hunk-only diff can show a local effect on a changed line and cannot establish full-file classification. Static coverage limits remain visible with zero findings.

The default threshold blocks confirmed deterministic errors. For diffs, only introduced findings block. Set `--fail-on warning` or `--fail-on info` to include confirmed warnings or info, or `--fail-on none` to disable finding-based gates. Advisory and insufficient-evidence findings remain nonblocking. Expired suppressions apply no effect. Active suppressions remain visible in JSON, Markdown and SARIF.

Source spans use one-based Unicode code-point columns with an exclusive end. The browser converts them to JavaScript UTF-16 offsets when selecting a location. SARIF declares `unicodeCodePoints`. When tokens cannot establish an exact expression, the verified statement region accompanies a statement-precision marker.
