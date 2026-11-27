# Architecture

```text
SQL, unified diff or read-only Git inputs → dialect AST and source map → rules and coverage
                                                                         ↓
                          reports and gate ← suppression and classification ← optional AI suggestions
```

The review service accepts normalized relative labels and bounded SQL text. Only the
CLI can read a user-selected Git repository. It resolves commits and reads historic
blobs without changing the checkout. A complete diff compares head and base
findings. A partial diff states which changed regions are covered.

Dialect ASTs and source mapping support a narrow set of deterministic rules.
Evidence from user-supplied metadata is a declared assertion. Fingerprints use the
rule, dialect, file, scope, normalized expression and occurrence, so leading spaces
can change the source span without changing the fingerprint.

The report records coverage, suppressions, findings and gate status separately.
Optional AI suggestions require verifiable source citations and remain advisory.
The browser highlights source on Unicode code-point boundaries. JSON, Markdown
and SARIF preserve provenance. The app never applies a patch or executes SQL.

## Trust and operations

FastAPI serves same-origin HTML, CSS and JavaScript. The CLI uses the same domain
service as the API. The local server bounds requests, rejects cross-origin browser
access, assigns request IDs and returns safe error envelopes. Secrets stay in the
server environment. Default logs omit user source and model payloads.

The package includes the browser resources and bundled demo inputs. A lock file
pins the resolved dependency set. CI verifies offline behavior, package builds
and browser flows using synthetic fixtures. Deployment is local by default.
